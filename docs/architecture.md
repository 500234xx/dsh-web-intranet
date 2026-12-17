# 架构视图与页面联动全图（「渝电小信」正式上线定版）

企业多用户智能体与数字员工平台底座（`dsh-web-intranet`，「渝电小信」）的三层统一语义架构、全平台页面联动总表与 `5 × 16C/32G` 生产集群拓扑。行为契约以 [`docs/specs/platform.md`](specs/platform.md) 与 [`GLOSSARY.md`](../GLOSSARY.md) 为准，架构决策见 [`docs/adr/0006-foundation-convergence-personal-library-and-five-stack-cluster.md`](adr/0006-foundation-convergence-personal-library-and-five-stack-cluster.md)、[`docs/adr/0007-isc-cas-real-integration.md`](adr/0007-isc-cas-real-integration.md)、[`docs/adr/0008-production-v3-native-bundle-gateway-and-fast-boot.md`](adr/0008-production-v3-native-bundle-gateway-and-fast-boot.md) 与 [`docs/adr/0009-xiaoxin-user-acl-system-one-ptc-and-native-trajectory.md`](adr/0009-xiaoxin-user-acl-system-one-ptc-and-native-trajectory.md)，上游定制边界见 [`docs/agents/customization.md`](agents/customization.md)。

## 〇、访问面分层（单一高端口入口 `31081`，支持一键自签 HTTPS，分层不分权）

全部访问面共用唯一对外高端口入口（生产标准 `:31081` 及其 `/services/*`，支持自签根 CA + SAN HTTPS 终结与独立 HTTP 引导跳转端口，另经同源路由暴露只读三合一内网软件源 `/pypi/simple/`、`/npm/` 与 `/artifacts/`），凭平台会话一次登录处处可达，**平台管理员 ≠ 业务应用管理员**：

| 层 | 访问面 | 管什么 |
| --- | --- | --- |
| L0 身份与人员准入 | ISC OAuth2 / CAS 3.0 统一登录 + 以用户为中心的极简人员与能力授权门禁 | 谁能进、能用什么：按人员直接管控平台登录准入与可用场景/插件/数字员工勾选清单（支持 Excel 一表批量导入，零组织树强依赖；未获准入双层 `403` 零容器唤醒，撤权 0ms 即时清缓存） |
| L1 平台 | 个人工作台 `/user/<名>/`（对话 / 资料库 / 演示文稿 / 会议纪要 / 定时任务 / 工具箱 / `Ctrl+K`）+ 服务中心 `/services/platform/api-docs` + 运营管理台 `/services/platform/ops` + 双向流式开放网关 `/services/platform/api/open/v1/*` | 平台怎么跑：Golden Profile 秒级隔离实例（`32300~32499`）、极简模型与基础引擎路由管线（5/4 要素多实例池 → 极速/思考双档逻辑路由［原生多模态识图］→ TypeSafe Jev System-One 前置自动升档）、同源流式资料库与无损异步 `agent/chat`、`doc-service`（含 `OFDRW` `.ofd`）+ 49 款真字库 + Univer 0.6.2、旁路展陈媒体与 `.xlsx` 成效报表、管理员跨实例原生轨迹只读巡检（`front-proxy` 硬护栏） |
| L2 业务 | 已授权原生业务应用（如「重点工作督办」「项目全过程智能审计」，100% 原生 DSH Bundle 挂载侧栏，底座零硬编码耦合） | 业务怎么转：独立托管后端容器（`32200~32299`，自动注入 `DSH_OPEN_API_URL` 与分库 `DSH_APP_DB_URL`）或宿主工具流承载场景业务，内部按人员与 Excel 独立维护业务角色与归口 |

---

## 一、双面视角与极简页面联动总表

```mermaid
flowchart LR
    subgraph ADMIN["管理面 —— 运营管理台 /services/platform/ops（青衡 2.0 七大扁平直达面板 · SWR 秒切）"]
        O1["运行总览<br/>核心指标卡 + 分场景/分单位日汇总成效表 + 一键导出三Sheet .xlsx"]
        O2["服务与模型<br/>大模型服务(5要素全量URL直探) | HTTP服务与基础引擎(4要素/vision内联切换/一键转MCP/双向健康胶囊/原生单层调试)"]
        O3["路由与编排<br/>三页签(逻辑档位与前置路由 | 在线对话与A/B沙箱 | 外部调用密钥ak-*)"]
        O4["能力目录<br/>应用与插件(.tgz) · 技能(.zip/.md导入导出) · MCP(HTTP/stdio/OpenAPI三模式)<br/>统一配置与展陈 · 除4项核心底座外全品类真下架"]
        O5["人员与权限<br/>三选一准入 + 人员档案授权抽屉 ↔ 按能力批量选人 + 全量ISC与非ISC测试账号清理 + Excel导入"]
        O6["操作审计（原样保留）<br/>红框关键帧分栏回放 + 新标签页原生轨迹只读巡检 + 安全流水CSV导出"]
        O7["运维与安全<br/>用户反馈工单(直跳原生轨迹) + 容器日志 + 出站围栏 + 离线软件源与34表逻辑备份"]
    end
    subgraph USER["员工面 —— 渝电小信个人工作台 /user/&lt;账号&gt;/（热实例预拉起 &lt;1s 秒进 · 60fps 丝滑）"]
        W1["1. 对话与极简 4 项中性侧栏（新会话 · 资料库 · 定时任务 · 工具箱 ›）<br/>全能通用助手 + 原生语音转文字 + 顶栏公告横幅 · 全局 Ctrl/Cmd+K · 一键反馈"]
        W2["2. 资料库与文档批处理（我的资料 + 原地共享协同 + 公司多Token知识库 + 左侧固定文档批处理入口 + 7天回收站 .trash）<br/>Univer 默认直编 + Plan B1 开源多人实时协同 · 离线全格式文档批处理(Word/PDF/OFD/压缩包/OCR)"]
        W3["3. 统一「工具箱 ›」右缘外弹平铺浮层与完整五类工具箱（「更多…」直达）<br/>平铺直达演示文稿 · 会议纪要 · 已授权业务应用（支持星标钉选） + 完整五类目录与开发者中心"]
        W4["4. 独立业务应用（纯 .tgz 托管容器与前端同源挂载）<br/>经「工具箱 ›」一键打开或星标钉选至左侧栏「已钉选」区 · 复用 @dsh-web/ui 与开放网关"]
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
        PLAT["platform :32102<br/>/ops 七大扁平面板(含知识底座与协同) · 0ms缓存驱逐 · /api/open/v1/*(含collab与sgcc-bdc桥接)"]
        COLLAB["univer-collab :8095 (仅内网)<br/>Plan B1 纯开源多人实时协同引擎 (Univer Core + Yjs + ws)"]
        MGW["model-gateway :32104<br/>极速/思考逻辑池 + 思考参数方言转换"]
        EGP["egress-proxy :32103"]
        MIR["pypi :32105/:32106 + verdaccio :32107"]
        APPS["guardian 托管全栈应用池 :32200~32299<br/>dsh-app-* (独立 PG 分库 + /data 持久卷 + 免重编热更新)"]
        PG[("PostgreSQL 16 / RDS<br/>连接池 20+30 · 东八区日汇总表")]
    end

    subgraph CTRL2["公共文档引擎与轻量辅助节点 (CCE02 · 16C/32G)"]
        DOCS["doc-service 双副本 :32110, :32111<br/>LibreOffice + OFDRW(.ofd) + 49款真字库 + 7z"]
    end

    subgraph WORKERS["员工隔离实例专职计算池 DSH_DOCKER_HOSTS (CCE03 ~ CCE05 · 3×16C/32G Docker)"]
        WPOOL["dsh-web-&lt;user&gt; 容器池 (宿主端口池 :32300~32499 · 单实例默认 4g 限额 + 热实例预热池)<br/>本地高速盘：golden-profile (13默认+2按需插件体系) + ptc-runtime-node<br/>NFSv4 挂载：工作空间(含.trash) + 轻量会话状态 + /opt/dsh-fonts(49款字库只读)"]
    end

    subgraph EXT["外部已部署算力与企业基础设施（万物皆服务热插拔）"]
        ISC["重庆 ISC_SSO 统一认证源"]
        AI["外部已部署模型、多模态与企业知识底座<br/>(极速/思考大模型 · System-One 决策 · OCR/MinerU · voice-desk · 生图 · sgcc-bdc v1.7.3 知识底座)"]
    end

    ELB --> HUB
    HUB --> PLAT & MIR & WPOOL
    PLAT --> PG & COLLAB & MIR & MGW & DOCS & APPS & AI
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
| **链路 2：认证准入与热实例秒进** | ISC OAuth2/CAS 3.0 → Hub 准入核验 → `/ops → 人员与权限`（三选一平台准入策略、按人员与按能力批量选人双向授权［授权抽屉置顶准入与专项授权，中文字段去库表英文列名］、全量 ISC 字段与兼职多组织编辑［`manual_override` 防同步覆盖］、非 ISC 本地测试账号预览一键清理、按认证源自适应一步建号设密赋权 + 单位筛选与多词即时搜索 + Excel 预检导入 + `0ms` 缓存驱逐）→ `guardian` 后台自动预热池（`25~90ms` 命中）→ `start.sh` 单通 Golden Profile + `dsh web` 与 `standaloneproxy` 并行拉起 | 零组织树鉴权且兼容 PG 原生 `JSON` 档案标签；默认 `4g` 内存与 `24h`（`1440` 分钟）空闲保活；窄屏 `< 900px` 表格自动取消右侧操作列 `sticky` 遮挡；非 ISC 清理强制保护 `platform-admin` 与当前操作人；预热态点击即进（`< 100ms`），持久卷温启动并行压缩至 `< 10s` |
| **链路 3：极简资源接入、3 页签编排（标准 `reasoning_effort`）与原生 Jev 快判** | `/ops → 服务与模型` & `路由与编排`（① 服务与模型采用「大模型服务 \| HTTP 服务与基础引擎」双页签：大模型 5 要素［名称/model 编码/OpenAI|Anthropic/免鉴权|Bearer|自定义头/1~N 全量实例地址含权重与可选独立 Key/可选上下文窗口］且全量地址直探不测 `/models`，初始种子全可编删［`_deleted` 墓碑 + 至少 1 节点保底］；HTTP 服务与基础引擎 4 要素［名称标识分类/1~N 实例地址含独立 Key/默认鉴权/用途备注，`vision` 支持独立 OCR 或复用对话档位］并配青衡原生单层调试抽屉［模型对话调试 / Jev `/v1/systemone` 双栏纯 JSON 调试 / HTTP 原生调试］→ ② 路由与编排收敛为「逻辑档位与前置路由 \| 在线对话与 A/B 沙箱 \| 外部调用密钥」三页签，消费原生 System-One `noul` 概率前置升档）→ 实例回环 `127.0.0.1:18935/api/open/v1/llm/v1` → `open_gateway`（含 400 自动剥离 `reasoning_effort` 重试）+ `model-gateway` → 工作台动态档位胶囊与场景模型选择 | 填入全量接口地址所填即所发不拼接后缀；实例独立 Key 与自定义头零伪造 `Bearer`；至少保留 1 个启用且绑定节点的默认对话档位与 1 个模型节点；仅 1 个可见档位时工作台自动免切换器、`>=2` 个动态渲染并联动 `ptc_enabled` |
| **链路 4：原生语音、会议纪要与演示文稿工作台、资料库文档批处理、多人协同与双层多令牌知识检索** | ① 对话框右下角**原生语音转文字**：复用 `@deepseek-ai/dsh-experimental-{speech-to-text,api-speech-to-text,client-ui-voice-input}` + `dsh-web-speech.mjs` 对接平台语音接口；② 统一「工具箱 ›」右缘浮层直达（支持星标钉选至左侧栏）的 **「会议纪要」与「演示文稿」独立工作台**（分别归档于 `/home/dsh/工作空间/会议纪要/` 与 `/home/dsh/工作空间/演示文稿/`，接入 7 天 `.trash/`）：会议工作台支持 30s 分片录音/传音频 + 声纹分离 + 通讯录实名映射 + 点击句段跳秒回听 + 通用标准格式直出 `.docx` 纪要与 `.xlsx` 待办台账；③ **资料库、全格式文档批处理、Plan B1 开源多人协同与多令牌知识检索**：全容器删除统一收口 `/home/dsh/工作空间/.trash/`（含 `dsh-ppt`、会议纪要与 `deleteFile` 守卫）+ 左侧栏固定「实用工具 → 文档批处理」入口（Word 格式清洗/合册/旧版升级、PDF/OFD 水印/混排合并/拆分/抽表/OCR、`.zip/.rar/.7z` 预览解压）+ `univer-collab` 零到期锁多人协同 + 纯本地 L0/L1/L2 索引与 `sgcc-bdc v1.7.3`「平台公共多 Token + 员工个人多 Token」双层只读检索（同步开放 `/api/open/v1/kb/{spaces,search}`） | 对话短语音 100% 复用 DSH 原生组件；个人草稿切片严禁外推知识底座；全容器零桌面系统回收站/Finder 死入口；`.docx/.xlsx` 单人直编与多人实时协同零商业到期锁；`.pptx/.pdf/.ofd` 与旧版 Office 走 `doc-service` 高清逐页版式预览 |
| **链路 5：纯底座、独立场景 `.tgz` 热参数与开放标准 MCP / Skill 接入** | ① 独立业务仓或个人扩展包 → `/api/admin/catalog/preflight` 八项沙箱预检 → `catalog.py` 发布 Verdaccio + 分库 `dsh_app_<id>` + `guardian` 托管容器（`:32200~32299`，单令牌 `DSH_SERVICE_TOKEN` 同时直通 `/api/open/v1` 与 `/api/open/v1/llm/v1`，支持 `proxy_timeout_sec`［默认 `300s`］`<1s` 免重打包热重载；员工亦可在工具箱上传标准 `.tgz` 在本人容器隔离试用并走上架审批）；② `/ops → 能力目录` 与工具箱 100% 遵循开放标准：`Skill` 全面兼容 `agentskills.io` 多目录规范（PyYAML 无损保留 frontmatter，`SKILL.md` + `scripts/` + `references/` + `assets/` `.md/.zip`/文件夹导入导出），`MCP 连接器` 遵循 MCP `2025-03-26` 支持 `Streamable HTTP` / 真实 `SSE` / 隔离容器 `stdio` / `HTTP 转 MCP`（多服务 `mcpServers` JSON 导入导出 + `Tools/Resources/Prompts` 调试），除 4 项核心底座外全品类均支持真实下架且不自动复活；③ 管理员工作台侧严格执行与普通员工同等的能力可见性授权策略 | 底座仓零垂直业务代码、术语与种子残留；外网标准 `SKILL.md` 与 `mcpServers` JSON 零改造直接导入运行，开放服务同步合并入 `/api/open/v1/openapi.json` |
| **链路 6：工具箱单层五类用建合一、开发者中心、服务中心与离线源** | 工作台「工具箱」（`业务应用` \| `数字员工` \| `技能` \| `MCP 连接器` \| `工作台插件` 单层五类全开放用建合一 + 右上角 `开发者中心［开放接口手册 / 内网离线软件源 / 扩展包离线自测与脚手架］`）↔ 旁路视频/手册与中文技能名映射 ↔ 离线 Scalar 服务中心 ↔ `pypi + verdaccio` ↔ `/ops → 运维与安全 → 离线源与备份` | 零「能力广场 / 应用与能力中心 / 文档工具箱」撞名或退役文案；工具箱与 `/ops → 能力目录` 100% 五类同构且术语零分叉，基础技能与基础插件底部折叠且搜索自动展开；工坊草稿完整保留连接器请求头与环境变量；补包指引精准对应 `/ops` 真实路径 |
| **链路 7：反馈工单、只读轨迹巡检、围栏与备份** | 工作台一键问题反馈（带 `session_id`）→ `/ops → 运维与安全`（反馈工单 / 诊断与日志 / 联网围栏 `open-whitelist` / 离线源与备份）及独立「操作审计」面板 → 新标签页 `#inspect_session` 原生轨迹只读巡检（`front-proxy.cjs` `403` 硬护栏）→ `dshctl.sh doctor / backup-auto / export / import` | 巡检态服务端硬阻断一切写删且返回本人工作台自动清锁；34 张核心逻辑表（Alembic `0035`）与持久卷跨环境无损迁移 |

---

## 四、技术架构与网安合规边界

1. **100% 公网标准包兼容与旁路运营解耦**：`.tgz`、`SKILL.md`、MCP 零私有字段篡改，展陈视频与手册独立落 `dsh-catalog-media` 命名卷。
2. **源头直改零组织树依赖与 0ms 权限驱逐**：底座与业务场景均不依赖脆弱组织树，停用账号或撤回能力授权 0ms 同步清空进程内缓存。
3. **49 款真字库、`.ofd` 原生保真与原始证据零篡改**：受登录态保护按需流式提供公文字库；`.ofd` 经 `OFDRW` 原生解析；`.pptx` 与老 `.doc/.xls/.ppt` 默认高清逐页版式只读预览。
4. **原生轨迹巡检服务端硬护栏**：`front-proxy.cjs` 在实例入口服务端 `403` 阻断非属主管理员的终端、受控浏览器交互、SSO 状态与资料库写删请求，杜绝越权副作用。
