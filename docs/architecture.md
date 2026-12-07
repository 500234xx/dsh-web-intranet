# 架构视图与页面联动全图（「渝电小信」正式上线定版）

企业多用户智能体与数字员工平台底座（`dsh-web-intranet`，「渝电小信」）的三层统一语义架构、全平台页面联动总表与 `5 × 16C/32G` 生产集群拓扑。行为契约以 [`docs/specs/platform.md`](specs/platform.md) 与 [`GLOSSARY.md`](../GLOSSARY.md) 为准，架构决策见 [`docs/adr/0006-foundation-convergence-personal-library-and-five-stack-cluster.md`](adr/0006-foundation-convergence-personal-library-and-five-stack-cluster.md)、[`docs/adr/0007-isc-cas-real-integration.md`](adr/0007-isc-cas-real-integration.md)、[`docs/adr/0008-production-v3-native-bundle-gateway-and-fast-boot.md`](adr/0008-production-v3-native-bundle-gateway-and-fast-boot.md) 与 [`docs/adr/0009-xiaoxin-user-acl-system-one-ptc-and-native-trajectory.md`](adr/0009-xiaoxin-user-acl-system-one-ptc-and-native-trajectory.md)，上游定制边界见 [`docs/agents/customization.md`](agents/customization.md)。

## 〇、访问面分层（单一高端口入口 `31081`，支持一键自签 HTTPS，分层不分权）

全部访问面共用唯一对外高端口入口（生产标准 `:31081` 及其 `/services/*`，支持自签根 CA + SAN HTTPS 终结与独立 HTTP 引导跳转端口，另经同源路由暴露只读三合一内网软件源 `/pypi/simple/`、`/npm/` 与 `/artifacts/`），凭平台会话一次登录处处可达，**平台管理员 ≠ 业务应用管理员**：

| 层 | 访问面 | 管什么 |
| --- | --- | --- |
| L0 身份与人员准入 | ISC OAuth2 / CAS 3.0 统一登录 + 以用户为中心的极简人员与能力授权门禁 | 谁能进、能用什么：按人员直接管控平台登录准入与可用场景/插件/数字员工勾选清单（支持 Excel 一表批量导入，零组织树强依赖；未获准入双层 `403` 零容器唤醒，撤权 0ms 即时清缓存） |
| L1 平台 | 个人工作台 `/user/<名>/`（对话 / 资料库 / 工具箱 / 记录会议 / `Ctrl+K`）+ 服务中心 `/services/platform/api-docs` + 运营管理台 `/services/platform/ops` + 双向流式开放网关 `/services/platform/api/open/v1/*` | 平台怎么跑：Golden Profile 秒级隔离实例（`32300~32499`）、三步模型路由流水线（算力节点库 → 极速/思考/视觉三池权重分流 → 前置快速决策模型一站绑定）、同源流式资料库与无损异步 `agent/chat`、`doc-service`（含 `OFDRW` `.ofd`）+ 49 款真字库 + Univer 0.6.2、旁路展陈媒体与 `.xlsx` 成效报表、管理员跨实例原生轨迹只读巡检（`front-proxy` 硬护栏） |
| L2 业务 | 已授权原生业务应用（如「重点工作督办」「项目全过程智能审计」，100% 原生 DSH Bundle 挂载侧栏，底座零硬编码耦合） | 业务怎么转：独立托管后端容器（`32200~32299`，自动注入 `DSH_OPEN_API_URL` 与分库 `DSH_APP_DB_URL`）或宿主工具流承载场景业务，内部按人员与 Excel 独立维护业务角色与归口 |

---

## 一、双面视角与极简页面联动总表

```mermaid
flowchart LR
    subgraph ADMIN["管理面 —— 运营管理台 /services/platform/ops（青衡 2.0 四大板块 · SWR 秒切）"]
        O1["1. 数据看板<br/>核心指标卡 + 分场景/分单位日汇总成效表 + 一键导出三Sheet .xlsx"]
        O2["2. 运营管控<br/>① 应用与数字员工(PTC热开关 + 旁路视频/手册/归口维护)<br/>② 公共能力与接入密钥(内置就绪能力 vs 外部算力挂载池双表 + subjects密钥)<br/>③ 模型路由配置(三步流水线：节点库 → 三池权重分流 → 前置决策模型绑定)"]
        O3["3. 运维监控<br/>① 用户反馈工单(直跳原生轨迹) + 链路诊断与免SSH日志<br/>② 安全围栏策略(双模出站0秒切换)<br/>③ 统一审计日志(红框关键帧 + 新标签页原生轨迹只读巡检)"]
        O4["4. 基础管控<br/>① 用户与权限(按人员准入与能力赋权 + Excel预检与正式导入)<br/>② 离线软件源与逻辑备份(--exclude-media)"]
    end
    subgraph USER["员工面 —— 渝电小信个人工作台 /user/&lt;账号&gt;/（热实例预拉起 &lt;1s 秒进 · 60fps 丝滑）"]
        W1["1. 对话（通用助手 + 折叠式极速/思考单胶囊 + 写作/PPT/数据/记录会议胶囊 + 右下独立语音转文字）<br/>顶栏公告横幅 · 全局 Ctrl/Cmd+K 指令面板 · 一键问题反馈"]
        W2["2. 资料库（1:1 映射工作空间 + 7天回收站 .trash + 配额水位）<br/>Univer 0.6.2 预览即编辑 · .ofd/.pdf/旧 Office 免 PDFium 高清页卡与全文检索"]
        W3["3. 工具箱（零重点推广置顶 · 正交三栏）<br/>能力目录(开关+视频/手册) + 我的工坊(自建组装) + 开发者中心(三子页签：API手册/软件源/兼容性自测)"]
        W4["4. 已授权独立业务应用（如：重点工作督办 / 项目全过程智能审计）<br/>原生 DSH Bundle 挂载 + 统一复用 Univer 文档表面与开放网关"]
    end
    O4 -.->|"按人员准入与能力赋权 (0ms即时生效)"| USER
    O2 -.->|"旁路展陈 / 极速PTC与思考路由 / 双向开放服务"| W1 & W3 & W4
    O3 -.->|"front-proxy 只读护栏下新标签页巡检原生轨迹"| W1
    W1 & W2 & W3 & W4 -.->|"真实交互日活 + 问题反馈工单 + 轨迹流水统一入账"| O3 & O1
```

---

## 二、五子栈解耦集群、`31081+` 端口矩阵与 `5 × 16C/32G` 生产落位拓扑

```mermaid
flowchart TB
    ELB["统一入口负载均衡 ELB (:31081 HTTPS/HTTP 正式主口 / :31082 灰度备口 · 开启 WSS)"]

    subgraph CTRL1["控制与存储主节点 (CCE01 · 16C/32G · 挂载 2TB 云块盘 /data)"]
        HUB["hub :31081 对外 / :32101 内网 API<br/>ISC 三模认证 · 自签/正式 TLS · 早高峰平滑唤醒"]
        PLAT["platform :32102<br/>/ops 四板块 · 0ms缓存驱逐 · /api/open/v1/* 双向真流式网关"]
        MGW["model-gateway :32104<br/>极速/思考逻辑池 + 思考参数方言转换"]
        EGP["egress-proxy :32103"]
        MIR["pypi :32105/:32106 + verdaccio :32107"]
        PG[("PostgreSQL 16 / RDS<br/>连接池 20+30 · 东八区日汇总表")]
    end

    subgraph CTRL2["公共文档引擎与托管组件服务节点 (CCE02 · 16C/32G)"]
        DOCS["doc-service 双副本 :32110, :32111<br/>LibreOffice + OFDRW(.ofd) + 49款真字库 + 7z"]
        APPS["guardian 托管全栈应用池 :32200~32299<br/>dsh-app-supervision / dsh-app-audit (自动注入 DSH_OPEN_API_URL + 健康自愈)"]
    end

    subgraph WORKERS["员工隔离实例专职计算池 DSH_DOCKER_HOSTS (CCE03 ~ CCE05 · 3×16C/32G Docker)"]
        WPOOL["dsh-web-&lt;user&gt; 容器池 (宿主端口池 :32300~32499 · 单实例默认 4g 限额 + 热实例预热池)<br/>本地高速盘：golden-profile (10默认插件预烘焙) + ptc-runtime-node<br/>NFSv4 挂载：工作空间(含.trash) + 轻量会话状态 + /opt/dsh-fonts(49款字库只读)"]
    end

    subgraph EXT["外部已部署算力与企业基础设施（万物皆服务热插拔）"]
        ISC["重庆 ISC_SSO 统一认证源"]
        AI["外部已部署模型与多模态服务池<br/>(极速/思考大模型 · System-One 快速决策 · OCR/MinerU · voice-desk 语音转写与声纹分离 · 生图)"]
    end

    ELB --> HUB
    HUB --> PLAT & MIR & WPOOL
    PLAT --> PG & MIR & MGW & DOCS & APPS & AI
    MGW --> AI
    HUB & PLAT --> ISC
    WPOOL --> MGW & PLAT & EGP & MIR & APPS
```

---

## 三、技术架构与网安合规边界

1. **100% 公网标准包兼容与旁路运营解耦**：`.tgz`、`SKILL.md`、MCP 零私有字段篡改，展陈视频与手册独立落 `dsh-catalog-media` 命名卷。
2. **源头直改零组织树依赖与 0ms 权限驱逐**：底座与业务场景均不依赖脆弱组织树，停用账号或撤回能力授权 0ms 同步清空进程内缓存。
3. **49 款真字库、`.ofd` 原生保真与原始证据零篡改**：受登录态保护按需流式提供公文字库；`.ofd` 经 `OFDRW` 原生解析；老 `.doc/.xls/.ppt` 默认只读 PDF 预览。
4. **原生轨迹巡检服务端硬护栏**：`front-proxy.cjs` 在实例入口服务端 `403` 阻断非属主管理员的终端、受控浏览器交互、SSO 状态与资料库写删请求，杜绝越权副作用。
