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
        W1["1. 对话（通用助手 + 折叠式极速/思考单胶囊 + 写作/PPT/数据/记录会议胶囊 + 原生 DSH 语音转文字）<br/>顶栏公告横幅 · 全局 Ctrl/Cmd+K 指令面板 · 一键问题反馈"]
        W2["2. 资料库（1:1 映射工作空间 + 7天回收站 .trash + 200MB 流式上传）<br/>Univer 0.6.2 (.docx/.xlsx) 默认直编 · .pptx/.ofd/.pdf/旧 Office 高清页卡与全文检索"]
        W3["3. 工具箱（零重点推广置顶 · 正交三栏）<br/>能力目录(开关+视频/手册) + 我的工坊(自建组装) + 开发者中心(开放接口手册/离线软件源/自测脚手架)"]
        W4["4. 已授权独立业务应用（如：重点工作督办 / 项目全过程智能审计）<br/>纯 .tgz 托管容器与前端同源挂载 + 复用 @dsh-web/ui 与开放网关"]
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

## 三、全平台七大端到端业务与治理链路（长期演进与一致性巡检主轴）

为杜绝跨模块改漏、前后术语打架或重复造轮子，全平台底座、公共服务与外部独立业务场景统一收敛为以下 **7 条端到端闭环链路**（配套长期治理技能 `.agents/skills/dsh-chain-governance/SKILL.md` 与 `tools/repo-check.py` `R7` 自动门禁）：

| 链路编号 | 端到端链路（从源头配置到终端触点） | 唯一复用原语与一致性硬契约 |
| --- | --- | --- |
| **链路 1：品牌视觉、主题与导航** | `/ops` 系统与公告设置（`product_name` / `announcement`）→ `/api/public/config` → Hub 门户 6 模板 / 平台 403 页 / 运营管理台 `/ops` / 服务中心 `/api-docs` / PWA Manifest / 工作台侧栏+Hero+标签页标题+分享长图水印 / 独立场景顶栏 | 单一脉冲棱镜徽标（`BRAND_LOGO_DATA_URI` 与同源 `brand-logo.png`）；修改产品名全端实时生效；浅/深双色跨工作台、`/ops`、门户与服务中心同源同步；`/ops` 全站统一命名 **「运营管理台」**；`--q-top-banner-h` 仅声明于 `:root` |
| **链路 2：认证准入与热实例秒进** | ISC OAuth2/CAS 3.0 → Hub 准入核验 → `/ops → 基础管控 → 用户与权限及实例配额`（按认证源自适应一步建号设密赋权 + 状态胶囊与全字段多词即时搜索 + Excel 预检导入 + `0ms` 缓存驱逐）→ `guardian` 后台自动预热池（`25~90ms` 命中）→ `start.sh` 单通 Golden Profile + `dsh web` 与 `standaloneproxy` 并行拉起 | 零组织树鉴权且兼容 PG 原生 `JSON` 档案标签；默认 `4g` 内存与 `24h`（`1440` 分钟）空闲保活；窄屏 `< 900px` 表格自动取消右侧操作列 `sticky` 遮挡；预热态点击即进（`< 100ms`），持久卷温启动并行压缩至 `< 10s` |
| **链路 3：三层动态模型路由与可编排前置快判** | `/ops → 运营管控 → 模型路由配置`（① 候选节点库测速/探测/`+同地址加模型`/离线 `@scalar/api-client` 原始发包调试 → ② 自由增删改排逻辑模型档位［出厂种子 `dsh-fast / dsh-default / dsh-vl`，支持多节点权重策略、跨档回退、`thinking_mode`、`extra_body` JSON、`ptc_enabled`、`visible_in_chat`］→ ③ 可独立启停编排的 System-One 前置路由与在线单句试路由）→ 实例回环 `127.0.0.1:18935/api/open/v1/llm/v1` → `open_gateway` + `model-gateway` → 工作台动态档位胶囊与场景模型选择 | 根地址 `/v1` 探测与保存归一化一致；至少保留 1 个启用且绑定节点的默认对话档位；工作台屏蔽底层物理模型 ID，仅 1 个可见档位时自动收敛免切换器、`>=2` 个可见档位动态渲染菜单并联动 `ptc_enabled` |
| **链路 4：原生语音、会议纪要、资料库与高速文档表面** | ① 对话框右下角**原生语音转文字**：复用 `@deepseek-ai/dsh-experimental-{speech-to-text,api-speech-to-text,client-ui-voice-input}`（`conversation.input.activity` 声波条 + Lexical 版本化草稿插入）+ `dsh-web-speech.mjs` 对接可动态重绑的 `speech_asr` 能力槽；② 场景胶囊 **「记录会议」**：`MeetingMinutesDrawer` 30s 分片录音/传音频 → `speech_diarize` 声纹分离 → 标准 `.docx` 纪要；③ **个人资料库与高速 `<DocumentSurface />`**：全链路 `200MB` 上限 + 7 天 `.trash/` + Univer 后台静默预热 Gateway / 常驻导入热进程 / `.gz` 强缓存 / SHA-256 缓冲快照秒开 | 对话短语音 100% 复用 DSH 原生组件零自研 DOM 轮子；`.docx/.xlsx/.csv/.tsv` 默认直进 Univer 在线编辑，`.pptx/.pdf/.ofd` 与旧版 Office 统一走 `doc-service` 高清逐页版式预览（严禁宣称 `.pptx` 在线编辑） |
| **链路 5：纯底座、独立场景 `.tgz` 热参数与万物皆服务转插件** | ① 独立业务仓 → `/api/admin/catalog/preflight` 七项沙箱预检 → `catalog.py` 发布 Verdaccio + 分库 `dsh_app_<id>` + `guardian` 托管容器（`:32200~32299`，支持在线运行参数与默认模型档位 `<1s` 免重打包热重载）；② `/ops → 公共能力与服务编排`（离线 `@scalar/api-client` 调试 + `cURL`/OpenAPI/Postman 导入 + 勾选 `expose_as_plugin` 自动编译为 `open-svc-<id>` MCP 连接器热挂载至「通用助手」+ 标准能力槽动态重绑） | 底座仓零垂直业务代码、术语与种子残留；外部 HTTP 服务零写码即插即用转智能体插件，且同步合并至 `/api/open/v1/openapi.json` |
| **链路 6：工具箱三栏、工坊、服务中心与离线源** | 工作台「工具箱」（`能力目录` \| `我的工坊` \| `开发者中心［开放接口手册 / 内网离线软件源 / 扩展包离线自测与脚手架］`）↔ 旁路视频/手册与中文技能名映射 ↔ 离线 Scalar 服务中心 ↔ `pypi + verdaccio` ↔ `/ops → 基础管控 → 离线软件源与数据备份` | 零「能力广场 / 应用与能力中心」退役文案；工坊草稿完整保留连接器请求头；补包指引精准对应 `/ops` 真实路径 |
| **链路 7：反馈工单、只读轨迹巡检、围栏与备份** | 工作台一键问题反馈（带 `session_id`）→ `/ops → 运维监控`（反馈工单 / 容器日志 / 安全围栏 `open-whitelist` / 统一审计日志）→ 新标签页 `#inspect_session` 原生轨迹只读巡检（`front-proxy.cjs` `403` 硬护栏）→ `dshctl.sh doctor / backup-auto / export / import` | 巡检态服务端硬阻断一切写删且返回本人工作台自动清锁；26 张核心逻辑表与持久卷跨环境无损迁移 |

---

## 四、技术架构与网安合规边界

1. **100% 公网标准包兼容与旁路运营解耦**：`.tgz`、`SKILL.md`、MCP 零私有字段篡改，展陈视频与手册独立落 `dsh-catalog-media` 命名卷。
2. **源头直改零组织树依赖与 0ms 权限驱逐**：底座与业务场景均不依赖脆弱组织树，停用账号或撤回能力授权 0ms 同步清空进程内缓存。
3. **49 款真字库、`.ofd` 原生保真与原始证据零篡改**：受登录态保护按需流式提供公文字库；`.ofd` 经 `OFDRW` 原生解析；`.pptx` 与老 `.doc/.xls/.ppt` 默认高清逐页版式只读预览。
4. **原生轨迹巡检服务端硬护栏**：`front-proxy.cjs` 在实例入口服务端 `403` 阻断非属主管理员的终端、受控浏览器交互、SSO 状态与资料库写删请求，杜绝越权副作用。
