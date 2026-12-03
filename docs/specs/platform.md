# 平台底座行为规格（V3 生产定版）

> 本文档为 `dsh-web-intranet`（「渝电光明」）唯一权威行为契约主页；术语定义见 [GLOSSARY.md](../../GLOSSARY.md)，核心架构取舍见 [ADR 0006](../adr/0006-foundation-convergence-personal-library-and-five-stack-cluster.md)、[ADR 0007](../adr/0007-isc-cas-real-integration.md) 与 [ADR 0008](../adr/0008-production-v3-native-bundle-gateway-and-fast-boot.md)，上游定制边界与防撞车规约见 [customization.md](../agents/customization.md)。

## 核心定位与两条总准则

1. **技术与语义准则**：底层制品协议 100% 遵循原生 `@deepseek-ai/dsh@0.2.2-rc.2` 与行业通用标准（原生 DSH Bundle `.tgz`、原生 `@deepseek-ai/dsh-agent-preset`、标准 Agent Skills `SKILL.md` `.md/.zip`、标准 MCP、标准 OpenAI / HTTP REST），**彻底清退假 `.tgz`（`dsh.kind: "skill"|"mcp"|"preset"`）与私有 `dsh.digitalEmployee` 字段**；表层概念全端统一中文业务语义，管理面四大板块与国网「人工智能平台」同语系对齐。
2. **界面极简准则（有数据 + 筛选排序，绝不堆砌冗余子菜单）**：凡可通过「一张完整主表 + 维度筛选器 + 表头列排序」解决的管理、统计、审批与日志诉求，一律收敛在同一视图内完成，严禁拆出碎片化空洞子页面。

---

## 模块行为契约

### 1. 认证、组织准入、Golden Profile 秒级启动与自动保活唤醒

- **ISC 统一身份正规三模认证（正式路线 A `oauth2` / 过渡路线 B `cas_direct` / 兼容 `cas_sso`）、单点登出与三路组织同步**：
  - 遵循国网重庆《ISC_SSO OAuth2 认证集成指导》提供**正式路线 A（`DSH_ISC_MODE=oauth2`，生产首选）**：固定 `response_type=token` 发起授权，回调 `/hub/oauth_callback` 同时原生兼容隐式 `#access_token`（`Cache-Control: no-store` ES5 桥接页自动 XSRF POST）与 `?ticket`/`?code` 换票（`accessToken` 兼容 302 Location 片段、JSON、表单文本三种回包且 `POST` 405 自动回退 `GET`），登出时提取 `iscUserId` 联动 `/isc_sso/logout?iscUserId=...&redirect_uri=...` 销毁全局票据；同时保留 **`cas_direct`（未批 `CLIENT_ID` 前首日免白名单表单直连 + RSA 上行加密，零口令落盘）** 与 **`cas_sso`（Apereo CAS 3.0 兼容模式，支持多授信 `Host` 动态拼装回调 `service`）**；
  - `oauth2/profile` 与 `<cas:user>` 在入口第一时间递归剥离含 `password`/`pwd` 键；平台 `username` 锚定 `iscAdCode`；
  - **三路组织名录互补**：① 接收正式 `isc_services_v1.0.wsdl` SOAP 增量推送（`POST /api/idp/isc/soap`）；② `/ops → 基础管控` 网页直接上传导入 `.xlsx/.csv` 组织与人员花名册（兼容门户信通子树只读同步）；③ 跨单位员工首次登录若 `baseOrgId` 未在本地库登记，`POST /api/idp/jit_upsert` 自动幂等创建 `待完善单位(<baseOrgId>)` 兜底组织节点，绝不卡死正常登录。
- **双模准入拦截（零唤醒）**：支持 `scoped`（ISC 四级组织子树 + 特批个人白名单）与 `all`（全员正常账号开放）；未获准入账号在 Hub 与平台双层返回 `403` 中文受限页且绝不拉起容器。
- **Golden Profile 镜像预烘焙（冷启/唤醒 `< 3~5s`）、热冷存储分离与防断连反代**：
  - **构建期预烘焙**：`dsh-web-instance` 在 `docker build` 阶段将 6 个系统必须件与 9 个全员默认开启功能插件完整预装至 `/opt/dsh-web/golden-profile`（落节点本地高速盘）；未自定义额外插件的员工启动时零 `pnpm` 解包直接复用，消除分钟级安装等待，并提供 **「重置插件运行环境（回退 Golden Profile，保留全部个人资料与历史对话）」** 2 秒自愈能力；
  - **消除启动阻塞**：移除每次启动的全盘 `chown -R /home/dsh` 遍历及跨机 Worker 对本地容器名的 `15s` DNS 盲等；
  - **热冷存储分离**：共享存储（NFSv4）仅挂载员工 `/home/dsh/工作空间` 与轻量持久状态 `/home/dsh/.dsh/{sessions,storages,custom-presets,skills,.sgcc-sso-state}`；`node_modules` 与 Chromium 运行期文件锁落节点本地盘，杜绝 NFS 小文件 IOPS 雪崩与 SQLite 锁死；
  - **反代防断连、大帧支持、旧版 Docker Landlock 兼容与企业旧内核浏览器零侵入兼容**：`run-standaloneproxy.py` 将 `websocket_max_message_size` 调至 `100MB`，并在 `:8889 -> :3080` 内部转发段归一化 `Host / Origin / Cookie`，兼容负载均衡 VIP、域名与直连访问；`DSH_INSTANCE_SECCOMP=auto` 在宿主机 Docker `< 20.10.18` 时自动放行 Landlock 系统调用；`dsh-web-compat` 构建期内置 `core-js/actual`（`chrome>=88`）+ `AbortSignal` 垫片，现代浏览器零开销直通、国网安全浏览器等旧内核按需同步加载并复用于 Univer Viewer 与 PDF Worker；配合 `dsh-web-recover.mjs` 防抖看门狗、默认空闲休眠回收、单用户 `keep_alive` 常驻保活及 `POST /api/automation/trigger`（支持 `session_id` 续跑）。

### 2. 对话、原生数字员工与开发辅助双知识库

- **统一原生数字员工（`@deepseek-ai/dsh-agent-preset`）**：
  - 新建空白对话展示「通用助手」+ 已授权【数字员工】席位与 3 条开场引导词，发出首条消息后锁定身份并在每轮回复上方展示发言人抬头，左侧会话列表支持「按时间 / 按员工」分组；
  - 不再区分“在线配出的专员”与“业务应用包自带的专员”：平台导入原生 `.tgz` 时直接静态扫描 `dsh.bundle.patch`（支持单文件或路径数组）引用的 YAML 中全部 `@deepseek-ai/dsh-agent-preset` 条目（如审计 `audit-desktop`、督办专员），自动合入唯一【数字员工】表统一管理部门可见性、排序与引导词，实例运行时保留其原生专属 Cordis 工具树绝不覆盖。
- **内置真实工具链与纯 API 跨系统跳转技能**：
  - 默认开启通用基础技能（`skill-platform-help`、`skill-excel-reconcile`、`skill-docx-audit`、`skill-pdf-toolkit`、`skill-sgcc-writing`、`skill-sgcc-word`、`sgcc-intranet-mail`）、按需/内置跨内网已注册系统纯 API 免密换票跳转技能 **`skill-sgcc-isc-jump`**（与内网邮箱共用 `.sgcc-sso-state/` `TGC`，口令零落盘）及 4 款官方本地 `stdio` MCP 连接器。
- **去联网原生扩展开发助手与双份权威知识库（按需开启、首屏零打扰）**：
  - 在 `admin-patch.mjs` 解禁上游原生 `preset-cordis`（剥离公网 `tool-web`，中文化为 **「DSH 扩展开发助手」**，工具箱默认关闭、按需开启）与内置右侧栏终端，自带**知识库 ①：原生 DSH 官方 `dsh-doc` 全套开发规范与模板**，并配套内置纯文档技能 **`skill-dsh-intranet-spec`（知识库 ②：渝电光明内网底座差异规范、16 款黄金依赖清单、`/api/open/v1/*` 接口字典与兼容性体检标准）**。

### 3. 工具箱、100% 原生制品契约与导包一键离线兼容性测试器

- **员工端「工具箱」四栏能力广场 + 我的工坊**：
  - **能力广场**收敛为 **`数字员工` | `技能与工具`（内含形态筛选：`全部 / 技能 / 工具连接`）| `功能插件` | `内网软件源`** 四栏；
  - **11 款纯离线功能插件（单一事实源 `deploy/plugins-manifest.json`）**：9 款通用默认开启（`dsh-univer-office@0.6.2`、`dsh-sgcc-sso-auth@1.0.0`、`dsh-md-plus@0.6.2`、`dsh-genui@0.3.4`、`@deepseek-ai/dsh-experimental-session-titles-bundle`、`@deepseek-ai/dsh-experimental-session-search`、`dsh-message-rewind@1.4.1`、`@showin2333/dsh-plugin-share-image@1.1.3`、`meow-memory@0.33.4`）+ 2 款专项按需开启（`gongwen-skill@2.17.0`、`dsh-mask@0.2.29`），全部通过 `P-CHECK-1 ~ P-CHECK-6` 六维正交校验。
- **扩展包离线兼容性测试器（`POST /api/admin/catalog/preflight` & `/api/me/workshop/preflight`）**：
  - 对外部或个人上传的 `.tgz`（业务应用 / 功能插件）与 `.zip/.md`（技能）提供内存无副作用沙箱预检，输出 **7 项逐条中文体检报告**：① 原生 Manifest 与 `cordis.patch.yml` / `Agent Preset` 语法；② 内网 `Verdaccio` 依赖闭包完整性（缺失包名精准点名）；③ 零公网 URL 与零遥测扫描；④ 槽位、路由、工具防撞车与 `/user/<username>` 子路径适配检查；⑤ 青衡设计令牌与禁用词扫描（`ui-lint`）；⑥ 浏览器端 `client.js` 在 Node `vm` 沙箱加载冒烟；⑦ 全栈包 `service/Dockerfile` 与 `GET /healthz` 契约检查。全绿后方可一键正式入库。

### 4. 个人层级资料库、国网公文字库、Univer 加固与旧版 Office 原件零篡改预览

- **与 `/home/dsh/工作空间` 1:1 全开放同源映射**：按已启用数字员工自动实建同名一级目录（及 `通用助手/`、`个人上传与笔记/`，散落无主件定时归 `待整理/`），支持无限多级子目录、全文检索及对话三级范围挂载。
- **国网公文四体开源字库 + `/opt/dsh-fonts` 热挂载槽位**：
  - `dsh-web-instance` 与 `doc-service` 内置开源宋体/小标宋、仿宋、楷体、黑体四族中文字体与 `Liberation / Carlito / Caladea` 西文等宽替代字体，配置 `/etc/fonts/conf.d/65-sgcc-doc-aliases.conf` 完整覆盖 `方正小标宋简体 / 方正小标宋_GBK / 仿宋_GB2312 / 方正仿宋_GBK / 楷体_GB2312 / 方正楷体_GBK / 黑体 / 方正黑体_GBK / 宋体 / Times New Roman / Calibri / Arial`；
  - 预留只读热挂载目录 `/opt/dsh-fonts`（对应宿主机/共享盘 `/data/fonts`），放入企业正版授权 `.ttf/.ttc` 字库免重编镜像即刻对 LibreOffice、Chromium 及前端 `@font-face` 生效。
- **Univer 0.6.2 在线预览编辑加固与旧版二进制 Office 保真预览**：
  - `.xlsx / .csv / .tsv / .docx / .pptx / .univer` 由 `dsh-univer-office@0.6.2` 独家接管（对称修正 `w:docGrid/@w:charSpace` `204.8` 倍字距与 `getCharSpaceApply` 网格步长缺陷，`gatewayStartupTimeoutMs` 放宽至 `30s`、`gatewayRequestTimeoutMs` 放宽至 `20s`，`1.2s` 防抖自动回存原文件）；
  - **老格式 `.doc / .xls / .ppt`（97-2003）原件零篡改预览**：点击后经 `doc-service` 秒转高清 PDF 在右侧栏只读保真预览（原文件 1 字节不改，保障审计证据哈希完整），并在顶栏提供 **「转为可编辑新版（.docx/.xlsx/.pptx）」** 按钮一键生成同目录新版副本切入 Univer 编辑。

### 5. 透明模型路由池、纯透传组件服务池、正规智能体对话接口（`/api/open/v1/agent/*`）与离线内置 Scalar 服务中心

- **配置化多节点模型路由池（Model Routing Pools）**：
  - 员工端隐藏模型选择器；后台支持配置多个逻辑模型池（默认含主力池 `dsh-default`、轻量池 `dsh-fast`、视觉池 `dsh-vl`），每池可挂 1～N 个上游节点，每节点由管理员直填 **目标接口地址 + 模型名 + 自定义请求头字典（Headers，单向掩码保存）+ 权重**（零硬编码 URL 拼接，`dsh-fast` / `dsh-vl` 未单独配节点时自动回退 `dsh-default`），100% 复用 **LiteLLM Proxy** 实现多节点负载均衡、在线拨测与异常熔断。
- **组件服务开放网关与纯透传服务池（`/api/open/v1/*`）**：
  - 提供 **`agent`（DSH 平台正规智能体对话接口族）**、`idp`、`llm`（含 OpenAI 标准 `POST /api/open/v1/llm/v1/chat/completions` 与 `/v1/models`）、`automation`、`doc`（独立无状态容器 `doc-service` 多副本池）及任意动态登记的组件服务池（如 `ocr`、`vision`、`speech`、传统业务 REST API 与 `guardian` 托管的 `dsh-app-*` 服务）；
  - **`/api/open/v1/agent/*` 正规智能体多轮对话与会话查询（100% 复用 `@deepseek-ai/dsh` 原生会话引擎，零自研 Agent 循环）**：
    - `POST /api/open/v1/agent/chat`：发起或续接多轮智能体对话（支持 `preset_id` 数字员工选择、`session_id` 多轮续聊、`message` 指令、`files` 工作空间相对路径附件、`stream: true/false` 标准 `text/event-stream` SSE 流式或同步 JSON 返回；同源浏览器会话默认绑定当前登录人本人实例，`ak-...` 密钥须具 `agent` 或 `automation` 范围权限且自动冷态唤醒休眠实例），对话轨迹同源落入 `/home/dsh/.dsh/sessions`，在 Web 工作台左侧会话栏实时可见可续聊；
    - `GET /api/open/v1/agent/sessions` 与 `GET /api/open/v1/agent/sessions/{session_id}/messages`：从 DSH 原生会话目录只读列出历史会话、轮次消息摘要与关联产出物；
  - **服务中心（Service Center，`/services/platform/api-docs`）**：
    - 100% 复用 **FastAPI 原生 OpenAPI 3.1**（`GET /api/open/v1/openapi.json`，实时合并上述内置接口与后台动态登记的全部组件透传服务池）+ 离线内置开源 **Scalar API Reference（`@scalar/api-reference`，MIT 许可证，零公网 CDN）**，严禁手写接口文档页面；
    - 在工作台 **「工具箱 → 服务中心」** 与独立同源路由 `/services/platform/api-docs`（及运营管理台快捷入口）向所有已获准入登录用户开放三栏企业级接口门户、多语言调用代码（`cURL / Python / JavaScript / Java`）、当前登录态或 `ak-*` 密钥在线实测与 `openapi.json` 一键导出；
  - 对外部算力与业务接口采用**纯透传路由池模式**：网关仅执行三类调用方统一验票（实例内置回环 `127.0.0.1:18935`、注册服务令牌、分权 `ak-...` 密钥）+ `least-inflight` 多节点负载均衡 + 注入自定义上游鉴权请求头原样流式透传与审计记账，绝不强行编排或篡改业务报文；托管全栈应用容器由 `guardian` 在 `32200~32299` 端口段拉起并自动注入独立数据库 `DSH_APP_DB_URL`。
- **双模受控出站代理与受控浏览器手登接管**：`egress-proxy` 支持 `open / whitelist` 0 秒切换；平台零口令存储，受控浏览器命中登录页自动暂停并在右侧面板开启 CDP 实时交互投屏手登。

### 6. 运营管理台（`/services/platform/ops`）国网风格极简四大板块

仅 `platform-admin` 同源会话可访问，全面采用「完整数据列 + 顶部筛选与表头排序」交互，收敛为四大板块：

1. **数据看板**（单页）：顶部核心指标卡（准入/活跃人数、在线实例数、累计会话数、Token 消耗、Worker 水位）+ **统一使用统计主表**（支持按对象类型 `数字员工/业务应用/技能/MCP/组件服务`、所属单位、时间段筛选，点击调用次数列排序即见零调用/高频项）。
2. **运营管控**（3 栏）：
   - **① 应用与数字员工**：切换查看 `业务应用` 与统一 `数字员工`（内置专员与 `.tgz` 原生专员同表管理引导词、排序与可见部门，带 `待审批` 筛选一键审批工坊共享申请）；
   - **② 工具箱与组件服务**：按胶囊筛选 `全部 | 技能(.md/.zip) | MCP 工具连接 | 组件服务(容器托管/外部透传池 + ak密钥) | 功能插件(.tgz)`，顶栏配 `+ 新建/登记`、**`兼容性测试`** 与 `导入标准包 (.tgz)`；
   - **③ 模型路由配置**：配置逻辑模型池（`dsh-default / dsh-fast / dsh-vl` 等）多节点地址、自定义鉴权请求头、权重与一键在线拨测。
3. **运维监控**（3 栏）：
   - **① 链路诊断与容器日志**：一键实测 `浏览器 ↔ 入口 ↔ Hub ↔ 实例` 连通性与延迟；下方提供**免 SSH 在线容器与实例日志查看器**（按节点、目标类型 `核心组件/托管服务/指定员工实例 dsh.log·fulfill.log`、级别筛选，支持一键重建实例、一键重置员工插件环境与导出脱敏诊断包 `.zip`）；
   - **② 安全围栏策略**：双模出站控制 0 秒切换、在线拨测与一键加白；
   - **③ 统一运行与审计日志**（单张大表）：按 `全部 / 登录与管理 / 智能体会话 / 应用与组件调用 / 模型与容器异常` + 部门 + 操作人 + 时间筛选导出，智能体会话行点击「回放」即开抽屉查看完整轨迹与浏览器红框关键帧。
4. **基础管控**（2 栏）：
   - **① 组织、用户与实例配额**：左树（ISC 四级组织）+ 右表（成员、实例状态、常驻保活、管理员授权合一），顶栏配「平台准入范围」「默认实例配额」与 **「导入组织与人员花名册（`.xlsx/.csv`）」**；
   - **② 离线软件源与备份**：筛选切换 `Python (pip) | Node (npm) | 驱动与工具包 | 缺包申请`，顶栏配「导出系统逻辑备份包（`.tar.gz`）」。

### 7. 全栈 `31081+` 高端口矩阵与 `5 × 16C/32G (x86_64)` 生产集群拓扑

- **全栈端口统一落在 `31081 ~ 32499`（全部 `> 30000` 且 `< 32768`）**：
  - 对外正式唯一入口：**`31081`**（`DSH_PUBLIC_PORT=31081`，同源承载工作台、WebSocket、`/ops`、业务应用、`/api/open/v1/*` 与只读 `pip/npm` 源；**`31082`** 留作备控灰度口）；
  - 集群内网控制面：`32101`（Hub 内部 API）、`32102`（Platform）、`32103`（Egress Proxy）、`32104`（Model Gateway）、`32105`（PyPI 只读）、`32106`（PyPI 本机管理 `127.0.0.1`）、`32107`（Verdaccio）；
  - 公共文档与托管服务池：`32110~32119`（`doc-service` 多副本池）、`32200~32299`（`guardian` 托管业务后端固定端口池 `DSH_APP_PORT_RANGE`）；
  - 员工隔离容器池：`32300~32499`（`IntranetSpawner` 确定性宿主映射端口池 `DSH_WORKER_PORT_RANGE`）与 `32376`（Docker mTLS 守护口）。
- **5 台 `16C/32G` 物理分池**：节点 1 承载控制面、离线源与直挂块存储上的 `PostgreSQL 16`（配每日备份及可选外部数据库/Redis 接入）并导出 NFSv4 `/data/{apps,fonts,users}`；节点 2 承载 `doc-service` 双副本与托管组件服务池；节点 3～5 专职运行员工隔离容器池（`DSH_DOCKER_HOSTS` 最少负载派单）。

## 暂缓与范围外说明

- **在线收集表单与跨人公开分享外链**：不在当前底座契约范围内。

## 修订记录

| 日期 | 决定 | 落点 |
| --- | --- | --- |
| 2026-11-19 ~ 12-01 | 1.0–2.0 基础底座、青衡设计系统（ADR 0004）、纯个人资料库 + 去水印 `dsh-univer-office@0.6.2` + 登录页暂停手登 + 五子栈集群（ADR 0006）、插件六维防撞车门禁 `P-CHECK-1~6` | 历史提交 / ADR 0001–0006 |
| 2026-12-02 | 重庆真实 ISC CAS 3.0 `fm1` RSA 表单直连与门户信通子树同步（ADR 0007）；瘦个人实例（`3g`）+ 独立 `doc-service` + `/api/open/v1/*` 开放网关 + 多节点池调度 | 本文件 / ADR 0007 |
| 2026-12-03（上午） | 在 `community-bundles.py` 源头对称修复 `dsh-univer-office@0.6.2` OOXML `w:docGrid/@w:charSpace` `204.8` 倍字距放大与排版引擎网格步长乘法缺陷 | 本文件 / deploy/instance/community-bundles.py |
| 2026-12-03（V3 生产收敛定版 ADR 0008） | **全面升级至 V3 生产可用基线**：① 100% 对齐原生 DSH Bundle / `Agent Preset` 契约（清退假 `.tgz` 与 `dsh.digitalEmployee`），新增 7 项导包离线兼容性测试器并开放去联网原生 `preset-cordis` + 内网规范双知识库；② 建立可自定义 URL 与鉴权 Header 的多节点逻辑模型池（`dsh-default/dsh-fast/dsh-vl`）及纯透传组件服务池（`ocr/speech` 等）；③ 镜像预烘焙 `/opt/dsh-web/golden-profile` 实现秒级启动、热冷存储分离、`100MB` WS 与反代归一化及插件环境一键重置；④ 内置开源公文四体字库 + `/opt/dsh-fonts` 热挂载/`@font-face` 下发、放宽 Univer 超时并支持老 `.doc/.xls/.ppt` 原件零篡改 PDF 保真预览与一键转新版；⑤ 全栈端口锁定 `31081/31082` + `32101~32499`，补齐 ISC `/isc_sso/logout`、网页导入花名册、`baseOrgId` 兜底与 `skill-sgcc-isc-jump`，并将 `/ops` 重构为国网风格极简四大板块 | 本文件 / GLOSSARY.md / [ADR 0008](../adr/0008-production-v3-native-bundle-gateway-and-fast-boot.md) / docs/architecture.md / docs/deployment.md / docs/plugins.md / docs/scenario-onboarding.md |
