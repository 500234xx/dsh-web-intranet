# 架构视图与页面联动全图

内网多用户智能体平台底座（`dsh-web-intranet`）的四张架构图（业务、应用、数据、技术）及全平台页面功能联动表。行为契约以 [`docs/specs/platform.md`](specs/platform.md) 为准，上游插件替换细节见 [`docs/agents/customization.md`](agents/customization.md)。

## 〇、访问面分层（ADR 0002：单一来源，分层不分权）

全部访问面共用一个对外来源（hub 及其 `/services/*`），一次登录处处可达（`dsh-platform-session` 共用 Cookie）。分层各管各的，**平台管理员 ≠ 业务管理员**：

| 层 | 访问面 | 管什么 |
| --- | --- | --- |
| L0 身份 | 统一登录（ISC OAuth；联调期模拟 ISC 管理台 `:9100/admin`，页顶常驻联调横幅） | 谁能进：名录源（正式切真 ISC 后退役） |
| L1 平台 | 个人工作台 `/user/<名>/` + 运营管理台 `/services/platform/ops` | 平台怎么跑：容器、模型三档、工具箱货源、名录投影、平台审计 |
| L2 业务 | 场景面板（实例侧栏，如「督办」）+ 场景组织管理页 `/services/<场景>/admin` | 业务怎么转：部门、业务角色、台账规则 |

- 一切入口从个人工作台出发；L1 管理员的运营台侧栏对 L2 只保留**直达链接**（场景经 `DSH_SEED_SERVICES` 自报中文 title，显示如「督办 · 组织管理」），不是身份继承。
- platform-admin 未挂业务角色时，场景面板默认落「身份空态」页并一键进入管理视图（S24「默认管理」修订）。
- 不物理分站：分站要重做跨域 SSO、断工具箱分发链与审计闭环；某场景要独立运行时另起一套底座+场景部署，不在本栈内分域名。

## 一、双面视角与页面功能联动总表

全系统分为 **平台管理员的「运营管理台」** 与 **业务同事的「个人 DSH 实例」** 两个独立工作面（业务场景如 `dsh-supervision` 以独立仓库服务 + 工具箱插件形式挂载在底座之上）：

```mermaid
flowchart LR
    subgraph ADMIN["管理面 —— 运营管理台 /services/platform/ops"]
        O1["工作台总览<br/>在线/闲置实例与一键回收<br/>用户活跃/异常服务/近期操作"]
        O2["用户管理<br/>ISC 同步状态行 + 名录部门岗位<br/>设/撤平台管理员"]
        O3["工具箱管理<br/>上传 tgz 进目录 / 下架彻底回收"]
        O4["模型运营<br/>三档热映射与真发测试<br/>多上游模型池维护"]
        O5["实例监控<br/>运行态查看 / 强制停止实例"]
        O6["操作审计 & AI 用量<br/>单用户全量时间线（动作+模型调用）<br/>分类筛选 / CSV 导出"]
        O7["集成状态 & 场景管理入口<br/>各服务健康探测 / 跳转场景管理页"]
    end
    subgraph USER["用户面 —— 个人 DSH 实例 /user/&lt;账号&gt;/"]
        W1["对话工作区<br/>首启默认工作区 / 文件 / 终端<br/>三档模型切换（深思/标准/疾速）"]
        W2["工具箱整页（dsh-web-market）<br/>全部/插件/技能/MCP 筛选<br/>单卡片三态装卸 + 一键重启实例"]
        W3["人机共用浏览器<br/>右栏实时画面 + Playwright MCP"]
        W4["身份片与账户卡（dsh-web-nav）<br/>ISC 真名展示 / 重启我的实例 / 退出登录"]
        W5["已装业务场景面板（如：督办）<br/>按业务角色渲染对应工作台"]
    end
    O3 -.->|"上架进目录 / 下架清声明"| W2
    O4 -.->|"网关热切换三档模型"| W1
    O2 -.->|"名录建档 / 管理员授权"| W4
    W2 -.->|"安装/卸载记账"| O6
    W1 -.->|"命令/文件/抓取 + 网关调用流水"| O6
    W3 -.->|"浏览器访问 URL 上报"| O6
```

### 页面功能点与跨页关联明细

| 归属面 | 页面 / 入口 | 核心功能点 | 关联的上下游页面与数据联动 |
| --- | --- | --- | --- |
| **认证过渡面** | **统一登录页 & 恢复蒙层**<br>`:8000/hub/login` → ISC `:9100` | ISC OAuth2 三步登录直达个人实例；实例回收/重启时页面浮出恢复蒙层自动重连。 | 账号来自 ISC（联调期 `:9100/admin` 增删实时推送）；登录记 `login` 审计；ISC 标删或停用状态账号在此直接拒登并停实例。 |
| **个人实例面** | **对话工作区**<br>`/user/<名>/` 主界面 | 首启自带默认工作区；多会话对话、文件树、终端；选模型只见「深思 / 标准 / 疾速」三档。 | 模型档位受 **运营台「模型运营」** 热控制；可用技能与 MCP 工具由底座内置通道 + 本人在 **「工具箱」** 已装项决定；命令/抓取/写文件与模型调用实时汇入 **运营台「操作审计 / AI 调用日志」**。 |
| **个人实例面** | **工具箱（整页）**<br>左栏「工具箱」 | 单一目录卡片网格（无双页签、无系统插件与内置内脏）；顶部 `全部 / 插件 / 技能 / MCP` 筛选；卡片呈「未安装 / 已安装 / 待重启生效」三态并支持一键重启实例；点击进详情页。 | 目录卡片 100% 对应 **运营台「工具箱」** 上架项；点安装/卸载写个人声明并记 `toolbox_install` / `toolbox_uninstall` 审计；插件热装生效后立即在左栏长出对应入口（如「督办」）。 |
| **个人实例面** | **身份片与账户卡**<br>左栏左下角头像姓名 | 常驻彩色首字头像与 ISC 真名；点开「账户」页含「重启我的实例」、「退出登录」，兼任管理员者额外可见新标签页打开「运营管理台」。 | 真名读平台 `isc_users`；「重启我的实例」停本容器触发看门狗重拉以兑现待生效工具；「退出登录」统一清 Hub 与全平台共用 `dsh-platform-session` Cookie（含场景会话）。 |
| **个人实例面** | **右侧栏浏览器**<br>会话右栏「浏览器」 | 地址栏打开内网页面，展示容器内唯一 Chromium 的 noVNC 画面，人与智能体同屏操作。 | 智能体访问 URL 记 `browser_url` 审计；无连接闲置 15 分钟自动停画面栈省内存。 |
| **运营管理台** | **工作台 / 实例监控 / 集成状态** | 在线与闲置计数、一键回收闲置实例、单用户强制停实例、各底座与已注册场景服务健康探测（场景显示自报中文名如「督办」）、侧栏底部「返回个人工作台」直达本人实例、「退出登录」与场景组织管理直达（如「督办 · 组织管理」）。 | 停实例与一键回收记 `instance_stop` / `ops_recycle` 审计；已注册场景服务自动出现在健康墙与场景管理链接区。 |
| **运营管理台** | **用户管理 / 操作审计 / AI 调用日志** | 名录同步状态行 + 用户部门岗位角色活跃总表 + 设/撤管理员；按操作人单用户时间线（合并平台 `action_log` 与网关 `ai_call`）+ 管理/用户分类筛选 + CSV 导出。 | 名录与操作人下拉同源；管理员变更记 `permission_change` 审计。 |

---

## 二、业务架构

```mermaid
flowchart TB
    subgraph 使用侧["业务使用侧"]
        U["单位各部门同事<br/>（ISC 账号与组织岗位归属）"]
    end

    subgraph 管理侧["平台治理侧"]
        PA["平台管理员<br/>（platform-admin）"]
    end

    subgraph 平台底座能力["平台底座能力（dsh-web-intranet）"]
        ACC["统一身份与名录同步<br/>（ISC_SSO + 自动建档/停用吊销）"]
        INS["个人隔离 DSH 实例<br/>（工作区 / 终端 / 模型三档）"]
        TBX["工具箱整页<br/>（目录浏览 / 个人声明装卸 / 一键重启）"]
        BRW["人机共用浏览器<br/>（同屏可视 / 按需启停）"]
        AUD["合规操作审计与用量<br/>（通道行为 + 模型调用时间线）"]
    end

    subgraph 外部场景插件["独立业务场景仓（如 dsh-supervision）"]
        SCN["督办等业务服务与面板插件<br/>（经注册表与工具箱挂载，自有业务流转数据）"]
    end

    U -->|OAuth2 登录| ACC --> INS
    INS --> TBX --> SCN
    INS --> BRW
    PA -->|管控上下架/模型/授权/回收| ACC & TBX & AUD
    INS -.->|通道行为与网关用量| AUD
```

---

## 三、应用架构

```mermaid
flowchart LR
    Browser["浏览器"]

    subgraph Hub["hub（对外唯一入口 :8000）"]
        CHP["configurable-http-proxy :8000"]
        AUTH["IscAuthenticator / 本地回退"]
        SPAWN["IntranetSpawner + guardian :8091"]
    end

    subgraph IdP["ISC 统一权限（联调: mock-isc :9100）"]
        SSO["OAuth2 三步登录 + sync* 名录推送"]
    end

    subgraph Plat["platform :8000（internal）"]
        OPS["运营管理台 /ops"]
        AUTHAPI["共用会话签发 + 角色授权 + 实例自助重启"]
        TBXAPI["/plugin-index.json + /api/toolbox/*<br/>目录管理与个人安装声明"]
        TIER["模型分档与多上游池管理"]
        AUDAPI["审计归并（action_log + spend/logs）"]
        MCPS["平台内置 MCP /mcp（whoami）"]
    end

    subgraph Scn["已注册场景服务（如 supervision :8000）"]
        SCNAPI["场景业务 API / 场景管理页 /admin / 场景 MCP"]
    end

    subgraph Reg["verdaccio :4873（internal）"]
        NPM["内网 npm 制品源（插件/技能/MCP tgz）"]
    end

    subgraph Inst["每用户实例容器 dsh-web-&lt;user&gt;"]
        FP["front-proxy :8888 → standaloneproxy :8889"]
        DSH["dsh web :3080（预装 5 件系统必须件）"]
        FUL["fulfill-plugins.sh（启动前兑现插件声明）<br/>+ dsh-web-market host（履约技能与 MCP）"]
        BG["browser-gate :8931/:9222/:6080<br/>Playwright MCP + Chromium/noVNC"]
        AW["audit-watch.mjs（会话增量脱敏上报）"]
    end

    GW["model-gateway :4000（LiteLLM）"]

    Browser --> CHP
    CHP --> AUTH --> SSO
    CHP --> FP --> DSH
    CHP --> OPS & SCNAPI
    SPAWN --> Inst
    FUL --> TBXAPI & NPM
    DSH --> GW & MCPS & BG & SCNAPI
    AW --> AUDAPI
    TIER --> GW
```

---

## 四、数据架构

```mermaid
flowchart TB
    subgraph 账号与授权域["platform-db · 身份与授权"]
        ISC[("isc_* 七张同步落地表<br/>WSDL 原报文 + UPDATE_DATE 幂等")]
        PUR[("platform_user_roles<br/>platform-admin 二元角色")]
        SEEN[("seen_users<br/>用户活跃与来源")]
    end

    subgraph 平台治理域["platform-db · 治理与分发"]
        AL[("action_log<br/>追加式平台通道审计")]
        PC[("platform_config<br/>model_tiers / model_pool")]
        MI[("market_installs<br/>username='*' 目录行<br/>username=用户名 个人安装声明行")]
        PS[("platform_services<br/>场景服务接入注册表")]
    end

    subgraph 场景独立域["platform-db · 外部场景自管（底座不碰）"]
        SUP[("如 sup_* + sup_alembic_version<br/>督办业务与审批历史")]
    end

    subgraph 调度与网关域["独立存储"]
        HDB[("hub SQLite + llm-keys.json")]
        LDB[("litellm-db PostgreSQL<br/>虚拟密钥 / 档位部署 / spend 调用日志")]
        VD[("verdaccio-data<br/>工具箱 tgz 包存储")]
    end

    subgraph 个人实例卷["每用户独立 Docker 卷 dsh-web-&lt;user&gt;"]
        UD[("/home/dsh/.dsh<br/>工作区 / 会话 .jsonl.zstd / profiles/web<br/>skills/ / .market-fulfilled / 浏览器画像")]
    end

    ISC -->|"同步活跃自动建档 / 停用标删踢会话"| HDB
    PUR -->|"/api/idp/user_groups"| HDB
    MI -->|"启动与热装对账"| UD
    VD -->|"包下载"| UD
    UD -->|"audit-watch 上报"| AL
    LDB -->|"按虚拟密钥归并 ai_call"| AL
```

---

## 五、技术架构与切换接缝

```mermaid
flowchart TB
    subgraph Host["部署宿主机（Docker Compose）"]
        subgraph Public["对外可达端口"]
            P8000["hub CHP :8000（唯一业务与管理入口）"]
            P9100["mock-isc :9100（仅开发联调期登录与管理台）"]
        end
        subgraph Internal["dsh-web-internal（internal: true，无默认外网路由）"]
            HUB["hub"]
            PLT["platform"]
            SCN2["已注册场景容器（如 supervision）"]
            PDB["platform-db"]
            VER["verdaccio"]
            GW2["model-gateway"]
            LDB2["litellm-db"]
        end
        subgraph Pool["动态实例池（每用户一容器）"]
            INST["dsh-web-&lt;user&gt;<br/>NET_ADMIN 配置本容器 netns iptables：<br/>internal 仅放行底座与注册表场景服务，实例间互不可达"]
        end
        subgraph Egress["dsh-web-egress"]
            EG["出站路由（供 model-gateway 访问真实模型上游、<br/>实例浏览器访问内网业务站点）"]
        end
    end

    P8000 --> HUB
    P9100 -.-> HUB
    HUB -->|spawn| INST
    INST --> VER & PLT & SCN2 & GW2 & EG
    GW2 --> LDB2 & EG
    PLT & SCN2 --> PDB
```

### 正式切换国网真 ISC 的四处固定接缝

除修改 `deploy/.env` 中的 `DSH_IDP=isc` 与 `DSH_ISC_*` 地址/凭据并将 `/hub/oauth_callback` 报入白名单外，业务与平台代码零改动（详细十步验收清单见 [`docs/deployment.md`](deployment.md)）：
1. **认证**：`deploy/hub/isc_auth.py`（`IscAuthenticator` 三步 ticket → accessToken → profile）；
2. **名录同步**：`POST /api/idp/sync` 原样接收 WSDL 实体落 `isc_*` 表（若对方推 SOAP 则外挂薄转发脚本，字段零翻译）；
3. **平台授权**：`platform_user_roles` 独立维护谁是 `platform-admin`，不耦合 ISC 侧业务角色；
4. **会话边界**：`dsh-platform-session` 由平台签发、全场景共用，`hub` 登出联动 `isc_sso/logout` 并一并清除。
