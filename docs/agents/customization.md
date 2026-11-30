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
| **`dsh-web-library`** | 增量新增平台一级「资料库」整页与 `@` 触发器 | 客户端：`slots`（`main` 主面板 `library` + `sidebar.panellist` `order: -20` 侧栏「资料库」入口）、`inputTriggers.registerSource`（须在 `package.json` 的 `dsh.client.inject` 显式声明 `inputTriggers` 注入，支撑对话框 `@` 检索选择并挂载至输入框上方引用条带）、`layout`、`locale`；<br>宿主：`connection.fetch.register`（`/api/dsh-web-library/*`），后台递归扫描工作区各月度项目子目录生成产物（排除 `README.md`、`AGENTS.md` 与初始示例文件）归入「AI 对话产出」 | 在左侧栏「新对话」正下方固定渲染「资料库」一级导航（同级栏目图标对齐），提供「最近与收藏 / 模板中心 / 我的空间（合一 AI 产出）/ 团队知识库」清晰结构；集成 `OnlyOffice` 实现 `.docx/.xlsx/.pptx` 页内原版多人实时协同编辑（隐藏外层重复留言式「批注」入口，外层仅留「历史版本」），集成 `Tiptap` 实现 `.md` 所见即所得编辑、对比润色与自动递增版本及显式「恢复此版本」按钮；模板「复制并编辑」同步切左栏至「我的空间」，「用它起草」通知对话端替换未发草稿中的旧模板引用。 | 核对 `sidebar.panellist` 排序权重、`main` 面板切换协议及 `@deepseek-ai/dsh-client-ui-input-trigger` 的 `dsh.client.inject` 服务名与 `inputTriggers.registerSource` 签名。 |
| **`dsh-web-market`** | 整页顶替 `ui-plugin-manager`、`ui-plugin-market` 及 `ui-agent-preset`，并承担全栈业务应用运行期免重启热挂载 | 客户端：`slots`（`main` 主面板 + `sidebar.panellist` `order: -10`「工具箱」入口及动态业务应用导航项 + `conversation.hero.agentPreset` + `conversation.session.header.actions` + `conversation.chat.node`［`dsh-turn-speaker`］+ 输入框上方引用条带 + `conversation.input.left`）、`uiConversation`（`events.register` 在 `turn/start` 锚定发布说话人节点）、`sessions`（含左侧会话栏「删除会话」）、`uiWorkspace`、`remote`（须显式声明 `'remote.agentPresets'` 注入）、`locale`；<br>宿主：`agentPresets.register()`（返回 `unregister`）、`mcpManager.register()`（返回 `dispose`）、`/opt/dsh-web/host-token.mjs`、`$DSH_HOME/skills/`、`$DSH_HOME/custom-presets/`、`/api/dsh-web-market/*`（含同步已授权 `apps` 与拉取全栈应用客户端脚本） | 渲染「工具箱」整页（**能力广场**［数字员工 / 技能 / 扩展工具连接器组织授权可见与乐观更新启停］+ **我的工坊**［整页双栏防丢稿编辑器：一句话生成配置、组装数字员工、试运行复合技能、接入扩展工具连接器一键鉴权探活、必选组织范围申请上架］）；`presets.mjs` 对 `standard`（收敛为中文办公助手提示词并剥离上游开发者 `dsh-doc` 技能目录）及全部数字员工统一收口内置 `tool-web` 为 `{ fetch: true, search: false }`（彻底消除未配置 `web_search` 报错），提示词明确目标站受阻切换权威信源时须先说明原因并标注实际来源网址；通过轮询与窗口焦点事件同步本人已授权 `category="app"` 托管应用，**免重启工作台动态热挂载/移除左侧主导航业务应用入口与页内同源视图**；承载对话区**三幕式数字员工「样式一」体验**、**输入框上方显著引用条带**（未发草稿中点「用它起草」自动替换旧模板引用不叠加）及左侧栏分组与二次确认**「删除会话」**；保留上游 `.widthHandle` 列宽拖拽与「对话 \| 轨迹」切换栏不干预。 | 核对 `agentPresets.register` 的 `isolate` 校验、`tool-web` 配置项、`conversation.*` 槽位参数、`uiConversation.events.register`（`turn/start` 锚定顺序）、`uiWorkspace.startSession` 与会话删除接口（`remote.sessions` / `sessions`）及动态 `slots.register` 注销句柄。 |
| **`dsh-web-nav`** | 一对一顶替 `ui-settings-account`、`ui-settings-general` 及 `sidebar.brand.name` | 客户端：`slots`（`sidebar.brand.name` 左上角品牌位、`sidebar.settings` 设置壳层、`settings.launcher` 窄栏自适应身份片、`settings.section`「账户 / 自动登录凭据 / 偏好设置」三栏、`settings.general.item` 精选偏好槽位）、`configForms`、`locale`、`connection`、`shortcuts` | 原生渲染侧栏品牌名与左下角身份片（配管理员直达 `/ops` 快捷入口），单一事实源收敛宿主侧精确清理样式与词条覆盖（清退小鲸鱼徽标、冗余工作区头、未发言草稿行及生成文件卡片下方的上游无桌面英文警告 `no desktop available...`，绝不触碰 `.widthHandle` 与「对话 \| 轨迹」栏）；接管个人设置弹窗为 **「账户」**（消费 `/api/whoami` 返回的 `employ_no` 明确展示「员工工号」［未登记显示 `未配置`］，且当 `position` 已含 `duty` 后缀时自动去重）、**「自动登录凭据」**（`order: -5`，双层 AES-256-GCM 单向口令保险箱：支持「统一认证（ISC_SSO）凭据」`/api/me/vault` 与多套「具体业务系统登录凭据」`/api/me/vault/systems`［系统名称、登录页地址/域名、登录账号、口令，零明文回显、支持更新与二次确认删除］）与 **「偏好设置」**（精选 6 项）。 | 核对 `sidebar.brand.name` / `sidebar.settings` / `settings.section` / `settings.general.item` 槽位契约、文件打开提示词典键及 `settings` 词典键集。 |
| **`dsh-web-browser-sidebar`** | 一对一顶替 `ui-sidebar-browser`（`@deepseek-ai/dsh-client-ui-sidebar-browser`） | 客户端：`sidebarRight`、`sidebarRightTabs.register`、`slots`（`sidebar.right.pane.tab` 及其 `.title`）、`defineStore`、`locale`；<br>宿主：`connection.fetch.register`（`/api/dsh-web-browser/*` 读取本容器关键帧与运行状态） | 彻底退役自由地址栏与 `noVNC` 远程桌面 iframe，改为只读「网页操作」实况面板（`LivePanel`），全量消费中文步骤标题与状态文案（如 `打开网页`、`输入内容`、`点击元素`、`提取页面数据`、`自动登录已代填`），实时轮询展示交互前精准红框高亮关键帧与掩码态自动登录关键帧截图（标签页隐藏自动暂停轮询，支持键盘与 `Esc` 关闭大图）。 | 对照新版本 `dsh-client-ui-sidebar-browser` 的 `sidebarRightTabs` 注册协议与右侧栏页签上下文注入参数。 |
| **`dsh-web-entry-menu`** | 一对一顶替 `entry-customization`（`@deepseek-ai/dsh-client-ui-entry-customization`） | 客户端：空动作占位（不向 `sidebar.panellist.actions` 注册条目） | 使上游 `SidebarRoot` 自动隐藏冗余且易弹空白框的「更多」按钮，将资料库、工具箱与已授权业务应用直接平铺于左侧栏，彻底清除公网「浏览更多插件」与开发者「创建你的插件」。 | 对照新版本 `SidebarRoot` 对 `sidebar.panellist.actions` 空列表的判定逻辑。 |
| **`dsh-web-default-model`** | 一对一顶替 `agent-default-model` | 宿主：`ctx.provide('agentDefaultModel', { currentSelection, saveSelection })` | 将默认模型固定指向 `intranet` 网关与平台唯一逻辑模型 `dsh-default`（「信通千问」），配合 `admin-patch.mjs` 禁用 `ui-model-selection` 对员工隐藏模型与深度思考选择器（同时显式 `insert` 供 `headless` 模式使用）。 | 核对上游 `agentDefaultModel` 服务接口是否增减方法或字段。 |

*注：上述前端插件共享 `deploy/instance/ui-kit/`（`@dsh-web/ui` 青衡设计系统，通过 `deploy/instance/plugins/build.mjs` 在构建期经 `esbuild` 打入各插件 `lib/client.js`，通过 `--dsw-alias-*` 映射上游宿主主题，零运行时跨包耦合、零上游文件修改；其中 `Avatar` 组件严格保证 `kind` 与 `size` 正交叠加，`kind="employee"` + `size="sm"` 必须渲染为 `24×24px` 圆角 `6px`；上游 `.widthHandle` 列宽拖拽热区与 `ui-trajectory` 会话「轨迹」页签原样保留不干预）；`deploy/instance/plugins/dsh-web-sample` 仅留作业务应用开发参考脚手架，不在 `DSH_PLUGINS` 默认预装名单内。*

---

## 三、启动补丁宿主件、影子包与容器守护进程（`deploy/instance/`）

| 组件 | 挂载位置 | 职责说明 | 升级上游 DSH 时核对点 |
| --- | --- | --- | --- |
| **`admin-patch.mjs`** | `start.sh` 生成 `/tmp/dsh-admin.patch.yml`（`dsh web --patch`）与 `/tmp/dsh-headless.patch.yml` | 注入 `llm-pi-ai` 内网唯一逻辑模型配置、保留上游 `preset-standard` 完整插件树（不在补丁层覆写其 `config`，由 `dsh-web-market` 本地化为「通用助手」）、禁用下方两类上游插件（含 `ui-schedule`、模型选择器与多余内置开发者预设）、清空 `plugin-manager.fallbackRegistries`、挂载宿主插件与 `headless` MCP 补位表（`DSH_HEADLESS_INSERTS`）。 | 核对 `llm-pi-ai` 配置结构、`preset-standard` 配置项及 `dsh web --patch` / `dsh headless --patch` CLI 行为。 |
| **`host-token.mjs`** | `/opt/dsh-web/host-token.mjs` 宿主公共模块 | 单点封装读取并缓存宿主级 `globalThis[Symbol.for('dsh.hostHubToken')]`（回退启动期宿主环境，对智能体子进程不可见），供 `dsh-web-activity.mjs`、`dsh-web-workspace.mjs`、`dsh-web-library`、`dsh-web-market` 等宿主侧组件统一复用，彻底消除多处重复读取实现。 | 核对 `start.sh` 注入全局 Symbol 的时机与键名。 |
| **`dsh-web-activity.mjs`** | `admin-patch` insert | 检查 `ctx.agents.list()` 中是否有 `status === 'running'` 任务，每 30s 经 `host-token.mjs` 向 Hub 上报活跃，防止长任务中途被空闲回收。 | 核对 `ctx.agents.list()` 条目结构。 |
| **`dsh-web-mcp.mjs`** | `admin-patch` insert | 启动时通过 `ctx.mcpManager.register` 注册平台 `platform` MCP（`whoami`、`library_search_chunks`、`library_read_document`、`library_list_templates`），并提供按需启停受控 `browser` MCP（`:8931`）能力，避免无头浏览器工具常驻污染纯文本会话。 | 核对 `mcpManager.register` 返回的注销句柄与 `mcpManager.watch` 协议。 |
| **`dsh-web-recover.mjs`** | `admin-patch` insert | 订阅 `webserver/index-inject` 向页面注入 4s 轮询看门狗，实例停止或重启时展示恢复蒙层并自动跳回就绪后的实例。 | 核对 `webserver/index-inject` 事件签名。 |
| **`dsh-web-branding.mjs`** | `admin-patch` insert | 经 `webserver/index-inject` 注入国网绿主题变量并把页面 `<title>` 及左上角品牌文案统一收敛为 `DSH_PRODUCT_NAME`（默认「信通千问」）。 | 核对 `webserver/index-inject` 事件签名与注入表结构。 |
| **`dsh-web-workspace.mjs`** | `admin-patch` insert | 配合 `start.sh` 与 `presets.mjs` 固定单一默认工作空间（`/home/dsh/工作空间`，维护 `YYYY-MM/<中文项目名>/`、`知识收件箱/`、`README.md` 静默目录结构并平滑升级未改动的旧版默认 `AGENTS.md`：日常问答禁无故预读 `README.md`/`示例项目`，生成文档禁擅自修改 `README.md`，禁自写登录/爬虫脚本，目标站受阻切换权威信源须说明原因并标注来源网址，禁向用户输出 `/home/dsh/...` 路径或底层工具英文名，统一表述为「资料库 → 我的空间」）与禁用多工作区选择器；**已清理退役无调用方的 `/files`、`/file`、`/mkdir`、`/upload` 路由，仅保留单一工作空间扁平会话初始化与 `POST /api/dsh-web-workspace/delete-session` 会话删除接口**。 | 核对 `[data-sidebar-workspace-header]` 属性及 `connection.fetch.register` 接口。 |
| **`dsh-official-bundles-shim/`** | Dockerfile 覆盖 `dsh-plugin-manager/node_modules/@deepseek-ai/dsh-official-bundles` | 将指向 GitHub 的 `OFFICIAL_ON_DEMAND_CATALOG` 置空，其余具名导出原样转发上游包；配合构建期 `market-bundles.py` 将官方可用可选包连依赖闭包打成 `.tgz` 同步进 Verdaccio 后删原目录。 | 升级 DSH 时核对 `@deepseek-ai/dsh-official-bundles` 是否新增导出项。 |
| **`fulfill-plugins.sh`** | `start.sh` 在 `dsh web` 启动前执行 | 向平台拉取本人已授权业务应用与启用声明（`/api/instance/market`），在应用启动前用 `dsh plugin --profile web add/remove` 静态挂载授权业务应用、卸载已撤销授权或已下架插件（与 `dsh-web-market` 运行期前端动态热挂载协同，兼顾启动预装与免重启即时上下架）。 | 核对 `dsh plugin --profile web add -w` / `remove` CLI 与 `profiles/web/package.json` 结构。 |
| **`audit-watch.mjs`** | 容器后台常驻 | 监听 `~/.dsh` 下 `.jsonl` 与 `.jsonl.zstd` 会话文件并将采集游标持久化至 `~/.dsh/.audit-cursor.json`，提取 `header.agentPreset` / `agent-preset/selected` 作为会话 `preset_id`，按「轨迹」粒度解析 `user_input`、`assistant_step`、`tool/call`+`tool/result`、`approval`、`subagent` 与 `turn_end`，脱敏上报平台 `/api/audit`。 | 核对新版本会话持久化格式（当前为 `session.v4.jsonl.zstd`）及 `agent-preset/selected` 事件载荷。 |
| **`front-proxy.cjs` + `browser-gate.mjs` + `playwright-mcp.json`** | 容器 `:8888` 与 `:8931/:9222` | `:8888` 拦截历史 `/browser/*` 路由返回 `410 Gone`（`noVNC` 已退役），其余流量经 `:8889` `standaloneproxy` 转 `:3080`；`playwright-mcp.json` 显式配置合理超时（`action: 8000ms, navigation: 15000ms`）与 `snapshot.boxes: true`；`browser-gate.mjs` 在 `:8931` 按需唤醒 `--headless=new` 受控 Chromium（闲置 2 分钟 `120000ms` 自动销毁，**单次上游工具调用超时收敛至约 `22s`——页面超时但进程存活时严禁强杀重启 Chromium 或重放超时请求，立即返回清晰中文超时提示**；仅当上游 `@playwright/mcp` 真正异常断连时自动清理重拉并透明重试一次），**强制阻断访问及代填平台自身管理后台（`/services/platform/ops`、`/api/admin/*`、`/hub/admin`）并阻断针对登录页与密码框的 `browser_evaluate`**；在导航触发后、返回模型前若检测到官方 `ISC_SSO` 或员工已登记的具体业务系统登录页（经 `/api/instance/vault/autofill` 校验 `X-DSH-Vault-Gate-Key` + 精确 `origin` 匹配），立即在 CDP 内核同步完成脱敏填表提交、抓拍掩码态「自动登录已代填」关键帧并刷新返回登录后的业务页快照；同时缓存快照 `[ref=...] [box=x,y,w,h]`（转发前剥离 `[box=...]`），在 `browser_click` / `browser_type` 执行前抓拍精准红框高亮关键帧（过滤全屏容器伪框与纯重复快照），将全部步骤标题映射为中文落盘并归档至 `/api/audit/browser-frame`。 | 核对启动日志 `dsh web: http://...?token=...` 行格式、`@playwright/mcp` `snapshot.boxes` 输出格式及 Streamable HTTP 载荷结构。 |

---

## 四、上游插件禁用全表（`admin-patch.mjs`）

- **`internetOnly`（19 项，强依赖公网必关）**：`deepseek-account`、`llm-deepseek-account`、`llm-deepseek`、`deepseek-llm-api-extensions`、`ui-settings-account`、`ui-account-notifications`、`web-search-deepseek`、`web-deepseek-api`、`tool-web`、`ui-settings-web-search`、`forge`、`forge-github`、`forge-session`、`forge-panel`、`webhook-github`、`otel`、`session-telemetry-otel`、`session-log-deepseek`、`plugin-package-inventory-deepseek`。
- **`platformManaged`（由平台自有组件接管或内网去开发者化停用）**：`ui-plugin-manager`（由 `dsh-web-market` 整页接管）、`ui-plugin-market`、`ui-agent-preset`（由 `dsh-web-market` 三幕式数字员工接管）、`ui-model-selection`（收敛为唯一逻辑模型「信通千问」，对员工隐藏模型与思考挡位开关）、`preset-ptc`、`preset-minimal`、`preset-cordis`、`ui-schedule`（隐藏侧栏「自动化任务」入口，保持左侧四大固定导航纯净）、`ui-settings-general`（由 `dsh-web-nav` 一对一接管设置壳层与通用设置）、`ui-settings-plugins`、`ui-settings-plugin-inventory`、`ui-settings-shell`、`ui-settings-agent-loop`、`ui-settings-subagent`、`ui-permission`、`ui-settings-session-log`、`ui-sidebar-browser`（由 `dsh-web-browser-sidebar` 只读实况面板接管）、`entry-customization`、`agent-default-model`、`directory-picker`、`ui-directory-picker-browse`、`ui-directory-picker-native`、`ui-settings-models`、`ui-open-in-app`、`ui-message-feedback`、`ui-brand-official`、`product-analytics`、`experimental-liveshare`、`ui-plugin-recommendations`、`plugin-recommendations`、`ui-creation-recommendations`、`experimental-cot-translation-bundle`、`experimental-ralph-bundle`。
- **必须保留的核心项**：`api-remotes`（前端 Remote 服务桥，禁则白屏）、`remote-access`、`ui-settings`（配置镜像服务 `configForms`，供 `ui-theme`/`locale`/`ui-chat`/`ui-conversation`/`ui-shortcuts` 在通用设置内读写用户偏好）、`plugin-market`（宿主搜索服务）、`preset-standard`（本地化为默认保底「通用助手」）。

---

## 五、能力目录中的工作台增强与办公插件包

上游官方可选 bundle（`market-bundles.py`）与精选开源通用/办公 DSH 插件（`vendor-plugins/` 离线闭包）在构建与部署期统一经 `market-publish.py` 推入内网源（Verdaccio），在「工具箱 → 能力广场 → 工作台插件」（`category="plugin"`，区别于左侧一级导航 `category="app"` 业务应用）分层供员工启停，并与「资料库 → OnlyOffice」单一阅读协同出口无缝贯通：

- **默认开启（6 项）**：`@deepseek-ai/dsh-experimental-session-titles-bundle`（动态会话标题）、`@deepseek-ai/dsh-experimental-session-search`（跨历史会话检索）、`dsh-genui`（对话内联交互图表看板）、`dsh-message-rewind`（消息编辑与回滚）、`@showin2333/dsh-plugin-share-image`（对话导出分享长图）、`dsh-office-tools`（Word/Excel/PPT 原生结构化读写）。
- **按需可选开启（10 项）**：`gongwen-skill`（GB/T 9704 公文格式修复与修订留痕，剥离已停用 `ui-settings-plugins` 客户端引用）、`dsh-excel-chat`（Excel 建表与公式自动体检）、`dsh-drawai`（右侧栏 `.drawio` 可编辑画布）、`@tt-a1i/archify-dsh`（交互式流程/时序图技能）、`dsh-deepread`（长文精读与 XMind/Mermaid 思维导图导出）、`dsh-notify-me`（后台完成浏览器提醒）、`dsh-agent-compare`（2～4 方案并排比稿）、`meow-memory`（跨会话个人长期记忆）、`dsh-context`（上下文占用透视与压缩面板）、`dsh-mask`（手机号/身份证/银行卡前置脱敏）。
- **暂不上架待办池**：语音输入（需内网 STT）、CUA（macOS 桌面专用）、CoT 翻译、徽章技能、个性化推荐、ralph、subagent-codex / claude-code 等。

升级上游 DSH 时核对点：`dsh-official-bundles` 各 `*_BUNDLES` 名单如有增减 → 同步 `market-bundles.py` 的收取/删除名单与本表。
