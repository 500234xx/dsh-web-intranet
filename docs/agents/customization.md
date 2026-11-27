# 上游 DSH 定制形态与升级维护账本

对上游 `@deepseek-ai/dsh`（当前锁定 `0.2.2-rc.2`，见 `deploy/instance/Dockerfile`）的一切定制严守三种合法形态，**严禁直接修改 `node_modules` 内的上游构建产物（零文件手术）**。未来升级上游 DSH 版本时，按本账本逐项核对即可完成适配。

## 一、三种合法定制形态

1. **一对一插件替换（首选）**：要改上游插件 A 的界面或行为 → 在 `admin-patch.mjs` 将 A 设为 `disabled: true`，编写自有插件 `dsh-web-*` 注册同一槽位或同名服务顶替。
2. **声明式减法（`disabled: true`）**：内网不可用或由平台统一接管的上游插件，在 `admin-patch.mjs` 中声明禁用，使其根本不被加载。
3. **增量挂载（`insert` / 影子包解析）**：新增平台宿主插件经 `--patch` 的 `insert` 注入；确无 Cordis 配置口的纯常量模块（仅官方按需目录一处），利用 Node 就近模块解析放置转发影子包。

---

## 二、系统必须件维护表（`DSH_PLUGINS` 预装 6 件）

位于 `deploy/instance/plugins/`，随实例启动由 `preinstall-plugins.sh` 装入 `web` profile，属于平台骨架，不进入工具箱目录卡片，用户不可卸载：

| 自有插件包 | 顶替或扩展的上游条目 / 包 | 消费或提供的上游契约 | 功能与跨模块联动 | 升级 `@deepseek-ai/dsh` 时核对点 |
| --- | --- | --- | --- | --- |
| **`dsh-web-library`** | 增量新增平台一级「资料库」整页与 `@` 触发器 | 客户端：`slots`（`main` 主面板 `library` + `sidebar.panellist` `order: -20` 侧栏「资料库」入口）、`inputTriggers.registerSource`（`@` 引用资料库）、`layout`、`locale`；<br>宿主：`connection.fetch.register`（`/api/dsh-web-library/*`），后台监听 `~/.dsh` 与工作区生成产物 | 在左侧栏「新对话」正下方固定渲染「资料库」一级导航，提供「最近与收藏 / 模板中心 / 我的空间（合一 AI 产出）/ 团队知识库」清晰结构；集成 `OnlyOffice` 实现 `.docx/.xlsx/.pptx` 页内原版多人实时协同编辑，集成 `Tiptap` 实现 `.md` 所见即所得富文本编辑与对比润色，支持一键针对团队知识库发起对话问答。 | 核对 `sidebar.panellist` 排序权重、`main` 面板切换协议及 `@deepseek-ai/dsh-client-ui-input-trigger` 的 `inputTriggers.registerSource` 签名。 |
| **`dsh-web-market`** | 整页顶替 `ui-plugin-manager`、`ui-plugin-market` 及 `ui-agent-preset` | 客户端：`slots`（`main` 主面板 + `sidebar.panellist` `order: -10`「工具箱」入口 + `conversation.hero.agentPreset` + `conversation.session.header.actions` + `conversation.chat.node`［`dsh-turn-speaker`］+ `conversation.input.left`）、`uiConversation`（`events.register` 在 `turn/start` 锚定发布说话人节点）、`sessions`、`uiWorkspace`、`remote`（须显式声明 `'remote.agentPresets'` 注入）、`locale`；<br>宿主：`agentPresets.register()`（返回 `unregister`）、`mcpManager.register()`（返回 `dispose`）、`$DSH_HOME/skills/`、`$DSH_HOME/custom-presets/`、`/api/dsh-web-market/*` | 渲染「工具箱」整页（**能力广场**［数字员工 / 技能 / 连接器组织授权可见与乐观更新启停］+ **我的工坊**［整页双栏防丢稿编辑器：一句话生成配置、组装数字员工、在线编辑/沙箱试运行复合技能并净化路径输出、接入连接器、必选组织范围申请上架］）；承载对话区**三幕式数字员工「样式一」体验**（新对话 `3×3` 无框席位与引导词 → 锁定后会话顶栏收敛为 `22px` 无框浅灰只读标注［窄屏自动让位］+ 每轮 AI 回复正上方 `dsh-turn-speaker` 渲染 `24×24px` 专员头像与名称/职责短签［已清退 `conversation.chat.turnTail` 的重复 `ReplyBadge`］→ 输入框底栏按 `sessionKey` 隔离的中性 `q-tag` 装备胶囊）及左侧栏「按员工 / 按时间」会话分组；严格保留上游 `.widthHandle` 左右列宽拖拽热区与顶部「对话 \| 轨迹」切换栏不干预。 | 核对 `agentPresets.register` 的 `isolate` 校验、`conversation.hero.agentPreset` / `conversation.session.header.actions` / `conversation.chat.node` / `conversation.input.left` 槽位参数、`uiConversation.events.register`（`turn/start` 与 `anchorSeq` 排在 `turn-process` / `assistant-step` 之前）、`uiWorkspace.startSession` 返回 `void`（须订阅 `sessions.list` 待主视图 `blank` 会话就绪后再调 `remote.agentPresets.select`）及 `sessions` 事件（`agent-preset/selected`、`agent-preset/locked`）。 |
| **`dsh-web-nav`** | 一对一顶替 `ui-settings-account`、`ui-settings-general` 及 `sidebar.brand.name` | 客户端：`slots`（`sidebar.brand.name` 左上角品牌位、`sidebar.settings` 设置壳层、`settings.launcher` 窄栏自适应身份片、`settings.section`「账户 / 自动登录凭据 / 偏好设置」三栏、`settings.general.item` 精选偏好槽位）、`configForms`、`locale`、`connection`、`shortcuts` | 原生渲染侧栏品牌名与左下角身份片（配管理员直达 `/ops` 快捷入口），单一事实源收敛宿主侧精确清理样式（清退小鲸鱼徽标、冗余工作区头与未发言草稿行，绝不触碰 `.widthHandle` 与「对话 \| 轨迹」栏）；接管个人设置弹窗为「账户」、「自动登录凭据」（`order: -5`，单向只写口令保险箱）与「偏好设置」（精选 6 项）。 | 核对 `sidebar.brand.name` / `sidebar.settings` / `settings.section` / `settings.general.item` 槽位契约及 `settings` 词典键集。 |
| **`dsh-web-browser-sidebar`** | 一对一顶替 `ui-sidebar-browser`（`@deepseek-ai/dsh-client-ui-sidebar-browser`） | 客户端：`sidebarRight`、`sidebarRightTabs.register`、`slots`（`sidebar.right.pane.tab` 及其 `.title`）、`defineStore`、`locale`；<br>宿主：`connection.fetch.register`（`/api/dsh-web-browser/*` 读取本容器关键帧与运行状态） | 彻底退役自由地址栏与 `noVNC` 远程桌面 iframe，改为只读「网页操作」实况面板，实时轮询网页自动操作的执行步骤日志与高亮关键帧截图（标签页隐藏自动暂停轮询，支持键盘与 `Esc` 关闭大图）。 | 对照新版本 `dsh-client-ui-sidebar-browser` 的 `sidebarRightTabs` 注册协议与右侧栏页签上下文注入参数。 |
| **`dsh-web-entry-menu`** | 一对一顶替 `entry-customization`（`@deepseek-ai/dsh-client-ui-entry-customization`） | 客户端：空动作占位（不向 `sidebar.panellist.actions` 注册条目） | 使上游 `SidebarRoot` 自动隐藏冗余且易弹空白框的「更多」按钮，将资料库、工具箱与已授权业务应用直接平铺于左侧栏，彻底清除公网「浏览更多插件」与开发者「创建你的插件」。 | 对照新版本 `SidebarRoot` 对 `sidebar.panellist.actions` 空列表的判定逻辑。 |
| **`dsh-web-default-model`** | 一对一顶替 `agent-default-model` | 宿主：`ctx.provide('agentDefaultModel', { currentSelection, saveSelection })` | 将默认模型固定指向 `intranet` 网关与平台唯一逻辑模型 `dsh-default`（「信通千问」），配合 `admin-patch.mjs` 禁用 `ui-model-selection` 对员工隐藏模型与深度思考选择器（同时显式 `insert` 供 `headless` 模式使用）。 | 核对上游 `agentDefaultModel` 服务接口是否增减方法或字段。 |

*注：上述前端插件共享 `deploy/instance/ui-kit/`（`@dsh-web/ui` 青衡设计系统，通过 `deploy/instance/plugins/build.mjs` 在构建期经 `esbuild` 打入各插件 `lib/client.js`，通过 `--dsw-alias-*` 映射上游宿主主题，零运行时跨包耦合、零上游文件修改；其中 `Avatar` 组件严格保证 `kind` 与 `size` 正交叠加，`kind="employee"` + `size="sm"` 必须渲染为 `24×24px` 圆角 `6px`；上游 `.widthHandle` 列宽拖拽热区与 `ui-trajectory` 会话「轨迹」页签原样保留不干预）；`deploy/instance/plugins/dsh-web-sample` 仅留作业务应用开发参考脚手架，不在 `DSH_PLUGINS` 默认预装名单内。*

---

## 三、启动补丁宿主件、影子包与容器守护进程（`deploy/instance/`）

| 组件 | 挂载位置 | 职责说明 | 升级上游 DSH 时核对点 |
| --- | --- | --- | --- |
| **`admin-patch.mjs`** | `start.sh` 生成 `/tmp/dsh-admin.patch.yml`（`dsh web --patch`）与 `/tmp/dsh-headless.patch.yml` | 注入 `llm-pi-ai` 内网唯一逻辑模型配置、保留上游 `preset-standard` 完整插件树（不在补丁层覆写其 `config`，由 `dsh-web-market` 本地化为「通用助手」）、禁用下方两类上游插件（含 `ui-schedule`、模型选择器与多余内置开发者预设）、清空 `plugin-manager.fallbackRegistries`、挂载宿主插件与 `headless` MCP 补位表（`DSH_HEADLESS_INSERTS`）。 | 核对 `llm-pi-ai` 配置结构、`preset-standard` 配置项及 `dsh web --patch` / `dsh headless --patch` CLI 行为。 |
| **`dsh-web-activity.mjs`** | `admin-patch` insert | 检查 `ctx.agents.list()` 中是否有 `status === 'running'` 任务，每 30s 向 Hub 上报活跃，防止长任务中途被空闲回收。 | 核对 `ctx.agents.list()` 条目结构。 |
| **`dsh-web-mcp.mjs`** | `admin-patch` insert | 启动时通过 `ctx.mcpManager.register` 注册平台 `platform` MCP（`whoami`、`library_search_chunks`、`library_read_document`、`library_list_templates`），并提供按需启停受控 `browser` MCP（`:8931`）能力，避免无头浏览器工具常驻污染纯文本会话。 | 核对 `mcpManager.register` 返回的注销句柄与 `mcpManager.watch` 协议。 |
| **`dsh-web-recover.mjs`** | `admin-patch` insert | 订阅 `webserver/index-inject` 向页面注入 4s 轮询看门狗，实例停止或重启时展示恢复蒙层并自动跳回就绪后的实例。 | 核对 `webserver/index-inject` 事件签名。 |
| **`dsh-web-branding.mjs`** | `admin-patch` insert | 经 `webserver/index-inject` 注入国网绿主题变量并把页面 `<title>` 及左上角品牌文案统一收敛为 `DSH_PRODUCT_NAME`（默认「信通千问」）。 | 核对 `webserver/index-inject` 事件签名与注入表结构。 |
| **`dsh-web-workspace.mjs`** | `admin-patch` insert | 配合 `start.sh` 固定单一默认工作空间（`/home/dsh/工作空间`，维护 `YYYY-MM/<中文项目名>/`、`知识收件箱/`、`README.md` 静默归档结构并平滑升级未改动的旧版默认 `AGENTS.md`：日常问答禁无故预读 `README.md`/`示例项目`，禁向用户输出 `/home/dsh/...` 路径，统一表述为「资料库 → 我的空间」）与禁用多工作区选择器，经 `connection.fetch.register` 暴露 `/api/dsh-web-workspace/*` 工作空间文件接口。 | 核对 `[data-sidebar-workspace-header]` 属性及 `connection.fetch.register` 接口。 |
| **`dsh-official-bundles-shim/`** | Dockerfile 覆盖 `dsh-plugin-manager/node_modules/@deepseek-ai/dsh-official-bundles` | 将指向 GitHub 的 `OFFICIAL_ON_DEMAND_CATALOG` 置空，其余具名导出原样转发上游包；配合构建期 `market-bundles.py` 将官方可用可选包连依赖闭包打成 `.tgz` 同步进 Verdaccio 后删原目录。 | 升级 DSH 时核对 `@deepseek-ai/dsh-official-bundles` 是否新增导出项。 |
| **`fulfill-plugins.sh`** | `start.sh` 在 `dsh web` 启动前执行 | 向平台拉取本人已授权业务应用与启用声明（`/api/instance/market`），在应用启动前用 `dsh plugin --profile web add/remove` 自动挂载授权业务应用、卸载已撤销授权或已下架插件。 | 核对 `dsh plugin --profile web add -w` / `remove` CLI 与 `profiles/web/package.json` 结构。 |
| **`audit-watch.mjs`** | 容器后台常驻 | 监听 `~/.dsh` 下 `.jsonl` 与 `.jsonl.zstd` 会话文件并将采集游标持久化至 `~/.dsh/.audit-cursor.json`，提取 `header.agentPreset` / `agent-preset/selected` 作为会话 `preset_id`，按「轨迹」粒度解析 `user_input`、`assistant_step`、`tool/call`+`tool/result`、`approval`、`subagent` 与 `turn_end`，脱敏上报平台 `/api/audit`。 | 核对新版本会话持久化格式（当前为 `session.v4.jsonl.zstd`）及 `agent-preset/selected` 事件载荷。 |
| **`front-proxy.cjs` + `browser-gate.mjs`** | 容器 `:8888` 与 `:8931/:9222` | `:8888` 拦截历史 `/browser/*` 路由返回 `410 Gone`（`noVNC` 已退役），其余流量经 `:8889` `standaloneproxy` 转 `:3080`；`browser-gate.mjs` 在 `:8931` 按需唤醒 `--headless=new` 受控 Chromium（闲置 2 分钟 `120000ms` 自动销毁），拦截每次 Playwright `tools/call` 执行出站白名单校验、官方 `ISC_SSO` 登录页保险箱 CDP 隔离代填，以及红框+点击环关键帧截图落盘并归档至 `/api/audit/browser-frame`。 | 核对启动日志 `dsh web: http://...?token=...` 行格式及 `@playwright/mcp` Streamable HTTP 载荷结构。 |

---

## 四、上游插件禁用全表（`admin-patch.mjs`）

- **`internetOnly`（19 项，强依赖公网必关）**：`deepseek-account`、`llm-deepseek-account`、`llm-deepseek`、`deepseek-llm-api-extensions`、`ui-settings-account`、`ui-account-notifications`、`web-search-deepseek`、`web-deepseek-api`、`tool-web`、`ui-settings-web-search`、`forge`、`forge-github`、`forge-session`、`forge-panel`、`webhook-github`、`otel`、`session-telemetry-otel`、`session-log-deepseek`、`plugin-package-inventory-deepseek`。
- **`platformManaged`（由平台自有组件接管或内网去开发者化停用）**：`ui-plugin-manager`（由 `dsh-web-market` 整页接管）、`ui-plugin-market`、`ui-agent-preset`（由 `dsh-web-market` 三幕式数字员工接管）、`ui-model-selection`（收敛为唯一逻辑模型「信通千问」，对员工隐藏模型与思考挡位开关）、`preset-ptc`、`preset-minimal`、`preset-cordis`、`ui-schedule`（隐藏侧栏「自动化任务」入口，保持左侧四大固定导航纯净）、`ui-settings-general`（由 `dsh-web-nav` 一对一接管设置壳层与通用设置）、`ui-settings-plugins`、`ui-settings-plugin-inventory`、`ui-settings-shell`、`ui-settings-agent-loop`、`ui-settings-subagent`、`ui-permission`、`ui-settings-session-log`、`ui-sidebar-browser`（由 `dsh-web-browser-sidebar` 只读实况面板接管）、`entry-customization`、`agent-default-model`、`directory-picker`、`ui-directory-picker-browse`、`ui-directory-picker-native`、`ui-settings-models`、`ui-open-in-app`、`ui-message-feedback`、`ui-brand-official`、`product-analytics`、`experimental-liveshare`、`ui-plugin-recommendations`、`plugin-recommendations`、`ui-creation-recommendations`、`experimental-cot-translation-bundle`、`experimental-ralph-bundle`。
- **必须保留的核心项**：`api-remotes`（前端 Remote 服务桥，禁则白屏）、`remote-access`、`ui-settings`（配置镜像服务 `configForms`，供 `ui-theme`/`locale`/`ui-chat`/`ui-conversation`/`ui-shortcuts` 在通用设置内读写用户偏好）、`plugin-market`（宿主搜索服务）、`preset-standard`（本地化为默认保底「通用助手」）。

---

## 五、能力目录中的底座原生可选包

上游官方可选 bundle 经构建期 `market-bundles.py` 打成 `.tgz` 推入内网源（Verdaccio，`market-sync` 部署时同步），按组织可见范围进入能力目录供授权人员按需启用：

- **已同步内网源**：`@deepseek-ai/dsh-experimental-auto-review`（自动授权审查）、`@deepseek-ai/dsh-experimental-session-search`（跨会话搜索）。
- **待办池（包已在镜像或待内网化评估，暂不上架目录，见 `docs/specs/platform.md` 待办清单）**：语音输入（需内网 STT）、CUA、CoT 翻译、徽章技能、个性化推荐、档案、ralph、subagent-codex / claude-code 等。

升级上游 DSH 时核对点：`dsh-official-bundles` 各 `*_BUNDLES` 名单如有增减 → 同步 `market-bundles.py` 的收取/删除名单与本表。
