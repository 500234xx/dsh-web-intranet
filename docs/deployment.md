# 部署 dsh-web-intranet

一条命令在一台干净的 Linux + Docker 机器上启动整套系统。

## 步骤

```bash
cd deploy
cp .env.example .env
# 编辑 .env：对外地址 DSH_PUBLIC_ORIGIN、管理员账号密码等
docker compose up -d --build   # 构建镜像并启动 hub（唯一对外服务）
```

浏览器打开 `DSH_PUBLIC_ORIGIN`（默认 `http://127.0.0.1:8000`）即登录页。

## 试用组织者速览

拿一套新环境给人试用，按这个顺序走一遍：

1. **入口**：所有人走同一个地址（hub 唯一入口）；开发/演示模式是
   用户名密码登录，接 ISC 后是统一权限跳转。
2. **第一个管理员**：`.env` 里 `DSH_ADMIN_USER/DSH_ADMIN_PASSWORD`
   是种子账号；他登录后进 `DSH_PUBLIC_ORIGIN/services/platform/ops`
   （运营台），在「用户管理」里把其他人「设为管理员」。
3. **试用者路径**：登录 → 直接进自己的 DSH（首次拉起约几十秒）→
   能力由管理员在工具箱统一下发（实例每次启动按全员清单重放装齐，
   下架即回收；用户无自选/自装）；模型只有「深思/标准/疾速」三档。
4. **管理员日常**：运营台七组——工作台看在线与回收、用户管理设撤
   管理员、工具箱上下架（即全员生效/回收）、模型运营改档位映射
   （即时生效）、「测试」按钮逐档验通、数据运营分类查审计与用量、
   集成状态看服务健康。
5. **退出**：DSH 界面右下角「退出登录」；实例闲置自动停止，数据保留。
6. **重来一遍**：`docker compose down -v` 清卷重来（演示数据全在
   mock-isc 种子里，正式数据别用这招）。

## 组成部分

| 部分 | 位置 | 作用 |
|---|---|---|
| hub 容器 | `deploy/hub/` | JupyterHub：登录、会话、把 `/user/<用户名>/` 的请求（含 WebSocket）转给该用户的实例 |
| 实例容器 | `deploy/instance/` | 每用户一个容器，跑 DSH `0.2.2-rc.2`，由 DockerSpawner 创建 |
| 部署配置 | `deploy/.env` | 对外地址、管理员账号、实例资源上限、模型网关配置 |
| 模型网关 | `deploy/model-gateway/` | LiteLLM Proxy：唯一握着真实上游密钥的服务，给每个用户签发虚拟密钥 |
| 数据 | docker 卷 | `hub-data`（hub 的用户库和日志）+ `litellm-db-data`（虚拟密钥表）+ 每用户 `dsh-web-<用户名>`（DSH 数据和文件） |
| 工具箱货源 | `market-sync` 服务 | 一次性容器：把实例镜像里预打的可选 bundle tgz（含依赖闭包）发布进 verdaccio，幂等，跑完即退 |

浏览器只访问 hub 的端口；实例挂 `dsh-web-internal` + `egress` 两张网——internal 没有对外路由且只放行平台基础服务，egress 给出站路由、全放开（内网站点浏览走这里）。model-gateway 同样挂 egress，真实上游必须经它到达。

## 地址形状

- 平台页面：`/hub/...`（登录、登出）
- 用户的 DSH：`/user/<用户名>/`
- 未登录访问任何地址都会回到登录页；用户甲的地址只有甲自己能访问（实例里的代理按 hub 会话校验用户名）。

## 配置项（.env）

| 变量 | 说明 |
|---|---|
| `DSH_PUBLIC_ORIGIN` | 浏览器访问平台的完整地址（`http(s)://主机:端口`，不带路径）。实例用它计算 DSH 的 `--public-url` 和 `--trusted-host` |
| `DSH_PUBLIC_PORT` | compose 对外发布的端口 |
| `DSH_ADMIN_USER` / `DSH_ADMIN_PASSWORD` | 第一个管理员账号，hub 首次启动时创建 |
| `DSH_INSTANCE_IMAGE` | 实例镜像名，`docker compose build` 产出 |
| `DSH_INSTANCE_CPU_LIMIT` / `DSH_INSTANCE_MEM_LIMIT` | 每实例的 CPU 核数上限和内存上限 |
| `DSH_LLM_GATEWAY_URL` | 实例访问模型网关的地址（内网） |
| `LITELLM_MASTER_KEY` | 网关主密钥，只用于签发虚拟密钥；改成随机长串 |
| `LITELLM_DB_PASSWORD` | 虚拟密钥落库的 postgres 密码；改成随机长串。特殊字符由网关入口转义，直接填原始密码即可 |
| `LLM_UPSTREAM_BASE_URL` / `LLM_UPSTREAM_API_KEY` | 真实模型的 OpenAI 兼容地址和密钥，只进网关容器 |
| `LLM_MODELS` | 模型池列表（JSON：`id`/`name`/`upstream`/`contextWindow`）。改动后 `docker compose up -d` 重启，**已在运行的实例需重新拉起**（用户再进时自动重拉）才看到新列表 |
| `DSH_MODEL_TIERS` | 用户可见的模型档位（JSON：`id`/`name`/`default`/`contextWindow`），`default` 指向 `LLM_MODELS` 的池 id。实例只看到档位名，档位→池的映射在 `/ops` 模型页热改（存平台库 + litellm DB 部署，不重启网关） |
| `DSH_NET_ALLOW` | 实例出网放行名单（空格分隔的主机名/IP），在 hub、模型网关之外追加。实例需要访问的内网服务（如内部 git、文件服务）填这里 |

## 模型链路

用户实例里的 DSH 通过管理员补丁（实例启动时生成 `/tmp/dsh-admin.patch.yml`，
经 `dsh web --patch` 叠加；不碰用户自己的 `$DSH_HOME/cordis.patch.yml`，
主题/字号等设置跨重启保留）把 `intranet` 提供方指向模型网关并设为默认模型。密钥流向：

- hub 在拉起实例时向网关 `/key/generate` 签发一把该用户的虚拟密钥
  （存 `hub-data` 卷的 `llm-keys.json` 复用），注入实例环境 `DSH_MODEL_API_KEY`；
- 实例拿虚拟密钥调网关；网关用部署配置里的真实密钥转发到上游；
- 实例环境、补丁文件、智能体输出里都找不到真实密钥。

用户没有填写密钥的入口；改模型列表改 `.env` 的 `LLM_MODELS` 后
`docker compose up -d` 重启，运行中的实例在用户下次进入时自动重新拉起、看到新列表。

**模型分档**：实例模型选择器里出现的是 `DSH_MODEL_TIERS` 定义的档位
（如深思/标准/疾速），不是池模型原名。档位部署由 platform 经 litellm
管理 API 落 DB（`STORE_MODEL_IN_DB`），不进网关 config 文件——每个
档位始终只有一条部署，运营在 `/ops` 模型页改「档位→池」映射后
delete+new 热切换，审计有记录；platform 启动时按
平台库重放一次兜底。默认档位用部署 env `DSH_DEFAULT_MODEL` 指定。

## 实例安全边界（A3）

- **非 root**：容器入口以 root 起跑仅为修卷权限、做内核检查和配出网
  策略，随即 `setpriv` exec 降权到 `dsh` 用户（uid 由镜像分配）跑全部
  服务进程，容器内不留 root 进程；不使用特权
  模式，只加 `NET_ADMIN`（作用范围限实例自己的 netns）。
- **资源上限**：`DSH_INSTANCE_CPU_LIMIT` / `DSH_INSTANCE_MEM_LIMIT`
  决定每实例的 CPU 核数和内存上限（Docker HostConfig 层强制执行）。
- **命令沙箱**：智能体执行的命令由 DSH 的 Landlock 限制在工作区内。
  启动时检查宿主内核支持：
  - 完全不支持（内核 <5.13 或 LSM 未启用）：实例**拒绝启动**并输出
    明确报错——没有 Landlock 工作区写边界就不成立；
  - ABI 较旧（部分支持）：打出告警，工作区写限制仍然生效，其余
    能力按内核版本降级。Docker Desktop 的 VM 内核一般较新；
    部署到旧内核 Linux 前请确认 `landlock` ABI（实例日志有输出）。
- **网络分段**：实例同时挂 internal 和 egress。egress 提供默认路由，
  **出站全放开**——内网站点浏览和智能体联网工具都走这张网。internal
  没有对外路由，iptables 只放行平台基础服务（hub/verdaccio/网关/
  platform/supervision），保住实例间隔离：平台库、其他用户的容器、
  宿主网桥地址仍不可达。

## 日志

登录记录和实例启停记录写在持久卷的 `/srv/jupyterhub/logs/hub.log`（hub-data 卷），hub 容器重建后仍可查。DSH 侧日志在实例容器内 `/tmp/dsh.log`（容器存活期间可查）。

## 账号体系（ISC_SSO / mock-isc）

开发期账号体系用自带的模拟 ISC（`deploy/mock-isc/`）：按手册
实现 OAuth2 三步（authorize→ticket→accessToken→profile）+
登录页 + 启动时按原报文推组织/用户到 `/api/idp/sync`。
`.env` 里 `DSH_IDP=isc` + `DSH_ISC_BASE=http://mock-isc:9100` +
`DSH_ISC_PUBLIC_BASE=http://127.0.0.1:9100` + client_id/secret
即启用。模拟账号 admin/zonghe/yewu1/yewu2（密码在 `.env` 对应
种子数据里），管理页 `http://127.0.0.1:9100/admin` 可增删
用户和组织——每次改动立刻按推送模型打到 `/api/idp/sync`。

**授权是平台自己的数据**：`DSH_PLATFORM_ADMINS=<逗号分隔用户名>`
种子首个管理员，之后谁是管理员（platform-admin，拥有全部
管理权限）由 `/ops` 的「角色与授权」维护，其余都是普通用户。
ISC 不替 DSH 建角色。

## 运营台（/ops）

`/services/platform/ops`（浏览器经 hub 代理到达，实例直连时
`/ops`），仅 platform-admin 可进。分区块：

- **集成状态**：platform-db / hub / supervision / model-gateway /
  verdaccio / ISC 的可达性探测，异常项查对应容器日志；
- **实例监控**：在线实例列表 + 「停止实例」强制下线该用户
  （走 hub `DELETE /users/{name}/servers/`，记 `instance_stop`）；
- **用户管理**：台账 + 「设为管理员 / 撤销管理员」（platform-admin，
  记 `permission_change`；撤销立即失去 /ops）；
- **服务接入**：`platform_services` 表是场景服务的接入登记处
  （supervision 是第一个注册户）。注册发一次性令牌给服务容器 env；
  hub 启动时拉注册表完成代理路由/访问 scope/服务角色接线，实例
  启动时经 `DSH_SERVICE_URLS` 自动放行 internal 网——接新服务：
  改表 → 服务容器带上令牌 → 重启 hub（记 `service_register/revoke`）；
- **操作审计**：`action_log` 追加日志查询，管理员操作和用户操作
  都在同一张表里（操作人即 actor）。

预装只剩 `DSH_PLUGINS` 全员通道（镜像层，见 docs/plugins.md）；
圈选式规则（按公司/部门路径/层级/名单）已随 F7 下线。命令和网址
记在平台的追加日志里，不记对话原文、密码和表单内容。

## 离线部署与备份

**离线部署**（目标机没公网、没内网 registry）：

```bash
cd deploy
./offline-export.sh            # 产出 offline-dist/dsh-web-images-<ts>.tar
# tar 拷到目标机后：
docker load -i dsh-web-images-*.tar
cp .env.example .env           # 按目标机改 DSH_PUBLIC_ORIGIN 等
docker compose up -d
```

注意两件 tar 之外的东西：插件包在 `verdaccio-data` 卷里
（离线机要用 `backup.sh` 产物恢复，或逐包重新 publish）；
实例镜像标签以 `.env` 的 `DSH_INSTANCE_IMAGE` 为准，
换标签要 hub 重建配置同步改。

**备份**：

```bash
cd deploy
./backup.sh [输出目录]         # 默认 ./backups/<时间戳>
```

产物：两个 PG 库的逻辑导出（`platform-db.sql`、`litellm-db.sql`）
+ 全部 docker 卷的 tar（`dsh-web_*` 编排卷和 `dsh-web-<用户名>`
用户数据卷）。恢复：sql 用 `psql` 灌回对应库；卷 tar 建同名空卷后
`docker run --rm -v <vol>:/data -v <备份目录>:/b alpine tar -C /data -xzf /b/vol-<vol>.tar.gz`。
试运行期建议加到 cron 每日跑。

## 换成门户登录

"验证用户身份"是独立的一层：`deploy/hub/intranet_auth.py` 的
`IntranetAuthenticator`（目前是本地用户名+密码）。

对接门户时：

1. 换 `deploy/hub/jupyterhub_config.py` 里的 `c.JupyterHub.authenticator_class`
   为门户对应的 Authenticator（OAuth、LDAP 等都有现成实现）。
2. 保证新认证返回的**用户名与原来一致**：每用户数据卷按用户名命名
   （`dsh-web-<用户名>`），用户名不变则所有数据不用迁移。
3. `IntranetAuthenticator._bootstrap_admin` 建初始管理员的逻辑可删掉或保留。

除认证层外不需要改其他代码。

### 切换 ISC（统一权限）验收清单

接真 ISC 时逐步过，每步看到对应现象才算过（详细设计见
`docs/architecture.md`「接统一权限平台的切换路线」）：

| 步 | 动作 | 该看到 |
|---|---|---|
| 1 | 交接入申请单（系统名/地址/管理员/邮箱） | 权限管理员回执：平台地址、统一认证地址、接口地址、`client_id`、加密 key、签名 key |
| 2 | `.env` 四项：`DSH_IDP=isc` + `DSH_ISC_BASE`（hub 容器内可达）+ `DSH_ISC_PUBLIC_BASE`（浏览器可达）+ `DSH_ISC_CLIENT_ID/SECRET`；注释掉 `DSH_OIDC_*` | 重启后 `/hub/login` 直接跳 ISC 登录页 |
| 3 | 向对方报回调：`http://<正式入口>/hub/oauth_callback` 进 redirect 白名单 | 对方确认入单；地址定了不改，改要走变更 |
| 4 | `docker compose up -d hub platform` | hub 日志出现 IscAuthenticator；platform 健康墙全绿 |
| 5 | 权限方推名录（或我方拉）打到 `POST /api/idp/sync`（`Authorization: token $DSH_PLATFORM_API_TOKEN`，原报文形态） | `/ops`「ISC 同步」页落地表计数 > 0、事件在列 |
| 6 | 用 ISC 账号登录一次 | 三步跳转（authorize→accessToken→profile）回平台，直接进自己的 DSH；/ops「用户台账」出现该人及部门路径 |
| 7 | 种子管理员 `DSH_PLATFORM_ADMINS` 重启生效 | /ops 用户台账给他人「设为管理员」可用 |
| 8 | `GET /api/idp/user_groups/<登录名>`（服务令牌） | 只吐 `platform-admin` 等角色组名（组名即角色名） |
| 9 | ISC 侧停用一个测试账号并推送 | 该账号立即不能登录、实例停止；/ops 用户台账状态同步 |
| 10 | 收尾：hub 库清理本地试用账号、`.env` 删 `DSH_ADMIN_*` | 旧账号登录被拒；管理员全部来自 ISC 名录 |

mock-isc 定位注记：`deploy/mock-isc` 是**开发联调模拟**——实现
OAuth2 三步 + 启动推种子 + 管理台增删（推送原报文），与真 ISC 同构；
它不模拟 ISC 的角色审批体系（授权平台自管二元角色，见
`docs/specs/platform.md` 账号系统节），组织树为固定种子，正式名录
以真 ISC 推送覆盖。

## 管理员管账号

管理员登录后进 `/hub/authorize`（在 NativeAuthenticator 自带授权页上加了
"新建用户"表单）。页面上能做的事：

- **新建账号**：填用户名和初始密码，账号立刻可用（系统不开放自助注册，
  `/hub/signup` 返回 404，没建过号的人不能登录）。
- **停用/启用**（Authorize/Unauthorize）：停用一个账号会**立刻**停掉它的
  实例、让已登录的浏览器失效（轮换 cookie_id 并删掉全部 api_tokens）、
  拒绝再登录；数据卷原样保留，重新启用后登录看到原来的数据。管理员的
  授权不可翻转，防止把自己锁在门外。
- **重置密码**（Change password）：改后旧密码失效。注意重置密码天然
  等于能以该用户身份登录——这是密码重置的固有能力（管理员本来就
  控制宿主机、数据卷和 hub 数据库，物理上总能看到全部数据）；
  "看不到别人对话和文件"指的是**页面接口层面**（服务端 403/404），
  不承诺挡住有主机权限的管理员。hub 访问日志记录每次改密请求（URI/用户名/IP，非独立审计条目）。

管理员同时有自己的 DSH；管理账号用的是自建 `platform-admin` 角色而不是
JupyterHub 内置 `admin` 角色——后者含 `access:servers`，能进任何人的
实例。管理员看不到、也打不开其他用户的对话和文件（服务端返回 403/404）。
启动时会撤销历史遗留的 admin 角色授予和 `users.admin` 标志位。

注意：JupyterHub 自带的 `/hub/admin` 页面对 platform-admin 不可见
（需要 `admin-ui` scope，刻意没给）；即使可见，那里 "Add Users"
建的账号没有密码、登不进系统。建号请走 `/hub/authorize` 的表单。

## 平台后端（P1）

`platform`（FastAPI）是所有实例共用的后端内核：身份/组名契约、
预装、审计、实例治理、插件索引；督办场景在独立的 `supervision`
服务（`deploy/supervision`，`/services/supervision` 代理）里；
库是独立的 `platform-db`（postgres，`platform-db-data` 持久卷，启动时
`alembic upgrade head` 自动迁移）。平台注册为 JupyterHub service：
浏览器经 `/services/platform/*` 代理访问，OAuth（`service-platform`
客户端）证明"人在页面"后平台签发自己的会话 cookie；实例内部用
`JUPYTERHUB_API_TOKEN` 直连 `http://platform:8000`，平台拿令牌回查
hub `/api/user` 得到属主——返回里 `source` 区分 `browser`/`instance`，
自报用户名或伪造 cookie 一律无效。实例 internal 分段默认放行 `platform`。
所有用户经重定义的 `user` 角色获得 `access:services!service=platform`。

平台管理员 = hub 里有 `platform-admin` 角色的人（平台拿 service
token 回查，不另存名单）。部门/角色管理走 supervision 的
`/api/admin/*` 接口（建/改名/停用部门、用户所属部门、部门三类角色
——部门管理员/负责人/分管领导、主要负责人和督办专责），管理动作
只接受"人在页面"的来源；组织架构查询对实例内部也开放（`/api/org`、
`/api/users/<name>/org`）。被停用的用户保留在历史数据里但不能再
被选为新角色（平台经 hub 的 `/hub/api-ext/users` 拿授权状态）。

## 平台工具通道（P3）

平台在 `/mcp` 暴露一个 streamable-http JSON-RPC 端点，向智能体下发
工具（当前一个：`whoami`，回实例令牌属主的用户名）。每个实例启动
时 `dsh-web-mcp` 插件（管理补丁挂载）用 `mcpManager.register()`
登记该服务，鉴权头是实例自己的 `JUPYTERHUB_API_TOKEN`——平台回查
hub 认定调用者，因此 `whoami` 在谁的实例里就答谁。工具在智能体侧
名为 `mcp__platform__<工具名>`；插件的 apply 会等 `mcpManager`
报 `connected` 再放行启动（MCP 探测是异步的，不等的话 headless
一发即跑时工具还没注册）。headless profile 不内置 `mcp-manager`，
`start.sh` 给它单独生成 `/tmp/dsh-headless.patch.yml` 补挂（web
profile 自带，再 insert 会报重复 id）。注册走 `register()` 而非
`Config.servers`；用户写进任何更低层的 `servers` 条目
都在解析时被 admin `--patch` 的 `servers: {}` 整体遮蔽，
进不了生效配置——通道归部署管。

往通道里加平台工具：在 `deploy/platform/app/main.py` 的
`_MCP_TOOLS` 里加工具声明（名字/描述/参数 JSON Schema），并在
`mcp()` 的 `tools/call` 分支里加实现。注意 MCP 客户端只在连接时
`tools/list`（服务端声明 `tools.listChanged: false`），所以新
工具要实例重连/重启后才会出现在工具列表里；用户侧的
`mcp-manager.config.servers` 被 admin `--patch` 在最高配置层钉成
`{}`（Settings 拒写被更高层覆盖的键、用户层 patch 条目解析时
被遮蔽），用户自己加不了 MCP 服务。

## 空闲回收

实例在"浏览器关了、也没有智能体任务在跑"的状态超过 `DSH_IDLE_TIMEOUT`
（默认 1800s）后被 jupyterhub-idle-culler 停掉；用户再进时自动拉起，
会话、设置和文件都在（持久卷）。

- **浏览器开着就算活跃**：页面有请求活动（含最小化/后台标签页），
  实例不会被回收。标签页被浏览器休眠、连接断开则按"已关闭"处理。
- **任务在跑不回收**：实例里的 `dsh-web-activity` 插件（随 `dsh web`
  的管理补丁挂载）发现 `ctx.agents` 有 agent 处于 running 时，向
  `JUPYTERHUB_ACTIVITY_URL` 上报活动；任务结束、停止上报后才计空闲。
  DSH 的 bash 工具命令在 agent 任务内执行，长命令天然算忙。
- **终端页手动开的前台进程不算忙**：`ctx.terminals` 服务在隔离子
  上下文中，插件层不可达；用户在终端页自己跑的长进程不会阻止回收
  ——这是 A5 的实现取舍，注意别让重要任务只跑在手动终端里。
- `DSH_IDLE_TIMEOUT` 必须大于 `DSH_ACTIVITY_INTERVAL`（活动采样
  间隔，默认 300s），否则 hub 启动直接报错——回收判断用的是采样
  到的 last_activity，不比间隔大会误收活跃实例。
- **浏览器画面栈另有一层回收**：Chrome+Xvfb+noVNC 按需拉起后，
  所有连接（noVNC 画面、CDP）断开超过 `DSH_BROWSER_IDLE_MS`
  （默认 900000=15min，0=不回收）由 `browser-gate` 停掉；playwright-mcp
  常驻不在此列，下次浏览器调用经 gate 自动重拉。这层回收在实例内部，
  与实例级 `DSH_IDLE_TIMEOUT` 独立。

## 实例停了页面自己恢复

实例被空闲回收或容器意外删除后，开着的 DSH 页面不用手动刷新即可
回到 DSH；登录过期的用户先被带回登录页，登录后继续。机制分两层：

- **看门狗**（实例侧）：`dsh-web-recover` 插件经 `dsh web` 的管理
  补丁挂载，订阅 `webserver/index-inject` 往每个页面注入一段脚本，
  每 4s 用 GET 请求 `/hub/user/<name>/`（hub 该路由只实现了 GET，
  HEAD 会 405）并中止超时 8s——实例死而路由未撤时该请求卡住，
  看门狗只显示"实例已停止，正在重新启动…"蒙层继续轮询；一旦
  请求落到 hub（not_running/spawn-pending/login 之一），页面
  导航到该落点。
- **自动拉起**（hub 侧）：`c.JupyterHub.implicit_spawn_seconds = 4`
  让"server not running"页在 4 秒后自动点 Launch，进 spawn-pending
  等就绪后自动回到 `/user/<name>/`。hub 发现容器消失靠
  `Spawner.poll_interval`（JupyterHub 默认 30s，未单独配置），
  加上看门狗 4s 轮询就是恢复前的等待量级。
- 恢复后会话、设置、文件完整保留（持久卷）；正在跑的 agent 任务
  随容器消失不会续跑。

## 预装插件

预装集合由 `.env` 的 `DSH_PLUGINS` 名单决定（空格分隔的目录名，
未设置时默认 `dsh-web-sample dsh-web-supervision`，显式置空表示不预装）；名单里的
每项是镜像 `/opt/dsh-plugins/` 下的插件目录，由 `start.sh` 在每个
用户实例启动时 `dsh plugin add` 进该实例的 profile（安装记录与
卸载逻辑见 [plugins.md](plugins.md)）。当前自带两个：`dsh-web-sample` 示例插件（左栏入口 + 主区面板 +
需登录的 `/api/dsh-web-sample/ping` 路由，作为插件载体模板）和
`dsh-web-supervision` 督办插件（见下节）；其后端是独立的
`supervision` 服务（`deploy/supervision`，`/services/supervision`
代理，会话复用平台签发的 cookie），与 platform 内核平级。

## 督办（S1）

- **入口**：侧栏"督办"→ 督办页面；类别按区块折叠展示任务表，
  点行原地展开详情；督办专责有"新建任务"侧边面板。
- **数据**：类别配置和任务都在平台库（`sup_categories`/`sup_tasks`）；
  出厂预置"周月会部署任务"（流程图审批链写在 config JSON 里，
  不是代码分支）。编号 = `<类别码>-<年>-<流水号4位>`，流水号按
  类别递增。
- **权限**：可见范围由 supervision 后端按身份过滤（督办专责全见；部门
  管理员/负责人看本部门任务；执行人看自己；任务上写着的牵头
  领导/下达领导/主要负责人能看）。建任务、取部门带出名单仅
  督办专责（`platform_roles` 的 `inspector`，经
`PUT /api/admin/org/inspectors` 登记）。
- **接口**：`GET/POST /api/supervision/*`（categories、me、depts、
  tasks、tasks/<id>、todos、tasks/<id>/accept、steps/<id>）；
  插件宿主侧按实例令牌代理只读路径（直连
  `http://supervision:8000`），写操作浏览器走
  `/services/supervision/...` 直连。选定责任部门后自动带出部门
  管理员/负责人/分管领导（默认牵头领导）和主要负责人，可改。
- **落实生效（S2）**：任务下发先进 `accept_fill` 环节——出现在
  责任部门部门管理员的"待办"；他填执行人/完成标准/完成时限/
  反馈频率提交后，按类别 `config.accept.approvers` 生成步骤
  （角色名解析到任务上的同名字段，相邻同人合并为一步），逐级
  审批；退回带意见回到落实人、可改后重提交（步骤记 round）。
  全部通过后任务 `stage=active` 生效。审批机制是通用的：
  填报、完成、变更环节复用 `sup_steps` 同一套流转。
- **写操作边界**：建任务/落实/审批/填报只认 browser 会话，
  经插件代理或实例令牌发起的写调用一律 403（智能体通道
  是只读的）。页面无会话时 supervision 的 `/oauth_login`
  转去平台完成认证再回页。
- **周期填报（S3）**：supervision 内 APScheduler 每天跑一次周期任务
  `_run_report_cycle`——到类别 `config.report.gen_day`（默认周一）
  给每条生效任务生成本期填报（`(task_id, period_start)` 唯一，
  重跑/重启不重复），过了 `due_day`（默认周五）还没提交的标
  `late`（未按时反馈，督办专责按 `?late=1` 可查）。执行人原地
  填报完成状态/完成情况/形象进度（"延期"必填延期情况），提交
  后按 `config.report.weekly.approvers` 逐级审批（复用 S2 的
  `sup_steps`，stage=`report`）；退回回到执行人可重提交。
  `DSH_SUPERVISION_TEST_HOOKS=1` 时挂 `POST /api/supervision/_cycle`
  （仅平台管理员）供测试拨动时间；compose 默认不开，e2e 环境
  在 `deploy/.env` 里显式置 1，正式部署保持置空。
- **完成销项（S4）**：填报"已完成"并通过周期审批后，按类别
  `config.completion` 开销项步骤——`approver`/`approvers` 为
  审批链，`read` 为查阅对象（进对方"待阅"不卡流程，阅后消失）。
  `completion.score` 为真时最后一步审批必须给评分档
  （优秀/良好/合格/未完成）：未完成 → 任务回推进中，下周期
  继续填报；其余 → 任务 `stage=archived` 归档、不再生成填报、
  仍可查看。销项链任一步"退回"会把该期填报重新置 open 交还
  执行人重提，同轮其余 pending 审批步作废（`voided`）。
- **类别配置（S5）**：督办专责在面板"类别管理"建/改/停用
  类别。配置规范化：`columns`（列显隐）/`required`（建单必填，
  流程必需字段强制在列）/`sources`（upload/sheet/manual/dept）
  /`levels`（分类层级，`field:"dept"` 级由责任部门带出）/
  `custom_fields`（text/number/date/select/user/dept，可必填）
  /各环节 `steps: [{role, kind}]`（kind=approve 卡流程、read
  只阅不卡）。任务建单时快照落实链，周期生成时快照填报链
  （`step_cfgs`/`comp_cfgs`），配置改动不影响在途。季度按
  季末月生成。校验：steps 非 dict→400、weekly 限 1..7、
  due 不早于 gen、period kind 去重、periods 至少一条、
  score 需审批步。停用类别在办任务继续出填报。
- **多责任部门（S7）**：`dept_ids` 多选/`all_depts` 各部门——
  每部门一条线（`sup_task_depts`）独立落实/填报/审批/销项；
  `assist_dept_ids` 配合部门只查看+补充本部门进展
  （POST /tasks/{id}/notes，不走审批）。全部责任线归档任务
  才归档。角色按线解析：线上空缺部门角色回落 dept_roles，
  不回落任务级字段。
- **出厂预置（S8）**：启动幂等补齐六个类别——周月会部署
  （ZYH）、年度目标（NDMB）、"1388"（A1388）、"235"（A235）、
  月度目标（YDMB）、领导指示批示（LDZS）；已有同名/同码
  跳过不覆盖。`完成标准`/`配合部门` 为内置字段。
- **变更和延期申请（S9）**：执行人对本部门线提完成标准/
  完成时限变更（`POST /tasks/{id}/changes`，理由必填）→ 走
  类别 `change.steps` 审批；批过即生效（线字段+主责任线镜像
  任务字段），退回终止。同线一个在途。`sup_steps.report_id`
  为多态父级 id（change 环节存变更 id）。
- **部门自行申报（S10）**：`sources` 含 `dept` 的类别（如月度
  目标任务），部门管理员可申报本部门任务（唯一责任部门、
  不带配合部门），记 `self_declared` 直接进落实审批。主要负责
  人在落实审批时可指定不纳入督办（`included=false`，默认
  纳入）；未纳入任务仍可填报/审批、详情有标记、列表按
  `?included=0` 过滤——只是不进总览统计（S13/S14 按此过滤）。
- **台账导入（S11）**：`sources` 含 `sheet` 的类别头部出现
  "台账导入"。专责上传 Excel → 平台规整（`xlsx_norm`：合并
  单元格回填、跳标题行、去隐藏列、纯数字日期转 ISO、0~1
  小数进度转百分数）存 `sup_imports.normalized` → 专责实例
  里的智能体经插件代理 `GET/POST /import?id=` 读表并交回
  候选任务表 → 专责在页面增删改后"确认导入"才逐条建任务
  （一格多部门拆多责任线），台账已有完成情况补一条
  `period_kind='import'` 的已完成填报当最近一期进展。
  上传/确认/作废只认 browser 专责；读和交候选专责实例会话
  亦可。确认前不产生任何任务。
- **文件识别（S12）**：`sources` 含 `upload` 的类别头部出现
  "文件识别"。专责上传 Word/PDF → 平台文档模块
  （`doc_extract`，MarkItDown）转文本存 `sup_imports`，扫描件
  等转不出文字 422 明确提示 → 智能体同样经
  `GET/POST /import?id=` 读文本交候选（交办时间/建议部门）→
  专责在同一候选表增删改后确认入库。识别协议写成插件预装
  技能 `skills/sup-doc-import`。
- **总览与角标（S13）**：`GET /stats` 按当前用户可见范围算
  六个数（在办/到期周·月/超期/本周应办/待办/待阅，
  `included=false` 不计）+ 点击过滤 id 集 + 各启用类别本期
  上报率（各责任线最新一期填报已提交/全部）。面板顶部数字
  条点击筛选、类别/部门/状态筛选行、类别头上报率、待办
  勾选"批量通过"（前端逐条走步骤端点）、侧边栏
  督办入口图标右上角未办数角标 20s 轮询（`sidebar.toggle.badge`
  是全局单例槽、被 settings-general 占用，故挂自家图标）。
- **图表区（S14）**：面板底部"图表"默认折叠，展开才调
  `GET /charts`（可见范围、未纳入不计）。部门承办数/办结率
  柱线双轴、类别占比饼图、近 12 周应办结/按时办结折线、
  本月到期日历（自绘月网格，点日出任务清单）。ECharts 按需
  打包进插件 bundle，文本色跟随 DSH 主题变量。
- **领导追加要求（S15）**：牵头领导/下达领导/主要负责人
  （含线牵头领导）在可见任务上 `POST /tasks/{id}/directives`
  追加最新要求 → 未知晓前挂专责待办（`directive`），专责
  `POST /directives/{id}/ack` 知晓即消；详情 `directives`
  留历次记录，执行人填报横幅带最新一条。
- **智能体工具（S16）**：平台 /mcp 暴露
  `sup_tasks`/`sup_task_detail`/`sup_todos` 只读 +
  `sup_report_draft`（仅执行人可写草稿）；无提交/审批/
  评分工具——责任动作只认浏览器会话。填报页"让智能体
  起草"开预填会话，草稿 `sup_reports.draft` 回显进表单，
  提交后清空。
- **填报质检与考核（S17）**：提交填报后平台后端经模型网关
  （`DSH_LLM_GATEWAY_URL`+`LITELLM_MASTER_KEY`，不经实例）
  出质检判定写 `sup_report_checks`——只给专责看；坏填报进
  `GET /attention`"需要关注"；模型失败/超时提交照常。
  专责 `POST /tasks/{id}/assess` 发起考核（说明+佐证 base64），
  类别 `assess.steps` 定审批链，预置空链录入即归档。
- **相似任务关联（S18）**：新任务入库时平台后端调模型与
  在办任务比对（限在办+最近100控规模；失败不挡入库），
  候选写 `sup_similar`(pending)；专责 confirm/dismiss 或
  手工 `POST /links` 绑定、`DELETE` 解除。详情 `links`
  带对方最新进展供填报"引用"；绑定不自动同步。
- **月报（S19）**：模板 `sup_mreport_templates`（正文章节+
  附表）；`POST /mreport/issues` 发起某月一期→每部门一份
  `sup_mreports`：附表自动填当月最新进展、首章统计句平台
  直算。编辑锁一人（POST /lock），PUT 存正文+附表，
  /draft 供智能体写 sections，负责人 /submit 提交、专责
  action=reject 退回；/plan-tasks 把本月工作计划转下月
  dept 申报候选。
