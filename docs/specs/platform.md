# 平台底座行为规格（「渝电小信」正式上线定版）

> 本文档为 `dsh-web-intranet`（「渝电小信」）唯一权威行为契约主页；术语定义见 [GLOSSARY.md](../../GLOSSARY.md)，核心架构取舍见 [ADR 0006](../adr/0006-foundation-convergence-personal-library-and-five-stack-cluster.md)、[ADR 0007](../adr/0007-isc-cas-real-integration.md)、[ADR 0008](../adr/0008-production-v3-native-bundle-gateway-and-fast-boot.md) 与 [ADR 0009](../adr/0009-xiaoxin-user-acl-system-one-ptc-and-native-trajectory.md)，上游定制边界与防撞车规约见 [customization.md](../agents/customization.md)。

## 核心定位与三条总准则

1. **公网生态 100% 同构与统一语义准则**：所有插件（原生 `@deepseek-ai/dsh` Bundle `.tgz`）、数字员工（`@deepseek-ai/dsh-agent-preset`）、技能（`SKILL.md` `.md/.zip`）、连接器（MCP）与服务接口（OpenAI API / OpenAPI 3.1）**100% 保持公网原生标准形态，严禁自造私有包格式或私有必填字段**，内网特有的展陈视频、手册与人员授权一律在平台控制面侧挂维护。
2. **全仓零硬编码与权责彻底解耦（「工具只管接入，授权全归人员+Excel」）**：严禁写死任何环境地址、组织/角色/模型 ID、超时或并发阈值；彻底取消按组织子树鉴权（`mode='orgs'`）及假组织树自动派生，所有登录准入与能力授权统一在「用户与权限」侧按人员配置并支持 Excel 一表批量导入（ISC 无组织信息时底座与各业务场景均 100% 正常运行）。
3. **毫秒级响应、极速 PTC 并发与 60fps 丝滑交互**：默认锁定「极速」模式（关闭思考 + 开启 DSH 原生 `PTC` 编程式并发工具调用，支持可选接入 `decision` System-One 毫秒级决策服务），全站采用 SWR 缓存零白屏切页、乐观更新与双向流式网关。

---

## 模块行为契约

### 1. 认证、以用户为中心的人员授权、Golden Profile 秒级启动与一键自签 HTTPS

- **ISC 统一身份三模认证（`oauth2` / `cas_direct` / `cas_sso`）与零组织树耦合**：
  - 支持正式路线 A（`DSH_ISC_MODE=oauth2`）、过渡路线 B（`cas_direct` 内存 RSA/SM2 上行加密零落盘）与 `cas_sso`（Apereo CAS 3.0 多授信 `Host` 自适应回调）；入口递归剥离 `password`/`pwd` 字段，`username` 锚定 `iscAdCode`；
  - **彻底取消 `mode='orgs'` 组织子树鉴权与按认证源自适应一步建号闭环**：人员表保留 `单位 / 部门 / 岗位` 可选文本标签（允许为空，不自动派生假 `orgs` 树，PostgreSQL 原生 `JSON` 列与 SQLite 文本列双兼容解析且手动/Excel 填写的单位部门标签优先生效）；`/ops → 基础管控 → 用户与权限` 支持配置新登录实名用户默认准入策略（默认准入可用 `public` 能力，或默认拦截待开通），新增/编辑成员弹窗按当前认证源自适应——模拟 ISC / 本地认证环境同窗提供登录口令（仅直传认证源、平台库零留存）、开通准入开关、受限应用/能力勾选与已有单位/部门下拉联想一步到位，正式国网 ISC 环境自动隐藏口令框并提示凭既有域账号单点登录；列表检索砍掉冗余「单位 / 部门 / 能力」三个下拉框（审计日志同步去掉单位下拉框），统一收敛为 **「顶部多状态快筛胶囊 + 单一全字段空格分词即时搜索框」**（匹配姓名、账号、工号、单位、部门、岗位及已授能力中文名/ID），并提供附带《已接入能力字典》参考 Sheet 的 Excel 一表批量导入（支持试跑预检；授权能力列留空表示保留原授权不变，显式填写「清空」才清除既有授权）。
- **Golden Profile 极速冷启（`~5s`）、热实例预拉起池（登录 `< 1s` 秒进工作区）与热冷存储分离**：
  - `dsh-web-instance` 构建期将 6 个系统必须件与 8 个高频零噪音默认开启通用插件预装入 `/opt/dsh-web/golden-profile`（本地高速盘，硬链秒拷），配合非阻塞异步白名单 DNS 解析、单次批量插件履约与 `dsh web` + 反代并行拉起；单实例默认内存提升至 `DSH_INSTANCE_MEM_LIMIT=4g`（可配），默认空闲保活放宽至 `24h`（`DSH_IDLE_TIMEOUT=86400`）；
  - **`guardian` 智能热实例预拉起池（Pre-warm Pool）**：在宿主机空闲内存充裕（`DSH_PREWARM_MIN_FREE_MEM_PCT=25` 可配）时，自动为已获准入活跃用户、新开通授权用户及执行重置插件环境的用户后台静默预拉起热实例（上限 `DSH_PREWARM_MAX_INSTANCES=16` 可配），使员工登录直接 `0.2s` 命中就绪工作区、零等待加载条；
  - **内网一键自签 HTTPS、中文页头锁定与国网安全浏览器全站兼容**：内置 `deploy/tls/gen-intranet-cert.sh` 一键签发私有根 CA + 多 IP/域名 SAN 证书、门户原生 TLS 终结、独立 HTTP→HTTPS 引导跳转端口与根证书一键下载页，解锁实时麦克风与 `wss://`；全站强制注入 `lang="zh-CN"` 与 `notranslate` 防浏览器误弹英文翻译条；`polyfill.js`（`chrome>=88`）全覆盖工作台、Univer、`/ops` 与离线服务中心。

### 2. 单一清晰功能动线、全能「通用助手」、重构对话底栏（单胶囊档位 / 场景胶囊 / 独立语音转文字与「记录会议」）

- **五维单一清晰动线（严禁多处入口交叉重复、严禁底座编造虚拟业务专员）**：
  - **日常通用办公唯一归口「通用助手」（全量在线可配、零源码写死）**：底座默认暴露全能 **「通用助手」（`preset-standard` / `standard`）**（直接统揽全套通用文档/表格/PPT/PDF/统计图/语音转写纪要/多模态网关/内网邮箱与受控网页能力，并在 `/ops → 能力目录 → 数字员工` 作为一等公民支持管理员在线修改名称、单字头像、职责简介、典型开场提问表、角色准则及默认关联技能/服务连接器且免重启热生效，服务重启绝不覆盖管理员自定义项；新会话空白页将当前数字员工的典型开场渲染于输入框正下方左对齐圆角胶囊条并附 `↗` 快捷填入图标；历史会话中已退役的旧预设 ID 自动折叠归入「通用助手」）及默认关闭的研发用 **`preset-cordis`（「扩展开发助手」）**，彻底下线编造的虚拟分身专员；真实业务数字员工仅随已授权独立业务 `.tgz` 包挂载；
  - **`Ctrl/Cmd + K` 全局指令面板严格归一化去重**：业务应用槽位短名与安装包名统一按词根归一化去重，独立业务应用（如「重点工作督办」「项目全过程智能审计」）与对话数字员工严格分栏不重名。
- **三层全动态模型路由编排（节点池 → 自定义逻辑档位 → 可选 System-One 前置路由）与前端动态档位胶囊**：
  - 管理员在 `/ops → 模型路由配置` 拥有零硬编码的三层编排能力：① **算力节点库**（支持探测/测速、`+ 同地址加模型` 继承密钥/掩码请求头，并内嵌离线 `@scalar/api-client` 一键真实发包调试 `/chat/completions`）；② **动态逻辑模型档位（CRUD + 排序）**（出厂预置 `dsh-fast`、`dsh-default`、`dsh-vl` 种子，支持自由新增、编辑、排序、启停与删除逻辑档位［硬不变式：至少保留 1 个启用且绑定节点的默认对话档位］，按档独立配置多节点权重、路由策略 `simple-shuffle / least-busy / latency-based-routing / priority-failover`、故障回退档位 `fallback_tier`、`thinking_mode`［`force_on / force_off / passthrough`］、任意厂商扩展请求体 `extra_body` JSON、`ptc_enabled` 并发加速开关、`visible_in_chat` 与 `is_default`）；③ **可选可编排 System-One 前置快判路由**（支持独立总开关、绑定节点库轻量模型或外部 `decision` 服务、多选源档位集合 `source_tiers`、目标升档档位 `target_tier`、`timeout_ms` 超时无阻塞放行阈值、自定义判定提示词及后台单句在线试路由测算），修改 0 秒热同步至 LiteLLM、开放网关与温热个人工作台容器；
  - 个人工作台实例默认经本机免密回环网关 `http://127.0.0.1:18935/api/open/v1/llm/v1` 统一走平台逻辑档位与前置快判管线（保留显式 `DSH_MODEL_BASE_URL` 覆盖兼容）；前端隐藏底层物理模型 ID，输入框左侧动态同步 `enabled && visible_in_chat` 档位（仅 1 个可见档位时自动收敛免冗余下拉，`>= 2` 个可见档位时展示折叠式单胶囊上拉菜单并联动该档位 `ptc_enabled` 并发工具变体）；对话输入框上方引用与附加能力条带严格与输入框居中同宽对齐，自动剔除下方已高亮场景胶囊（`帮我写作 / PPT 生成 / 数据分析`）的重复子技能展示，仅在显式挂载资料库文件/目录或额外扩展能力时渲染轻量胶囊。
- **对话底栏高频办公场景胶囊、`更多` 向上浮层菜单，以及「语音转文字」与「记录会议」分层解耦（与业务插件 100% 解耦）**：
  - **底栏中部办公场景快捷胶囊 + `更多` 向上菜单**（100% 绑定真实底座内置能力，零虚假占位入口，移除与原生 `+` 重复的上传文字按钮）：宽屏展示 **`帮我写作`**（挂载 `skill-sgcc-writing` + `skill-sgcc-word`）、**`PPT 生成`**（挂载 `skill-sgcc-pptx` + `skill-chart-report`）、**`数据分析`**（挂载 `skill-excel-diff` + `skill-chart-report`）、**`记录会议`**（打开纯粹版记录会议工作台），点击场景胶囊即点亮选中态、挂载对应真实技能并切换贴合输入框 `placeholder`（再次点击取消恢复通用模式），分屏窄宽下自动响应式收纳至 **`更多`** 向上弹出菜单；`更多` 菜单完整提供 `记录会议`、`文档解析转换`（`skill-pdf-toolkit`）、`引用个人资料库`、`上传大文件至资料库`、`网页操作`、`技能与连接器` 与 `内网统一认证`（唤起 `dsh-sgcc-sso-auth` 登录弹窗，不在底栏常驻占宽）；
  - **右下角原生 DSH 语音转文字（`conversation.input.activity`）与「记录会议」独立场景工作台（同源共享 `speech` 服务）**：紧贴发送箭头左侧的麦克风按钮**100% 复用上游官方 `@deepseek-ai/dsh-experimental-{speech-to-text,api-speech-to-text,client-ui-voice-input}` 原生语音输入组件**（绝不在 `EquipmentBar` 自造 DOM 麦克风轮子），通过宿主轻量 `dsh-web-speech.mjs` 注册内网就绪 `SpeechProvider` 对接回环 `127.0.0.1:18935/api/open/v1/speech/v1/audio/transcriptions`，点击即在底栏原生展开实时声波纹（`<Waveform />`）、取消/完成按钮并通过 Lexical `inputActions.insertText()` 带选区版本校验无损插入当前草稿；**「记录会议」抽屉**彻底剥离短语音填输入框混合逻辑与特定业务系统硬编码耦合，纯粹聚焦 ① 开始实时会议录音（30 秒分片落盘防丢）与 ② 上传会议录音文件（`.mp3/.m4a/.wav/.webm`），调用同一 `speech` 服务执行多人声纹分离（`diarize=true`）、参会人映射、一键生成标准 `.docx` 纪要（存入个人资料库并在 Univer 直编）及经原生 `inputActions` 插入当前对话或复制转写文本（关闭抽屉保留转写草稿并提供一键清空重置）；上游 `speech` 能力池默认对接同级离线语音服务 `../voice-desk`（部署与迭代约定见 [deployment.md](../deployment.md#五配套内网语音服务voice-desk对接离线部署与后续迭代约定)）。
- **去业务化纯通用办公技能与 `dsh-open` 脚本化客户端**：
  - 内置 11 项纯通用确定性脚本与规范技能（平台使用指南、Excel 两表差异比对、PDF 抽表拆并、标准 Word 版式生成、16:9 汇报 PPT 生成、高清中文统计图、语音转写纪要排版、多模态与快速决策编排、内网邮箱 API、统一认证跳转及按需研发规范，已清退采购合同审校 `skill-docx-audit` 与全部编造业务话术），并将内置 `dsh-open` 补齐为全能力脚本客户端（全子命令支持 `--json` 结构化输出，覆盖 `catalog / directory / library / agent / convert / extract / archive-* / ocr / asr / diarize / tts / image / embed / rerank / decide / call`）；
  - 补齐新用户首登 30 秒三步引导漫游、`Ctrl/Cmd + K` 全局极速指令面板、顶栏可关闭系统公告横幅与「一键问题反馈」（附带 `session_id` 直达 `/ops` 工单并一键新标签页跳转原生「轨迹」巡检）。

### 3. 工具箱正交三栏（零重点推广置顶）、14 款纯离线标准插件与离线兼容性测试器

- **工具箱正交三栏受众分流、一句话自解释导引与零推广置顶**：
  - 工具箱按受众严格拆分为三栏并各配一句话白话导引：**① `能力目录`**（面向全体员工：仅含 `数字员工 | 办公技能 | 工具连接器 | 工作台插件` 四类启停开关与演示视频/操作手册/归口部门说明，**彻底取消「重点推广 / 重点推荐 / 置顶」营销标签与后台开关**，按已开启优先稳定平铺；详情抽屉仅管说明查阅与全局开关，不混杂单轮临时挂载）、**② `我的工坊`**（零代码组装个人专属数字员工/技能/连接器并支持 `public/assigned` 申报共享）、**③ `开发者中心`**（面向研发集成：内部采用 **`开放接口手册 | 内网离线软件源 | 扩展包离线自测与脚手架`** 三子页签切换，告别超长堆叠页面）；
  - **14 款正交纯离线功能插件（单一事实源 `deploy/plugins-manifest.json`）**：清退被底座原生能力与 `Univer` 完全上位替代的重叠插件，保留 **8 款高频零噪音通用插件默认开启**（含 `dsh-univer-office` 后台静默预热 Gateway、常驻导入热进程、`.gz` 预压缩强缓存与 SHA-256 缓冲快照秒开）+ **6 款特定场景或重负载插件按需开启**（`gongwen-skill`、`@deepwhale-cn/dsh-doc-merge`、`dsh-xmind-excel`、`dsh-mask`、`dsh-sgcc-sso-auth`、`meow-memory`），全部通过 `P-CHECK-1 ~ P-CHECK-6` 与 7 项离线兼容性预检门禁；`preflight` 硬拦截扩展包私自捆绑 `superdoc`、`@onlyoffice/*`、`@fortune-sheet/*`、`luckysheet` 等任何重复办公文档或表格引擎；Mode A 托管业务应用（`dsh-app-*`）支持在 `/ops → 能力目录` 在线配置默认模型档位、容器资源配额与单向掩码环境变量，经 `guardian` `< 1s` 免重打包热重建容器且无损保留分库与持久卷。

### 4. 个人层级资料库、49 款真字库、`.ofd` 原生解析与全平台统一 Univer + 高清版式能力

- **7 天防误删回收站（`.trash/`）、全入口目录删除闭环与空间配额硬限制**：删除文件或目录（支持左侧目录树节点菜单、当前目录顶栏操作及文件表行删除，显式删除的默认目录记入 `dismissed-folders.json` 严禁在下次刷树时自动复活）均移入隐藏 `.trash/`（排除出智能体目录树与检索索引，支持一键原位还原与清空），侧栏展示可配置的个人空间配额水位条，上传文件与录音追加前实时校验剩余空间（超额返回 `413` 阻断落盘）。
- **49 款全场景真字库、`.ofd` 全文检索打通与全平台 100% 统一 Univer / 高清版式体验**：
  - `/opt/dsh-fonts` 只读挂载 49 款国网方正公文字库、Windows 中易/GB2312、微软雅黑/等线、生僻字扩展（ExtB/ExtG）与数学公式真字库，`65-sgcc-doc-aliases.conf` 置顶真字族，`dsh-web-branding.mjs` 内存缓存 `fonts.css` 并异步流式 + `ETag/304` 下发；
  - `doc-service` 复用无头 LibreOffice、OpenJDK 17 + Apache-2.0 `OFDRW` 与 PyMuPDF 原生支持 `.ofd`、`.pdf` 与新旧 Office 转逐页高清 PNG 及结构化抽取；个人资料库全文索引（`LibraryStore`）同源优先调用 `doc-service` `POST /v1/extract`，打通 `.ofd` 与旧版 `.doc/.xls/.ppt` 全文分块检索；
  - `.xlsx/.csv/.tsv/.docx/.univer` 由 `dsh-univer-office@0.6.2` 独家接管，在个人资料库、对话右侧分屏、`<DocumentSurface />`、`mountOfficeBuffer()` 及各已授权业务应用场景中**打开即默认直进 Univer 在线可编辑态（`readOnly=false`，零二段式「切换在线编辑」按钮；仅在 `platform-admin` 跨人原生轨迹巡检态或显式历史快照态下强制只读）**，支持未水合历史 `sessionId` 自动回退个人工作空间解析、免会话依赖 `/univer-api/workspace-open`、受控字节缓冲 `/univer-api/buffer-{open,state,export,close}`（含初始工作表 `sheet` 与单元格选区 `range` 定位）及瞬态字节版式页图 `/univer-api/buffer-{pages,page-image}`；`.ofd`、`.pdf`、`.pptx` 及旧版 `.doc/.xls/.ppt` 在资料库、对话右侧栏与业务应用场景中统一渲染免 PDFium 高清可缩放逐页 PNG 版式卡片（彻底淘汰侧栏裸 PDF `<iframe>`，旧版 Office 支持一键转新版直进 Univer 在线编辑），使资料库、对话右侧栏及各独立业务应用拥有 100% 一致的 `Univer` 直接编辑 + 青衡高清版式体验。

### 5. 「万物皆服务、一切皆插件」开放网关（`/api/open/v1/*`）、离线 Scalar 交互调试台与动态能力槽

- **离线 `@scalar/api-client`（MIT）Postman 式服务接入、OpenAPI/cURL 导入与 SSRF 安全调试代理**：
  - 100% 离线内置开源 `@scalar/api-client`（零公网 CDN / 零外部字体遥测），搭配管理员专属 SSRF 安全调试代理 `POST /api/admin/api-client/proxy`（服务端内存代注已存 `******` 掩码密钥，浏览器零明文回显，消除跨域限制并返回真实状态码、耗时、响应头与响应体）及 `POST /api/admin/open-services/parse-spec`（一键解析粘贴的 `cURL`、`OpenAPI 3.0/3.1` JSON/YAML 或 `Postman Collection v2.1` 为结构化端点与参数）；
  - 支持自定义有序服务分类 CRUD；网关采用 `StreamingResponse` + 共享 `httpx.AsyncClient` 双向流式透传，支持 `urls=[]` 待接入空置、后台 `30s` 异步健康探测快照与保存前在线发包实测；
- **三路自动贯通（「外部 HTTP 服务 ↔ 工作台通用助手 / 平台底座能力槽 / 独立 `.tgz` 业务应用」）**：
  - **① 服务自动转 MCP 连接器插件（`expose_as_plugin`）**：任意接入服务勾选「开放给智能体」后，其结构化端点（路径/查询/请求头/JSON 请求体 Schema 与 `{{变量}}`）自动编译为标准 Streamable-HTTP MCP 工具（`/api/open/v1/<service_id>/mcp`），自动投射进能力目录为 `open-svc-<service_id>` 连接器并在「工具箱 → 能力目录」「对话底栏 → 更多 → 技能与连接器」可见，且默认自动热绑定至「通用助手」（`standard`），实现零写码、免重启容器直调外部 API；
  - **② 平台标准能力槽运行时动态重绑（`open_capability_bindings`）**：将 `speech_asr`（原生短语音转写）、`speech_diarize`（记录会议声纹分离）、`vision_ocr`（支持绑定外部 OCR 服务池，或**直接绑定任一多模态视觉逻辑模型档位如 `dsh-vl`**）、`doc_engine`、`image_gen`、`embedding` 全部解耦为可在线重绑的标准能力槽（目标服务池/模型档位 + 路径/方法 + 可选字段映射）；
  - **③ 统一 OpenAPI 3.1 合并与代码片段直出**：所有已登记外部服务端点自动合并入 `/api/open/v1/openapi.json`（`/services/platform/api-docs`），供独立 `.tgz` 业务应用与 `ak-*` 调用方一键复制 `cURL / Python / dsh-open` 代码调用；
  - **`POST /api/open/v1/decision/evaluate`、`GET /api/open/v1/directory/*`、`/api/open/v1/library/*`、`POST /api/open/v1/agent/chat` 及 `ak-*` 双重边界**：完整保留 `Jev` 同构快速决策契约、同源流式资料库、无损同步/异步 `agent/chat`（统一 `timeout_sec`）及 `public/assigned` 人员级鉴权与 `usage_daily` 计量。

### 6. 运营管理台（`/services/platform/ops`）四大板块与管理员原生轨迹只读巡检

1. **数据看板**：核心指标卡（含磁盘/TLS 证书临期运维预警条与模型网关平均耗时/错误率指标）+ `近 7 天 / 30 天 / 90 天` 切换与每日活跃调用趋势图 + 按东八区 `usage_daily` 日汇总表驱动的 **《分业务场景与能力运营明细表》**（含零调用闲置能力标记）与 **《分单位部门应用成效表》**（托管应用反代按 `日×人×应用` 计活，剔除系统唤醒与管理员巡检噪音，总人数按 `DISTINCT username` 去重），支持一键导出三 Sheet `.xlsx` 报表。
2. **运营管控**：全站采用平实自然短词，长句说明统一收纳至标题/字段旁 `?` 悬浮点击帮助气泡，多条目与键值配置一律采用结构化可编辑表格（严禁“每行一条/逗号分隔”裸 `<textarea>`）——① 能力目录（含「通用助手 `preset-standard`」在内的全量数字员工在线配置、多工具并行加速热开关、旁路展陈媒体维护及 **Mode A 托管 `.tgz` 应用在线运行参数/默认模型档位 `< 1s` 热重载抽屉**）；② 外部服务与密钥（内嵌离线 `@scalar/api-client` Postman 式在线调试台，支持粘贴 `cURL` / 导入 `OpenAPI 3.1` / `Postman Collection`、结构化节点/请求头/端点表格编辑，支持将任意 HTTP 服务一键勾选投射为智能体服务连接器 `open-svc-*`，支持在线重绑平台标准能力槽及签发 `subjects` 分权 `ak-*` 密钥）；③ **模型与路由**（第一步：算力节点池探测测速、结构化请求头表格与内嵌 Scalar `/chat/completions` 发包调试；第二步：自由增删改排逻辑模型档位，支持多节点权重表、负载均衡策略、跨档降级回退、`thinking_mode`、`extra_body` 参数表/JSON、`ptc_enabled` 与对话框可见开关；第三步：可独立启停编排的 System-One 前置快判路由及在线单句试路由测算）。
3. **运维监控**：高频优先排布 **「问题反馈」**（一键新标签页直跳问题会话只读原生轨迹）与 **「诊断与日志」**（免 SSH 查看容器/实例/外部注册服务日志），辅以联网访问控制与操作审计（保留受控浏览器红框关键帧查看器与 CSV 导出，点击「原生轨迹回放」**新标签页免二次 OAuth 确认**直达 `/user/<employee>/#inspect_session=<id>` 原生 DSH「轨迹」视图，由实例入口 `front-proxy.cjs` 服务端硬拦截 `403` 终端/浏览器交互/SSO/资料库写删请求并记 `admin_inspect_instance`）。
4. **基础管控**：用户与权限（千人级前端分页、顶部多状态胶囊 + **DOM 焦点与中文输入法 `isComposing` 零打断的全字段即时搜索框**、按认证源自适应一步新增/编辑成员与权限设置 + Excel 弹窗「预检校验 → 正式导入」两步引导 + 工作台配额与常驻保活）、软件源与备份（`migration-tool.py` 支持 `--exclude-media` 与 `--keep` 自动轮转清理）；全站切页采用青衡流光骨架屏，桌面宽屏保留表格右侧固定操作列，窄屏与手机端（`< 900px`）自动取消 `.q-col-actions` 右侧 `sticky` 吸顶遮挡并支持横向顺滑滑动查看全列。

### 7. 全栈 `31081+` 高端口矩阵与 `5 × 16C/32G` 生产集群拓扑

- 对外正式入口锁定 **`31081`**（`31082` 留作灰度备口，支持可选独立 HTTP→HTTPS 引导跳转端口），内网控制面与服务池锁定 **`32101 ~ 32499`**；单实例默认 `DSH_INSTANCE_MEM_LIMIT=4g`，配合 `guardian` 热实例预拉起池与空闲回收支撑 `300 ~ 500` 名员工日常秒进与错峰使用；`guardian` 托管全栈容器自动注入 `DSH_OPEN_API_URL`、支持配额与异常自愈重拉。

## 暂缓与范围外说明

- **在线收集表单与跨人公开分享外链**：不在当前底座契约范围内。

## 修订记录

| 日期 | 决定 | 落点 |
| --- | --- | --- |
| 2026-11-19 ~ 12-03 | V1–V3 基础底座、青衡设计系统（ADR 0004）、纯个人资料库 + Univer 0.6.2 + 五子栈集群（ADR 0006）、ISC CAS 3.0（ADR 0007）、原生 DSH Bundle + Golden Profile + 离线 Scalar 服务中心 + `31081+` 端口矩阵（ADR 0008） | 历史提交 / ADR 0001–0008 |
| 2026-12-04（「渝电小信」正式上线定版 ADR 0009） | **全面升级为「渝电小信」正式投产版**：① 升级品牌「渝电小信」、新矢量徽标、青衡 2.0 科技感 UI 与 49 款全场景真字库流式服务；② 取消按组织树鉴权与假组织派生，全面转向「以用户为中心」的人员与 Excel 一表授权（督办同步改为内部按人员+Excel 配置）；③ 新增 `Jev` 同构 `decision` System-One 快速决策服务契约，前端收敛为「极速（默认关思考+开原生 PTC）/ 思考」两档且 `PTC` 支持免打包热切；④ 开放网关升级为双向真流式透传，补齐同源流式 `/library/*`、基于 `headless --json` 的无损同步/异步 `agent/chat`、`doc-service` `OFDRW` 原生 `.ofd` 解析及双层语音（含长时会议声纹分离转纪要）；⑤ 新增工具箱旁路视频/手册展陈、三 Sheet `.xlsx` 成效报表、管理员跨实例原生轨迹只读巡检（`front-proxy` 服务端硬护栏）、7 天回收站、一键反馈、`Ctrl/Cmd+K`、一键自签 HTTPS 及 0ms 驱逐高性能缓存 | 本文件 / GLOSSARY.md / [ADR 0009](../adr/0009-xiaoxin-user-acl-system-one-ptc-and-native-trajectory.md) / docs/architecture.md / docs/deployment.md / docs/agents/customization.md |
| 2026-12-05（`dsh-open` 脚本化补齐与外部服务按人控权） | ① 补齐 `dsh-open` 全能力脚本操作（新增 `directory`、`library`、`agent` 与全参数 `call`，修复 `decide/ocr/embed` 契约并统一支持 `--json`）；② 开放网关自定义透传服务新增 `public/assigned` 按人员调用权限隔离、`X-DSH-Caller` 实名透传与 `usage_daily` 计量 | 本文件 / GLOSSARY.md / docs/scenario-onboarding.md / docs/manual.md |
| 2026-12-05（全方位审查加固与一致性收敛） | ① 封堵管理员浏览器会话借开放网关跨人读写通道（跨人调用统一收口 `ak-*` + `subjects`），统一 `agent/chat` `timeout_sec` 透传、全路径 `X-DSH-Caller` 注入及权限变更前置全量校验（零半提交）；② Excel 导入授权列留空保留原授权、显式「清空」才清除并支持试跑预检，个人工坊上架收敛为 `public/assigned` 二选一，资料库上传/录音强制配额 `413` 拦截；③ 修复巡检态 `sessionStorage` 残留、反馈列表与工单状态默认误关单、`.docx` 分屏预览与前端青衡细节 | 本文件 / deploy/platform/app/* / deploy/instance/* |
| 2026-12-06（全平台统一 Univer/版式体验、单一功能动线、去编造专员与热实例秒进） | ① 全栈预览与编辑收敛至 `Univer` + 免 PDFium 高清逐页版式图（补齐 `sheet/range` 定位、`/univer-api/buffer-pages` 瞬态页图与侧栏 `.doc/.xls/.ppt/.ofd` 页卡渲染，打通资料库 `doc-service` `.ofd` 全文检索，`P-CHECK-1` 同步拦截 `@fortune-sheet/*` 等重复表格引擎）；② 梳理全平台单一动线：取消全部「重点推广置顶」，工具箱重组为 `能力目录 \| 我的工坊 \| 开发者中心` 三栏，底栏合并为唯一「语音」入口，修复 `Ctrl+K` 业务应用重复与缺图标及英文翻译条，下线 5 个编造分身专员、`skill-docx-audit` 与 4 款重叠插件（收敛为全能「通用助手」+ 14 款正交插件）；③ 实例默认升至 `4g`、消除 DNS 与串行装包阻塞（冷启 `~5s`），新增 `guardian` 热实例预拉起池实现准入员工登录 `< 1s` 秒进工作区 | 本文件 / GLOSSARY.md / docs/architecture.md / docs/agents/customization.md / deploy/* |
| 2026-12-07（配套离线语音服务 `../voice-desk` E88/E89 对接落档） | 明确 `speech` 能力域与独立仓 `../voice-desk`（`Qwen3-ASR-1.7B` + CPU `Nemotron 3` ONNX INT8 分人 + `FireRedVAD` + 默认 118 条电力词典）的 `/healthz` 与 `/v1/audio/transcriptions`（`diarize=true` / `diarized_json`）标准对接契约、V100/T4 `float16` 与 3080 `bf16` 部署参数及双仓解耦迭代红线 | 本文件 / docs/architecture.md / docs/deployment.md / deploy/.env.example / deploy/platform/app/open_gateway.py |
| 2026-12-07（Univer 默认直编、Mode A/B 双网关防覆写与实例稳定性加固） | ① `.docx/.xlsx/.csv/.tsv/.univer` 全站默认直进 Univer 可编辑态（`readOnly=false`，仅 `platform-admin` 巡检态或显式历史快照态只读），`.pptx` 统一归入高清逐页版式预览，补齐未水合历史 `sessionId` 工作空间解析回退与客户端 `4xx` 轮询熔断；② 修复 `.tgz` 上架覆写外部 Mode B `platform_services` 路由断流并强制 `/api/*` 返回结构化 JSON；③ 补齐容器 `tini` 僵尸子进程收尸、冷加载并发 OAuth `extra_state` Cookie 防踩踏、历史退役预设自动折叠归入「通用助手」、`instance_prewarm_trigger` 审计、`openai_structured` `/v1/models` 健康探测及员工端 `PTC` 黑话剥离 | 本文件 / GLOSSARY.md / deploy/platform/app/* / deploy/hub/* / deploy/instance/* |
| 2026-12-07（对话底栏重构、三步模型路由流水线、纯底座场景解耦与全站表格对齐） | ① 对话底栏重构为「左侧折叠式 `极速 › / 思考 ›` 单胶囊上拉菜单 + 中部真实办公场景快捷胶囊（`帮我写作` / `PPT 生成` / `数据分析` / `记录会议`）与 `更多` 向上浮层菜单 + 右下角独立圆形麦克风纯对话语音转文字按钮」，将「记录会议」独立为纯粹会议录音/声纹转写/纪要成稿工作台并彻底清零底座对特定业务插件的硬编码耦合；② `/ops → 模型路由配置` 重构为「算力节点库 → 三大对话池实时权重分流 → 对话加速与池内轻量决策模型一站式绑定」三步流水线，`公共能力服务` 拆分为内置就绪与外部挂载池双表，`工具箱 → 开发者中心` 收敛为三子页签切换；③ 全平台表格清零 `<th>/<td>` 直接 flex、统一表头与单元格对齐，Univer 升级 `.xlsx` 单元格留白与缺省列宽自适应 | 本文件 / GLOSSARY.md / docs/architecture.md / deploy/instance/* / deploy/platform/app/* |
| 2026-12-07（七大端到端链路收敛、原生 DSH 语音复用与全表面细节清零） | ① 对话框右下角语音转文字改用 100% 上游官方 `@deepseek-ai/dsh-experimental-{speech-to-text,api-speech-to-text,client-ui-voice-input}`（`conversation.input.activity` 实时声波条 + Lexical `inputActions.insertText`）+ `dsh-web-speech.mjs` 对接内网 `speech` 网关，彻底清退手写 DOM 麦克风轮子，并打通 `EquipmentBar` 原生 `inputActions` 草稿总线；② `start.sh` 将 `run-standaloneproxy.py` 与 `dsh web` 并行拉起（动态注入上游 Cookie），进一步削减容器冷温启动约 `2.2s`；③ 修复工作台浮层 `.q-root--overlay` 幽灵滚轮高度与窄屏 `< 900px` 表格右侧固定操作列压盖姓名问题，用户与权限及审计日志收敛为状态胶囊 + 全字段多词即时搜索，补齐 PostgreSQL `isc_users.raw` 原生 JSON 解析与认证源自适应一步建号设密赋权闭环；④ 全站统一脉冲棱镜 `brand-logo.png`、实时动态 `product_name`、浅深双色同步、「运营管理台」命名、`200MB` 文档上限与 `.pptx` 高清页图只读预览口径，修复模型池 `clone_from_id` 继承、`/v1` 归一化、常驻三池卡片及审计/督办跨仓资料库选择器与未保存确认细节，并沉淀 `.agents/skills/dsh-chain-governance/` 与 `repo-check.py` `R7` 长期链路门禁 | 本文件 / docs/architecture.md / docs/agents/customization.md / .agents/skills/dsh-chain-governance/* / deploy/* |
| 2026-12-07（「一切皆插件、万物皆服务」深度落地、三层动态模型池、Univer 四重提速与通用插件收敛） | ① 离线内置开源 `@scalar/api-client`（MIT）Postman 式 API 调试台 + SSRF 安全代理 `POST /api/admin/api-client/proxy` + `cURL`/OpenAPI 3.1/Postman 一键导入，支持任意外部 HTTP 服务勾选 `expose_as_plugin` 自动编译为 MCP 工具并投射为目录连接器 `open-svc-<id>` 自动热挂载至「通用助手」，同时支持 `speech_asr / speech_diarize / vision_ocr（含直绑视觉模型池）/ doc_engine / image_gen / embedding` 标准能力槽在线动态重绑；② 模型路由全面解除三卡写死，升级为「节点池（含 Scalar 发包调试）→ 可增删改排逻辑模型档位（含权重策略、跨档回退、`thinking_mode`、`extra_body` JSON、`ptc_enabled`、`visible_in_chat`）→ 可选可编排 System-One 前置路由（含在线单句试路由）」三层架构，实例 LLM 统一经本机 `127.0.0.1:18935/api/open/v1/llm/v1` 回环贯通并动态联动前端档位胶囊；③ Mode A 托管 `.tgz` 应用新增在线运行参数/默认模型档位配置与 `guardian` `< 1s` 热重载；④ Univer 实施后台静默预热 Gateway、常驻导入热进程、`.gz` 预压缩强缓存与 SHA-256 缓冲快照秒开并消除审计页底部留白；对话输入框上方引用条改为居中同宽对齐并去重已高亮场景子技能；默认开启插件精简为 8 款高频零噪音通用插件（`meow-memory` 与 `dsh-sgcc-sso-auth` 转为按需开启） | 本文件 / GLOSSARY.md / docs/architecture.md / docs/agents/customization.md / deploy/* |
