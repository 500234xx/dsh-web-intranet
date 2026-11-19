// 生成实例启动时的管理员补丁。只关闭必须使用互联网的能力。
import fs from "node:fs";

const die = (msg) => {
  console.error(`[dsh-web] ${msg}`);
  process.exit(1);
};

const base = process.env.PLATFORM_LLM_BASE_URL;
if (!base) die("PLATFORM_LLM_BASE_URL 未配置");

let models;
try {
  models = JSON.parse(process.env.PLATFORM_LLM_MODELS || "[]");
} catch (error) {
  die(`PLATFORM_LLM_MODELS 不是合法 JSON: ${error.message}`);
}
if (!Array.isArray(models) || models.length === 0) {
  die("PLATFORM_LLM_MODELS 必须是非空 JSON 数组");
}
for (const model of models) {
  if (
    !model ||
    typeof model.id !== "string" ||
    !model.id ||
    typeof model.contextWindow !== "number"
  ) {
    die(`PLATFORM_LLM_MODELS 条目缺 id/contextWindow: ${JSON.stringify(model)}`);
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
  "web-fetch-http",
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

const adminPatch = [
  {
    id: "llm-pi-ai",
    config: {
      providers: {
        intranet: {
          displayName: "内网模型",
          apiKeyEnv: "PLATFORM_LLM_KEY",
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
    config: { provider: "intranet", model: models[0].id },
  },
  ...internetOnly.map((id) => ({ id, disabled: true })),
  {
    id: "ui-settings-general",
    config: { welcomeNoticeVersion: "2026-09-28.1" },
  },
  { id: "ui-sidebar-browser", disabled: false },
  {
    insert: [
      { id: "dsh-web-activity", name: "/opt/dsh-web/dsh-web-activity.mjs" },
      { id: "dsh-web-recover", name: "/opt/dsh-web/dsh-web-recover.mjs" },
      { id: "dsh-web-mcp", name: "/opt/dsh-web/dsh-web-mcp.mjs" },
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
]);

const adminPath = process.env.ADMIN_PATCH_PATH || "/tmp/dsh-admin.patch.yml";
const headlessPath =
  process.env.HEADLESS_PATCH_PATH || "/tmp/dsh-headless.patch.yml";
fs.writeFileSync(adminPath, `${JSON.stringify(adminPatch, null, 2)}\n`);
fs.writeFileSync(headlessPath, `${JSON.stringify(headlessPatch, null, 2)}\n`);
