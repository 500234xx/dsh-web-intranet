# 架构视图与页面联动全图（2.0 目标态）

内网多用户智能体与数字员工平台底座（`dsh-web-intranet`，「信通千问」）的五维架构图及全平台页面功能联动表。行为契约以 [`docs/specs/platform.md`](specs/platform.md) 与 [`GLOSSARY.md`](../GLOSSARY.md) 为准，架构取舍见 [`docs/adr/0003-digital-employees-library-and-egress-guard.md`](adr/0003-digital-employees-library-and-egress-guard.md) 与 [`docs/adr/0005-onlyoffice-collaborative-kb-egress-proxy-and-ops-ia.md`](adr/0005-onlyoffice-collaborative-kb-egress-proxy-and-ops-ia.md)，上游插件定制边界见 [`docs/agents/customization.md`](agents/customization.md)。

## 〇、访问面分层（单一来源，分层不分权）

全部访问面共用唯一对外入口（Hub `:8000` 及其 `/services/*`），凭 `dsh-platform-session` 共用 Cookie 一次登录处处可达，**平台管理员 ≠ 业务应用管理员**：

| 层 | 访问面 | 管什么 |
| --- | --- | --- |
| L0 身份 | 统一登录（ISC OAuth2；联调期模拟 ISC `:9100/admin`） | 谁能进：四级组织树与实名账号源 |
| L1 平台 | 个人工作台 `/user/<名>/`（对话 / 资料库 / 工具箱）+ 运营管理台 `/services/platform/ops` | 平台怎么跑：隔离容器、唯一模型池、资料库、数字员工与工具箱、受控 Playwright、出站白名单、静态合规审计 |
| L2 业务 | 已授权业务应用（如「督办」，按 ISC 组织授权直挂侧栏） | 业务怎么转：场景自管组织锚点、业务角色、业务流转与场景自管表 |

---

## 一、双面视角与页面功能联动总表

```mermaid
flowchart LR
    subgraph ADMIN["管理面 —— 运营管理台 /services/platform/ops（6 大治理板块）"]
        O1["1. 运行概览<br/>核心指标 / 回收闲置实例 / 服务健康墙"]
        O2["2. 用户与实例<br/>ISC 四级组织实名总表 + 容器 CPU/内存 / 配额"]
        O3["3. 能力目录与组织授权<br/>业务应用·数字员工·技能·MCP 组织子树授权 / 默认启用 / 上架审核队列"]
        O4["4. 安全与出站白名单<br/>容器 egress IP·域名白名单 / 全员自建能力巡检封禁"]
        O5["5. 静态合规审计中心<br/>多维静态检索 + 同构会话轨迹与 Playwright 高亮截图连环画回放"]
        O6["6. 唯一模型网关配置<br/>唯一对外逻辑模型 → 多上游模型池热切换与拨测"]
    end
    subgraph USER["员工面 —— 个人 DSH 工作台 /user/&lt;账号&gt;/（四大一级导航）"]
        W1["1. 对话（数字员工定场 + 单轮挂装备）<br/>空白中央选数字员工 → 首轮上浮吸顶锁定 · 左栏会话按员工分组<br/>底栏 + 资料/附件 │ 技能/MCP 原地高亮胶囊 │ 发送 + 右侧自动化只读实况"]
        W2["2. 资料库（双栏知识与协同空间）<br/>最近 / 对话产物 / 我的资料 / 团队空间(.md 共编 + Office 免下载预览 + 母版库)"]
        W3["3. 工具箱<br/>能力广场（按 ISC 组织可见）+ 我的工坊（传 Skill / 接远程 MCP / 0秒热组装数字员工 / 申请上架）"]
        W4["4. 已授权业务应用（如：督办）<br/>按 ISC 组织授权启动履约，平铺直挂左侧主导航栏"]
        W5["个人设置弹窗（dsh-web-nav）<br/>ISC 实名档案 / 自动化凭据托管(AES-256-GCM) / 6 项通用外观设置"]
    end
    O3 -.->|"组织授权 / 默认启用 / 审核批准"| W1 & W3 & W4
    O4 -.->|"iptables 出站白名单下发"| USER
    O6 -.->|"唯一逻辑模型热切换"| W1
    W1 & W2 & W3 -.->|"全轨迹 + 资料库操作 + Playwright 逐帧高亮截图"| O5
```

### 页面功能点与跨页关联明细

| 归属面 | 页面 / 入口 | 核心功能点 | 关联的上下游页面与数据联动 |
| --- | --- | --- | --- |
| **认证与过渡面** | **统一登录页、实例拉起页 & 中文拦截引导页**<br>`:8000/hub/login` → ISC | 多标签并发 OAuth `state` 池；换号自动清理跨端 Cookie；停用/标删账号拒登并停实例。 | 账号与四级组织树来自 ISC（`POST /api/idp/isc/soap` & `/sync`）；登录记静态审计。 |
| **个人工作台** | **对话（新建对话 + 按数字员工分组会话）**<br>左栏一级「对话」 | 新建空白态展示 `3×3` 无框「数字员工席位」与 3 条开场引导词；锁定后会话顶栏收敛为 `22px` 无框浅灰只读标注，每轮 AI 回复正上方展示 `dsh-turn-speaker`（`24×24px` 专员头像 + 专员名/职责短签，移除末尾 `turnTail` 徽标），保留原生 `.widthHandle` 列宽拖拽与「对话 \| 轨迹」页签；底栏按 `sessionKey` 隔离装备胶囊（`资料库 / 网页操作 / 技能与工具 ▾`）；右栏展示只读「网页操作」实况。 | 数字员工列表由 **能力广场默认启用/已启用** 与 **我的工坊自建** 合成；落盘交付物静默归入 **资料库「我的空间」**（禁露 `/home/dsh/...` 路径）；统一调 **唯一模型网关**；全轨迹与截图同步归档 **静态合规审计**。 |
| **个人工作台** | **资料库（扫视列表 + 720px 版心阅读空间）**<br>左栏一级「资料库」 | 含 `+ 新建`、`最近/收藏/共享`、`对话产物`、`我的资料`、`团队空间`（部门空间、全员公共去单位化的「公文与 PPT 母版库」、项目空间）；原生 `.md`/表格多人共编与前后对比式智能润色，默认收起右侧浮动批注栏；母版支持「用它起草 / 复制到我的资料」；`.docx/.xlsx/.pptx/.pdf` 免下载高清预览，`.html` 展示下载/引用文件卡片。 | 对话中输入 `@` 或点「用它起草」直接将母版/文档带入会话；文档入库自动分块索引支撑溯源问答。 |
| **个人工作台** | **工具箱（能力广场 + 整页工坊）**<br>左栏一级「工具箱」 | **能力广场**按 ISC 组织权限展示 `数字员工 / 技能 / 连接器`（乐观更新启停）；**我的工坊**采用独立整页双栏编辑器（防遮罩误触丢稿，隐藏 `slug`，口令式连接器请求头不回显），支持必选组织可见范围提交「申请上架」。 | 业务应用默认不公开且不混入工具箱；「申请上架」直推 `/ops` 审核队列，批准后推入内网源并发布至对应组织范围。 |
| **个人工作台** | **已授权业务应用 & 个人设置弹窗**<br>左栏业务入口 / 左下角头像 | 按组织授权直挂「督办」等独立业务应用；设置弹窗含「账户」、「自动登录凭据」（加密保存统一认证口令永不回显，清除前二次确认）与 6 项偏好设置。 | 业务应用通过 `GET /api/idp/directory` 消费组织名录；托管凭据由门禁密钥隔离保护。 |
| **运营管理台** | **6 大青衡治理面板（`ops_ui/`）**<br>`/services/platform/ops` | 概览、人员与实例、能力与授权（可搜索组织树抽屉 + 待审分段）、安全、审计（流式导出 + 全屏轨迹阅读页回放）、模型（主用/热备卡片与确认切换）。 | 容器启动时拉取 **出站白名单** 写入 `iptables`；全站共用 `@dsh-web/ui` 青衡设计系统令牌。 |

---

## 二、业务架构

```mermaid
flowchart TB
    subgraph 使用侧["内网各部门员工"]
        U["员工 / 团队协作者 / 业务角色（ISC 实名组织归属）"]
    end
    subgraph 治理侧["平台治理侧"]
        PA["平台管理员（platform-admin）"]
    end
    subgraph 底座核心["信通千问平台底座（dsh-web-intranet）"]
        ACC["统一身份与四级组织同步（ISC_SSO）"]
        DE["同构数字员工与自由装备组合（DSH Preset + Skill + MCP）"]
        LIB["个人与团队协同资料库（母版沉淀 / .md 共编 / PG 分块检索）"]
        WRK["工具箱（组织级能力广场 + 我的工坊自建与上架审核）"]
        PW["受控无头 Playwright + 个人加密 ISC 凭据代填 + 双端截图留痕"]
        SEC["唯一模型池网关 + 容器出站默认拒绝白名单 + 静态合规审计"]
    end
    subgraph 业务应用侧["独立业务应用仓（一场景一独立仓）"]
        APP["重型 GUI 业务应用（如 dsh-supervision「督办」）<br/>按 ISC 组织授权直挂侧栏，自管业务流转与数据"]
    end

    U -->|单点登录| ACC --> DE & LIB & WRK & APP
    DE --> LIB & PW
    WRK -->|热组装/共享| DE
    PA -->|授权/审上架/配白名单/查静态审计/切模型池| ACC & WRK & SEC
```

---

## 三、应用架构

```mermaid
flowchart LR
    Browser["员工浏览器"]

    subgraph Hub["hub（对外唯一入口 :8000）"]
        CHP["configurable-http-proxy :8000"]
        AUTH["IscAuthenticator（多标签 state 池）"]
        SPAWN["IntranetSpawner + guardian :8091"]
    end

    subgraph Plat["platform :8000（internal）"]
        OPS["运营管理台 /ops（六大治理板块）"]
        AUTHAPI["共用会话 + /api/idp/directory + 加密凭据保险箱 API"]
        CATAPI["能力目录（ISC 组织子树可见性 / 默认启用）+ 上架审核打包器"]
        LIBAPI["团队资料库协同服务 + PG 分块全文检索 MCP"]
        SECAPI["出站白名单下发 + 唯一模型池映射 + 静态审计归并"]
    end

    subgraph Scn["已注册业务应用服务（compose 独立服务或 .tgz 自动拉起的 dsh-app-* 容器）"]
        SCNAPI["独立业务 API（经 /services/* 或 /services/platform/apps/* 同源网关 + 只读消费 /api/idp/directory）"]
    end

    subgraph Reg["verdaccio :4873（internal）"]
        NPM["内网 npm 制品源（业务应用/数字员工/技能/MCP tgz）"]
    end

    subgraph Inst["每用户隔离实例容器 dsh-web-&lt;user&gt;"]
        IPT["start.sh 内核级 netns iptables<br/>internal 与 egress 默认拒绝 + 仅放行平台与出站白名单"]
        FUL["fulfill-plugins.sh（按组织授权装载业务应用插件）<br/>+ dsh-web-market（履约数字员工/技能/MCP 与我的工坊热注册）"]
        DSH["dsh web :3080（对话三幕 Preset 交互 + 资料库插件 + 精简 nav）"]
        PWG["受控无头 Playwright 执行器<br/>闲置自动回收 · 官方 ISC_SSO 底层凭据代填 · 每步红框高亮截图双推"]
        AW["audit-watch.mjs（采集会话全轨迹与自动化关键帧归档）"]
    end

    GW["model-gateway :4000（唯一对外模型入口 → 多上游池）"]

    Browser --> CHP --> AUTH
    CHP --> OPS & SCNAPI & DSH
    SPAWN --> Inst
    FUL --> CATAPI & NPM
    IPT --> SECAPI
    DSH --> GW & LIBAPI & PWG & SCNAPI
    AW & PWG --> SECAPI
```

---

## 四、数据架构

```mermaid
flowchart TB
    subgraph 身份与授权域["platform-db · 身份与目录授权"]
        ISC[("isc_users / isc_bizorgs / isc_user_orgs<br/>四级组织树与多组织兼职关系")]
        CAT[("catalog_items / workshop_items / publish_requests / user_enables<br/>业务应用·数字员工·技能·MCP 目录、ISC 组织子树授权、个人工坊与上架审核单")]
        CRED[("user_vault_credentials<br/>AES-256-GCM 个人托管 ISC 凭据密文")]
    end

    subgraph 资料库与安全审计域["platform-db · 资料库、安全与审计"]
        LIBD[("library_spaces / library_docs / library_doc_chunks<br/>团队空间权限、协同文档版本与 PostgreSQL 分块全文索引")]
        EGR[("egress_whitelist / platform_config<br/>容器出站白名单规则与唯一模型池映射")]
        AUD[("action_log / audit_browser_frames<br/>静态合规审计流水、会话全轨迹与 Playwright 高亮关键帧索引")]
    end

    subgraph 场景独立域["platform-db · 外部业务应用自管"]
        SUP[("&lt;scenario&gt;_* + &lt;scenario&gt;_alembic_version<br/>业务应用自有表与迁移链，底座零触碰")]
    end

    subgraph 个人实例持久卷["每用户独立卷 dsh-web-&lt;user&gt;"]
        UD[("/home/dsh/.dsh<br/>我的资料 / 对话产物 / custom-presets/ 个人自建数字员工与技能 / 会话 .jsonl.zstd")]
    end

    CAT --> UD
    LIBD <--> UD
    UD --> AUD
```

---

## 五、技术架构与安全边界

1. **网络双层默认拒绝（Zero-Trust Egress）**：实例容器启动阶段由 `NET_ADMIN` 写入 `iptables`——`dsh-web-internal` 仅放行平台核心端点与已注册业务应用且实例间互不可达；`dsh-web-egress` 默认 `DROP`，仅放行 `/ops`「安全与出站白名单」显式登记的受信内网/外部目标地址，彻底封堵个人脚本或自定义 MCP 横向扫描内网。
2. **无头自动化与凭据零泄露**：移除常驻 `Xvfb + x11vnc + websockify` 远程桌面栈；无头 Chromium 按需拉起、闲置 2 分钟自动销毁；仅在精确匹配官方 `ISC_SSO` 认证源域名时由宿主执行器解密填充托管口令，对 Prompt、返回文本与截图全程脱敏。
3. **真 ISC 切换四处固定接缝**：认证 `deploy/hub/isc_auth.py`、名录同步 `/api/idp/isc/soap` & `/sync`、平台管理员表 `platform_user_roles`、共用会话 `dsh-platform-session`，切真 ISC 时业务与底座代码零改动（见 [`docs/deployment.md`](deployment.md)）。
