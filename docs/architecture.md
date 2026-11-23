# 架构视图

内网智能体平台的四张架构图：业务、应用、数据、技术。与 `docs/foundation.md` 的地基决策配套阅读。

## 使用视角（两个面）

同事只碰两个面：**运营台**（管理面）和**自己的 DSH 实例**（用户面）。其余全是内部实现。

```mermaid
flowchart LR
    subgraph ADMIN["管理面 —— 运营台（platform-admin 可进）"]
        O1["总览与回收<br/>实例/活跃/任务/健康，一键回收"]
        O2["模型分档<br/>档位→池映射，litellm 热改"]
        O4["AI 用量<br/>litellm 调用日志"]
        O5["用户台账<br/>名录状态行（推送计数/最近同步）<br/>+ 审计时间线 isc_* 事件"]
        O6["角色与授权<br/>设/撤管理员"]
        O7["工具箱货源<br/>market-sync 发 verdaccio + 运营台上架"]
    end
    subgraph USER["用户面 —— 自己的 DSH 实例 /user/&lt;名&gt;/"]
        W1["工作区<br/>对话/文件/终端/任务"]
        W2["插件页<br/>已装列表（官方目录已裁）"]
        W3["工具箱「发现」页<br/>插件/技能/MCP 卡片+详情（只读）"]
        W4["能力统一下发<br/>管理员上架，实例启动自动装齐"]
        W5["浏览器<br/>人看画面，智能体操作"]
        W6["更多<br/>模型档位选择/创建插件"]
    end
    ADMIN -.->|下发：档位映射/<br/>货源/角色| USER
    USER -.->|上报：审计事件/用量| ADMIN
```

| | 管理面（运营） | 用户面（同事） |
|---|---|---|
| 入口 | 运营台 `/services/platform/ops` | `/user/<用户名>/` |
| 供给物 | 模型档位、工具箱货源、角色 | 实例环境、工具箱目录、技能/MCP 履约 |
| 回流 | 审计流水、AI 用量、实例健康 | 个人数据进自己的卷 |

## 分层职责

```mermaid
flowchart TB
    subgraph L5["L5 治理界面"]
        C1["运营台 /ops（独立 URL，不进工作区）"]
        C2["账号/组织/权限 → IdP 管理台（identity.console_url 注入）"]
    end
    subgraph L4["L4 实例层（DSH web，每用户一容器）"]
        I1["工作面：对话/文件/终端/插件/右栏浏览器/设置-账户页"]
        I2["消费市场履约、MCP、模型网关；audit-watch 上报"]
    end
    subgraph L3["L3 共享后端服务"]
        P1["platform：身份、审计、实例治理、插件索引"]
        P2["app/identity.py：唯一跟 IdP 打交道的模块"]
        P3["supervision：督办场景后端（外部场景仓库 dsh-supervision，与 platform 平级，/services/supervision）"]
    end
    subgraph L2["L2 编排层（hub）"]
        H1["认证接入（IscAuthenticator/本地回退）+ 实例生命周期"]
        H2["唯一把 IdP 分组翻译成内部角色的地方"]
    end
    subgraph L1["L1 身份层（IdP）"]
        ID1["ISC_SSO 统一权限（账号/组织/角色同步）；<br/>本地开发用 deploy/mock-isc 顶替"]
        ID2["对外契约：OAuth2 认证 + sync 推送组织/用户；<br/>原报文落 isc_* 表，用户台账直读"]
    end
    subgraph L0["L0 基础设施"]
        F1["model-gateway、platform-db、litellm-db、verdaccio、网络"]
    end
    L5 --> L3
    L4 --> L3
    L3 --> L1
    L2 --> L1
    L2 --> L4
```

## 换账号系统的接缝

账号系统的替换收敛到四处，其余代码不感知 IdP 实现：

| 接缝 | 位置 | 替换时动什么 |
|---|---|---|
| 登录 | `deploy/hub/isc_auth.py` `IscAuthenticator`（ISC）/ `intranet_auth.py`（本地回退） | 换 authenticator |
| 授权（谁是什么角色） | `platform_user_roles` 表 + /ops 分配界面 | 平台自有数据，不随 IdP 换 |
| 平台侧 IdP 调用 | `deploy/platform/app/identity.py` | **全部** IdP 调用在这一个文件：`console_url()`、`records_url()`、`provider_name()`。换 IdP 只改它 |
| 审计镜像 | `identity.mirror_audit()` | IdP 无记录页概念时返回 False 即可，不挡主流程 |

### 接统一权限平台（ISC_SSO）的切换路线

目标 IdP 是国网 ISC 统一权限平台（4A），集成规范见
《内网-业务系统集成统一权限指导手册》。它的形态：

- **认证**：OAuth2 变种三步——`isc_sso/oauth2.0/authorize`
  （回 ticket）→ `/accessToken`（ticket+client_id 换 token）→
  `/profile`（用户 JSON）。不是标准 OIDC。`deploy/hub/isc_auth.py`
  的 `IscAuthenticator` 已实现这三步，环境变量 `DSH_IDP=isc`
  时启用（不配置走本地账号），编排不动。
- **profile 字段**：`iscAdCode`（登录账号→我们的 username）、
  `name`（姓名→显示名）、`iscUserId`（数字 ID）、`baseOrgId`
  （基准组织）。组织树和角色**不随登录下发**，走 webservices/REST
  同步接口另取 → 接收侧已实现且**格式照搬 ISC 不自造**：
  `isc_users/isc_bizorgs/isc_bizroles/isc_bizrolegroups/
  isc_bizorgroles/isc_user_bizroles/isc_user_bizorgroles`
  落地表（`IscSyncStore`）字段与 WSDL 实体一一对应
  （小写化 + `raw` JSONB 存原始报文），`POST /api/idp/sync`
  收 `{"op": "syncUser", "records": […]}` 原报文形态，
  `IS_DELETED` 标删、`UPDATE_DATE` 乱序丢弃、按用户全量
  语义全照手册。读侧就是表本身：用户台账（/api/admin/users）
  直读 `isc_users/isc_bizorgs` 拼部门路径。hub 登录时经
  `GET /api/idp/user_groups/{username}`（服务令牌）拿
  **内部角色组名**（组名即角色名）做角色绑定。
- **权限模型**：ISC 只给身份（人、组织树），**不替 DSH 建
  角色**——ISC 推来的业务角色同步照样落 `isc_*` 表存档，
  但**不参与授权**。"谁在 DSH 里是什么角色"是平台自己的
  数据：`platform_user_roles` 表 + /ops「角色与授权」界面
  维护，组名直吐进契约（platform-admin 等），hub 经
  `GET /api/idp/user_groups` 拿到后照旧绑角色。
  种子管理员走 `DSH_PLATFORM_ADMINS` env。
- **接入手续**：先填接入申请单 → 权限平台管理员注册应用 →
  颁发 client_id/密钥/加密 key/签名 key + redirect_uri 白名单。
  **正式试用前要定好内网正式入口 URL**，注册后改地址要走变更。

换到 ISC 时各部分的命运：

| 部件 | 命运 |
|---|---|
| `IscAuthenticator`（已实现） | `DSH_IDP=isc` 启用，hub 编排不动 |
| `identity.py` | 换实现：profile 接口 + 组织同步；契约不变 |
| 预装 | 只剩 `DSH_PLUGINS` 全员通道（镜像层，docs/plugins.md）；圈选式规则已随 F7 退役 |
| 审计镜像 | 钩子保留，改投 ISC 统一审计或停用 |
| 登出 | hub `IscAuthenticator.logout_redirect_url` 联动 `isc_sso/logout`，并清平台会话 cookie（`_install_logout_audit`） |
| 组织/角色数据 | ISC 是"平台推"模型：应用暴露 webservices
端点（syncUser/syncBizOrganization/syncBizRole/
syncBizRoleOfUser 等），权限平台调它们同步身份授权数据；
也有 REST 拉取接口。接收侧已实现且格式照搬：`isc_*` 落地表
字段与 WSDL 一一对应，`/api/idp/sync` 收 `{op, records}`
原报文形态。剩一件事：接入时按对方实际给的通道接 SOAP
终结点或 REST 拉取——记录字段零翻译 |

#### 切换操作步骤

0. **本地联调可用模拟 ISC**（`deploy/mock-isc/`）：实现手册的
   authorize→ticket→accessToken→profile 三步 + 登录页 +
   启动时按原报文推组织/用户到 `/api/idp/sync`。
   `.env` 里照 `.env.example` 的注释填 `DSH_IDP=isc` 和
   `mock-isc:9100` 那组地址即可走通整条链路。接真 ISC 时
   把地址换成对方发的，其余不动。
1. **填配置**。`deploy/.env` 加（值来自权限平台方颁发）：
   ```
   DSH_IDP=isc
   DSH_ISC_BASE=http://<isc 内网地址>          # hub 容器内访问
   DSH_ISC_PUBLIC_BASE=http://<isc 对外地址>   # 浏览器访问
   DSH_ISC_CLIENT_ID=<颁发>
   DSH_ISC_CLIENT_SECRET=<颁发>
   DSH_ISC_ADMIN_URL=<ISC 管理界面地址>
   ```
2. **给权限平台方报回调地址**：`http://<内网正式入口>/hub/oauth_callback`，
   进他们的 redirect_uri 白名单。地址定了就别改。
3. **重启**：`cd deploy && docker compose up -d hub platform`。
   hub 起 `IscAuthenticator`；platform 的 `identity` 切 ISC 实现。
4. **通同步**：权限平台方的推送打到
   `POST /api/idp/sync`（`Authorization: token $DSH_PLATFORM_API_TOKEN`），
   载荷 `{"op": "syncUser", "records": […]}` 照手册报文原样。
   对方只能推 SOAP 就在边缘加个 WSDL 终结点翻成这个 HTTP 调用；
   走 REST 拉取就写个定时拉取的薄脚本。记录字段零翻译。
5. **分配角色**：`DSH_PLATFORM_ADMINS=<种子管理员用户名>` 重启后
   该用户进 `/ops` → 「角色与授权」给其他人授权
   （platform-admin，管理员拥有所有权限）。
   角色分配是平台自己的数据，不依赖 ISC 推角色。
6. **验证**：浏览器登录走 ISC → 进工作区；
   `GET /api/idp/user_groups/<iscAdCode>`（服务令牌）应吐出
   `platform-admin` 等角色组名；`/services/platform/ops` 门户显示
   「ISC 统一权限」且各入口指向 ISC 地址。
7. **清理旧账号**：hub 库里删本地试用账号
   （`jupyterhub` sqlite 的 users 表），`.env` 里
   `DSH_ADMIN_*` 本地管理员不再需要。

## 业务架构

```mermaid
flowchart TB
    subgraph 使用侧["使用侧（普通用户）"]
        U["单位同事<br/>按 公司/部门/层级 归属"]
    end

    subgraph 管理侧["管理侧"]
        PA["平台管理员<br/>platform-admin"]
    end

    subgraph 平台能力["平台能力"]
        ACC["账号与组织<br/>（ISC 统一权限）"]
        INS["个人 DSH 实例<br/>对话/文件/终端/任务/技能"]
        MKT["内网工具箱<br/>管理员上架，全员统一下发"]
        BRW["人机共用浏览器<br/>人看画面，智能体操作"]
        AUD["操作审计<br/>登录/命令/抓取/网址"]
    end

    U -->|OAuth2 登录| ACC
    ACC --> INS
    INS --> MKT
    INS --> BRW
    PA --> ACC
    PA --> AUD
    INS -.->|事件上报| AUD
```

## 应用架构

```mermaid
flowchart LR
    Browser["同事浏览器"]

    subgraph Hub["hub（认证+实例编排）"]
        CHP["configurable-http-proxy :8000"]
        AUTH["IscAuthenticator / 本地回退"]
        SPAWN["IntranetSpawner<br/>建容器+接 egress 网"]
    end

    subgraph IdP["isc_sso（开发: mock-isc :9100）"]
        LOGIN["登录/组织/角色同步"]
        CADB["权限管理台"]
    end

    subgraph Plat["platform :8000（内部）"]
        FOUND["foundation_http<br/>审计 + 身份 + 角色分配"]
        IDX["plugin-index.json<br/>工具箱索引（kind: plugin/skill/mcp；<br/>只列下发单元，依赖库不进目录）"]
        MKTA["/api/market/*<br/>安装记账 + 实例履约清单"]
        TIER["模型分档<br/>档位→池映射存配置中心，litellm API 热更新"]
        ADM["运营台"]
        MCPS["平台 MCP /mcp"]
    end

    subgraph Sup["supervision :8000（内部）"]
        SUPAPI["督办场景 API（外部仓库）<br/>/api/supervision/*、组织名单、MCP"]
        ORG["部门/角色 API"]
        SCH["周期填报调度器"]
    end

    subgraph Reg["verdaccio :4873（内部）"]
        NPM["内网 npm 源<br/>插件包托管"]
    end

    subgraph Inst["实例容器 / 每用户一个"]
        FP["front-proxy :8888"]
        DSH["dsh web :3080"]
        PLUGS["插件: nav/browser/market/…<br/>（场景插件如 supervision 经构建上下文<br/>或工具箱进入，不属底座镜像默认）"]
        CHROME["Chromium + Xvfb + noVNC（按需拉起）"]
        MCP["Playwright MCP :8931（gate 门面）"]
        AW["audit-watch.mjs"]
        JSP["standaloneproxy :8889"]
    end

    GW["model-gateway（litellm）"]

    Browser --> CHP
    CHP --> AUTH --> LOGIN
    CHP --> FP --> DSH
    FP --> CHROME
    DSH --> PLUGS
    DSH --> MCP --> CHROME
    AW --> FOUND
    SPAWN --> Inst
    PLUGS --> IDX --> NPM
    FOUND --> ORG
    DSH --> GW
    ADM --> FOUND
```

## 数据架构

```mermaid
flowchart TB
    subgraph 账号域["账号域（ISC 推送 + 自有授权）"]
        CDB[("isc_* 落地表<br/>用户/组织/角色原始报文")]
        PUR[("platform_user_roles<br/>内部角色分配")]
    end
    subgraph 平台域["平台域（platform-db）"]
        AL[("action_log<br/>审计流水")]
        PC[("platform_config<br/>档位映射存储（model_tiers）")]
        MI[("market_installs<br/>技能/MCP 安装记录")]
        PS[("platform_services<br/>服务接入注册")]
        ORGT[("部门/角色名单")]
    end
    subgraph 调度域["调度域"]
        HDB[("hub DB<br/>会话/实例状态")]
    end
    subgraph 用户域["用户域（每实例一卷）"]
        UD[("~/.dsh<br/>会话/工作区/插件清单/凭据/浏览器画像")]
    end
    subgraph 制品域["制品域"]
        VD[("verdaccio 存储<br/>插件包")]
    end
    subgraph 模型域["模型域"]
        LDB[("litellm-db<br/>虚拟密钥/用量/档位部署")]
    end

    CDB -->|"台账直读（部门路径）"| ORGT
    PUR -->|"登录时经 /api/idp/user_groups 取角色组"| HDB
    MI -->|"实例启动履约：技能落盘 + MCP 注册"| UD
    UD -->|"审计事件"| AL
    VD -->|"安装来源"| UD
    HDB -->|"生命周期事件"| AL
```

## 技术架构

```mermaid
flowchart TB
    subgraph 宿主["单台部署机（docker compose）"]
        subgraph 对外["对外可达"]
            P8000["hub CHP :8000<br/>唯一入口"]
            P8001["mock-isc :9100<br/>（开发期模拟）"]
        end
        subgraph 内网["dsh-web-internal（无出网）"]
            HUB["hub"]
            CAS["mock-isc"]
            PLT["platform"]
            SUP["supervision"]
            PDB["platform-db"]
            VER["verdaccio"]
            GW2["model-gateway"]
            LDB2["litellm-db"]
        end
        subgraph 实例池["实例池（hub 动态创建）"]
            I1["dsh-web-&lt;user&gt;<br/>internal + egress 双网"]
        end
        subgraph 出口["dsh-web-egress"]
            IPT["egress 出站全放开<br/>（iptables 只分段 internal：放行<br/>hub/verdaccio/网关/platform<br/>+ 服务接入表注册的场景服务）"]
        end
    end

    P8000 --> HUB
    P8001 --> CAS
    HUB -->|spawn| I1
    I1 -->|egress gw| IPT
    I1 -->|npm 拉包| VER
        I1 -->|审计/MCP| PLT
    I1 -->|督办 API/MCP| SUP
    I1 -->|模型调用| GW2
    GW2 --> LDB2
    PLT --> PDB
    SUP --> PDB
    HUB -->|ISC OAuth2 三步| CAS
```

说明：

- 唯一对同事暴露的入口是 `:8000`（hub 代理）；开发期另有 `:9100`（mock-isc 登录页）；verdaccio、platform、已接入的场景服务、数据库均不对外。
- 会话边界：平台与全部场景服务共用一枚 `dsh-platform-session` cookie（平台 oauth_login 统一签发，同密钥同名，24h）。**hub 登出清这枚 cookie**——共享浏览器换人登录不留旧身份；不点登出则随 cookie 自然过期。
- 场景服务的边界（底座/场景已拆库）：dsh-web-intranet = 底座内核（身份/审计/实例治理/模型/工具箱），**不含任何场景代码与测试**；场景仓库（如 dsh-supervision）自带服务+插件+e2e，经三件通用机制接入——服务接入注册表（场景在 DSH_SEED_SERVICES 自登记，hub 按注册表生成代理/放行/实例服务表 DSH_SERVICE_URLS）、插件进底座构建上下文或工具箱统一下发、headless 补位经 DSH_HEADLESS_INSERTS。会话 cookie 与平台共用（平台 oauth_login 签发，同密钥同名），登录跳转由场景的 oauth_login 转给平台。底座审计只审平台通道行为；场景的审批链/填报历史是场景自身业务数据，两向无管道。
- 每个用户实例两张网卡：internal 通平台服务（iptables 放行 hub/verdaccio/网关/platform + 服务接入表注册的场景服务，名单随注册表自动下发，实例间隔离），egress 出站全放开。
- 智能体浏览器 = 实例内 Chromium（Xvfb 显示 + x11vnc/websockify 画面 + Playwright MCP 驱动），人与智能体看同一块屏幕。按需拉起：`browser-gate.mjs` 占住门面端口 6080/9222/8931，MCP 探测只起 playwright-mcp，打开画面或首次浏览器调用才起全套（省 ~280MiB/实例）；无连接闲置 `DSH_BROWSER_IDLE_MS`（默认 15min，0=不回收）后自动停栈，playwright-mcp 常驻不受影响，再访问经 gate 重新拉起。
- 实例侧插件生态（细节见 `docs/agents/customization.md`）：官方目录经「镜像删目录 + `dsh-official-bundles-shim` 影子包」裁剪，插件页只剩已装列表；安装源锁内网（`.npmrc` registry=`DSH_NPM_REGISTRY` + plugin-manager 备用源清空）；用户无自装通道（O3 统一下发）：管理员在运营台工具箱上架 tgz（MCP 上架即探测服务可达），verdaccio 存包、`market_installs` 全员清单，实例启动由 dsh-web-market 宿主按清单履约（插件 installBundle、技能落 skills、MCP 注册），下架只撤目录不追删。
