# 部署与集群运维（「渝电小信」正式上线定版）

本手册按 **「基础部署 + ISC 统一身份（最小闭环上线） → 进阶功能与配套服务按需扩展」** 两阶段编排，既支持单机试点一键起栈，也支持 **`5 × 16C/32G (x86_64)` 五子栈生产跨节点部署**。全栈采用 **`31081 ~ 32499` 高端口矩阵**（内置一键自签私有根 CA + 多 SAN HTTPS 证书与独立 HTTP 引导跳转端口，零低端口冲突、零临时随机端口抢占）。

> **安全红线**：严禁在任何版本库文件或脚本参数中写入真实生产服务器 IP、云平台账号或明文口令；所有现场地址与密钥仅保存在部署机本地未入库的 `deploy/.env`（权限 `0600`）。

---

## 一、基础部署方案（最小必配闭环：让员工登得进、能对话、能在线编文档）

完成本节 4 步即可正式开放给员工使用：**统一身份登录、通用助手对话、个人多级资料库（含 7 天回收站）、Univer（`.docx`/`.xlsx`/`.csv`）默认直编、`.pdf`/`.pptx`/`.ofd`/旧 Office 高清版式预览、14 款内置插件与 12 项通用办公技能** 全部开箱即用。

### 1.1 部署前你只需准备的 4 项清单

| # | 准备项 | 试点 / 试运行（约 30 人） | 生产标准规模（300～500 授权员工 / 50～65 并发热实例） |
| --- | --- | --- | --- |
| 1 | **服务器与存储** | `1 × 16C/32G (x86_64)` + `500 GB` 本地盘（推荐 Ubuntu 22.04/24.04 内核，开启 Landlock LSM） | `5 × 16C/32G (x86_64)`（每台 `100 GB` 系统盘）+ **节点 1 挂载 `2 TB` 云块盘（EVS）**；节点 3~5 宿主机内核须开启 Landlock LSM |
| 2 | **至少 1 套大模型推理接口** | 内网已部署的对话或视觉多模态大模型推理服务（自建 vLLM / SGLang / MindIE，如 Qwen3-32B / DeepSeek-R1 / Qwen2.5-VL / Qwen3-VL；**或**向重庆内网人工智能平台 `http://25.64.72.153:19000/lmp-cloud-ias-server/api/llm/chat/completions/V2` 申请应用密钥） | 同左；建议按 `极速`（轻量快速响应）与 `思考`（强推理/多模态）准备多节点地址做负载均衡 |
| 3 | **网络与高端口放行** | 仅需放行宿主机对外 **`:31081`**（如走 ELB 需开启 WebSocket，空闲超时 `>= 600s`） | ELB 仅对外暴露 **`:31081`**（WebSocket 超时 `>= 600s`，`:31082` 留作灰度备口）；5 台机器内网互通放行 `32101 ~ 32499` |
| 4 | **首批管理员与人员表** | 提前确认 `1～2` 名平台管理员域账号（填入 `DSH_PLATFORM_ADMINS`） | 同步准备一份待授权员工花名册 `.xlsx`（上线后在 `/ops → 人员与权限` 可下载标准模板一表导入） |

### 1.2 全栈 `31081 ~ 32499` 高端口分配表

平台拆分为 `deploy/stacks/` 下五个职责正交的子栈，统一由 `deploy/dshctl.sh` 编排，所有监听端口均严格落在 **`31081 ~ 32499`**（全部 `> 30000` 且 `< 32768`，避开 Linux `ip_local_port_range` `32768~60999`）：

| 流量方向 / 子栈 | 默认端口（TCP） | 对应组件与环境变量 | 生产暴露范围说明 |
| --- | --- | --- | --- |
| **对外唯一正式入口**（`04-core`） | **`31081`** | `hub`（`DSH_PUBLIC_PORT=31081`） | 负载均衡器唯一对外正式服务口（开启 WebSocket，空闲超时 `600s`），同源承载工作台、`/ops`、业务应用、`/api/open/v1/*` 与只读 `pip/npm` 源 |
| **对外灰度/备控预留口** | **`31082`** | 备控节点演练 / 灰度验证口 | 生产防火墙预留备口（可选设 `DSH_HTTP_REDIRECT_PORT=31080` 做 HTTP→HTTPS 跳转） |
| **集群内网：Hub API**（`04-core`） | **`32101`** | `hub:8081`（`DSH_HUB_API_PORT=32101`） | 仅限 VPC 子网内远程 Worker 实例与守护进程回连 |
| **集群内网：平台内核**（`04-core`） | **`32102`** | `platform:8000`（`DSH_PLATFORM_PORT=32102`） | 仅限 VPC 子网内部互通 |
| **集群内网：出站代理**（`04-core`） | **`32103`** | `egress-proxy:3128`（`DSH_EGRESS_PORT=32103`） | 仅限 VPC 子网内部互通 |
| **集群内网：模型路由池**（`03-llm-gateway`） | **`32104`** | `model-gateway:4000`（`DSH_LLM_GATEWAY_PORT=32104`） | 仅限 VPC 子网内部互通 |
| **集群内网：PyPI 只读口**（`02-mirrors`） | **`32105`** | `pypi:8080`（`DSH_PYPI_PORT=32105`） | 仅限 VPC 子网内部互通（外部办公机统一走 `:31081/pypi/simple/`） |
| **本机回环：PyPI 管理口**（`02-mirrors`） | **`32106`** | `pypi:8081`（`DSH_PYPI_ADMIN_PORT=32106`） | 仅绑定 `127.0.0.1`，不出宿主机 |
| **集群内网：Verdaccio 源**（`02-mirrors`） | **`32107`** | `verdaccio:4873`（`DSH_VERDACCIO_PORT=32107`） | 仅限 VPC 子网内部互通 |
| **本机回环：数据库映射**（`01-data`） | **`32108`** | `platform-db:5432`（`DSH_DB_HOST_PORT=32108`） | 默认仅绑主控机 `127.0.0.1`（托管服务跨机访问时按内网 IP 受控放行） |
| **集群内网：公共文档服务池**（`04-core`） | **`32110, 32111`** | `doc-service` 多副本池（`DSH_DOC_SERVICE_PORT=32110`） | 仅对控制节点 `platform` 开放 |
| **集群内网：托管组件服务池** | **`32200 ~ 32299`** | `guardian` 部署 `dsh-app-*`（`DSH_APP_PORT_RANGE=32200-32299`） | 仅对控制节点反代开放，自动注入独立库 `DSH_APP_DB_URL` |
| **集群内网：员工实例映射池**（`05-worker`） | **`32300 ~ 32499`** | `IntranetSpawner` 固定宿主端口池（`DSH_WORKER_PORT_RANGE=32300-32499`） | 仅对控制节点 `hub` 反代开放（替代随机临时端口） |
| **集群内网：Worker 远程守护口** | **`32376`** | Docker Daemon mTLS 远程调度口 | 仅允许控制节点单向发起 mTLS 连接 |

### 1.3 基础部署完整步骤与命令

#### 第 1 步：在联网构建机打包离线整包
```bash
# 从 deploy/.env.example 同源读取 DSH_INSTANCE_IMAGE（当前 dsh-web-instance:0.2.2-rc.2）并构建 linux/amd64 全量离线镜像包
# 如随同离线包一起带入业务场景 .tgz 包，可设置 EXTRA_BUNDLES_DIR=./dist-bundles 自动封装进 bundles/
EXTRA_BUNDLES_DIR=./dist-bundles bash deploy/build-offline.sh
# 产物：dsh-web-offline-3.0.0-amd64.tar
```
> 当离线包 `bundles/*.tgz` 存在扩展一体包且未设置 `SKIP_BUNDLES=1` 时，`install.sh` 会在 `platform /healthz` 就绪后自动校验 `SHA256SUMS.txt` 并完成 Verdaccio 推送、托管容器部署与权限保留。

#### 第 2 步（方式 A）：单机快速部署（试点 / 演示环境）
```bash
# 方式 1：从离线安装包一键拉起
tar -xf dsh-web-offline-3.0.0-amd64.tar
cd dsh-web-offline-3.0.0-amd64
PORT=31081 PUBLIC_ORIGIN=http://<服务器内网IP或域名>:31081 bash install.sh

# 方式 2：在源码仓库直接拉起全栈（构建/调试环境）
cd deploy
cp .env.example .env && chmod 600 .env
# 编辑 .env：填写 DSH_PUBLIC_ORIGIN、DSH_PLATFORM_ADMINS 与随机强密钥
./dshctl.sh doctor
./dshctl.sh up all
```

#### 第 2 步（方式 B）：`5 × 16C/32G + 2TB` 云块盘生产集群标准落位（推荐正式投产）
针对每台计算节点本地系统盘 `100 GB`、节点 1 外挂一块 `2 TB` 云块存储（EVS）的硬件拓扑，采用 **「数据库块盘本地直写 + 个人资料/字库 NFSv4 共享 + Golden Profile 运行态落节点本地盘」** 热冷分离架构：

1. **节点 1（主控、存储宿主与离线源节点，`16C / 32G`）**：
   - 将 `2 TB` 云块盘挂载至 `/data`，创建目录 `/data/{pgdata,backups,mirrors,fonts,apps,users}`；
   - `/data/pgdata` 本地块盘直写运行 `PostgreSQL 16`（**严禁将 PG 数据目录置于 NFS 上**）；配置 `DSH_USER_DATA_ROOT=/data/users`、`DSH_EXTRA_FONTS_DIR=/data/fonts`，并通过 NFSv4 向节点 `2~5` 导出 `/data/apps`、`/data/fonts`（只读）与 `/data/users`；
   - 按顺序拉起控制面四子栈：
     ```bash
     cd deploy && cp .env.example .env && chmod 600 .env
     # 在 .env 中设置 DSH_PUBLIC_ORIGIN、DSH_DOC_SERVICE_URLS、DSH_DOCKER_HOSTS 等集群参数
     ./dshctl.sh doctor
     ./dshctl.sh up data && ./dshctl.sh up mirrors && ./dshctl.sh up llm && ./dshctl.sh up core
     ./dshctl.sh status
     ```
2. **节点 2（公共文档引擎与托管场景容器池，`16C / 32G`）**：
   - 运行无状态 `doc-service` **双副本**（监听 `:32110, :32111`，每副本限额 `4C / 5G`），节点 1 `.env` 中设 `DSH_DOC_SERVICE_URLS=http://<节点2_IP>:32110,http://<节点2_IP>:32111`；
   - 预留 `~17 GB` 内存承载由 `guardian` 托管的业务应用后端容器池（`32200~32299`，随 `.tgz` 上架自动部署 `12~18` 个微服务）。
3. **节点 3 ~ 节点 5（专职员工隔离容器池 `DSH_DOCKER_HOSTS`，`3 × 16C / 32G`）**：
   - 配置 Docker 日志轮转（`max-size: 50m, max-file: 3`）并挂载节点 1 NFSv4 共享的 `/data/users` 与 `/data/fonts`；
   - 节点本地盘保持 Golden Profile（预烘焙 6 个系统必须件与 8 个默认开启通用插件），`IntranetSpawner` 自动通过 `DSH_DOCKER_HOSTS` 在 `32300~32499` 固定端口段拉起隔离容器（单实例 `DSH_INSTANCE_MEM_LIMIT=4g`，`24h` 空闲休眠，并由 `guardian` 维护热实例预热池），稳定承载 `50～65` 并发活跃容器与 `300～500` 授权员工日常秒进。

#### 第 3 步：启用内网 HTTPS（解决浏览器安全拦截，且为语音麦克风采集必选前置条件）
```bash
cd deploy
# 读取 .env 中的 DSH_PUBLIC_ORIGIN 与 DSH_TRUSTED_HOSTS 一键签发 20 年私有根 CA 与多 SAN 服务端证书
./tls/gen-intranet-cert.sh
# 在 deploy/.env 中设置 DSH_TLS_ENABLE=1（同时把 DSH_PUBLIC_ORIGIN 改为 https://...）并重启 core
./dshctl.sh up core
```
终端电脑可在门户登录页或帮助中心下载 `yudian-xiaoxin-root-ca.crt` 安装至「受信任的根证书颁发机构」（若现场已有信通正式证书，直接替换 `deploy/tls/server.crt` 与 `server.key` 即可）。

#### 第 4 步：登录 `/ops` 接入首个大模型节点并验证工作台
1. 管理员访问 `<DSH_PUBLIC_ORIGIN>/services/platform/ops`。
2. 进入 **「服务与模型 → 大模型服务 → + 接入大模型」**：填入展示名称、真实 `model` 编码、协议（`OpenAI Chat Completions` 或 `Anthropic Messages`）、鉴权方式及 **1~N 个全量推理接口地址**（如 `http://<推理机IP>:8000/v1/chat/completions`，所填即所发），点击 **「保存前拨测」** 确认 `max_tokens=1` 真实连通后保存（可使用 `.env` 初始种子或彻底删除旧种子，系统仅需至少保留 1 个有效节点）。
3. 进入 **「路由与编排 → 逻辑档位与前置路由」**：确认 `极速 (dsh-fast)` 与 `思考 (dsh-default)` 两档已绑定你接入的大模型节点，工作台输入框即可立即使用。

---

## 二、重庆内网 ISC 统一身份两阶段接入方案

> 实测确认：重庆内网 `http://cas.cq.sgcc.com.cn/isc_sso` 实际部署为 **Apereo CAS 3.0**（`fm1` 登录表单 + RSA 上行加密 + 逐条前缀 `service` 白名单，且 `<cas:user>` 返回含 `passWord` 的 URL 编码 JSON 须第一时间脱敏），同时集团信通规范支持申请 OAuth2 `CLIENT_ID`。两套通道代码均已在底座就绪。

### 2.1 阶段一：进场首日免等审批直接投产（`DSH_ISC_MODE=cas_direct`）
在尚未拿到 ISC 正式 OAuth2 `CLIENT_ID` 或回调白名单前，首日可立即上线试运行：
1. 在 `deploy/.env` 中配置：
   ```dotenv
   DSH_IDP=isc
   DSH_ISC_MODE=cas_direct
   DSH_ISC_BASE=http://cas.cq.sgcc.com.cn
   DSH_ISC_PUBLIC_BASE=http://cas.cq.sgcc.com.cn
   DSH_ISC_VERIFY_SERVICE=<内网已注册白名单回调URL，例如 http://tbbb.cq.sgcc.com.cn:80/report_main>
   DSH_PLATFORM_ADMINS=<首批管理员ISC域账号，多个逗号分隔>
   ```
2. 执行 `./dshctl.sh up core` 生效。员工在登录页输入域账号口令后，后端单次内存瞬时 RSA 换票验票（零口令落盘、自动剥离 `passWord` 字段、遇 `L-100514~100517` 风控码直接熔断不重试）。
3. 管理员进入 `/ops → 人员与权限`，一键上传导入 `.xlsx/.csv` 人员花名册与能力授权表即可赋权使用（零依赖 ISC 组织树）。

### 2.2 阶段二：正式生产单点登录 `oauth2`（需向 ISC 运维申请的 6 项清单）
确定平台对外 `<ORIGIN>`（即 `DSH_PUBLIC_ORIGIN`，如 `https://<正式域名或VIP>:31081`）后，下表可直接复制转发给重庆 ISC 运维申请：

| # | 需 ISC 侧配置/反馈项 | 我方提供值 / 要求 | 说明 |
| --- | --- | --- | --- |
| 1 | **创建 OAuth2 应用并颁发 `client_id`** | 请新建应用并反馈 `isc_application.CLIENT_ID`（及如有 `client_secret` 一并告知，无则留空） | 我方填入 `.env` 的 `DSH_ISC_CLIENT_ID` |
| 2 | **授权登录回调地址（`redirect_uri` 白名单）** | `<ORIGIN>/hub/oauth_callback` | ISC 认证通过后回跳目标；授权与换票均严格传递此完全一致 URL |
| 3 | **单点注销回跳地址（`/isc_sso/logout`）** | `<ORIGIN>/hub/login` | 退出登录时跳转 `{ISC_PUBLIC}/isc_sso/logout?iscUserId=<用户ID>&redirect_uri=<urlencode(ORIGIN/hub/login)>` |
| 4 | **确认正式 ISC 服务地址与端口** | 如 `http://cas.cq.sgcc.com.cn` | 确认浏览器访问地址（`DSH_ISC_PUBLIC_BASE`）与后端服务器直连地址（`DSH_ISC_BASE`）是否一致 |
| 5 | **确认返回形态与字段权限** | 确认 `response_type=token` 回调形式（`#access_token` 隐式或 `?ticket` 经 `accessToken` 换票），并确保 `profile` 返回 `iscAdCode` / `iscUserId` / `name` / `baseOrgId` | 平台底座已原生兼容隐式 `#access_token` 与 query `?ticket` 三种回包形态 |
| 6 | **组织人员 WSDL 同步接收地址**（可选） | `<ORIGIN>/services/platform/api/idp/isc/soap` | 接收 ISC 增量推送报文（未开通前走 `/ops → 人员与权限` Excel 一表导入） |

### 2.3 阶段三：拿到 `client_id` 后的现场自检与零代码切换
```bash
# 1. 探测 ISC OAuth2 authorize 是否已放行该 client_id 与 redirect_uri（返回 HTTP 200/302 登录页为正常）
python tools/isc_probe.py oauth2 \
  --isc-base http://cas.cq.sgcc.com.cn \
  --client-id <ISC颁发的CLIENT_ID> \
  --callback <ORIGIN>/hub/oauth_callback
```
确认通过后，更新 `deploy/.env`：
```dotenv
DSH_ISC_MODE=oauth2
DSH_ISC_CLIENT_ID=<ISC颁发的CLIENT_ID>
DSH_ISC_OAUTH_RESPONSE_TYPE=token
DSH_ISC_OAUTH_TOKEN_METHOD=auto
DSH_ISC_JIT_PROVISION=1
```
执行 `./dshctl.sh up core` 即零代码切换至正式单点登录。（若部分局点按 CAS 3.0 `<ORIGIN>/hub/cas_callback` 前缀白名单接入，可改设 `DSH_ISC_MODE=cas_sso`，协议详情见 [ADR 0007](adr/0007-isc-cas-real-integration.md)。）

---

## 三、进阶功能与配套服务按需扩展方案（需要什么功能 → 部署什么服务 → 怎么接进 DSH）

基础部署已涵盖对话、资料库、Univer 编辑与全套内置办公能力；以下进阶能力全部按需独立扩展，**不启用则零额外硬件与运维负担**。

### 3.1 进阶功能 ↔ 配套服务速查总表

| 你想开启的进阶功能 | 是否需额外部署独立服务 | 推荐硬件与配套服务选型 | 部署后在 DSH 平台哪里接入 |
| --- | --- | --- | --- |
| **A. 国网红头公文字体不串行精确渲染** | 否（直接拷入字库） | 单位正版 `.ttf/.ttc` 字库（方正小标宋、仿宋_GB2312、楷体_GB2312 等） | 放入 `/data/fonts` → `.env` 设 `DSH_EXTRA_FONTS_DIR=/data/fonts` |
| **B. 扫描件 / 票据 / 图片 OCR 识别** | **可选**（支持视觉的大模型可零部署复用） | ① 复用 `Qwen2.5-VL` / `Qwen3-VL`；或 ② 独立部署开源 `RapidOCR` / `PaddleOCR` HTTP 服务 | `/ops → 服务与模型 → HTTP 服务与基础引擎 → vision → 配置` |
| **C. 对话语音输入 +「记录会议」声纹分离纪要** | **是**（需 GPU 机 + 开启底座 HTTPS） | 独立部署 **`../voice-desk`**（1 张 V100/T4/3080+ GPU，约 `10.6 GiB` 离线包，起 `:8020`） | `/ops → 服务与模型 → HTTP 服务与基础引擎 → speech → 配置` |
| **D. 毫秒级前置自动升档（System-One 决策路由）** | 仅开启自动升档时需要 | 部署 **TypeSafe Jev** 决策引擎（提供 `/v1/systemone` 接口，轻量 CPU/GPU） | `HTTP 服务与基础引擎 → decision → 配置` 填入 `/v1/systemone` 地址，再到 `路由与编排` 开启前置路由 |
| **E. 文生图与外部向量检索（Embedding）** | 按需 | 兼容 OpenAI `/v1/images/generations` 的生图服务 / BGE-M3 TEI/vLLM 向量服务 | `/ops → 服务与模型 → HTTP 服务与基础引擎 → image` 或 `embedding → 配置` |
| **F. 把单位业务 HTTP 接口接成 Skill / MCP 工具** | 按需（复用已有内网业务系统） | 单位已有 REST API 或远程 Streamable-HTTP / SSE MCP 服务 | `/ops → 服务与模型 → + 接入 HTTP 服务`（可点 **「转 MCP」**）；或 `/ops → 能力目录 → + 新建连接器` |
| **G. 上线独立全栈业务应用（如重点工作督办、数字化审计）** | 从对应独立业务仓打 `.tgz` | 节点 2 预留托管容器空间（`32200~32299`，`guardian` 自动拉起，无需手工起容器） | `/ops → 能力目录 → 导入标准包 (.tgz)`，再到 `人员与权限` 按人赋权 |

### 3.2 各进阶能力推荐部署与接入操作指引

1. **进阶 A｜国网公文字体无损渲染**
   - `doc-service` 镜像已预置 49 款开源真字库；如需匹配党政/国网公文专有版权字体，仅需把正版 `.ttf/.ttc` 字体文件拷入宿主机的 `/data/fonts/`，在 `deploy/.env` 设置 `DSH_EXTRA_FONTS_DIR=/data/fonts`，执行 `./dshctl.sh up core` 即可由 `doc-service` 与工作台 `fonts.css` 自动加载。
2. **进阶 B｜扫描件、票据与图片文字识别（`vision`）**
   - **路线 1（零额外部署，推荐优先）**：若你在基础部署阶段已接入支持视觉的多模态大模型（如 Qwen2.5-VL / Qwen3-VL），直接在 `/ops → 服务与模型 → HTTP 服务与基础引擎 → vision → 配置` 将供给方式选为 **「复用对话大模型档位看图（推荐）」** 并保存，列表状态即变为绿色 `复用模型 (dsh-fast)`。
   - **路线 2（高并发专职 OCR 集群）**：当日常存在大批量扫描票据、PDF 影印版流水化提取需求时，在空闲 CPU/GPU 服务器部署开源 `RapidOCR` 或 `PaddleOCR` 封装服务（暴露 `/v1/ocr`），回到 `vision → 配置` 切换为 **「使用下方独立 OCR 服务实例」** 并填入完整实例地址、拨测保存。
3. **进阶 C｜对话语音转文字与「记录会议」多人声纹分离（`speech`）**
   - **前置条件**：必须在基础阶段第 3 步开启了 **HTTPS**（否则浏览器因非安全上下文禁止网页调用麦克风）；
   - **推荐部署**：使用同级独立语音服务仓库 **`../voice-desk`（`voice-desk-server` E89+）**，在 GPU 服务器（`V100 32G` / `T4` / `RTX 3080+`）解压约 `10.6 GiB` 离线包执行 `./deploy.sh` 拉起 `:8020`（详细构建与硬件参数见 [第五节](#五配套内网语音服务voice-desk对接离线部署与后续迭代约定)）；
   - **接入平台**：在 `/ops → 服务与模型 → HTTP 服务与基础引擎 → speech → 配置` 填入 `http://<VOICE_DESK_IP>:8020`（双卡可填两行做权重均衡）并点击「保存前拨测」，通过后工作台右下角麦克风按钮与「记录会议」工作台即刻就绪。
4. **进阶 D｜System-One 前置毫秒级快速升档决策（`decision`）**
   - **不部署时**：在 `/ops → 路由与编排 → 逻辑档位与前置路由` 保持「System-One 前置决策路由」开关关闭，员工自己按需选择 `极速` 或 `思考` 即可，平台零报错、零性能损耗。
   - **开启自动升档时**：部署 **TypeSafe Jev** 引擎（对外提供 `/v1/systemone`），在 `/ops → 服务与模型 → HTTP 服务与基础引擎 → decision → 配置` 填入完整地址 `http://<JEV_IP>:8080/v1/systemone`；点击 **「调试」** 可直接在内置双栏 Jev 纯 JSON 调试器中测试 `noul / choice / score` 概率输出，确认正常后再去 `路由与编排` 开启前置升档开关与阈值。
5. **进阶 E｜AI 文生图（`image`）与向量检索（`embedding`）**
   - 分别在内网 GPU 服务器启动兼容 OpenAI Images 协议的生图服务（`/v1/images/generations`）或 TEI/vLLM 向量服务（`/v1/embeddings`），并在 `/ops → 服务与模型 → HTTP 服务与基础引擎` 对应行的 **「配置」** 中填入实例地址及鉴权，保存后统一经 `/api/open/v1/image/*` 与 `/api/open/v1/embedding/*` 向技能和业务应用供能。
6. **进阶 F｜接入单位现有内网 HTTP 业务接口 / 标准 MCP 工具**
   - **接普通内网 HTTP 接口**：进入 `/ops → 服务与模型 → HTTP 服务与基础引擎 → + 接入 HTTP 服务`，填入服务名称、标识（如 `asset-api`）、实例 URL 及 Bearer/自定义 Header 密钥；保存后容器内 `Skill` 脚本可免密请求 `http://127.0.0.1:18935/api/open/v1/asset-api/*`（鉴权密钥由网关服务端自动代注，绝不进员工容器）。
   - **将 HTTP 接口直接变成智能体工具（转 MCP）**：在刚刚接入的服务行点击 **「转 MCP」**，粘贴 OpenAPI 3.0/3.1 (YAML/JSON) 或 `cURL` 命令解析预览工具列表后一键上架；若外部系统本身已是标准 Streamable-HTTP / SSE MCP 服务，直接在 `/ops → 能力目录 → 服务连接器 → + 新建连接器` 填 URL 或粘贴 `{"mcpServers": {...}}` JSON 即可。
7. **进阶 G｜按需部署独立业务场景应用（如重点工作督办、数字化审计）**
   - 从各自独立仓库（如 `../dsh-supervision`、`../dsh-audit-plugin`）打包标准 `.tgz` 制品包；
   - **方式 1（随离线包静默带入）**：打包离线包前将 `.tgz` 放入 `EXTRA_BUNDLES_DIR` 目录，现场跑 `install.sh` 自动完成安装；
   - **方式 2（运行期热上架）**：随时登录 `/ops → 能力目录 → 业务应用`，点击右上角 **「导入标准包 (.tgz)」** 上传，含 `service/Dockerfile` 的全栈包会自动构建镜像并在 `32200~32299` 拉起容器（已配置热参数可点击 **「运行参数」** `< 1s` 调整默认模型档位、内存和超时），最后前往 **「人员与权限 → 按能力批量选人」** 勾选授权员工即可使用。

---

## 四、日常运维命令、无损备份与 `.env` 核心参数速查

### 4.1 常用集群运维与数据迁移命令（`dshctl.sh`）

```bash
cd deploy

# 上线前 / 巡检全项体检（端口冲突、磁盘水位、内核 Landlock、TLS 有效期、49 字库、PG16 与模型网关连通性）
./dshctl.sh doctor

# 查看各子栈实时状态
./dshctl.sh status

# 跨版本或跨机无损逻辑备份导出（可加 --exclude-media 跳过演示视频与截图大文件）
./dshctl.sh export ./backups/dsh-backup-$(date +%Y%m%d).tar.gz

# 定时增量轮转备份（自动保留最近 7 份）
./dshctl.sh backup-auto ./backups --keep 7

# 一键无损导入恢复
./dshctl.sh import ./backups/dsh-backup-20261208.tar.gz
```

### 4.2 `deploy/.env` 核心环境变量速查

| 变量 | 默认值 / 示例 | 说明 |
| --- | --- | --- |
| `DSH_PUBLIC_ORIGIN` | `http://127.0.0.1:31081` | 浏览器访问平台的完整对外 Origin（生产填 `https://<ELB_VIP或正式域名>:31081`） |
| `DSH_PUBLIC_PORT` | `31081` | 门户对外监听高端口 |
| `DSH_TLS_ENABLE` | `0`（生产建议 `1`） | 启用后由 Hub 终结 HTTPS（支持 `./tls/gen-intranet-cert.sh` 一键自签或挂载正式证书） |
| `DSH_TRUSTED_HOSTS` | 留空自动推导 | 可选：额外授信访问 `Host` 列表（逗号分隔，兼容 IP、`:31082` 备口与正式内网域名共存） |
| `DSH_PLATFORM_ADMINS` | `admin` | 首批平台管理员域账号（逗号分隔） |
| `DSH_HUB_API_PORT` / `DSH_PLATFORM_PORT` / `DSH_EGRESS_PORT` / `DSH_LLM_GATEWAY_PORT` | `32101` / `32102` / `32103` / `32104` | 控制面各核心组件内网端口 |
| `DSH_PYPI_PORT` / `DSH_PYPI_ADMIN_PORT` / `DSH_VERDACCIO_PORT` | `32105` / `32106` / `32107` | 三合一离线软件源端口 |
| `DSH_DOC_SERVICE_URLS` | `http://doc-service:8090` | 公共文档转换引擎地址池（多副本逗号分隔，如 `:32110,:32111`） |
| `DSH_SPEECH_SERVICE_URLS` | 留空待接入（如 `http://<VOICE_DESK_HOST>:8020`） | 外部语音转写与声纹分离上游池（亦可在 `/ops` 热配） |
| `DSH_DOCKER_HOSTS` | 留空走本机 sock | 员工容器专职 Worker 节点 Docker 地址池 |
| `DSH_WORKER_PORT_RANGE` / `DSH_APP_PORT_RANGE` | `32300-32499` / `32200-32299` | 员工容器与托管组件服务确定性宿主端口池 |
| `DSH_INSTANCE_SECCOMP` | `auto` | 实例 seccomp 策略（默认 `auto`：宿主机 Docker `< 20.10.18` 时自动附带 `seccomp=unconfined` 放行 Landlock） |
| `DSH_USER_DATA_ROOT` / `DSH_EXTRA_FONTS_DIR` | 留空走命名卷 | 生产共享目录根路径（如 `/data/users`）与正版公文字库热挂载路径（如 `/data/fonts`） |
| `DSH_IDLE_TIMEOUT` | `86400` | 实例默认空闲自动休眠秒数（24 小时；`keep_alive` 用户免回收） |
| `DSH_IDP` / `DSH_ISC_MODE` | `isc` / `oauth2`（或 `cas_direct`） | 统一身份源与认证模式：`oauth2`（正式 OAuth2.0）\| `cas_direct`（首日免审批过渡）\| `cas_sso`（CAS 3.0 兼容） |

---

## 五、配套内网语音服务（`../voice-desk`）对接、离线部署与后续迭代约定

「渝电小信」对话底栏 **「语音」** 入口与开放网关 `speech` 能力域（`/api/open/v1/speech/*`、`dsh-open asr/diarize`、`speech_asr` MCP）默认对接同级独立 GPU 服务仓库 **`../voice-desk`**（`voice-desk-server`，E89 及以上基线；遵循纯底座边界，本仓不内置 ASR/分离模型与 GPU 推理代码）。

### 5.1 模型栈、硬件适配与默认内置资源（`voice-desk-server` E88/E89）

| 组件 | 选型与许可 | 运行设备 | 核心特性与回退策略 |
| --- | --- | --- | --- |
| **语音转写（ASR）** | `Qwen/Qwen3-ASR-1.7B`（`vLLM 0.14` `AsyncLLM` 连续批处理） | GPU（约 `3.9 GiB` fp16 权重，总显存 `~10.6 GiB`） | **V100（`sm_70`）/ T4（`sm_75`）**：设 `VD_DTYPE=float16`（自动走 `FLASHINFER + TORCH_SDPA`，无 bf16/FA2）；**RTX 3080+（`sm_86+`）**：默认 `VD_DTYPE=auto`（`bf16`）；T4 `float16` 与 3080 `bf16` 实测转写结果逐字节一致 |
| **说话人分离（Diarization）** | `DimQ1/nemotron-3-diarization-onnx/int8`（NVIDIA Nemotron 3 ONNX INT8，OpenMDW-1.1，约 `105 MB`） | **纯 CPU**（`onnxruntime`，禁用自旋防抢 vLLM 核，**0 GPU 显存**） | 离线 30.4s AOSC/FIFO 状态机，10ms 精度、支持至多 8 人与重叠发言，按首次出场输出 `发言人 1 / 发言人 2 / ...`；权重缺失时自动平滑回退离线 VAD + `参会者`（`diarization: "vad_fallback"`） |
| **人声检测（VAD）** | `xukaituo/FireRedVAD`（Apache-2.0，`0.6M` 约 `2.2 MB`，离线 `VAD/` + 10ms 流式 `Stream-VAD/`） | **纯 CPU** | 显著降低静音误触发与漏检；权重或依赖缺失时平滑回退 `silero-vad==6.2.1` |
| **时间戳对齐** | `Qwen/Qwen3-ForcedAligner-0.6B` | GPU（仅原生会议离线精对齐按需独占锁） | `inference_session_guard` 读写租约隔离，冲突时 `/v1/audio/transcriptions` 诚实返回 `503` |
| **默认行业词典（E88）** | `app/defaults/hotwords.bundle.json`（118 条电力热词与替换规则） | 随镜像打包 | 仅在全新空 `/data` 首次启动落盘；现场已有词典（含空词典）与 `llm.json` 升级零覆盖 |

### 5.2 开放网关路由映射与接通方式

1. **配置上游地址（二选一，均零改码）**：
   - 在 `deploy/.env` 填写 `DSH_SPEECH_SERVICE_URLS=http://<VOICE_DESK_HOST>:8020`（双卡并行可填逗号分隔池 `http://<VOICE_DESK_HOST>:8020,http://<VOICE_DESK_HOST>:8021`，自动 `least-inflight` 负载均衡），然后执行 `./dshctl.sh up core`；
   - 或直接在 `/services/platform/ops → 服务与模型 → HTTP 服务与基础引擎 → speech → 配置` 在线保存上游节点列表并点击拨测，0 秒热生效。
2. **网关到 `voice-desk-server` 契约映射（`deploy/platform/app/open_gateway.py`）**：
   - **健康探针**：`GET /healthz` → 返回 `200`（`ok: true`、`asr_model`、`diarization_available: true`、`diarization_backend: "nemotron3"`、`vad_backend: "firered"`）；引擎未就绪或降级返回 `503`。
   - **短语音听写 / 标准转写**：`POST /api/open/v1/speech/v1/audio/transcriptions`（或 `/speech/asr`）→ 透传至 `POST /v1/audio/transcriptions`（支持 `language`、`prompt`、`response_format=json|text|verbose_json|diarized_json`，上传上限 `256 MB`）。
   - **多人会议录音说话人分离**：`POST /api/open/v1/speech/diarize`（及 `dsh-open diarize`、`skill-audio-minutes`）→ 网关自动补齐 `diarize=true`、`response_format=diarized_json` 转发至 `POST /v1/audio/transcriptions`，返回带时间戳与 `发言人 1 / 发言人 2 / ...` 的分段 JSON。
   - **MCP 工具**：`POST /api/open/v1/speech/mcp` 的 `speech_asr` 工具同样转发至 `/v1/audio/transcriptions`。
   - **TTS 说明**：`voice-desk-server` 专注 ASR 与多人声纹分离，不提供 `/v1/audio/speech`（TTS）；如需语音合成需另接兼容 OpenAI TTS 的上游节点。

### 5.3 GPU 机离线部署与双仓后续迭代红线

- **离线整包构建与验收（在 `../voice-desk` 仓库执行）**：
  - 构建 4 模型离线整包（约 `10.6 GiB`）：`voice-desk-server/offline/build-offline.ps1 -RuntimeBaseImage voice-desk-server:runtime-e89-amd64 -Force`；
  - `--network none` 全链路实机验收：`voice-desk-server/offline/verify-offline.ps1`；
  - 目标 GPU 机（Ubuntu x86_64 + V100 32GB）部署：解压整包后执行 `./deploy.sh`（默认绑定宿主 `0.0.0.0:8020`，上线前按内网最小权限配置 `ufw` ACL 仅放行平台 `platform` 节点访问；双卡按 `docker compose --profile dual-gpu up -d` 同步拉起 `:8020` 与 `:8021`）。
- **双仓迭代解耦约定**：
  - `../voice-desk` 原生桌面端（Electron 1.0.1 叭哥说工作台）使用的 `/api/meetings`、`/ws/live`（E43 `source_roles_v1`）与本平台使用的 OpenAI 兼容层（`app/routes_openai.py`、`app/diarize.py`）严格隔离，互不破坏；
  - 后续在 `../voice-desk` 迭代模型或参数时，只需保持 `GET /healthz`（含 `ok` / `diarization_backend` / `vad_backend`）与 `POST /v1/audio/transcriptions`（`diarize=true` / `diarized_json`）契约稳定，本平台侧零代码改动即可热升级；若本平台侧扩展新表单字段（如 `num_speakers` 透传），在 `open_gateway.py` 与 `dsh-open` 同步透传并补单测即可。
