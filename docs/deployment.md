# 部署与集群运维（「渝电小信」正式上线定版）

支持单机一键开发起栈与 **`5 × 16C/32G (x86_64)` 五子栈跨节点生产部署**，全栈采用 **`31081+` 高端口矩阵**（内置一键自签私有根 CA + 多 SAN HTTPS 证书与独立 HTTP 引导跳转端口，零低端口冲突、零临时随机端口抢占），配套平滑逻辑备份导出/导入工具（支持 `--exclude-media`）。

> **安全红线**：严禁在任何版本库文件或脚本参数中写入真实生产服务器 IP、云平台账号或明文口令；所有现场地址与密钥仅保存在部署机本地未入库的 `deploy/.env`（权限 `0600`）。

## 一、五子栈解耦架构与全栈 `31081+` 端口分配表

平台拆分为 `deploy/stacks/` 下五个职责正交的子栈，统一由 `deploy/dshctl.sh` 编排，所有监听端口均严格落在 **`31081 ~ 32499`**（全部 `> 30000` 且 `< 32768`，避开 Linux `ip_local_port_range` `32768~60999`）：

| 流量方向 / 子栈 | 默认端口（TCP） | 对应组件与环境变量 | 生产暴露范围说明 |
| --- | --- | --- | --- |
| **对外唯一正式入口**（`04-core`） | **`31081`** | `hub`（`DSH_PUBLIC_PORT=31081`） | 负载均衡器唯一对外正式服务口（开启 WebSocket，空闲超时 `600s`），同源承载工作台、`/ops`、业务应用、`/api/open/v1/*` 与只读 `pip/npm` 源 |
| **对外灰度/备控预留口** | **`31082`** | 备控节点演练 / 灰度验证口 | 生产防火墙已批预留高端口 |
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

### 快速起栈与迁移命令（`dshctl.sh`）

```bash
cd deploy
cp .env.example .env && chmod 600 .env
# 按现场环境填写 DSH_PUBLIC_ORIGIN=http://<ELB_VIP>:31081、强密钥与管理员账号

# 单机开发一键启动全栈
./dshctl.sh up all

# 多机按节点职责分栈启动与上线前全项体检
./dshctl.sh doctor
./dshctl.sh up data && ./dshctl.sh up mirrors && ./dshctl.sh up llm && ./dshctl.sh up core
./dshctl.sh status

# 跨版本或跨节点无损数据导出、定时增量轮转备份（保留最近 7 份）与恢复
./dshctl.sh export ./backups/dsh-backup-$(date +%Y%m%d).tar.gz
./dshctl.sh backup-auto ./backups --keep 7
./dshctl.sh import ./backups/dsh-backup-20261203.tar.gz
```

### 内网全量离线部署包构建与随包应用静默上架（`build-offline.sh` / `install.sh`）

```bash
# 1. 在构建机一键封装 linux/amd64 单平台离线整包（未显式设 INSTANCE_IMAGE 时自动从 deploy/.env.example 提取 DSH_INSTANCE_IMAGE 单一事实源）
#    可选通过 EXTRA_BUNDLES_DIR 附带已打包的标准业务应用/插件一体包（.tgz），自动归入 bundles/ 并写入 SHA256SUMS.txt
EXTRA_BUNDLES_DIR=./dist-bundles bash deploy/build-offline.sh

# 2. 目标内网服务器解压并一键安装 / 平滑升级
tar -xf dsh-web-offline-3.0.0-amd64.tar
cd dsh-web-offline-3.0.0-amd64
PORT=31081 PUBLIC_ORIGIN=http://<ELB_VIP>:31081 bash install.sh
```

- **实例镜像标签同源防漂移**：`deploy/build-offline.sh`、`deploy/offline-export.sh` 与 `deploy/build-offline.ps1` 均从 `deploy/.env.example` 动态提取 `DSH_INSTANCE_IMAGE`（当前 `dsh-web-instance:0.2.2-rc.2`，支持环境变量 `INSTANCE_IMAGE` 显式覆盖并同步模板），确保 `install.sh` 阶段 `[5.4] market-sync` 与 `hub` 实例拉起零标签错位。
- **随包 `.tgz` 静默自动上架与 100% 升级幂等**：当离线包 `bundles/*.tgz` 存在扩展一体包且未设置 `SKIP_BUNDLES=1` 时，`install.sh` 在 `[6/6]` `platform /healthz` 就绪后自动校验 `SHA256SUMS.txt`，并在 `platform` 容器内调用同源发布管线完成 Verdaccio 推送、全栈托管容器（`dsh-app-*`）部署及随包数字员工合入（不放宽外部 `/api/admin/catalog` 浏览器会话鉴权边界）；重跑或平滑升级时若 `tarballSha256` 一致且后端健康则自动跳过，版本更新时完整保留已配置的人员授权范围。

---

## 二、`5 × 16C/32G (x86_64)` + `2TB` 云块盘生产集群标准落位方案

针对每台计算节点本地系统盘仅 `100 GB`、外挂一块 `2 TB` 高可靠云块存储（EVS）的生产硬件约束，采用 **「数据库块盘本地直写 + 个人资料/字库 NFSv4 共享 + Golden Profile 容器运行态落节点本地盘」** 热冷分离拓扑：

1. **节点 1（主控、存储宿主与离线源节点，`16C / 32G`）**：
   - 挂载 `2 TB` 云块盘于 `/data`，创建 `/data/{pgdata,backups,mirrors,fonts,apps,users}`；
   - `/data/pgdata` 本地块盘直写运行 `PostgreSQL 16`（承载 `platform`、`litellm` 及托管业务应用独立数据库，严禁将 PG 数据目录置于 NFS 上；支持配置定时 `pg_dump` 落入 `/data/backups`，亦可通过 `.env` 切换外部高可用数据库与 Redis 缓存）；
   - 运行 `02-mirrors`（`pypi` + `verdaccio`）、`03-llm-gateway`（`model-gateway`）与 `04-core`（`hub` + `platform` + `egress-proxy`），常驻总内存约 `12~14 GB`；
   - 通过内核 NFSv4 向内网节点 `2~5` 导出 `/data/apps`、`/data/fonts`（只读，存放企业授权正版公文字体 `.ttf/.ttc`）与 `/data/users`。
2. **节点 2（公共文档引擎与托管组件服务池，`16C / 32G`）**：
   - 运行无状态 `doc-service` **双副本**（监听 `:32110, :32111`，每副本限额 `4C / 5G`），由 `DSH_DOC_SERVICE_URLS` 自动 `least-inflight` 负载均衡；
   - 承载 `guardian` 托管的业务应用后端容器池（随标准 `.tgz` 一体包自动部署的业务后端微服务，`32200~32299` 固定段端口），剩余 `~17 GB` 内存可稳定运行 `12~18` 个微服务；可同步部署 `platform` 备节点。
3. **节点 3 ~ 节点 5（专职员工隔离容器池 `DSH_DOCKER_HOSTS`，`3 × 16C / 32G`）**：
   - 每台配置 Docker 日志轮转（`max-size: 50m, max-file: 3`），通过 NFSv4 挂载 `/data/users` 与 `/data/fonts`；
   - **秒级启动与热实例预热池**：容器内 `/opt/dsh-web/golden-profile`（预烘焙全部 6 个系统必须件与 10 个默认开启插件）及 Chromium 本地运行锁使用节点本地高速盘 OverlayFS；仅将 `/home/dsh/工作空间` 绑定至 `/data/users/<user>/workspace`、将轻量会话与设置状态绑定至 `/data/users/<user>/state`；后台自动按宿主机剩余内存维护获准入用户热实例预热池；
   - 单实例上限默认 `DSH_INSTANCE_MEM_LIMIT=4g`（实测空闲约 `430 MiB`、活跃对话峰值约 `600 MiB`，充裕支撑大型工作簿与多步并发计算），默认空闲保留 `DSH_IDLE_TIMEOUT=86400`（24 小时休眠 + 看门狗自动唤醒），集群可稳态承载 **50～65 台同时在线活跃实例、300～500 名获准入员工错峰日常流畅使用**。

### 内网一键自签 HTTPS 启用流程（解决输 `https://` 无法安全连接并开启实时麦克风）

```bash
cd deploy
# 读取 .env 中的 DSH_PUBLIC_ORIGIN 与 DSH_TRUSTED_HOSTS 一键签发 20 年私有根 CA 与含 IP/域名 SAN 的服务端证书
./tls/gen-intranet-cert.sh
# 在 deploy/.env 设置 DSH_TLS_ENABLE=1（可选设 DSH_HTTP_REDIRECT_PORT=31080 自动重定向至 HTTPS）后重启门户
./dshctl.sh up core
```
终端电脑可在门户登录页或帮助中心一键下载 `yudian-xiaoxin-root-ca.crt` 安装至「受信任的根证书颁发机构」（若现场已有信通正式证书，直接替换 `deploy/tls/server.crt` 与 `server.key` 即可）。

---

## 三、关键环境变量速查（`deploy/.env`）

| 变量 | 默认值 / 示例 | 说明 |
| --- | --- | --- |
| `DSH_PUBLIC_ORIGIN` | `http://127.0.0.1:31081` | 浏览器访问平台的完整对外 Origin（生产填 `http://<ELB_VIP或正式域名>:31081`） |
| `DSH_PUBLIC_PORT` | `31081` | 门户对外监听高端口 |
| `DSH_TRUSTED_HOSTS` | 留空自动推导 | 可选：额外授信访问 `Host` 列表（逗号分隔，兼容 IP、`:31082` 备口与正式内网域名共存） |
| `DSH_HUB_API_PORT` / `DSH_PLATFORM_PORT` / `DSH_EGRESS_PORT` / `DSH_LLM_GATEWAY_PORT` | `32101` / `32102` / `32103` / `32104` | 控制面各核心组件内网端口 |
| `DSH_PYPI_PORT` / `DSH_PYPI_ADMIN_PORT` / `DSH_VERDACCIO_PORT` | `32105` / `32106` / `32107` | 三合一离线软件源端口 |
| `DSH_DOC_SERVICE_URLS` | `http://doc-service:8090` | 公共文档转换引擎地址池（多副本逗号分隔，如 `:32110,:32111`） |
| `DSH_SPEECH_SERVICE_URLS` | 留空待接入（如 `http://<VOICE_DESK_HOST>:8020`） | 外部语音转写与声纹分离上游池（配套独立仓 `../voice-desk` `voice-desk-server`，支持多卡逗号分隔 `least-inflight` 负载均衡，亦可在 `/ops` 热配） |
| `DSH_DOCKER_HOSTS` | 留空走本机 sock | 员工容器专职 Worker 节点 Docker 地址池 |
| `DSH_WORKER_PORT_RANGE` / `DSH_APP_PORT_RANGE` | `32300-32499` / `32200-32299` | 员工容器与托管组件服务确定性宿主端口池 |
| `DSH_INSTANCE_SECCOMP` | `auto` | 实例 seccomp 策略（默认 `auto`：宿主机 Docker `< 20.10.18` 时自动附带 `seccomp=unconfined` 放行内核 Landlock 系统调用 444/445/446，避免 `errno=38` 拒启；`>= 20.10.18` 保持默认 seccomp） |
| `DSH_USER_DATA_ROOT` / `DSH_EXTRA_FONTS_DIR` | 留空走命名卷 | 生产共享目录根路径（如 `/data/users` 启用热冷分离挂载）与正版公文字库热挂载路径（如 `/data/fonts`） |
| `DSH_IDLE_TIMEOUT` | `86400` | 实例默认空闲自动休眠秒数（24 小时；`keep_alive` 用户免回收） |
| `DSH_IDP` / `DSH_ISC_MODE` | `isc` / `oauth2`（或 `cas_direct`） | 统一身份源与认证模式：`oauth2`（正式路线 A · 重庆官方 ISC_SSO OAuth2.0）\| `cas_direct`（未批 `CLIENT_ID` 过渡路线 B）\| `cas_sso`（CAS 3.0 兼容） |

---

## 四、重庆内网 ISC 统一身份两阶段零停机上线与正式路线 A（`oauth2`）接入清单

> 用途：第 4.2 节清单可**整块复制转发给统一权限平台（ISC）运维**，严格遵循国网重庆《ISC_SSO OAuth2 认证集成指导》。**在尚未批复 `CLIENT_ID` 与回调白名单前，首日可先以 `DSH_ISC_MODE=cas_direct`（过渡路线 B）即刻试运行；ISC 完成登记后仅改 `.env` 中 `DSH_ISC_MODE=oauth2` + `DSH_ISC_CLIENT_ID=<颁发值>` 即零代码切至正规单点登录。**

### 4.1 阶段一（首日免等审批过渡运行：`DSH_ISC_MODE=cas_direct`）

设 `DSH_IDP=isc`、`DSH_ISC_MODE=cas_direct`、`DSH_PLATFORM_ADMINS=<首批管理员ISC域账号>`。员工输入域账号密码经后端单次请求内存瞬时 RSA 换票验票（自动剥离 `passWord` 键，零口令留存），管理员在 `/ops → 基础管控 → 用户与权限` 一键上传导入 `.xlsx/.csv` 人员与能力授权表即可直接赋权使用（零依赖 ISC 组织树）。

### 4.2 阶段二（生产终态正式路线 A：`DSH_ISC_MODE=oauth2` 需向 ISC 申请的配置项）

申请前先确定平台**正式对外 Origin**（员工浏览器实际访问、且 ISC 要回跳的来源，写入 `.env` 的 `DSH_PUBLIC_ORIGIN`，形如 `http://<ELB_VIP或正式域名>:31081`）。下表 `<ORIGIN>` 即该值：

| # | 需 ISC 侧配置/反馈项 | 我方提供值 / 要求 | 说明 |
| --- | --- | --- | --- |
| 1 | **创建 OAuth2 应用并颁发 `client_id`** | 请新建应用并反馈 `isc_application.CLIENT_ID`（及如有 `client_secret` 一并告知，无则留空） | 我方填入 `.env` 的 `DSH_ISC_CLIENT_ID` |
| 2 | **授权登录回调地址（`redirect_uri` 白名单）** | `<ORIGIN>/hub/oauth_callback` | ISC 认证通过后回跳目标（如支持前缀匹配可同时登记 `<ORIGIN>/`）；授权与换票均严格传递此完全一致 URL |
| 3 | **单点注销回跳地址（`/isc_sso/logout`）** | `<ORIGIN>/hub/login` | 退出登录时跳转 `{ISC_PUBLIC}/isc_sso/logout?iscUserId=<用户ID>&redirect_uri=<urlencode(ORIGIN/hub/login)>`（外网 `sgid-sso` 则走 `?service=`） |
| 4 | **确认正式 ISC OAuth2 服务地址与端口** | 如 `http://cas.cq.sgcc.com.cn` | 确认浏览器访问地址（`DSH_ISC_PUBLIC_BASE`）与后端服务器直连地址（`DSH_ISC_BASE`）是否一致 |
| 5 | **确认返回形态与字段权限** | 确认 `response_type=token` 回调形式（`#access_token` 隐式或 `?ticket` 经 `accessToken` 换票），并确保 `profile` 返回 `iscAdCode` / `iscUserId` / `name` / `baseOrgId` | 平台底座已同时原生兼容隐式 `#access_token` 与 query `?ticket`（含 `accessToken` 返回 302 片段 / JSON / 表单文本三种形态） |
| 6 | **组织人员 WSDL 同步适配器接收地址**（可选） | `<ORIGIN>/services/platform/api/idp/isc/soap` | 接收 ISC 16 类增量推送报文（未开通前走 `/ops` 花名册导入或门户通讯录同步） |

### 4.3 拿到 `client_id` 后的现场自检与零代码切换

```bash
# 探测 ISC OAuth2 authorize 是否已放行该 client_id 与 redirect_uri（HTTP 200/302 登录页为正常）
python tools/isc_probe.py oauth2 \
  --isc-base http://cas.cq.sgcc.com.cn \
  --client-id <ISC颁发的CLIENT_ID> \
  --callback <ORIGIN>/hub/oauth_callback
```

确认通过后，更新 `deploy/.env`（`DSH_ISC_MODE=oauth2`、`DSH_ISC_CLIENT_ID=<ISC颁发的CLIENT_ID>`、`DSH_ISC_OAUTH_RESPONSE_TYPE=token`、`DSH_ISC_OAUTH_TOKEN_METHOD=auto`、`DSH_ISC_JIT_PROVISION=1`）并执行 `./dshctl.sh up core` 即可切换生效。（若部分历史局点仍按 CAS 3.0 `service` 白名单接入，底座同步保留 `DSH_ISC_MODE=cas_sso` + `/hub/cas_callback` 兼容模式，详见 [ADR 0007](adr/0007-isc-cas-real-integration.md)。）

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
   - 或直接在 `/services/platform/ops → 运营管控 → 工具箱与组件服务 → speech` 在线保存上游节点列表并点击拨测，0 秒热生效。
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
