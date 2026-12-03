# 部署与集群运维（dsh-web-intranet V3 生产定版）

支持单机一键开发起栈与 **`5 × 16C/32G (x86_64)` 五子栈跨节点生产部署**，全栈采用 **`31081+` 高端口矩阵**（零低端口冲突、零临时随机端口抢占），配套平滑逻辑备份导出/导入工具。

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

# 多机按节点职责分栈启动
./dshctl.sh up data && ./dshctl.sh up mirrors && ./dshctl.sh up llm && ./dshctl.sh up core
./dshctl.sh status

# 跨版本或跨节点无损数据导出与恢复
./dshctl.sh export ./backups/dsh-backup-$(date +%Y%m%d).tar.gz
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
   - 承载 `guardian` 托管的业务应用后端容器池（如督办服务等，`32200~32299` 固定段端口），剩余 `~17 GB` 内存可稳定运行 `12~18` 个微服务；可同步部署 `platform` 备节点。
3. **节点 3 ~ 节点 5（专职员工隔离容器池 `DSH_DOCKER_HOSTS`，`3 × 16C / 32G`）**：
   - 每台配置 Docker 日志轮转（`max-size: 50m, max-file: 3`），通过 NFSv4 挂载 `/data/users` 与 `/data/fonts`；
   - **秒级启动与防锁死挂载**：容器内 `/opt/dsh-web/golden-profile`（预烘焙全部 6 个系统必须件与 9 个默认开启插件）及 Chromium 本地运行锁使用节点本地高速盘 OverlayFS；仅将 `/home/dsh/工作空间` 绑定至 `/data/users/<user>/workspace`、将轻量会话与设置状态绑定至 `/data/users/<user>/dsh-state`；
   - 单实例上限 `DSH_INSTANCE_MEM_LIMIT=3g`（平时活跃 RSS 约 `0.8~1.2 GB`），生产建议设 `DSH_IDLE_TIMEOUT=7200`（2 小时休眠 + 看门狗自动唤醒），3 台专职 Worker 可稳定支撑 **55～65 名同时在线实例、300～600 名准入员工错峰日常使用**。

---

## 三、关键环境变量速查（`deploy/.env`）

| 变量 | 默认值 / 示例 | 说明 |
| --- | --- | --- |
| `DSH_PUBLIC_ORIGIN` | `http://127.0.0.1:31081` | 浏览器访问平台的完整对外 Origin（生产填 `http://<ELB_VIP>:31081`） |
| `DSH_PUBLIC_PORT` | `31081` | 门户对外监听高端口 |
| `DSH_TRUSTED_HOSTS` | 留空自动推导 | 可选：额外授信访问 `Host` 列表（逗号分隔，兼容 IP、`:31082` 备口与正式内网域名共存） |
| `DSH_HUB_API_PORT` / `DSH_PLATFORM_PORT` / `DSH_EGRESS_PORT` / `DSH_LLM_GATEWAY_PORT` | `32101` / `32102` / `32103` / `32104` | 控制面各核心组件内网端口 |
| `DSH_PYPI_PORT` / `DSH_PYPI_ADMIN_PORT` / `DSH_VERDACCIO_PORT` | `32105` / `32106` / `32107` | 三合一离线软件源端口 |
| `DSH_DOC_SERVICE_URLS` | `http://doc-service:8090` | 公共文档转换引擎地址池（多副本逗号分隔，如 `:32110,:32111`） |
| `DSH_DOCKER_HOSTS` | 留空走本机 sock | 员工容器专职 Worker 节点 Docker 地址池 |
| `DSH_WORKER_PORT_RANGE` / `DSH_APP_PORT_RANGE` | `32300-32499` / `32200-32299` | 员工容器与托管组件服务确定性宿主端口池 |
| `DSH_USER_DATA_ROOT` / `DSH_EXTRA_FONTS_DIR` | 留空走命名卷 | 生产共享目录根路径（如 `/data/users` 启用热冷分离挂载）与正版公文字库热挂载路径（如 `/data/fonts`） |
| `DSH_IDLE_TIMEOUT` | `7200` | 实例默认空闲自动休眠秒数（2 小时；`keep_alive` 用户免回收） |
| `DSH_IDP` / `DSH_ISC_MODE` | `isc` / `cas_direct` | 统一身份源与 CAS 模式（首日 `cas_direct` 免白名单上线，白名单批复后切 `cas_sso`） |

---

## 四、重庆内网 ISC CAS 3.0 两阶段零停机上线与白名单登记清单

1. **阶段一（首日免等审批即刻投用）**：设 `DSH_IDP=isc`、`DSH_ISC_MODE=cas_direct`、`DSH_PLATFORM_ADMINS=<首批管理员ISC域账号>`。员工输真实域账号密码经后端内存瞬时 RSA 换票验票（自动剥离 `passWord` 键，零口令留存），跨单位未收录 `baseOrgId` 自动建兜底组织，管理员在 `/ops → 基础管控` 一键上传导入 `.xlsx/.csv` 组织花名册并配置准入部门。
2. **阶段二（终态 302 免密单点 + WSDL 增量同步）**：填报《信息系统接入统一权限平台申请单》，向 ISC 运维登记以下地址后将 `DSH_ISC_MODE` 改为 `cas_sso`：
   - **登录回跳 `service` 白名单**：`http://<ELB_VIP>:31081/hub/cas_callback`（若有正式域名同步追加 `http(s)://<正式域名>/hub/cas_callback`，建议按根前缀 `<ORIGIN>/` 放行以同时覆盖 `/isc_sso/logout?service=<ORIGIN>/hub/login` 单点登出回跳）；
   - **组织人员 WSDL 同步适配器接收地址**（可选）：`http://<ELB_VIP>:31081/services/platform/api/idp/isc/soap`；
   - 现场白名单生效自检：`python tools/isc_probe.py whitelist --isc-base http://cas.cq.sgcc.com.cn --callback http://<ELB_VIP>:31081/hub/cas_callback`。
