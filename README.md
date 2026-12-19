# dsh-web-intranet（「渝电小信」企业内网多用户智能体平台底座）

**「渝电小信」**（`dsh-web-intranet`）是面向企业私有化断网内网自主建设的**多用户智能体与数字员工平台底座**。

平台围绕 **「统一身份与按人精准授权 · 每人独立隔离工作台秒进 · 极速/思考动态路由与 System-One 决策网关 · 个人层级资料库与 Univer/OFD 统一文档表面 · 行业标准能力目录（.tgz / SKILL.md / MCP） · 五子栈跨节点集群与只读原生轨迹巡检」** 构建通用基础设施；严格遵循 **纯底座与垂直业务解耦** 原则——仓库内不含任何垂直业务场景代码或测试，各类业务系统（如平级独立仓库 `../dsh-supervision`、`../dsh-audit-plugin`）一律打包为标准 `.tgz` 一体包经运营管理台热挂载上线。

---

## 一、平台当前实际功能与双工作面全景

系统以单一对外高端口（默认 **`:31081`**）统一提供两大核心访问面，共用一套统一身份会话，**平台管理员 ≠ 业务应用管理员**：

### 1. 员工个人工作台（极简 4 项中性左侧主导航 + 统一「工具箱 ›」右缘浮层 · `/user/<账号>/`）

| 导航入口与工作面 | 核心功能与当前落地能力 |
| --- | --- |
| **1. 对话工作台**<br>(`新会话` / `Ctrl+K`) | - **全能办公助手 + 已授权业务专员**：默认由可在线定制配置的全能「办公助手（`standard`）」一站承接日常综合问答、公文写作与国标排版、PPT 制作、Excel 批处理分析与多模态任务（自动装配 6 项通用技能 + 3 款标准 MCP + 国网内网邮箱单插件合一），同时展示随 `.tgz` 业务包或个人自建挂载的专项数字员工；空白页与历史列表保留 `切换助手` 下拉与 `按员工 \| 按时间` 分组。<br>- **极速 / 思考双档协议级思考控制与 `+` 紧凑材料菜单**：输入框左下角唯一 **`+`** 按钮弹出紧凑轻菜单统一收纳 **`上传文件`、`上传文件夹` 与 `从资料库引用`**（同时支持整套多级文件夹直接拖拽）；旁侧支持 `极速 ›`（协议级关闭思考 + 原生 `PTC` 并发工具调用与语法自愈）/ `思考 ›`（默认 `medium` + 可选协议级 `thinking_budget`）动态切换（若后台仅启 1 档自动隐去切换器）；中部提供 **`网页操作`、`内网邮箱`** 正交开关胶囊与 **`技能与连接器`** 单层面板。<br>- **语音与受控网页操作**：右下角原生语音转文字按钮（复用宿主 `conversation.input.activity`）直填草稿；开启「网页操作」遇登录页自动暂停于右侧实时交互画布，由员工本人手登后自动续跑（零口令落盘、硬阻断反访 `/ops`）。 |
| **2. 资料库与定时任务**<br>(`资料库` · `定时任务`) | - **资料库（1:1 映射个人工作空间 + 「文档批处理」）**：按需懒建 `办公助手/`、`演示文稿/`、`会议纪要/`、`个人上传与笔记/` 等目录（自动清理已退役 0 文件空系统目录，非空历史目录 100% 保留），支持任意深层子文件夹、原地共享协同、双层多令牌公司知识库检索、200 MB 流式上传、透明 L0/L1/L2 索引详情抽屉与左下角 **7 天防误删 `.trash` 回收站**；左侧固定入口 **`实用工具 → 文档批处理`** 离线执行 Word/PDF/OFD/压缩包全格式批量转换。`.docx/.xlsx/.csv/.tsv/.univer` 默认由去水印 `dsh-univer-office@0.6.2` 直进在线可编辑态并自动回存，`.ofd/.pdf/.pptx` 及旧版 Office 由 `doc-service`（含 49 款真字库）高清逐页预览。<br>- **定时任务**：周期或单次任务管理，支持休眠实例到期自动唤醒执行。 |
| **3. 统一「工具箱 ›」右缘外弹平铺浮层与星标钉选** | - **零顶栏噪音 + 单一应用入口**：顶部恢复干净品牌行，点击左侧 **`工具箱 ›`**（展开与收起窄栏均可用）紧贴左侧栏右边缘向外弹出紧凑单行平铺菜单，统一呈现 **`演示文稿`**（核心 PPT 工作台，归档 `演示文稿/`）、**`会议纪要`**（三栏分片录音/声纹转写/标准 `.docx` 与 `.xlsx` 导出工作台，归档 `会议纪要/`）及管理员按人员精准授权的独立 `.tgz` 业务应用（如「重点工作督办」「项目全过程智能审计」）；点击即刻打开，点亮行尾星标即可钉选常驻左侧栏 `已钉选` 区（跨刷新持久化）。 |
| **4. 完整工具箱页面**<br>(`工具箱 › → 更多…`) | - **单层五类用建合一（与 `/ops → 能力目录` 100% 同构）**：点击浮层底部 **`更多…`** 进入完整工具箱页面，顶部 **`业务应用` \| `数字员工` \| `技能` \| `MCP 连接器` \| `工作台插件`** 五类同层切换，全 5 类均支持 `全部 / 平台提供 / 我创建的` 筛选与个人自建/上传试用及申报上架——「业务应用 / 工作台插件」支持员工上传标准 `.tgz`（经 8 项预检，纯实例包私有试用、全栈后端包走审批上架）；「技能」100% 遵循 `agentskills.io` 多目录树（`SKILL.md` + `scripts/` + `references/` + `assets/`）与 `.md/.zip`/文件夹导入导出；「MCP 连接器」遵循 MCP `2025-03-26`，支持 `Streamable HTTP / SSE / 隔离容器 stdio`、多服务 `mcpServers` JSON 导入导出、`HTTP 转 MCP` 与右侧实时 `MCP Inspector`；「技能」与「工作台插件」将平台默认基础项折叠收纳至底部（搜索自动展开），核心底座锁常开。<br>- **开发者中心（右上角次级按钮一键切换）**：收口 **开放接口手册**（离线 Scalar OpenAPI 3.1）、**三合一内网离线软件源**（Python `pip` 41 款主包 / Node `npm` 16 款黄金包 + `@dsh-web/ui` / 驱动工具包及补包申请）与 **扩展包离线自测与脚手架**。 |

### 2. 独立运营管理台（七大无编号扁平治理面板 · `/services/platform/ops`）

| 治理面板 | 当前实际职责与治理特性 |
| --- | --- |
| **1. 运行总览** | 核心运行指标卡（含磁盘/证书临期预警）、`7/30/90` 天活跃双柱趋势图（自动剔除预热与管理员巡检噪音）、按东八区 `usage_daily` 去重统计的《分业务场景与能力运营明细表》《分单位部门应用成效表》、一键导出三 Sheet `.xlsx` 报表及闲置实例回收。 |
| **2. 服务与模型** | **大模型服务**（5 要素极简直连：展示名、`model` 编码、`OpenAI / Anthropic`、鉴权、1~N 全量接口地址含权重与可选独立 Key，`max_tokens=1` 直探零 `/models` 依赖，初始种子支持在线编辑与 `_deleted` 墓碑删除）\| **HTTP 服务与基础引擎**（4 要素配置 `vision`［内联选择复用对话档位或独立 OCR］、`speech`、`decision`、`image`、`embedding` 及自定义服务，支持一键 **「转 MCP」**、与能力目录双向健康胶囊联动及青衡原生单层调试抽屉）。 |
| **3. 路由与编排** | **逻辑档位与前置路由**（单一配置抽屉编排 `极速 dsh-fast` / `思考 dsh-default` 及自定义档位、权重、`reasoning_effort`、`PTC` 并发与消费 `TypeSafe Jev` `/v1/systemone` 引擎的毫秒级前置升档）\| **在线对话与 A/B 沙箱** \| **外部调用密钥**（`ak-*` 配额与结构化代理人员范围表）。 |
| **4. 能力目录** | 严格按国际与宿主标准分流：`业务应用`与`工作台插件`导入原生 `.tgz`（内置 8 项离线与容器形态沙箱预检，支持托管容器资源与单向掩码环境变量 `<1s` 免重打包热重建）；`技能`直接导入/导出标准 `.zip / .md`（`agentskills.io` 多目录树无损编辑）；`MCP 连接器` 支持 `Streamable HTTP`、真实 `SSE`、本地 `stdio`（`command/args/env` + 多服务 `mcpServers` JSON 互转）与 `OpenAPI / HTTP 转 MCP` 及 `Tools/Resources/Prompts` 调试；合并「配置与展陈」抽屉（随包专员核心绑定只读锁定），除 `办公助手`、`dsh-univer-office`、`dsh-ppt`、`平台使用帮助` 4 项核心底座外其余内置与扩展项均支持**真实下架（重启不复活）**。 |
| **5. 人员与权限** | 三选一登录准入策略（默认实名准入/白名单审批/全员放行）、按人员与按能力批量双向授权（管理员工作台侧与普通员工遵循同等 `assigned` 权限可见性，无暗门特权）、全量 ISC 字段维护与非 ISC 测试账号两步预览清理、《用户与权限》双 Sheet Excel 预检导入、单实例默认 `4 GiB` / `24h` 配额、重点账号「常驻保活」与 `guardian` 热实例预热池（命中 `< 1s` 秒进）。 |
| **6. 操作审计** | 事件筛选、中文输入法零打断多词即时搜索、受控浏览器红框关键帧回放、CSV 导出，以及新标签页免二次确认直达成员原生 DSH「轨迹」的**只读巡检模式**（`front-proxy.cjs` 服务端 `403` 硬拦截一切写删操作并计入审计）。 |
| **7. 运维与安全** | 用户反馈工单（一键直跳成员轨迹排查）、免 SSH 容器与实例实时日志诊断、受控出站代理 `open / whitelist` **0 秒免重启切换**、三合一离线软件源与补包办结、以及 26 张核心逻辑表 + 持久卷全站备份导出。 |

---

## 二、开箱即用内置资产与标准扩展体系

### 1. 纯通用开箱即用底座能力矩阵（全量可在 `/ops` 在线治理）

- **数字员工（Preset）**：`1` 位全能默认主助手 **「办公助手（`preset-standard`）」**（默认装配全部 6 项核心办公技能、按需受控浏览器连接器与国网内网邮箱插件，一站承接综合问答、公文写作排版合稿、PPT、表格批处理、PDF 精读与多模态任务，支持在 `/ops` 在线修改名称、头像、简介、开场提问表、职责准则与绑定工具且重启不覆写） + `1` 个按需研发专员 **「扩展开发助手（`preset-cordis`）」** + 已授权独立业务应用随包专员与个人自建数字员工。
- **内置通用技能（7 项：6 默认 + 1 按需）**：涵盖平台使用帮助（内置图文技能 `skill-platform-help`，与 [普通员工办公使用手册](docs/user-manual.md) 保持口径一致）、**国网公文写作、去 AI 味审校与排版合稿**（`skill-sgcc-word` v3.1.0，融合起草规范、三维去 AI 味审校、跨格式原文引文核验脚本 `audit_quotes.py` 与单位模板 `build/clean/merge` 为唯一引擎）、**Excel 表格批处理与数据分析**（`skill-excel-processor`，支持多表汇总/按列拆分/清洗统计/双表对账）、**PDF 精读、表格提取与拆并**（`skill-pdf-toolkit`，合并长文档目录探查与按页分页精读替代 `mcp-pdf`）、Word/PPT 高清中文配图生成（`skill-chart-report`）、识图 OCR/语音转写与图像生成（`skill-multimodal-studio`），以及平台扩展与业务场景研发规范 `skill-dsh-intranet-spec`（按需开启）。
- **内置标准连接器（1 款核心受控连接器，底栏按需挂载）**：**网页操作（受控浏览器，`browser`）**（仅点亮底栏开关或切换 `playwright: true` 专员时挂载，日常 0 上下文占用；免登录网页速抓统一复用 DSH 原生 `web_fetch`）；**全部 28 项内置能力均支持展陈视频（MP4）+ 单页图文手册（PDF）+ 实机截图（全部支持页内弹窗预览），并在 `/ops` 支持随时覆盖与多选 `.zip` 批量导入**。
- **纯离线工作台插件（[plugins-manifest.json](deploy/plugins-manifest.json) 纳管 18 款：14 默认 + 4 按需，底座基于 Node 24 + `@deepseek-ai/dsh@0.3.0-rc.4`）**：
  - **14 款默认开启**：`dsh-univer-office@0.6.2`（在线办公编辑，按技能懒激活工具）、`dsh-tool-search@0.1.19`（渐进式工具懒加载与 PTC 首轮上下文瘦身）、`dsh-compaction-weave@0.8.24`（四层长上下文压缩与 `zstd` 原文归档回查）、`@deepseek-ai/dsh-session-auto-resume`（重启中断任务断点恢复）、`dsh-ppt@1.3.2`（PPT 工作台与制作）、`dsh-sgcc-sso-auth@2.2.0`（国网内网邮箱［含安全登录、弹窗内纯 API `L-100514` 短信二次认证、复用 TGC 票据签发、受控浏览器兜底同步与随包 `sgcc-intranet-mail` 技能］，单插件合一）、`dsh-prime-memory@0.36.0`（纯后台异步批量蒸馏跨会话长期记忆，独立 `dsh-memory` 档位、8 类密钥脱敏且精准封印至 3 个核心工具，支持在「设置 → 个人记忆」可视化管理并自动迁移旧库）、`dsh-md-plus@0.6.2`（流程图与排版）、`dsh-genui@0.3.6`（内联交互图表看板，按需技能 `skill:dsh-genui` 零首轮 Token 占用）、`dsh-ask-selection@0.2.1`（划词追问改稿）、`@showin2333/dsh-plugin-share-image@1.1.3`（分享长图）、`@deepseek-ai/dsh-experimental-session-titles-bundle`（动态标题）、`dsh-message-rewind@1.7.8`（历史消息编辑与回滚）、`dsh-language-guard@0.4.1`（B 档中文思考与过程语言锁定）。
  - **4 款按需开启**：`@deepseek-ai/dsh-experimental-session-search`（跨历史会话检索）、`@deepseek-ai/dsh-timeline`（多步骤任务时间线视图）、`@jeffreylong/dsh-mindmap@0.2.1`（思维导图查看编辑）、`dsh-xmind-excel@1.0.6`（思维导图转推进台账）。（原 `dsh-kill-ai-slop` 去 AI 味质检与引文核查已融合进 `skill-sgcc-word` v3.1.0 并退役。）
- **双向流式开放公共能力网关（`/api/open/v1/*`）+ 容器免密工具 `dsh-open`**：向在线容器、业务应用与外部 `ak-*` 调用方统一提供 `llm`、System-One `decision`（`/v1/systemone`）、`doc`（`/v1/convert` & `/v1/extract` & 解压）、`vision`、`speech`（ASR / Diarize / TTS）、`image`、`embedding`、`library`、`catalog`、`idp` 与异步 `agent/chat` / `automation/trigger`（睡眠容器自动冷唤醒并续跑）。

### 2. 五类标准扩展能力接入速览（公网生态 100% 同构兼容）

| 能力类别 | 标准形态与规范 | 平台上架与更新方式 | 详情规范文档 |
| --- | --- | --- | --- |
| **技能（Skill）** | 遵循 `agentskills.io` 的单文件 `.md` 或文件夹 `.zip`（顶层含 `SKILL.md`） | `/ops → 能力目录 → 技能` 直传导入/导出 `.zip`，免重启热下发 | [scenario-onboarding.md](docs/scenario-onboarding.md) |
| **MCP 连接器** | `Streamable HTTP`、真实 Legacy `SSE`、隔离容器 `stdio`（`command/args/env`）、`OpenAPI / cURL / Postman` 转 MCP（MCP `2025-03-26`） | 支持多服务 `mcpServers` JSON 导入导出、实时 `MCP Inspector`（`Tools / Resources / Prompts`） | [scenario-onboarding.md](docs/scenario-onboarding.md) |
| **数字员工（Preset）** | 在线五要素组装、个人工坊 AI 生成，或随 `.tgz` 原生声明 `@deepseek-ai/dsh-agent-preset` | 独立配置开场引导词、关联技能/连接器、依赖引擎与 `PTC` 开关（随包专员核心绑定只读锁定） | [scenario-onboarding.md](docs/scenario-onboarding.md) |
| **工作台插件（Plugin）** | 原生 `@deepseek-ai/dsh` Bundle（`.tgz`，`dsh.kind: "plugin"`，无 `appKind`） | 经 8 项离线与容器形态预检后，员工可隔离私有安装试用或由 `/ops` 发布至内网 `Verdaccio` | [plugins.md](docs/plugins.md) |
| **全栈业务应用（App）** | 独立仓库打包 All-in-One `.tgz`（含 `lib/client.js` + `service/`，端口由网关分配 `32200~32299`） | `/ops` 上传即自动建库起隔离容器，**升级保留业务库与数据卷**，支持真下架回收 | [scenario-onboarding.md](docs/scenario-onboarding.md) |

---

## 三、生产跨节点集群架构与底座演进里程碑

### 1. 跨节点五子栈集群拓扑（`5 × 16C/32G + 2 TB` 云块盘，端口严格收敛于 `31081 ~ 32499`）

```text
办公终端 / ELB ──▶ 节点 1（主控 · 16C/32G + 2TB /data）
                    ├─ :31081 (HTTPS/WSS 唯一对外门户 hub) · 04-core (hub/platform/egress-proxy)
                    ├─ 01-data (PostgreSQL 16 直写本地块盘 /data/pgdata) + 02-mirrors (pypi/verdaccio)
                    ├─ 03-llm-gateway (LiteLLM 逻辑路由网关) + guardian 托管业务应用池 dsh-app-* (:32200~32299)
                    └─ NFSv4 Server 导出 /data/users（读写）与 /data/fonts（49 款内置字库只读）
                    │
                    ├──▶ 节点 2（16C/32G）：doc-service 双副本池 (:32110, :32111) + 可选 CPU 辅助引擎
                    └──▶ 节点 3~5（3 × 16C/32G · Linux 5.13+ Landlock · :32376 防火墙仅放行节点 1）：
                         05-worker 隔离员工容器池 dsh-web-* (:32300~32499 · 本地盘 Golden Profile 秒启)
```

### 2. 底座阶段里程碑（`M1 ~ M7`）

| 阶段 | 里程碑内容 | 架构基线 / 关键落点 | 状态 |
| --- | --- | --- | --- |
| **M1** 地基与单源访问面 | ISC 四级组织同步、单域名分层访问面、工具箱目录模型 | [ADR 0001](docs/adr/0001-toolbox-catalog-and-user-declarations.md) / [ADR 0002](docs/adr/0002-access-faces-single-origin.md) | 已落地 |
| **M2** 平台 2.0 与青衡视觉 | 四大一级工作面、同构数字员工 Preset、青衡 `@dsh-web/ui` 与 `ui-lint` 门禁 | [ADR 0003](docs/adr/0003-digital-employees-library-and-egress-guard.md) / [ADR 0004](docs/adr/0004-qingheng-design-system.md) | 已落地 |
| **M3** 离线源与出站治理 | 三合一离线软件源（pip/npm/驱动）、双模 `egress-proxy` 0 秒热切、双模平台准入控制 | [docs/deployment.md](docs/deployment.md) / `deploy/stacks/02-mirrors/` | 已落地 |
| **M4** 纯底座收敛定版 | 纯个人多级资料库 + 去水印 `dsh-univer-office@0.6.2` + 纯离线插件清退冗余、零口令手登、五子栈与 Alembic `0032` | [ADR 0006](docs/adr/0006-foundation-convergence-personal-library-and-five-stack-cluster.md) / `957e89c` | 已落地 |
| **M5** 轻量化工程治理 | `tools/verify.py` 分层门禁、PR 快检 + 真 PG16 迁移 CI、`tools/repo-check.py` 防漂移与契约/发版验收体系 | [tools/repo-check.py](tools/repo-check.py) / [docs/plans/README.md](docs/plans/README.md) | 已落地 |
| **M6** V3 原生标准与极速冷启 | 原生 DSH `.tgz` + 随包专员提取、7 项离线兼容性预检、黄金 Profile + 预热池、49 款流式字库与离线 Scalar 服务中心 | [ADR 0008](docs/adr/0008-production-v3-native-bundle-gateway-and-fast-boot.md) | 已落地 |
| **M7** 渝电小信正式定版 | 零组织树按人精准授权与双 Sheet Excel 导入、`极速 PTC + TypeSafe Jev` 路由、7 面板 `/ops` v4.5、标准 Skill/MCP 分流与全品类真下架 | [ADR 0009](docs/adr/0009-xiaoxin-user-acl-system-one-ptc-and-native-trajectory.md) / [docs/specs/platform.md](docs/specs/platform.md) | 已落地 |

---

## 四、仍未验证与待联调清单（Honest Unverified Ledger）

> 凡未在真实目标环境完成实测的边界项均如实登记于此；禁止用单元测试或 `mock-isc` 替代真实生产环境验收结论。

**已核销**：
- 正式门户 `https://dsh.500234.cn` 的官方 ISC SSO 登录已于 `2026-12-05/06` 实机走查通过（仅核销登录，不含国网 SOAP 组织同步、单点注销、换号或准入 `403` 全链路）。
- 原 `U3`（真实 `postgres:16-alpine` Alembic `upgrade head → downgrade 0031 → upgrade head` 升降级往返演练）已于 `2026-12-06` 在 GitHub Actions `ci.yml`（`pg-migration`）及云端 Linux 环境 `python tools/verify.py pg` 实跑全绿核销。

| 编号 | 待验证项 | 当前替代验证手段 | 真实闭环条件 |
| --- | --- | --- | --- |
| U1 | **国网 SOAP 组织同步与真 ISC 注销/换号/403 全链路**（正式门户 ISC SSO 登录已核销，见上） | 联调容器 `mock-isc`、门户静态导入与单元测试 | 真实内网环境实测通过 |
| U2 | **多物理机跨节点五子栈集群部署**（`01-data ~ 05-worker` + `DSH_DOCKER_HOSTS`） | 单机五子栈聚合编排与 Compose 双配置校验 | 跨物理机分栈部署、远程 Worker 建容器并实测回连与恢复 |
| U4 | **Issue `#104` 试用环境一键复位脚本**（`needs-triage`） | 待与维护者对齐删表/保正式 ISC 数据边界后再编码 | 边界拍板落档后独立交付并实测 |

---

## 五、一键验证与跨节点运维速查

| 命令 | 耗时 | 说明 |
| --- | --- | --- |
| `python tools/verify.py fast --strict` | `~75s` | **日常必跑严格快检（8 项）**：ruff / `ui-lint` / `js-check --strict` / UI 构建一致性 / `repo-check --strict`（含 `openspec validate`） / `.sh` 语法 / Compose 校验 / 全量单元与契约测试 |
| `python tools/verify.py pg` | `~30s` | 临时起 `postgres:16-alpine` 容器，实跑真实 Alembic `upgrade head → downgrade 0031 → upgrade head` |
| `python tools/verify.py smoke` | `~5m` | 启动测试栈并执行核心底座 E2E 冒烟套件 |
| `python tools/verify.py e2e` | `~20m` | 启动测试栈并执行全量底座 E2E 回归（业务场景测试随独立场景仓） |
| `python tools/repo-check.py --strict` | `< 2s` | 仓内文档防漂移、`.docx` 同步、`plugins-manifest.json` 同步与七大链路门禁巡检 |
| `cd deploy && ./dshctl.sh doctor` | `< 3s` | 跨节点控制端上线巡检（高端口冲突、磁盘水位、Landlock、TLS、49 款字库、PG 与模型网关连通性） |
| `cd deploy && ./dshctl.sh export ./backups/mig.tar.gz` | — | 26 张核心逻辑表 + 持久卷平滑无损备份导出（对应 `./dshctl.sh import ./backups/mig.tar.gz` 幂等恢复） |

---

## 六、详细文档与交付物索引（按角色直达 · 单一事实源）

> 仓库内不重复抄写同一细节，请按你的工作视角直达对应权威文档：

- **1. 想了解平台实际架构、各模块怎么联动**：
  - [docs/architecture.md](docs/architecture.md) — 访问面分层（L0~L2）、员工面与管理面联动全图、`5 × 16C/32G` 集群拓扑与七大端到端链路
  - [docs/specs/platform.md](docs/specs/platform.md) — 平台目标态唯一权威行为规格（包含全部页面行为、接口契约与 `/ops` v4.5 细则）
  - [GLOSSARY.md](GLOSSARY.md) — 底座与独立业务场景共用标准术语词汇表
- **2. 想给普通员工或运营管理员分发分角色操作手册（4 本体系之员工/管理员册）**：
  - [docs/user-manual.md](docs/user-manual.md) — **普通员工通用办公使用手册**（对话工作台、资料库与多人协同、演示文稿/会议纪要/文档批处理、知识库令牌、个人工坊与 FAQ；配套图文 Word 版 [docs/渝电小信-普通员工办公使用手册.docx](docs/渝电小信-普通员工办公使用手册.docx)）
  - [docs/admin-manual.md](docs/admin-manual.md) — **运营管理员治理手册**（`/ops` 七面板治理、人员与 Excel 授权、容器配额/弹性冻结池/预热池热配、模型与知识底座多令牌托管、能力上下架审批、审计与只读轨迹巡检；配套图文 Word 版 [docs/渝电小信-运营管理员治理手册.docx](docs/渝电小信-运营管理员治理手册.docx)）
- **3. 准备上线部署、接入重庆 ISC、平滑升级或按需部署配套算力服务**：
  - [docs/deployment.md](docs/deployment.md) — **部署升级与跨节点运维手册**（`5 × 16C/32G + 2 TB` 五子栈部署、`v1.1.1 → v1.2.12` 无损升级、防火墙与高端口矩阵、弹性冻结池 0-Swap 护栏、ISC 两阶段接入、`voice-desk / OCR / Jev / 生图 / 向量` 配套服务部署；配套正式 Word 版 [docs/渝电小信-部署升级与跨节点运维手册.docx](docs/渝电小信-部署升级与跨节点运维手册.docx)；执行 `python tools/build_deployment_manual.py` 可一键整理全部部署文档与脚本至 `dist/渝电小信-部署与全套手册包/`）
  - [deploy/offline/部署说明.md](deploy/offline/部署说明.md) — 离线镜像交付包内容清单与跨节点分栈导入说明
- **4. 准备研发或迁入业务场景（纯技能 / RPA 技能 / 外部系统+MCP / 全栈 `.tgz` 业务应用）**：
  - [docs/scenario-onboarding.md](docs/scenario-onboarding.md) — **业务场景开发与迁入手册**（含 4 大业务场景分类选型与财务 8+4、i6000 监控与审计/督办 `.tgz` 真实改造实操、开放公共能力网关、自动化唤醒与十条安全合规红线；配套 Word 版 [docs/渝电小信-业务场景开发与迁入手册.docx](docs/渝电小信-业务场景开发与迁入手册.docx) 与开箱即用脚手架包 `docs/渝电小信底座扩展开发手册与脚手架包.zip`）
  - [docs/plugins.md](docs/plugins.md) — Golden Profile 6 个系统必须件、18 款离线插件分层契约与 `P-CHECK-1~6` 预检门禁
  - [docs/agents/customization.md](docs/agents/customization.md) — 上游 `@deepseek-ai/dsh` 零手术定制维护账本
- **5. 底座工程规范、版本账本与验收清单**：
  - [CHANGELOG.md](CHANGELOG.md) — 平台底座语义化版本演进与发行变更账本
  - [docs/adr/](docs/adr/) — 重大架构决策记录（最新定版见 [ADR 0009](docs/adr/0009-xiaoxin-user-acl-system-one-ptc-and-native-trajectory.md)）
  - [docs/agents/engineering.md](docs/agents/engineering.md) / [docs/agents/review.md](docs/agents/review.md) — 工程铁律、交付审查规范与五维代码洁净度核查
  - [docs/plans/README.md](docs/plans/README.md) / [docs/tickets/](docs/tickets/) — 微型执行单约定、容量压测基线与早期裁剪清单
