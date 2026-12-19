# 部署与跨节点集群运维（「渝电小信」生产上线定版）

本手册直接面向 **`5 × 16C/32G (x86_64) + 2 TB 云块盘` 生产跨节点五子栈集群部署**，不采用单机合跑方案。整套平台拆分为职责清晰、物理隔离的五大节点角色与五层子栈（`01-data ~ 05-worker`），并按 **「第 1 阶段：跨节点基础部署 + 重庆 ISC 统一身份上线闭环 → 第 2 阶段：配套扩展服务按需 部署清单与业务能力接入」** 分步落地。全栈统一采用 **`31081 ~ 32499` 高端口矩阵**（避开 Linux 系统临时端口段 `32768~60999` 与低位特权端口）。

> **配套正式 Word 版交付件**：同目录 [渝电小信-部署升级与跨节点运维手册.docx](渝电小信-部署升级与跨节点运维手册.docx)（由 [build_deployment_manual.py](../tools/build_deployment_manual.py) 同源自动生成，运行该脚本可同步整理一站式 `dist/渝电小信-部署与全套手册包/` 交付文件夹）。
> **同系列分角色手册**：普通员工使用请阅 [user-manual.md](user-manual.md)；运营管理员治理请阅 [admin-manual.md](admin-manual.md)；业务场景开发与迁入请阅 [scenario-onboarding.md](scenario-onboarding.md)。
> **安全红线**：严禁在任何版本库文件、脚本参数或文档中写入真实生产服务器 IP、云平台账号或明文口令；所有现场地址与密钥仅保存在部署机本地未入库的 `deploy/.env`（权限 `0600`）。

---

## 一、跨节点基础部署方案（最小必配闭环：让员工登得进、能对话、能在线编文档）

完成本节 5 步即可正式开放给 **300～500 名授权员工（支持 50～65 并发热实例容器）** 稳定使用：**统一身份登录、办公助手对话、个人多级层级资料库（含 7 天回收站）、Univer（`.docx`/`.xlsx`/`.csv`）默认直编、`.pdf`/`.pptx`/`.ofd`/旧 Office 高清版式预览、17 款内置插件、1 款受控浏览器连接器与 7 项通用技能** 全部开箱即用。

### 1.1 部署前准备清单与 5 节点职责拓扑

```mermaid
flowchart LR
    ELB["企业内网 ELB / 浏览器<br/>唯一正式入口 :31081 (HTTPS/WSS)"] --> N1
    N1["节点 1（16C/32G + 2TB 云块盘 /data）<br/>01-data PG16 本地块盘 / 02-mirrors / 03-llm-gateway / 04-core<br/>全栈托管应用 dsh-app-* (32200~32299) + NFSv4 导出"]
    N1 -->|"文档转换池 :32110,:32111"| N2["节点 2（16C/32G）<br/>doc-service 双副本池<br/>可选轻量 CPU 辅助服务（Jev / RapidOCR）"]
    N1 -->|"Docker TCP :32376 调度 · /user/&lt;u&gt; :32300~32499 反代"| W["节点 3 ~ 节点 5（3 × 16C/32G · Landlock）<br/>05-worker 员工隔离容器池 (dsh-web-*)<br/>本地 SSD 跑代码依赖 · NFSv4 漫游个人工作空间"]
    N1 -->|"大模型推理 API"| LLM["内网大模型推理节点<br/>(vLLM / SGLang / MindIE / 重庆 AI 平台)"]
    N2 -.->|"只读挂载 /data/fonts"| N1
    W -.->|"读写 /data/users · 只读 /data/fonts"| N1
```

| 节点 / 资源角色 | 硬件与系统基线 | 承载组件与磁盘落位 | 必须准备的前置条件 |
| --- | --- | --- | --- |
| **节点 1（主控 + 存储 + 网关 + 托管应用宿主）** | `16C / 32G (x86_64)` + `100 GB` 系统盘 + **`2 TB` 云块盘（EVS）挂载 `/data`** | `01-data`（PostgreSQL 16 直写 `/data/pgdata`，**严禁放 NFS**）、`02-mirrors`（PyPI + Verdaccio）、`03-llm-gateway`（LiteLLM）、`04-core`（Hub / Platform / Egress Proxy / 内网 `univer-collab :8095` 及 `univer-collab-data`、`dsh-shared-library` 持久卷）、`guardian` 托管业务应用容器池 `dsh-app-*`（`:32200~32299`）；并做 NFSv4 Server 导出 `/data/users` 与 `/data/fonts` | 确认 ELB/VIP 放行对外 **`:31081`**（开启 WebSocket，空闲超时 `>= 600s`；`:31082` 留作灰度备口），内网网卡放行节点 2~5 互通 |
| **节点 2（无状态公共文档引擎与轻量辅助节点）** | `16C / 32G (x86_64)` + `100 GB` 系统盘 | 无状态 `doc-service` **双副本池**（监听 `:32110`、`:32111`，每副本 `4C / 5G` 承接 LibreOffice / OFD / PDF / RAR 处理）；其余约 `8C / 20G` 可按需承接 CPU 级 TypeSafe Jev 或 `RapidOCR` | 安装 NFS 客户端，只读挂载节点 1 的 `/data/fonts` |
| **节点 3 ~ 节点 5（专职员工隔离容器池 `05-worker`）** | **`3 × 16C / 32G (x86_64)`**，内核 **Linux 5.13+** 且启用 **Landlock LSM** | 每台运行员工隔离容器 `dsh-web-<username>`（`4 GiB` 限额、`24h` 空闲回收 + 热实例预热池）；本地系统盘保持黄金镜像运行态，`/home/dsh/工作空间` 与轻量状态漫游至 NFSv4 | 安装 NFS 客户端挂载 `/data/users` 与 `/data/fonts`；Docker Daemon 在内网 IP 监听 **`:32376`**（主机防火墙**仅放行 `<NODE1_IP>`**） |
| **至少 1 套内网大模型推理接口** | 已有独立 GPU 服务器或内网 AI 平台 | 提供 OpenAI Chat Completions 或 Anthropic Messages 兼容接口（推荐分别准备「极速」轻量模型与「思考/多模态」主力模型） | 获取完整推理接口地址（如 `http://<LLM_IP>:8000/v1/chat/completions`）及调用密钥（如向重庆内网人工智能平台 `http://25.64.72.153:19000/lmp-cloud-ias-server/api/llm/chat/completions/V2` 申请） |
| **首批管理员与人员表** | 域账号清单 / 花名册 `.xlsx` | `DSH_PLATFORM_ADMINS` 指定 `1～2` 名首批管理员域账号；其余员工上线后由管理员通过 Excel 一表导入授权 | 不强依赖 ISC 组织树，可随时增减人员准入开关 |

> **49 款公文字库已随包内置**：`deploy/fonts/` 目录与离线交付包已内置全套 **49 款真实国网公文与常用办公字库**（含方正超粗黑、方正小标宋、仿宋_GB2312、方正黑体/楷体、微软雅黑等），部署期导出至 `/data/fonts` 后自动以只读方式挂载至文档服务与各 Worker 容器 `/opt/dsh-fonts:ro`，**现场无需再手工搜集字体**。

### 1.2 全栈 `31081 ~ 32499` 高端口分配与跨节点防火墙矩阵

| 源节点 | 目标节点 | 目的 TCP 端口 | 对应组件与环境变量 | 防火墙放行要求 |
| --- | --- | --- | --- | --- |
| 办公终端 / ELB | **节点 1** | **`31081`**（主） / `31082`（备） | `hub` 对外 HTTPS 唯一门户（`DSH_PUBLIC_PORT=31081`） | 仅向内网办公网段 / ELB 放行，开启 WSS（超时 `>= 600s`）；可选设 `DSH_HTTP_REDIRECT_PORT=31080` 做 HTTP→HTTPS 跳转 |
| **节点 1**（`platform`） | **节点 2** | **`32110, 32111`** | `doc-service` 双副本池（`DSH_DOC_SERVICE_URLS`） | 仅允许 `<NODE1_IP>` 访问 |
| **节点 1**（`hub` / `guardian`） | **节点 3~5** | **`32376`** | Worker Docker Engine TCP 调度口（`DSH_DOCKER_HOSTS`） | **强制白名单**：仅允许 `<NODE1_IP>` 访问 |
| **节点 1**（`hub` 反向代理） | **节点 3~5** | **`32300 ~ 32499`** | 员工实例宿主确定性端口池（`DSH_WORKER_PORT_RANGE=32300-32499`） | 仅允许 `<NODE1_IP>` 访问 |
| **节点 3~5**（`dsh-web-*` 容器） | **节点 1** | **`32101 ~ 32105, 32107`** | `hub-api(32101)`、`platform(32102)`、`egress-proxy(32103)`、`model-gateway(32104)`、`pypi(32105)`、`verdaccio(32107)` | 仅向 `<NODE3_IP>..<NODE5_IP>` 放行 |
| **节点 2~5**（NFS 客户端） | **节点 1** | **`2049`** | NFSv4 共享挂载 `/data/users`（仅节点 3~5）与 `/data/fonts`（节点 2~5 只读） | 仅向 `<NODE2_IP>..<NODE5_IP>` 放行 |
| **节点 1** 宿主机内部 | 本机回环 | **`32106, 32108, 32200~32299`** | PyPI 管理口 `32106`、PG16 主库 `32108`、托管业务应用 `dsh-app-*` `32200~32299` | 仅绑定 `127.0.0.1`（托管组件经同主机 `dsh-web-internal` 网段反代，不出公网） |

### 1.3 跨节点生产部署完整分步命令

> 以下假定 5 台机器内网 IP 分别为 `<NODE1_IP>` ～ `<NODE5_IP>`（实操时替换为现场真实内网 IP）。

#### 第 1 步：在联网构建机按节点用途分包构建，并精准分发至对应服务器

不再需要向每台服务器重复传输全量 10 个镜像（免除节点 2 与节点 3~5 系统盘冗余占用及堡垒机重复拷贝）。在联网构建机执行 `ROLE=split` 即可一次构建镜像、同时产出按职责裁剪的三套底座包（后续日常迭代也可单打某一用途包）：

| 包用途 (`ROLE`) | 产物文件名 | 投放目标 | 内含镜像与脚本 |
| --- | --- | --- | --- |
| **主控与网关包（`control`）** | `dsh-web-offline-control-1.0.0-amd64.tar` | **仅传节点 1** | 9 个镜像（PG16、Verdaccio、PyPI、LiteLLM、Hub、Platform、Egress、Mock-ISC、工作台镜像用于 `market-sync` 种子同步；不含本地 `doc-service`）+ `deploy/`（49 字库、TLS 签发、`dshctl.sh`）+ `bundles/*.tgz` + `install.sh` |
| **公共文档引擎包（`doc`）** | `dsh-web-offline-doc-1.0.0-amd64.tar` | **仅传节点 2** | **仅 1 个镜像**（`dsh-web-doc-service:local`）+ 双副本 `docker-compose.yml` + `.env.example` + 一键 `install.sh` |
| **隔离容器计算包（`worker`）** | `dsh-web-offline-worker-1.0.0-amd64.tar` | **仅传节点 3 ~ 5** | **仅 1 个镜像**（`dsh-web-instance:0.3.0-rc.4`）+ 一键 `install.sh`（核验 Landlock、建双隔离网、配 `:32376` 与防火墙白名单） |
| **控制面轻量热更包（`core`，日常选配）** | `dsh-web-offline-core-1.0.0-amd64.tar` | **仅传节点 1** | **仅 3 个轻量镜像**（`hub` + `platform` + `egress-proxy`，约 180 MB 堡垒机秒传）+ `deploy/` + `bundles/*.tgz` |
| **GPU 语音引擎包（独立仓按需）** | `voice-desk-server-offline-amd64-*.tar.gz` | **独立 GPU 语音机** | 由同级独立仓 `../voice-desk` 构建（含 `Qwen3-ASR-1.7B` + `Nemotron-3` 声纹分离 + `deploy.sh`），详见第五节 |

```bash
# 1. Linux / macOS 构建机：一键产出 control + doc + worker 三套分角色离线包（从 deploy/.env.example 同源读取 DSH_INSTANCE_IMAGE）
#    若需随主控包附带独立业务应用 .tgz（如督办、审计），可设 EXTRA_BUNDLES_DIR=./dist-bundles 自动封装进 control 包的 bundles/
EXTRA_BUNDLES_DIR=./dist-bundles ROLE=split bash deploy/build-offline.sh
#    Windows PowerShell 构建机等价命令：
#    pwsh -File deploy/build-offline.ps1 -Role split -ExtraBundlesDir ./dist-bundles
#
#    日常增量单打某类包：ROLE=core / ROLE=doc / ROLE=worker / ROLE=control（默认不传 ROLE 为单机 10 镜像全量包 ROLE=all）

# 2. 按上表将对应角色包分别拷入目标服务器解压（各节点仅拷自身所需的 1 个包）：
#    节点 1：tar -xf dsh-web-offline-control-1.0.0-amd64.tar && cd dsh-web-offline-control-1.0.0-amd64
#    节点 2：tar -xf dsh-web-offline-doc-1.0.0-amd64.tar     && cd dsh-web-offline-doc-1.0.0-amd64
#    节点 3~5：tar -xf dsh-web-offline-worker-1.0.0-amd64.tar && cd dsh-web-offline-worker-1.0.0-amd64
```

#### 第 2 步：部署节点 1（初始化 `2TB` 块盘、NFSv4 导出、导入 `control` 包与预备密钥）

```bash
# 1. 创建块盘目录结构、将节点 1 Docker 数据目录迁至 2TB 块盘（防 100GB 系统盘写满）并初始化 49 款内置公文字库
sudo mkdir -p /data/{docker,pgdata,backups,users,fonts} /etc/docker
sudo chmod 755 /data /data/users /data/fonts
cat <<'EOF' | sudo tee /etc/docker/daemon.json
{
  "data-root": "/data/docker",
  "log-driver": "json-file",
  "log-opts": { "max-size": "50m", "max-file": "3" }
}
EOF
sudo systemctl daemon-reload && sudo systemctl restart docker

cd /path/to/dsh-web-offline-control-1.0.0-amd64
sudo cp -a ./deploy/fonts/. /data/fonts/

# 2. 配置 NFSv4 导出（/etc/exports），仅向节点 2~5 授权
cat <<'EOF' | sudo tee -a /etc/exports
/data/users <NODE3_IP>(rw,sync,no_subtree_check,no_root_squash) <NODE4_IP>(rw,sync,no_subtree_check,no_root_squash) <NODE5_IP>(rw,sync,no_subtree_check,no_root_squash)
/data/fonts <NODE2_IP>(ro,sync,no_subtree_check,no_root_squash) <NODE3_IP>(ro,sync,no_subtree_check,no_root_squash) <NODE4_IP>(ro,sync,no_subtree_check,no_root_squash) <NODE5_IP>(ro,sync,no_subtree_check,no_root_squash)
EOF
sudo exportfs -ra

# 3. 一键校验并导入 control 包 9 个离线镜像、创建网络，同时自动生成 deploy/.env 全套随机强密钥
#    （执行完毕会直接打印 DSH_PLATFORM_API_TOKEN，复制该值供第 3 步节点 2 使用）
PREPARE_ONLY=1 bash install.sh
```

在节点 1 `deploy/.env` 中写入/修改以下跨节点关键参数（保留其他安全密钥为随机强口令）：

```dotenv
# 对外门户与管理员（以 HTTPS 为准，开启语音麦克风必开 HTTPS）
DSH_PUBLIC_ORIGIN=https://<ELB_VIP或正式域名>:31081
DSH_PUBLIC_PORT=31081
DSH_TLS_ENABLE=1
DSH_PLATFORM_ADMINS=<管理员ISC账号1>,<管理员ISC账号2>

# 节点 1 块盘与共享根目录（数据库严格直跑块盘，禁放 NFS）
DSH_PG_DATA_DIR=/data/pgdata
DSH_USER_DATA_ROOT=/data/users
DSH_EXTRA_FONTS_DIR=/data/fonts

# 节点 1 向内网计算节点开放的内部服务绑定（绑 NODE1 内网 IP）
DSH_HUB_API_BIND=<NODE1_IP>
DSH_PLATFORM_BIND=<NODE1_IP>
DSH_EGRESS_BIND=<NODE1_IP>
DSH_LLM_GATEWAY_BIND=<NODE1_IP>
DSH_PYPI_BIND=<NODE1_IP>
DSH_VERDACCIO_BIND=<NODE1_IP>

# 节点 2 无状态公共文档服务双副本池（若某节点需变更可直接增删逗号分隔地址）
DSH_DOC_SERVICE_URLS=http://<NODE2_IP>:32110,http://<NODE2_IP>:32111

# 节点 3~5 专职 Worker 节点池及跨机回连地址（零配置 Overlay，直接通过宿主机端口回连）
DSH_DOCKER_HOSTS=tcp://<NODE3_IP>:32376,tcp://<NODE4_IP>:32376,tcp://<NODE5_IP>:32376
DSH_APP_PORT_RANGE=32200-32299
DSH_WORKER_PORT_RANGE=32300-32499
DSH_INSTANCE_HUB_API_URL=http://<NODE1_IP>:32101
DSH_INSTANCE_PLATFORM_URL=http://<NODE1_IP>:32102
DSH_INSTANCE_EGRESS_PROXY_URL=http://<NODE1_IP>:32103
# 实例大模型请求默认经本机回环 -> DSH_INSTANCE_PLATFORM_URL 统一路由（无需直连 :32104，兼容非标准完整路径模型与前置路由）
DSH_INSTANCE_PYPI_URL=http://<NODE1_IP>:32105
DSH_INSTANCE_NPM_REGISTRY=http://<NODE1_IP>:32107
```

然后按顺序在节点 1 启动数据、软件源、插件同步与大模型网关（先暂不启动 `core`，等节点 2～5 就绪）：

```bash
cd /path/to/dsh-web-offline-control-1.0.0-amd64/deploy
./dshctl.sh up data --no-build && ./dshctl.sh up mirrors --no-build && ./dshctl.sh up worker --no-build && ./dshctl.sh up llm --no-build
```

#### 第 3 步：部署节点 2（使用 `doc` 专属包只读挂载字库并一键启动双副本 `doc-service` 池）

```bash
# 1. 在节点 2 挂载节点 1 导出的只读字库目录并写入开机挂载
sudo mkdir -p /data/fonts
sudo mount -t nfs4 -o ro <NODE1_IP>:/data/fonts /data/fonts
echo "<NODE1_IP>:/data/fonts /data/fonts nfs4 ro,_netdev 0 0" | sudo tee -a /etc/fstab

# 2. 进入节点 2 的 doc 专属包目录（仅含 1 个 dsh-web-doc-service 镜像），一键导入镜像、启动 :32110/:32111 双副本、写入防火墙白名单并完成探活
cd /path/to/dsh-web-offline-doc-1.0.0-amd64
sudo DOC_TOKEN="<与节点1 deploy/.env 中 DSH_PLATFORM_API_TOKEN 相同>" \
  BIND_IP=<NODE2_IP> CONTROL_IP=<NODE1_IP> APPLY_FIREWALL=1 bash install.sh
```

> 节点 2 宿主机仅放行 `<NODE1_IP>` 访问 `:32110` 与 `:32111`；剩余 `~8C / 20G` 资源可在进阶阶段部署 TypeSafe Jev 或 CPU 版 `RapidOCR`。

#### 第 4 步：部署节点 3 ~ 节点 5（使用 `worker` 专属包挂载共享目录并一键就绪）

在节点 3、节点 4、节点 5 **每台 Worker 机器** 上依次执行：

```bash
# 1. 挂载节点 1 NFSv4（仅工作空间与轻量持久化状态走 NFS；节点本地 SSD 跑 Golden Profile 与依赖层）
sudo mkdir -p /data/users /data/fonts
sudo mount -t nfs4 -o rw,nfsvers=4.1 <NODE1_IP>:/data/users /data/users
sudo mount -t nfs4 -o ro,nfsvers=4.1 <NODE1_IP>:/data/fonts /data/fonts
cat <<'EOF' | sudo tee -a /etc/fstab
<NODE1_IP>:/data/users /data/users nfs4 rw,nfsvers=4.1,_netdev 0 0
<NODE1_IP>:/data/fonts /data/fonts nfs4 ro,nfsvers=4.1,_netdev 0 0
EOF

# 2. 进入 worker 专属包目录（仅含 1 个工作台实例镜像），一键核验 Landlock ABI、配置日志轮转与内网 :32376 受控监听（拒绝 0.0.0.0）、
#    导入实例镜像、创建 dsh-web-internal / dsh-web-egress 双隔离网络，并按 firewalld（麒麟/EulerOS）或 ufw 自动写入仅放行节点 1 的强白名单
cd /path/to/dsh-web-offline-worker-1.0.0-amd64
sudo STRICT_LANDLOCK=1 CONFIGURE_DAEMON=1 APPLY_FIREWALL=1 \
  NODE_IP=<本节点内网IP> CONTROL_IP=<NODE1_IP> bash install.sh
```

> 在节点 1 上用 `docker -H tcp://<NODE3_IP>:32376 info >/dev/null`（依次对节点 3~5 验证），确认调度连通且无延迟告警。

#### 第 5 步：回到节点 1 签发 HTTPS 证书、拉起 `04-core`（含随包扩展自动上架）、接入大模型并验收

```bash
cd /path/to/dsh-web-offline-control-1.0.0-amd64

# 1. 生成 20 年私有根 CA 与多 SAN 服务端证书（若使用信通正式证书则直接拷入 deploy/tls/server.crt 与 server.key）
./deploy/tls/gen-intranet-cert.sh

# 2. 一键完成核心控制面拉起、/healthz 探活与 bundles/*.tgz 随包扩展幂等上架（control 包已自动跳过本地 doc-service，节省节点 1 内存）
SKIP_LOAD=1 bash install.sh
cd deploy && ./dshctl.sh doctor && ./dshctl.sh status
```

1. 终端电脑可从平台登录页下载 `yudian-xiaoxin-root-ca.crt` 安装到「受信任的根证书颁发机构」。
2. 管理员访问 `<DSH_PUBLIC_ORIGIN>/services/platform/ops`：
   - 进入 **「服务与模型 → 大模型服务 → + 接入大模型」**：按「展示名称、真实 `model` ID、协议（`OpenAI Chat Completions` / `Anthropic Messages`）、鉴权头、1~N 个全量接口地址」填写，点击 **「保存前拨测」** 验证真实 `max_tokens=1` 通过后保存；
   - 进入 **「路由与编排 → 逻辑档位与前置路由」**：确认 `极速 (dsh-fast)` 与 `思考 (dsh-default)` 均已绑定可用模型节点；
   - 试登录一名获权员工账号，观察在节点 3～5 任意一台自动拉起 `dsh-web-<账号>`，发送对话、在资料库打开 `.docx`（Univer 直编）与 `.ofd/.pdf`（经节点 2 `doc-service` 渲染页卡）均秒级正常响应即基础闭环验收通过。

---

## 二、重庆内网 ISC 统一身份两阶段接入方案

> 实测确认：重庆内网 `http://cas.cq.sgcc.com.cn/isc_sso` 实际部署为 **Apereo CAS 3.0**（`fm1` 登录表单 + RSA 上行加密 + 逐条前缀 `service` 白名单，且 `<cas:user>` 返回含 `passWord` 的 URL 编码 JSON 须第一时间脱敏），同时集团信通规范支持申请 OAuth2 `CLIENT_ID`。两套通道代码均已在底座就绪。

### 2.1 阶段一：进场首日免等审批直接投产（`DSH_ISC_MODE=cas_direct`）

在尚未拿到 ISC 正式 OAuth2 `CLIENT_ID` 或回调白名单前，首日可在节点 1 `deploy/.env` 启用免审批过渡通道：

```dotenv
DSH_IDP=isc
DSH_ISC_MODE=cas_direct
DSH_ISC_BASE=http://cas.cq.sgcc.com.cn
DSH_ISC_PUBLIC_BASE=http://cas.cq.sgcc.com.cn
DSH_ISC_VERIFY_SERVICE=<内网已注册白名单回调URL，例如 http://tbbb.cq.sgcc.com.cn:80/report_main>
DSH_PLATFORM_ADMINS=<首批管理员ISC域账号，逗号分隔>
```

在节点 1 执行 `./dshctl.sh up core` 生效。员工在登录页输入域账号口令后，后端单次内存瞬时 RSA 换票验票（零口令落盘、自动剥离 `passWord` 字段、遇 `L-100514~100517` 风控码直接熔断不重试）；管理员进入 `/ops → 人员与权限`，一键导入 `.xlsx/.csv` 人员花名册与能力授权表即可赋权使用。

### 2.2 阶段二：正式生产单点登录 `oauth2`（向 ISC 运维申请的 6 项清单）

确定平台对外 `<ORIGIN>`（即 `DSH_PUBLIC_ORIGIN`，如 `https://<正式域名或ELB_VIP>:31081`）后，下表可直接复制转发给重庆 ISC 运维申请：

| # | 需 ISC 侧配置 / 反馈项 | 我方提供值 / 要求 | 说明 |
| --- | --- | --- | --- |
| 1 | **创建 OAuth2 应用并颁发 `client_id`** | 请新建应用并反馈 `isc_application.CLIENT_ID`（如有 `client_secret` 一并告知，无则留空） | 我方填入节点 1 `.env` 的 `DSH_ISC_CLIENT_ID` |
| 2 | **授权登录回调地址（`redirect_uri` 白名单）** | `<ORIGIN>/hub/oauth_callback` | ISC 认证通过后回跳目标；授权与换票均严格传递此完全一致 URL |
| 3 | **单点注销回跳地址（`/isc_sso/logout`）** | `<ORIGIN>/hub/login` | 退出登录时跳转 `{ISC_PUBLIC}/isc_sso/logout?iscUserId=<用户ID>&redirect_uri=<urlencode(ORIGIN/hub/login)>` |
| 4 | **确认正式 ISC 服务地址与端口** | 如 `http://cas.cq.sgcc.com.cn` | 确认浏览器访问地址（`DSH_ISC_PUBLIC_BASE`）与节点 1 后端直连地址（`DSH_ISC_BASE`） |
| 5 | **确认返回形态与字段权限** | 确认 `response_type=token` 回调形式（`#access_token` 隐式或 `?ticket` 换票），并确保 `profile` 返回 `iscAdCode` / `iscUserId` / `name` / `baseOrgId` | 平台底座原生兼容隐式 `#access_token` 与 query `?ticket` 三种回包 |
| 6 | **组织人员 WSDL 同步接收地址**（可选） | `<ORIGIN>/services/platform/api/idp/isc/soap` | 接收 ISC 增量推送报文（未开通前走 `/ops → 人员与权限` Excel 导入） |

### 2.3 阶段三：拿到 `client_id` 后的现场自检与零代码切换

```bash
# 在节点 1 执行：探测 ISC OAuth2 authorize 是否已放行 client_id 与 redirect_uri（返回 200/302 登录页为正常）
python3 tools/isc_probe.py oauth2 \
  --isc-base http://cas.cq.sgcc.com.cn \
  --client-id <ISC颁发的CLIENT_ID> \
  --callback <ORIGIN>/hub/oauth_callback
```

确认通过后，修改节点 1 `deploy/.env`：

```dotenv
DSH_ISC_MODE=oauth2
DSH_ISC_CLIENT_ID=<ISC颁发的CLIENT_ID>
DSH_ISC_OAUTH_RESPONSE_TYPE=token
DSH_ISC_OAUTH_TOKEN_METHOD=auto
DSH_ISC_JIT_PROVISION=1
```

在节点 1 执行 `./dshctl.sh up core` 即零代码切换至正式 OAuth2.0 单点登录。（若部分局点按 CAS 3.0 `<ORIGIN>/hub/cas_callback` 前缀白名单接入，改设 `DSH_ISC_MODE=cas_sso` 即可，协议详情见 [ADR 0007](adr/0007-isc-cas-real-integration.md)。）

---

## 三、配套服务部署清单与后续能力接入全指南

基础集群部署完成后，所有进阶算力服务、业务系统接口、标准 `Skill`、标准 `MCP` 与独立 `.tgz` 业务应用均支持 **按需独立部署、零改码热挂载**；不启用的项目 **零额外硬件占用、零运行时报错**。

### 3.1 配套服务部署与接入核对总清单

| 编号与功能域 | 必选 / 按需 | 推荐部署节点与硬件 | 推荐服务 / 开源选型 | 默认监听与探针 | 在 DSH 平台哪里接入与双向联动 |
| --- | --- | --- | --- | --- | --- |
| **底座必配｜大模型推理服务** | **必选** | 独立 GPU 机 / 重庆 AI 平台 | `vLLM` / `SGLang` / `MindIE`（兼容 OpenAI 或 Anthropic） | `:8000` `/v1/chat/completions` | `/ops → 服务与模型 → 大模型服务 → + 接入大模型`；再去 `路由与编排` 绑定 `极速 / 思考` |
| **进阶 A｜扫描件/票据 OCR (`vision`)** | 按需（可直接复用多模态 LLM） | ① 零部署复用对话多模态档位；② 节点 2（CPU）或独立 GPU 机 | ① Qwen2.5-VL / Qwen3-VL；② 开源 `RapidOCR` / `PaddleOCR` HTTP 服务 | `POST /v1/ocr` + `GET /healthz` | `/ops → 服务与模型 → HTTP 服务与基础引擎 → vision → 配置` 内联选「复用对话大模型」或填实例地址 |
| **进阶 B｜语音听写与声纹纪要 (`speech`)** | 按需（须开底座 HTTPS） | 独立 GPU 服务器（`V100 32G / T4 / RTX 3080+`） | **`../voice-desk`**（`voice-desk-server` E89+，含 Qwen3-ASR + Nemotron-3 分离） | `:8020`（双卡 `:8020,:8021`），`GET /healthz` | `/ops → 服务与模型 → HTTP 服务与基础引擎 → speech → 配置`；完成后工作台录音按钮与「会议纪要」技能自动变绿就绪 |
| **进阶 C｜System-One 前置决策 (`decision`)** | 按需 | 节点 2 富余核或轻量 GPU/CPU 机 | **TypeSafe Jev** / `Strands Decider` | `POST /v1/systemone` | `HTTP 服务与基础引擎 → decision → 配置` + 原生 Jev JSON 调试，再去 `路由与编排` 开启前置升档 |
| **进阶 D｜文生图 (`image`) 与向量 (`embedding`)** | 按需 | 独立 GPU 服务器 | OpenAI Images 兼容服务 / `TEI`（`BGE-M3`） | `/v1/images/generations` · `/v1/embeddings` | `HTTP 服务与基础引擎 → image` / `embedding → 配置`，统一由 `/api/open/v1/*` 向技能和业务应用供能 |
| **进阶 E｜存量内网 API & 标准 `MCP 连接器`** | 按需 | 业务系统原有内网机 / 员工沙箱（`stdio`） | 单位已有 REST API；`Streamable HTTP / SSE` MCP；本地 `stdio` MCP | HTTP 业务端口 / `/mcp` JSON-RPC | `服务与模型 → + 接入 HTTP 服务`（可点 **「转 MCP」**）；或 `能力目录 → MCP 连接器 → + 新建连接器` |
| **进阶 F｜标准 `Skill`、插件与独立业务应用** | 按需 | 独立全栈后端由节点 1 `guardian` 自动托管于 `32200~32299` | 标准 `agentskills.io` `.zip / .md` 技能；原生 DSH `.tgz` 插件与业务应用（如督办、审计） | 全栈包须暴露 `GET /healthz` | `能力目录 → 技能`（`+ 导入技能 (.zip / .md)` / `导出 (.zip)`）；`能力目录 → 业务应用 / 工作台插件 → 导入标准包 (.tgz)` |

### 3.2 各配套服务与后续能力接入分步指引

1. **进阶 A｜扫描件、票据与图片文字识别（`vision`）**
   - **路线 1（零部署，优先推荐）**：如大模型服务已接入支持视觉的多模态模型，直接在 `/ops → 服务与模型 → HTTP 服务与基础引擎 → vision → 配置` 将供给方式设为 **「复用对话大模型档位看图（推荐）」** 保存，状态显示绿色 `复用模型 (dsh-fast)`。
   - **路线 2（专职 OCR 服务）**：当需要高并发批量 OCR 时，在节点 2 富余 CPU 资源或独立 GPU 机拉起开源 `RapidOCR` / `PaddleOCR` 服务（暴露 `/v1/ocr`），在 `vision → 配置` 切换为 **「使用下方独立 OCR 服务实例」** 并填入完整 URL 拨测保存。
2. **进阶 B｜对话语音输入与「会议纪要」工作台声纹分离（`speech`）**
   - 确认节点 1 已启用 HTTPS；在 GPU 服务器解压 `../voice-desk` 离线包并执行 `./deploy.sh` 拉起 `:8020`（双卡 `:8020,:8021`，详细构建与参数见 [第五节](#五配套内网语音服务voice-desk对接离线部署与后续迭代约定)）。
   - 登录 `/ops → 服务与模型 → HTTP 服务与基础引擎 → speech → 配置`，填入 `http://<GPU_IP>:8020` 保存拨测。
   - **双向联动即时可见**：保存通过后，「服务与模型」中 `speech` 行下方自动展示 `工作台原生：对话语音听写 (ASR)` 与支撑的多模态编排技能；同时「能力目录 → 技能」中依赖 `speech` 的技能状态胶囊自动由橙色 `待配置地址（去配置 ↗）` 变为绿色 `speech · 在线`。
3. **进阶 C｜System-One 前置毫秒级快速升档（`decision`）**
   - 在节点 2 或轻量推理机部署 **TypeSafe Jev** 引擎（对外提供 `/v1/systemone`）。
   - 在 `HTTP 服务与基础引擎 → decision → 配置` 填入 `http://<JEV_IP>:8080/v1/systemone`，点 **「调试」** 在双栏纯 JSON 调试器中实测 `noul / choice / score` 输出，正常后前往 **「路由与编排 → 逻辑档位与前置路由」** 开启前置路由开关。
4. **进阶 D｜文生图（`image`）与向量检索（`embedding`）**
   - 在独立 GPU 服务器起兼容 OpenAI Images 协议的生图服务或 `TEI (BGE-M3)` 向量服务，填入 `/ops → 服务与模型 → HTTP 服务与基础引擎` 对应行并拨测通过；需使用某项引擎的技能/应用可在其 `配置与展陈` 中勾选「依赖的 HTTP 基础引擎」，列表页实时联动展示健康状态且禁止误删被依赖的自定义服务（`409` 拦截保护）。
5. **进阶 E｜接入存量内网 HTTP 接口与标准 `MCP 连接器`**
   - **HTTP 网关托管（不漏密钥）**：进入 `/ops → 服务与模型 → HTTP 服务与基础引擎 → + 接入 HTTP 服务`，填入服务名称、标识（如 `asset-api`）、实例 URL 及 Bearer/自定义 Header；容器内脚本免密调用 `http://127.0.0.1:18935/api/open/v1/asset-api/*`（鉴权头由平台网关自动注入，绝不进员工容器）。
   - **HTTP 一键转 MCP**：在服务行点击 **「转 MCP」**，粘贴 OpenAPI 3.0/3.1 (JSON/YAML) 或 `cURL` 解析工具列表并编译为 `open-svc-<sid>` 上架；若后续不再需要暴露为智能体工具，直接在能力目录下架 `open-svc-<sid>` 即可（自动关闭 `expose_as_plugin`，原 HTTP 服务不受影响）。
   - **接入外部标准 MCP（`Streamable HTTP` / `SSE` 或本地 `stdio`）**：进入 `/ops → 能力目录 → MCP 连接器 → + 新建连接器`：
     - **远程 `Streamable-HTTP / SSE`**：填写 URL、Headers 或直接粘贴标准 `{"mcpServers": {...}}` JSON，点击 `测试连通` 后上架，并支持在列表随时点 **「调试工具」**（`tools/list` + `tools/call`）；
     - **本地进程 `stdio`**：直接填写标准的 `command`（如 `npx`、`uvx`、`python3`、`node`）、`args` 与 `env`（或直接粘贴含 `command` 的 `mcpServers` JSON，抽屉自动识别并切换至 `stdio` 页签），下发到员工容器沙箱内执行（敏感 `env` 单向掩码，危险环境变量拦截）。
6. **进阶 F｜标准 `Skill`、工作台插件与独立业务场景应用（`.zip/.md` / `.tgz`）及真下架治理**
   - **标准 `Skill`**：进入 `/ops → 能力目录 → 技能`，点击 **`+ 导入技能 (.zip / .md)`** 零改造直接导入社区或自研 `agentskills.io` 技能包（或点 `+ 在线编写技能`），并支持随时点 **`导出 (.zip)`** 导出标准包复用；
   - **工作台插件与全栈业务应用**：进入 `/ops → 能力目录 → 业务应用 / 工作台插件`，通过 **`兼容性预检`** 后点击 **`导入标准包 (.tgz)`** 上传原生包。含 `service/Dockerfile` 的全栈包由节点 1 `guardian` 在 `32200~32299` 自动构建拉起容器并挂载独立库；
   - **全品类真下架管理**：除平台 4 项核心不可替代能力（`办公助手`、`Univer 办公套件`、`演示文稿工作台`、`平台使用帮助`）外，**所有其他内置及扩展的数字员工、技能、MCP 连接器、工作台插件与业务应用均可在列表直接点击「下架」**——内置能力下架后立即从工作台与目录彻底移除，**重启或升级绝不自动复活**；若后续需要再次使用，重新导入或新建接入即可恢复。

---

## 四、跨节点日常运维、无损迁移与 `.env` 核心参数速查

### 4.1 跨节点运维命令与版本平滑升级（`dshctl.sh`）

```bash
# 在节点 1 执行：
cd /path/to/dsh-web/deploy

# 1. 全项体检与状态查看（动态跟随 .env 端口段 + K8s NodePort 撞口扫描 / 磁盘水位 / Landlock / TLS / 49+ 字库 / 主库 / 网关 / 3-Worker）
./dshctl.sh doctor
./dshctl.sh status

# 2. 一键导出脱敏部署实况快照（零明文密钥、零员工隐私，支持 --redact-ips 隐藏内网 IP、--format json|md）
./dshctl.sh snapshot --output ./backups/deployment-snapshot-$(date +%Y%m%d).md

# 3. 跨版本无损逻辑备份（含 34 张核心表 + 托管业务应用数据卷 dsh-app-data-* + 协同与共享卷 + 基础设施卷 + NFS 元数据 + SHA256 清单；--exclude-media 跳过大媒体）
./dshctl.sh export ./backups/dsh-backup-$(date +%Y%m%d).tar.gz

# 4. 每日凌晨 02:00 定时增量备份（保留最新 7 份）
./dshctl.sh backup-auto ./backups --keep 7

# 4.5 代码/镜像更新后一键确定性滚动升级（重编实例镜像 + market-sync + 更新 core + 自动优雅回收旧镜像在线用户容器 + doctor 7 项巡检）
./dshctl.sh rollout --prewarm user1,user2

# 5. 按用途分包无损热升级（改哪更哪，内置防新密钥撞毁旧库护栏 + 升级前自动备份 .env 与逻辑表）：
#    - 仅改控制面 (/ops、鉴权、网关) -> 在节点 1 解压 ROLE=core 轻量包，传 UPGRADE_FROM=/opt/dsh-web bash install.sh（自动承接旧 deploy/.env、deploy/tls 与 COMPOSE_PROFILES，升级前自动留底逻辑备份）
#    - 仅改文档引擎 -> 在节点 2 解压 ROLE=doc 包，保留原 .env 跑 bash install.sh
#    - 仅改工作台镜像 -> 在节点 3~5 解压 ROLE=worker 包跑 bash install.sh（若内置插件版本变了，节点 1 同步跑 control 包升级，传 UPGRADE_FROM=/opt/dsh-web）
#    - 共享 K8s/CCE 集群建议全段使用 28xxx 端口（如 28081 / 28101~28109 / 28110~28111 / 28200-28299 / 28300-28499 / 28376）以彻底避开 K8s 30000~32767 NodePort 冲突
# 若迁移全站数据：./dshctl.sh import ./backups/dsh-backup-20261208.tar.gz
```

#### 存量生产集群（如 `v1.1.1` → `v1.2.12+`）无损升级操作规程与存量场景兼容性

1. **存量场景与用户数据 100% 平滑保留**：Alembic `0034 → 0039+` 均为增量表结构与策略收敛，升级期间**完整保留**已上架的自定义技能、MCP 连接器、数字员工、业务应用（`.tgz` 托管容器与独立数据库）、人员授权及 NFS `/data/users` 全部用户资料与会话；**无需重新迁入历史场景**（仅审计/督办业务应用可按需热上传新版 `.tgz` 享受最新特性）。
2. **共享 K8s/CCE 生产集群升级三条现场红线（如 `28xxx` 专段 + EulerOS `5.10` + 0-Swap + 外部 ELB 终结 HTTPS）**：
   - **严禁覆盖现网 `.env`**：升级全过程保持节点 1 `/opt/dsh-web/deploy/.env` 与节点 2 `/opt/dsh-web-doc/.env` 不被新包覆盖；若生产环境采用外部 ELB 终结 HTTPS（如 `:28081`）+ 共享 K8s 避坑 `28xxx` 专段（避开 K8s NodePort `30000~32767` 与常见冲突口如 `31081` / `32111`）+ 无 Landlock 内核（`< 5.13`），必须核对保持 `DSH_TLS_ENABLE=0`、`DSH_PUBLIC_PORT=28081`、`DSH_ALLOW_NO_LANDLOCK=1` 与全部 `28xxx` 端口不变；
   - **节点 2 解压后必先复制既有 `.env`**：`cp -p /opt/dsh-web-doc/.env ./.env` 后再执行 `bash install.sh`，否则新解压目录无 `.env` 会落回默认 `32110/32111` 端口或报缺 `DSH_DOC_API_TOKEN`；
   - **节点 3~5 Worker 升级严禁传 `CONFIGURE_DAEMON=1` / `STRICT_LANDLOCK=1`**：已初始化 `:28376`（或 `:32376`）守护口的存量 Worker 直接跑 `bash install.sh` 仅导入最新镜像并复核 `/mnt/paas/docker` 与 NFS 挂载，绝不覆写既有 Docker Daemon 监听端口；
   - **离线环境回节点 1 回收容器必须同时传 `--skip-worker --skip-core`**：`./dshctl.sh rollout --skip-worker --skip-core --recycle-all --prewarm <admin>`，避免在断网内网宿主机触发 `docker build`！
3. **推荐四步原地升级顺序（全程约 20～30 分钟，仅需携带 `control` 分卷 + `doc` + `worker` 三套角色包 + `SHA256SUMS`，`control` 已含 `core` 与最新 `dsh-web-instance` 镜像；核心原则：**程序目录永久原地保留在 `/opt/dsh-web` 与 `/opt/dsh-web-doc`，导完镜像即删 `dsh-web-images.tar.gz` 仅占 `< 10 MB`，`/data` 块盘保持纯净只存核心持久化数据**）**：
   - **第 0 步（节点 1 升级前备份与护栏核查）**：在 `/opt/dsh-web/deploy` 执行 `./dshctl.sh export ./backups/pre-upgrade-$(date +%Y%m%d).tar.gz`，核对 `.env` 关键参数并确认 `df -h / /opt` 可用空间 `>= 12 GB`（若根盘不足 12 GB，则仅借 `/data/tmp-upgrade` 临时中转合并解压，完事后移回 `/opt/dsh-web` 并清空中转目录）；
   - **第 1 步（节点 2 文档引擎）**：将 `doc` 包从 `<UPLOAD_DIR>` 移至 `/opt/tmp-upgrade` 解压，原地轮换 `/opt/dsh-web-doc` → `/opt/dsh-web-doc.bak-<日期>`，将新目录移至 `/opt/dsh-web-doc` 并复制 **`cp -p /opt/dsh-web-doc.bak-<日期>/.env /opt/dsh-web-doc/.env`** 后执行 `bash install.sh`，复核 `:28110` / `:28111` `/healthz` 均返回 200 后立即删除 `/opt/dsh-web-doc/dsh-web-images.tar.gz` 与 `/opt/tmp-upgrade`；
   - **第 2 步（节点 1 主控）**：将 `control` 分卷（`.part-aa` + `.part-ab`）与 `SHA256SUMS` 从 `<UPLOAD_DIR>` 移至 `/opt/tmp-upgrade` 合并校验并解压，原目录改名留底 `mv /opt/dsh-web /opt/dsh-web.bak-<日期>`，新目录原地就位 `mv /opt/tmp-upgrade/dsh-web-offline-control-<ver>-amd64 /opt/dsh-web`，并把旧 `backups/` 合并进新目录，随后在 `/opt/dsh-web` 下执行 **`UPGRADE_FROM=/opt/dsh-web.bak-<日期> bash install.sh`** 自动继承 `.env` / `tls/`、完成 Alembic 增量迁移、`univer-collab` 拉起、`market-sync` 及存量自愈，验证 `/healthz` 通过后立即 `rm -f /opt/dsh-web/dsh-web-images.tar.gz && rm -rf /opt/tmp-upgrade`；
   - **第 3 步（节点 3~5 Worker）**：逐台将 `worker` 包移至数据盘临时目录（如 `/mnt/paas/tmp-upgrade`）解压并直接运行 **`bash install.sh`** 导入最新 `dsh-web-instance:0.3.0-rc.4`（不传 `CONFIGURE_DAEMON=1` 与 `STRICT_LANDLOCK=1`），校验镜像通过后立刻 `rm -rf /mnt/paas/tmp-upgrade` 零残留；**若由旧版 `0.2.2-rc.2` 跨代升级至 `0.3.0-rc.4`，回节点 1 执行 `rollout` 前务必先在 `/opt/dsh-web/deploy/.env` 将 `DSH_INSTANCE_IMAGE` 更新为 `dsh-web-instance:0.3.0-rc.4`**；
   - **第 4 步（回节点 1 回收旧容器与巡检快照）**：在 `/opt/dsh-web/deploy` 执行 **`./dshctl.sh rollout --skip-worker --skip-core --recycle-all --prewarm <admin>`**，优雅解冻并回收全部 3 台 Worker 上的旧镜像容器、预热管理员并自动完成 `doctor` `7/7 PASS`，随后执行 `./dshctl.sh snapshot --output /tmp/dsh-snapshot.md` 留存脱敏运行快照。
4. **业务场景与内网配套服务规范接入（二选一，100% 幂等）**：
   - **方式 A（推荐，离线 `preload/` 一键预装）**：将包含 `apps/*.tgz`、`skills/*.zip`、`mcps/*.json`、`presets/*.json`、`services/*.json`（零明文密钥，敏感令牌用 `${ENV_VAR}` 占位）的 `preload/` 目录拷入节点 1，先执行 `./dshctl.sh preload /path/to/preload --dry-run` 干跑预检，确认无误后传入现场令牌执行 `TSAK_OCR_TOKEN="<令牌>" TSAK_IMAGE_TOKEN="<令牌>" ./dshctl.sh preload /path/to/preload` 一次性完成场景与内网服务装载；
   - **方式 B（浏览器 `/ops` 逐项上架）**：业务应用 `.tgz` 走 `/ops → 能力目录 → 业务应用`（先点「兼容性预检」再「导入标准包」）；标准技能 `.zip` 走 `能力目录 → 技能 → 导入标准技能包`；专项数字员工在 `能力目录 → 数字员工` 勾选挂接对应技能/MCP/知识空间；配套服务（知识底座 / OCR / 生图 / 语音）在 `/ops → 服务与模型` 登记并绑定能力槽；最后统一在 `/ops → 人员与权限` 按部门或 Excel 定向授权。
5. **验收后旧部署包与悬空镜像安全清理（务必在浏览器验收全绿后再执行）**：
   - **节点 1**：清零 `/data` 下遗留的历史离线包目录/压缩包、`<UPLOAD_DIR>` 残留包及旧备份目录内的大镜像归档（`/opt/dsh-web.bak-<日期>` 仅留 `< 10 MB` 观察 3~7 天后再删），执行 `docker image prune -f` 回收旧版本悬空层；**严禁触碰 `/data/pgdata`、`/data/users`、`/data/fonts`、`/data/docker`、现网 `/opt/dsh-web/deploy/.env` 与备份包**；
   - **节点 2 & 节点 3~5**：清理 `<UPLOAD_DIR>` 残留 `.tar`、历史 `dsh-web-offline-*` 临时目录并执行 `docker image prune -f`（严禁删除 `/opt/dsh-web-doc/.env` 与 `/mnt/paas/docker`）。
6. **升级后 `/ops` 必做配置与内网异构模型协议自适应核验（`v1.2.12+`）**：
   - `v1.2.12+` 现网升级同步纳入 **Node 24 + `@deepseek-ai/dsh@0.3.0-rc.4` 内核升级（沿用 JSONL 持久会话 100% 兼容存量数据）**、**MIT 分层上下文压缩引擎 `dsh-compaction-weave@0.8.24`（替换手写微压缩、提供 Stage-1 零 LLM 折迭 + Stage-2 中文摘要约束审计 + `zstd` 原文归档与 `history_*` 回查，并与 `dsh-prime-memory@0.36.0` 零误拒共存）**、**首轮上下文瘦身（`dsh-genui@0.3.6` 改为按需技能 `skill:dsh-genui` 省约 18K Token、将 `dsh-kill-ai-slop` 去 AI 味质检与引文核验融合进 `skill-sgcc-word` v3.1.0 并退役独立插件、`spill-policy` 按窗口 2% 派生）**、**断电/重启任务断点恢复（`@deepseek-ai/dsh-session-auto-resume`）**、**纯后台分层记忆引擎 `dsh-prime-memory@0.36.0` 与独立 `dsh-memory` 逻辑档位**（整体替代前台反思阻塞的 `meow-memory`，容器启动自动把 `$DSH_HOME/memory` 软链至 NFS 并幂等迁入老用户 `.dsh-meow/memory.db` 记忆；`/ops → 路由与编排` 自动补种不在对话下拉展示的 `dsh-memory` 档位，未单独绑定节点时自动多跳回退至 `dsh-fast → dsh-default`，也可随时独立绑定轻量化小模型）、**管理员专属脱敏轨迹导出与性能体检摘要**（`导出轨迹` 仅 `platform-admin` 可见且服务端双层 `403` 防护，报告顶部自动汇总耗时/KV 缓存命中率/思考占比/最慢 Top-3 与压缩诊断，并对重复用户/工具行严格去重），以及 **国网重庆 ISC `L-100514` 纯 API 短信二次认证直通**（`dsh-sgcc-sso-auth@2.2.0` 邮箱弹窗与平台 `cas_direct` 登录页均支持零浏览器页内发送并校验短信码，同时提供可复用 `sgcc_auth.py --json-ticket` TGC 票据签发器，保留受控浏览器 CDP 导入作图形验证码兜底），并同步加固 `dshctl.sh rollout --prewarm` Hub 就绪探测与瞬断重试；
   - `v1.2.11+` 同步落地 4 项现场运维与运行时改进：`dshctl.sh doctor` 优先检测 `.env` 中 `DSH_EXTRA_FONTS_DIR`（如 NFS `/data/fonts`）消除字体误报；`dshctl.sh rollout` 按容器标签解析真实 Hub 用户名并在兜底回收前自动清除 `restart_policy` 防旧容器自动复活；`./dshctl.sh preload <dir> --dry-run` 干跑即提前拦截 `presets/*.json` 缺失 `title`/`systemPrompt` 与 JSON 语法错误；受控浏览器已内置 Chromium 159 `HttpsUpgrades` 禁用标志与迷你地址栏/多标签；
   - `v1.2.9+` 起 `start.sh` 已将 `attachments` 纳入 `DSH_PERSIST_STATE_DIR` 共享 NFS 软链（与 `sessions / storages / custom-presets / skills` 同源漫游），并内置 `dsh-web-attachment-guard.mjs` 缺失图片自动 offload 自愈，彻底消除跨 Worker 重建导致的 `ATTACHMENT_NOT_FOUND`；
   - **异构模型一键协议探测（`v1.2.10+` 必做）**：升级后进入 `/ops → 服务与模型 → 大模型服务`，依次点开内网各主力推理节点（如 `qwen38-flash-next`、`glm` 等），核对真实 `contextWindow` 并点击 **「自动探测协议」**，让平台自动学习并持久化该节点的 `thinking_map`（含 `off` 实测有效参数与失效档位映射）、响应思考字段（`reasoning` / `reasoning_content`）、最小 `min_thinking_max_tokens`、网关包装 401 识别与引擎指纹，点击保存即时生效；
   - **路由、韧性与上下文/PTC 预算核对**：在 `/ops → 路由与编排` 核对单次请求超时（默认 `180s`，内置非流式思考耗尽空内容自动降档扩容重试）、PTC 单次执行超时（默认 `300s`）、上下文压缩阈值/保留占比（默认 `82% / 8%`，配套四层 Weave 压缩与 CJK 精准计费）及可选「压缩摘要模型档位」（默认留空跟随当前会话复用 KV 缓存），将 `思考 (dsh-default)` 按需设为推荐默认 **`中度 (medium)`**（可配 `思考预算上限`），确认主力 vLLM/SGLang 节点已开启 `--enable-prefix-caching`；
   - **发版与现场实况双向同步约定**：每次在现场完成生产集群部署、端口调整、版本升级或新服务接入后，务必及时回传脱敏实况（当前运行版本、端口段、已接模型/服务与现场避坑记录），同步更新部署台账与本手册（含重编 `.docx`）随后续版本推送入库，杜绝文档与现网脱节。

#### 弹性容器冻结池（三态启停机制）原理与 0-Swap 调参说明

- **演进对比**：旧机制（两态）空闲超时后直接 `docker stop + rm`，用户回归需经历 `8~18 秒` 冷启动；新机制（`v1.2.5+` 三态弹性冻结池）在空闲满 `DSH_PAUSE_IDLE_SECONDS`（默认 `30 分钟`，自动避让常驻保活与定时任务容器）后先切 CHP 路由至本机唤醒代理 `:8091` 再 `docker pause`（CPU 严格 `0%`、零 `504` 窗口），用户回归首包约 `~0.15 秒` 无感解冻恢复。
- **0-Swap 集群注意事项与在线免重启调参**：`docker pause` 会保留进程匿名堆内存（约 `400~800 MB/人`），在 **0-Swap EulerOS 集群** 下须同时依赖逐节点 `DSH_PAUSE_MIN_FREE_MEM_PCT=20` 水位 LRU 淘汰与 **`DSH_PAUSE_HARD_STOP_SECONDS=14400`（默认冻结满 4 小时自动优雅停容释放内存）**。上述全部容器参数（含冻结开关、闲置冻结分钟数、超时硬回收分钟数、内存保留水位、最大冻结数以及后台预热开关与上限）均已在 **`/ops → 人员与权限 → 实例运行配额`** 全面开放 **在线热配（保存后 15 秒内免重启生效；在线关闭冻结池开关时 `guardian` 自动解冻全部已冻结实例）**，`deploy/.env` 仅作为首次部署与缺省基线值。

### 4.2 节点 1 `deploy/.env` 跨节点核心环境变量速查

| 变量 | 跨节点生产推荐值 | 说明 |
| --- | --- | --- |
| `DSH_PUBLIC_ORIGIN` | `https://<ELB_VIP或正式域名>:31081` | 浏览器访问平台的完整对外 Origin（开启语音麦克风必开 HTTPS） |
| `DSH_PUBLIC_PORT` | `31081` | 门户对外唯一正式高端口（`:31082` 留作灰度备口） |
| `DSH_TLS_ENABLE` | `1` | 由 Hub 终结 HTTPS（支持 `./tls/gen-intranet-cert.sh` 一键自签或挂载正式证书） |
| `DSH_PLATFORM_ADMINS` | `admin1,admin2` | 首批平台管理员 ISC 域账号（逗号分隔） |
| `DSH_PG_DATA_DIR` | `/data/pgdata` | 节点 1 `2 TB` 本地云块盘路径（**严禁置入 NFS**） |
| `DSH_USER_DATA_ROOT` / `DSH_EXTRA_FONTS_DIR` | `/data/users` / `/data/fonts` | 节点 1 导出 NFSv4 共享工作空间根与 49 款只读公文字库目录 |
| `DSH_DOCKER_HOSTS` | `tcp://<NODE3_IP>:32376,tcp://<NODE4_IP>:32376,tcp://<NODE5_IP>:32376` | 节点 3~5 专职 Worker 节点池（仅对 `<NODE1_IP>` 放行 `:32376`） |
| `DSH_DOC_SERVICE_URLS` | `http://<NODE2_IP>:32110,http://<NODE2_IP>:32111` | 节点 2 无状态公共文档处理引擎双副本池 |
| `DSH_HUB_API_BIND` / `DSH_PLATFORM_BIND` / `DSH_EGRESS_BIND` | `<NODE1_IP>` | 节点 1 向 Worker 节点开放内网回连口的绑定网卡地址 |
| `DSH_LLM_GATEWAY_BIND` / `DSH_PYPI_BIND` / `DSH_VERDACCIO_BIND` | `<NODE1_IP>` | 节点 1 向 Worker 节点开放模型网关与离线源的绑定网卡地址 |
| `DSH_INSTANCE_HUB_API_URL` / `DSH_INSTANCE_PLATFORM_URL` | `http://<NODE1_IP>:32101` / `http://<NODE1_IP>:32102` | Worker 容器跨机回连节点 1 控制面内部高端口（`HUB_API_URL` 仅填源地址不带 `/hub/api`；大模型流量自动经平台开放能力网关统一路由） |
| `DSH_INSTANCE_EGRESS_PROXY_URL` | `http://<NODE1_IP>:32103` | Worker 容器跨机访问出站围栏代理（`DSH_INSTANCE_LLM_GATEWAY_URL` 保持留空即可） |
| `DSH_INSTANCE_PYPI_URL` / `DSH_INSTANCE_NPM_REGISTRY` | `http://<NODE1_IP>:32105` / `http://<NODE1_IP>:32107` | Worker 容器跨机拉取离线依赖包 |
| `DSH_WORKER_PORT_RANGE` / `DSH_APP_PORT_RANGE` | `32300-32499` / `32200-32299` | 员工容器（节点 3~5）与托管组件服务（节点 1）确定性高端口池 |
| `DSH_IDLE_TIMEOUT` / `DSH_INSTANCE_SECCOMP` | `86400` / `auto` | 实例 24 小时空闲回收（保活用户免回收）；Docker `< 20.10.18` 自动适配 Landlock |
| `DSH_PAUSE_ENABLED` / `DSH_PAUSE_IDLE_SECONDS` / `DSH_PAUSE_MIN_FREE_MEM_PCT` / `DSH_PAUSE_HARD_STOP_SECONDS` | `1` / `1800` / `20` / `14400` | 弹性容器冻结池：闲置 30 分钟自动 `docker pause`（0% CPU，可选 `memory.reclaim`），用户回来经 `guardian` 唤醒代理 `< 1s` 透明解冻零 `504`；内存低于 `20%` 水位按 LRU 淘汰，或冻结满 `4 小时`（`14400` 秒，设 `0` 可关闭）自动硬回收释放 0-Swap 匿名堆内存 |
| `DSH_ALLOW_NO_LANDLOCK` | `0`（`5.10` 旧内核设 `1`） | 默认 `0` 强制要求内核 Landlock；华为云 EulerOS 2.0（`5.10`）等 `< 5.13` 算力机设 `1` 可自动告警降级为容器隔离模式（节点 3~5 跑 `install.sh` 时同步去掉 `STRICT_LANDLOCK=1`） |
| `DSH_IDP` / `DSH_ISC_MODE` | `isc` / `oauth2`（或 `cas_direct`） | 统一身份源与认证模式：`oauth2`（正式）\| `cas_direct`（首日过渡）\| `cas_sso` |

---

## 五、配套内网语音服务（`../voice-desk`）对接、离线部署与后续迭代约定

「渝电小信」工作台原生语音转文字、「记录会议」与开放网关 `speech` 能力域（`/api/open/v1/speech/*`、`dsh-open asr/diarize`、`speech_asr` MCP）默认对接同级独立 GPU 服务仓库 **`../voice-desk`**（`voice-desk-server`，E89 及以上基线；遵循纯底座边界，本仓不内置 ASR/分离模型与 GPU 推理代码）。

### 5.1 模型栈、硬件适配与默认内置资源（`voice-desk-server` E88/E89）

| 组件 | 选型与许可 | 运行设备 | 核心特性与回退策略 |
| --- | --- | --- | --- |
| **语音转写（ASR）** | `Qwen/Qwen3-ASR-1.7B`（`vLLM 0.14` `AsyncLLM` 连续批处理） | GPU（约 `3.9 GiB` fp16 权重，总显存 `~10.6 GiB`） | **V100（`sm_70`）/ T4（`sm_75`）**：设 `VD_DTYPE=float16`（自动走 `FLASHINFER + TORCH_SDPA`）；**RTX 3080+（`sm_86+`）**：默认 `VD_DTYPE=auto`（`bf16`）；T4 与 3080 转写结果逐字节一致 |
| **说话人分离（Diarization）** | `DimQ1/nemotron-3-diarization-onnx/int8`（NVIDIA Nemotron 3 ONNX INT8，OpenMDW-1.1，约 `105 MB`） | **纯 CPU**（`onnxruntime`，**0 GPU 显存**） | 离线 30.4s AOSC/FIFO 状态机，10ms 精度、支持至多 8 人与重叠发言，输出 `发言人 1 / 发言人 2 / ...`；权重缺失自动回退离线 VAD + `参会者` |
| **人声检测（VAD）** | `xukaituo/FireRedVAD`（Apache-2.0，`0.6M` 约 `2.2 MB`） | **纯 CPU** | 显著降低静音误触发与漏检；权重缺失平滑回退 `silero-vad==6.2.1` |
| **时间戳对齐** | `Qwen/Qwen3-ForcedAligner-0.6B` | GPU（仅原生会议离线精对齐独占锁） | `inference_session_guard` 读写租约隔离，冲突时 `/v1/audio/transcriptions` 诚实返回 `503` |
| **默认行业词典（E88）** | `app/defaults/hotwords.bundle.json`（118 条电力热词与替换规则） | 随镜像打包 | 仅全新空 `/data` 首次启动落盘；现场已有词典与 `llm.json` 升级零覆盖 |

### 5.2 开放网关路由映射与 GPU 机离线部署规范

1. **接入配置**：在节点 1 `deploy/.env` 设 `DSH_SPEECH_SERVICE_URLS=http://<VOICE_DESK_IP>:8020`（双卡池填逗号分隔），或直接在 `/ops → 服务与模型 → HTTP 服务与基础引擎 → speech → 配置` 热更新并拨测（0 秒生效）。
2. **契约映射（`deploy/platform/app/open_gateway.py`）**：
   - `GET /healthz` → `200`（`ok: true`、`diarization_backend: "nemotron3"`、`vad_backend: "firered"`）；降级返回 `503`；
   - `POST /api/open/v1/speech/v1/audio/transcriptions`（及 `/speech/asr`）→ 透传短语音听写（上传上限 `256 MB`）；
   - `POST /api/open/v1/speech/diarize`（及 `dsh-open diarize`、「会议纪要」工作台）→ 自动补齐 `diarize=true`、`response_format=diarized_json` 返回带时间戳与发言人标签的 JSON；
   - `POST /api/open/v1/speech/mcp` 的 `speech_asr` 工具同样转发 `/v1/audio/transcriptions`（`voice-desk-server` 不提供 TTS）。
3. **离线构建与双仓解耦**：
   - 在 `../voice-desk` 执行 `voice-desk-server/offline/build-offline.ps1 -RuntimeBaseImage voice-desk-server:runtime-e89-amd64 -Force` 与 `--network none` 实机验收 `verify-offline.ps1`；
   - 目标 GPU 机执行 `./deploy.sh` 拉起 `:8020`（双卡 `docker compose --profile dual-gpu up -d`），并通过宿主机防火墙（麒麟/EulerOS `firewall-cmd` 或 Ubuntu `ufw`）仅放行 `<NODE1_IP>` 访问 `:8020`（及 `:8021`）；
   - `../voice-desk` 原生桌面端接口与本平台使用的 OpenAI 兼容层严格隔离，只需保持 `/healthz` 与 `/v1/audio/transcriptions` 契约稳定即可零改码独立热升级。
