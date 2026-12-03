# 上游 DSH 定制形态与升级维护账本

对上游 `@deepseek-ai/dsh`（当前锁定 `0.2.2-rc.2`，见 `deploy/instance/Dockerfile`）的一切定制严守三种合法形态，**严禁直接修改 `node_modules` 内的上游构建产物（零文件手术）**，并坚持「有现成官方或成熟开源 DSH 通用插件即直接复用或组合，不重复从头自研重组件」。未来升级上游 DSH 版本时，按本账本逐项核对即可完成适配。

## 一、三种合法定制形态

1. **一对一插件替换（首选）**：要改上游插件 A 的界面或行为 → 在 `admin-patch.mjs` 将 A 设为 `disabled: true`，编写自有插件 `dsh-web-*` 注册同一槽位或同名服务顶替。
2. **声明式减法（`disabled: true`）**：内网不可用或由平台统一接管的上游插件，在 `admin-patch.mjs` 中声明禁用，使其根本不被加载。
3. **增量挂载（`insert` / 影子包解析）**：新增平台宿主插件经 `--patch` 的 `insert` 注入；确无 Cordis 配置口的纯常量模块（仅官方按需目录一处），利用 Node 就近模块解析放置转发影子包。

---

## 二、系统必须件维护表（`DSH_PLUGINS` 预装 6 件 · 预烘焙入 Golden Profile）

位于 `deploy/instance/plugins/`，在镜像构建期连同 9 款默认开启插件一并预烘焙入 `/opt/dsh-web/golden-profile`，实例秒级启动即就绪，属于平台骨架，不进入工具箱目录卡片，用户不可卸载：

| 自有插件包 | 顶替或扩展的上游条目 / 包 | 消费或提供的上游契约 | 功能与跨模块联动 | 升级 `@deepseek-ai/dsh` 时核对点 |
| --- | --- | --- | --- | --- |
| **`dsh-web-library`** | 增量新增平台一级「资料库」整页与 `@` 触发器（不覆盖上游原生 `documentPreviews`） | 客户端：`slots`（`main` 主面板 `library` + `sidebar.panellist` `order: -20` 侧栏「资料库」入口）、`sidebarRight`、`inputTriggers.registerSource`、三级问答范围弹窗、`layout`、`locale`；<br>宿主：`connection.fetch.register`（`/api/dsh-web-library/*`），全开放映射 `/home/dsh/工作空间` 多级目录树并支持旧版 `.doc/.xls/.ppt` 经 `doc-service` 保真 PDF 预览与显式转新版 | 专注提供与 `/home/dsh/工作空间` 全开放同源的纯个人多级文件管理与问答挂载；`.xlsx/.csv/.tsv/.docx/.pptx/.univer` 由 `dsh-univer-office@0.6.2` 侧栏独家接管并自动防抖回存原文件；老旧 `.doc/.xls/.ppt` 原件零篡改生成只读 PDF 保真预览并支持一键转新版入 Univer；`.pdf/.md/图片/代码` 由上游 `ui-sidebar-documentpreview` 轻量预览。 | 核对 `sidebar.panellist` 排序权重、`sidebarRight.openResource` 资源地址格式及 `inputTriggers.registerSource` 签名。 |
| **`dsh-web-market`** | 整页顶替 `ui-plugin-manager`、`ui-plugin-market` 及 `ui-agent-preset`，承担原生业务应用热挂载与统一数字员工花名册同步 | 客户端：`slots`（`main` 主面板 + `sidebar.panellist` `order: -10`「工具箱」入口及动态业务应用导航项 + `conversation.hero.agentPreset` + `conversation.session.header.actions` + `conversation.chat.node`［`dsh-turn-speaker`］+ 引用条带 + `conversation.input.left`）、`uiConversation`、`sessions`、`uiWorkspace`、`remote`、`locale`；<br>宿主：`agentPresets.register()`、`mcpManager.register()`、`$DSH_HOME/skills/`、`$DSH_HOME/custom-presets/`、`/api/dsh-web-market/*` | 渲染「工具箱」（**能力广场**［数字员工 / 技能与工具 / 功能插件 / 内网软件源］+ **我的工坊**［含导包离线兼容性自测］）；统一同步在线组装专员、业务应用包内原生 `@deepseek-ai/dsh-agent-preset` 专员及按需开启的去联网原生 `preset-cordis`（「DSH 扩展开发助手」，保留原生专属工具树不覆盖）。 | 核对 `agentPresets.register`、`conversation.*` 槽位参数与动态 `slots.register` 注销句柄。 |
| **`dsh-web-nav`** | 一对一顶替 `ui-settings-account`、`ui-settings-general` 及 `sidebar.brand.name` | 客户端：`slots`（`sidebar.brand.name`、`sidebar.settings`、`settings.launcher`、`settings.section`、`settings.general.item`）、`theme`、`configForms`、`locale`、`connection`、`shortcuts` | 渲染侧栏品牌与左下角身份胶囊（配管理员直达 `/ops` 入口）；个人设置保留 **「账户」**（工号与岗位、重启实例、**一键重置插件运行环境回退 Golden Profile**、联动 CAS 单点退出登录）与 **「偏好设置」**（`浅色 \| 深色` 二选一 + **「对话可视化卡片」** 档位）。 | 核对 `sidebar.*` / `settings.*` 槽位与 `ctx.theme` 服务接口。 |
| **`dsh-web-browser-sidebar`** | 一对一顶替 `ui-sidebar-browser` | 客户端：`sidebarRight`、`sidebarRightTabs.register`、`slots`、`defineStore`、`locale`；<br>宿主：`/api/dsh-web-browser/*` | 右侧栏只读「网页操作」红框关键帧面板；检测到登录页进入 `waiting_user_login` 时自动切换为 **CDP 实时交互投屏手登模式**，人工登录后一键恢复执行。 | 对照 `dsh-client-ui-sidebar-browser` 的 `sidebarRightTabs` 协议。 |
| **`dsh-web-entry-menu`** | 一对一顶替 `entry-customization` | 客户端：空动作占位 | 隐藏左侧栏冗余「更多」菜单，平铺全部一级入口。 | 对照 `SidebarRoot` 空列表判定逻辑。 |
| **`dsh-web-default-model`** | 一对一顶替 `agent-default-model` | 宿主：`ctx.provide('agentDefaultModel', ...)` | 将默认模型固定指向 `intranet` 网关主力模型池 `dsh-default`，对员工隐藏底层模型切换器。 | 核对上游 `agentDefaultModel` 接口签名。 |

---

## 三、启动补丁宿主件、Golden Profile 与容器守护进程（`deploy/instance/`）

| 组件 | 挂载位置 | 职责说明 | 升级上游 DSH 时核对点 |
| --- | --- | --- | --- |
| **`admin-patch.mjs`** | `start.sh` 生成 `/tmp/dsh-admin.patch.yml` 与 `/tmp/dsh-headless.patch.yml` | 注入 `llm-pi-ai` 内网逻辑模型池配置、禁用公网组件、剥离原生 `preset-cordis` 中的公网 `tool-web` 以安全保留「DSH 扩展开发助手」、清空 `plugin-manager.fallbackRegistries`、挂载宿主插件。 | 核对 `llm-pi-ai` 配置结构及 `preset-cordis` 子插件列表。 |
| **`dsh-web-compat.mjs` + `dsh-web-compat-dom.js` + `build-compat-bundle.mjs`** | `admin-patch` insert（首位注入）+ `Dockerfile` 构建期打包 + `community-bundles.py` 复用于 Univer Viewer | **企业旧内核 Chromium（如国网安全浏览器 / 奇安信可信浏览器 / 麒麟 Chromium）零侵入兼容层**：镜像构建期用官方 `core-js-builder`（`core-js/actual`、`targets: { chrome: '88' }`）生成经 Test262 验证的 ES2022–ES2026 标准垫片，拼合 `dsh-web-compat-dom.js`（规范 `AbortSignal.any/timeout/abort/throwIfAborted/reason`、纯 HTTP `crypto.randomUUID` 与 `pdf.js` Blob Module Worker 垫片透传）并清理构建依赖零残留；运行期经 `webServer.register` 暴露同源不可变缓存静态包 `/dsh-compat/polyfill.js`，经 `webserver/index-inject` 在 `<head>` 首位仅注入 ~600B 能力探测脚本（现代浏览器零请求直通，旧内核命中缺失时同步阻塞加载并复用于 Univer Viewer iframe）。 | 升级 DSH 时复核上游客户端与 PDF Worker 新增的现代 ES/Web API、`core-js-builder` 版本及 `webserver/index-inject` 签名。 |
| **`golden-profile` + `preinstall-plugins.sh` + `fulfill-plugins.sh`** | 构建期预烘焙于 `/opt/dsh-web/golden-profile`，启动期差量同步 | 默认配置实例直接秒级复用镜像预烘焙 Profile（零 `pnpm` 解包）；仅当用户额外启停按需插件或获权新业务应用时做增量装卸，支持一键重置回退黄金基线。 | 核对 `dsh plugin --profile web` 目录结构与 `pnpm` 软链布局。 |
| **`run-standaloneproxy.py` + `front-proxy.cjs`** | 容器 `:8888 -> :8889 -> :3080` | 持久化签名密钥、多状态 OAuth 池、`100MB` WebSocket 帧上限、`:8889 -> :3080` 内部转发 `Host / Origin / Cookie` 归一化及 `/opt/dsh-fonts` 自定义字库静态映射。 | 核对 `jupyter-server-proxy` 请求头覆写钩子。 |
| **`host-token.mjs` + `dsh-web-mcp.mjs` + `dsh-open.py`** | 宿主内存隔离令牌 + `127.0.0.1:18935` | 读后即焚加载 Hub 令牌，向容器内提供免密钥直连 `/api/open/v1/*` 的回环代理与 `/opt/dsh-runtime/office/program/soffice` 远端转换桥接。 | 核对 `mcpManager.register` 协议。 |
| **`dsh-web-activity.mjs` + `dsh-web-recover.mjs` + `dsh-web-branding.mjs` + `dsh-web-workspace.mjs` + `audit-watch.mjs` + `browser-gate.mjs`** | 宿主补丁与后台守护 | 负责运行期活跃上报、防抖恢复看门狗、国网绿品牌与产品名注入、会话物理删除与工作区整理、轨迹脱敏审计及受控浏览器安全门面。 | 核对各对应上游事件与会话 `.jsonl.zstd` 格式。 |

---

## 四、上游插件禁用与保留边界（`admin-patch.mjs`）

- **`internetOnly`（19 项，强依赖公网必关）**：`deepseek-account`、`llm-deepseek-account`、`llm-deepseek`、`deepseek-llm-api-extensions`、`ui-settings-account`、`ui-account-notifications`、`web-search-deepseek`、`web-deepseek-api`、`tool-web`、`ui-settings-web-search`、`forge`、`forge-github`、`forge-session`、`forge-panel`、`webhook-github`、`otel`、`session-telemetry-otel`、`session-log-deepseek`、`plugin-package-inventory-deepseek`。
- **`platformManaged`（由平台自有组件接管、与 Univer 冲突或简化首屏停用）**：`office-kit`、`skill-office`、`tool-office`、`ui-plugin-manager`、`ui-plugin-market`、`ui-agent-preset`、`ui-model-selection`、`preset-ptc`、`preset-minimal`、`ui-schedule`、`ui-settings-general`、`ui-settings-plugins`、`ui-settings-plugin-inventory`、`ui-settings-shell`、`ui-settings-agent-loop`、`ui-settings-subagent`、`ui-permission`、`ui-settings-session-log`、`ui-sidebar-browser`、`entry-customization`、`agent-default-model`、`directory-picker`、`ui-directory-picker-browse`、`ui-directory-picker-native`、`ui-settings-models`、`ui-open-in-app`、`ui-message-feedback`、`message-feedback`、`command-feedback`、`ui-brand-official`、`product-analytics`、`experimental-liveshare`、`ui-plugin-recommendations`、`plugin-recommendations`、`ui-creation-recommendations`、`experimental-cot-translation-bundle`、`experimental-ralph-bundle`（常规数字员工在 `presets.mjs` 中同步剥离 `tool-office`、`tool-plugin-manager`、`tool-plugin-market`、`tool-schedule`；唯独按需开启的原生 `preset-cordis` 保留 `dsh-doc`、`tool-cordis` 与本容器内调试工具，仅剥离公网 `tool-web`）。
- **必须保留的核心、终端与非办公轻量预览项**：`api-remotes`、`remote-access`、`ui-settings`、`ui-theme`、`plugin-market`、`preset-standard`、`preset-cordis`（去联网版，由工具箱目录控制显隐）、内置右侧栏终端（`ui-sidebar-terminal` / `terminal-controller`）、`ui-sidebar-documentpreview` + `ui-sidebar-files`。

---

## 五、能力目录中的 11 款纯离线工作台插件（单一清单源 `deploy/plugins-manifest.json`）

上游官方可选 bundle（`market-bundles.py`）与精选纯离线社区/内网定制 DSH 插件（`community-bundles.py`）及平台目录种子（`catalog.py`）统一从 **`deploy/plugins-manifest.json`** 读取定义：

- **默认开启（9 项纯离线通用办公、对话增强与内网认证插件）**：**`dsh-univer-office@0.6.2`**（内网去水印同源定制包，构建期注入子路径与 WSS 适配、OOXML `w:docGrid/@w:charSpace` 对称修复与排版网格步长修复、网关超时放宽至 `30s/20s`、`/opt/dsh-fonts` 自定义公文字库映射、`.xlsx/.csv/.tsv/.docx/.pptx` 透明缓存直开与 `1.2s` 自动回存原文件、禁用遥测并复用 `/usr/bin/chromium`）、**`dsh-sgcc-sso-auth@1.0.0`**（内网统一认证与邮箱会话弹窗，状态共享于 `.sgcc-sso-state/`）、**`dsh-md-plus@0.6.2`**（Mermaid 流程图直渲与长表折叠，屏蔽右下角悬浮齿轮）、**`dsh-genui@0.3.4`**（默认全量 `plus`，隐藏输入框档位钮）、`@deepseek-ai/dsh-experimental-session-titles-bundle`、`@deepseek-ai/dsh-experimental-session-search`、`dsh-message-rewind@1.4.1`、`@showin2333/dsh-plugin-share-image@1.1.3`（青衡「渝电光明」品牌水印）、`meow-memory@0.33.4`（青衡折叠记忆卡片，零路径裸露）。
- **放能力广场按需开启（2 项特定文种与脱敏专项插件）**：`gongwen-skill@2.17.0`（剥离野生预设并全量离线化的 GB/T 9704 版式审校工具）、`dsh-mask@0.2.29`（模型入站与工具结果双面敏感信息脱敏）。
- **已退役清退项（随 `retired_builtin_ids` 自动卸载）**：`dsh-office-kit`、`dsh-deepread`、`dsh-markdown-editor-typora`、`dsh-notify-me`、`dsh-drawai`、`dsh-file-review`、`dsh-agent-compare`、`dsh-office-tools`、`dsh-excel-chat`、`@tt-a1i/archify-dsh`、`dsh-context`、`mcp-office-toolkit`、`mcp-enterprise-utils` 及历史空壳专员与空壳技能。

---

## 六、插件准入与防撞车六维审查规约（`P-CHECK-1` ~ `P-CHECK-6`）与正交关系总表

凡向底座新增、升级或经 `/ops` 导入任何功能插件或业务应用（`.tgz`），必须通过以下六维正交审查（由 `tools/repo-check.py`、`POST /api/admin/catalog/preflight` 离线兼容性测试器与契约单测联合把关）：

1. **`P-CHECK-1` 能力域唯一与存量冲突清零（Capability Orthogonality）**：每一细分能力域只立唯一主责插件（`capability_domain` 全局唯一），同类旧组件须在 `admin-patch.mjs`、`presets.mjs` 或 `retired_builtin_ids` 同步关停。
2. **`P-CHECK-2` 前端槽位、浮层层级与品牌一致性（UI Slot, Z-Index & Brand Coherence）**：剥离已停用的 `ui-plugin-manager` / `ui-settings-plugins` 注入项，独占槽位与预览后缀零重叠，禁挂右下角常驻遮挡浮层，通过青衡 `ui-lint` 校验且无上游鲸鱼水印。
3. **`P-CHECK-3` JupyterHub 子路径与 HTTPS/WSS 同源适配（Subpath & TLS Safety）**：前端请求必须适配 `/user/<username>` 子路径（`native_subpath` / `rpc_relative` / `jhub_patched`），HTTPS 下严禁降级 `ws:`。
4. **`P-CHECK-4` 智能体工具、技能与数字员工提示词零矛盾（Agent Tool/Skill/Preset Coherence）**：严禁普通功能插件私注野生预设或挂载已禁用工具，严禁裸露 `/home/dsh/...` 容器路径；业务应用随包专员统一用原生 `@deepseek-ai/dsh-agent-preset` 声明。
5. **`P-CHECK-5` 100% 纯离线与零公网/遥测泄漏（Zero Public Net & Telemetry）**：清零遥测上报、公网 DoH、在线自检、外部字体/CDN 链接，且全部依赖在内网 `Verdaccio` 离线可解。
6. **`P-CHECK-6` 单点清单结构化登记与沙箱门禁校验（Manifest Ledger & Automated Gate）**：内置插件登记于 `deploy/plugins-manifest.json`，外部上传包经 `preflight` 沙箱预检通过后入库。

### 现役 11 款工作台插件正交边界与联动关系总表

| 插件 ID | 唯一能力域（`capability_domain`） | 占用槽位 / 路由 / 工具面 | 与底座及其他插件的协同 / 互斥消解 |
| --- | --- | --- | --- |
| `dsh-univer-office@0.6.2` | `office-preview-edit-suite` | 右侧栏 `exts: univer/xlsx/csv/tsv/docx/pptx`；`/univer-api/*`、`/univer-viewer/*`、`/uf/*`（`jhub_patched` + WSS）；`univer_*` 工具与技能 | **现代办公文档预览即编辑唯一主责**；已关停上游 `office-kit`、`skill-office`、`tool-office` 及旧 `dsh-office-kit`；对称修复 `w:docGrid/@w:charSpace` `204.8` 倍字距与网格步长缺陷、放宽大文件网关超时并接入公文字库；老 `.doc/.xls/.ppt` 由 `dsh-web-library` 联动 `doc-service` 只读保真预览并一键转新版交 Univer 编辑 |
| `dsh-sgcc-sso-auth@1.0.0` | `intranet-sso-mail-auth` | `conversation.input.left#dsh-sgcc-sso-auth-btn` + `#q-portal-host` 登录弹窗；`/api/dsh-sgcc-sso/*`（`native_subpath`） | **内网统一认证与邮箱纯 API 会话同步唯一主责**；会话共享于 `.sgcc-sso-state/` 供 `sgcc-intranet-mail` 与 `skill-sgcc-isc-jump` 跨系统免密跳转复用 |
| `dsh-md-plus@0.6.2` | `markdown-diagram-code-enhance` | DOM 监听 `.md-code-block` 与 Markdown `table`；`/dsh-md-plus/*-runtime.js`（`jhub_patched`） | 负责 Mermaid 流程图缩放导出、长表冻结复制与语义块；已屏蔽右下角常驻悬浮齿轮 |
| `dsh-genui@0.3.4` | `inline-interactive-data-cards` | `conversation.chat.node#assistant-step`；`/api/dsh-genui/prompt`、`/dsh-genui/runtime.js`（`jhub_patched`） | 负责 `schemaJson` 交互图表看板；底栏按钮隐藏并统一归口偏好设置 |
| `@deepseek-ai/dsh-experimental-session-titles-bundle` | `session-title-generation` | 宿主事件生成多轮动态标题 | 自动禁用单首句 `session-title-llm`（优先走 `dsh-fast` 轻量模型池） |
| `@deepseek-ai/dsh-experimental-session-search` | `session-history-search` | 隔离作用域 `:memory:` SQLite；`session_query` 工具 | 专管跨历史会话原始问答全文检索，与资料库及长期记忆正交 |
| `dsh-message-rewind@1.4.1` | `message-edit-and-rollback` | `conversation.chat.node#user`、`shell.overlay#message-rewind.dialog`；`/message-rewind/*`（`rpc_relative`） | 专管用户消息行重新编辑与会话回滚分叉 |
| `@showin2333/dsh-plugin-share-image@1.1.3` | `conversation-share-image` | `conversation.chat.assistant-actions#share-image-message`、`shell.overlay#share-image-preview` | 挂载于助手回复底部操作条，采用「渝电光明」青衡品牌水印 |
| `meow-memory@0.33.4` | `cross-session-personal-memory` | 隐藏折叠哨兵 `conversation.composer.dock` / `session.header.actions`；`/meow-memory/*`（`jhub_patched`）；`memory_*` 工具；`/dream`、`/meow-trust` 命令 | 专管跨会话偏好与术语沉淀，青衡折叠卡片形态且零容器路径泄漏 |
| `gongwen-skill@2.17.0`（按需） | `gbt9704-gongwen-compliance` | 纯宿主 `gongwen` 工具与 `gongwen-skill` 技能（`drop_client: true`） | 专项 GB/T 9704 合规审校与修订留痕后处理工具，全量纯离线 |
| `dsh-mask@0.2.29`（按需） | `pre-llm-pii-masking` | 宿主 `agent/pre-step` 与 `tools/post-execute` 拦截器；`mask_test` 工具；`/mask` 命令 | 模型入站前敏感个人信息正则脱敏，还原文件落入工作空间可访问目录 |
