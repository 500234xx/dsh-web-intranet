# 部署与集群运维（dsh-web-intranet）

支持单机一键起栈与 **五子栈跨节点解耦部署**，配套版本平滑数据导出/导入工具。

## 一、五子栈解耦集群架构与快速起栈

平台告别把全部基础设施绑死在单个编排文件内的单体模式，拆分为 `deploy/stacks/` 下五个职责正交的子栈，统一由 `deploy/dshctl.sh` 管理（同时保留根级 `deploy/docker-compose.yml` `include` 聚合入口兼容单机 `docker compose up -d`）：

| 子栈编号 | 目录位置 | 包含组件 | 适用节点角色与扩缩容说明 |
|---|---|---|---|
| **`01-data`** | `deploy/stacks/01-data/` | `platform-db`（PostgreSQL 16 + `platform-db-data` 持久卷） | 数据库节点（或直接对接内网高可用瀚高/金仓/PG 集群） |
| **`02-mirrors`** | `deploy/stacks/02-mirrors/` | `pypi`（`:8080` 只读门面 / `:8081` 受控写）+ `verdaccio`（`:4873`） | 离线软件与插件源节点（挂载 `pypi-data` 与 `verdaccio-data`） |
| **`03-llm-gateway`** | `deploy/stacks/03-llm-gateway/` | `model-gateway`（LiteLLM `:4000`）+ `litellm-db` | 模型路由网关节点（唯一持有上游模型密钥） |
| **`04-core`** | `deploy/stacks/04-core/` | `hub`（对外唯一 `:8000` 入口）+ `platform`（含 `/api/open/v1/*` 统一开放公共能力网关）+ `doc-service`（`:8090` 无状态公共文档服务）+ `egress-proxy`（`+ mock-isc` 联调） | 核心门户、开放网关与控制面节点（可通过 `DSH_DOCKER_HOSTS` 自动负载均衡调度多台远程 Worker 实例池） |
| **`05-worker`** | `deploy/stacks/05-worker/` | `instance-image`（`3g` 轻量化用户实例镜像构建）+ `market-sync`（离线包发布） | 用户容器弹性计算节点池（承载每用户 `dsh-web-<用户名>` 隔离容器与数据卷，支持多机横向扩容） |

### 常用运维命令（`dshctl.sh`）

```bash
cd deploy
cp .env.example .env
# 编辑 .env：对外地址 DSH_PUBLIC_ORIGIN、管理员账号密码、数据库与模型密钥等

# 1. 单机一键启动全部五个子栈
./dshctl.sh up all

# 2. 分机/分栈独立启停与查看状态（改门户代码无需动数据库与离线源）
./dshctl.sh up data
./dshctl.sh up mirrors
./dshctl.sh up llm
./dshctl.sh up worker
./dshctl.sh up core
./dshctl.sh status

# 3. 跨版本重构或拆栈迁移前：无损导出与导入（含 Schema 版本与 SHA256 校验）
./dshctl.sh export ./backups/dsh-migration-$(date +%Y%m%d).tar.gz
./dshctl.sh import ./backups/dsh-migration-20261130.tar.gz
```

浏览器打开 `DSH_PUBLIC_ORIGIN`（默认 `http://127.0.0.1:8000`）即登录页。

## 二、试用与投产组织者速览

1. **唯一入口**：所有人走同一个地址（`hub` `:8000` 唯一入口）；联调模式走 `mock-isc`，正式内网接真 `ISC_SSO` 单点跳转。
2. **首个管理员**：`.env` 里 `DSH_PLATFORM_ADMINS=dengjunlin`（或本地模式 `DSH_ADMIN_USER`）登录后进 `/services/platform/ops`（运营管理台），在「组织与成员」维护平台准入范围、管理员角色与 **「常驻保活」** 名单。
3. **员工体验**：
   - 登录直达个人工作台四大入口：**对话 / 资料库 / 工具箱 / 已授权业务应用**（偏好设置外观仅提供清爽的 **「浅色 | 深色」** 二选一）；
   - 新对话可点选 4 位绑定真实可执行脚本与官方开源 MCP 的内置**数字员工**（或默认「通用助手」），全员默认开启内置 **「平台使用帮助」（`skill-platform-help`）** 图文答疑技能，不知功能怎么用直接发问即回实机截图步骤；
   - **「资料库」** 与个人 `/home/dsh/工作空间` 完全合一（无 `YYYY-MM` 日期层，工作空间文件全开放访问），自动为每位已启用数字员工实建专属文件夹（及 `通用助手/`、`个人上传与笔记/`）并定时整理；文档在线编辑由默认开启的 **内网去水印同源版 `dsh-univer-office@0.6.2`** 承接，常规文件走 DSH 原生右侧栏基础预览（通用技能、官方本地 MCP 与 8 款纯离线通用插件全部默认开启，仅 2 款专项插件按需开启）；
   - **「网页操作」** 绝不在平台保存用户密码：受控浏览器使用个人容器持久会话目录，遇到登录页自动暂停并在右侧面板开启 **CDP 实时交互投屏手登**，手输/扫码完成后点 **「我已登录，继续任务」** 即自动发送续跑指令继续执行。
4. **管理员日常（`/services/platform/ops` 四大治理模块）**：
   - **1. 运营概览**：采用率与活跃排行、全局顶栏常驻健康状态胶囊（实时探测 `platform-db` / `hub` / `model-gateway` / `verdaccio` / `pypi` / `ISC` 及已注册场景服务）；
   - **2. 组织与成员**：ISC 四级组织树、平台准入范围（`scoped` 组织子树+白名单 / `all`）、单用户 **「常驻保活」（`keep_alive`）** 开关、停用与强制停实例、运行配额；
   - **3. 应用与能力中心**：全栈 `.tgz` 一键起容器、数字员工/技能/连接器/10 款纯离线工作台插件组织授权与一键切换默认开启、**`内网软件源`**（`Python (pip) | Node (npm) | 驱动与工具包`）上传治理与缺包申请闭环、工坊上架审核；
   - **4. 模型、联网与审计**：「渝电光明」（`dsh-default`）主备热切与拨测、双模受控出站代理 0 秒切换与拨测加白、静态合规审计图文回放。

## 三、关键配置项（`.env`）

| 变量 | 说明 |
|---|---|
| `DSH_PUBLIC_ORIGIN` | 浏览器访问平台的完整地址（`http(s)://主机:端口`，不带路径） |
| `DSH_PUBLIC_PORT` | 对外发布的门户端口（默认 `8000`） |
| `DSH_MIRROR_PUBLIC_ORIGIN` | 可选：内网软件源对外固定 `http(s)://IP:Port` 地址（留空默认自动跟随浏览器当前访问地址，`http://` 自动附带 `--trusted-host`） |
| `DSH_IDLE_TIMEOUT` | 实例默认空闲自动回收秒数（默认 `28800` 即 **8 小时**，最低保护 `≥ 60`；开启「常驻保活」的用户免除回收） |
| `DSH_DOCKER_HOST` / `DSH_DOCKER_HOSTS` | 可选：`04-core` 连接单台或多台远程 `05-worker` 实例宿主机的 Docker API 地址池（逗号分隔，支持既有容器亲和续连与最少在线实例自动择优分配；留空默认挂载本机 `/var/run/docker.sock`） |
| `DSH_INSTANCE_IMAGE` | 用户实例镜像名（由 `05-worker` 构建，默认 `3g` 轻量化基线） |
| `DSH_INSTANCE_CPU_LIMIT` / `DSH_INSTANCE_MEM_LIMIT` | 每实例 CPU 核数上限（默认 `2`）与内存上限（默认 `3g`） |
| `DSH_INSTANCE_SECCOMP` | 实例 seccomp 策略（默认 `auto`：检测到宿主机 Docker `< 20.10.18` 时自动附带 `seccomp=unconfined` 放行内核 Landlock 系统调用 444/445/446，避免 `errno=38` 拒启；`>= 20.10.18` 保持默认 seccomp；亦支持显式 `default` / `unconfined`） |
| `DSH_DOC_SERVICE_URLS` | 公共文档处理服务池后端地址（逗号分隔，默认 `http://doc-service:8090`，网关支持 `least-inflight` 多副本负载均衡） |
| `DSH_VISION_SERVICE_URLS` / `DSH_SPEECH_SERVICE_URLS` | 可选：插拔式视觉（OCR，兼容 PaddleOCR/RapidOCR）与语音（ASR/TTS，兼容 Faster-Whisper/OpenedAI-Speech）公共服务后端地址池 |
| `DSH_LLM_GATEWAY_URL` / `LITELLM_MASTER_KEY` | 模型网关内网地址与签发虚拟密钥的主密钥 |
| `LLM_UPSTREAM_BASE_URL` / `LLM_UPSTREAM_API_KEY` / `LLM_MODELS` | 真实上游模型地址、密钥与候选模型池定义（仅注入 `03-llm-gateway`） |
| `DSH_PLATFORM_API_TOKEN` | 平台内部服务间共享令牌（用于 ISC 同步、`pypi:8081` 受控管理口及 **`POST /api/automation/trigger` 外部自动化唤醒接口**鉴权） |
| `MARKET_BOT_PASSWORD` | 内网 `verdaccio` 受控发包/删包账号 `market-bot` 口令 |
| `DSH_SEED_SERVICES` | 独立部署业务场景服务注册表（JSON：name/url/token） |

## 四、实例稳定性、常驻保活、统一开放公共能力网关与外部自动化唤醒机制

1. **防抖无感看门狗（`dsh-web-recover.mjs`）**：实例页面每 `15s` 以 `redirect: 'follow'` 静默探测同源 `/user/<name>/api/dsh-web-recover/ping` JSON 心跳（顺带无感续期 standaloneproxy OAuth 会话并自动清理地址栏 `?redirects=1`），网络瞬断须连续 `≥ 3` 次失败才显示顶部非阻塞弱提示条（恢复自动消失、绝不整页强刷），仅当连续 2 次（`2s` 快速二次确认）确认回落至 `/hub/user/`、`/hub/spawn`、HTTP `424`（实例已停止）或 `/hub/login`、`/isc_sso/`、`401/403`（会话失效/撤权）时才触发自动重拉跳转。
2. **8 小时空闲回收与跨服务续期**：默认空闲超时 `28800s`（`8h`）；对话执行期由 `dsh-web-activity.mjs` 每 `30s` 续期，员工操作平台与同源业务应用时亦自动节流刷新活跃时间戳。
3. **单用户「常驻保活」（`keep_alive`）**：在 `/ops → 组织与成员 → 成员与实例` 开启后，平台保活守护自动续期并在容器未运行时拉起实例，确保承担定时巡检或常驻任务的实例永不被 `idle-culler` 回收。
4. **统一开放公共能力网关（`/services/platform/api/open/v1/*`）与分权 `ak-...` 密钥**：
   - 在 `/ops → 模型、联网与审计 → 公共服务与外部接入` 提供可视化**公共服务目录墙**（展示 `idp` 组织名录、`llm` 模型网关、`automation` 自动唤醒、`doc` 公共文档处理、`vision` 视觉 OCR、`speech` 语音 ASR/TTS 及动态注册服务在线探针、并发负载、一键复制 REST 与按域独立 Streamable-HTTP MCP 地址 `/api/open/v1/<service>/mcp`）；
   - Web 实例内内置内存隔离令牌回环代理（`127.0.0.1:18935`）与 `dsh-open` CLI 免密钥直连；外部业务后端、手动脚本及本地 PC 智能体持带 `scopes` 最小权限范围的 `Authorization: Bearer ak-...` 即可跨端调用，越权服务一律返回 `403` 并写入 `open_api_call` 审计流水；
   - 同页完整保留 **`POST /services/platform/api/automation/trigger`**（支持冷态唤醒容器新建任务或传 `session_id` 恢复续跑会话）及 **`GET /api/admin/backup/export`** 一键逻辑备份包导出。

## 五、多节点云容器服务器（如 `5 × 16C32G`）生产集群推荐拓扑

针对政企专有云提供多台规格一致的 Linux 虚拟机（例如 5 台 `16 vCPU / 32 GB RAM` 节点 + 云负载均衡 ELB + 大容量云硬盘 EVS）场景，无需改动任何业务代码，直接按五子栈角色拆分并开启 `DSH_DOCKER_HOSTS` 多节点池即可获得高并发弹性容量：

| 节点角色 | 推荐承载子栈与组件 | 资源余量与并发承载说明 |
|---|---|---|
| **节点 1（控制门户与公共文档主节点）** | `01-data`（或对接云数据库）+ `02-mirrors` + `03-llm-gateway` + `04-core`（`hub` + `platform` + `doc-service` 副本 1 + `egress-proxy`） | 核心控制面常驻内存仅约 `2 GB`，剩余约 `26 GB` 算力专供 `doc-service` 高并发 LibreOffice/PDF 转换与挂载业务场景微后端 |
| **节点 2（公共能力弹性扩容 + Worker 池 1）** | `doc-service` 副本 2（+ 后续按需挂载的开源 OCR / ASR / TTS 容器）+ `05-worker` 用户实例池 | 经 `DSH_DOC_SERVICE_URLS=http://<节点1内网IP>:8090,http://<节点2内网IP>:8090` 自动 `least-inflight` 分流；同时可承载 `10 ~ 15` 个在线员工实例 |
| **节点 3 ~ 节点 5（纯 Worker 实例计算池）** | `05-worker` 用户实例镜像与隔离容器池（挂载大容量数据盘 `/var/lib/docker`） | 员工轻实例剥离重型套件后空闲实测约 `0.85 GB`、峰值上限 `3 GB`；3 台纯 Worker 节点即可稳态支撑 **`50 ~ 75` 人同时在线**、覆盖 **`300 ~ 500` 人规模组织**日常轮换使用 |

## 六、三合一「内网软件与依赖源中心」与版本平滑迁移

- **同源免密只读消费**：
  - Python 源：`pip install <包名> -i https://<平台域名>/pypi/simple/`（实例沙箱与 `guardian` 构建已预配直连 `http://pypi:8080/simple/`）；
  - Node 源：`npm install <包名> --registry https://<平台域名>/npm/`；
  - 驱动与工具库：`curl -fsSLO https://<平台域名>/artifacts/<分类>/<文件名>`。
- **平滑升级数据迁移（`deploy/migration-tool.py`）**：
  - 导出：`./dshctl.sh export ./backups/mig.tar.gz` — 自动导出 `platform-db` 核心业务表 JSON/SQL 快照、用户实例卷 `dsh-web-<用户名>` 及 `pypi-data` / `verdaccio-data` 制品，生成含 Schema 版本与全文件 `SHA256` 的 `manifest.json`；
  - 导入：`./dshctl.sh import ./backups/mig.tar.gz` — 校验 `SHA256` 清单完整性后幂等恢复数据库记录与持久卷，支撑跨大版本重构或单机拆多机无损升级。
- **离线镜像导出与切换真 ISC 验收清单**：离线机部署使用 `cd deploy && ./offline-export.sh` 导出镜像 tar；接重庆真 ISC 统一身份时，**生产正式路线 A** 为标准 **ISC_SSO OAuth2.0（`DSH_IDP=isc`、`DSH_ISC_MODE=oauth2`、`DSH_ISC_CLIENT_ID=<ISC颁发应用ID>`、`DSH_ISC_BASE`、`DSH_ISC_PUBLIC_BASE`、`DSH_ISC_JIT_PROVISION=1`、`DSH_PLATFORM_ADMINS=<本人ISC账号>`）**，向统一权限平台登记回调 `http(s)://<正式域名>/hub/oauth_callback`；在 `CLIENT_ID` 尚未批复前的过渡期可暂用路线 B（`DSH_ISC_MODE=cas_direct` + `DSH_ISC_VERIFY_SERVICE`），批复后改 `.env` 零代码切路线 A。并按需通过 `/ops` 门户通讯录同步或 `python tools/import_org_roster.py`（写入 `POST /api/idp/sync`）维护四级组织树与人员名录。

---

## 七、正式路线 A（`oauth2`）上线前置：向统一权限平台（ISC）申请 OAuth2 应用接入配置清单

> 用途：本清单可**整块复制转发给统一权限平台（ISC）运维**，严格遵循国网重庆《ISC_SSO OAuth2 认证集成指导》。**未批复 `CLIENT_ID` 与回调域名策略前可先以 `DSH_ISC_MODE=cas_direct`（过渡路线 B）试运行；ISC 完成下表登记后仅改 `.env` 中 `DSH_ISC_MODE=oauth2` + `DSH_ISC_CLIENT_ID=<颁发值>` 即零代码切至正规单点登录。**

申请前请先确定平台**正式对外 Origin**（员工浏览器实际访问、且 ISC 要回跳的来源，写入 `.env` 的 `DSH_PUBLIC_ORIGIN`，形如 `http://<正式域名或固定IP>:8000`；若经反向代理收敛到 80/443 则以对外实际协议端口为准）。下表 `<ORIGIN>` 即该值。

### 7.1 需要 ISC 运维侧登记/颁发的配置项

| # | 需 ISC 侧配置/反馈项 | 我方提供值 / 要求 | 说明 |
| --- | --- | --- | --- |
| 1 | **创建 OAuth2 应用并颁发 `client_id`** | 请新建应用并反馈 `isc_application.CLIENT_ID`（及如有 `client_secret` 一并告知，无则留空） | 我方填入 `.env` 的 `DSH_ISC_CLIENT_ID` |
| 2 | **授权登录回调地址（`redirect_uri` 白名单）** | `<ORIGIN>/hub/oauth_callback` | ISC 认证通过后回跳目标（如 ISC 支持前缀匹配亦可同时登记 `<ORIGIN>/`）；我方授权与换票均严格传递此完全一致 URL |
| 3 | **单点注销回跳地址（`/isc_sso/logout`）** | `<ORIGIN>/hub/login` | 员工点退出时，我方清理本地会话后跳转 `{ISC_PUBLIC}/isc_sso/logout?iscUserId=<用户ID>&redirect_uri=<urlencode(ORIGIN/hub/login)>`（外网 `sgid-sso` 则走 `?service=`），请将该回调纳入登出白名单 |
| 4 | **确认正式 ISC OAuth2 服务地址与端口** | 如 `http://cas.cq.sgcc.com.cn` 或 `http://25.64.71.208:80` | 确认浏览器访问地址（`DSH_ISC_PUBLIC_BASE`）与后端服务器直连地址（`DSH_ISC_BASE`）是否一致、是否启用 HTTPS |
| 5 | **确认返回形态与字段权限** | 确认 `response_type=token` 回调形式（`#access_token` 隐式或 `?ticket` 经 `accessToken` 换票），并确保 `profile` 返回 `iscAdCode` / `iscUserId` / `name` / `baseOrgId` | 平台底座已**同时原生兼容**隐式 `#access_token`、query `?ticket`（含 `accessToken` 返回 302 片段 / JSON / 表单文本三种形态） |

### 7.2 我方平台实际调用的 ISC 接口明细（供 ISC 运维核对策略）

1. **发起授权（浏览器 302）**：
   `GET {ISC_PUBLIC}/isc_sso/oauth2.0/authorize?response_type=token&client_id=<CLIENT_ID>&redirect_uri=<urlencode(ORIGIN/hub/oauth_callback)>&state=<随机防重放串>`
2. **票据换令牌（后端出站，仅回调返回 `?ticket=`/`?code=` 时触发）**：
   `POST/GET {ISC_BASE}/isc_sso/oauth2.0/accessToken`（参数：`client_id`、`code`、`redirect_uri`、`state`，可选 `client_secret`）
3. **查询实名档案（后端出站）**：
   `GET {ISC_BASE}/isc_sso/oauth2.0/profile?access_token=<access_token>`
4. **单点注销（浏览器 302）**：
   - 内网：`GET {ISC_PUBLIC}/isc_sso/logout?iscUserId=<iscUserId>&redirect_uri=<urlencode(ORIGIN/hub/login)>`
   - 外网（可选）：`GET http://id.sgcc.com.cn/sgid-sso/logout?service=<urlencode(ORIGIN/hub/login)>`

### 7.3 需要开通的网络方向（防火墙/安全组）

| 方向 | 源 → 目的 | 端口/协议 | 用途 |
| --- | --- | --- | --- |
| 浏览器侧 | 员工终端 → ISC 认证地址（如 `cas.cq.sgcc.com.cn` / `25.64.71.208`） | TCP 80/443 HTTP(S) | 跳转授权登录页、携票回调与单点注销 |
| 平台→ISC | 平台 Hub 宿主机/容器 → ISC 认证地址 | TCP 80/443 HTTP(S) | 后端服务端调用 `oauth2.0/accessToken` 与 `oauth2.0/profile` |

### 7.4 拿到 `client_id` 后的自查与一键切换

```bash
# 1. 探测 ISC OAuth2 authorize 是否已放行该 client_id 与 redirect_uri（HTTP 200/302 登录页为正常）
python tools/isc_probe.py oauth2 \
  --isc-base http://cas.cq.sgcc.com.cn \
  --client-id <ISC颁发的CLIENT_ID> \
  --callback <ORIGIN>/hub/oauth_callback
```

确认通过后，修改 `deploy/.env` 并重启 `core` 子栈即可零代码切换至正式路线 A：

```dotenv
DSH_IDP=isc
DSH_ISC_MODE=oauth2
DSH_PUBLIC_ORIGIN=<ORIGIN>
DSH_ISC_BASE=<ISC后端根地址，如 http://cas.cq.sgcc.com.cn>
DSH_ISC_PUBLIC_BASE=<ISC浏览器根地址，如 http://cas.cq.sgcc.com.cn>
DSH_ISC_CLIENT_ID=<ISC颁发的CLIENT_ID>
DSH_ISC_CLIENT_SECRET=
DSH_ISC_OAUTH_RESPONSE_TYPE=token
DSH_ISC_OAUTH_TOKEN_METHOD=auto
DSH_ISC_JIT_PROVISION=1
```

（若部分历史局点仍以 CAS 3.0 `service` 白名单接入而非 OAuth2 `client_id`，平台仍兼容保留 `DSH_ISC_MODE=cas_sso` + `/hub/cas_callback` 与 `python tools/isc_probe.py whitelist`。决策演进与红线见 [ADR 0007](adr/0007-isc-cas-real-integration.md)。）
