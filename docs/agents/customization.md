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
| **`dsh-web-market`** | 整页顶替 `ui-plugin-manager`、`ui-plugin-market` 及 `ui-agent-preset`，并承担全栈业务应用运行期免重启热挂载 | 客户端：`slots`（`main` 主面板 + `sidebar.panellist` `order: -10`「工具箱」入口及动态业务应用导航项 + `conversation.hero.agentPreset` + `conversation.session.header.actions` + `conversation.chat.node`［`dsh-turn-speaker`］+ 输入框上方范围/引用条带 + `conversation.input.left`）、`uiConversation`、`sessions`（含左侧会话栏「删除会话」）、`uiWorkspace`、`remote`、`locale`；<br>宿主：`agentPresets.register()`、`mcpManager.register()`、`/opt/dsh-web/host-token.mjs`、`$DSH_HOME/skills/`（含默认开启内置 `skill-platform-help`）、`$DSH_HOME/custom-presets/`、`/api/dsh-web-market/*` | 渲染「工具箱」整页（**能力广场**［数字员工 / 技能 / 扩展工具连接器 / 10 款纯离线工作台插件 / 内网软件源只读目录］+ **我的工坊**［一句话生成配置、组装数字员工、上传复合技能、接入连接器探活、申请上架］）；底栏明面提供 `上传文件` · `资料库`（全库/目录/多选文件）· `网页操作` · `技能与工具`；`presets.mjs` 统一收口 `tool-web` 为 `{ fetch: true, search: false }`，提示智能体在对应数字员工专属文件夹下产出交付物；全员默认开启内置图文答疑技能 `skill-platform-help`；免重启热挂载/移除已授权全栈业务应用；承载三幕式数字员工「样式一」抬头、输入框顶部范围/引用条带与左侧栏「删除会话」。 | 核对 `agentPresets.register`、`tool-web` 配置项、`conversation.*` 槽位参数、`uiConversation.events.register` 与动态 `slots.register` 注销句柄。 |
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
- **`platformManaged`（由平台自有组件接管、与 Univer 冲突或内网去开发者化停用）**：`office-kit`、`skill-office`（与 `presets.mjs` 中剥离的 `tool-office` 一并停用，办公预览编辑与 AI 工具统一归口 `dsh-univer-office@0.6.2`）、`ui-plugin-manager`、`ui-plugin-market`、`ui-agent-preset`、`ui-model-selection`、`preset-ptc`、`preset-minimal`、`preset-cordis`、`ui-schedule`、`ui-settings-general`、`ui-settings-plugins`、`ui-settings-plugin-inventory`、`ui-settings-shell`、`ui-settings-agent-loop`、`ui-settings-subagent`、`ui-permission`、`ui-settings-session-log`、`ui-sidebar-browser`、`entry-customization`、`agent-default-model`、`directory-picker`、`ui-directory-picker-browse`、`ui-directory-picker-native`、`ui-settings-models`、`ui-open-in-app`、`ui-message-feedback`、`ui-brand-official`、`product-analytics`、`experimental-liveshare`、`ui-plugin-recommendations`、`plugin-recommendations`、`ui-creation-recommendations`、`experimental-cot-translation-bundle`、`experimental-ralph-bundle`。
- **必须保留的核心与非办公轻量预览项**：`api-remotes`、`remote-access`、`ui-settings`、`ui-theme`、`plugin-market`、`preset-standard`、**`ui-sidebar-documentpreview` + `ui-sidebar-files`（承接 `.pdf / .md / .txt / 图片 / 代码` 轻量预览与右侧文件树；办公文件 `.xlsx / .csv / .tsv / .docx / .pptx / .univer` 由 `dsh-univer-office@0.6.2` 扩展级标签页独家接管）**。

---

## 五、能力目录中的 11 款纯离线工作台插件（单一清单源 `deploy/plugins-manifest.json`）

上游官方可选 bundle（`market-bundles.py`，已清退 7 个无用实验包）与精选纯离线社区/内网定制 DSH 插件（`community-bundles.py`）及平台目录种子（`catalog.py`）统一从 **`deploy/plugins-manifest.json`** 读取定义、本地定制包路径与内网净化规则（升级 `@deepseek-ai/dsh` 或增删插件仅需改此一处）：

- **默认开启（9 项纯离线通用办公、对话增强与内网认证插件）**：**`dsh-univer-office@0.6.2`**（内网去水印同源定制包，位于 `deploy/instance/vendor-plugins/dsh-univer-office-0.6.2.tgz`，构建期注入 JupyterHub `/user/<username>` 子路径与 HTTPS→WSS 适配、`.xlsx/.csv/.tsv/.docx/.pptx` 透明缓存直开与 `headRev` 自动防抖回写原文件、工作树合入自动同步标准交付物、禁用公网遥测并对接 `/usr/bin/chromium`）、**`dsh-sgcc-sso-auth@1.0.0`**（内网定制包，位于 `deploy/instance/vendor-plugins/dsh-sgcc-sso-auth-1.0.0.tgz`，在对话框输入栏提供「内网账号」安全密码登录弹窗，经本人隔离容器纯 API 完成国网重庆 ISC 统一认证与邮箱会话同步，状态共享于工作空间隐藏目录 `.sgcc-sso-state/`）、**`dsh-md-plus@0.6.2`**（纯离线对话排版增强与 Mermaid SVG 缩放导出，JupyterHub 子路径适配）、**`dsh-genui@0.3.4`**（构建期默认调为 `promptMode: plus` 全量并强制隐藏输入框 `✨` 按钮，改为在 `dsh-web-nav` 「设置 → 偏好设置」配置）、`@deepseek-ai/dsh-experimental-session-titles-bundle`、`@deepseek-ai/dsh-experimental-session-search`、`dsh-message-rewind@1.4.1`、`@showin2333/dsh-plugin-share-image@1.1.3`、`meow-memory@0.33.4`（构建期注入 JupyterHub 子路径适配与青衡一体化记忆反思/注入折叠卡片美化，剥离被错包进反思正文的 `turn-tail` 底部三按钮与 `dsh-turn-speaker` 抬头，并在卡片底部提供可展开「执行明细」与快捷收起）。
- **放能力广场按需开启（2 项特定文种与脱敏专项插件）**：`gongwen-skill@2.17.0`（构建期纯离线净化，将 `gongwen/cli/netcheck.py` 与 `update_cmds.py` 替换为零公网 DoH/GitHub 调用的离线安全实现）、`dsh-mask@0.2.29`。
- **已退役清退项（随 `retired_builtin_ids` 自动从存量库与实例卸载）**：`dsh-office-kit`、`dsh-deepread`、`dsh-markdown-editor-typora`、`dsh-notify-me`、`dsh-drawai`、`dsh-file-review`、`dsh-agent-compare`、历史退役的 `dsh-office-tools`、`dsh-excel-chat`、`@tt-a1i/archify-dsh`、`dsh-context`、`mcp-office-toolkit`、`mcp-enterprise-utils`、原 8 名纯文字提示词 `preset-*` 空壳专员、12 项重复 `skill-*` 空壳文本卡，以及 7 个无用官方 `dsh-experimental-*` / `dsh-personalized-recommendations` 包。
