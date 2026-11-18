// 生成实例启动时的管理员补丁。只关闭必须使用互联网的能力。
import fs from "node:fs";

const die = (msg) => {
  console.error(`[dsh-web] ${msg}`);
  process.exit(1);
};

const base = process.env.DSH_MODEL_BASE_URL;
if (!base) die("DSH_MODEL_BASE_URL 未配置");

// 平台配置中心：/api/config 给的是产品名、欢迎抑制、默认模型这类
// 原来写死在补丁里的运行配置。拉不到就用内置默认（平台不可达
// 时实例照样要能起）。
let platformConfig = {};
try {
  const resp = await fetch(
    `${(process.env.DSH_PLATFORM_URL || "http://platform:8000").replace(/\/$/, "")}/api/config`,
    {
      headers: {
        Authorization: `token ${process.env.JUPYTERHUB_API_TOKEN || ""}`,
      },
      signal: AbortSignal.timeout(4000),
    },
  );
  if (resp.ok) platformConfig = (await resp.json()).config || {};
} catch {
  platformConfig = {};
}
// branding 等实例内插件按这个文件读产品名
fs.writeFileSync(
  "/tmp/dsh-platform-config.json",
  `${JSON.stringify(platformConfig)}\n`,
);

let models;
try {
  models = JSON.parse(process.env.DSH_MODEL_LIST || "[]");
} catch (error) {
  die(`DSH_MODEL_LIST 不是合法 JSON: ${error.message}`);
}
if (!Array.isArray(models) || models.length === 0) {
  die("DSH_MODEL_LIST 必须是非空 JSON 数组");
}
for (const model of models) {
  if (
    !model ||
    typeof model.id !== "string" ||
    !model.id ||
    typeof model.contextWindow !== "number"
  ) {
    die(`DSH_MODEL_LIST 条目缺 id/contextWindow: ${JSON.stringify(model)}`);
  }
}

const internetOnly = [
  "deepseek-account",
  "llm-deepseek-account",
  "llm-deepseek",
  "deepseek-llm-api-extensions",
  "ui-settings-account",
  "ui-account-notifications",
  "web-search-deepseek",
  "web-deepseek-api",
  "tool-web",
  "ui-settings-web-search",
  "forge",
  "forge-github",
  "forge-session",
  "forge-panel",
  "webhook-github",
  "otel",
  "session-telemetry-otel",
  "session-log-deepseek",
  "plugin-package-inventory-deepseek",
];

// 平台接管后失效的原生面：模型由管理运营平台分档下发、凭据是虚拟密钥、
// 远程访问/桌面联动在内网没意义、遥测与官方品牌指向公网
const platformManaged = [
  "ui-settings-models",          // 模型提供方配置页 → 档位由网关统一下发
  "ui-open-in-app",              // 跳桌面端
  "ui-message-feedback",         // 云端反馈通道（平台审计已有 action_log）
  "ui-brand-official",           // 官方品牌位 → 我们自己的 branding 补丁
  "client-product-analytics",    // 产品埋点
  "anonymous-user-id",           // 遥测身份
  "api-remote-access",           // 实例对外暴露
  "api-remotes",
  "experimental-liveshare",      // 会话共享链接 → 内网不该有
  "ui-plugin-recommendations",   // 公网生态推荐
  "plugin-recommendations",
  "ui-creation-recommendations",
  "experimental-cot-translation-bundle",
  "experimental-ralph-bundle",
];

const adminPatch = [
  {
    id: "llm-pi-ai",
    config: {
      providers: {
        intranet: {
          displayName: "内网模型",
          apiKeyEnv: "DSH_MODEL_API_KEY",
          api: "openai-completions",
          baseURL: base,
          models: models.map((model) => ({
            id: model.id,
            name: model.name,
            contextWindow: model.contextWindow,
          })),
        },
      },
    },
  },
  {
    id: "agent-default-model",
    config: {
      provider: "intranet",
      model:
        platformConfig.default_model &&
        models.some((m) => m.id === platformConfig.default_model)
          ? platformConfig.default_model
          : models[0].id,
    },
  },
  ...internetOnly.map((id) => ({ id, disabled: true })),
  ...platformManaged.map((id) => ({ id, disabled: true })),
  {
    id: "ui-settings-general",
    config: {
      welcomeNoticeVersion:
        platformConfig.welcome_notice_version || "2026-09-28.1",
    },
  },
  { id: "ui-sidebar-browser", disabled: false },
  {
    insert: [
      { id: "dsh-web-activity", name: "/opt/dsh-web/dsh-web-activity.mjs" },
      { id: "dsh-web-recover", name: "/opt/dsh-web/dsh-web-recover.mjs" },
      { id: "dsh-web-mcp", name: "/opt/dsh-web/dsh-web-mcp.mjs" },
      { id: "dsh-web-branding", name: "/opt/dsh-web/dsh-web-branding.mjs" },
      // DSH 自带的自定义插件索引。发现页用它，不另写市场界面。
      { id: "plugin-market", name: "@deepseek-ai/dsh-plugin-market" },
      {
        id: "ui-plugin-market",
        name: "@deepseek-ai/dsh-client-ui-plugin-market",
      },
    ],
  },
];

const indexUrl = process.env.DSH_PLUGIN_INDEX_URL;
if (indexUrl) {
  adminPatch.push({
    id: "plugin-market",
    config: { indexes: [indexUrl] },
  });
}

const headlessPatch = adminPatch.concat([
  {
    insert: [{ id: "mcp-manager", name: "@deepseek-ai/dsh-mcp-manager" }],
  },
  // patch 条目按序应用：mcp-manager 是这一步才 insert 的，
  // servers 钉死必须在 insert 之后单独再写一条——headless 任务
  // 不接受用户在低层自己塞的 MCP server
  { id: "mcp-manager", config: { servers: {} } },
]);

const adminPath = process.env.ADMIN_PATCH_PATH || "/tmp/dsh-admin.patch.yml";
const headlessPath =
  process.env.HEADLESS_PATCH_PATH || "/tmp/dsh-headless.patch.yml";
fs.writeFileSync(adminPath, `${JSON.stringify(adminPatch, null, 2)}\n`);
fs.writeFileSync(headlessPath, `${JSON.stringify(headlessPatch, null, 2)}\n`);
