# 上游 DSH 定制形态与升级维护账本

对上游 `@deepseek-ai/dsh`（当前锁定 `0.2.2-rc.2`，见 `deploy/instance/Dockerfile`）的一切定制严守三种合法形态，**严禁直接修改 `node_modules` 内的上游构建产物（零文件手术）**，并坚持「有现成官方或成熟开源 DSH 通用插件即直接复用或组合，不重复从头自研重组件」。未来升级上游 DSH 版本时，按本账本逐项核对即可完成适配。

## 一、三种合法定制形态

1. **一对一插件替换（首选）**：要改上游插件 A 的界面或行为 → 在 `admin-patch.mjs` 将 A 设为 `disabled: true`，编写自有插件 `dsh-web-*` 注册同一槽位或同名服务顶替。
2. **声明式减法（`disabled: true`）**：内网不可用或由平台统一接管的上游插件，在 `admin-patch.mjs` 中声明禁用，使其根本不被加载。
3. **增量挂载（`insert` / 影子包解析）**：新增平台宿主插件经 `--patch` 的 `insert` 注入；确无 Cordis 配置口的纯常量模块（仅官方按需目录一处），利用 Node 就近模块解析放置转发影子包。

---

## 二、系统必须件维护表（`DSH_PLUGINS` 预装 6 件）

位于 `deploy/instance/plugins/`，随实例启动由 `preinstall-plugins.sh` 装入 `web` profile，属于平台骨架，不进入工具箱目录卡片，用户不可卸载：

| 自有插件包 | 顶替或扩展的上游条目 / 包 | 消费或提供的上游契约 | 功能与跨模块联动 | 升级 `@deepseek-ai/dsh` 时核对点 |
| --- | --- | --- | --- | --- |
| **`dsh-web-library`** | 增量新增平台一级「资料库」整页与 `@` 触发器（不覆盖上游原生 `documentPreviews`） | 客户端：`slots`（`main` 主面板 `library` + `sidebar.panellist` `order: -20` 侧栏「资料库」入口）、`sidebarRight`（从资料库一键唤起 Univer 办公预览编辑或非办公轻量预览）、`inputTriggers.registerSource`（支撑对话框 `@` 检索选择）、全库/目录/文件三级问答范围弹窗、`layout`、`locale`；<br>宿主：`connection.fetch.register`（`/api/dsh-web-library/*`），全开放映射 `/home/dsh/工作空间` 多级目录树、按已启用数字员工幂等实建专属一级目录并执行定时（`30m`）与回合后归整 | 彻底移除 `OnlyOffice`、`dsh-office-kit`、团队共享空间及平台自研页内富文本/表格编辑器（物理删除 `DocumentPage` / `RichMarkdownEditor` / `SpreadsheetEditor` / `reactShim`），专注提供**与 `/home/dsh/工作空间` 全开放同源的纯个人多级层级文件管理与问答挂载**；`.xlsx / .csv / .tsv / .docx / .pptx / .univer` 由 `dsh-univer-office@0.6.2` 侧栏独家接管并自动防抖回存原文件，`.pdf / .md / 图片 / 代码` 由上游内置 `ui-sidebar-documentpreview` 轻量预览。 | 核对 `sidebar.panellist` 排序权重、`sidebarRight.openResource` 资源地址格式及 `inputTriggers.registerSource` 签名。 |
| **`dsh-web-market`** | 整页顶替 `ui-plugin-manager`、`ui-plugin-market` 及 `ui-agent-preset`，并承担全栈业务应用运行期免重启热挂载 | 客户端：`slots`（`main` 主面板 + `sidebar.panellist` `order: -10`「工具箱」入口及动态业务应用导航项 + `conversation.hero.agentPreset` + `conversation.session.header.actions` + `conversation.chat.node`［`dsh-turn-speaker`］+ 输入框上方范围/引用条带 + `conversation.input.left`）、`uiConversation`、`sessions`（含左侧会话栏「删除会话」）、`uiWorkspace`、`remote`、`locale`；<br>宿主：`agentPresets.register()`、`mcpManager.register()`、`/opt/dsh-web/host-token.mjs`、`$DSH_HOME/skills/`（含默认开启内置 `skill-platform-help`）、`$DSH_HOME/custom-presets/`、`/api/dsh-web-market/*` | 渲染「工具箱」整页（**能力广场**［数字员工 / 技能 / 扩展工具连接器 / 11 款纯离线工作台插件 / 内网软件源只读目录］+ **我的工坊**［一句话生成配置、组装数字员工、上传复合技能、接入连接器探活、申请上架］）；底栏明面提供 `上传文件` · `资料库`（全库/目录/多选文件）· `网页操作` · `技能与工具`；`presets.mjs` 统一收口 `tool-web` 为 `{ fetch: true, search: false }`，提示智能体在对应数字员工专属文件夹下产出交付物；全员默认开启内置图文答疑技能 `skill-platform-help`；免重启热挂载/移除已授权全栈业务应用；承载三幕式数字员工「样式一」抬头、输入框顶部范围/引用条带与左侧栏「删除会话」。 | 核对 `agentPresets.register`、`tool-web` 配置项、`conversation.*` 槽位参数、`uiConversation.events.register` 与动态 `slots.register` 注销句柄。 |
| **`dsh-web-nav`** | 一对一顶替 `ui-settings-account`、`ui-settings-general` 及 `sidebar.brand.name` | 客户端：`slots`（`sidebar.brand.name`、`sidebar.settings`、`settings.launcher`、`settings.section`「账户 / 偏好设置」两栏、`settings.general.item` 精选偏好槽位）、`theme`（`ctx.theme.getTheme / setTheme('light' \| 'dark')`）、`configForms`、`locale`、`connection`、`shortcuts` | 原生渲染侧栏品牌名与左下角身份片（配管理员直达 `/ops` 快捷入口），收敛清理样式与词条覆盖（清退小鲸鱼徽标、未发言草稿行及无桌面英文警告）；个人设置弹窗移除「自动登录凭据」，仅保留 **「账户」**（展示员工工号与去重岗位、重启实例、退出登录）与 **「偏好设置」**（接管 `appearance` 槽位仅保留 `浅色 \| 深色` 二选一，并新增直白 **「对话可视化卡片」** `全量/标准/精简/关闭` 配置对接 `/api/dsh-genui/prompt`）。 | 核对 `sidebar.brand.name` / `sidebar.settings` / `settings.section` / `settings.general.item` 与 `@deepseek-ai/dsh-client-ui-theme` 的 `ctx.theme` 服务接口。 |
| **`dsh-web-browser-sidebar`** | 一对一顶替 `ui-sidebar-browser`（`@deepseek-ai/dsh-client-ui-sidebar-browser`） | 客户端：`sidebarRight`、`sidebarRightTabs.register`、`slots`（`sidebar.right.pane.tab` 及其 `.title`）、`defineStore`、`locale`；<br>宿主：`connection.fetch.register`（`/api/dsh-web-browser/*` 读取关键帧状态及登录页暂停期 CDP 实时交互转发 `/interact/{frame,event,resume}`） | 默认呈现在右侧栏的只读「网页操作」实况面板（`LivePanel`），展示全中文步骤标题与交互前精准红框关键帧；**当 `browser-gate.mjs` 检测到目标页为登录页并进入 `waiting_user_login` 暂停态时，自动切换为 CDP 实时交互投屏手登模式**（转发鼠标点击/滚轮/键盘输入至本容器 Chromium，零按键日志落盘，配 **「我已登录，继续任务」** 按钮恢复只读审计态）。 | 对照新版本 `dsh-client-ui-sidebar-browser` 的 `sidebarRightTabs` 注册协议与右侧栏页签上下文注入参数。 |
| **`dsh-web-entry-menu`** | 一对一顶替 `entry-customization`（`@deepseek-ai/dsh-client-ui-entry-customization`） | 客户端：空动作占位（不向 `sidebar.panellist.actions` 注册条目） | 使上游 `SidebarRoot` 自动隐藏冗余「更多」按钮，将资料库、工具箱与已授权业务应用直接平铺于左侧栏。 | 对照新版本 `SidebarRoot` 对 `sidebar.panellist.actions` 空列表的判定逻辑。 |
| **`dsh-web-default-model`** | 一对一顶替 `agent-default-model` | 宿主：`ctx.provide('agentDefaultModel', { currentSelection, saveSelection })` | 将默认模型固定指向 `intranet` 网关与平台唯一逻辑模型 `dsh-default`（「渝电光明」），对员工隐藏模型与深度思考选择器。 | 核对上游 `agentDefaultModel` 服务接口是否增减方法或字段。 |

---

## 三、启动补丁宿主件、影子包与容器守护进程（`deploy/instance/`）

| 组件 | 挂载位置 | 职责说明 | 升级上游 DSH 时核对点 |
| --- | --- | --- | --- |
| **`admin-patch.mjs`** | `start.sh` 生成 `/tmp/dsh-admin.patch.yml` 与 `/tmp/dsh-headless.patch.yml` | 注入 `llm-pi-ai` 内网唯一逻辑模型配置、保留上游内置 `ui-sidebar-documentpreview` 与 `ui-sidebar-files` 预览文件树能力、禁用下方两类上游插件、清空 `plugin-manager.fallbackRegistries`、挂载宿主插件。 | 核对 `llm-pi-ai` 配置结构及 `dsh web --patch` CLI 行为。 |
| **`host-token.mjs`** | `/opt/dsh-web/host-token.mjs` | 单点封装读取宿主级 `globalThis[Symbol.for('dsh.hostHubToken')]`（对智能体子进程不可见）。 | 核对 `start.sh` 注入全局 Symbol 的时机与键名。 |
| **`dsh-web-activity.mjs`** | `admin-patch` insert | 检查 `ctx.agents.list()` 中运行态任务，每 `30s` 向 Hub 上报活跃，配合 `8h` 空闲回收与常驻保活策略防止误停。 | 核对 `ctx.agents.list()` 条目结构。 |
| **`dsh-web-mcp.mjs`** | `admin-patch` insert | 注册平台 `platform` MCP（`whoami`、`library_search_chunks`、`library_read_document`），并按需启停受控 `browser` MCP（`:8931`）。 | 核对 `mcpManager.register` 与 `mcpManager.watch` 协议。 |
| **`dsh-web-compat.mjs` + `dsh-web-compat-dom.js` + `build-compat-bundle.mjs`** | `admin-patch` insert（首位注入）+ `Dockerfile` 构建期打包 + `community-bundles.py` 复用于 Univer Viewer | **企业旧内核 Chromium（如国网安全浏览器 / 奇安信可信浏览器 / 麒麟 Chromium）零侵入兼容层**：镜像构建期用官方 `core-js-builder`（`core-js/actual`、`targets: { chrome: '88' }`）生成经 Test262 验证的 ES2022–ES2026 标准垫片，拼合 `dsh-web-compat-dom.js`（规范 `AbortSignal.any/timeout/abort/throwIfAborted/reason`、纯 HTTP `crypto.randomUUID` 与 `pdf.js` Blob Module Worker 垫片透传）并清理构建依赖零残留；运行期经 `webServer.register` 暴露同源不可变缓存静态包 `/dsh-compat/polyfill.js`，经 `webserver/index-inject` 在 `<head>` 首位仅注入 ~600B 能力探测脚本（现代浏览器零请求直通，旧内核命中缺失时同步阻塞加载并复用于 Univer Viewer iframe）。 | 升级 DSH 时复核上游客户端与 PDF Worker 新增的现代 ES/Web API、`core-js-builder` 版本及 `webserver/index-inject` 签名。 |
| **`dsh-web-recover.mjs`** | `admin-patch` insert | 宿主侧经 `connection.fetch.register` 暴露 `GET /api/dsh-web-recover/ping` 轻心跳，客户端注入防抖无感看门狗：自动剥离地址栏 `?redirects=1`；每 `15s` 以 `redirect: 'follow'` 探测同源 `/user/<name>/api/dsh-web-recover/ping`（顺带续期 OAuth 会话），连续 `≥ 3` 次网络错误才显示顶部非阻塞弱提示条（恢复即隐、绝不强刷），仅连续 2 次（`2s` 二次确认）确认回落至 `/hub/user/`、`/hub/spawn`、`424` 或 `/hub/login`、`/isc_sso/`、`401/403` 时才触发恢复跳转。 | 核对 `webserver/index-inject` 与 `connection.fetch.register` 事件/接口签名。 |
| **`dsh-web-branding.mjs`** | `admin-patch` insert | 经 `webserver/index-inject` 注入国网绿主题变量并统一页面 `<title>` 为 `DSH_PRODUCT_NAME`。 | 核对 `webserver/index-inject` 事件签名。 |
| **`dsh-web-workspace.mjs`** | `admin-patch` insert | 固定单一默认工作空间 `/home/dsh/工作空间`（无 `YYYY-MM` 日期层，按数字员工自动建夹，内置 `/opt/dsh-web/templates/` 标准母版供专员技能使用），提供会话删除接口 `POST /api/dsh-web-workspace/delete-session` 与定时归整支撑。 | 核对 `[data-sidebar-workspace-header]` 属性及 `connection.fetch.register` 接口。 |
| **`dsh-official-bundles-shim/`** | Dockerfile 覆盖 `@deepseek-ai/dsh-official-bundles` | 将指向 GitHub 的 `OFFICIAL_ON_DEMAND_CATALOG` 置空，其余具名导出原样转发上游包。 | 升级 DSH 时核对 `@deepseek-ai/dsh-official-bundles` 导出项。 |
| **`fulfill-plugins.sh`** | `start.sh` 在 `dsh web` 启动前执行 | 向平台拉取本人已授权业务应用与启用插件清单，幂等装卸至个人 `web` profile。 | 核对 `dsh plugin --profile web add -w` / `remove` CLI。 |
| **`audit-watch.mjs`** | 容器后台常驻 | 监听 `~/.dsh` 下 `.jsonl` 与 `.jsonl.zstd` 会话文件，按轨迹粒度脱敏上报平台 `/api/audit`。 | 核对会话持久化格式（当前为 `session.v4.jsonl.zstd`）。 |
| **`front-proxy.cjs` + `browser-gate.mjs` + `playwright-mcp.json`** | 容器 `:8888` 与 `:8931/:9222` | 受控 Chromium 挂载个人持久会话目录 `/home/dsh/.dsh/browser-profile`（平台零口令存储）；硬阻断访问 `/services/platform/ops`、`/api/admin/*`、`/hub/admin` 防反控；单次超时 `~22s` 存活不强杀；**检测到登录页（`login/sso/oauth/authorize/cas` 或可见密码框）自动进入 `waiting_user_login` 暂停态，配合 `dsh-web-browser-sidebar` 开启 CDP 实时交互投屏手登，收到 `/resume` 后恢复只读红框关键帧审计**。 | 核对 `@playwright/mcp` 参数、CDP Screencast/Input 接口及 Streamable HTTP 载荷结构。 |

---

## 四、上游插件禁用与保留边界（`admin-patch.mjs`）

- **`internetOnly`（19 项，强依赖公网必关）**：`deepseek-account`、`llm-deepseek-account`、`llm-deepseek`、`deepseek-llm-api-extensions`、`ui-settings-account`、`ui-account-notifications`、`web-search-deepseek`、`web-deepseek-api`、`tool-web`、`ui-settings-web-search`、`forge`、`forge-github`、`forge-session`、`forge-panel`、`webhook-github`、`otel`、`session-telemetry-otel`、`session-log-deepseek`、`plugin-package-inventory-deepseek`。
- **`platformManaged`（由平台自有组件接管、与 Univer 冲突或内网去开发者化停用）**：`office-kit`、`skill-office`（与 `presets.mjs` 中剥离的 `tool-office` 一并停用，办公预览编辑与 AI 工具统一归口 `dsh-univer-office@0.6.2`）、`ui-plugin-manager`、`ui-plugin-market`（与 `presets.mjs` 中剥离的 `tool-plugin-manager`、`tool-plugin-market` 一并停用，防止绕过平台目录私改 `web` profile）、`ui-agent-preset`、`ui-model-selection`、`preset-ptc`、`preset-minimal`、`preset-cordis`、`ui-schedule`（与 `presets.mjs` 中剥离的 `tool-schedule` 一并停用，外部定时与事件唤醒统一走平台 `/api/automation/trigger`）、`ui-settings-general`、`ui-settings-plugins`、`ui-settings-plugin-inventory`、`ui-settings-shell`、`ui-settings-agent-loop`、`ui-settings-subagent`、`ui-permission`、`ui-settings-session-log`、`ui-sidebar-browser`、`entry-customization`、`agent-default-model`、`directory-picker`、`ui-directory-picker-browse`、`ui-directory-picker-native`、`ui-settings-models`、`ui-open-in-app`、`ui-message-feedback`、`message-feedback`、`command-feedback`、`ui-brand-official`、`product-analytics`、`experimental-liveshare`、`ui-plugin-recommendations`、`plugin-recommendations`、`ui-creation-recommendations`、`experimental-cot-translation-bundle`、`experimental-ralph-bundle`。
- **必须保留的核心与非办公轻量预览项**：`api-remotes`、`remote-access`、`ui-settings`、`ui-theme`、`plugin-market`、`preset-standard`、**`ui-sidebar-documentpreview` + `ui-sidebar-files`（承接 `.pdf / .md / .txt / 图片 / 代码` 轻量预览与右侧文件树；办公文件 `.xlsx / .csv / .tsv / .docx / .pptx / .univer` 由 `dsh-univer-office@0.6.2` 扩展级标签页独家接管）**。

---

## 五、能力目录中的 11 款纯离线工作台插件（单一清单源 `deploy/plugins-manifest.json`）

上游官方可选 bundle（`market-bundles.py`，已清退 7 个无用实验包）与精选纯离线社区/内网定制 DSH 插件（`community-bundles.py`）及平台目录种子（`catalog.py`）统一从 **`deploy/plugins-manifest.json`** 读取定义、职责域、表面占用声明、本地定制包路径与内网净化规则（升级 `@deepseek-ai/dsh` 或增删插件仅需改此一处）：

- **默认开启（9 项纯离线通用办公、对话增强与内网认证插件）**：**`dsh-univer-office@0.6.2`**（内网去水印同源定制包，位于 `deploy/instance/vendor-plugins/dsh-univer-office-0.6.2.tgz`，构建期注入 JupyterHub `/user/<username>` 子路径与 HTTPS→WSS 适配、`.xlsx/.csv/.tsv/.docx/.pptx` 透明缓存直开与 `headRev` 自动防抖回写原文件、工作树合入自动同步标准交付物、禁用公网遥测并对接 `/usr/bin/chromium`）、**`dsh-sgcc-sso-auth@1.0.0`**（内网定制包，位于 `deploy/instance/vendor-plugins/dsh-sgcc-sso-auth-1.0.0.tgz`，在对话框输入栏提供「内网账号」安全密码登录弹窗，经本人隔离容器纯 API 完成国网重庆 ISC 统一认证与邮箱会话同步，状态共享于工作空间隐藏目录 `.sgcc-sso-state/`）、**`dsh-md-plus@0.6.2`**（纯离线对话排版增强与 Mermaid SVG 缩放导出，JupyterHub 子路径适配并屏蔽右下角常驻悬浮设置齿轮防遮挡右侧栏）、**`dsh-genui@0.3.4`**（构建期默认调为 `promptMode: plus` 全量、隐藏输入框 `✨` 按钮改由 `dsh-web-nav` 偏好设置接管，并将内置示例公网 CDN 图床替换为离线内联占位图）、`@deepseek-ai/dsh-experimental-session-titles-bundle`、`@deepseek-ai/dsh-experimental-session-search`、`dsh-message-rewind@1.4.1`、`@showin2333/dsh-plugin-share-image@1.1.3`（构建期去上游小鲸鱼与 `DeepSeek HARNESS` 字标，对齐「渝电光明」与青衡 `#006B5B` 品牌水印）、`meow-memory@0.33.4`（构建期预设 `promptLang: zh` 与 `privacy.enabled: true`，屏蔽首次建库裸露容器路径及改写 `cordis.patch.yml` 引导提示词，关闭已停用设置槽位轮询、覆盖全量 `/meow-memory/*` 子路径，并重构为青衡一体化记忆反思/注入折叠卡片，剥离 `turn-tail` 底部三按钮与 `dsh-turn-speaker` 抬头并在底部提供可展开「执行明细」与快捷收起）。
- **放能力广场按需开启（2 项特定文种与脱敏专项插件）**：`gongwen-skill@2.17.0`（构建期剥离与官方数字员工及 Univer 冲突的私注 `gongwen-writing` 预设，聚焦 GB/T 9704 版式体检修复与红字留痕，并全量离线化 `netcheck/update_cmds/font_cmds/_legacy/helpers/policy_cmds/fact_check` 公网调用）、`dsh-mask@0.2.29`（默认覆盖 `messages + tools` 双面脱敏，并将 `/mask restore` 落点收敛至用户工作空间可访问目录）。
- **已退役清退项（随 `retired_builtin_ids` 自动从存量库与实例卸载）**：`dsh-office-kit`、`dsh-deepread`、`dsh-markdown-editor-typora`、`dsh-notify-me`、`dsh-drawai`、`dsh-file-review`、`dsh-agent-compare`、历史退役的 `dsh-office-tools`、`dsh-excel-chat`、`@tt-a1i/archify-dsh`、`dsh-context`、`mcp-office-toolkit`、`mcp-enterprise-utils`、原 8 名纯文字提示词 `preset-*` 空壳专员、12 项重复 `skill-*` 空壳文本卡，以及 7 个无用官方 `dsh-experimental-*` / `dsh-personalized-recommendations` 包。

---

## 六、插件准入与防撞车六维审查规约（`P-CHECK-1` ~ `P-CHECK-6`）与正交关系总表

凡后续向底座新增、升级或合入任何工作台插件（`category = "plugin"`）或系统必须件，**必须逐项通过以下六维正交审查并写入 `deploy/plugins-manifest.json` 接受 `repo-check.py` 与契约测试硬门禁校验，严禁未经核验直接入库**：

1. **`P-CHECK-1` 能力域唯一与存量冲突清零（Capability Orthogonality）**：每一细分能力域全平台只立**唯一主责插件**（`capability_domain` 全局唯一）；若上游 `@deepseek-ai/dsh` 内核或历史目录存在同类组件，必须在 `admin-patch.mjs`、`presets.mjs` 或 `retired_builtin_ids` 中同步禁用或清退，严禁新旧双轨并存。
2. **`P-CHECK-2` 前端槽位、浮层层级与品牌一致性（UI Slot, Z-Index & Brand Coherence）**：核清 `dsh.client.inject`（自动剥离已停用的 `ui-plugin-manager` / `ui-settings-plugins`）、独占槽位（如 `conversation.chat.node#<key>`、右侧栏预览后缀 `exts`）、输入栏按钮（仅允许业务直白入口，禁塞晦涩模式开关）、全局 `position: fixed` 浮层（严禁在右下角挂载高 `z-index` 常驻按钮遮挡右侧栏 Univer 或网页操作面板），且弹窗与导出长图严禁回显上游小鲸鱼徽标或 `DeepSeek HARNESS` 字标。
3. **`P-CHECK-3` JupyterHub 子路径与 HTTPS/WSS 同源适配（Subpath & TLS Safety）**：凡宿主注册 `webServer` / `connection.fetch` 路由且浏览器端发起请求，必须在源码原生适配 `/user/<username>` 子路径（标记 `"native_subpath"`）、走 `ctx.connection.rpc.call` 相对通道（标记 `"rpc_relative"`）或在 `community-bundles.py` 动态注入子路径前缀（标记 `"jhub_patched"`），且 WebSocket 在 `https:`/`wss:` 下严禁降级为 `ws:`。
4. **`P-CHECK-4` 智能体工具、技能与数字员工提示词零矛盾（Agent Tool/Skill/Preset Coherence）**：严禁工作台插件私自调用 `agentPresets.register()` 注入未受控数字员工或挂载已禁用工具（`tool-office`、公网 `web_search`、`tool-plugin-manager`、`tool-schedule`）；严禁向对话注入要求修改 `.dsh/profiles/` 配置文件或裸露 `/home/dsh/...` 容器路径的提示词；多技能协同须在系统提示词中明确「Univer 在线创作编辑」与「确定性脚本对账/金额验算/国标版式后处理」的正交分工。
5. **`P-CHECK-5` 100% 纯离线与零公网/遥测/外链图床泄漏（Zero Public Net & Telemetry）**：彻底清零遥测上报（`telemetry: false`、`telemetryEndpoint: ""`）、公网 DoH 解析、GitHub/PyPI 在线自检、在线字体拉取、公网搜索硬编码及提示词示例中的外部 CDN 图片链接，并剔除当前构建架构未落盘的异构 `optionalDependencies`。
6. **`P-CHECK-6` 单点清单结构化登记与自动化门禁校验（Manifest Ledger & Automated Gate）**：在 `deploy/plugins-manifest.json` 完整登记 `capability_domain`、`surfaces`（`ui_slots`、`http_routes`、`subpath_mode`、`agent_tools`、`commands`）与 `conflicts_resolved`，由 `tools/repo-check.py`（`R5`）与 `tests/unit/test_contracts.py` 每次自动核验零重复、零撞车。

### 现役 11 款工作台插件正交边界与联动关系总表

| 插件 ID | 唯一能力域（`capability_domain`） | 占用槽位 / 路由 / 工具面 | 与底座及其他插件的协同 / 互斥消解 |
| --- | --- | --- | --- |
| `dsh-univer-office@0.6.2` | `office-preview-edit-suite` | 右侧栏 `exts: univer/xlsx/csv/tsv/docx/pptx`；`/univer-api/*`、`/univer-viewer/*`、`/uf/*`（`jhub_patched` + WSS）；`univer_*` 工具与技能 | **办公文档预览即编辑唯一主责**；已关停上游 `office-kit`、`skill-office`、`tool-office` 及旧 `dsh-office-kit`；`.pdf/.md/.txt/图片/代码` 交上游 `ui-sidebar-documentpreview` 轻量预览；确定性核查脚本产出的 `.xlsx/.docx` 点开自动转入 Univer 预览精修 |
| `dsh-sgcc-sso-auth@1.0.0` | `intranet-sso-mail-auth` | `conversation.input.left#dsh-sgcc-sso-auth-btn` + `#q-portal-host` 登录弹窗；`/api/dsh-sgcc-sso/*`（`native_subpath`） | **内网统一认证与邮箱纯 API 会话同步唯一主责**；口令仅在本人隔离容器环境变量传递，会话共享于隐藏目录 `.sgcc-sso-state/` 供 `preset-intranet-mail`（`sgcc-intranet-mail`）复用，与受控浏览器网页手登互不冲突 |
| `dsh-md-plus@0.6.2` | `markdown-diagram-code-enhance` | DOM 监听 `.md-code-block` 与 Markdown `table`；`/dsh-md-plus/*-runtime.js`（`jhub_patched`） | 负责 `MarkdownText` 内的 Mermaid 流程图渲染缩放导出、长表冻结复制与 JSON/CSV/日志/Diff 语义块；与 `dsh-genui`（`schemaJson` 块）分段正交互补；已屏蔽右下角常驻悬浮设置钮防遮挡右侧栏 |
| `dsh-genui@0.3.4` | `inline-interactive-data-cards` | `conversation.chat.node#assistant-step`（保留内置思考流与图片槽位）；`/api/dsh-genui/prompt`、`/dsh-genui/runtime.js`（`jhub_patched`） | 负责 `schemaJson` 交互式图表看板与表单卡片；底栏 `✨` 按钮强制隐藏，档位统一归口 `dsh-web-nav`「设置 → 偏好设置」；非 `schemaJson` 段落原样交 `MarkdownText` + `dsh-md-plus` 渲染 |
| `@deepseek-ai/dsh-experimental-session-titles-bundle` | `session-title-generation` | 宿主事件生成多轮动态标题 | 自动禁用上游单首句 `session-title-llm`，为左侧会话栏（含 `dsh-web-market` 按时间/按员工分组视图）提供准确议题标题 |
| `@deepseek-ai/dsh-experimental-session-search` | `session-history-search` | 隔离作用域 `:memory:` SQLite；`session_query` 工具 | 专管**跨历史会话原始问答全文检索**；与 `dsh-web-library`（查资料库文档）及 `meow-memory`（查提炼后的长期偏好/术语记忆）三者检索数据源严格正交 |
| `dsh-message-rewind@1.4.1` | `message-edit-and-rollback` | `conversation.chat.node#user`、`shell.overlay#message-rewind.dialog`；`/message-rewind/*`（`rpc_relative`） | 专管**用户消息行**重新编辑与会话回滚分叉；与占助手消息行的 `dsh-genui` / `dsh-plugin-share-image` 及轮次顶部的 `dsh-turn-speaker` 互不重叠 |
| `@showin2333/dsh-plugin-share-image@1.1.3` | `conversation-share-image` | `conversation.chat.assistant-actions#share-image-message`、`shell.overlay#share-image-preview` | 挂载于助手回复底部操作条（上游 `ui-message-feedback` 已禁用无拥挤），导出长图已替换为「渝电光明」青衡品牌水印 |
| `meow-memory@0.33.4` | `cross-session-personal-memory` | 隐藏折叠哨兵 `conversation.composer.dock` / `session.header.actions`；`/meow-memory/*`（`jhub_patched`）；`memory_*` 工具；`/dream`、`/meow-trust` 命令 | 专管个人隔离空间跨会话偏好与高频术语沉淀；已预设 `promptLang: zh` 与 `privacy.enabled: true`，消除首次引导容器路径泄漏与停用设置页轮询，并重构为青衡一体化折叠卡片（剥离 `turn-tail` 底部三按钮与 `dsh-turn-speaker` 抬头，底部提供可展开「执行明细」与快捷收起） |
| `gongwen-skill@2.17.0`（按需） | `gbt9704-gongwen-compliance` | 纯宿主 `gongwen` 工具与 `gongwen-skill` 技能（`drop_client: true`） | **专项后处理与合规审校工具**：仅用于 GB/T 9704 版式检查修复、版头版记注入与红字修订留痕；已剥离私注 `gongwen-writing` 预设与全部公网调用，不抢夺 `preset-doc-publisher` 与 Univer 日常创作主通道 |
| `dsh-mask@0.2.29`（按需） | `pre-llm-pii-masking` | 宿主 `agent/pre-step` 与 `tools/post-execute` 拦截器；`mask_test` 工具；`/mask` 命令 | **模型入站前敏感个人信息正则脱敏**；与上游 `ui-secret-mask`（仅前端界面气泡密钥显示打码）一前一后互补；还原文件落入用户工作空间可访问目录 |
