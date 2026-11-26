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
3. **试用者路径**：登录 → 直接进自己的 DSH（首次拉起约几十秒，自带默认工作区与左侧四大固定入口：**对话 / 资料库 / 工具箱 / 个人设置**，加上所属组织已授权的业务应用）→
   新对话首屏可点选「公文拟稿专员」「汇报 PPT 专家」「资料库问答顾问」等**数字员工**（不选则默认「通用助手」）；
   在「资料库」在线协同编辑文档、查阅「公文与 PPT 母版库」（支持一键「用它起草」或「复制到我的资料」）或预览办公附件；
   在「工具箱」逛「能力广场」或进「我的工坊」0 秒热组装个人数字员工并一键申请审核上架；
   全平台统一收敛为唯一逻辑模型「信通千问」（`dsh-default`），员工免选模型与思考开关。
4. **管理员日常**：运营台（`/services/platform/ops`）六大治理板块——
   **1. 运行概览**（在线/闲置实例与一键回收、核心组件与场景健康墙）、
   **2. 用户与实例**（ISC 四级组织路径、管理员授权、强制停实例）、
   **3. 能力目录与组织授权**（业务应用/数字员工/技能/MCP 四类包上架、ISC 组织子树授权、工坊上架审核队列与一键封禁）、
   **4. 安全与出站白名单**（默认拒绝下的出站 `IP / CIDR / 域名:端口` 白名单动态维护）、
   **5. 静态合规审计中心**（按组织子树/数字员工/工具过滤会话轨迹、查看受控无头浏览器红框关键帧胶片与导出 CSV）、
   **6. 唯一模型网关配置**（多上游池维护、主备一键热切与真发探测）；侧栏底部可返回个人工作台或退出登录。
5. **退出与重启实例**：员工在侧栏身份片 → 账户页可点「重启我的实例」或「退出登录」；实例闲置 30 分钟自动停止，数据保留。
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

浏览器只访问 hub 的端口；实例挂 `dsh-web-internal` + `egress` 两张网——两张网的出站流量均实施 **默认拒绝（Default Deny）**，仅放行环回、DNS、平台核心服务（`hub`、`platform`、`verdaccio`、`model-gateway`）、`DSH_SEED_SERVICES` 已注册业务服务以及 `/ops`「安全与出站白名单」显式登记的内网目标。model-gateway 同样挂 egress，真实上游必须经它到达。

## 地址形状

- 平台页面：`/hub/...`（登录、登出）
- 用户的 DSH：`/user/<用户名>/`
- 未登录访问任何地址都会回到登录页；用户甲的地址只有甲自己能访问（实例里的代理按 hub 会话校验用户名）。

## 公网入口与迁移预案（未执行）

2026-11-24 实机测量。当前公网入口只有笔记本上的 Tailscale Funnel：

- `https://<笔记本>.ts.net:8443` → hub `127.0.0.1:8000`
- `https://<笔记本>.ts.net:10000` → mock-ISC `127.0.0.1:9100`

| 路径 | 实测 |
|---|---|
| hub 本机 `/hub/health` | 1.5 ms |
| 同 LAN `192.168.3.64:8000` | 59 ms |
| 公网 funnel | TLS 握手 1.3–2.7 s，TTFB 1.9–3.2 s |
| 笔记本最近 DERP | Nuremberg 190 ms（公网 IP 在国内） |

结论：实例资源不是瓶颈（限额 2 核/4 GiB，实测 CPU <1%、内存 0.44–0.85 GiB）；
卡顿来自公网经海外入口 + 海外 DERP 绕行，每个请求多付 2–3 s。

### 候选入口与实测约束

| 方案 | 延迟/吞吐 | 前置条件 | 风险 |
|---|---|---|---|
| A. 阿里云 ECS（`39.107.241.12`，cn-beijing）直连反代 | 国内直连最好 | 磁盘清出 ≥10G；ECS 出网实测仅 **0.39 MB/s（约 3 Mbps）**，需升带宽；安全组开 80/443；Cloudflare 加 A 记录（需 API Token 或控制台） | 需改 ECS 与 DNS，属正式变更 |
| B. 家庭公网 IP + 端口映射 | 家宽上行实测 **3.0 MB/s**，同城低延迟 | 路由器端口映射、运营商放行、DDNS | 暴露家庭地址；动态 IP |
| C. Cloudflare Tunnel 直连笔记本 | 笔记本到 Cloudflare 落在 **LAX**，现有 ECS 隧道 TTFB 约 1.5 s | 仅需 `cert.pem` 做 `tunnel route dns` | 预计不比 funnel 明显改善 |
| D. 维持 Funnel | 2–3 s/请求 | 无 | 已是现状 |

### 切换步骤（方案 A，未执行）

0. **运维前置（需确认）**
   - 清 `mihomo` 容器日志（当前 26 G，容器已 exited），并在
     `/etc/docker/daemon.json` 配 `log-opts`（`max-size`/`max-file`）后重启 docker；
     `journalctl --vacuum-size=200M` 回收 864 M 日志；目标剩余 ≥10 G。
   - 阿里云控制台：升公网带宽到 ≥10 Mbps；安全组放行 80/443（沿用双端口则加 10000）。
   - Cloudflare 加两条 A 记录：`dsh.500234.cn`、`isc.500234.cn` → `39.107.241.12`。
1. ECS 装 nginx + certbot（HTTP-01 需 80；若 Cloudflare 代理终止 TLS，
   源站可只走 HTTP）。
2. 笔记本 → ECS 建反向隧道（autossh + systemd + 专用 SSH key）：
   本地 `8000` → ECS `127.0.0.1:18000`；本地 `9100` → ECS `127.0.0.1:18001`。
3. ECS nginx vhost：`dsh.500234.cn` → `127.0.0.1:18000`；
   `isc.500234.cn` → `127.0.0.1:18001`。
4. 笔记本 `.env`：
   `DSH_PUBLIC_ORIGIN=https://dsh.500234.cn`、
   `DSH_ISC_PUBLIC_BASE=https://isc.500234.cn`。
5. 重启 hub / platform / mock-isc / supervision，并重拉用户实例。
6. 验收：外网 `/hub/login` 302 → ISC、ISC 登录页 200、TTFB <300 ms、
   首页包下载 ≥1 MB/s；OAuth 全链、实例页、工具箱、督办面板各走一遍。
7. 观察 24 h 再关 Funnel；回滚 = 改回 `.env` 两行 + 重启（Funnel 配置保留）。

注意：Cloudflare 代理模式单文件上限 100 MB、WebSocket 可用；DNS-only 模式
需在 ECS 配 Let's Encrypt 证书，两种模式的验收项不同。

### 待确认

- 阿里云带宽升到多少（≥10 Mbps 的预算）。
- 谁能加 Cloudflare A 记录（API Token 还是控制台）。
- 是否允许清 `mihomo` 的 26 G 日志。
- 切换窗口（实例会重启，建议低峰）。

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
| `DSH_MODEL_TIERS` | 员工侧唯一逻辑模型定义（JSON，默认收敛为单条 `dsh-default`「信通千问」），`default` 指向 `LLM_MODELS` 的主模型 id；主备模型映射在 `/ops`「唯一模型网关配置」页一键热切（存平台库 + litellm DB 部署，不重启网关） |
| `DSH_BROWSER_IDLE_MS` | 受控无头 Chromium 闲置自动回收毫秒数（默认 `120000` 即 2 分钟） |
| `DSH_SEED_SERVICES` | 场景服务接入注册表（JSON：name/url/token）：hub 据此生成代理、iptables 放行与实例内 `DSH_SERVICE_URLS`。内网服务（如内部 git）要进实例放行，也可在 `/ops`「安全与出站白名单」动态登记 |

## 模型链路

用户实例里的 DSH 通过管理员补丁（实例启动时生成 `/tmp/dsh-admin.patch.yml`，
经 `dsh web --patch` 叠加；不碰用户自己的 `$DSH_HOME/cordis.patch.yml`，
主题/字号等设置跨重启保留）把 `intranet` 提供方指向模型网关，固定绑定唯一逻辑模型 `dsh-default`（「信通千问」），并对员工隐藏模型与思考开关。密钥流向：

- hub 在拉起实例时向网关 `/key/generate` 签发一把该用户的虚拟密钥
  （存 `hub-data` 卷的 `llm-keys.json` 复用），注入实例环境 `DSH_MODEL_API_KEY`；
- 实例拿虚拟密钥调网关；网关用部署配置里的真实密钥转发到上游；
- 实例环境、补丁文件、智能体输出里都找不到真实密钥。

用户没有填写密钥的入口；运营管理员可在 `/ops`「唯一模型网关配置」页动态增删多上游池模型、配置主用与热备模型并执行一键主备热切换（同时由 platform 在 LiteLLM DB 自动同步兼容内部调用别名，保证平台与业务场景无感平滑切换）。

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
- **双网出站默认拒绝（Default Deny）**：实例同时挂 `internal` 和 `egress`，`start.sh` 在容器网络命名空间内通过 `iptables` 对双网出站默认 `REJECT`，仅放行环回、DNS、平台基础服务（`hub` / `verdaccio` / `model-gateway` / `platform`）、`DSH_SEED_SERVICES` 登记的场景服务以及 `/api/instance/egress-whitelist` 下发的白名单条目；平台数据库、其他用户的容器、宿主网桥与未登记外网/内网主机一律不可达。

## 日志

登录记录和实例启停记录写在持久卷的 `/srv/jupyterhub/logs/hub.log`（hub-data 卷），hub 容器重建后仍可查。DSH 侧日志在实例容器内 `/tmp/dsh.log`（容器存活期间可查）。

## 账号体系（ISC_SSO / mock-isc）

开发期账号体系用自带的模拟 ISC（`deploy/mock-isc/`）：按手册
实现 OAuth2 三步（authorize→ticket→accessToken→profile）+
登录页 + 启动时按原报文推组织/用户到 `/api/idp/sync`。
`.env` 里 `DSH_IDP=isc` + `DSH_ISC_BASE=http://mock-isc:9100` +
`DSH_ISC_PUBLIC_BASE=http://127.0.0.1:9100` + client_id/secret
即启用。模拟 ISC 预置信息通信分公司与兄弟单位共 14 个试用账号（如平台管理员 `dengjunlin`、公司领导 `heyingchun`/`hechuang`/`huangzhengjie`、业务与部门人员 `yikedeng`/`lidehui`/`liwenxin`/`liyou`/`shenzhenghua`、跨单位隔离验证账号 `chengxiao` 等，统一口令 `Cqep.1234`，名单见 `deploy/mock-isc/app.py`），管理页
`http://127.0.0.1:9100/admin` 可增删
用户和组织——每次改动立刻按推送模型打到 `/api/idp/sync`。

**授权是平台自己的数据**：`DSH_PLATFORM_ADMINS=<逗号分隔用户名>`
种子首个管理员，之后谁是管理员（platform-admin，拥有全部
管理权限）由 `/ops` 的「用户管理」维护，其余都是普通用户。
ISC 不替 DSH 建角色。真实 ISC 姿态下这里填**本人的 ISC 登录名**
（如维护者的 `dengjunlin`）——ISC 名录里没有 `admin`。

## 运营台（/ops）

`/services/platform/ops`（浏览器经 hub 代理到达，实例直连时
`/ops`），仅 `platform-admin` 可进，收敛为六大治理板块：

1. **运行概览**：在线/闲置实例统计与「一键回收」，`platform-db` / `hub` / `model-gateway` / `verdaccio` / `ISC` 及已接入业务场景服务的实时健康墙；
2. **用户与实例**：ISC 四级组织路径、岗位、角色与实例状态台账，支持「设为管理员 / 撤销管理员」（记 `permission_change`）与「停止实例」强制下线（记 `instance_stop`）；
3. **能力目录与组织授权**：管理 `业务应用 / 数字员工 / 技能 / MCP` 四类能力包（支持 ISC 组织子树向下继承授权与版本平滑升级）、审批「我的工坊」上架申请单（通过后自动打包进 Verdaccio 并挂载目录）、巡检并一键封禁违规自建条目；
4. **安全与出站白名单**：维护 `egress_whitelist`（`IP / CIDR / 域名:端口` + 说明），联动容器 `iptables`、受控无头浏览器与工坊远程 MCP 校验；
5. **静态合规审计中心**：支持按 ISC 组织子树、人员、数字员工（`preset_id`）、工具类型与时间区间查询 `action_log` 会话轨迹，抽屉内对照回看受控无头浏览器红框高亮关键帧胶片（`audit_browser_frames`）并导出合规 CSV；
6. **唯一模型网关配置**：维护多上游模型池，配置「信通千问」（`dsh-default`）主备映射、一键主备热切换与真发探测。

此外，`platform_services` 表继续承担业务场景后端（如督办）的服务注册职责（`DSH_SEED_SERVICES` 自登记 → Hub 代理路由与实例 `iptables` 自动放行）。预装系统必须件为 `DSH_PLUGINS` 六件套（`nav / library / market / browser-sidebar / entry-menu / default-model`，镜像层，见 [plugins.md](plugins.md)）。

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
| 2 | `.env` 四项：`DSH_IDP=isc` + `DSH_ISC_BASE`（hub 容器内可达）+ `DSH_ISC_PUBLIC_BASE`（浏览器可达）+ `DSH_ISC_CLIENT_ID/SECRET` | 重启后 `/hub/login` 直接跳 ISC 登录页 |
| 3 | 向对方报回调：`http://<正式入口>/hub/oauth_callback` 进 redirect 白名单 | 对方确认入单；地址定了不改，改要走变更 |
| 4 | `docker compose up -d hub platform` | hub 日志出现 IscAuthenticator；platform 健康墙全绿 |
| 5 | 权限方推名录打到 `POST /api/idp/isc/soap`（SOAP XML）或 `POST /api/idp/sync`（JSON，`Authorization: token $DSH_PLATFORM_API_TOKEN`） | `/ops`「用户管理」名录状态行显示同步时间与人数，操作审计出现 `名录同步` 记录 |
| 6 | 用 ISC 账号登录一次 | 三步跳转（authorize→accessToken→profile）回平台，直接进自己的 DSH；/ops「用户台账」出现该人及部门路径 |
| 7 | 种子管理员 `DSH_PLATFORM_ADMINS=dengjunlin`（本人 ISC 登录名，**不是 admin**）重启生效 | 用该账号登录后 /ops 可进，用户台账给他人「设为管理员」可用 |
| 8 | `GET /api/idp/user_groups/<登录名>`（服务令牌） | 只吐 `platform-admin` 等角色组名（组名即角色名） |
| 9 | ISC 侧停用一个测试账号并推送 | 该账号立即不能登录、实例停止；/ops 用户台账状态同步 |
| 10 | 收尾：hub 库清理本地试用账号、`.env` 删 `DSH_ADMIN_*` | 旧账号登录被拒；管理员全部来自 ISC 名录 |

mock-isc 定位注记：`deploy/mock-isc` 是**开发联调模拟**——实现
OAuth2 三步 + 启动推种子 + 管理台增删（推送原报文），与真 ISC 同构；
它不模拟 ISC 的角色审批体系（授权平台自管二元角色，见
`docs/specs/platform.md` 账号系统节），组织树为固定种子，正式名录
以真 ISC 推送覆盖。

## 管理员角色与实例数据隔离

在标准 `DSH_IDP=isc` 形态下，人员开户、组织归属与停用全部以统一权限（ISC）名录推送为准：活跃人员推送入库即自动具备登录资格，ISC 侧停用或标删则立即吊销浏览器会话、轮换 `cookie_id` 并停止其运行容器（个人数据卷保留，恢复启用后原样可用）。

管理员同时拥有自己的个人 DSH 实例；平台管理权限采用自建 `platform-admin` 角色（在 `/ops`「用户与实例」中授予或撤销），**绝不使用** JupyterHub 内置 `admin` 角色（后者含 `access:servers`，会越权进入他人实例）。管理员在页面与接口层面看不到、也打不开其他员工的对话与个人文件（服务端返回 `403`/`404`）；Hub 启动时会自动清理任何历史遗留的内置 `admin` 标志位，JupyterHub 原生 `/hub/admin` 页面亦不对外开放。

## 平台后端（P1）

`platform`（FastAPI）是所有实例共用的后端内核：身份/组名契约、
预装、审计、实例治理、插件索引；场景服务经服务接入注册表挂接
（底座不内置任何场景，见各场景仓库）；库是独立的 `platform-db`（postgres，`platform-db-data` 持久卷，启动时
`alembic upgrade head` 自动迁移）。平台注册为 JupyterHub service：
浏览器经 `/services/platform/*` 代理访问，OAuth（`service-platform`
客户端）证明"人在页面"后平台签发自己的会话 cookie；实例内部用
`JUPYTERHUB_API_TOKEN` 直连 `http://platform:8000`，平台拿令牌回查
hub `/api/user` 得到属主——返回里 `source` 区分 `browser`/`instance`，
自报用户名或伪造 cookie 一律无效。实例 internal 分段默认放行 `platform`。
所有用户经重定义的 `user` 角色获得 `access:services!service=platform`。

平台管理员 = hub 里有 `platform-admin` 角色的人（平台拿 service
token 回查，不另存名单）。部门/角色这类**业务组织**归各场景自管
（如督办的部门三角色/主要负责人/督办专责，见场景仓库文档）；底座
只管账号状态（停用经 hub 的 `/hub/api-ext/users` 拿授权状态）。

## 平台工具通道（P3）

平台在 `/mcp` 暴露一个 streamable-http JSON-RPC 端点，向智能体下发
4 个平台原生工具：`whoami`（回实例令牌属主的用户名）、`library_search_chunks`（检索本人有权访问的企业资料库分块）、`library_read_document`（读取资料库文档全文与元数据）、`library_list_templates`（列出公文与 PPT 母版库）。每个实例启动
时 `dsh-web-mcp` 插件（管理补丁挂载）用 `mcpManager.register()`
登记该服务，鉴权头是实例自己的 `JUPYTERHUB_API_TOKEN`——平台回查
hub 认定调用者，严格按该用户的资料库空间权限隔离检索范围。工具在智能体侧
名为 `mcp__platform__<工具名>`；插件的 apply 会等 `mcpManager`
报 `connected` 再放行启动（MCP 探测是异步的，不等的话 headless
一发即跑时工具还没注册）。headless profile 不内置 `mcp-manager`，`start.sh` 给它单独生成 `/tmp/dsh-headless.patch.yml` 补挂（web profile 自带，再 insert 会报重复 id）并在 headless 补丁中固定 `servers: {}`。在 web 实例中，平台与能力目录/个人工坊的 MCP 服务统一通过 `mcpManager.register()` 动态受控挂载（员工在「我的工坊」登记的自定义远程 Streamable-HTTP MCP 须先通过平台出站白名单校验，再由 `dsh-web-market/host.js` 秒级热注册）。

往平台通道里新增工具：在 `deploy/platform/app/main.py`（或 `library.py`）的
`_MCP_TOOLS` 里加工具声明（名字/描述/参数 JSON Schema），并在
`mcp()` 的 `tools/call` 分支里加实现。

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
- **受控无头浏览器独立 2 分钟回收**：`--headless=new` Chromium 仅在智能体调用网页自动化工具时按需拉起（历史 `Xvfb` / `noVNC` 桌面栈已退役），闲置超过 `DSH_BROWSER_IDLE_MS`（默认 `120000` 即 2 分钟，`0` = 不回收）由 `browser-gate` 自动销毁回收内存；下次调用自动毫秒级重拉。这层回收在实例内部，与实例级 `DSH_IDLE_TIMEOUT` 独立。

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

## 预装系统必须件

预装集合由 `.env` 的 `DSH_PLUGINS` 名单决定（空格分隔的目录名，
默认是平台骨架 6 件系统必须件：`dsh-web-nav`、`dsh-web-library`、`dsh-web-market`、`dsh-web-browser-sidebar`、`dsh-web-entry-menu`、`dsh-web-default-model`，显式置空表示不预装）；名单里的
每项是镜像 `/opt/dsh-plugins/` 下的插件目录，由 `start.sh` 在每个
用户实例启动时 `dsh plugin add` 进该实例的 profile（安装记录与
业务应用自动挂载逻辑见 [plugins.md](plugins.md)）。底座镜像**不含任何业务场景预装件**（`dsh-web-sample` 仅作仓库内开发模板不预装）。业务应用（如督办）自带插件与后端服务，
部署时服务经场景 `compose.yml` 挂起并在 `DSH_SEED_SERVICES` 自登记，`.tgz` 包经 `/ops`「能力目录与组织授权」上架并绑定 ISC 组织树后，由 `fulfill-plugins.sh` 为授权员工自动装入左侧栏——
见各场景仓库 README（督办：`dsh-supervision`）。
