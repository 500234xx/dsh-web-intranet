# 词汇表

本仓库（底座）与各业务场景仓库共用的标准术语。写 Issue、PR、代码标识、界面文案与测试名时一律使用本表词条，不自造同义词，不沿用已废除旧词（如「渝电光明」「插件市场」「套件」「三档模型」「人机共用远程桌面」「团队知识库」「OnlyOffice 协同」「多人协同编辑」「自动登录凭据保险箱」「按组织子树鉴权」）。

## 平台与场景边界

- **底座（`dsh-web-intranet`）**：多用户企业智能体平台（「渝电小信」）内核，统一负责统一身份认证（ISC OAuth2 / CAS 3.0）、以用户为中心的极简人员与 Excel 能力授权、轻量个人实例编排（镜像预烘焙 Golden Profile 秒级拉起）与多节点池自动负载均衡调度、常驻保活、外部自动化唤醒、极速/思考逻辑模型路由池、组件服务开放网关（`/api/open/v1/*`，含 `decision` System-One 快速决策服务）、个人层级资料库（含防误删回收站）、工具箱旁路展陈与数字员工体系、扩展包离线兼容性测试器、三合一内网软件与依赖源中心、受控浏览器自动化（含登录页暂停人工接管）、双模受控出站代理、五子栈解耦集群编排及管理员原生轨迹只读巡检审计。不含任何垂直业务场景代码与测试。
- **组件服务开放网关与纯透传服务池（Open Capability Gateway，`/api/open/v1/*`）**：面向在线工作台容器、业务应用后端、人工脚本与第三方业务系统统一收口公共能力与外部算力的双向流式标准网关，提供有序服务分类、动态 OpenAPI 3.1 契约（`/api/open/v1/openapi.json`）、在线目录（`/api/open/v1/catalog` 与 `/api/open/v1/directory/{presets,skills}`）、同源个人资料库接口（`/api/open/v1/library/{list,upload,search,download}`）、REST 接口（`/api/open/v1/<service_id>/*`）及同构 MCP 插头（`/api/open/v1/<service_id>/mcp`）。内置 **`agent`（基于 `dsh headless --json` 无损事件流的同步/SSE 与异步 `job_id` 智能体对话接口族）**、**`decision`（对齐 `Jev` / System-One 范式的非生成式结构化快速决策评估契约 `/api/open/v1/decision/evaluate`）**、`idp`（实名身份名录）、`llm`（极速/思考逻辑模型池路由与标准 `/v1/chat/completions`）、`automation`（管理员专属实例唤醒与续跑）、`doc`（无状态容器 `doc-service` 文档与 `.ofd` 转换/转图/抽取/解压）、`vision`、`speech`（含短语音转写与 `diarize=true` 多人声纹分离）及任意管理员登记的纯透传组件服务池。
- **服务中心（Service Center，`/services/platform/api-docs`）**：基于 **FastAPI 原生 OpenAPI 3.1** 与离线内置开源 **Scalar API Reference（`@scalar/api-reference`，MIT 许可证，零公网 CDN）** 构建的企业级交互式接口手册门户。在工作台「工具箱 → 服务中心」与独立同源路由双入口向所有已准入登录用户开放，按有序服务分类动态汇总展示平台智能体对话、快速决策、逻辑大模型、公共文档、资料库、身份目录、MCP 工具及后台登记的全部组件服务，支持多语言调用代码生成（`cURL/Python/JS/Java`）、当前登录态或绑定 `subjects` 人员边界的 `ak-*` 密钥在线沙箱实测及 `openapi.json` 一键导出。
- **业务应用（如「督办」「项目审计」）**：以独立仓库维护、按 100% 原生 `@deepseek-ai/dsh` Bundle（`.tgz`）交付并挂载于工作台左侧一级主导航的业务场景系统。支持两种形态：① **纯实例宿主型原生应用**（包含前端界面、宿主服务与可选原生 `cordis.patch.yml` 数字员工预设，直接运行于个人隔离容器并调用开放网关）；② **带独立后端的全栈/服务型应用**（支持 Mode A 包内附 `service/Dockerfile` 由 `guardian` 在 `32200~32299` 固定端口段自动构建起容器 `dsh-app-<名>` 并经 `/services/platform/apps/<名>/*` 同源反代，以及 Mode B 独立部署容器登记至 `platform_services` 经 `/services/<名>/*` 或 `/services/platform/apps/<名>/*` 双路同源反代；上架更新 `.tgz` 目录项时自动保护活跃 Mode B 服务地址与令牌不被覆写，且 `/api/*` 异常统一返回结构化 JSON）。
  _禁用旧混称_：工具箱插件
- **运营管理台（`/ops`）**：平台管理员集中治理工作面，对齐国网人工智能管控语系收敛为 **「1. 数据看板、2. 运营管控、3. 运维监控、4. 基础管控」** 四大板块；遵循「完整数据列 + 多维筛选排序，不拆空洞子菜单」原则，内置三 Sheet `.xlsx` 成效报表导出、旁路展陈媒体维护、免 SSH 容器/实例日志查看器、用户问题反馈工单（一键直跳原生轨迹巡检）、扩展包离线兼容性测试台、人员与能力授权 Excel 一表导入及一键逻辑备份导出。
- **以用户为中心的准入与能力授权（User-Centric Access & Grants）**：工具箱与业务应用上架仅声明 **`全员默认可用（public）`** 或 **`需按人授权可用（assigned）`**；所有登录准入与可用场景/插件/数字员工/技能勾选统一收口在「用户与权限」侧按人员配置（支持新登录实名用户默认准入策略开关、按单位/部门文本筛选批量赋权与 Excel 模板一键批量导入，严禁依赖脆弱组织树或自动派生假组织节点）。
- **DSH 实例、Golden Profile 极速冷启与热实例预拉起池（Pre-warm Pool）**：每名获准入员工独享的隔离容器（`32300~32499` 确定性宿主端口池，单实例默认内存配额 `4g` 可配）。镜像构建期已将 6 个系统必须件与 10 个默认开启功能插件预装入 `/opt/dsh-web/golden-profile`（落节点本地高速盘，硬链接秒级克隆），启动期采用非阻塞异步白名单 DNS 解析、单次批量插件履约及 `dsh web` 与安全反代并行拉起（冷启压缩至 `~5s`）；同时 `guardian` 在节点内存充裕时自动为已准入活跃员工及新授权/重置环境员工后台静默预拉起热实例（登录 `< 1s` 零等待直入工作区），配合共享存储承载 `/home/dsh/工作空间` 与轻量会话状态，实现跨节点漂移零丢稿及一键重置回退黄金环境。
- **五子栈解耦集群与 `31081+` 全高端口矩阵**：部署层拆分为 `01-data`、`02-mirrors`、`03-llm-gateway`、`04-core`、`05-worker` 五个正交子栈；对外正式门户锁定 `31081`（`31082` 留作备控灰度，支持一键自签根 CA + SAN HTTPS 与独立 HTTP 引导跳转端口），集群内网节点间通信统一落在 `32101 ~ 32499`。

## 数字员工、极速 PTC 模式与工具箱体系

- **数字员工（Digital Employee）**：面向特定岗位或业务场景封装的智能体角色（底层 100% 对应原生 `@deepseek-ai/dsh-agent-preset`），组合了角色指令、技能、MCP 工具连接、开场引导词及可选 **`PTC`（编程式并发工具调用 `@deepseek-ai/dsh-tool-executor-ptc`）** 热开关。无论是在线可视化组装的专员，还是业务应用 `.tgz` 包内 `cordis.patch.yml` 原生声明的专员，均合入唯一【数字员工】目录统一维护，运行时保留原生专属工具树不覆盖。
  _禁用混称_：Agent 预设、Bot、套件、`dsh.digitalEmployee` 私有字段
- **通用助手**：平台底座唯一默认开启的全能日常办公智能体身份（直接统揽全套通用文档/表格/PPT/PDF/统计图/语音纪要/多模态网关/内网邮箱与受控网页能力，底座严禁编造采购合同审校、预算对账、门户采编等虚拟业务分身专员；真实业务数字员工如「项目审计专员」仅由已授权的独立业务场景包挂载）。
- **DSH 扩展开发助手（去联网版原生 `preset-cordis`）**：平台按需开放的原生扩展研发角色，剥离公网搜索后完整保留 DSH 官方 `dsh-doc` 研发文档模板库、`tool-cordis` 运行时反射与内网底座定制规范技能 `skill-dsh-intranet-spec` 双份知识库。
- **极速模式与思考模式（Fast + PTC vs Thinking）**：面向员工隐藏底层模型名称菜单，仅在对话输入框提供 **「极速 / 思考」** 两档切换（默认固定「极速」：由网关注入关闭思考参数并默认启用原生 `PTC` 1 轮并发工具编排，同时支持可选接入 `decision` System-One 服务毫秒级前置分流；后台保留极速档 `PTC` 独立开关）。
- **统一语音输入与录音转写（Unified Voice Studio）**：对话输入框底栏合并短语音听写与长时会议录音为唯一 **「语音」** 入口，同时支持一句话极速转文字直填输入框、30 秒分片防丢长时录音、本地音频上传与多人声纹分离转写，转写结果支持一键插入当前对话或直出标准可编辑 `.docx` 纪要（及跨场景推送督办立项）。
- **技能（Skill）**：遵循行业通用 Agent Skills 标准（`SKILL.md` + 可选 `references/`、`templates/`、`scripts/`），以 `.md` 或 `.zip` 交付的纯通用方法论与确定性脚本单元（严禁混入编造的垂直业务规则），下发至 `$DSH_HOME/skills/` 秒级热生效。
- **底座脚本客户端（`dsh-open`）与外部服务透传网关**：面向容器内智能体（含极速 `PTC` 并发编排）与外部自动化脚本提供的零密钥命令行工具，全子命令支持 `--json` 结构化输出，覆盖能力与人员名录（`catalog` / `directory`）、个人资料库（`library`）、智能体任务（`agent`）、文档与多模态（`convert / extract / archive-* / ocr / asr / diarize / tts / image / embed / rerank`）、System-One 快速判断（`decide`）及通用外部服务调用（`call`）。外部内网业务系统改造的 CLI 脚本直接放入标准 `Skill (.zip)` 的 `scripts/` 目录，通过本机免密回环口 `http://127.0.0.1:18935/api/open/v1/<service_id>/*` 调用后台登记的透传服务，由平台网关完成人员级权限校验（`public` / `assigned`）、服务端密钥 Header 代注入、`X-DSH-Caller` 实名透传与 `usage_daily` 计量，确保生产密钥零进个人容器。
- **MCP 工具连接（Connector）**：遵循标准 MCP 协议（`stdio` 或 `Streamable-HTTP`）接入的工具服务，员工对话底栏与技能统一收口于 **「技能与工具」**。
- **功能插件（Workbench Plugin）**：100% 遵循原生 `@deepseek-ai/dsh` Bundle（`.tgz`）公网同构标准（零私有包字段，展陈视频与手册由平台控制面旁路挂载），单一事实源 `deploy/plugins-manifest.json` 维护 14 款正交纯离线插件（10 默认开启 + 4 按需开启，凡被底座原生或 `Univer` 上位覆盖的重复插件一律清退）。
- **扩展包离线兼容性测试器（Bundle Compatibility Tester）**：`/ops` 与工具箱开发者中心内置的无副作用内存沙箱预检门禁（`POST /api/admin/catalog/preflight`），执行 7 项静态与冒烟体检。
- **工具箱（Toolbox）**：员工左侧栏唯一的能力开关、个人组装与研发集成中心，按受众正交拆分为三栏：① **「能力目录」**（普通员工启停开关 + 演示视频/手册/归口部门查看，无重点推广置顶干扰）；② **「我的工坊」**（个人自建数字员工/技能/连接器及申报共享）；③ **「开发者中心」**（一站聚合开放能力接口服务中心、内网 pip/npm/驱动软件源、标准扩展脚手架下载与 7 项离线兼容性自测）。
- **内网软件源**：底座内置的三合一纯手动托管离线源，涵盖 Python（`/pypi/simple/`）、Node（`/npm/`）及驱动与工具包（`/artifacts/`）。

## 个人层级资料库、49 款真字库、`.ofd` 与 Univer 在线办公编辑

- **资料库（Personal Hierarchical Library）**：与本人容器 `/home/dsh/工作空间` 1:1 贯通的纯个人多级目录文件管理与问答资料空间，内置 **7 天防误删回收站（`.trash/`）** 与空间配额水位条，支持三级问答范围挂载与 `@` 快捷引用。
- **办公文档与版式预览编辑全平台统一（Univer 直接在线编辑 + 免 PDFium 高清逐页版式图）**：
  - `.xlsx / .csv / .tsv / .docx / .univer` 由去水印定制版 **`dsh-univer-office@0.6.2`**（Apache-2.0）独家接管，**打开即默认直进 Univer 在线可编辑态（`readOnly=false`，零二段式「切换在线编辑」按钮；仅在 `platform-admin` 跨人只读巡检态或显式历史快照态下强制只读）**，并通过 `@dsh-web/ui` 暴露标准组件与编程接缝（`<DocumentSurface />`、`openDocumentSidebar()`、`mountOfficeBuffer()`，支持初始工作表 `sheet` 与单元格选区 `range` 定位），统一支撑对话交付物右侧分屏、个人资料库页内抽屉、审计文稿与证据原件、以及督办附件与周月报在线直编（严禁业务插件自带 `superdoc`、`@onlyoffice/*`、`@fortune-sheet/*`、`luckysheet` 等第二套文档或表格引擎）；
  - `.ofd` 电子公文/数电发票、`.pdf`、`.pptx` 及旧版 `.doc / .xls / .ppt` 在资料库、对话右侧栏、审计「查看原文」与督办附件预览中统一由 `doc-service`（复用 LibreOffice、Apache-2.0 `OFDRW` 与 PyMuPDF）渲染为免 PDFium 高清逐页 PNG 版式卡片（支持页码定位、缩放与旧版 Office 一键转新版直进 Univer 编辑），资料库全文检索索引同样同源调用 `doc-service` `/v1/extract` 覆盖 `.ofd` 与新旧 Office 全格式；
  - 容器内置开源公文四体并支持通过 `/opt/dsh-fonts` 只读挂载 49 款国网公文、微软雅黑/等线、超大生僻字（ExtB/ExtG）与数学公式真字库，按需异步流式向前端下发 `@font-face`。

## 设计系统、模型池与原生轨迹巡检合规

- **青衡 2.0 设计系统（`@dsh-web/ui`）**：底座与各业务应用共用的克制现代科技感视觉组件体系，引入微环境光顶栏、毛玻璃浮层、1px 微光渐变描边与 `60fps` GPU 合成微动效，零 Emoji 装饰符，外观固定 **「浅色 | 深色」** 二选一。
- **扫视决策态（Scan & Act）** 与 **深度阅读与创作态（Read & Craft）**：列表管理台账采用满宽筛选排序大表 + SWR 零白屏秒切；文档审阅与指令编写采用居中舒适版心。
- **界面禁用词（员工端）**：员工常规界面与回复严禁裸露 `/home/dsh/...` 容器路径、`MCP`、`Streamable-HTTP`、`Playwright`、`无头浏览器`、`Browser MCP`、`Bash`、`System Prompt`、`slug`、规格章节号及 Emoji 装饰符。
- **管理员原生轨迹只读巡检模式（Admin Trajectory Inspection）**：`platform-admin` 可从 `/ops` 安全审计或反馈工单以新标签页打开目标员工实例并自动定位至原生 DSH「轨迹」视图（保留受控浏览器红框关键帧查看器），由实例入口 `front-proxy.cjs` 服务端硬阻断写操作、终端、受控浏览器交互与 SSO 路由并记录 `admin_inspect_instance` 审计。
