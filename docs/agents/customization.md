# 上游 DSH 定制形态与升级维护账本

对上游 `@deepseek-ai/dsh`（当前锁定 `0.2.2-rc.2`，见 `deploy/instance/Dockerfile`）的一切定制严守三种合法形态，**严禁直接修改 `node_modules` 内的上游构建产物（零文件手术）**，确保未来上游 DSH 版本更新时对员工无感知平滑升级、个人工作空间与会话数据 100% 无损保留。

## 一、三种合法定制形态

1. **一对一插件替换（首选）**：要改上游插件 A 的界面或行为 → 在 `admin-patch.mjs` 将 A 设为 `disabled: true`，编写自有插件 `dsh-web-*` 注册同一槽位或同名服务顶替。
2. **声明式减法（`disabled: true`）**：内网不可用或由平台统一接管的上游插件，在 `admin-patch.mjs` 中声明禁用，使其根本不被加载。
3. **增量挂载（`insert` / 影子包解析）**：新增平台宿主插件经 `--patch` 的 `insert` 注入；确无 Cordis 配置口的纯常量模块（仅官方按需目录一处），利用 Node 就近模块解析放置转发影子包。

---

## 二、系统必须件维护表（`DSH_PLUGINS` 预装 6 件 · 预烘焙入 Golden Profile）

位于 `deploy/instance/plugins/`，在镜像构建期连同 24 款全员通用默认开启插件一并预烘焙入 `/opt/dsh-web/golden-profile`，实例秒级启动即就绪，属于平台骨架，不进入工具箱目录卡片，用户不可卸载：

| 自有插件包 | 顶替或扩展的上游条目 / 包 | 消费或提供的上游契约 | 功能与跨模块联动 | 升级 `@deepseek-ai/dsh` 时核对点 |
| --- | --- | --- | --- | --- |
| **`dsh-web-library`** | 增量新增平台一级「资料库」整页与 `@` 触发器（不覆盖上游原生 `documentPreviews`） | 客户端：`slots`（`main` 主面板 `library` + `sidebar.panellist` `order: -20` 侧栏「资料库」入口）、`sidebarRight`、`inputTriggers.registerSource`、三级问答范围弹窗、`layout`、`locale`；<br>宿主：`connection.fetch.register`（`/api/dsh-web-library/*`），流式读写映射 `/home/dsh/工作空间` 多级目录树，内置 7 天 `.trash/` 回收站与配额水位条，支持 `.ofd` 与旧版 `.doc/.xls/.ppt` 经 `doc-service` 保真预览与显式转新版 | 提供与 `/home/dsh/工作空间` 同源的个人多级文件管理、7 天防误删回收站及同源对外 `/api/open/v1/library/*` 流式代理后端；`.xlsx/.csv/.tsv/.docx/.pptx/.univer` 由 `dsh-univer-office@0.6.2` 侧栏独家接管；`.ofd` 与老 `.doc/.xls/.ppt` 经 `doc-service` 保真预览。 | 核对 `sidebar.panellist` 排序权重、`sidebarRight.openResource` 资源地址格式及 `inputTriggers.registerSource` 签名。 |
| **`dsh-web-market`** | 整页顶替 `ui-plugin-manager`、`ui-plugin-market` 及 `ui-agent-preset`，承担原生业务应用热挂载、统一数字员工花名册、`PTC` 热插拔与智能会议纪要 | 客户端：`slots`（`main` 主面板 + `sidebar.panellist` `order: -10`「工具箱」入口及动态业务应用导航项 + `conversation.hero.agentPreset` + `conversation.session.header.actions` + `conversation.chat.node`［`dsh-turn-speaker`］+ 引用条带 + `conversation.input.left`［极速/思考两档切换、智能会议纪要抽屉与装备条］）、`uiConversation`、`sessions`、`uiWorkspace`、`remote`、`locale`；<br>宿主：`agentPresets.register()`（动态插拔 `@deepseek-ai/dsh-tool-executor-ptc`）、`mcpManager.register()`、`/api/dsh-web-market/*` | 渲染「工具箱」（含旁路视频 `HTTP 206` 播放、手册预览、归口部门与启用人数、离线 Scalar 服务中心、工坊 7 项离线体检）；支持数字员工 `PTC` 并发编排免打包 0 秒热切换、极速/思考两档切换及 30 秒分片防丢长时会议声纹转写与纪要生成。 | 核对 `agentPresets.register`、`@deepseek-ai/dsh-tool-executor-ptc` 挂载参数及 `conversation.*` 槽位。 |
| **`dsh-web-nav`** | 一对一顶替 `ui-settings-account`、`ui-settings-general` 及 `sidebar.brand.name`，承载全局快捷键、新手漫游、顶栏公告、问题反馈与管理员巡检模式 | 客户端：`slots`（`sidebar.brand.name`、`sidebar.settings`、`settings.launcher`、`settings.section`、`settings.general.item`）、`theme`、`configForms`、`locale`、`connection`、`shortcuts`（注册 `Ctrl/Cmd + K` 全局指令面板）、`uiConversation`（`#inspect_session=` 定位原生轨迹） | 渲染「渝电小信」新徽标与身份胶囊、顶栏可关闭系统公告、首登 30 秒三步漫游、`Ctrl/Cmd + K` 指令面板、一键问题反馈弹窗，以及管理员跨实例巡检时的只读横幅与 `sessionStorage` 隔离定位。 | 核对 `sidebar.*` / `settings.*` 槽位、`ctx.shortcuts` 与 `uiConversation` 接口。 |
| **`dsh-web-browser-sidebar`** | 一对一顶替 `ui-sidebar-browser` | 客户端：`sidebarRight`、`sidebarRightTabs.register`、`slots`、`defineStore`、`locale`；<br>宿主：`/api/dsh-web-browser/*` | 右侧栏只读「网页操作」红框关键帧面板；遇到登录页自动切换为 **CDP 实时交互投屏手登模式**。 | 对照 `dsh-client-ui-sidebar-browser` 的 `sidebarRightTabs` 协议。 |
| **`dsh-web-entry-menu`** | 一对一顶替 `entry-customization` | 客户端：空动作占位 | 隐藏左侧栏冗余「更多」菜单，平铺全部一级入口。 | 对照 `SidebarRoot` 空列表判定逻辑。 |
| **`dsh-web-default-model`** | 一对一顶替 `agent-default-model` | 宿主：`ctx.provide('agentDefaultModel', ...)` | 默认绑定内网极速模型池路由，对员工隐藏底层模型名称菜单并配合前端「极速 / 思考」两档动态切流。 | 核对上游 `agentDefaultModel` 接口签名。 |

---

## 三、启动补丁宿主件、Golden Profile 与容器守护进程（`deploy/instance/`）

| 组件 | 挂载位置 | 职责说明 | 升级上游 DSH 时核对点 |
| --- | --- | --- | --- |
| **`admin-patch.mjs` + `dsh-web-speech.mjs`** | `start.sh` 生成 `/tmp/dsh-admin.patch.yml` 与 `/tmp/dsh-headless.patch.yml` | 注入 `llm-pi-ai` 内网极速/思考逻辑模型池配置、保留基础层 `ptc-runtime` 供数字员工热挂载 `PTC`、直接挂载上游官方 `@deepseek-ai/dsh-experimental-{speech-to-text,api-speech-to-text,client-ui-voice-input}` 原生语音输入组件并通过 `dsh-web-speech.mjs` 注册内网 `127.0.0.1:18935/api/open/v1/speech` 识别提供方（零公网模型下载）、剥离原生 `preset-cordis` 公网 `tool-web`。 | 核对 `llm-pi-ai` 配置结构、`ptc-runtime` 服务名与 `ctx.speechToText.register` 签名。 |
| **`dsh-web-compat.mjs` + `dsh-web-compat-dom.js` + `build-compat-bundle.mjs`** | `admin-patch` 首位注入 + 复用于 Univer Viewer、`/ops` 与 `/api-docs` | **国网安全浏览器（Chromium 88+）全站零侵入离线兼容层**，并配合 `community-bundles.py` `esbuild --target=chrome88` 构建期语法降级。 | 复核新增现代 ES/CSS 特性与 `core-js-builder` 目标版本。 |
| **`golden-profile` + `preinstall-plugins.sh` + `fulfill-plugins.sh`** | 构建期预烘焙于 `/opt/dsh-web/golden-profile`，启动期差量同步 | 默认配置实例秒级复用镜像预烘焙 Profile（零 `pnpm` 解包）；程序镜像与用户持久卷物理分离保障无感升级。 | 核对 `dsh plugin --profile web` 目录结构。 |
| **`run-standaloneproxy.py` + `front-proxy.cjs`** | 容器 `:8888 -> :8889 -> :3080` | 并行预启动 `:8889` Tornado 反代（动态读取 `/tmp/.dsh-upstream-cookie`）、`210MB` WebSocket 帧上限、`Host/Origin/Cookie` 归一化，并在 **`front-proxy.cjs` 实施管理员跨实例巡检服务端只读硬护栏（直接 `403` 阻断非属主管理员访问终端、受控浏览器交互、SSO 状态与资料库写删接口）**。 | 核对实例写路由清单与巡检身份头签名。 |
| **`host-token.mjs` + `dsh-web-mcp.mjs` + `dsh-open.py`** | 宿主内存隔离令牌 + `127.0.0.1:18935` | 读后即焚加载 Hub 令牌，提供免密钥直连 `/api/open/v1/*` 的回环代理、`dsh-open` 多模态/快速决策 CLI 与 `soffice` 转换桥接。 | 核对 `mcpManager.register` 协议。 |
| **`dsh-web-activity.mjs` + `dsh-web-recover.mjs` + `dsh-web-branding.mjs` + `dsh-web-workspace.mjs` + `audit-watch.mjs` + `browser-gate.mjs`** | 宿主补丁与后台守护 | 运行期活跃上报、防抖恢复看门狗、「渝电小信」品牌与按 `mtime` 缓存异步流式 49 款字库投喂、会话删除与 `present` 交付物审计上报、受控浏览器门面。 | 核对各对应上游事件与会话 `.jsonl.zstd` 格式。 |

---

## 四、上游插件禁用与保留边界（`admin-patch.mjs`）

- **`internetOnly`（19 项，强依赖公网必关）**：`deepseek-account`、`llm-deepseek-account`、`llm-deepseek`、`deepseek-llm-api-extensions`、`ui-settings-account`、`ui-account-notifications`、`web-search-deepseek`、`web-deepseek-api`、`tool-web`、`ui-settings-web-search`、`forge`、`forge-github`、`forge-session`、`forge-panel`、`webhook-github`、`otel`、`session-telemetry-otel`、`session-log-deepseek`、`plugin-package-inventory-deepseek`。
- **`platformManaged`（由平台自有组件接管、与 Univer 冲突或简化首屏停用）**：`office-kit`、`skill-office`、`tool-office`、`ui-plugin-manager`、`ui-plugin-market`、`ui-agent-preset`、`ui-model-selection`、`preset-ptc`、`preset-minimal`、`ui-schedule`、`ui-settings-general`、`ui-settings-plugins`、`ui-settings-plugin-inventory`、`ui-settings-shell`、`ui-settings-agent-loop`、`ui-settings-subagent`、`ui-permission`、`ui-settings-session-log`、`ui-sidebar-browser`、`entry-customization`、`agent-default-model`、`directory-picker`、`ui-directory-picker-browse`、`ui-directory-picker-native`、`ui-settings-models`、`ui-open-in-app`、`ui-message-feedback`、`message-feedback`、`command-feedback`、`ui-brand-official`、`product-analytics`、`experimental-liveshare`、`ui-plugin-recommendations`、`plugin-recommendations`、`ui-creation-recommendations`、`experimental-cot-translation-bundle`、`experimental-ralph-bundle`。
- **必须保留的核心、PTC 运行时、快捷键、终端与轻量预览项**：`api-remotes`、`remote-access`、`ptc-runtime`（`@deepseek-ai/dsh-ptc-runtime-node`）、`shortcuts`（`@deepseek-ai/dsh-client-shortcuts`）、`ui-settings`、`ui-theme`、`plugin-market`、`preset-standard`、`preset-cordis`（去联网版）、内置右侧栏终端（`ui-sidebar-terminal` / `terminal-controller`）、`ui-sidebar-documentpreview` + `ui-sidebar-files`。

---

## 五、能力目录中的 25 款纯离线工作台插件（单一清单源 `deploy/plugins-manifest.json`）

上游官方可选 bundle（`market-bundles.py`）与精选纯离线社区/内网定制 DSH 插件（`community-bundles.py`）及平台目录种子（`catalog.py`）统一从 **`deploy/plugins-manifest.json`** 读取定义：

- **默认开启（24 项纯离线通用办公与对话增强插件，随 Golden Profile 预烘焙开箱即用）**：**`dsh-univer-office@0.6.2`**（去水印同源定制包，Word/Excel 默认直编与 PPT/PDF/OFD/旧 Office 高清页卡）、**`dsh-ask-selection@0.2.1`**（划词右键追问与局部改稿）、**`dsh-md-plus@0.6.2`**（Mermaid 流程图直渲与长表折叠）、**`dsh-genui@0.3.4`**（内联交互图表看板）、`@deepseek-ai/dsh-experimental-session-titles-bundle`、`@deepseek-ai/dsh-experimental-session-search`、`dsh-message-rewind@1.4.1`、`@showin2333/dsh-plugin-share-image@1.1.3`（「渝电小信」青衡品牌水印）、`meow-memory@0.33.4`（跨会话个人长期记忆）、`dsh-sgcc-sso-auth@1.0.0`（内网统一认证与邮箱账号弹窗）、`gongwen-skill@2.17.0`（GB/T 9704 国标公文修复与红字修订留痕）、`@deepwhale-cn/dsh-doc-merge@0.1.0`（多部门分稿合稿成册）、`dsh-xmind-excel@1.0.6`（思维导图转 Excel 推进台账）、**`dsh-ppt@1.2.2`**（纯离线专业 PPT 生成与美化工具集，13 个按需懒激活 `ppt_*` 工具）、**`@jeffreylong/dsh-mindmap@0.2.1`**（右侧栏思维导图查看与编辑）、**`dsh-plugin-translation@0.3.2`**（专业文档分块翻译与术语校对）、**`dsh-kill-ai-slop@0.8.2`**（文档去 AI 味与三维逻辑质检）、**`dsh-language-guard@0.4.0`**（规范简体中文输出锁定）、**`dsh-prompt-bar@0.9.2`**（长对话提问目录条）、**`dsh-composer-expand@0.1.4`**（长文输入框一键展开）、**`dsh-task-anchor@0.4.1`**（长任务中途插话进度锚点）、**`dsh-session-bell@0.5.0`**（长任务完成桌面提醒）、**`dsh-local-share@0.5.0`**（对话一键导出 Markdown/HTML 存档）、**`dsh-todo-checklist@1.5.12`**（个人待办清单与 Excel 导出）。
- **放能力目录按需开启（1 项敏感信息前置脱敏专项安全插件）**：`dsh-mask@0.2.29`（入模前对手机号/身份证号/银行卡号执行正则掩码脱敏，按需开启避免误伤正常业务编号）。
- **已退役清退项（随 `retired_builtin_ids` 自动卸载）**：`dsh-office-kit`、`dsh-deepread`、`dsh-markdown-editor-typora`、`dsh-notify-me`、`dsh-drawai`、`dsh-file-review`、`dsh-agent-compare`、`dsh-office-tools`、`dsh-excel-chat`、`@tt-a1i/archify-dsh`、`dsh-context`、`@caoxiaoa/dsh-office-desk`、`dsh-ppt-master-wrapper`、`@deepwhale-cn/dsh-doc-qc`、`dsh-doc-share`、`mcp-office-toolkit`、`mcp-enterprise-utils` 及全部编造业务分身专员与重叠技能。

---

## 六、插件准入与防撞车六维审查规约（`P-CHECK-1` ~ `P-CHECK-6`）与正交关系总表

凡向底座新增、升级或经 `/ops` 导入任何功能插件或业务应用（`.tgz`），必须通过以下六维正交审查（由 `tools/repo-check.py`、`POST /api/admin/catalog/preflight` 离线兼容性测试器与契约单测联合把关）：

1. **`P-CHECK-1` 能力域唯一与存量冲突清零（Capability Orthogonality）**：每一细分能力域只立唯一主责插件（`capability_domain` 全局唯一），同类旧组件须在 `admin-patch.mjs`、`presets.mjs` 或 `retired_builtin_ids` 同步关停；全平台办公文档与表格预览、定位及受控改稿统一复用 `dsh-univer-office` 与 `@dsh-web/ui`（`<DocumentSurface />` / `mountOfficeBuffer()`），`preflight` 硬拦截捆绑 `superdoc`、`@onlyoffice/*`、`@fortune-sheet/*`、`luckysheet` 等重复文档或表格引擎的扩展包。
2. **`P-CHECK-2` 前端槽位、浮层层级与品牌一致性（UI Slot, Z-Index & Brand Coherence）**：剥离已停用的 `ui-plugin-manager` / `ui-settings-plugins` 注入项，普通功能插件如需提供独立可视化工作台（如 `dsh-ppt` 演示文稿工作台）须在 `plugins-manifest.json` 显式登记 `multi:sidebar.panellist#<id>` 并剥离公网更新弹窗；独占槽位与预览后缀零重叠，禁挂右下角常驻遮挡浮层，通过青衡 `ui-lint` 校验且无上游鲸鱼水印。
3. **`P-CHECK-3` JupyterHub 子路径与 HTTPS/WSS 同源适配（Subpath & TLS Safety）**：前端请求必须适配 `/user/<username>` 子路径（`native_subpath` / `rpc_relative` / `jhub_patched`），HTTPS 下严禁降级 `ws:`。
4. **`P-CHECK-4` 智能体工具、技能与数字员工提示词零矛盾（Agent Tool/Skill/Preset Coherence）**：严禁普通功能插件私注野生预设或挂载已禁用工具，严禁裸露 `/home/dsh/...` 容器路径；业务应用随包专员统一用原生 `@deepseek-ai/dsh-agent-preset` 声明。
5. **`P-CHECK-5` 100% 纯离线与零公网/遥测泄漏（Zero Public Net & Telemetry）**：清零遥测上报、公网 DoH、在线自检、外部字体/CDN 链接，且全部依赖在内网 `Verdaccio` 离线可解并经 `chrome88` 语法兼容处理。
6. **`P-CHECK-6` 单点清单结构化登记与沙箱门禁校验（Manifest Ledger & Automated Gate）**：内置插件登记于 `deploy/plugins-manifest.json`，外部上传包经 `preflight` 沙箱预检通过后入库。

### 现役 25 款工作台插件正交边界与联动关系总表

| 插件 ID | 唯一能力域（`capability_domain`） | 占用槽位 / 路由 / 工具面 | 与底座及其他插件的协同 / 互斥消解 |
| --- | --- | --- | --- |
| `dsh-univer-office@0.6.2` | `office-preview-edit-suite` | 右侧栏 `exts: univer/xlsx/csv/tsv/docx/pptx/doc/xls/ppt/ofd`；`/univer-api/*`、`/univer-viewer/*`、`/uf/*`（`jhub_patched` + WSS）；`univer_*` 工具与技能 | **全平台办公文档与表格预览即编辑唯一主责**；支持启动后台静默预热 Gateway + 常驻导入热进程 + `.gz` 预压缩强缓存 + SHA-256 缓冲快照秒开；`.ofd` 与老 `.doc/.xls/.ppt` 统一渲染免 PDFium 高清可缩放页卡并支持一键转新版 |
| `dsh-sgcc-sso-auth@1.0.0` | `intranet-sso-mail-auth` | `conversation.input.left#dsh-sgcc-sso-auth-btn` + `#q-portal-host` 登录弹窗；`/api/dsh-sgcc-sso/*`（`native_subpath`） | **内网统一认证与邮箱纯 API 会话同步唯一主责**；默认开启与底栏「更多 → 内网统一认证」闭环；管理员巡检模式下由 `front-proxy.cjs` 服务端硬拦截 `403` |
| `dsh-ask-selection@0.2.1` | `selection-contextual-rewrite` | `sidebar.right.tab.document.actions#ask-selection.registrar`、`conversation.input.overlay#ask-selection.dock` | **划词右键追问与局部改稿润色唯一主责**；纯离线零外部依赖 |
| `dsh-md-plus@0.6.2` | `markdown-diagram-code-enhance` | DOM 监听 `.md-code-block` 与 Markdown `table`；`/dsh-md-plus/*-runtime.js`（`jhub_patched`） | **对话内 Mermaid 流程图缩放导出与长表折叠唯一主责** |
| `dsh-genui@0.3.4` | `inline-interactive-data-cards` | `conversation.chat.node#assistant-step`；`/api/dsh-genui/prompt`、`/dsh-genui/runtime.js`（`jhub_patched`） | **内联交互图表看板唯一主责** |
| `@deepseek-ai/dsh-experimental-session-titles-bundle` | `session-title-generation` | 宿主事件生成多轮动态标题 | 自动禁用单首句 `session-title-llm`，走极速无思考模型池 |
| `@deepseek-ai/dsh-experimental-session-search` | `session-history-search` | 隔离作用域 `:memory:` SQLite；`session_query` 工具 | 专管跨历史会话原始问答全文检索 |
| `dsh-message-rewind@1.4.1` | `message-edit-and-rollback` | `conversation.chat.node#user`、`shell.overlay#message-rewind.dialog`；`/message-rewind/*`（`rpc_relative`） | 专管用户消息行重新编辑与会话回滚分叉 |
| `@showin2333/dsh-plugin-share-image@1.1.3` | `conversation-share-image` | `conversation.chat.assistant-actions#share-image-message`、`shell.overlay#share-image-preview` | 挂载于助手回复底部操作条，采用「渝电小信」青衡品牌水印 |
| `meow-memory@0.33.4` | `cross-session-personal-memory` | `conversation.composer.dock#meow-memory` / `session.header.actions#meow-memory`；`/meow-memory/*`（`jhub_patched`）；`memory_*` 工具；`/dream`、`/meow-trust` 命令 | 专管跨会话偏好与术语沉淀（已内网中文化与隐私拒记净化） |
| `gongwen-skill@2.17.0` | `gbt9704-gongwen-compliance` | 纯宿主 `gongwen` 工具与 `gongwen-skill` 技能（`drop_client: true`） | 专项 GB/T 9704 版式审校与红字修订留痕工具，0 界面噪音 |
| `dsh-mask@0.2.29`（按需） | `pre-llm-pii-masking` | 宿主拦截器；`mask_test` 工具；`/mask` 命令 | 唯一按需开启的安全专项插件：模型入站前敏感个人信息正则脱敏，避免默认误打码正常业务编号 |
| `@deepwhale-cn/dsh-doc-merge@0.1.0` | `multi-document-docx-merger` | 纯宿主 `skill:docx-merge`（内含离线 `mammoth` 依赖） | 多处室 Word/Markdown 分稿按序合并为带自动目录的 `.docx` |
| `dsh-xmind-excel@1.0.6` | `mindmap-xmind-to-excel-ledger` | 纯宿主 `xmind_inspect`、`xmind_to_excel` 工具与技能 | 将 `.xmind` 思维导图纯离线无损转换为结构化 `.xlsx` 工作推进台账 |
| `dsh-ppt@1.2.2` | `presentation-pptx-authoring` | `sidebar.panellist#dsh-ppt.workbench`、`settings.section#dsh-ppt`；`/api/dsh-ppt/workbench`、`/api/dsh-ppt/download`（`native_subpath`）；`skill:dsh-ppt` 与 13 个按需懒激活 `ppt_*` 工具 | **专业 PPT 生成、导入改稿、离线 HTML 放映与可视化「演示文稿」工作台主责**；精准剥离 `@stardustlc/dsh-updates` 公网查更新与更新页脚，与 `skill-sgcc-pptx` 分工共存 |
| `@jeffreylong/dsh-mindmap@0.2.1` | `mindmap-sidebar-viewer-editor` | 右侧栏 `exts: mm/opml/km/vym/xmind`；`/dsh-mindmap/save`（`jhub_patched`）；`mindmap_outline`、`mindmap_apply` | **思维导图右侧栏查看与编辑唯一主责**；与 `dsh-univer-office` 后缀零重叠，与 `dsh-xmind-excel` 形成导图闭环 |
| `dsh-plugin-translation@0.3.2` | `structured-document-translation` | 纯宿主 `translate_kit` 工具 | 专业长文档分块翻译、术语表与数字/单位一致性核查，0 界面噪音 |
| `dsh-kill-ai-slop@0.8.2` | `document-quality-anti-slop-audit` | `settings.section#dsh-kill-ai-slop`；`/api/dsh-kill-ai-slop`（`rpc_relative`）；7 个 `slop_*` 工具 | **文档去 AI 味与三维逻辑体检唯一主责**（已做 `neutralize_public_net` 净化） |
| `dsh-language-guard@0.4.0` | `response-language-enforcement` | `plugins.bundle.config`、`sidebar.footer.action`；`/language` 命令（自动剥离停用 `ui-plugin-manager` 注入） | 默认锁定模型思考与输出为规范简体中文，专治开源模型中英混杂 |
| `dsh-prompt-bar@0.9.2` | `session-prompt-outline-navigation` | `conversation.session.header.actions#dsh-prompt-bar`（纯 RPC 零 HTTP 路由） | 顶部常驻会话历史提问目录条，长对话一键跳回任意回合 |
| `dsh-composer-expand@0.1.4` | `composer-fullscreen-expand` | `conversation.input.right#dsh-composer-expand`（纯客户端零路由） | 输入框右侧小按钮一键展开至 70% 屏高，方便撰写长需求 |
| `dsh-task-anchor@0.4.1` | `mid-turn-task-interruption-anchor` | 纯宿主会话钩子（0 前端侵入） | 长任务中途插话时自动挂起原待办，答完插话平滑回归原计划 |
| `dsh-session-bell@0.5.0` | `turn-completion-browser-notification` | `settings.section#dsh-session-bell`（纯浏览器原生 Notification API） | 思考模型或长任务完成/待确认时弹窗提醒并一键切回对应会话 |
| `dsh-local-share@0.5.0` | `conversation-markdown-html-archive` | `conversation.session.header.utilities#dsh-local-share`（纯 `typert` RPC 零路由） | **对话脱敏导出 Markdown/HTML 归档唯一主责**；与 `share-image` PNG 长图正交互补 |
| `dsh-todo-checklist@1.5.12` | `personal-todo-checklist-tracker` | `settings.section`、`sidebar.footer.action`；`/dsh-tasks/api*`（`jhub_patched`）；`todo_add`、`todo_export`、`todo_list` | **个人待办清单与 Excel/CSV 导出唯一主责**；不挤占 `composer.dock` 底栏 |
