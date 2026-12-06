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
   - 承载 `guardian` 托管的业务应用后端容器池（如督办服务与审计服务等，`32200~32299` 固定段端口），剩余 `~17 GB` 内存可稳定运行 `12~18` 个微服务；可同步部署 `platform` 备节点。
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
