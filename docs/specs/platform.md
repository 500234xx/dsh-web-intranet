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
  - **彻底取消 `mode='orgs'` 组织子树鉴权**：人员表保留 `单位 / 部门 / 岗位` 可选文本标签（允许为空，不自动派生假 `orgs` 树）；`/ops → 基础管控 → 用户与权限` 支持配置新登录实名用户默认准入策略（默认准入可用 `public` 能力，或默认拦截待开通），按人员直接管理登录开关与可用业务应用/插件/数字员工/技能勾选清单（批量修改前执行全量参数前置校验杜绝半提交，停用或撤权 0ms 同步驱逐进程内缓存），并提供附带《已接入能力字典》参考 Sheet 的 Excel 一表批量导入（支持试跑预检；授权能力列留空表示保留原授权不变，显式填写「清空」才清除既有授权）。
- **Golden Profile 镜像预烘焙（冷启 `< 3~6s`）、热冷存储分离与早高峰平滑排队**：
  - `dsh-web-instance` 构建期将 6 个系统必须件与 11 个默认开启插件预装入 `/opt/dsh-web/golden-profile`（本地高速盘），配合 NFSv4 仅挂载 `/home/dsh/工作空间` 与轻量持久状态；提供 2 秒「重置插件运行环境」自愈；
  - 门户支持可配并发拉起上限（`DSH_CONCURRENT_SPAWN_LIMIT`），`spawn_pending.html` 遇早高峰 `429` 自动平滑退避重试并展示中文进度；
  - **内网一键自签 HTTPS 与国网安全浏览器全站兼容**：内置 `deploy/tls/gen-intranet-cert.sh` 一键签发私有根 CA + 多 IP/域名 SAN 证书、门户原生 TLS 终结、独立 HTTP→HTTPS 引导跳转端口与根证书一键下载页，解锁实时麦克风与 `wss://`；`polyfill.js`（`chrome>=88`）全覆盖工作台、Univer、`/ops` 与离线服务中心。

### 2. 智能体对话、「极速（关思考+PTC）/ 思考」两档、双层语音与贴心交互

- **后台自定模型 + 前端对模型无感知 + 「极速 / 思考」极简两档 + 动态 `PTC`**：
  - 管理员在 `/ops → 模型路由配置` 自由指定「极速档」与「思考档」上游模型池及思考参数协议方言（`qwen3_vllm` / `deepseek_glm` / `openai_reasoning` / `non_thinking`），0 秒热生效；
  - 员工前端隐藏模型菜单，输入框仅提供 **「极速 / 思考」** 两档切换，**默认固定「极速」（关闭思考 + 默认开启原生 `@deepseek-ai/dsh-tool-executor-ptc` 1 轮代码 10 路并发工具调用，`/ops` 保留极速档 `PTC` 独立开关）**；`PTC` 支持在 `/ops`、工坊与新会话发起前免重打包随时热切换。
- **双层语音交互（短语音输入 + 长时会议多人声纹区分转纪要）**：
  - 聊天框挂载官方原生 `speech-to-text` 短语音接缝，直连平台 `speech` 池即录即转文字；
  - 工作台内置 **「智能会议纪要」** 面板：支持 30 秒分片防丢落盘长时录音或上传音频（`.mp3/.m4a/.wav/.webm`），调用开放网关多人声纹分离接口展示带时间轴的 `发言人 1 / 2` 对话稿、支持一键批量改真名、一键生成 GB/T 9704 `.docx` 正式会议纪要，并经通用**跨场景动作意图总线**支持推送议定事项至业务场景（如督办立项）。
- **内置办公生产力技能、`dsh-open` 脚本化客户端与员工日常贴心体验**：
  - 在既有基础技能上新增确定性脚本技能 **`skill-sgcc-pptx`**（16:9 汇报 PPT + 缩略图防溢出质检）、**`skill-audio-minutes`**、**`skill-chart-report`**、**`skill-multimodal-studio`**，并将内置 `dsh-open` 补齐为全能力脚本客户端（全子命令支持 `--json` 结构化输出，覆盖 `catalog / directory / library / agent / convert / extract / archive-* / ocr / asr / diarize / tts / image / embed / rerank / decide / call`）；
  - 补齐新用户首登 30 秒三步引导漫游、基于原生 `@deepseek-ai/dsh-client-shortcuts` 的 **`Ctrl/Cmd + K` 全局极速指令面板**、顶栏可关闭系统公告横幅，以及桥接原生 `feedback` 的 **「一键问题反馈」**（附带 `session_id` 直达 `/ops` 工单并一键新标签页跳转原生「轨迹」巡检）；输入框操控条采用单行紧凑布局（`1280×800` 与 `1440×900` 均不折行断字），个人工坊支持未提交本地草稿卡片恢复与一键下载标准扩展样板包，内网软件源复制命令实时弹 Toast 反馈。

### 3. 工具箱旁路展陈、18 款纯离线标准插件与导包离线兼容性测试器

- **100% 公网标准 `.tgz` + 平台控制面旁路展陈**：
  - 能力广场支持查看每个场景/插件/数字员工/技能的 **演示视频（存入 `dsh-catalog-media` 卷，支持 `HTTP 206 Range` 秒开拖动）**、**操作手册（`.pdf/.docx/.pptx` 在线预览下载）**、实操截图、归口业务部门/联系人、重点推广置顶标签与真实启用人数；个人工坊提交上架审核同样采用 `public`（全员公开）/ `assigned`（指定人员）二选一口径，不含组织树范围选项；
  - **18 款纯离线功能插件（单一事实源 `deploy/plugins-manifest.json`）**：11 款默认开启（含新增 `dsh-ask-selection@0.2.1` 选中追问改稿、`@caoxiaoa/dsh-office-desk@1.0.0` 公文汇报提纲架）+ 7 款按需开启（含新增 `dsh-ppt-master-wrapper@6.10.1-r2`、`@deepwhale-cn/dsh-doc-qc@0.1.1`、`@deepwhale-cn/dsh-doc-merge@0.1.0`、`dsh-doc-share@0.4.5`、`dsh-xmind-excel@1.0.6`），全部通过 `P-CHECK-1 ~ P-CHECK-6` 与 7 项离线兼容性预检门禁；`preflight` 同步硬拦截业务插件私自捆绑 `superdoc`、`@onlyoffice/*` 等重复重型办公编辑器，统一收口至底座 `@dsh-web/ui` 与 `dsh-univer-office`。

### 4. 个人层级资料库（含回收站与配额水位）、49 款真字库、`.ofd` 原生解析与全平台统一 Univer 能力

- **7 天防误删回收站（`.trash/`）与空间配额硬限制**：删除文件默认移入隐藏 `.trash/`（排除出智能体目录树与检索索引，支持一键原位还原与清空），侧栏展示可配置的个人空间配额水位条，上传文件与会议录音追加前实时校验剩余空间（超额返回 `413` 阻断落盘）。
- **49 款全场景真字库、`.ofd` 电子公文/发票与全平台统一 Univer 0.6.2 文档能力**：
  - `/opt/dsh-fonts` 只读挂载 49 款国网方正公文字库、Windows 中易/GB2312、微软雅黑/等线、生僻字扩展（ExtB/ExtG）与数学公式真字库，`65-sgcc-doc-aliases.conf` 置顶真字族，`dsh-web-branding.mjs` 内存缓存 `fonts.css` 并异步流式 + `ETag/304` 下发；
  - `doc-service` 复用内置 OpenJDK 17 与 Apache-2.0 `OFDRW` 原生支持 `.ofd` 转 PDF/逐页高清 PNG 与结构化抽取（预览缓存文件保持原始中文文件名，不裸露内部缓存路径与哈希目录）；`.xlsx/.csv/.tsv/.docx/.pptx/.univer` 由 `dsh-univer-office@0.6.2` 独家接管并附加载骨架态，同时在宿主侧暴露免会话依赖的 `/univer-api/workspace-open` 与受控字节缓冲接口 `/univer-api/buffer-{open,state,export,close}`（瞬态缓冲隔离于系统临时目录、零占用工作空间配额）；
  - `@dsh-web/ui` 向底座与全部扩展插件统一导出 **`<DocumentSurface />`**（支持工作区路径预览/在线编辑、`.ofd`/`.pdf`/图片/文本及老 `.doc/.xls/.ppt` 只读保真预览+一键转新版）、**`openDocumentSidebar()`** 与 **`mountOfficeBuffer()`**（支持业务插件传入字节流实现 `ETag / If-Match` 乐观锁保存与历史版本只读查看）；在「资料库」页内点击文件直接滑出内嵌 `<DocumentSurface />` 右侧分屏抽屉（默认只读预览、支持一键切换在线编辑，保持当前目录树上下文不跳出）；对话视图宽度 `<= 1366px` 打开右侧栏文档预览时自动收窄左侧导航栏释放阅读空间。

### 5. 双向真流式开放网关（`/api/open/v1/*`）、System-One 决策服务与离线 Scalar 服务中心

- **有序服务分类、双向流式透传与异步健康快照**：
  - 支持自定义有序服务分类 CRUD；网关采用 `StreamingResponse` + 共享 `httpx.AsyncClient` 双向流式透传，支持 `urls=[]` 待接入空置、后台 `30s` 异步健康探测快照（仅 `2xx/3xx` 判活，使 `/ops` `< 100~250ms` 秒开）与保存前草稿拨测；
- **完整「接得进、给得出」标准契约**：
  - **`POST /api/open/v1/decision/evaluate`**：`Jev` 同构的「System One」非生成式快速决策契约（`state + questions -> noul / choice / score + probabilities + confidence`），对内做 20ms 前哨分流，对外供督办与审计批量瞬判；
  - **`GET /api/open/v1/directory/{presets,skills}`** 与 **`/api/open/v1/library/{list,upload,search,download}`**（经内部权限同源流式转发至实例 `dsh-web-library`，零重复路径逻辑且同步全文索引）；
  - **`POST /api/open/v1/agent/chat` & `GET /api/open/v1/agent/jobs/{job_id}`**：基于 `dsh headless --json` 无损提取完整回复与原生 `present` 交付物相对路径，端到端统一 `timeout_sec`（15–600s，默认 180s），同时支持 15s 心跳 SSE 与 `async=true` 异步作业轮询；
  - **`ak-*` 密钥双重边界与自定义外部服务人员级鉴权**：浏览器会话（含 `platform-admin`）严禁借开放网关跨账号读写他人实例或资料库，跨人代理调用仅限同时通过服务域 `scopes`（保留 `automation` 管理员特权）、允许代理员工集合 `subjects` 及目标员工对 `preset_id` 真实授权校验的 `ak-*` 密钥（管理员跨实例排查统一经 `front-proxy` 只读巡检原生轨迹并记 `admin_inspect_instance`）；自定义注册外部组件服务支持 **`visibility_mode`（`public` 全员公开 / `assigned` 指定人员可用 + `allowed_users`，支持中英文逗号/分号/换行分隔并校验账号与超限报错）**，网关在转发前校验调用者身份（未授权返回 `403 service_access_denied`）、剥离外部伪造 `x-dsh-*` 头后全链路统一注入可信 `X-DSH-Caller` / `X-DSH-Source` 与服务端单向掩码鉴权 Header、并计入 `usage_daily` 日调用统计；全部接口汇总于离线内置 Scalar 服务中心（`/services/platform/api-docs`）。

### 6. 运营管理台（`/services/platform/ops`）四大板块与管理员原生轨迹只读巡检

1. **数据看板**：核心指标卡（含磁盘/TLS 证书临期运维预警条与模型网关平均耗时/错误率指标）+ `近 7 天 / 30 天 / 90 天` 切换与每日活跃调用趋势图 + 按东八区 `usage_daily` 日汇总表驱动的 **《分业务场景与能力运营明细表》**（含零调用闲置能力标记）与 **《分单位部门应用成效表》**（托管应用反代按 `日×人×应用` 计活，剔除系统唤醒与管理员巡检噪音，总人数按 `DISTINCT username` 去重），支持一键导出三 Sheet `.xlsx` 报表。
2. **运营管控**：应用与数字员工（含 `PTC` 热开关与旁路展陈媒体上传维护）、工具箱与组件服务（含自定义有序分类、`decision/speech/vision` 服务池与 `subjects` 分权 `ak-*` 密钥）、模型路由配置（极速/思考两档模型池、思考方言、极速 `PTC` 开关与可选前置决策分流开关）。
3. **运维监控**：链路诊断与免 SSH 容器/实例/外部注册服务日志、用户问题反馈工单（一键跳问题会话原生轨迹）、安全围栏策略、统一运行与审计日志（保留受控浏览器红框关键帧查看器与 CSV 导出，点击「原生轨迹回放」**新标签页免二次 OAuth 确认**直达 `/user/<employee>/#inspect_session=<id>` 原生 DSH「轨迹」视图，由实例入口 `front-proxy.cjs` 服务端硬拦截 `403` 终端/浏览器交互/SSO/资料库写删请求并记 `admin_inspect_instance`）。
4. **基础管控**：用户与权限（千人级前端分页与多状态胶囊筛选、按人员管理准入与可用场景/插件勾选 + Excel 一表批量导入 + 实例配额与常驻保活）、离线软件源与逻辑备份导出（`migration-tool.py` 支持 `--exclude-media` 与 `--keep` 自动轮转清理）；全站切页采用青衡流光骨架屏并适配 `1280×800` 标准办公笔记本视口。

### 7. 全栈 `31081+` 高端口矩阵与 `5 × 16C/32G` 生产集群拓扑

- 对外正式入口锁定 **`31081`**（`31082` 留作灰度备口，支持可选独立 HTTP→HTTPS 引导跳转端口），内网控制面与服务池锁定 **`32101 ~ 32499`**；单实例默认 `DSH_INSTANCE_MEM_LIMIT=2g`，`5 × 16C/32G` 集群稳态承载 `50 ~ 65` 台同时在线活跃实例（配合空闲回收支撑 `300 ~ 500` 名员工日常错峰使用）；`guardian` 托管全栈容器自动注入 `DSH_OPEN_API_URL`、支持配额与异常自愈重拉。

## 暂缓与范围外说明

- **在线收集表单与跨人公开分享外链**：不在当前底座契约范围内。

## 修订记录

| 日期 | 决定 | 落点 |
| --- | --- | --- |
| 2026-11-19 ~ 12-03 | V1–V3 基础底座、青衡设计系统（ADR 0004）、纯个人资料库 + Univer 0.6.2 + 五子栈集群（ADR 0006）、ISC CAS 3.0（ADR 0007）、原生 DSH Bundle + Golden Profile + 离线 Scalar 服务中心 + `31081+` 端口矩阵（ADR 0008） | 历史提交 / ADR 0001–0008 |
| 2026-12-04（「渝电小信」正式上线定版 ADR 0009） | **全面升级为「渝电小信」正式投产版**：① 升级品牌「渝电小信」、新矢量徽标、青衡 2.0 科技感 UI 与 49 款全场景真字库流式服务；② 取消按组织树鉴权与假组织派生，全面转向「以用户为中心」的人员与 Excel 一表授权（督办同步改为内部按人员+Excel 配置）；③ 新增 `Jev` 同构 `decision` System-One 快速决策服务契约，前端收敛为「极速（默认关思考+开原生 PTC）/ 思考」两档且 `PTC` 支持免打包热切；④ 开放网关升级为双向真流式透传，补齐同源流式 `/library/*`、基于 `headless --json` 的无损同步/异步 `agent/chat`、`doc-service` `OFDRW` 原生 `.ofd` 解析及双层语音（含长时会议声纹分离转纪要）；⑤ 新增工具箱旁路视频/手册展陈、三 Sheet `.xlsx` 成效报表、管理员跨实例原生轨迹只读巡检（`front-proxy` 服务端硬护栏）、7 天回收站、一键反馈、`Ctrl/Cmd+K`、一键自签 HTTPS 及 0ms 驱逐高性能缓存 | 本文件 / GLOSSARY.md / [ADR 0009](../adr/0009-xiaoxin-user-acl-system-one-ptc-and-native-trajectory.md) / docs/architecture.md / docs/deployment.md / docs/agents/customization.md |
| 2026-12-05（`dsh-open` 脚本化补齐与外部服务按人控权） | ① 补齐 `dsh-open` 全能力脚本操作（新增 `directory`、`library`、`agent` 与全参数 `call`，修复 `decide/ocr/embed` 契约并统一支持 `--json`）；② 开放网关自定义透传服务新增 `public/assigned` 按人员调用权限隔离、`X-DSH-Caller` 实名透传与 `usage_daily` 计量 | 本文件 / GLOSSARY.md / docs/scenario-onboarding.md / docs/manual.md |
| 2026-12-05（全方位审查加固与一致性收敛） | ① 封堵管理员浏览器会话借开放网关跨人读写通道（跨人调用统一收口 `ak-*` + `subjects`），统一 `agent/chat` `timeout_sec` 透传、全路径 `X-DSH-Caller` 注入及权限变更前置全量校验（零半提交）；② Excel 导入授权列留空保留原授权、显式「清空」才清除并支持试跑预检，个人工坊上架收敛为 `public/assigned` 二选一，资料库上传/录音强制配额 `413` 拦截；③ 修复巡检态 `sessionStorage` 残留、反馈列表与工单状态默认误关单、`.docx` 分屏预览与前端青衡细节 | 本文件 / deploy/platform/app/* / deploy/instance/* |
| 2026-12-06（全平台文档预览编辑统一收口至 Univer） | ① `dsh-univer-office` 宿主新增免会话依赖的 `/univer-api/workspace-open` 与受控字节缓冲接口 `/univer-api/buffer-{open,state,export,close}`，`@dsh-web/ui` 统一导出 `<DocumentSurface />`、`openDocumentSidebar()` 与 `mountOfficeBuffer()`；② 资料库页内点击预览直接弹出 `<DocumentSurface />` 右侧分屏抽屉（默认只读、一键切在线编辑，保持目录上下文且零缓存哈希裸露）；③ `preflight` 新增 `P-CHECK-1` 重复重型办公编辑器（`superdoc` 等）拦截护栏，支撑审计等全平台插件清退 `SuperDoc` 统一复用 `Univer` | 本文件 / GLOSSARY.md / deploy/instance/community-bundles.py / deploy/instance/ui-kit/* / deploy/platform/app/preflight.py |
