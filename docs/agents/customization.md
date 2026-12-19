# 上游 DSH 定制形态与升级维护账本

对上游 `@deepseek-ai/dsh`（当前锁定 `0.3.0-rc.4` + Node 24，见 `deploy/instance/Dockerfile`）的一切定制严守三种合法形态，**严禁直接修改 `node_modules` 内的上游构建产物（零文件手术）**，确保未来上游 DSH 版本更新时对员工无感知平滑升级、个人工作空间与会话数据 100% 无损保留。

## 一、三种合法定制形态

1. **一对一插件替换（首选）**：要改上游插件 A 的界面或行为 → 在 `admin-patch.mjs` 将 A 设为 `disabled: true`，编写自有插件 `dsh-web-*` 注册同一槽位或同名服务顶替。
2. **声明式减法（`disabled: true`）**：内网不可用或由平台统一接管的上游插件，在 `admin-patch.mjs` 中声明禁用，使其根本不被加载。
3. **增量挂载（`insert` / 影子包解析）**：新增平台宿主插件经 `--patch` 的 `insert` 注入；确无 Cordis 配置口的纯常量模块（仅官方按需目录一处），利用 Node 就近模块解析放置转发影子包。

---

## 二、系统必须件维护表（`DSH_PLUGINS` 预装 6 件 · 预烘焙入 Golden Profile）

位于 `deploy/instance/plugins/`，在镜像构建期连同 14 款全员通用默认开启插件一并预烘焙入 `/opt/dsh-web/golden-profile`，实例秒级启动即就绪，属于平台骨架，不进入工具箱目录卡片，用户不可卸载：

| 自有插件包 | 顶替或扩展的上游条目 / 包 | 消费或提供的上游契约 | 功能与跨模块联动 | 升级 `@deepseek-ai/dsh` 时核对点 |
| --- | --- | --- | --- | --- |
| **`dsh-web-library`** | 增量新增平台一级「资料库」整页与 `@` 触发器（不覆盖上游原生 `documentPreviews`） | 客户端：`slots`（`main` 主面板 `library` + `sidebar.panellist` `order: -20` 侧栏「资料库」入口）、`sidebarRight`、`inputTriggers.registerSource`、三级问答范围弹窗、`layout`、`locale`；<br>宿主：`connection.fetch.register`（`/api/dsh-web-library/*`），流式读写映射 `/home/dsh/工作空间` 多级目录树，内置 7 天 `.trash/` 回收站与配额水位条，支持 `.ofd` 与旧版 `.doc/.xls/.ppt` 经 `doc-service` 保真预览与显式转新版 | 提供与 `/home/dsh/工作空间` 同源的个人多级文件管理、7 天防误删回收站及同源对外 `/api/open/v1/library/*` 流式代理后端；`.xlsx/.csv/.tsv/.docx/.pptx/.univer` 由 `dsh-univer-office@0.6.2` 侧栏独家接管；`.ofd` 与老 `.doc/.xls/.ppt` 经 `doc-service` 保真预览。 | 核对 `sidebar.panellist` 排序权重、`sidebarRight.openResource` 资源地址格式及 `inputTriggers.registerSource` 签名。 |
| **`dsh-web-market`** | 整页顶替 `ui-plugin-manager`、`ui-plugin-market` 及 `ui-agent-preset`，承担原生业务应用热挂载、统一数字员工花名册、`PTC` 热插拔与智能会议纪要 | 客户端：`slots`（`main` 主面板 + `sidebar.panellist` `order: -10`「工具箱」入口及动态业务应用导航项 + `conversation.hero.agentPreset` + `conversation.session.header.actions` + `conversation.chat.node`［`dsh-turn-speaker`］+ 引用条带 + `conversation.input.left`［极速/思考两档切换、智能会议纪要抽屉与装备条］）、`uiConversation`、`sessions`、`uiWorkspace`、`remote`、`locale`；<br>宿主：`agentPresets.register()`（动态插拔 `@deepseek-ai/dsh-tool-executor-ptc`）、`mcpManager.register()`、`/api/dsh-web-market/*` | 渲染「工具箱」（含旁路视频 `HTTP 206` 播放、手册预览、归口部门与启用人数、离线 Scalar 服务中心、工坊 8 项离线体检）；支持数字员工 `PTC` 并发编排免打包 0 秒热切换、极速/思考两档切换及 30 秒分片防丢长时会议声纹转写与纪要生成。 | 核对 `agentPresets.register`、`@deepseek-ai/dsh-tool-executor-ptc` 挂载参数及 `conversation.*` 槽位。 |
| **`dsh-web-nav`** | 一对一顶替 `ui-settings-account`、`ui-settings-general` 及 `sidebar.brand.name`，承载个人长期记忆可视化治理、管理员专属脱敏轨迹导出、全局快捷键、新手漫游、顶栏公告、问题反馈与管理员巡检模式 | 客户端：`slots`（`sidebar.brand.name`、`sidebar.settings`、`settings.launcher`、`settings.section`、`settings.general.item`、`conversation.session.header.utilities`）、`theme`、`configForms`（默认 `ui-chat.transcriptView='compact'` 简洁步骤展示）、`locale`（含 `schedule.manager`/`schedule.catalog` 定时任务中文化）、`connection`、`shortcuts`（注册 `Ctrl/Cmd + K` 全局指令面板）、`uiConversation`（`#inspect_session=` 定位原生轨迹）；<br>宿主：`connection.fetch.register`（`/api/dsh-web-nav/memory*` 直连个人 `$DSH_HOME/memory/memory.db` 并幂等迁移存量 `.dsh-meow/memory.db`，受 `front-proxy` 巡检只读拦截保护；`/api/dsh-web-nav/session-trace/export` 仅限 `platform-admin` 访问） | 渲染「渝电小信」新徽标与身份胶囊、居中设置弹窗（`账户` / `个人记忆`［全部记忆与时间线 CRUD］/ `偏好设置`）、仅管理员可见的顶栏「导出轨迹」诊断报告按钮、顶栏可关闭系统公告、首登 30 秒三步漫游、`Ctrl/Cmd + K` 指令面板、一键问题反馈弹窗，以及管理员跨实例巡检时的只读横幅与 `sessionStorage` 隔离定位。 | 核对 `sidebar.*` / `settings.*` / `conversation.session.header.utilities` 槽位、`ctx.shortcuts`、`configForms` 与 `uiConversation` 接口。 |
| **`dsh-web-browser-sidebar`** | 一对一顶替 `ui-sidebar-browser` | 客户端：`sidebarRight`、`sidebarRightTabs.register`、`slots`、`defineStore`、`locale`；<br>宿主：`/api/dsh-web-browser/*` | 右侧栏迷你受控浏览器面板（支持 `←`/`→`/`↻`、可编辑地址栏、多标签切换、`实时浏览器 \| 操作回放` 切换、红框关键帧回放与登录/验证自动暂停交互手登，发新对话自动让回手动控制权）。 | 对照 `dsh-client-ui-sidebar-browser` 的 `sidebarRightTabs` 协议。 |
| **`dsh-web-entry-menu`** | 一对一顶替 `entry-customization` | 客户端：空动作占位 | 隐藏左侧栏冗余「更多」菜单，平铺全部一级入口。 | 对照 `SidebarRoot` 空列表判定逻辑。 |
| **`dsh-web-default-model`** | 一对一顶替 `agent-default-model` | 宿主：`ctx.provide('agentDefaultModel', ...)` | 默认绑定内网极速模型池路由，对员工隐藏底层模型名称菜单并配合前端「极速 / 思考」两档动态切流。 | 核对上游 `agentDefaultModel` 接口签名。 |

---

## 三、启动补丁宿主件、Golden Profile 与容器守护进程（`deploy/instance/`）

| 组件 | 挂载位置 | 职责说明 | 升级上游 DSH 时核对点 |
| --- | --- | --- | --- |
| **`admin-patch.mjs` + `compaction-policy.mjs` + `dsh-web-token-meter.mjs` + `ptc-syntax-guard.mjs` + `dsh-web-attachment-guard.mjs` + `dsh-web-speech.mjs`** | `start.sh` 生成 `/tmp/dsh-admin.patch.yml` 与 `/tmp/dsh-headless.patch.yml` | 注入 `llm-pi-ai` 内网极速/思考及后台专用 `dsh-memory` 逻辑模型池配置、统一纯比例零硬编码压缩与溢写策略（`compaction-policy.mjs`，默认 `0.82/0.12` 与 `spill-policy` 按窗口 2% 派生 `maxInlineTokens=2560`［128K］，全参数 `/ops`/环境变量动态可配，并由 `dsh-compaction-weave@0.8.24` 接管分层压缩，彻底退役手写 `dsh-web-microcompact.mjs`）、经标准 Cordis `tokenMeter` 接缝实现中文 CJK 精准计费与压缩后按比例重锚（`dsh-web-token-meter.mjs`）、配置基础层 `ptc-runtime` 默认 `300s` 超时并通过 `ptc-syntax-guard.mjs` 基于 `0.3.0-rc.4` `ToolsService.execute` 提供直调已注册工具兼容桥/双重 JSON 参数解包与 TypeScript/无损 JSON 返回值语法自愈提示、通过 `dsh-web-attachment-guard.mjs` 拦截缺失磁盘图片自动 `image/offload`（根治 `ATTACHMENT_NOT_FOUND`）、挂载原生语音输入组件（`dsh-web-speech.mjs`）、剥离原生 `preset-cordis` 公网 `tool-web` 与 `0.3.0-rc.4` 云端/重复预设。 | 核对 `llm-pi-ai` 配置结构、`spill-policy`、`tokenMeter`、`tools.execute`/`selectRoot`、`dsh-tool-registry-ptc`、`ptc-runtime`、`attachments.imageHostPath` 与 `ctx.speechToText.register` 签名。 |
| **`dsh-web-compat.mjs` + `dsh-web-compat-dom.js` + `build-compat-bundle.mjs`** | `admin-patch` 首位注入 + 复用于 Univer Viewer、`/ops` 与 `/api-docs` | **国网安全浏览器（Chromium 88+）全站零侵入离线兼容层**，并配合 `community-bundles.py` `esbuild --target=chrome88` 构建期语法降级。 | 复核新增现代 ES/CSS 特性与 `core-js-builder` 目标版本。 |
| **`golden-profile` + `preinstall-plugins.sh` + `fulfill-plugins.sh`** | 构建期预烘焙于 `/opt/dsh-web/golden-profile`，启动期差量同步 | 默认配置实例秒级复用镜像预烘焙 Profile（零 `pnpm` 解包）；程序镜像与用户持久卷物理分离保障无感升级。 | 核对 `dsh plugin --profile web` 目录结构。 |
| **`run-standaloneproxy.py` + `front-proxy.cjs`** | 容器 `:8888 -> :8889 -> :3080` | 并行预启动 `:8889` Tornado 反代（动态读取 `/tmp/.dsh-upstream-cookie`）、`210MB` WebSocket 帧上限、`Host/Origin/Cookie` 归一化，并在 **`front-proxy.cjs` 实施管理员跨实例巡检服务端只读硬护栏（直接 `403` 阻断非属主管理员访问终端、受控浏览器交互、SSO 状态与资料库写删接口）**。 | 核对实例写路由清单与巡检身份头签名。 |
| **`host-token.mjs` + `dsh-web-mcp.mjs` + `dsh-open.py`** | 宿主内存隔离令牌 + `127.0.0.1:18935` | 读后即焚加载 Hub 令牌，提供免密钥直连 `/api/open/v1/*` 的回环代理、`dsh-open` 多模态/快速决策 CLI 与 `soffice` 转换桥接。 | 核对 `mcpManager.register` 协议。 |
| **`dsh-web-activity.mjs` + `dsh-web-recover.mjs` + `dsh-web-branding.mjs` + `dsh-web-workspace.mjs` + `audit-watch.mjs` + `browser-gate.mjs`** | 宿主补丁与后台守护 | 运行期活跃上报、防抖恢复看门狗、「渝电小信」品牌与按 `mtime` 缓存异步流式 49 款字库投喂、会话删除与 `present` 交付物审计上报、受控浏览器门面。 | 核对各对应上游事件与会话 `.jsonl.zstd` 格式。 |

---

## 四、上游插件禁用与保留边界（`admin-patch.mjs`）

- **`internetOnly`（25 项，强依赖公网必关）**：`deepseek-account`、`deepseek-auth`、`llm-deepseek-account`、`llm-deepseek`、`deepseek-llm-api-extensions`、`cli-account`、`mcp-account`、`ui-connector-account`、`ui-settings-account`、`ui-account-notifications`、`web-search-deepseek`、`web-deepseek-api`、`tool-web`、`ui-settings-web-search`、`forge`、`forge-github`、`forge-session`、`forge-panel`、`webhook-github`、`otel`、`session-telemetry-otel`、`desktop-product-telemetry`、`session-log-deepseek`、`deepseek-chat-import`、`plugin-package-inventory-deepseek`。
- **`platformManaged`（由平台自有组件接管、与 Univer 冲突或简化首屏停用）**：`office-kit`、`skill-office`、`tool-office`、`tool-document`、`ui-plugin-manager`、`ui-plugin-market`、`ui-agent-preset`、`ui-model-selection`、`preset-ptc`、`preset-minimal`、`ui-settings-general`、`ui-settings-plugins`、`ui-settings-plugin-inventory`、`ui-settings-shell`、`ui-settings-agent-loop`、`ui-settings-subagent`、`ui-permission`、`ui-settings-session-log`、`ui-sidebar-browser`、`entry-customization`、`agent-default-model`、`directory-picker`、`ui-directory-picker-browse`、`ui-directory-picker-native`、`ui-settings-models`、`ui-open-in-app`、`ui-message-feedback`、`message-feedback`、`command-feedback`、`ui-brand-official`、`product-analytics`、`session-log-download`、`experimental-liveshare`、`ui-plugin-recommendations`、`client-ui-plugin-recommendations`、`plugin-recommendations`、`ui-creation-recommendations`、`creation-recommendations`、`client-ui-creation-recommendations`、`experimental-cot-translation-bundle`、`experimental-ralph-bundle`。
- **必须保留的核心、定时任务、PTC 运行时、快捷键、终端与轻量预览项**：`api-remotes`、`remote-access`、`schedule` / `tool-schedule` / `ui-schedule`（左侧栏「定时任务」+ 平台休眠定时唤醒与执行完自动回收闭环）、`ptc-runtime`（`@deepseek-ai/dsh-ptc-runtime-node`）、`shortcuts`（`@deepseek-ai/dsh-client-shortcuts`）、`ui-settings`、`ui-theme`、`plugin-market`、`preset-standard`、`preset-cordis`（去联网版）、内置右侧栏终端（`ui-sidebar-terminal` / `terminal-controller`）、`ui-sidebar-documentpreview` + `ui-sidebar-files`。

---

## 五、能力目录中的 18 款纯离线工作台插件（单一清单源 `deploy/plugins-manifest.json`）

上游官方可选 bundle（`market-bundles.py`）与精选纯离线社区/内网定制 DSH 插件（`community-bundles.py`）及平台目录种子（`catalog.py`）统一从 **`deploy/plugins-manifest.json`** 读取定义：

- **默认开启（13 项纯离线通用办公与平台基础对话增强插件，随 Golden Profile 预烘焙开箱即用）**：**`dsh-univer-office@0.6.2`**（去水印同源定制包，Word/Excel 默认直编与 PPT/PDF/OFD/旧 Office 高清页卡，已精简与 `dsh-ppt` 重叠的演示技能）、**`dsh-compaction-weave@0.8.24`**（纯离线四层上下文工程引擎：L1 尾部溢出 `12000` 字 + L2 30 分钟闲置 0-LLM 轻压缩 + L3 自动压力遮蔽与 `8%` 保留 + L4 手动 `/compact` `manualRetainTokens: 0` 彻底折叠与 `zstd` 归档回查，替代手写 `dsh-web-microcompact`）、**`dsh-ask-selection@0.2.1`**（划词右键追问与局部改稿）、**`dsh-md-plus@0.6.2`**（Mermaid 流程图直渲与长表折叠）、**`dsh-genui@0.3.6`**（内联交互图表看板，卡片渲染器常驻就绪、作者规范按需通过 `skill:dsh-genui` 加载省约 18K 首轮 Token）、`@deepseek-ai/dsh-experimental-session-titles-bundle`、`@deepseek-ai/dsh-session-auto-resume`（重启中断任务断点恢复）、`@showin2333/dsh-plugin-share-image@1.1.3`（「渝电小信」青衡品牌水印）、**`dsh-prime-memory@0.36.0`**（跨会话个人长期记忆，纯后台异步批量 L0→L3 蒸馏、走独立 `dsh-memory` 逻辑档位不阻断主对话、8 类密钥脱敏、纯离线 SQLite FTS5 + jieba 中文分词，剥离冗余客户端 UI 并封印全部内部管理/图谱/反刍/冲突/槽位工具精准收口至 3 个核心工具）、`dsh-sgcc-sso-auth@2.2.0`（国网内网邮箱［含安全登录、弹窗内 `L-100514` 纯 API 短信二次认证、统一 TGC 票据签发、受控浏览器同步兜底与随包 `sgcc-intranet-mail` 技能］，单插件合一）、**`dsh-ppt@1.3.2`**（纯离线专业 PPT 生成与美化工具集，13 个按需懒激活 `ppt_*` 工具）、**`dsh-message-rewind@1.7.8`**（历史消息编辑与回滚）、**`dsh-language-guard@0.4.1`**（中文思考与过程语言锁定，B 档精简常驻提示词零 KV Cache 破坏、默认剥离侧栏快切保持极简并支持 `/language` 临时切换）。
- **放能力目录按需开启（5 项按需增强插件，不默认增加界面或首轮 Token 噪音）**：**`@deepseek-ai/dsh-experimental-session-search`**（跨历史会话原始事件检索，工具箱按需开启）、**`@deepseek-ai/dsh-timeline`**（多步骤任务时间线视图）、**`dsh-kill-ai-slop@0.8.2`**（成品材料去 AI 味与三维逻辑质检，工具箱一键开启省首轮 7 工具声明开销）、**`@jeffreylong/dsh-mindmap@0.2.1`**（右侧栏思维导图查看与编辑）、`dsh-xmind-excel@1.0.6`（思维导图转 Excel 推进台账）。
- **已退役清退项（随 `retired_builtin_ids` 自动卸载）**：`mcp-pdf`（已将目录探查与分页精读并入 `skill-pdf-toolkit`）、`mcp-fetch`（已统一收口至原生 `web_fetch`）、`dsh-web-microcompact`（手写微压缩脚本，已整体替换为成熟 MIT 开源分层引擎 `dsh-compaction-weave`）、`meow-memory`（前台内联反思阻断体验，已整体升级为纯后台批量蒸馏的 `dsh-prime-memory`）、`gongwen-skill`（已收敛至唯一 `skill-sgcc-word` 引擎）、`@deepwhale-cn/dsh-doc-merge`（已吸收合入 `skill-sgcc-word merge` 与资料库批处理）、`dsh-prompt-bar`、`dsh-mask`、`dsh-plugin-translation`、`dsh-composer-expand`、`dsh-task-anchor`、`dsh-session-bell`、`dsh-local-share`、`dsh-todo-checklist`、`preset-office-ops`、`dsh-office-kit`、`dsh-deepread`、`dsh-markdown-editor-typora`、`dsh-notify-me`、`dsh-drawai`、`dsh-file-review`、`dsh-agent-compare`、`dsh-office-tools`、`dsh-excel-chat`、`@tt-a1i/archify-dsh`、`dsh-context`、`@caoxiaoa/dsh-office-desk`、`dsh-ppt-master-wrapper`、`@deepwhale-cn/dsh-doc-qc`、`dsh-doc-share`、`mcp-office-toolkit`、`mcp-enterprise-utils` 及全部编造业务分身专员与重叠技能。

---

## 六、插件准入与防撞车六维审查规约（`P-CHECK-1` ~ `P-CHECK-6`）与正交关系总表

凡向底座新增、升级或经 `/ops` 导入任何功能插件或业务应用（`.tgz`），必须通过以下六维正交审查（由 `tools/repo-check.py`、`POST /api/admin/catalog/preflight` 离线兼容性测试器与契约单测联合把关）：

1. **`P-CHECK-1` 能力域唯一与存量冲突清零（Capability Orthogonality）**：每一细分能力域只立唯一主责插件（`capability_domain` 全局唯一），同类旧组件须在 `admin-patch.mjs`、`presets.mjs` 或 `retired_builtin_ids` 同步关停；全平台办公文档与表格预览、定位及受控改稿统一复用 `dsh-univer-office` 与 `@dsh-web/ui`（`<DocumentSurface />` / `mountOfficeBuffer()`），`preflight` 硬拦截捆绑 `superdoc`、`@onlyoffice/*`、`@fortune-sheet/*`、`luckysheet` 等重复文档或表格引擎的扩展包。
2. **`P-CHECK-2` 前端槽位、浮层层级与品牌一致性（UI Slot, Z-Index & Brand Coherence）**：剥离已停用的 `ui-plugin-manager` / `ui-settings-plugins` 注入项，并由 `dsh-web-nav` 统一过滤外部功能插件顺带塞入「设置」弹窗的独立外部密钥或引擎私货页签（`设置` 仅保留平台核心的 `偏好设置 / 个人记忆 / 账户信息`）；普通功能插件如需提供独立可视化工作台（如 `dsh-ppt` 演示文稿工作台）须在 `plugins-manifest.json` 显式登记 `multi:sidebar.panellist#<id>` 并剥离公网更新弹窗；独占槽位与预览后缀零重叠，禁挂右下角常驻遮挡浮层，通过青衡 `ui-lint` 校验且无上游鲸鱼水印。
3. **`P-CHECK-3` JupyterHub 子路径与 HTTPS/WSS 同源适配（Subpath & TLS Safety）**：前端请求必须适配 `/user/<username>` 子路径（`native_subpath` / `rpc_relative` / `jhub_patched`），HTTPS 下严禁降级 `ws:`。
4. **`P-CHECK-4` 智能体工具、技能与数字员工提示词零矛盾（Agent Tool/Skill/Preset Coherence）**：严禁普通功能插件私注野生预设或挂载已禁用工具，严禁裸露 `/home/dsh/...` 容器路径；业务应用随包专员统一用原生 `@deepseek-ai/dsh-agent-preset` 声明。
5. **`P-CHECK-5` 100% 纯离线与零公网/遥测泄漏（Zero Public Net & Telemetry）**：清零遥测上报、公网 DoH、在线自检、外部字体/CDN 链接，且全部依赖在内网 `Verdaccio` 离线可解并经 `chrome88` 语法兼容处理。
6. **`P-CHECK-6` 单点清单结构化登记与沙箱门禁校验（Manifest Ledger & Automated Gate）**：内置插件登记于 `deploy/plugins-manifest.json`，外部上传包经 `preflight` 沙箱预检通过后入库。

### 现役 18 款工作台插件正交边界与联动关系总表

| 插件 ID | 唯一能力域（`capability_domain`） | 占用槽位 / 路由 / 工具面 | 与底座及其他插件的协同 / 互斥消解 |
| --- | --- | --- | --- |
| `dsh-univer-office@0.6.2` | `office-preview-edit-suite` | 右侧栏 `exts: univer/xlsx/csv/tsv/docx/pptx/doc/xls/ppt/ofd`；`/univer-api/*`、`/univer-viewer/*`、`/uf/*`（`jhub_patched` + WSS）；`univer_*` 工具与 5 项核心 Word/Excel 技能 | **全平台办公文档与表格预览即编辑唯一主责**（同步禁用 `0.3.0-rc.4` `tool-document` 并裁剪重叠 `office-pptx`/`univer-slide` 等 7 项冗余技能）；支持启动后台静默预热 Gateway + 常驻导入热进程 + `.gz` 预压缩强缓存 + SHA-256 缓冲快照秒开；`.ofd` 与老 `.doc/.xls/.ppt` 统一渲染免 PDFium 高清可缩放页卡并支持一键转新版 |
| `dsh-compaction-weave@0.8.24` | `layered-context-compaction` | `conversation.input.dock#compaction-weave-progress`（剥离 `settings.section` 与 `plugins.detail.section` 零设置泄密）；`/plugins/dsh-compaction-weave/rpc`（`jhub_patched`）；`history_list`/`history_search`/`history_read`/`context_compact` + `/weave-status` | **分层长上下文压缩与原文归档回查唯一主责**（`mode: replace` 无缝替换 `compaction-basic` 并退役手写 `dsh-web-microcompact.mjs`）；继承 `/ops` 动态 `thresholdRatio`/`retainRatio` 与 `headroomTokens: 0`，预置 `extraReferenceSourceKinds: ['plugin:memory','plugin','memory-surface']` 与 `dsh-prime-memory` 零误拒共存，归档落 `<DSH_HOME>/storages/dsh-compaction-weave/` 自动跨节点持久化 |
| `@deepseek-ai/dsh-session-auto-resume` | `session-interruption-auto-resume` | `shell.overlay#session-auto-resume` | **重启/升级中断任务断点恢复唯一主责**；纯离线原生官包，默认开启 |
| `dsh-sgcc-sso-auth@2.2.0` | `intranet-sso-mail-auth` | `conversation.input.left#dsh-sgcc-sso-auth-btn` + `#q-portal-host` 登录弹窗；`/api/dsh-sgcc-sso/*`（含 `mfa-send`、`mfa-verify`、`import-browser-session`，`native_subpath`）；原生随包技能 `skill:sgcc-intranet-mail` | **国网内网邮箱与安全登录单插件合一唯一主责**；默认开启与对话底栏「内网邮箱」及「设置 → 账户信息」闭环，遇 `L-100514` 短信二次认证直接在弹窗内纯 API 发送并校验短信码（零浏览器、零密码落盘），同时提供可复用 `sgcc_auth.py --json-ticket` TGC 票据签发器，并保留受控浏览器 CDP 导入作为图形验证码兜底；管理员巡检模式下由 `front-proxy.cjs` 服务端硬拦截 `403` |
| `dsh-ask-selection@0.2.1` | `selection-contextual-rewrite` | `sidebar.right.tab.document.actions#ask-selection.registrar`、`conversation.input.overlay#ask-selection.dock` | **划词右键追问与局部改稿润色唯一主责**；纯离线零外部依赖 |
| `dsh-md-plus@0.6.2` | `markdown-diagram-code-enhance` | DOM 监听 `.md-code-block` 与 Markdown `table`；`/dsh-md-plus/*-runtime.js`（`jhub_patched`） | **对话内 Mermaid 流程图缩放导出与长表折叠唯一主责** |
| `dsh-genui@0.3.6` | `inline-interactive-data-cards` | `conversation.chat.node#assistant-step`；`/api/dsh-genui/prompt`、`/dsh-genui/runtime.js`（`jhub_patched`）；按需技能 `skill:dsh-genui` | **内联交互图表看板唯一主责**；默认 `promptMode: off` + 按需注册 `skill:dsh-genui` 省去约 18K 首轮系统提示词开销，同时卡片渲染器全天候在线渲染 ```` ```schemaJson ```` |
| `@deepseek-ai/dsh-experimental-session-titles-bundle` | `session-title-generation` | 宿主事件生成多轮动态标题 | 自动禁用单首句 `session-title-llm`，走极速无思考模型池 |
| `@deepseek-ai/dsh-experimental-session-search`（按需） | `session-history-search` | 隔离作用域 `:memory:` SQLite；`session_query` 工具 | 按需开启，专管跨历史会话原始问答事件检索，日常不与记忆/Weave 回查争抢工具位 |
| `@showin2333/dsh-plugin-share-image@1.1.3` | `conversation-share-image` | `conversation.chat.assistant-actions#share-image-message`、`shell.overlay#share-image-preview` | 挂载于助手回复底部操作条，采用「渝电小信」青衡品牌水印 |
| `dsh-prime-memory@0.36.0` | `cross-session-personal-memory` | 纯宿主引擎（`drop_client` 剥离 3.15MB 冗余客户端 UI）；`/dsh-memory/rpc/*`（受 `front-proxy` 巡检只读保护）；精简 3 工具 `memory_search`、`memory_read_scene`、`memory_write` | **跨会话个人长期记忆唯一主责**（替代前台内联反思的 `meow-memory`）；后台异步批量 L0→L3 蒸馏直走独立逻辑档位 `dsh-memory`（未绑节点自动回退 `dsh-fast`）、8 类密钥写前脱敏、纯离线 SQLite FTS5 + `@node-rs/jieba` 检索（关本地模型下载），统一由 `dsh-web-nav` 在「设置 → 个人记忆」可视化管理并一次性无损迁移旧 `.dsh-meow/memory.db` |
| `dsh-ppt@1.3.2` | `presentation-pptx-authoring` | `sidebar.panellist#dsh-ppt.workbench`（`settings.section#dsh-ppt` 由 `dsh-web-nav` 统一过滤免暴露外部生图私货）；`/api/dsh-ppt/workbench`、`/api/dsh-ppt/download`（`native_subpath`）；`skill:dsh-ppt` 与 13 个按需懒激活 `ppt_*` 工具 | **专业 PPT 生成、导入改稿、离线 HTML 放映与可视化「演示文稿」工作台唯一主责**（已清退早期重叠脚本技能 `skill-sgcc-pptx`）；精准剥离 `@stardustlc/dsh-updates` 公网查更新与更新页脚 |
| `dsh-message-rewind@1.7.8` | `message-edit-and-rollback` | `conversation.chat.node#user`、`shell.overlay#message-rewind.dialog`；`/message-rewind/*`（`rpc_relative`） | 专管用户消息行重新编辑与会话回滚分叉，默认开启 |
| `dsh-language-guard@0.4.1` | `response-language-enforcement` | 纯宿主 `systemPrompt` B 档精简常驻约束；`/language` 命令（`drop_client` 剥离侧栏快切零 UI 噪音） | **内部思考、中间过程说明与工具调用描述中文锁定唯一主责**（替代需额外调用的 `experimental-cot-translation-bundle`）；预置 `manual / zh-CN / B 档 / preserveCodeTerms: true`，100% 保留 GPU Prefix KV Cache，代码/命令/路径/原始报错原样保留 |
| `@deepseek-ai/dsh-timeline`（按需） | `session-task-timeline` | `sidebar.right.pane.tab#timeline`、`conversation.input.dock#timeline`、`timeline_tasks`、`/timeline` | **复杂多步骤任务时间线可视化唯一主责**；按需在工具箱一键开启 |
| `dsh-kill-ai-slop@0.8.2`（按需） | `document-quality-anti-slop-audit` | `settings.section#dsh-kill-ai-slop`；`/api/dsh-kill-ai-slop`（`rpc_relative`）；7 个 `slop_*` 工具 | **文档去 AI 味与三维逻辑体检唯一主责**（已做 `neutralize_public_net` 净化）；默认改为按需开启以节省日常对话首轮 7 个工具声明开销 |
| `dsh-xmind-excel@1.0.6`（按需） | `mindmap-xmind-to-excel-ledger` | 纯宿主 `xmind_inspect`、`xmind_to_excel` 工具与技能 | 将 `.xmind` 思维导图纯离线无损转换为结构化 `.xlsx` 工作推进台账，在工具箱按需开启 |
| `@jeffreylong/dsh-mindmap@0.2.1`（按需） | `mindmap-sidebar-viewer-editor` | 右侧栏 `exts: mm/opml/km/vym/xmind`；`/dsh-mindmap/save`（`jhub_patched`）；`mindmap_outline`、`mindmap_apply` | **思维导图右侧栏查看与编辑唯一主责**；与 `dsh-univer-office` 后缀零重叠，在工具箱按需开启 |
