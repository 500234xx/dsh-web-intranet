// 生成实例启动时的管理员补丁。只关闭必须使用互联网的能力。
import fs from "node:fs";
import {
  deriveModelMaxTokens,
  resolvePercentageCompactionConfig,
  resolvePtcTimeoutMs,
  resolveSpillMaxInlineTokens,
} from "./compaction-policy.mjs";

const die = (msg) => {
  console.error(`[dsh-web] ${msg}`);
  process.exit(1);
};

const base = (
  process.env.DSH_MODEL_BASE_URL ||
  "http://127.0.0.1:18935/api/open/v1/llm/v1"
).trim();
if (!base) die("DSH_MODEL_BASE_URL 未配置");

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

// 实例启动时从平台公开配置同步动态逻辑模型档位、默认档位与品牌名（离线或单测未配 DSH_PLATFORM_URL 时静默回退环境变量）
const instanceConfig = {
  product_name: process.env.DSH_PRODUCT_NAME || "渝电小信",
  welcome_notice_version:
    process.env.DSH_WELCOME_NOTICE_VERSION || "2026-09-28.1",
  default_model: process.env.DSH_DEFAULT_MODEL || "",
};

const rawPlatformUrl = (process.env.DSH_PLATFORM_URL || "").trim().replace(/\/+$/, "");
if (rawPlatformUrl && typeof globalThis.fetch === "function") {
  try {
    const resp = await fetch(`${rawPlatformUrl}/api/public/config`, {
      signal: AbortSignal.timeout(2500),
    });
    if (resp.ok) {
      const payload = await resp.json();
      const pubCfg =
        payload && typeof payload.config === "object" && payload.config
          ? { ...payload.config, ...payload }
          : payload || {};
      if (typeof pubCfg.product_name === "string" && pubCfg.product_name.trim()) {
        instanceConfig.product_name = pubCfg.product_name.trim();
      }
      if (typeof pubCfg.default_model === "string" && pubCfg.default_model.trim()) {
        instanceConfig.default_model = pubCfg.default_model.trim();
      }
      if (typeof pubCfg.fast_mode_ptc_default === "boolean") {
        instanceConfig.fast_mode_ptc_default = pubCfg.fast_mode_ptc_default;
      }
      if (typeof pubCfg.ptc_timeout_ms === "number" && Number.isFinite(pubCfg.ptc_timeout_ms)) {
        instanceConfig.ptc_timeout_ms = Math.floor(pubCfg.ptc_timeout_ms);
      }
      if (typeof pubCfg.compact_threshold_ratio === "number" && Number.isFinite(pubCfg.compact_threshold_ratio)) {
        instanceConfig.compact_threshold_ratio = pubCfg.compact_threshold_ratio;
      }
      if (typeof pubCfg.compact_retain_ratio === "number" && Number.isFinite(pubCfg.compact_retain_ratio)) {
        instanceConfig.compact_retain_ratio = pubCfg.compact_retain_ratio;
      }
      if (typeof pubCfg.compact_summary_tier === "string") {
        instanceConfig.compact_summary_tier = pubCfg.compact_summary_tier.trim();
      }
      if (typeof pubCfg.spill_max_inline_tokens === "number" && Number.isFinite(pubCfg.spill_max_inline_tokens)) {
        instanceConfig.spill_max_inline_tokens = Math.floor(pubCfg.spill_max_inline_tokens);
      }
      const knownById = new Map(models.map((m) => [m.id, m]));
      const upsertTierModel = (tier) => {
        const tid = tier && typeof tier.id === "string" ? tier.id.trim() : "";
        if (!tid) return;
        const nextWindow = Number(tier.contextWindow || tier.context_window) || 128000;
        const existing = knownById.get(tid);
        if (existing) {
          existing.contextWindow = nextWindow;
          if (tier.full_name || tier.name) {
            existing.name = String(tier.full_name || tier.name);
          }
          return;
        }
        const created = {
          id: tid,
          name: String(tier.full_name || tier.name || tid),
          contextWindow: nextWindow,
        };
        models.push(created);
        knownById.set(tid, created);
      };
      if (Array.isArray(pubCfg.chat_model_tiers)) {
        instanceConfig.chat_model_tiers = pubCfg.chat_model_tiers;
        for (const tier of pubCfg.chat_model_tiers) upsertTierModel(tier);
      }
      if (Array.isArray(pubCfg.all_enabled_model_tiers)) {
        instanceConfig.all_enabled_model_tiers = pubCfg.all_enabled_model_tiers;
        for (const tier of pubCfg.all_enabled_model_tiers) upsertTierModel(tier);
      }
      if (Array.isArray(pubCfg.all_enabled_model_tier_ids)) {
        instanceConfig.all_enabled_model_tier_ids = pubCfg.all_enabled_model_tier_ids;
        for (const rawTid of pubCfg.all_enabled_model_tier_ids) {
          const tid = typeof rawTid === "string" ? rawTid.trim() : "";
          if (!tid || knownById.has(tid)) continue;
          const created = {
            id: tid,
            name: tid,
            contextWindow: 128000,
          };
          models.push(created);
          knownById.set(tid, created);
        }
      }
    }
  } catch {
    // 平台短暂未就绪时保持环境变量下发的基线档位与配置
  }
}

const platformConfigPath =
  process.env.PLATFORM_CONFIG_PATH || "/tmp/dsh-platform-config.json";
fs.writeFileSync(
  platformConfigPath,
  `${JSON.stringify(instanceConfig)}\n`,
);

const internetOnly = [
  "deepseek-account",
  "deepseek-auth",
  "llm-deepseek-account",
  "llm-deepseek",
  "deepseek-llm-api-extensions",
  "cli-account",
  "mcp-account",
  "ui-connector-account",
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
  "desktop-product-telemetry",
  "session-log-deepseek",
  "deepseek-chat-import",
  "plugin-package-inventory-deepseek",
  "upstream-skills",
];

// 平台接管后失效的原生面：模型由管理运营平台分档下发、凭据是虚拟密钥、
// 远程访问/桌面联动在内网没意义、遥测与官方品牌指向公网
const platformManaged = [
  "office-kit",                  // 内核旧 LibreOffice-WASM 转换服务 → 全量办公文档预览与在线编辑统一归口去水印版 dsh-univer-office
  "skill-office",                // 内核旧 Office 技能 → 停用避免与 dsh-univer-office 内置 univer 技能双轨打架
  "tool-office",                 // 内核旧 Office 工具（headless 顶层条目；web 预设内条目由 presets.mjs 同步剥离）
  "tool-document",               // DSH 0.3.0-rc.4 新增的依赖 office-kit 的文档转换工具（与 dsh-univer-office 重叠）
  "ui-settings-models",          // 模型提供方配置页 → 档位由网关统一下发
  "ui-open-in-app",              // 跳桌面端
  "open-in-app",                 // DSH 0.3.0-rc.4 桌面深链宿主
  "action-cards",                // DSH 0.3.0-rc.4 动作卡宿主（与平台卡片体系正交裁剪）
  "client-ui-action-cards",      // DSH 0.3.0-rc.4 动作卡客户端（避免在 turnTail/设置页注入空槽）
  "ui-message-feedback",         // 云端反馈通道（平台审计已有 action_log）
  "message-feedback",            // 随云端反馈面板同步停用宿主反馈服务
  "command-feedback",            // 停用指向已禁用反馈弹窗的 /feedback 斜杠命令
  "ui-brand-official",           // 官方品牌位 → 我们自己的 branding 补丁
  "product-analytics",           // 产品埋点（真实条目 id；不要写成 client-product-analytics）
  "session-log-download",        // 上游未脱敏 /export 与 /api/session.export → 统一收口至管理员专属脱敏轨迹导出（dsh-web-nav + front-proxy 双层 403）
  // 固定保留的核心与原生文档预览文件树能力（严禁加入下方禁用列表）：
  //   - api-remotes / remote-access：web 客户端 remote.* 服务桥提供者，禁了整个 UI 起不来；
  //   - ui-schedule：原生「定时任务」管理界面与工具，联动平台休眠按时唤醒、执行完成自动关闭闭环；
  //   - ui-sidebar-documentpreview + ui-sidebar-files：官方内置轻量预览（.pdf/.md/.txt/图片/代码）与右侧文件树，
  //     办公文档实时在线编辑（.xlsx/.csv/.tsv/.docx/.univer）及高保真逐页预览（.pptx/.doc/.xls/.ppt/.ofd）由 dsh-univer-office 接管。
  // 以下条目只存在于桌面 profile，web 树里没有，禁用是空操作，
  // 留在清单防上游以后把它们加进 web bundle：
  "experimental-liveshare",      // 会话共享链接 → 内网不该有
  "ui-plugin-recommendations",   // 公网生态推荐
  "client-ui-plugin-recommendations", // DSH 0.3.0-rc.4 重命名的公网插件推荐客户端
  "plugin-recommendations",
  "ui-creation-recommendations",
  "creation-recommendations",    // DSH 0.3.0-rc.4 创作推荐宿主
  "client-ui-creation-recommendations", // DSH 0.3.0-rc.4 创作推荐客户端
  "experimental-cot-translation-bundle",
  "experimental-ralph-bundle",
  "ui-plugin-manager",           // 上游插件管理整页 → dsh-web-market「工具箱」整页顶替
  "ui-plugin-market",            // 发现页 → dsh-web-market 顶替
  "ui-settings-general",         // 设置壳层与通用设置 → dsh-web-nav 一对一顶替（去掉打开配置文件与开发者代码视图开关，保留通用偏好）
  "ui-settings-plugins",         // 内置插件页 → 普通用户无需查看底层 Cordis 包，扩展能力归口侧栏「工具箱」
  "ui-settings-plugin-inventory",// 随内置插件页一并停用
  "ui-settings-shell",           // 挂在内置插件内的底层配置子页，一并停用
  "ui-settings-agent-loop",      // 同上
  "ui-settings-subagent",        // 同上
  "ui-agent-preset",             // 原生开发者预设页与芯片 → dsh-web-market 三幕式「数字员工」顶替
  "preset-ptc",                  // 隐藏上游开发者向 PTC/Minimal/Chat（含 DeepSeek 品牌与联网搜索）预设；preset-cordis 保留供按需启用「DSH 扩展开发助手」
  "preset-minimal",
  "preset-chat",
  "ui-model-selection",          // 员工端对用户隐藏底层模型下拉菜单，由操控条「极速 | 思考」双态胶囊接管
  "ui-permission",               // 权限模式选择器（仅可查看/工作区内修改/完全权限）→ 单一受控工作空间下固定默认工作区内修改，无需向业务用户暴露底层沙箱开关
  "ui-settings-session-log",     // 公网 Session Log 上传开关 → 内网无用
  "ui-sidebar-browser",          // 侧栏浏览器 → dsh-web-browser-sidebar 顶替
  "entry-customization",         // 「更多」菜单 → dsh-web-entry-menu 顶替
                                 // （真实条目 id；ui-entry-customization 是包名不是条目）
  "agent-default-model",         // 默认模型服务 → dsh-web-default-model 顶替
  "directory-picker",            // 固定单一工作空间（/home/dsh/工作空间），关闭目录选择器与添加工作区入口
  "ui-directory-picker-browse",
  "ui-directory-picker-native",
];

const commonInserts = [
  { id: "dsh-web-activity", name: "/opt/dsh-web/dsh-web-activity.mjs" },
  { id: "dsh-web-mcp", name: "/opt/dsh-web/dsh-web-mcp.mjs" },
  { id: "dsh-web-token-meter", name: "/opt/dsh-web/dsh-web-token-meter.mjs" },
  { id: "dsh-web-ptc-guard", name: "/opt/dsh-web/ptc-syntax-guard.mjs" },
  { id: "dsh-web-attachment-guard", name: "/opt/dsh-web/dsh-web-attachment-guard.mjs" },
  // 默认模型服务的顶替件。web 模式经 DSH_PLUGINS 预装进用户
  // profile；headless 走空 profile + patch 组装，替补件必须显式
  // insert，漏了就是 headless-runner 等不到 agentDefaultModel。
  {
    id: "dsh-web-default-model",
    name: "/opt/dsh-plugins/dsh-web-default-model/host.js",
  },
  // DSH 自带的自定义插件索引。发现页用它，不另写市场界面。
  // plugin-market 宿主保留：它给 agent 提供市场搜索工具；
  // 发现页 UI 由 dsh-web-market 顶替（platformManaged 里禁用）。
  { id: "plugin-market", name: "@deepseek-ai/dsh-plugin-market" },
];

const DSH_SHIPPED_NODE_MODULES =
  process.env.DSH_SHIPPED_NODE_MODULES ||
  "/usr/local/lib/node_modules/@deepseek-ai/dsh/node_modules";

function resolveDshShippedEntry(pkgName) {
  const entry = `${DSH_SHIPPED_NODE_MODULES}/${pkgName}/lib/index.js`;
  return fs.existsSync(entry) ? entry : pkgName;
}

const webOnlyInserts = [
  { id: "dsh-web-compat", name: "/opt/dsh-web/dsh-web-compat.mjs" },
  { id: "dsh-web-recover", name: "/opt/dsh-web/dsh-web-recover.mjs" },
  { id: "dsh-web-branding", name: "/opt/dsh-web/dsh-web-branding.mjs" },
  { id: "dsh-web-workspace", name: "/opt/dsh-web/dsh-web-workspace.mjs" },
  {
    id: "speech-to-text",
    name: resolveDshShippedEntry("@deepseek-ai/dsh-experimental-speech-to-text"),
    config: { defaultProvider: "intranet-speech", language: "auto" },
  },
  { id: "dsh-web-speech", name: "/opt/dsh-web/dsh-web-speech.mjs" },
  {
    id: "api-speech-to-text",
    name: resolveDshShippedEntry("@deepseek-ai/dsh-experimental-api-speech-to-text"),
    config: { maxAudioBytes: 16 * 1024 * 1024, maxDurationSeconds: 180 },
  },
  {
    id: "ui-voice-input",
    name: resolveDshShippedEntry("@deepseek-ai/dsh-experimental-client-ui-voice-input"),
  },
];

function buildBasePatch(inserts) {
  const noLandlockFlagPath =
    process.env.DSH_NO_LANDLOCK_FLAG_FILE || "/tmp/.dsh-no-landlock";
  const noLandlockFallback = fs.existsSync(noLandlockFlagPath);
  const effectivePermMode = (process.env.DSH_PERMISSION_MODE || "").trim();
  const useUnconfinedSandbox =
    noLandlockFallback &&
    (!effectivePermMode || effectivePermMode === "danger-full-access");
  const wsRoot =
    (process.env.DSH_WORKSPACE_DIR || "").trim() ||
    `${process.env.HOME || "/home/dsh"}/工作空间`;

  const patch = [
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
              maxTokens: deriveModelMaxTokens(model.contextWindow),
              input: Array.isArray(model.input) && model.input.length ? model.input : ["text", "image"],
            })),
          },
        },
      },
    },
    ...internetOnly.map((id) => ({ id, disabled: true })),
    ...platformManaged.map((id) => ({ id, disabled: true })),
    // 注意：严禁在此处用 { id: "preset-standard", config: {...} } 覆盖 preset-standard！
    // Cordis 补丁会整块替换目标条目的 config，若只写 name/description 会抹掉上游
    // standard.patch.yml 必需的 id: "standard" 与完整 plugins 工具树。
    // 「办公助手」的中文展示文案统一由 dsh-web-market 在前端与名录层本地化。
    {
      // 安装源收敛到内网：备用源名单清空（默认 npmmirror），
      // pnpm 默认源由实例 .npmrc 钉成 DSH_NPM_REGISTRY。
      id: "plugin-manager",
      config: { fallbackRegistries: [] },
    },
    {
      // 工具单次输出溢写阈值按窗口比例派生（默认 clamp(1500, 6000, floor(W * 0.02))，128K 为 2560），避免上游 12500 启发式阈值在中文下撑爆约 36K 真实 Token
      id: "spill-policy",
      config: {
        maxInlineTokens: resolveSpillMaxInlineTokens(
          Number.isFinite(minModelContextWindow) ? minModelContextWindow : null,
        ),
      },
    },
    {
      // PTC 沙箱默认执行预算由平台运行时配置 / 环境变量动态驱动（默认 300s），避免长任务 120s 误杀
      id: "ptc-runtime",
      config: (() => {
        const timeoutMs = resolvePtcTimeoutMs();
        return { timeoutMs, maxTimeoutMs: Math.max(600000, timeoutMs) };
      })(),
    },
    ...(useUnconfinedSandbox
      ? [
          {
            id: "sandbox-policy",
            config: { mode: "danger-full-access", workspaceRoot: wsRoot },
          },
          {
            id: "approval",
            config: { policy: "never" },
          },
        ]
      : []),
    { insert: inserts },
  ];

  const indexUrl = process.env.DSH_PLUGIN_INDEX_URL;
  if (indexUrl) {
    patch.push({
      id: "plugin-market",
      config: { indexes: [indexUrl] },
    });
  }
  return patch;
}

const minModelContextWindow = models.reduce(
  (acc, m) => (typeof m.contextWindow === "number" && m.contextWindow >= 4096 ? Math.min(acc, m.contextWindow) : acc),
  Infinity,
);

const adminPatch = buildBasePatch([...commonInserts, ...webOnlyInserts]);

const headlessPatch = buildBasePatch(commonInserts).concat([
  {
    id: "compaction-basic",
    config: resolvePercentageCompactionConfig(Number.isFinite(minModelContextWindow) ? minModelContextWindow : null),
  },
  {
    insert: [{ id: "mcp-manager", name: "@deepseek-ai/dsh-mcp-manager" }],
  },
  // patch 条目按序应用：mcp-manager 是这一步才 insert 的，
  // servers 钉死必须在 insert 之后单独再写一条——headless 任务
  // 不接受用户在低层自己塞的 MCP server
  { id: "mcp-manager", config: { servers: {} } },
  // headless 补位插入表（通用机制）：场景插件在 headless 会话缺的
  // 服务（如 connection）可用自己的补位模块顶上。底座不写死任何
  // 场景名——场景仓库的 compose 片段经 DSH_HEADLESS_INSERTS 声明，
  // 形如 [{"id":"...","name":"/opt/dsh-plugins/.../mcp.mjs"}]
  ...(() => {
    try {
      return JSON.parse(process.env.DSH_HEADLESS_INSERTS || "[]").map(
        (entry) => ({ insert: [entry] }));
    } catch (error) {
      die(`DSH_HEADLESS_INSERTS 不是合法 JSON: ${error.message}`);
    }
  })(),
]);

const adminPath = process.env.ADMIN_PATCH_PATH || "/tmp/dsh-admin.patch.yml";
const headlessPath =
  process.env.HEADLESS_PATCH_PATH || "/tmp/dsh-headless.patch.yml";
fs.writeFileSync(adminPath, `${JSON.stringify(adminPatch, null, 2)}\n`);
fs.writeFileSync(headlessPath, `${JSON.stringify(headlessPatch, null, 2)}\n`);
