# 架构视图与页面联动全图（2.0 目标态）

内网多用户智能体与数字员工平台底座（`dsh-web-intranet`，「信通千问」）的五维架构图及全平台页面功能联动表。行为契约以 [`docs/specs/platform.md`](specs/platform.md) 与 [`GLOSSARY.md`](../GLOSSARY.md) 为准，架构取舍见 [`docs/adr/0003-digital-employees-library-and-egress-guard.md`](adr/0003-digital-employees-library-and-egress-guard.md) 与 [`docs/adr/0005-onlyoffice-collaborative-kb-egress-proxy-and-ops-ia.md`](adr/0005-onlyoffice-collaborative-kb-egress-proxy-and-ops-ia.md)，上游插件定制边界见 [`docs/agents/customization.md`](agents/customization.md)。

## 〇、访问面分层（单一来源，分层不分权）

全部访问面共用唯一对外入口（Hub `:8000` 及其 `/services/*`，另经 `extra_routes` 同源免密暴露只读三合一内网软件源 `/pypi/simple/`、`/npm/` 与 `/artifacts/`），凭 `dsh-platform-session` 共用 Cookie 一次登录处处可达，**平台管理员 ≠ 业务应用管理员**：

| 层 | 访问面 | 管什么 |
| --- | --- | --- |
| L0 身份与准入 | 统一登录（ISC OAuth2；联调期模拟 ISC `:9100/admin`）+ 平台准入范围门禁 | 谁能进：四级组织树与实名账号源 + 双模准入拦截（`scoped` 组织子树+特批个人白名单 / `all` 全员开放，未获准入返回 `403` 中文受限页且绝不唤醒实例） |
| L1 平台 | 个人工作台 `/user/<名>/`（对话 / 资料库 / 工具箱）+ 运营管理台 `/services/platform/ops` + 同源只读软件源（`/pypi/simple/` · `/npm/` · `/artifacts/`） | 平台怎么跑：隔离容器、唯一模型池、OnlyOffice/Tiptap 资料库、数字员工与工具箱、三合一内网软件源（读免密/写严控）、受控浏览器防反控与留痕、双模出站代理、静态合规审计 |
| L2 业务 | 已授权业务应用（如「督办」「设备借用」，按 ISC 组织授权直挂侧栏并免重启热同步） | 业务怎么转：场景自管组织锚点、业务角色、业务流转与场景自管表 |

---

## 一、双面视角与页面功能联动总表

```mermaid
flowchart LR
    subgraph ADMIN["管理面 —— 运营管理台 /services/platform/ops（五大治理模块）"]
        O1["1. 运营概览<br/>核心指标 / 活跃排行 / 顶栏常驻健康胶囊"]
        O2["2. 组织与成员<br/>ISC 四级组织树 / 平台准入范围(scoped·all) / 实例配额"]
        O3["3. 应用与能力中心<br/>全栈 .tgz 一键部署 / 数字员工·技能·扩展工具连接器<br/>内网软件源(pip·npm·驱动工具) / 审核巡检"]
        O4["4. 知识与模板治理<br/>公共标准母版 OnlyOffice 在线维护 / 团队知识库全局治理"]
        O5["5. 模型、联网与审计<br/>主备模型热切 / 双模出站代理与拨测加白 / 静态图文审计回放"]
    end
    subgraph USER["员工面 —— 个人 DSH 工作台 /user/&lt;账号&gt;/（四大一级导航）"]
        W1["1. 对话（数字员工 + 顶部引用条带 + @检索 + 删除会话）<br/>3x3 席位与引导词 → dsh-turn-speaker 专员抬头<br/>上方显著引用条带 · 底栏 资料库/网页操作/技能与工具 + 右侧全中文精准红框实况"]
        W2["2. 资料库（我的空间 + 团队知识库 + 模板中心）<br/>OnlyOffice 原版协同(隐藏外层重复批注) / Tiptap 云文档显式恢复历史版本"]
        W3["3. 工具箱<br/>能力广场(含内网软件源) + 我的工坊（AI 生成岗位配置 / 扩展工具连接器鉴权探活 / 申请上架）"]
        W4["4. 已授权业务应用（如：督办、设备借用）<br/>启动履约 + 前端轮询与焦点事件免重启热挂载/下架移除"]
        W5["个人设置弹窗与管理快捷入口（dsh-web-nav）<br/>账户(员工工号+岗位去重) / 双层自动登录凭据(ISC+具体业务系统) / 6项偏好 / 管理后台"]
    end
    O2 -.->|"双模准入拦截 / 缩窄自动停容器"| USER
    O3 -.->|"组织授权 / 免重启热挂载 / 审核发布"| W1 & W3 & W4
    O4 -.->|"标准母版与团队空间治理"| W2
    O5 -.->|"双模 egress 0秒切换 / 唯一逻辑模型热切"| USER & W1
    W1 & W2 & W3 -.->|"全轨迹 + 资料库操作 + 受控浏览器高亮截图"| O5
```

### 页面功能点与跨页关联明细

| 归属面 | 页面 / 入口 | 核心功能点 | 关联的上下游页面与数据联动 |
| --- | --- | --- | --- |
| **认证与准入面** | **统一登录页、平台准入拦截页 & 实例拉起页**<br>`:8000/hub/login` → ISC | 多标签并发 OAuth `state` 池；换号自动清理跨端 Cookie；**双层平台准入拦截**（Hub `IscAuthenticator` + 平台 `identify`/`user_groups`）：未纳入准入范围或已停用账号返回 `403` 中文友好受限页（附换号重登链接），绝不创建或唤醒实例容器。 | 准入策略由 `/ops`「组织与成员 → 平台准入范围」管控（线上默认 `scoped`: `o1` 全员 + 特批 `waibuce`，`platform-admin` 保底放行）；缩窄范围即时停止被移出者容器。 |
| **个人工作台** | **对话（新建对话 + 分组会话 + 顶部引用条带）**<br>左栏一级「对话」 | 新建空白态展示 `3×3` 无框数字员工席位与 3 条引导词；`standard`（中文办公化并剥离 `dsh-doc`）及全部数字员工统一收口内置 `tool-web` 为 `{ fetch: true, search: false }` 清零 `web_search` 报错；锁定后会话顶栏为 `22px` 无框浅灰只读标注，每轮回复正上方展示 `dsh-turn-speaker`（`24×24px` 专员头像 + 名称/职责短签），保留原生 `.widthHandle` 拖拽与「对话 \| 轨迹」；**已选引用胶囊上移至输入框顶部显著条带**，输入 `@` 触发资料库文档检索，「用它起草」自动替换未发草稿中的旧模板引用；左栏会话支持二次确认 **「删除会话」**（`dsh-web-workspace.mjs` 仅保留工作区初始化与 `/delete-session`）；清理文件卡片无桌面英文提示；右栏展示只读「网页操作」实况（全中文步骤标题 + 交互前精准红框关键帧，单次 `~22s` 超时存活不强杀）。 | 数字员工由能力广场与工坊合成；工作空间保持静默（禁擅改 `README.md` 与自写登录脚本，目标站受阻切换权威信源须说明原因并标注来源网址），办公产物递归归入 **资料库「我的空间 → AI 对话产出」**；全轨迹与截图归档 **静态合规审计**。 |
| **个人工作台** | **资料库（我的空间 + 团队知识库 + 模板中心）**<br>左栏一级「资料库」 | 左栏同级图标对齐（`最近与收藏 / 模板中心 / 我的空间 / 团队知识库`）；`.docx/.xlsx/.pptx` 经 OnlyOffice 原版多人实时协同（**隐藏外层重复留言式批注，仅留「历史版本」**）；`.md` 云文档经 Tiptap 编辑与对比润色，**每次实质保存/润色自动递增版本并显式提供「恢复此版本」按钮**；模板「复制并编辑」同步切左栏至「我的空间」；`.html` 仅展示下载/引用卡片。 | 对话输入 `@` 或点模板「用它起草」直接挂载至输入框顶部引用条带；文档保存与 OnlyOffice 回调自动重算 PostgreSQL 分块全文索引。 |
| **个人工作台** | **工具箱（能力广场 + 整页智能工坊）**<br>左栏一级「工具箱」 | **能力广场**按 ISC 组织权限展示 `数字员工 / 技能 / 扩展工具连接器`（乐观更新启停，支持复制官方数字员工），并向全员开放只读 **`内网软件源`** 视图（含 `Python (pip) / Node (npm) / 驱动与工具包` 三个子切换，展示本机 `pip`/`npm` 一键配置命令、智能体免配置直连说明、已收录包与离线工具搜索列表及一键复制安装/下载命令）；**我的工坊**整页双栏防丢稿编辑器支持一句话 AI 生成岗位配置、上传复合技能（沙箱内执行 `pip install` 免参直连内网 `pypi` 源）、配置 **扩展工具连接器**（口令请求头单向加密不回显，一键在线探活校验工具列表）及必选组织范围提交「申请上架」。 | 业务应用与普通 npm 包（如 `@dsh-web/ui`）不混入能力卡片；只读清单调 `/api/pypi/packages`、`/api/mirrors/npm`、`/api/mirrors/artifacts`；联调期连接器可对接 `mock-isc:9100/mcp-demo`（`Bearer demo-secret-2026`）；上架单直推 `/ops` 审核。 |
| **个人工作台** | **已授权业务应用 & 个人设置弹窗**<br>左栏业务入口 / 左下角头像 | 按组织授权平铺挂载业务应用，**前端通过轮询与窗口焦点事件免重启热挂载新授权全栈应用、即时移除下架应用**；设置弹窗含 **「账户」**（`/api/whoami` 返回 `employ_no` 展示「员工工号」［未登记显示 `未配置`］，且 `position` 已含 `duty` 后缀时自动去重）、**「自动登录凭据」**（双层 AES-256-GCM 单向保存：统一认证 `ISC_SSO` 凭据 `/api/me/vault` + 多套具体业务系统登录凭据 `/api/me/vault/systems`［系统名称、登录页地址/域名、账号、口令，零明文回显］）与 6 项偏好设置，管理员左下角配「管理后台」快捷入口。 | 全栈应用经 `/services/platform/apps/<名>/*` 免重启同源网关完成登录与组织 ACL 校验；受控浏览器导航命中登录页时经 `/api/instance/vault/autofill`（`X-DSH-Vault-Gate-Key` + 精确 `origin` 校验，禁平台后台）同步前置代填并返回登录后业务快照（`mock-isc` 提供 `/biz-demo/sso` 与 `/biz-demo/login` 双演示入口）。 |
| **运营管理台** | **五大企业级治理模块（`ops_ui/`）**<br>`/services/platform/ops` | 全局顶栏常驻健康状态胶囊（纳入 `pypi` / `verdaccio` 内网软件源探针）、容器日志统一展示北京时间；含 `运营概览`、`组织与成员`（去重组织树 + 全量成员表 + **平台准入范围**双模配置 + 配额）、`应用与能力中心`（先序缩进授权树 + 全栈 `.tgz` 一键起容器［自动注入内网 `pypi:8080` 源安装离线依赖］+ **`内网软件源`** 主页签［`Python (pip) / Node (npm) / 驱动与工具包` 批量上传、检索与二次确认移除］+ 审核巡检）、`知识与模板治理`、`模型、联网与审计`（双模出站 0 秒切换 + 连通性拨测内联预填加白［不污染安全审计表］+ 全中文工具标签轨迹回放）。 | 准入策略持久化于 `platform_config` 并实时联动 Hub 拦截与容器关停；三类软件源写操作经 `/api/admin/pypi/packages`、`/api/admin/mirrors/npm`、`/api/admin/mirrors/artifacts` 转发至 `pypi:8081` 或 `verdaccio`（`market-bot`）并记入 `action_log`；双模出站策略实时驱动 `egress-proxy:3128`。 |

---

## 二、业务架构

```mermaid
flowchart TB
    subgraph 使用侧["内网获准入部门员工与特批人员"]
        U["员工 / 团队协作者 / 业务角色（ISC 实名组织归属 + 平台准入放行）"]
    end
    subgraph 治理侧["平台治理侧"]
        PA["平台管理员（platform-admin，准入保底放行）"]
    end
    subgraph 底座核心["信通千问平台底座（dsh-web-intranet）"]
        ACC["统一身份、四级组织同步与双模平台准入控制（ISC_SSO + scoped/all）"]
        DE["同构数字员工、顶部引用条带与自由装备组合（Preset + Skill + 扩展工具连接器）"]
        LIB["个人与团队协同资料库（模板中心 / OnlyOffice 协同 / Tiptap 多版本回滚 / PG 检索）"]
        WRK["工具箱（组织级能力广场 + 内网软件源只读检索 + 智能工坊 + 连接器鉴权探活）"]
        PYPI["三合一内网软件与依赖源中心（pip + npm + 驱动工具库 · 零外网穿透 · 三端消费）"]
        PW["受控浏览器自动化（防反控管理后台 + 超时存活不强杀 + ISC与具体业务系统同步代填 + 中文精准红框留痕）"]
        SEC["唯一模型池网关 + 双模受控出站代理（egress-proxy）+ 静态合规审计"]
    end
    subgraph 业务应用侧["独立业务应用仓（一场景一独立仓）"]
        APP["重型 GUI 业务应用（如 dsh-supervision「督办」、全栈一体包应用）<br/>按组织授权直挂侧栏，支持运行期免重启热挂载与移除"]
    end

    U -->|单点登录 + 准入校验 / 本机免密 pip·npm·直链拉包| ACC & PYPI
    ACC --> DE & LIB & WRK & APP
    DE --> LIB & PW & PYPI
    APP -.->|构建期拉取离线驱动与组件| PYPI
    WRK -->|热组装/共享| DE
    PA -->|配准入/管软件源/授权应用/审上架/切出站模式/查审计/切模型池| ACC & WRK & PYPI & LIB & SEC
```

---

## 三、应用架构

```mermaid
flowchart LR
    Browser["员工浏览器 / 研发本机终端"]

    subgraph Hub["hub（对外唯一入口 :8000）"]
        CHP["configurable-http-proxy :8000<br/>（extra_routes 同源只读 /pypi/simple/ · /npm/ · /artifacts/）"]
        AUTH["IscAuthenticator（多标签 state 池 + 平台准入拦截 403 中文页）"]
        SPAWN["IntranetSpawner + guardian :8091（dsh-app-* 构建自动注入 pypi:8080 源）"]
    end

    subgraph Plat["platform :8000（internal · 预装数据库底层 C 库）"]
        OPS["运营管理台 /ops（五大治理模块）"]
        AUTHAPI["共用会话(whoami含employ_no) + 准入策略 API + /api/idp/directory + 双层凭据保险箱(/vault & /vault/systems)"]
        CATAPI["能力目录 + 全栈应用同源网关 + 三合一软件源治理(/api/pypi & /api/mirrors/*) + 上架审核打包器"]
        LIBAPI["OnlyOffice/Tiptap 协同资料库 + PG 分块检索 + 内置办公精算 MCP"]
        SECAPI["双模出站策略 + 唯一模型池映射 + 静态审计归并"]
    end

    subgraph Egress["egress-proxy :3128 + onlyoffice"]
        EGP["egress-proxy :3128（默认放行 / 严格白名单 0 秒热切换）"]
        OO["onlyoffice/documentserver（JWT 同源协同）"]
    end

    subgraph Scn["已注册业务应用服务（compose 独立服务或 .tgz 自动拉起的 dsh-app-* 容器）"]
        SCNAPI["独立业务 API（经 /services/* 或 /services/platform/apps/* 同源网关）"]
    end

    subgraph Reg["三合一内网软件与依赖源（internal · 零外网穿透）"]
        NPM["verdaccio :4873 内网 npm 源（publish/unpublish 限 market-bot · 含 @dsh-web/ui 与能力包）"]
        PYPI80["pypi :8080 只读门面（/simple/ · /artifacts/* · /npm 只读反代重写 tarball）"]
        PYPI81["pypi :8081 受控管理口（/internal/packages & artifacts · Bearer DSH_PLATFORM_API_TOKEN）"]
    end

    subgraph Inst["每用户隔离实例容器 dsh-web-&lt;user&gt;（预装数据库底层 C 库）"]
        IPT["start.sh 内核级 netns iptables + host-token.mjs 单点宿主令牌<br/>放行 pypi/verdaccio 并入 NO_PROXY · 预写 pip.conf 免参装入 ~/.local · 外网强制经 egress-proxy:3128"]
        FUL["fulfill-plugins.sh（启动期静态履约）<br/>+ dsh-web-market（运行期免重启热挂载全栈应用 / 收口 tool-web fetch-only）"]
        DSH["dsh web :3080（样式一专员抬头 + 顶部引用条带 + @资料检索 + 工作区仅留 /delete-session）"]
        PWG["browser-gate.mjs + playwright-mcp.json 受控浏览器门禁<br/>禁反登后台 · 22s超时存活不强杀 · ISC+业务系统同步前置代填 · 中文精准红框双推"]
        AW["audit-watch.mjs（采集会话全轨迹与自动化关键帧归档）"]
    end

    GW["model-gateway :4000（唯一对外模型入口 → 主备上游池）"]

    Browser --> CHP --> AUTH
    CHP --> OPS & SCNAPI & DSH & OO & PYPI80
    PYPI80 -->|"仅放行 GET/HEAD"| NPM
    SPAWN --> Inst & Scn & PYPI80
    CATAPI --> PYPI81 & NPM
    FUL --> CATAPI & NPM
    IPT --> EGP --> SECAPI
    DSH --> GW & LIBAPI & PWG & SCNAPI & PYPI80 & NPM
    AW & PWG --> SECAPI
```

---

## 四、数据架构

```mermaid
flowchart TB
    subgraph 身份与授权域["platform-db · 身份、准入与目录授权"]
        ISC[("isc_users / isc_bizorgs / isc_user_orgs<br/>四级组织树与多组织兼职关系")]
        CAT[("catalog_items / workshop_items / publish_requests / user_enables<br/>业务应用·数字员工·技能·扩展工具连接器目录、组织子树授权与审核单")]
        CRED[("user_vault_credentials 等个人凭据保险箱表<br/>AES-256-GCM 个人统一认证与具体业务系统登录凭据密文")]
    end

    subgraph 资料库与安全审计域["platform-db · 资料库、准入出站配置与审计"]
        LIBD[("library_spaces / library_docs / library_doc_versions / library_doc_chunks<br/>团队空间权限、OnlyOffice/Tiptap 递增历史版本与 PG 分块全文索引")]
        EGR[("egress_whitelist / platform_config<br/>双模出站规则、平台准入策略 platform_access_policy 与唯一模型池映射")]
        AUD[("action_log / audit_browser_frames<br/>静态合规审计流水、员工受控外联拦截记录、会话全轨迹与受控浏览器关键帧")]
    end

    subgraph 离线制品持久卷["pypi-data & verdaccio-data · 随 backup.sh 自动备份"]
        PYPID[("pypi-data（/data/packages Python 轮子 + /data/artifacts 四类驱动工具包）<br/>verdaccio-data（@dsh-web/ui、通用 npm 包与平台能力 tgz）")]
    end

    subgraph 场景独立域["platform-db 或 dsh-app-* 持久卷 · 外部业务应用自管"]
        SUP[("&lt;scenario&gt;_* 表或独立容器 /data 持久卷<br/>业务应用自有数据与迁移链，底座零触碰")]
    end

    subgraph 个人实例持久卷["每用户独立卷 dsh-web-&lt;user&gt;"]
        UD[("/home/dsh/.dsh + /home/dsh/.local + /home/dsh/工作空间<br/>静默月度归档产出 / pip 离线安装目录 / custom-presets/ 个人数字员工与技能 / 会话 .jsonl.zstd")]
    end

    CAT --> UD
    PYPID --> UD
    LIBD <--> UD
    UD --> AUD
```

---

## 五、技术架构与安全边界

1. **双层平台准入硬拦截与受控出站代理（Zero-Trust Access & Egress）**：未纳入 `platform_access_policy` 准入范围的账号在 Hub 与平台 API 双层 `403` 拦截，绝不分配或唤醒容器，缩窄范围时自动停止被移出者容器；实例容器启动阶段由 `NET_ADMIN` 写入 `iptables` 默认拒绝直连外网且实例间互不可达（显式放行 `pypi`、`verdaccio` 等底座内网服务），受控浏览器与远程工具统一经 `egress-proxy:3128` 动态执行双模出站控制（默认放行 / 严格白名单 0 秒热切）。
2. **受控浏览器防反控后台、防级联超时与双层凭据零泄露**：移除常驻 `Xvfb + x11vnc + websockify` 远程桌面栈；无头 Chromium 按需拉起、闲置 2 分钟自动销毁，`playwright-mcp.json` 显式配置合理操作/导航超时（`8000ms / 15000ms`）与 `snapshot.boxes: true`，`browser-gate.mjs` 单次调用超时收敛至约 `22s`（页面超时但进程存活时严禁强杀重启或重放超时请求，仅当 `@playwright/mcp` 真正异常断连时自动重拉重试）；**强制阻断访问及代填 `/services/platform/ops`、`/api/admin/*`、`/hub/admin` 防智能体借管理员会话反向操作后台**，经 `/api/instance/vault/autofill`（校验 `X-DSH-Vault-Gate-Key` + 精确 `origin`）对官方 `ISC_SSO` 或员工已登记具体业务系统登录页在返回模型前同步完成 CDP 脱敏代填提交、抓拍掩码态「自动登录已代填」关键帧并直接返回登录后的业务快照，全程阻断针对登录页与密码框的 `browser_evaluate` 读取；实例宿主侧统一经单点模块 `/opt/dsh-web/host-token.mjs` 读取宿主令牌。
3. **三合一内网软件源「读免密、写严控」双面隔离与数据库底层运行库预装**：底座不内置系统级 `apt` 源与容器镜像仓库（容器镜像归口信通云现有 Harbor 或 `offline-export.sh` 离线导入），在 `instance` 与 `platform`（含全栈基座）镜像内预先装齐 `libpq5`、`unixodbc`、`libmariadb3` 等数据库客户端底层 C 动态库及 `pymysql`、`psycopg2-binary`；对外通过 Hub `extra_routes` 统一转发至物理只读端口 `pypi:8080`（仅响应 `GET/HEAD`），免密暴露 `/pypi/simple/`（PEP 503 `#sha256` 相对链接）、`/npm/`（反向代理 `verdaccio:4873` 并重写 tarball 至 `${PUBLIC_ORIGIN}/npm/...`，彻底阻断外部 `PUT/POST/DELETE`）及 `/artifacts/{category}/{filename}`（`db-drivers` / `runtimes` / `cli-tools` / `fonts-docs` 直链下载）；写操作物理隔离在 `dsh-web-internal` 内网——`pypi:8081` 强制校验 `Bearer ${DSH_PLATFORM_API_TOKEN}`，`verdaccio` 收紧 `publish/unpublish: $authenticated` 仅允许 `market-bot`（`MARKET_BOT_PASSWORD`）发包删包（自动同步 `@dsh-web/ui`），统一经 `platform` 校验 `platform-admin` + 同源 `Origin` 与归档合法性后落盘并记入 `action_log`。
4. **真 ISC 切换四处固定接缝**：认证 `deploy/hub/isc_auth.py`（`mock-isc` 另附 `/biz-demo/sso` 与 `/biz-demo/login` 双模式业务登录测试入口）、身份提供方显示名 `deploy/platform/app/identity.py`（已移除无用空壳 `mirror_audit`）与名录同步 `/api/idp/isc/soap` & `/sync`、平台管理员与准入策略表 `platform_user_roles` / `platform_config`、共用会话 `dsh-platform-session`，切真 ISC 时业务与底座代码零改动（见 [`docs/deployment.md`](deployment.md)）。
