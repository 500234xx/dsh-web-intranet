# 上游 DSH 定制形态与升级维护账本

对上游 `@deepseek-ai/dsh`（当前锁定 `0.2.2-rc.2`，见 `deploy/instance/Dockerfile`）的一切定制严守三种合法形态，**严禁直接修改 `node_modules` 内的上游构建产物（零文件手术）**。未来升级上游 DSH 版本时，按本账本逐项核对即可完成适配。

## 一、三种合法定制形态

1. **一对一插件替换（首选）**：要改上游插件 A 的界面或行为 → 在 `admin-patch.mjs` 将 A 设为 `disabled: true`，编写自有插件 `dsh-web-*` 注册同一槽位或同名服务顶替。
2. **声明式减法（`disabled: true`）**：内网不可用或由平台统一接管的上游插件，在 `admin-patch.mjs` 中声明禁用，使其根本不被加载。
3. **增量挂载（`insert` / 影子包解析）**：新增平台宿主插件经 `--patch` 的 `insert` 注入；确无 Cordis 配置口的纯常量模块（仅官方按需目录一处），利用 Node 就近模块解析放置转发影子包。

---

## 二、系统必须件维护表（`DSH_PLUGINS` 预装 5 件）

位于 `deploy/instance/plugins/`，随实例启动由 `preinstall-plugins.sh` 装入 `web` profile，属于平台骨架，不进入工具箱目录卡片，用户不可卸载：

| 自有插件包 | 顶替的上游条目 / 包 | 消费或提供的上游契约 | 功能与跨模块联动 | 升级 `@deepseek-ai/dsh` 时核对点 |
| --- | --- | --- | --- | --- |
| **`dsh-web-market`** | 整页顶替 `ui-plugin-manager`（`@deepseek-ai/dsh-client-ui-plugin-manager`）及 `ui-plugin-market` | 客户端：`slots`（`main` 主面板 + `sidebar.panellist` 侧栏「工具箱」入口 + `sidebar.panel.icon`）、`remote.pluginManager`（`installBundle`/`removeBundle`/`listBundles`）、`locale`；<br>宿主：`mcpManager.register()`、`$DSH_HOME/skills/`、连接路由 `/api/dsh-web-market/fulfilled` | 渲染单一「工具箱」整页（顶部 `全部/插件/技能/MCP` 筛选 + 三态目录卡片 `未安装/已安装/待重启生效` + 详情页 + 一键重启实例）；宿主在启动时履约本人声明的技能与 MCP（插件类对账统一归 `fulfill-plugins.sh` 启动期处理）。 | 核对 `sidebar.panellist` / `main` 槽位注册参数，及 `pluginManager.installBundle` / `removeBundle` 返回的 `Result<ChangeResult>` 结构。 |
| **`dsh-web-nav`** | 补位已禁用的 `ui-settings-account` | 客户端：`slots`（`settings.launcher` 左下角身份片、`settings.section` 设置「账户」页）、`locale` | 左下角展示彩色首字头像与 ISC 真实姓名；设置「账户」页提供登录名、姓名、**「重启我的实例」**、红字 **「退出登录」**，并对兼任 `platform-admin` 的员工提供新开标签页进入 `/ops` 的链接。 | 核对 `settings.launcher` 的 `openSettings('account')` 回调与 `settings.section` 注入方式。 |
| **`dsh-web-browser-sidebar`** | 一对一顶替 `ui-sidebar-browser`（`@deepseek-ai/dsh-client-ui-sidebar-browser`） | 客户端：`sidebarRight`、`sidebarRightTabs.register`、`slots`（`sidebar.right.pane.tab` 及其 `.title`）、`defineStore`、`shortcuts` | 将右侧栏浏览器页签内嵌 iframe 统一指向本容器 `browser/view.html?url=...`，使人与 Playwright MCP 操作同一实例 Chromium 画面。 | 对照新版本 `dsh-client-ui-sidebar-browser` 的 `EngineStoreHandle` 与 `sidebarRightTabs` 注册协议。 |
| **`dsh-web-entry-menu`** | 一对一顶替 `entry-customization`（`@deepseek-ai/dsh-client-ui-entry-customization`） | 客户端：`slots`（`sidebar.panellist.actions` 等三处更多菜单）、`uiWorkspace.startSession` | 保留侧栏入口固定/取消固定与「创建你的插件」，去掉跳往公网插件生态的「浏览更多插件」。 | 对照新版本 `EntryMenuContent` 接收的 `entries` / `onPinnedChange` 属性。 |
| **`dsh-web-default-model`** | 一对一顶替 `agent-default-model` | 宿主：`ctx.provide('agentDefaultModel', { currentSelection, saveSelection })` | 将默认模型固定指向 `intranet` 网关提供方与平台下发的档位清单（同时在 `admin-patch.mjs` 显式 `insert` 供 `headless` 模式使用）。 | 核对上游 `agentDefaultModel` 服务接口是否增减方法或字段。 |

*注：`deploy/instance/plugins/dsh-web-sample` 仅留作仓库内插件开发参考模板，不在 `DSH_PLUGINS` 默认预装名单内。*

---

## 三、启动补丁宿主件、影子包与容器守护进程（`deploy/instance/`）

| 组件 | 挂载位置 | 职责说明 | 升级上游 DSH 时核对点 |
| --- | --- | --- | --- |
| **`admin-patch.mjs`** | `start.sh` 生成 `/tmp/dsh-admin.patch.yml`（`dsh web --patch`）与 `/tmp/dsh-headless.patch.yml` | 注入 `llm-pi-ai` 内网网关配置、禁用下方两类上游插件、清空 `plugin-manager.fallbackRegistries`、关闭 `ui-plugin-manager.registryProbeEnabled`、挂载宿主插件与 `headless` MCP 补位表（`DSH_HEADLESS_INSERTS`）。 | 核对 `llm-pi-ai` 配置结构及 `dsh web --patch` / `dsh headless --patch` CLI 行为。 |
| **`dsh-web-activity.mjs`** | `admin-patch` insert | 检查 `ctx.agents.list()` 中是否有 `status === 'running'` 任务，每 30s 向 Hub 上报活跃，防止长任务中途被空闲回收。 | 核对 `ctx.agents.list()` 条目结构。 |
| **`dsh-web-mcp.mjs`** | `admin-patch` insert | 启动时通过 `ctx.mcpManager.register` 注册平台 `platform` MCP（`whoami`）与本机 `browser` MCP（`:8931`），并在 `headless` 下等待连接就绪。 | 核对 `mcpManager.register` 与 `mcpManager.watch` 协议。 |
| **`dsh-web-recover.mjs`** | `admin-patch` insert | 订阅 `webserver/index-inject` 向页面注入 4s 轮询看门狗，实例停止或重启时展示恢复蒙层并自动跳回就绪后的实例。 | 核对 `webserver/index-inject` 事件签名。 |
| **`dsh-web-branding.mjs`** | `admin-patch` insert | 经 `webserver/index-inject` 注入脚本把页面 `<title>` 持续校正为 `DSH_PRODUCT_NAME`（默认「信通千问」）；早期靠 CSS 隐藏「添加插件」行的 `_addGroup` 遮羞布补丁已随整页替换退役（`ui-plugin-manager` 禁用后该区不存在）。 | 核对 `webserver/index-inject` 事件签名与注入表结构。 |
| **`dsh-official-bundles-shim/`** | Dockerfile 覆盖 `dsh-plugin-manager/node_modules/@deepseek-ai/dsh-official-bundles` | 将指向 GitHub 的 `OFFICIAL_ON_DEMAND_CATALOG` 置空，其余具名导出原样转发上游包；配合构建期 `market-bundles.py` 将官方可用可选包连依赖闭包打成 `.tgz` 同步进 Verdaccio 后删原目录。 | 升级 DSH 时核对 `@deepseek-ai/dsh-official-bundles` 是否新增导出项。 |
| **`fulfill-plugins.sh`** | `start.sh` 在 `dsh web` 启动前执行 | 向平台拉取本人安装声明（`/api/instance/market`），在应用启动前用 `dsh plugin --profile web add/remove` 装齐新增插件、卸载已撤销声明或已下架插件，避免在运行期 `apply` 中跑 `pnpm` 拖超时。 | 核对 `dsh plugin --profile web add -w` / `remove` CLI 与 `profiles/web/package.json` 结构。 |
| **`audit-watch.mjs`** | 容器后台常驻 | 监听 `~/.dsh` 下 `.jsonl` 与 `.jsonl.zstd` 会话增量，提取 `type === 'tool/call'` 的命令、抓取网址与浏览器访问上报平台 `/api/audit`（不上传对话正文）。 | 核对新版本会话持久化格式（当前为 `session.v4.jsonl.zstd`）。 |
| **`front-proxy.cjs` + `browser-gate.mjs`** | 容器 `:8888` 与 `:8931/:9222/:6080` | `:8888` 分流 `/browser/*` 画面请求与 `:8889` `standaloneproxy`（注入本地启动令牌换取的 Cookie 转 `:3080`）；`browser-gate` 按需拉起 Playwright MCP 与 Chromium 桌面栈。 | 核对启动日志 `dsh web: http://...?token=...` 行格式。 |

---

## 四、上游插件禁用全表（`admin-patch.mjs`）

- **`internetOnly`（19 项，强依赖公网必关）**：`deepseek-account`、`llm-deepseek-account`、`llm-deepseek`、`deepseek-llm-api-extensions`、`ui-settings-account`、`ui-account-notifications`、`web-search-deepseek`、`web-deepseek-api`、`tool-web`、`ui-settings-web-search`、`forge`、`forge-github`、`forge-session`、`forge-panel`、`webhook-github`、`otel`、`session-telemetry-otel`、`session-log-deepseek`、`plugin-package-inventory-deepseek`。
- **`platformManaged`（17 项，由平台自有组件接管或内网停用）**：`ui-plugin-manager`（由 `dsh-web-market` 整页接管）、`ui-plugin-market`、`ui-sidebar-browser`、`entry-customization`、`agent-default-model`、`ui-settings-models`、`ui-open-in-app`、`ui-message-feedback`、`ui-brand-official`、`product-analytics`、`experimental-liveshare`、`ui-plugin-recommendations`、`plugin-recommendations`、`ui-creation-recommendations`、`experimental-cot-translation-bundle`、`experimental-ralph-bundle`。
- **必须保留的核心项**：`api-remotes`（前端 Remote 服务桥，禁则白屏）、`remote-access`、`plugin-market`（宿主搜索服务）、`ui-settings-general`（喂 `welcomeNoticeVersion` 抑制欢迎弹窗）、`ui-settings-plugins`（保留在设置弹窗内供调节子智能体/终端等内置参数）。

---

## 五、工具箱内的底座原生可选包（表D）

上游官方可选 bundle 经构建期 `market-bundles.py` 打成 `.tgz` 推入内网源（Verdaccio，`market-sync` 部署时同步），按 ADR 0001 只进目录、用户自选安装，绝不自动全员装载：

- **已上架目录（用户可在工具箱点安装/卸载）**：`@deepseek-ai/dsh-experimental-auto-review`（自动授权审查）、`@deepseek-ai/dsh-experimental-session-search`（跨会话搜索）。
- **待办池（包已在镜像或待内网化评估，暂不上架目录，见 `docs/specs/platform.md` 待办清单）**：语音输入（需内网 STT）、CUA、CoT 翻译、徽章技能、个性化推荐、档案、ralph、subagent-codex / claude-code 等。

升级上游 DSH 时核对点：`dsh-official-bundles` 各 `*_BUNDLES` 名单如有增减 → 同步 `market-bundles.py` 的收取/删除名单与本表。
