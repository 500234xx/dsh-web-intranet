# 架构视图

内网智能体平台的四张架构图：业务、应用、数据、技术。与 `docs/foundation.md` 的地基决策配套阅读。

## 分层职责

```mermaid
flowchart TB
    subgraph L5["L5 治理界面"]
        C1["/ops 运维门户（独立 URL，不进工作区）"]
        C2["账号/组织/权限 → IdP 管理台（identity.console_url 注入）"]
        C3["督办组织名单 → /admin/org（场景页，不进平台导航）"]
    end
    subgraph L4["L4 实例层（DSH web，每用户一容器）"]
        I1["工作面：对话/文件/终端/插件/右栏浏览器/设置-账户页"]
        I2["消费 presets/mine、MCP、模型网关；audit-watch 上报"]
    end
    subgraph L3["L3 平台服务层（platform）"]
        P1["预装规则、审计流水、插件索引、MCP、场景 API"]
        P2["app/identity.py：唯一跟 IdP 打交道的模块"]
    end
    subgraph L2["L2 编排层（hub）"]
        H1["认证接入（OIDC）+ 实例生命周期"]
        H2["唯一把 IdP 分组翻译成内部角色的地方"]
    end
    subgraph L1["L1 身份层（IdP）"]
        ID1["当前实现：Casdoor（账号/组织/分组/应用/记录页）"]
        ID2["对外契约：OIDC + 组名约定 dept|、plugin|、rule|…"]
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
| 登录 | `deploy/hub/intranet_auth.py` `CasdoorAuthenticator` | 换 authenticator（LDAP/其他 OIDC 有官方实现） |
| 组→角色映射 | hub 角色 + `profile_from_groups` | 组名约定 `dept|`、`plugin|`、`rule|`、`company|`、`level|` 是平台契约，新 IdP 只要能表达分组 |
| 平台侧 IdP 调用 | `deploy/platform/app/identity.py` | **全部** IdP 调用在这一个文件：`rule_groups()`、`mirror_audit()`、`console_url()`、`records_url()`。换 IdP 只改它 |
| 审计镜像 | `identity.mirror_audit()` | IdP 无记录页概念时返回 False 即可，不挡主流程 |

### 接统一权限平台（ISC_SSO）的切换路线

目标 IdP 是国网 ISC 统一权限平台（4A），集成规范见
《内网-业务系统集成统一权限指导手册》。它的形态：

- **认证**：OAuth2 变种三步——`isc_sso/oauth2.0/authorize`
  （回 ticket）→ `/accessToken`（ticket+client_id 换 token）→
  `/profile`（用户 JSON）。不是标准 OIDC。`deploy/hub/isc_auth.py`
  的 `IscAuthenticator` 已实现这三步，环境变量 `DSH_IDP=isc`
  时启用（不配置则走 Casdoor/本地），编排不动。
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
  语义全照手册。读侧 `groups_of` 把落地数据翻译成
  `company|/dept|/level|` 组名契约，`profile_from_groups`/
  预装链路零改动；ISC 业务角色名**原样透传为组名**——
  对方建角色时直接用内部名（platform-admin 等）即零映射
  自动接上，名字不一致才用 `DSH_ISC_ROLE_MAP` 补对照。
  hub 登录时经 `GET /api/idp/user_groups/{username}`
  （服务令牌）拿组名做角色绑定。
- **权限模型**：ISC 只给身份（人、组织树），**不替 DSH 建
  角色**。"谁在 DSH 里是什么角色"是平台自己的数据：
  `platform_user_roles` 表 + /ops「内部角色分配」界面维护，
  组名直吐进契约（platform-admin 等），hub 的
  `GET /api/idp/user_groups` 拿到后照旧绑角色。
  种子管理员走 `DSH_PLATFORM_ADMINS` env。若 ISC 后来真推
  业务角色也兼容：原名透传为组名 + `DSH_ISC_ROLE_MAP`
  异名对照。过渡期 `DSH_ISC_USER_GROUPS` 手工挂组可兜底。
- **接入手续**：先填接入申请单 → 权限平台管理员注册应用 →
  颁发 client_id/密钥/加密 key/签名 key + redirect_uri 白名单。
  **正式试用前要定好内网正式入口 URL**，注册后改地址要走变更。

换到 ISC 时各部分的命运：

| 部件 | 命运 |
|---|---|
| `IscAuthenticator`（已实现） | `DSH_IDP=isc` 时替换 `CasdoorAuthenticator`，hub 编排不动 |
| `identity.py` | 换实现：profile 接口 + 组织同步；契约不变 |
| 平台预装库表 `plugin_presets` | **长期机制，原样保留** |
| Casdoor `plugin\|`/`rule\|` 组名语法 | Casdoor 特产，随其退役；ISC 预装全走库表 |
| 审计镜像 | 钩子保留，改投 ISC 统一审计或停用 |
| 登出 | 联动 `isc_sso/logout`（`identity.logout_url` 已留接缝） |
| Casdoor 本体 | **上线即删**（下线容器+清数据卷+清 hub 本地账号）。
统一权限平台的目的就是消灭自建账号，留着是绕过统一认证
的暗道。只在 ISC 接入演练期（申请单+仿真联调阶段）暂时
双轨，切完即下线 |
| 组织/角色数据 | ISC 是"平台推"模型：应用暴露 webservices
端点（syncUser/syncBizOrganization/syncBizRole/
syncBizRoleOfUser 等），权限平台调它们同步身份授权数据；
也有 REST 拉取接口。接收侧已实现且格式照搬：`isc_*` 落地表
字段与 WSDL 一一对应，`/api/idp/sync` 收 `{op, records}`
原报文形态。剩一件事：接入时按对方实际给的通道接 SOAP
终结点或 REST 拉取——记录字段零翻译 |

#### 切换操作步骤

1. **填配置**。`deploy/.env` 加（值来自权限平台方颁发）：
   ```
   DSH_IDP=isc
   DSH_ISC_BASE=http://<isc 内网地址>          # hub 容器内访问
   DSH_ISC_PUBLIC_BASE=http://<isc 对外地址>   # 浏览器访问
   DSH_ISC_CLIENT_ID=<颁发>
   DSH_ISC_CLIENT_SECRET=<颁发>
   DSH_ISC_ADMIN_URL=<ISC 管理界面地址>
   ```
   同时注释掉 `DSH_OIDC_*` 四项（ISC 分支优先，留着只是死配置）。
2. **给权限平台方报回调地址**：`http://<内网正式入口>/hub/oauth_callback`，
   进他们的 redirect_uri 白名单。地址定了就别改。
3. **重启**：`cd deploy && docker compose up -d hub platform`。
   hub 起 `IscAuthenticator`；platform 的 `identity` 切 ISC 实现。
4. **仿真联调期先手工挂组**（同步链路没通时也能登录验证）：
   `DSH_ISC_USER_GROUPS={"<iscAdCode>":["platform-admin"]}`。
5. **通同步**：权限平台方的推送打到
   `POST /api/idp/sync`（`Authorization: token $DSH_PLATFORM_API_TOKEN`），
   载荷 `{"op": "syncUser", "records": […]}` 照手册报文原样。
   对方只能推 SOAP 就在边缘加个 WSDL 终结点翻成这个 HTTP 调用；
   走 REST 拉取就写个定时拉取的薄脚本。记录字段零翻译。
6. **分配角色**：`DSH_PLATFORM_ADMINS=<种子管理员用户名>` 重启后
   该用户进 `/ops` → 「内部角色分配」给其他人授权
   （platform-admin / presets / audit-reader / plugin-publisher）。
   角色分配是平台自己的数据，不依赖 ISC 推角色。
7. **验证**：浏览器登录走 ISC → 进工作区；
   `GET /api/idp/user_groups/<iscAdCode>`（服务令牌）应吐出
   `company|/dept|` 等组名；`/services/platform/ops` 门户显示
   「ISC 统一权限」且各入口指向 ISC 地址。
8. **正式切换后删 Casdoor**（演练期短暂双轨，上线即删）：
   `docker compose stop casdoor && docker compose rm casdoor`，
   删 `casdoor-data` 卷；hub 库里清本地账号
   （`jupyterhub` sqlite/postgres 的 users 表）；
   compose/`.env` 里 Casdoor 服务和 `DSH_CASDOOR_*`、`DSH_OIDC_*`
   变量一并移除。

## 业务架构

```mermaid
flowchart TB
    subgraph 使用侧["使用侧（普通用户）"]
        U["单位同事<br/>按 公司/部门/层级 归属"]
    end

    subgraph 管理侧["管理侧（分权角色）"]
        PA["平台管理员<br/>platform-admin"]
        PR["预装管理员<br/>presets"]
        AU["审计员<br/>audit"]
    end

    subgraph 平台能力["平台能力"]
        ACC["账号与组织<br/>（Casdoor）"]
        INS["个人 DSH 实例<br/>对话/文件/终端/任务/技能"]
        MKT["内网插件市场<br/>管理员发布，用户自选"]
        PST["范围预装<br/>按组织/名单下发插件"]
        BRW["人机共用浏览器<br/>人看画面，智能体操作"]
        AUD["操作审计<br/>登录/命令/抓取/网址"]
    end

    U -->|OIDC 登录| ACC
    ACC --> INS
    INS --> MKT
    INS --> BRW
    PR --> PST
    PST --> INS
    PA --> ACC
    PA & PR & AU --> AUD
    INS -.->|事件上报| AUD
```

## 应用架构

```mermaid
flowchart LR
    Browser["同事浏览器"]

    subgraph Hub["hub（认证+实例编排）"]
        CHP["configurable-http-proxy :8000"]
        AUTH["CasdoorAuthenticator<br/>OIDC / 本地回退"]
        SPAWN["IntranetSpawner<br/>建容器+接 egress 网"]
    end

    subgraph IdP["casdoor :8001"]
        LOGIN["登录/组织/分组/应用"]
        CADB["账号管理台"]
    end

    subgraph Plat["platform :8000（内部）"]
        ORG["部门/角色 API"]
        FOUND["foundation_http<br/>预装规则 + 审计 + 身份"]
        IDX["plugin-index.json<br/>市场索引"]
        ADM["/ops 运维门户页"]
        MCPS["平台 MCP /mcp"]
    end

    subgraph Reg["verdaccio :4873（内部）"]
        NPM["内网 npm 源<br/>插件包托管"]
    end

    subgraph Inst["实例容器 / 每用户一个"]
        FP["front-proxy :8888"]
        DSH["dsh web :3080"]
        PLUGS["插件: supervision/nav/browser/…"]
        CHROME["Chromium + Xvfb + noVNC"]
        MCP["Playwright MCP :8931"]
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
    subgraph 账号域["账号域"]
        CDB[("Casdoor DB<br/>用户/组织/分组/应用")]
    end
    subgraph 平台域["平台域（platform-db）"]
        AL[("action_log<br/>审计流水")]
        PP[("plugin_presets<br/>预装规则")]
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
        LDB[("litellm-db<br/>虚拟密钥/用量")]
    end

    CDB -->|"分组→角色/组织"| AL
    PP -->|"实例启动时拉取"| UD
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
            P8001["casdoor :8001"]
        end
        subgraph 内网["dsh-web-internal（无出网）"]
            HUB["hub"]
            CAS["casdoor"]
            PLT["platform"]
            PDB["platform-db"]
            VER["verdaccio"]
            GW2["model-gateway"]
            LDB2["litellm-db"]
        end
        subgraph 实例池["实例池（hub 动态创建）"]
            I1["dsh-web-&lt;user&gt;<br/>internal + egress 双网"]
        end
        subgraph 出口["dsh-web-egress"]
            IPT["iptables 白名单<br/>hub/verdaccio/网关/平台<br/>+ DSH_NET_ALLOW"]
        end
    end

    P8000 --> HUB
    P8001 --> CAS
    HUB -->|spawn| I1
    I1 -->|egress gw| IPT
    I1 -->|npm 拉包| VER
    I1 -->|审计/预装/MCP| PLT
    I1 -->|模型调用| GW2
    GW2 --> LDB2
    PLT --> PDB
    HUB -->|OIDC| CAS
```

说明：

- 唯一对同事暴露的入口是 `:8000`（hub 代理）与 `:8001`（Casdoor）；verdaccio、platform、数据库均不对外。
- 每个用户实例两张网卡：internal 通平台服务，egress 经 iptables 白名单出网，默认拒绝。
- 智能体浏览器 = 实例内 Chromium（Xvfb 显示 + x11vnc/websockify 画面 + Playwright MCP 驱动），人与智能体看同一块屏幕。
