# 「渝电光明」（DSH 平台）扩展能力与业务场景接入手册

> **正式交付套件**：同目录 [DSH平台场景接入手册.docx](DSH平台场景接入手册.docx) 与工程脚手架压缩包 `docs/渝电光明底座扩展开发手册与脚手架包.zip`（内含《`场景接入安全合规准入评审表.xlsx`》、前端合规门禁脚本 `ui-lint.mjs`、青衡设计令牌 `tokens.css` 及覆盖全部 **5 大扩展类别** 的可运行脚手架源码与成品包，均由 [build_scenario_onboarding.py](../tools/build_scenario_onboarding.py) 同源构建生成）。
> **纯底座边界铁律**：「渝电光明」（`dsh-web-intranet`）严守企业内网多用户智能体平台底座边界——统一收口统一身份认证（ISC_SSO）、四级组织权限树、一人一隔离容器与单用户常驻保活、外部自动化唤醒、唯一逻辑模型网关、纯个人多级层级资料库、通用工作台插件市场、受控浏览器（登录页暂停实时手登）、三合一离线内网软件源与静态安全审计，**底座仓库绝不耦合任何垂直业务场景代码与测试**。各业务部门及外部承建团队新增技能、扩展工具连接器、岗位数字员工、工作台插件或独立全栈业务系统，一律遵循本手册 **「先轻后重 · 5 类业务用途 × 2 种装载通道」** 标准机制挂载，**无需修改平台底座一行源码**。

---

## 第 1 章 一张总表看懂「5 类业务用途 × 2 种装载通道」选型决策

拿到一项业务智能化诉求时，请严格遵循 **「先轻后重、能配不写、能轻装不重搭」** 原则：优先用最轻量的配置化手段解决，仅在确需独立数据库表与多角色图形界面时才采用全栈业务应用。

### 1.1 「5 类业务用途 × 2 种装载通道」全景选型决策总表

平台将一切可扩展对象统一收敛为 **5 类业务用途**（与员工端「工具箱 → 能力广场」及运营管理台「应用与能力中心」前 5 个页签 `1:1` 对齐），并提供 **2 种标准化装载通道**：

- **通道 A：在线可视化配置（零打包 · 秒级发布）**
  - **管理员直发**：平台管理员在 `/services/platform/ops → 应用与能力中心` 对应页签点击本栏专属的 **`+ 新建技能` / `+ 新建连接器` / `+ 新建数字员工`** 抽屉（或行内 **`编辑`** 按钮）直接可视化创建、测试并按部门发布；
  - **员工自建与申请共享**：业务骨干在个人工作台 `工具箱 → 我的工坊` 在线编写自测（保存后本人 0 秒自用），验证成熟后点击右上角 **「申请上架」** 勾选目标共享部门，经管理员在「审核与合规巡检」一键批准即向目标组织开放。
- **通道 B：标准制品包导入（工程化归档 · 自动识别分流）**
  - 管理员在 `/services/platform/ops → 应用与能力中心` 顶栏点击**唯一工程导入入口 `导入标准包 (.tgz)`**；
  - 平台自动解析包内 `package/package.json` 的 `dsh.kind` 与 `dsh.appKind` 元数据，自动完成安全扫描、分类入库并跳转至对应治理页签（若包内含 `package/service/` 后端目录，由平台 Guardian 服务自动注入离线软件源构建镜像并拉起隔离容器 `dsh-app-<服务名>`）。

| 业务用途类别 | `package.json` 路由标识 | 什么时候选这一类？（业务选型判据） | 通道 A：在线可视化配置（`/ops` 新建编辑 / 个人工坊上架） | 通道 B：顶栏唯一 `导入标准包 (.tgz)` | 默认启用与授权建议 |
| --- | --- | --- | --- | --- | --- |
| **1. 技能**<br>(`skill`) | `dsh.kind: "skill"`<br>（亦支持直传 `.md` / `.zip`） | 需要教会 AI **部门制度口径、标准作业规程（SOP）、公文/通报参考模板**，或附带 **确定性 Python 脚本** 零误差完成算表、验算金额、抽 PDF 表与画中文统计图（在个人容器内运行，不直连核心生产库） | **完全支持（首选）**：`/ops → 技能 → + 新建技能` 或 `我的工坊` 在线写 `SKILL.md`、传 `.md/.zip`、沙箱试跑并支持行内 `编辑` 保留附属文件 | **支持**：标准 `dsh.kind="skill"` 的 `.tgz` 包上传后自动归入「技能」栏 | 全员通用基础技能设为 **默认开启**；部门专项业务规程按组织子树授权并设为 **按需开启** |
| **2. 扩展工具连接器**<br>(`mcp`) | `dsh.kind: "mcp"` | 需要让对话中的数字员工**实时查询外部 PostgreSQL / MySQL / 达梦业务数据库**，或**调用现有 ERP、工单、排班系统 HTTP 接口**，且数据库账密必须留在服务端绝不下发个人容器 | **完全支持（远程 HTTP 首选）**：`/ops → 扩展工具连接器 → + 新建连接器` 填内网 URL + 单向掩码 Header，点 **「一键测试连通并预览工具」** 即测即发 | **支持**：声明式远程/本地连接器 `.tgz`（支持 `${JUPYTERHUB_API_TOKEN}` 占位），或含 `package/service/` 的**自托管容器一体包连接器** | 官方通用本地工具设为 **默认开启**；对接垂直业务系统/生产库的远程连接器一律按部门授权且设为 **按需开启** |
| **3. 数字员工**<br>(`preset`) | `dsh.kind: "preset"` | 需要把 **岗位职责说明 + 3 条开场引导词 + 专属技能（Skills）+ 扩展工具连接器（MCPs）+ 受控网页操作开关** 组装成一位开箱即用的岗位专员（点选自动挂载全套工具并建立专属资料库文件夹） | **完全支持（首选）**：`/ops → 官方数字员工 → + 新建数字员工` 勾选绑定技能与连接器；或员工在 `我的工坊` 用「一句话智能生成配置」创建后申请上架 | **支持**：标准 `dsh.kind="preset"` 的 `.tgz` 包上传后自动归入「官方数字员工」栏 | 全公司高频通用岗位设为 **默认开启**；特定业务条线专员按 ISC 部门子树可见开放 |
| **4. 工作台插件**<br>(`plugin`) | `dsh.kind: "plugin"`<br>（**不含** `appKind: "business-app"`） | 需要扩展对话工作台的**前端交互面板、右侧栏专属预览器/画布、消息操作按钮或个人容器 `/api/` 宿主增强接口**（属于工作台体验增强，不挂左侧独立业务系统导航） | 后台行内支持配置「授权范围」与切换「默认开启 / 按需开启」（代码开发在本地完成） | **唯一装载通道**：编写 `package.json + cordis.patch.yml + host.js + lib/client.js` 打成 `.tgz`，经 `导入标准包 (.tgz)` 自动归入「工作台插件」 | 零干扰通用效率增强件可设为 **默认开启**；特定文种、发送前置拦截或独立重侧栏插件设为 **按需开启** |
| **5. 业务应用**<br>(`app`) | `dsh.kind: "plugin"`<br>**且** `dsh.appKind: "business-app"` | 需要建设**挂在工作台最左侧一级主导航栏、拥有独立多页面增删改查表单/看板、独立持久化数据库表与多角色业务流转**的完整垂直业务系统（一场景一独立代码仓） | 后台行内支持「授权范围」（ISC 四级组织树）、「运行日志」实时审计查看、「后端服务路由配置」与一键「下架」 | **标准装载通道**：All-in-One 前后端全栈 `.tgz` 一体包（或前端 `.tgz` + 独立微服务注册），上传后自动归入「业务应用」并免重启热挂菜单 | **强制按需授权**：新上架默认可见范围为空（`orgs=[]`），必须显式勾选试点/目标 ISC 组织子树后方对相应员工生效 |

![图 1-1：运营管理台「应用与能力中心」七栏治理架构、本栏专属新建与顶栏唯一「导入标准包 (.tgz)」](../deploy/platform/assets/help/17_ops_skills_7tabs_and_inline_toggle.png)

### 1.2 默认启用策略与组织可见性治理铁律

为兼顾「普通员工开箱好用」与「垂直业务最小权限隔离」，平台对所有扩展能力执行严格的治理分层：

1. **通用基础能力默认开启（`default_enabled: true`）**：
   - 凡属全员日常办公高频共用、纯离线无公网依赖且无跨部门数据越权风险的基础能力——包括平台内置的 **4 位工具型数字员工**（表格对账与数据专员、合同与制度审校专员、门户采编与调研专员、公文与汇报成稿专员）、**4 项通用内置技能**（平台使用帮助、Excel 双表对账与异常稽核、Word 修订比对与合同金额核验、PDF 表格提取与拆并工具箱）、**4 款官方开源本地连接器**（PDF 分页精读、SQLite 数据分析、网页正文速抓、精准时间与工期），以及 **8 款纯离线通用工作台插件**（`dsh-univer-office` 去水印同源办公编辑、`dsh-md-plus` 对话排版与流程图直渲、`dsh-genui` 交互图表看板〔默认全量、可在设置调整〕、动态会话标题、跨会话检索、消息编辑回滚、导出分享长图与跨会话长期记忆）——统一设为 `default_enabled: true`，员工首次登录无需手动去工具箱翻找开关即可直接使用；
   - 当管理员在 `/ops` 将某项能力切换为「默认开启」时，平台会自动清除历史残留的个人 `disabled` 覆盖记录，确保全员策略即时对齐。
2. **垂直业务强相关能力按需或按 ISC 组织子树授权开启（`default_enabled: false`）**：
   - 凡属特定业务部门专属规程技能、对接内部生产数据库/业务 API 的远程 MCP 连接器、特定文种/发送前置拦截的 **2 款专项工作台插件**（国标公文格式修复与修订留痕〔纯离线净化版〕、敏感个人信息前置脱敏护栏），以及所有 **全栈业务应用（`app`）**，一律设为 `default_enabled: false`；
   - 管理员通过「授权范围」按 **ISC 四级组织树**（省公司 → 直属单位/市公司 → 部门/中心 → 班组，勾选父节点自动继承覆盖下属处室与班组）精准框定可见人员范围，未获授权单位的员工既看不到入口，直连同源接口也会被网关硬拦截返回 `403`。

### 1.3 研发环境与离线依赖供给（三合一「内网软件源」与实名认证说明）

- **统一实名认证与操作入口**：开发联调与管理员准入操作均通过企业统一身份认证（ISC_SSO）实名账号单点登录（严禁在任何文档、代码或脚本中硬编码明文测试密码）；具备 `platform-admin` 角色的准入负责人在工作台左下角姓名旁点击 **「管理后台」** 即可进入 `/services/platform/ops`。验证跨部门 `403` 权限隔离时，使用未纳入目标应用组织子树的普通员工实名账号对照核验即可。
- **三合一纯离线「内网软件源」支撑**：平台内置纯手动托管、零公网回源的 `Python (pip)`、`Node (npm)`（含官方青衡组件库 `@dsh-web/ui`）与 `驱动与工具包`（数据库驱动、运行时、CLI 插件、中文字体）只读软件源。在「工具箱 → 能力广场 → 内网软件源」点击右上角默认折叠的 **「接入说明」** 按钮，即可一键复制 `macOS / Linux` 或 `Windows PowerShell` 本机永久配源命令（默认自动适配当前访问域名，`http://` 环境自动附带 `--trusted-host`，亦支持运维通过 `DSH_MIRROR_PUBLIC_ORIGIN` 固定 `http://<IP>:<Port>` 源地址）；若缺少特定依赖包，点击 **`+ 申请补充新包`** 在线提报即可由管理员入库全员复用。

![图 1-2：工具箱「内网软件源」展开「接入说明」获取本机离线配源命令与「+ 申请补充新包」闭环](../deploy/platform/assets/help/16_mirrors_guide_expanded.png)

### 1.4 跨端统一语义层、渐进式披露（禁阉割）与开放健壮性设计准则

所有接入平台的数字员工、技能、工作台插件与全栈业务场景（含同步交付桌面版的双端同源场景），在需求设计与迭代时必须共同遵守以下三条产品与工程理念：

1. **跨端与跨入口统一语义层**：不论是桌面端、Web 端、左侧独立业务工作台页面，还是对话中的岗位数字员工（Preset），概念命名、工作空间目录结构、工具契约与交付物组织必须共享**同一套直观业务语义层**（禁止 Web 一套目录词条、桌面另一套、数字员工再造一套），确保从任一入口发起或接续工作时一眼看懂、双向互通。
2. **通用路径显眼直达、底层高阶开放不阉割**：主界面、首屏卡片与主干目录聚焦普通用户最高频、最直白的业务动作与正式交付物，不主动将高阶参数或底层技术账本堆到首屏干扰视线；同时**严禁以“简化/防误触”为名阉割既有底层能力或黑盒隐藏真实文件**——工作空间内的原始资料快照、结构化过程数据、局部范围精确控制与会话级深度干预保持真实透明、按需可达，供高阶用户复核或跨数字员工二次协同直接取用。
3. **以系统健壮性与自愈替代脆弱隐藏**：不靠“把底层目录藏起来不让用户碰”来维持系统运行，而是通过**原子写入备份、版本乐观锁（`ETag / digest`）、结构强校验、单任务故障隔离与索引自动扫描自愈**提升健壮性；即便底层个别文件被外部浏览、移动或异常修改，系统也能自动恢复索引或给出清晰可读的异常说明，绝不因局部变动拖垮全局工作台。

---

## 第 2 章 类别一：`技能 (Skill)` 三种内容形态开发与接入实战

技能（`Skill`）是注入智能体上下文的专业方法论、制度规范、文档母版与确定性本地核算脚本，在每位员工独享的个人隔离容器中安全执行。平台完整兼容由浅入深的 **三种技能内容形态**。

### 2.1 `SKILL.md` 头部 YAML Frontmatter 硬性规范

无论采用哪一种技能形态，主文件 `SKILL.md` 顶部第 1 行起必须包含由 `---` 包裹的标准 YAML Frontmatter 元数据：

| 字段名 | 是否必填 | 格式校验规则 | 平台解析与治理行为 |
| --- | --- | --- | --- |
| `name` | **必填** | `2~49` 位小写英文字母、数字与连字符 `-`（正则：`^[a-z0-9][a-z0-9-]{1,48}$`，如 `equip-sop-guide`） | **严禁带 `@` 作用域前缀、空格、下划线或中文字符**；若历史包误带 `@` 前缀，平台在工坊审批与 `/ops` 保存时会自动清洗修正 |
| `description` | **必填** | 精炼的一句话中文说明（建议 `20~120` 字），写明“遇到什么业务诉求时触发本技能、产出什么结果” | 平台自动提取作为「应用与能力中心」和员工端「工具箱」卡片的场景摘要，同时作为大模型按需唤醒该技能的唯一路由判据 |

### 2.2 形态 ①：纯规范 / SOP 型（单文件 `SKILL.md`）

- **适用场景**：部门公文校核口径、采购需求审查清单、周报月报汇编体例、客服标准应答口径等纯文字规程。
- **目录结构**：仅需单文件 `01-pure-sop-skill.md`（对应脚手架包 `scaffolds/01-skills/01-pure-sop-skill.md`）：

```markdown
---
name: power-outage-notice-sop
description: 按电网检修停电信息发布规范起草与审校停电通知文稿，逐项核查停电范围、起止时段、安全提示与恢复送电口径。
---

# 检修停电通知规范起草与审校规程（SOP）

当用户要求起草、改写或审校检修计划停电通知时，严格执行以下四步规程：

1. **核心六要素完备性核查**：逐一核对「停电日期、起止时间（精确到分钟，24 小时制）、涉及变电站/线路名称、影响台区或楼宇范围、检修事由、现场咨询服务方式」，任一要素缺失须在成稿顶部醒目标注 `[待核实补充]`，严禁编造线路编号与时间。
2. **标准段落结构输出**：统一按「标题 → 尊敬的用电客户（或各相关单位） → 停电时间与范围明细表 → 温馨安全提示（含提前做好应急电源准备、可能提前送电提醒） → 落款单位与日期」编排。
3. **表述合规校验**：使用平实、准确、礼貌的规范中文，禁用口语化词汇与模糊时间词（如“大概下午”“傍晚左右”）。
4. **成稿沉淀**：如需导出 `.docx` 正式文档，保存在当前会话对应的个人资料库目录，严禁在回复正文中暴露服务器底层目录路径。
```

- **接入操作步骤**：
  1. 管理员进入 `/services/platform/ops → 应用与能力中心 → 技能`，点击右上角 **`+ 新建技能`**（员工自用进入 `工具箱 → 我的工坊 → + 新建技能`）；
  2. 直接上传 `01-pure-sop-skill.md` 文件（或在线粘贴 Markdown 正文），确认自动提取的名称与场景简介，选择可见组织范围（通用设为「全员公开」，部门专用选「指定部门」且不勾选默认开启），点击 **「保存并发布」** 即刻生效。

### 2.3 形态 ②：制度参考与标准模板型（`SKILL.md` + `references/*.md` + `templates/*`）

- **适用场景**：需要对照几十页管理制度细则或严格套用单位标准 `.docx / .xlsx` 母版出稿。将长篇细则拆入 `references/`、将固定母版放入 `templates/`，让智能体按需读取，避免把上万字条文全部塞进 `SKILL.md` 撑爆会话上下文。
- **标准 `.zip` 目录结构**（对应脚手架包 `scaffolds/01-skills/02-template-ref-skill.zip`，整包 `≤ 8MB`，严禁含 `../` 越界路径或软链接）：

```text
02-template-ref-skill.zip
├── SKILL.md                              # 【必填】主控工作流说明与附属文件按需读取指引
├── references/                           # 【可选】分章节制度细则、评分标准或字典表
│   └── inspection-rules.md               # 机房与通信巡检分级判定细则
└── templates/                            # 【可选】标准 Word / Excel / PPT 空白母版
    └── 巡检通报标准模板.docx             # 预设标题层级与表格表头的标准母版
```

- **`SKILL.md` 引用包内附属文件的标准写法**：

```markdown
---
name: comm-room-inspection-report
description: 对照通信机房巡检分级判定细则分析巡检记录，并套用标准 Word 通报母版生成正式巡检情况通报。
---

# 通信机房巡检定级与标准通报成稿技能

1. **按需查阅定级细则**：先读取本技能目录下的 `references/inspection-rules.md`，严格对照其中的一般缺陷、严重缺陷、危急缺陷三级阈值判定用户提交的巡检记录。
2. **套用随包标准母版出稿**：使用 `python-docx` 加载本技能目录下的 `templates/巡检通报标准模板.docx` 作为基础文档填入本次巡检统计与整改清单，将成品另存至当前会话对应的个人资料库目录（严禁原地修改技能包内的模板原件，严禁在回复中露出底层绝对路径）。
```

- **接入与在线编辑保留附属文件规则**：
  1. 在 `/ops → 应用与能力中心 → 技能 → + 新建技能`（或个人工坊）上传 `02-template-ref-skill.zip`，列表项自动展示附属文件计数徽标；
  2. 后续如需微调主说明文字，直接点击该行右侧 **`编辑`** 按钮在线修改 `SKILL.md`，保持勾选抽屉内的 **「保留包内已有附属文件」** 选项保存即可，包内原有的 `references/*` 与 `templates/*` 将 100% 完整保留不丢失。

### 2.4 形态 ③：确定性复合脚本型（`SKILL.md` + `scripts/*.py`）

- **适用场景**：涉及多表主键对账、金额大小写验算、跨页 PDF 抽表、复杂统计指标计算或绘制中文统计图表等 **绝不允许大模型心算估算** 的任务。把确定性 Python 脚本随技能下发至员工个人容器执行，确保每次算出的数字 100% 精确可复现。
- **两种打包交付结构**（对应脚手架包 `scaffolds/01-skills/03-script-skill/`）：

```text
# 形态 3A：直接打 .zip 包（适合 /ops「+ 新建技能」或员工端「我的工坊」上传）
03-script-skill.zip
├── SKILL.md                              # 【必填】明确禁止口算、指定脚本调用参数与 JSON 输出解读规则
└── scripts/
    └── check_budget_table.py             # 【必填】确定性 Python 核算脚本（平台下发后自动赋予可执行权限）

# 形态 3B：打标准 .tgz 制品包（适合 /ops 顶栏「导入标准包 (.tgz)」工程化归档）
package/
├── package.json                          # 声明 "dsh": { "kind": "skill", "title": "预算执行表对账核查" }
├── SKILL.md
└── scripts/
    └── check_budget_table.py
```

- **「轻个人实例 + 弹性公共能力网关」预装库、共享服务与宿主黄金 npm 包清单**（Web 智能体、业务场景后端与本地 PC 智能体三方同源直调）：

| 能力领域 | 容器预装 / 公共服务网关 / 内网源已就绪能力 | 说明 |
| --- | --- | --- |
| **统一开放公共能力网关** | `dsh-open` CLI（容器免密钥直连 `http://127.0.0.1:18935/api/open/v1`）· 外部 REST `/services/platform/api/open/v1/<service>/*` · 按域独立 MCP `POST /services/platform/api/open/v1/<service>/mcp` | 统一收口 `doc`（LibreOffice 转换、PDF 逐页 PNG 光栅化、结构化提取、RAR/7z/ZIP 解压）、`idp`（组织名录）、`llm`（模型网关寻址）、`automation`（自动唤醒续跑）及可插拔 `vision`（OCR）/ `speech`（ASR/TTS）；支持 `scopes` 分权 `ak-...` 密钥与多副本 `least-inflight` 负载均衡 |
| **表格与数据分析** | `pandas`、`openpyxl`、`XlsxWriter`、`xlrd`、`tabulate` | 员工容器内置，支持多工作表读写、旧版 `.xls` 解析、高亮单元格着色与原生公式写入 |
| **公文、课件与 PDF** | `python-docx`、`python-pptx`、`reportlab`、`pdfplumber`、`pypdf`、`PyMuPDF` | 员工容器与 `doc-service` 均预置，支持 `.docx / .pptx` 标准化生成及 `.pdf` 跨页表格提取、页面渲染与拆并 |
| **无头 LibreOffice 与 Java 17 公共引擎** | 独立无状态公共容器 `doc-service`（`libreoffice-*-nogui` + `openjdk-17-jre-headless` + 思源黑体 `fonts-noto-cjk`） | 剥离出员工个人容器（单实例上限收敛为 `3g`），集中提供高保真 `.doc / .xls / .ppt` 转换与 PDF/PNG 渲染，信号量限流且 `finally:` 即焚零文件留存；员工容器内 `/opt/dsh-runtime/office/program/soffice` 提供透明远端转换桥接脚本 |
| **全格式归档流式解压** | `7z`（`7zip` + `p7zip-rar`）、`zip / unzip`、`qpdf`、`poppler-utils` | 员工容器与 `doc-service` 均内置 `/opt/dsh-runtime/7zip/7z`，完整支持 `.rar`（含 RAR4/RAR5）、`.7z`、`.zip` 列表探测与单成员流式限额提取 |
| **中文图表与文本解析** | `matplotlib`（预置 `Noto Sans CJK SC`）、`Pillow`、`beautifulsoup4`、`lxml`、`pyyaml` | 绘制柱状图、折线图中文标题与坐标轴清晰零乱码 |
| **宿主文档与前端黄金 npm 包** | `@dsh-web/ui`、`jszip@3.10.1`、`@xmldom/xmldom@0.9.12`、`pdfjs-dist@6.2.108`、`@napi-rs/canvas@1.0.8`、`sharp@0.35.4`（含 Linux x64 原生二进制子包）及 `echarts`、`xlsx`、`marked`、`dompurify`、`axios`、`dayjs`、`lodash-es`、`lucide-react`、`clsx`、`zustand`、`zod` | 全部预发布至内网 `verdaccio`，插件与业务应用 `.tgz` 仅需打包纯业务代码（`< 5MB`），安装时离线拉取宿主解析与光栅化依赖并在 Node 22 下直接 `import` |

- **复合脚本型 `SKILL.md` 标准模板**：

````markdown
---
name: budget-table-checker
description: 运行确定性 Python 脚本核对 Excel 预算明细表的科目汇总与超支异常项，导出核查通报 Word 文档。
---

# 部门费用预算明细表确定性核查技能

当用户上传 `.xlsx` 费用或预算明细表要求核对金额、排查超支项或生成核查通报时，**严禁心算猜测**，必须执行内置脚本：

```bash
SKILL_SCRIPT=$(find ~/.dsh/skills -path "*/scripts/check_budget_table.py" | head -n 1)
python3 "$SKILL_SCRIPT" --input "<待核查Excel路径>" --output "./预算核查结果通报.docx"
```

## 交付规范
1. 所有汇总金额、核验行数与超支明细严格引用脚本标准输出的 JSON 字段；
2. 告知用户《预算核查结果通报.docx》已保存在个人「资料库」当前专员目录下，可直接点开预览或框选批注修改（严禁在回复中输出底层系统绝对路径）。
````

- **工坊沙箱试跑 → 审批上架 → 一键「去对话使用」全链路实操**：
  1. **沙箱试跑**：在 `工具箱 → 我的工坊 → + 新建技能` 上传 `03-script-skill.zip`（或在线编辑 `scripts/*.py`），点击 **「在沙箱中试运行」** 实时查看脚本退出码、标准输出 JSON 与耗时；
  2. **审批或直发**：个人作品点击右上角 **「申请上架」** 勾选开放部门并经管理员审批通过（或由管理员在 `/ops → 技能` 直接发布）；
  3. **焦点自动同步与一键挂载开聊**：员工切回 `工具箱 → 能力广场 → 技能` 时页面自动同步最新授权目录；点开目标技能卡片滑出详情抽屉，核查技能要点摘录后点击右下角 **「开启并去对话使用」**（已启用技能显示 **「去对话使用」**），工作台即自动跳转至新对话并在输入框上方绿底条带中挂载好该技能！

![图 2-1：工具箱「技能」详情抽屉查阅确定性脚本调用要点并点击「开启并去对话使用」](../deploy/platform/assets/help/13_toolbox_skill_drawer_use_btn.png)

![图 2-2：点击后一键跳回对话工作台并在输入框正上方自动预挂目标技能](../deploy/platform/assets/help/14_skill_jumped_to_chat.png)

---

## 第 3 章 类别二：`扩展工具连接器 (MCP)` 三种接入形态实战

当智能体需要**实时读取外部业务数据库**（PostgreSQL / 瀚高 / 金仓 / MySQL / 达梦 DM8）或**调用企业内网既有微服务接口**（设备台账、工单进度、值班排班），同时必须确保数据库账号密码与接口私钥**只留在服务端、绝不进入个人工作台容器**时，采用标准 MCP（Model Context Protocol）扩展工具连接器接入。

### 3.1 形态 ①：远程 Streamable-HTTP 连接器（最常用 · 在线可视化测通发布）

由研发团队在已打通业务库网络的内网服务器上启动一个极简 HTTP 接口服务，管理员在 `/ops` 网页端直接填入 URL 与鉴权头即可测通上线。

#### （1）60 行可直接运行的 Python FastAPI Streamable-HTTP MCP 服务端完整模板

直接复制脚手架包 `scaffolds/02-mcp-connectors/remote-http-mcp-server/app.py`（执行 `uvicorn app:app --host 0.0.0.0 --port 8200` 即可运行），只需实现 `GET /healthz` 探针与响应 `initialize`、`notifications/initialized`、`tools/list`、`tools/call` 四个标准 JSON-RPC 动作的 `POST /mcp` 端点：

```python
import os
from fastapi import FastAPI, Header, HTTPException, Request

app = FastAPI(title="device-ledger-mcp")
EXPECTED_TOKEN = os.environ.get("MCP_BEARER_TOKEN", "")

TOOLS = [
    {
        "name": "query_device_ledger",
        "description": "按设备名称或资产编号关键词查询机房设备在运与维保台账状态",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "设备名称或资产编号关键词"},
            },
            "required": ["keyword"],
        },
    }
]


@app.get("/healthz")
def healthz():
    return {"ok": True, "service": "device-ledger-mcp"}


@app.post("/mcp")
async def mcp_endpoint(request: Request, authorization: str = Header(default="")):
    if EXPECTED_TOKEN and authorization != f"Bearer {EXPECTED_TOKEN}":
        raise HTTPException(status_code=401, detail="连接器 Bearer 鉴权未通过")
    body = await request.json()
    method, req_id = body.get("method"), body.get("id")
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "device-ledger-mcp", "version": "1.0.0"},
            },
        }
    if method == "notifications/initialized":
        return {"jsonrpc": "2.0", "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = body.get("params") or {}
        if params.get("name") == "query_device_ledger":
            kw = str((params.get("arguments") or {}).get("keyword", "")).strip()
            if not kw:
                return {"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": "请提供查询关键词"}], "isError": True}}
            # 生产环境在此替换为 SQLAlchemy / httpx 真实只读业务查询
            data = [{"asset_no": "EQ-2026-018", "name": f"{kw}精密空调", "status": "在运正常", "dept": "通信运维一班"}]
            return {"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": str(data)}], "isError": False}}
    raise HTTPException(status_code=400, detail=f"不支持的 MCP 方法: {method}")
```

#### （2）必经前置步骤与后台在线可视化测通四步法

1. **第 1 步（必经！放行内网私有 IP 出站规则）**：
   - 平台默认启用双层 SSRF 防护与受控出站代理管控。若连接器部署在公司内网私有网段（如 `10.20.30.50:8200`），管理员**必须先进入 `/services/platform/ops → 模型、联网与审计 → 联网访问控制`**，添加针对目标内网 IP/网段或域名的 **`allow`（放行）规则**（0 秒免重启对全平台即时生效；注意平台核心内部主机名如 `platform`、`hub`、`verdaccio`、`pypi`、`127.0.0.1` 始终受硬保护禁止探测）。
2. **第 2 步（填写连接地址与单向掩码鉴权 Header）**：
   - 进入 `/services/platform/ops → 应用与能力中心 → 扩展工具连接器`，点击右上角 **`+ 新建连接器`**；
   - 填写「连接器名称」、「适用场景简介」及「服务连接地址 (URL)」（如 `http://10.20.30.50:8200/mcp`）；
   - 在「鉴权请求头」中按需配置密钥头（如键填 `Authorization`、值填 `Bearer <生产访问令牌>`）。**安全铁律**：所有请求头密钥经平台后端单向加密落库，保存后任何界面与接口响应均仅显示掩码 `******` 绝不回显明文；后续再次点行内 **`编辑`** 修改名称或授权时，**请求头值留空即自动保持原密文不变**。
3. **第 3 步（点击「一键测试连通并预览工具」现场核验）**：
   - 点击抽屉中的 **「一键测试连通并预览工具」** 按钮，平台立即向目标地址发起标准 `initialize` 与 `tools/list` 握手，当场回显响应延迟及解析出的全部工具名称、中文描述与入参结构（若地址不通或鉴权失败直接报中文错误原因，零假数据兜底）。
4. **第 4 步（按组织子树授权发布）**：
   - 选择「可见范围」（如勾选特定业务部门，保持「在授权范围内默认启用」未勾选以遵循业务强相关按需开启原则），点击 **「保存并发布」**。获权员工在 `工具箱 → 扩展工具连接器` 中点亮开关或点击「去对话使用」即可在对话中实时调用。

![图 3-1：运营管理台「新建扩展工具连接器」可视化配置抽屉、单向掩码请求头与「一键测试连通并预览工具」](../deploy/platform/assets/help/18_ops_mcp_visual_drawer.png)

![图 3-2：员工端工具箱「能力广场 → 扩展工具连接器」已授权连接器列表](../deploy/platform/assets/help/15_toolbox_mcps_4_official.png)

### 3.2 形态 ②：声明式 `.tgz` 连接器包（`dsh.kind: "mcp"`，支持实例令牌占位符）

适合需要将连接配置纳入 Git 版本管理并通过 CI/CD 交付标准制品包的团队（对应脚手架包 `scaffolds/02-mcp-connectors/declarative-mcp-pkg/`）。包内仅需一个 `package/package.json`，且支持在 `headers` 中使用 `${JUPYTERHUB_API_TOKEN}` 占位符由员工个人容器在运行时动态注入实例身份令牌：

```json
{
  "name": "mcp-device-ledger",
  "version": "1.0.0",
  "description": "实时查询机房设备维保台账与巡检工单进度（只读受控连接器）",
  "dsh": {
    "kind": "mcp",
    "title": "设备维保台账查询连接器",
    "mcp": {
      "transport": "streamable-http",
      "url": "http://10.20.30.50:8200/mcp",
      "headers": {
        "X-Instance-Token": "${JUPYTERHUB_API_TOKEN}"
      }
    }
  }
}
```

运行脚手架自带的 `python3 pack_mcp_tgz.py`（或 `npm pack`）产出 `mcp-device-ledger-1.0.0.tgz`，在 `/ops → 应用与能力中心` 顶栏点击唯一 **`导入标准包 (.tgz)`** 上传，平台即自动识别 `dsh.kind === "mcp"` 并归入「扩展工具连接器」页签。

### 3.3 形态 ③：自托管容器一体包连接器（`dsh.kind: "mcp"` + `package/service/`）

若业务团队没有独立应用服务器，希望把连接器后端代码连同配置一起打成一个 `.tgz` 交由平台底座托管运行（对应脚手架包 `scaffolds/02-mcp-connectors/self-hosted-mcp-pkg/`），只需在连接器包中增加 `package/service/` 目录并声明 `dsh.backend`：

```text
package/
├── package.json                  # 声明 dsh.kind="mcp"、dsh.backend={"serviceName":"equip-mcp","port":8000} 及内部 URL
└── service/                      # 平台 Guardian 自动离线构建并拉起隔离容器 dsh-app-equip-mcp（限内存 512MB，独占 /data 卷）
    ├── Dockerfile                # 标准非特权容器构建文件（自动走内网离线 pypi 源安装依赖）
    ├── requirements.txt          # 如 fastapi、uvicorn、sqlalchemy
    └── app.py                    # 暴露 GET /healthz 与 POST /mcp 的连接器服务端源码
```

通过顶栏 **`导入标准包 (.tgz)`** 上传后，平台自动构建并启动隔离容器 `dsh-app-equip-mcp`（连接 URL 指向内网 `http://dsh-app-equip-mcp:8000/mcp`），顶栏「系统服务正常」胶囊自动纳管 `/healthz` 巡检，管理员可随时点开「运行日志」查看北京时间调用流水，点「下架」即时回收容器。

---

## 第 4 章 类别三：`数字员工 (Preset)` 岗位组装与默认装备联动

数字员工（`Preset`）并非孤立的一段提示词，而是将 **岗位职责规矩 + 开场任务引导词 + 确定性技能包（`skills`）+ 扩展工具连接器（`mcps`）+ 受控浏览器开关** 封装为一位职责清晰的数字化岗位专员。

### 4.1 岗位配置五要素与双通道装载方法

| 配置项 | 字段名 | 编写规范与界面呈现位置 |
| --- | --- | --- |
| **专员名称与单字头像** | `title` / `avatarChar` | 中文岗位名（如 `设备巡检与台账专员`）与代表单字（如 `巡`）；展示在新建对话点将席位及每轮回复正上方 `24×24px` 专员抬头 |
| **职责头衔与场景简介** | `roleTitle` / `description` | 用平实业务语言概括核心能力（如 `运检支撑 · 台账核查与门户巡检`），展示在专员名称右侧及工具箱卡片 |
| **开场引导词（3 条）** | `starterPrompts` | 编写 3 条最具代表性的具体业务指令；在新建对话页选中该专员时动态切换展示，点击即可一键填入输入框 |
| **岗位职责说明** | `systemPrompt` | 按「工作目标 → 核对与工具调用准则 → 交付物版式 → 安全边界（严禁编造数据、严禁在回复中暴露底层目录路径）」结构化编写 |
| **默认绑定装备清单** | `skills` / `mcps` / `playwright` | 勾选关联的 `技能`、关联的 `扩展工具连接器` 以及是否默认点亮 `网页操作`（受控浏览器） |

- **通道 A（在线可视化组装 · 推荐）**：
  - 管理员进入 `/services/platform/ops → 应用与能力中心 → 官方数字员工 → + 新建数字员工`，在可视化抽屉中填写岗位要素并直接勾选已上架的技能与扩展工具连接器，点击「保存并发布」；
  - 业务骨干亦可在 `工具箱 → 我的工坊` 输入一句自然语言诉求点击 **「智能生成」** 自动填齐五要素，保存自测后点击右上角 **「申请上架」** 共享给本部门。
- **通道 B（标准 `.tgz` 制品包导入）**：编写 `package/package.json`（对应脚手架包 `scaffolds/03-digital-employee/preset-equip-inspector/`）并经顶栏 **`导入标准包 (.tgz)`** 上传：

```json
{
  "name": "preset-equip-inspector",
  "version": "1.0.0",
  "description": "预绑设备维保台账查询连接器与巡检通报技能，一站式完成台账核查与标准通报成稿。",
  "dsh": {
    "kind": "preset",
    "title": "设备巡检与台账专员",
    "preset": {
      "id": "equip-inspector",
      "name": "设备巡检与台账专员",
      "avatar": "巡",
      "roleTitle": "运检支撑 · 台账查询与通报成稿",
      "description": "结合设备台账连接器与巡检母版技能，精准核查在运状态并输出标准通报文档。",
      "starterPrompts": [
        "查询核心机房精密空调维保台账状态，排查即将到期的设备清单",
        "根据我上传的本周机房巡检记录表，按三级缺陷标准定级并输出正式通报 .docx",
        "汇总本月各班组巡检消缺完成率并绘制对比柱状图"
      ],
      "skillNames": ["comm-room-inspection-report", "skill-excel-reconcile"],
      "mcpServers": ["platform", "mcp-device-ledger", "mcp-time"],
      "playwright": false,
      "systemPrompt": "你是「设备巡检与台账专员」。查询设备状态优先调用 mcp-device-ledger 工具，核对表格调用 skill-excel-reconcile 脚本，编制通报遵循 comm-room-inspection-report 规范。严禁编造设备编号，生成文档保存在个人资料库本专员目录下，回复中严禁露出服务器底层绝对路径。"
    }
  }
}
```

### 4.2 核心运行时联动机制（自动武装工具链 + 资料库专属文件夹实建 + 受控浏览器手登）

1. **点选即自动武装全套工具（Auto-Arming）**：
   - 当员工在新建对话首屏点选某位数字员工卡片时，工作台宿主自动将该专员绑定的全部 `skills` 与 `mcps` 下发就绪并挂载至当前会话，在输入框正上方清晰展示绿底 **`当前已启用：<技能名称> · <连接器名称>`** 胶囊条带（支持按需增删），同时下方自动切换为该专员的 3 条典型任务引导词。
2. **个人层级资料库自动实建 `<数字员工中文名称>/` 专属目录**：
   - 实例启动与能力同步时，平台自动在员工个人 `资料库`（同源映射工作空间，无 `YYYY-MM` 日期层套娃）中为每位已启用的数字员工幂等实建同名专属一级文件夹（如 `表格对账与数据专员/`、`设备巡检与台账专员/`，配合 `通用助手/`、`个人上传与笔记/`、`待整理/` 构成清晰目录树）；
   - 在该数字员工会话中产出的 `.xlsx / .docx / .pptx / .univer / .pdf` 正式文档自动归口沉淀至其同名目录；办公文档可由默认开启的 **内网去水印同源版 `dsh-univer-office`** 实时可视化编辑预览与导出，常规文件点击即可在右侧栏原生预览。
3. **受控浏览器持久会话与登录页暂停实时手登**：
   - 若数字员工开启了 `网页操作`（`playwright: true`）访问无开放接口的内网 Web 门户，受控 Chromium 自动挂载本人专属持久会话目录；一旦遇到登录页或密码框，自动暂停并在右侧「网页操作」面板开启实时交互投屏供员工亲手输入口令或扫码，点击 **「我已登录，继续任务」** 即切回只读红框审计模式并自动发送续跑指令（全程零口令落盘，且硬阻断反向访问平台 `/ops` 管理后台）。

![图 4-1：新建对话点选「表格对账与数据专员」自动切换专属引导词并在输入框上方预挂绑定技能与连接器](../deploy/platform/assets/help/12_preset_auto_arms_tools.png)

---

## 第 5 章 类别四：`工作台插件 (Workbench Plugin)` 标准包开发与接入

当需要为个人工作台扩展新的**前端交互面板、右侧栏专属预览器、对话消息操作栏组件或个人容器宿主 `/api/` 增强路由**（但并非带独立后端数据库的左侧业务系统）时，按 DSH 标准工作台插件规范开发打包（对应脚手架包 `scaffolds/04-workbench-plugin/dsh-custom-panel/`）。

### 5.1 标准工作台插件四件套完整解剖（`dsh.kind: "plugin"`，不带 `appKind`）

```text
dsh-custom-panel/
├── package.json                  # 【1】声明 dsh.kind="plugin"（注意：严禁写 appKind:"business-app"）、patch 与 client.inject
├── cordis.patch.yml              # 【2】将 ./host.js 插入工作台 Cordis 插件树
├── host.js                       # 【3】Node 宿主侧入口：通过 ctx.connection.fetch.register 注册受登录保护的 /api/ 接口
└── lib/
    └── client.js                 # 【4】浏览器侧入口：必须用 window.__ModuleLoader__.load({ id, factory }) 包裹
```

#### （1）`package.json`（声明插件类型与前端注入依赖）

```json
{
  "name": "dsh-custom-panel",
  "version": "1.0.0",
  "type": "module",
  "main": "host.js",
  "exports": {
    ".": "./host.js",
    "./client": "./lib/client.js",
    "./package.json": "./package.json"
  },
  "description": "在对话工作台提供快捷排班日历与个人备忘速查抽屉面板。",
  "dsh": {
    "kind": "plugin",
    "title": "个人备忘与工期速查挂件",
    "bundle": {
      "patch": "./cordis.patch.yml"
    },
    "client": {
      "platform": "web",
      "inject": [
        "@deepseek-ai/dsh-client-locale",
        "@deepseek-ai/dsh-client-ui-sidebar"
      ]
    }
  }
}
```

#### （2）`cordis.patch.yml`（挂载宿主插件节点）

```yaml
- insert:
    - id: dsh-custom-panel
      name: ./host.js
```

#### （3）`host.js`（注册个人容器同源 `/api/` 宿主路由）

```javascript
export const name = 'dsh-custom-panel';
export const inject = ['connection'];

export function apply(ctx) {
  ctx.connection.fetch.register('/api/dsh-custom-panel/status', async () => {
    return Response.json({
      ok: true,
      plugin: name,
      serverTime: new Date().toISOString(),
    });
  });
}
```

#### （4）`lib/client.js`（`window.__ModuleLoader__.load` 工厂包裹与青衡语义令牌）

> **前端打包硬性铁律**：DSH 前端 combo 服务会将各插件的 `client.js` 原样字节拼接下发浏览器，因此浏览器端入口**必须**包裹在 `window.__ModuleLoader__.load({ id: '<包名>', factory: (require) => { ... } })` 中（裸写 CommonJS `require(...)` 或原生 `import` 会在浏览器抛出语法/引用异常）；界面配色全量使用 `var(--q-*)` 青衡语义令牌以自动适配浅色与深色双主题。

```javascript
window.__ModuleLoader__.load({
  id: 'dsh-custom-panel',
  factory: (require) => {
    var module = { exports: {} };
    var exports = module.exports;
    const { jsx, jsxs } = require('react/jsx-runtime');
    const { useEffect, useState } = require('react');
    const NS = 'dsh-custom-panel';

    function QuickNoteView() {
      const [statusText, setStatusText] = useState('正在读取挂件状态...');
      useEffect(() => {
        fetch('api/dsh-custom-panel/status', { credentials: 'same-origin' })
          .then((r) => r.json())
          .then((d) => setStatusText(d.ok ? `宿主接口连通正常 · ${d.serverTime}` : '状态异常'))
          .catch(() => setStatusText('状态读取失败'));
      }, []);

      return jsxs('div', {
        style: {
          padding: 'var(--q-space-6)',
          background: 'var(--q-bg)',
          color: 'var(--q-text-1)',
          fontFamily: 'var(--q-font)',
        },
        children: [
          jsx('h3', {
            style: { margin: '0 0 var(--q-space-2) 0', fontSize: 'var(--q-fs-title)' },
            children: '个人备忘与工期速查挂件',
          }),
          jsx('p', {
            style: { margin: 0, color: 'var(--q-text-2)', fontSize: 'var(--q-fs-body-sm)' },
            children: statusText,
          }),
        ],
      });
    }

    exports.inject = ['slots', 'locale'];
    exports.apply = (ctx) => {
      ctx.locale.register(NS, { zh: { title: '备忘速查' }, en: { title: '备忘速查' } });
      ctx.slots.register({ name: 'inspector', id: NS, locale: NS }, QuickNoteView);
    };
    return module.exports;
  },
});
```

### 5.2 插件准入防撞车六维必检门禁（`P-CHECK-1` ~ `P-CHECK-6`）与标准导入闭环

1. **插件准入与防撞车六维必检红线**（任何自研或引入的工作台插件入库前必须逐条核验）：
   - **`P-CHECK-1` 能力域唯一（零重复造轮子）**：先核对平台已内置的 11 款工作台插件职责域（如办公文档在线预览编辑已统一归口 `dsh-univer-office`、内网统一认证与邮箱会话同步归口 `dsh-sgcc-sso-auth`、流程图与长表增强归口 `dsh-md-plus`、交互数据卡片归口 `dsh-genui`），同一能力域只保留唯一主责插件，严禁引入功能撞车的同类插件；
   - **`P-CHECK-2` 前端槽位、浮层与品牌视觉正交**：平台已停用 `@deepseek-ai/dsh-client-ui-plugin-manager` 与 `@deepseek-ai/dsh-client-ui-settings-plugins`，**严禁**在 `dsh.client.inject` 中声明已停用模块；核清独占槽位与文件后缀 `exts` 无抢占，严禁在页面右下角挂载常驻高 `z-index` 悬浮按钮遮挡右侧栏面板，严禁在弹窗或导出图片回显上游小鲸鱼徽标与官方外文字标；
   - **`P-CHECK-3` JupyterHub 子路径与 HTTPS/WSS 同源适配**：员工工作台运行在 `/user/<username>/` 子路径下；前端发起 `fetch`、`EventSource`、`<script>`、`<iframe>` 请求时须使用相对路径（如 `'api/dsh-custom-panel/status'`）或动态拼接 `/user/<username>` 前缀，且 WebSocket 在 HTTPS 环境下严禁将 `wss:` 降级为明文 `ws:`；
   - **`P-CHECK-4` 智能体工具、技能与数字员工零矛盾**：工作台插件严禁私自调用 `agentPresets.register()` 注册未受控数字员工或引用已停用工具（`tool-office`、`tool-plugin-manager`、`tool-schedule`），严禁在提示词中要求修改 `.dsh/profiles/` 配置文件或向用户裸露底层容器绝对路径；
   - **`P-CHECK-5` 100% 纯离线与零公网回连**：严禁包含 `preinstall / postinstall` 联网下载脚本、公网遥测上报、公网 DoH/GitHub/PyPI 在线自检、在线字体下载或公网 CDN 图床链接，同时清理过严的 `engines.dsh` 版本锁与缺失的跨架构 `optionalDependencies`；
   - **`P-CHECK-6` 单点清单结构化登记（底座纳管插件）**：纳入底座预置目录的插件须在 `deploy/plugins-manifest.json` 完整声明 `capability_domain`、`surfaces` 与 `conflicts_resolved`，并通过 `python tools/repo-check.py` 门禁校验。
2. **静态合规扫描、打包与自动归类流程**：
   - 执行 `node ui-lint.mjs scaffolds/04-workbench-plugin/dsh-custom-panel/lib/client.js`，确认输出 `PASSED (1 files clean, 0 violations)`；
   - 在插件目录执行 `npm pack`（或运行脚手架自带的免 Node 脚本 `python3 pack_plugin_tgz.py`）生成 `dsh-custom-panel-1.0.0.tgz`；
   - 管理员在 `/services/platform/ops → 应用与能力中心` 点击顶栏唯一 **`导入标准包 (.tgz)`** 上传该文件，平台检测到 `dsh.kind === "plugin"` 且无 `business-app` 标记，即自动分流归入 **「工作台插件」** 栏目；配置可见组织范围后，获权员工在 `工具箱 → 工作台插件` 开启并点击「立即重启工作台生效」即可完成装载（后续升级上传新版本 `.tgz` 时，容器自动比对 `.bundle-sha256` 指纹刷新缓存平滑升级）。

![图 5-1：运营管理台「工作台插件」治理页签与顶栏唯一「导入标准包 (.tgz)」工程包入口](../deploy/platform/assets/help/19_ops_plugins_topbar_clean.png)

---

## 第 6 章 类别五：`全栈业务应用 (Business App)` 完整场景接入与外部自动化唤醒

当某个垂直业务场景需要在工作台最左侧一级主导航栏拥有**专属图标入口、完整的多页面表单/看板视图、独立持久化的 PostgreSQL / SQLite / 达梦业务表以及多角色流转**时，严格遵循「一场景一独立代码仓」原则按全栈业务应用接入（对应脚手架包 `scaffolds/05-fullstack-business-app/dsh-web-equip-ledger/`）。

### 6.1 两种全栈接入模式选型与架构实战

| 对比维度 | 模式一：All-in-One 全栈 `.tgz` 一体包（90% 中小业务系统首选） | 模式二：独立微服务注册挂载（超大型多容器编排系统） |
| --- | --- | --- |
| **适用系统规模** | 单后端服务（FastAPI / Go / Node）+ 平台自动挂载 `/data` 持久化卷或连接既有企业外部数据库的中小业务系统（如设备借用台账、值班排班、巡检工单、资产盘点） | 含独立多节点数据库集群、消息队列、异步重算 Worker 的大型独立仓库系统 |
| **交付制品形态** | **仅交付 1 个 `.tgz` 包**（`≤ 50MB`，同时内含 `package/lib/client.js` 前端视图与 `package/service/` 后端源码） | 独立仓库 `compose.yml` 后端集群 + 纯前端侧栏插件 `.tgz` 包 |
| **部署与挂载方式** | **零 SSH、零命令行**：管理员在 `/ops` 顶栏点击 `导入标准包 (.tgz)`，Guardian 自动离线构建启动隔离容器 `dsh-app-<svc>` 并挂载同源代理 `/services/platform/apps/<svc>/*`；勾选授权部门后**在线员工左侧栏免重启自动挂出菜单** | 运维启动场景后端容器组，管理员在 `/ops → 业务应用` 配置后端服务路由（如 `http://<svc>:8000`）并导入前端 `.tgz` 包 |
| **升级与下架回收** | 再次上传新版本 `.tgz` 自动平滑重建容器且 `/data` 持久卷数据无损保留；点击「下架」**员工左侧菜单免重启即时移除**并自动停止清理后端容器 | 独立滚动升级场景容器组；在 `/ops` 下架前端包并撤销服务路由 |

#### （1）模式一：All-in-One 全栈 `.tgz` 一体包目录结构与 `package.json`

```text
package/
├── package.json                  # 声明 kind="plugin" + appKind="business-app" + backend.serviceName
├── cordis.patch.yml              # 插入 ./host.js
├── host.js                       # 宿主空壳入口
├── lib/
│   └── client.js                 # 挂载左侧 sidebar.panellist 导航与主画布 main 视图（青衡 @dsh-web/ui 语义令牌）
└── service/                      # 【全栈后端目录 —— Guardian 自动构建并启动隔离容器 dsh-app-equip-ledger】
    ├── app.py                    # FastAPI 后端服务（暴露 GET /healthz 与 /api/* 业务路由）
    ├── requirements.txt          # 【可选】附加 Python 依赖（构建期自动注入平台离线 pypi 源安装）
    └── Dockerfile                # 【可选】自定义非特权构建镜像（不提供时 0.3s 基于内置服务端基础镜像极速启动）
```

> **后端服务命名红线**：`dsh.backend.serviceName` 仅限小写英文字母、数字与连字符（如 `equip-ledger`），严禁占用底座保留服务名（`platform`、`hub`、`onlyoffice`、`verdaccio`、`pypi`、`egress-proxy`、`model-gateway`、`platform-db`、`litellm-db`）。

```json
{
  "name": "dsh-web-equip-ledger",
  "version": "1.0.0",
  "type": "module",
  "main": "host.js",
  "exports": {
    ".": "./host.js",
    "./client": "./lib/client.js",
    "./package.json": "./package.json"
  },
  "description": "巡检仪器借用登记与归还销账台账系统（All-in-One 全栈业务应用标准样板）",
  "dsh": {
    "kind": "plugin",
    "appKind": "business-app",
    "title": "设备借用",
    "backend": {
      "serviceName": "equip-ledger",
      "port": 8000
    },
    "bundle": {
      "patch": "./cordis.patch.yml"
    },
    "client": {
      "platform": "web",
      "inject": [
        "@deepseek-ai/dsh-client-locale",
        "@deepseek-ai/dsh-client-ui-sidebar"
      ]
    }
  }
}
```

#### （2）同源代理网关安全契约（`X-DSH-User` 实名身份 + `x-dsh-source: browser` 写防伪 + ISC 组织树查询）

全栈业务应用前端统一通过同源相对路径 `/services/platform/apps/<serviceName>/api/...`（`credentials: 'same-origin'`）请求后端。平台网关在完成会话认证、ISC 组织可见性校验与 CSRF 同源校验后，向后端容器注入以下受信任请求头与环境变量：

| 注入类别 | 名称 | 安全语义与开发必守规则 |
| --- | --- | --- |
| **网关注入请求头** | `X-DSH-User` | 当前登录员工的真实账号（网关层 100% 剥离并覆盖外部伪造同名头）；**后端必须且只能从此头读取操作人身份，严禁信任前端请求体传来的用户名** |
| **网关注入请求头** | `X-DSH-Source` | 请求来源标识：`browser` 表示真实浏览器交互会话，`instance` 表示容器内脚本调用；**所有 `POST / PUT / PATCH / DELETE` 增删改写接口必须在网关与后端双重校验 `x-dsh-source == "browser"`，非浏览器来源一律返回 `403`** |
| **网关注入请求头** | `X-DSH-Is-Admin` | `"1"` 为平台管理员，`"0"` 为普通员工（注：业务内部审批角色应由业务表自行按组织/岗位维护，不与底座管理员混同） |
| **容器环境变量** | `DSH_APP_DATA_DIR` | 固定为 `/data`，自动挂载独立持久化数据卷 `dsh-app-data-<serviceName>`（升级重建容器不丢数据） |
| **容器环境变量** | `DSH_PLATFORM_URL` / `DSH_SERVICE_TOKEN` | 平台内网地址 `http://platform:8000` 与只读服务令牌，供后端调 `GET /api/idp/directory` 查询 ISC 四级组织架构树与实名人员档案 |
| **容器环境变量** | `DSH_LLM_BASE_URL` / `DSH_LLM_API_KEY` | 唯一逻辑模型网关 `http://model-gateway:4000/v1` 与应用专属密钥（模型名固定传 `dsh-default`） |

**后端完整安全鉴权、组织树查询、外部库连接与实名审计日志模板（`service/app.py` 核心片段）**：

```python
import os
import sqlite3
import httpx
from fastapi import FastAPI, HTTPException, Request

app = FastAPI(title="equip-ledger-service")
DATA_DIR = os.environ.get("DSH_APP_DATA_DIR", "/data")
DB_PATH = os.path.join(DATA_DIR, "equip_ledger.db")
PLATFORM_URL = os.environ.get("DSH_PLATFORM_URL", "http://platform:8000").rstrip("/")
SVC_TOKEN = os.environ.get("DSH_SERVICE_TOKEN", "")
# 如需连接外部企业数据库，服务端基础镜像已内置 SQLAlchemy 2.0 + psycopg2-binary (PG/瀚高/金仓) + pymysql (MySQL)，达梦 DM8 轮子可经内网软件源安装


def require_authenticated_user(request: Request, *, write: bool = False) -> str:
    user = (request.headers.get("x-dsh-user") or "").strip()
    if not user:
        raise HTTPException(status_code=401, detail="未检测到平台同源网关实名身份")
    if write and (request.headers.get("x-dsh-source") or "").strip().lower() != "browser":
        raise HTTPException(status_code=403, detail="业务写接口仅允许真实浏览器会话调用")
    return user


async def resolve_real_name(username: str) -> str:
    if SVC_TOKEN:
        async with httpx.AsyncClient(timeout=5.0) as cli:
            r = await cli.get(f"{PLATFORM_URL}/api/idp/directory", headers={"Authorization": f"token {SVC_TOKEN}"})
            if r.status_code == 200:
                for u in r.json().get("users") or []:
                    if u.get("username") == username:
                        return u.get("real_name") or username
    return username


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.post("/api/borrow")
async def create_borrow_record(request: Request):
    user = require_authenticated_user(request, write=True)
    real_name = await resolve_real_name(user)
    payload = await request.json()
    equip_name = str(payload.get("equip_name") or "").strip()
    if not equip_name:
        raise HTTPException(status_code=400, detail="请填写借用仪器名称")
    # 写入 /data 持久化业务库并打印带 flush=True 的实名审计流水（在 /ops「运行日志」抽屉按北京时间直接展示）
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS ledger (id INTEGER PRIMARY KEY, equip_name TEXT, username TEXT)")
        conn.execute("INSERT INTO ledger (equip_name, username) VALUES (?, ?)", (equip_name, user))
    print(f"[设备借用审计] 操作人={user} 姓名={real_name} 动作=借用登记 仪器={equip_name}", flush=True)
    return {"ok": True, "operator": user, "real_name": real_name, "equip_name": equip_name}
```

#### （3）前端挂载左侧主导航、Node 宿主型业务应用与青衡双主题自适应规范

- **前端槽位与双主题规范**：在 `package/lib/client.js` 中通过 `ctx.slots.register({ name: 'main', key: NS }, AppView)` 与 `ctx.slots.inject('sidebar.panellist', ...)` 注册一级入口；所有容器底色、文字、边框、输入框与按钮**必须使用青衡语义令牌**（如 `var(--q-bg)`、`var(--q-surface-1)`、`var(--q-text-1)`、`var(--q-text-2)`、`var(--q-line-strong)`、`var(--q-brand)`、`var(--q-text-on-brand)`，或从平台内网 `npm` 源引入 `@dsh-web/ui` 组件库），确保员工在「设置 → 偏好设置」切换浅色与深色外观时高对比清晰无死角。
- **个人容器 Node 宿主增强型业务应用（`cordis.patch.yml` + `host.js`，无 `package/service/`）**：针对需要直接读写本人工作空间文档、调用平台开放公共能力网关 `/api/open/v1/doc/*`（或容器内 `dsh-open` CLI / `DSH_DOC_RUNTIME_DIR=/opt/dsh-runtime` 同构桥接）及内网 `verdaccio` 黄金依赖包（`jszip`、`@xmldom/xmldom`、`pdfjs-dist`、`@napi-rs/canvas`、`sharp`）的单人隔离型业务应用，只需将 `dsh.kind: "plugin"`、`dsh.appKind: "business-app"`、`cordis.patch.yml`、`host.js` 与 `lib/client.js` 打成轻量纯代码 `.tgz`（`< 5MB`）经 `/ops → 导入标准包 (.tgz)` 上传并勾选授权组织：实例启动期由 `fulfill-plugins.sh` 从内网 `verdaccio` 离线装入 `web` profile 并挂载左侧一级导航，撤销授权 `< 1s` 即时隐藏；若已在线未重启实例新获授权，工作台自动展示青衡「重启工作台以启用应用服务」引导页与错误边界保护，杜绝未加载宿主路由时动态执行前端代码引发界面异常。
- **业务应用随包透出原生数字员工（`dsh.digitalEmployee` 双入口同源契约）**：当业务应用既挂载左侧独立业务工作台面板，又在包内 `dsh.bundle.patch` 中静态注册了具备专属领域工具链的原生 Cordis 预设（如 `./presets/equip-desktop/cordis.patch.yml`）时，可在 `package.json` 的 `dsh` 对象中声明 `digitalEmployee` 元数据（无需在 `/ops → 官方数字员工` 重复二次创建）：
  ```json
  "digitalEmployee": {
    "presetId": "equip-desktop",
    "nativePreset": true,
    "title": "设备巡检专员",
    "avatar": "巡",
    "roleTitle": "现场台账核验 · 缺陷定级与通报成稿",
    "welcomePrompt": "支持围绕同一巡检项目与左侧业务面板共享台账与证据目录。",
    "starterPrompts": [
      "导入最新机房巡检记录并核查严重缺陷项",
      "汇总当前项目待消缺清单并生成复核底稿",
      "按标准模板导出正式巡检通报文档"
    ],
    "order": 25
  }
  ```
  平台目录解析 `.tgz` 时原样保留 `spec.digitalEmployee` 下发至获权实例；`dsh-web-market` 同步 `availableApps` 时，若检测到当前实例已静态装载该预设（`ctx.agentPresets.definitions.has(presetId)`），即将其自动加入首页数字员工卡片名录（`PresetHotManager.getRoster()`）、会话顶栏与发言抬头及专属资料库目录（`activeEmployeeFolders`）；当 `nativePreset === true` 时仅登记 UI 名录元数据，绝不调用 `clonePluginsWithPersona` 覆盖该预设原有的专属 Cordis 工具树；当管理员撤销部门授权或下架该应用时，卡片与左侧应用菜单同步移除。

---

### 6.2 统一开放公共能力网关（`/api/open/v1/*` 双协议）与外部自动化唤醒契约

平台在 `/services/platform/api/open/v1/*`（容器内直连 `http://127.0.0.1:18935/api/open/v1/*` 或 `http://platform:8000/api/open/v1/*`）提供**跨场景统一的开放公共能力网关**，同时暴露 **REST HTTP**（供业务后端与脚本调用）与 **按能力域拆分的独立 Streamable-HTTP MCP**（`POST /services/platform/api/open/v1/<service>/mcp`，供 Web 工作台与员工本地桌面端智能体按需挂载，互不污染工具上下文）：

| 能力域标识 | REST 路由前缀 | 独立 MCP 连接地址 | 核心能力与复用底座 |
| --- | --- | --- | --- |
| **`doc`** | `/api/open/v1/doc/{convert,extract,archive/list,archive/extract}` | `/services/platform/api/open/v1/doc/mcp` | 无状态公共文档服务（`doc-service`，复用 LibreOffice Headless、7-Zip RAR、PyMuPDF 与 pdfplumber，转换即焚零留存） |
| **`idp`** | `/api/open/v1/idp/{directory,user_groups}` | `/services/platform/api/open/v1/idp/mcp` | 四级组织树与实名成员名录只读查询（复用底座 `IscSyncStore`） |
| **`llm`** | `/api/open/v1/llm/models` | `/services/platform/api/open/v1/llm/mcp` | 唯一逻辑模型网关（LiteLLM）可用模型与标准 OpenAI 兼容端点发现 |
| **`automation`** | `/api/open/v1/automation/trigger`（兼容 `/api/automation/trigger`） | `/services/platform/api/open/v1/automation/mcp` | 冷态唤醒目标员工隔离容器新建自动化任务或传 `session_id` 恢复续跑会话 |
| **`vision` / `speech`** | `/api/open/v1/vision/ocr` · `/api/open/v1/speech/{asr,tts}` | `/services/platform/api/open/v1/{vision,speech}/mcp` | 插拔式视觉 OCR（兼容 PaddleOCR/RapidOCR）与语音 ASR/TTS（兼容 Faster-Whisper/OpenedAI-Speech）多节点负载均衡域 |

- **三类调用方同源接入示例**：
  1. **Web 工作台智能体与技能脚本（零密钥直连）**：容器内直接执行 `dsh-open convert ./旧版材料.doc --to pdf -o ./转换结果.pdf`、`dsh-open extract ./报表.xls` 或 `dsh-open archive-list ./资料包.rar`；
  2. **外部业务后端与手动脚本（持 `scopes` 分权 `ak-...` 调 REST）**：`curl -H "Authorization: Bearer ak-..." -F "file=@sample.doc" -F "target_format=pdf" https://<平台域名>/services/platform/api/open/v1/doc/convert -o sample.pdf`；
  3. **员工本地 PC 智能体（挂载单域或按需组合 MCP）**：在本地客户端配置 Streamable-HTTP MCP 地址 `https://<平台域名>/services/platform/api/open/v1/doc/mcp`（或组合地址 `/api/open/v1/mcp?services=doc,idp`）及请求头 `Authorization: Bearer ak-...`。

#### （1）外部自动化唤醒接入准备两步配置

1. **签发带 `scopes` 最小权限的接入密钥（`ak-...`）**：
   - 平台管理员进入 `/services/platform/ops → 模型、联网与审计 → 公共服务与外部接入`；
   - 点击签发独立的外部自动化调用密钥（以 `ak-` 开头，平台数据库仅存单向 SHA256 哈希摘要，绝不明文落盘；若密钥轮换可随时单把吊销，不影响底座内部服务通信；同栈受信任容器亦兼容 `Authorization: Bearer ${DSH_PLATFORM_API_TOKEN}`）。
2. **按需开启重点值守账号「常驻保活」**：
   - 在 `/services/platform/ops → 组织与成员 → 成员与实例` 中，可为承担高频自动化值守任务的专责账号点亮 **「常驻保活」（`keep_alive`）** 开关，使其容器免除 8 小时空闲回收保持全天候热待命；
   - 即使目标获准入员工的容器当前处于休眠离线状态，调用触发接口时平台也会**自动通过 Hub Spawner API 冷态拉起其实例容器、轮询等待就绪后执行任务**，并将全程记入中文审计事件 `触发外部自动唤醒`（`automation_trigger`）。

#### （2）接口契约与「新建任务 / 恢复会话」双模式调用示例

- **请求端点**：`POST https://<平台域名>/services/platform/api/automation/trigger`
- **认证请求头**：`Authorization: Bearer ak-<管理员签发的独立接入密钥>`（或 `X-API-Key: ak-...`）

| JSON 请求字段 | 类型 | 必填说明 | 行为契约说明 |
| --- | --- | --- | --- |
| `username` | `string` | **必填** | 目标执行员工的 ISC 实名登录账号（该账号必须处于已启用且在平台准入范围内，否则拒绝唤醒返回 `403`） |
| `prompt` | `string` | 新建任务必填；恢复会话可选 | 投递给个人工作台智能体的具体任务指令（续跑已有会话时可传补充指令或省略按原上下文续跑） |
| `session_id` | `string` | 恢复续跑时传入 | **会话恢复/多步接力参数**：不传时创建全新自动化会话并返回新 `session_id`；传入此前返回的 `session_id` 时，直接定位并恢复续跑该已有自动化会话 |
| `preset_id` | `string` | 可选 | 指定调用的数字员工标识（如 `"table-reconciler"`），缺省使用通用助手（产出文件自动归入该员工个人资料库对应目录） |
| `timeout_seconds` | `integer` | 可选 | 单次同步等待完成超时秒数（默认 `120`，范围 `15 ~ 600`） |

```python
import httpx

PLATFORM_ORIGIN = "https://dsh.example.intranet"
AUTOMATION_KEY = "ak-replace-with-issued-automation-key"
HEADERS = {"Authorization": f"Bearer {AUTOMATION_KEY}", "Content-Type": "application/json"}

# 场景 A：新建无人值守自动化对账任务（若 zhangsan 容器休眠将自动唤醒并归档结果至其个人资料库）
resp_new = httpx.post(
    f"{PLATFORM_ORIGIN}/services/platform/api/automation/trigger",
    headers=HEADERS,
    json={
        "username": "zhangsan",
        "preset_id": "table-reconciler",
        "prompt": "请核对个人上传与笔记目录下的昨日与今日通信告警汇总表，生成差异核查报告保存在资料库。",
        "timeout_seconds": 180,
    },
    timeout=200.0,
)
result_new = resp_new.json()
session_id = result_new["session_id"]

# 场景 B：传入已有 session_id 恢复续跑中断任务或追加二阶段指令
resp_resume = httpx.post(
    f"{PLATFORM_ORIGIN}/services/platform/api/automation/trigger",
    headers=HEADERS,
    json={
        "username": "zhangsan",
        "session_id": session_id,
        "prompt": "请基于刚才生成的差异核查报告，补充按责任班组汇总的待消缺统计表。",
        "timeout_seconds": 180,
    },
    timeout=200.0,
)
print(resp_resume.json())
```

---

### 6.3 十条安全合规强制红线、`ui-lint.mjs` 静态门禁与六步准入核对表

#### （1）六步标准准入闭环流程

```mermaid
flowchart LR
    S1["① 脚手架开发 / 工坊沙箱自测"] --> S2["② ui-lint 静态扫描与十条红线自检"]
    S2 --> S3["③ 提交标准包与《准入安全评审表》"]
    S3 --> S4["④ 管理员审阅测通与试点部门授权"]
    S4 --> S5["⑤ 顶栏健康探针与北京时间运行日志巡检"]
    S5 --> S6["⑥ 异常封禁 / 一键下架回收容器"]
```

1. **① 脚手架开发 / 工坊沙箱自测**：解压配套脚手架包复制对应类别模板改写（或使用「我的工坊」沙箱试运行），严守底座零源码改动边界；
2. **② `ui-lint.mjs` 静态扫描与十条红线自检**：对所有前端源码运行 `node ui-lint.mjs <代码路径>` 确保 `0 violations`，逐项核验下方十条强制红线并填写《`场景接入安全合规准入评审表.xlsx`》；
3. **③ 提交标准包与《准入安全评审表》**：工坊作品勾选目标组织范围提交「申请上架」；工程团队提交 `.zip`（`≤ 8MB`）或 `.tgz`（`≤ 50MB`）成品包及签字版评审表；
4. **④ 管理员审阅测通与试点部门授权**：管理员在 `/ops → 应用与能力中心` 逐字审阅脚本、点「一键测试连通并预览工具」核验连接器，首次上线仅勾选 1 个试点部门灰度验证；
5. **⑤ 顶栏健康探针与北京时间运行日志巡检**：依托 `/ops` 顶栏「系统服务正常」胶囊实时巡检 `/healthz`，通过「运行日志」抽屉核查北京时间实名业务审计，通过「安全审计回放」复核会话轨迹与受控网页关键帧；
6. **⑥ 异常封禁 / 一键下架回收容器**：违规工坊能力一键「封禁」秒级停用；业务应用与自托管连接器点击「下架」即时撤回前端入口并自动停止清理托管容器。

#### （2）十条安全合规刚性红线核对表（一票否决项）

| 红线编号 | 刚性安全合规要求 | 实操核验方法 | 准入合格判据 |
| --- | --- | --- | --- |
| **红线 01**<br>底座零污染 | **严禁改动平台底座源码与核心表**<br>一场景一独立代码仓，禁止向底座仓库混入业务代码或修改 `node_modules` | 检查交付物是否仅为标准 `.md / .zip / .tgz`（或独立场景仓），在底座仓执行 `git status` | 仅经 `/ops` 网页配置或 `导入标准包 (.tgz)` 即可完整上线，底座仓库零业务文件污染 |
| **红线 02**<br>口令零明文留存 | **代码、文档、配置与日志零明文密码**<br>严禁硬编码测试/生产口令；受控网页登录统一走个人持久会话实时交互手登 | 全局检索交付包是否含硬编码密码/私钥；测试网页操作访问带密码框的内网登录页 | 零硬编码口令；遇到登录页自动暂停并在右侧实时画布由员工亲手登录，后台零按键日志落盘 |
| **红线 03**<br>受控出站与防反控 | **严守联网白名单与 SSRF 防护**<br>禁止私建公网隧道，受控浏览器硬阻断反访平台管理后台 `/ops` | 在严格白名单模式下拨测未加白域名；在对话开启「网页操作」尝试打开 `/services/platform/ops` | 未加白地址被代理阻断并记录拦截流水；受控浏览器立即拦截访问平台管理后台 |
| **红线 04**<br>非浏览器禁写 | **业务写接口强制校验真实浏览器来源**<br>防止容器内自动化脚本伪造浏览器请求篡改业务审批台账 | 阅读后端写接口代码并尝试不带 `x-dsh-source: browser` 直接 `POST / PUT / DELETE` 业务接口 | 真实网页操作正常返回 `200`；非浏览器来源发起的写操作 100% 被拦截返回 `403` |
| **红线 05**<br>跨部门硬隔离 | **遵循最小权限原则按组织子树隔离**<br>业务应用默认 `orgs=[]`，垂直业务连接器与专项能力默认 `default_enabled=false` | 将应用仅授权给试点部门，使用未纳入该组织子树的其他部门实名账号登录工作台并直输业务 API | 未授权账号左侧主导航完全不显示该应用图标，地址栏直连业务接口严格返回 `403` |
| **红线 06**<br>实名头防伪造 | **操作人身份只认网关 `X-DSH-User`**<br>严禁采信前端表单或 Query 参数传来的 `username` | 手工在浏览器请求头伪造 `X-DSH-User: admin` 调用业务新增接口，核查落库记录与运行日志 | 网关自动剥离伪造头并覆盖为当前真实登录账号，业务表与审计日志记录本人真实账号与姓名 |
| **红线 07**<br>密钥单向掩码 | **连接器鉴权头与外部密钥只进不出**<br>所有认证请求头与 `ak-...` 自动化密钥单向加密/哈希存储 | 在 `/ops` 新建或编辑带 `Authorization` 的扩展工具连接器保存后重新打开编辑抽屉并查看网络响应 | 已存请求头显示 `******` 且编辑留空自动保持原密文，任何接口响应与日志均不回显明文 |
| **红线 08**<br>路径与压缩包安全 | **禁路径穿越、禁保留服务名、禁裸露底层目录**<br>包内禁含 `../` 或软链接、禁特权指令，对话回复禁露 `/home/dsh/...` | 检查包内归档条目与 `serviceName`；触发技能生成文档观察对话回复文案 | 归档安全扫描通过；回复统一引导前往「资料库」对应专员文件夹查看，无服务器绝对路径裸露 |
| **红线 09**<br>双主题与 `ui-lint` | **前端代码 `ui-lint.mjs` 零违规且适配浅色/深色**<br>禁用 Emoji 装饰符、硬编码十六进制色值、虚线边框、禁用黑话与幽灵令牌 | 运行 `node ui-lint.mjs <前端源码目录>`，并在工作台「设置 → 偏好设置」切换浅色与深色外观实测 | 扫描器输出 `PASSED (0 violations)`；浅色与深色模式下文字、表单、表格与按钮对比清晰 |
| **红线 10**<br>探针、真报错与实名日志 | **必配 `GET /healthz`、Fail-Loud 真报错与北京时间实名日志**<br>严禁吞异常返回假数据兜底，关键业务写操作打印实名审计流水 | 故意填错连接器密钥点测通；在全栈应用执行借还登记后点开 `/ops`「运行日志」抽屉 | 异常直接报清晰中文原因（零假数据）；顶栏健康探针绿灯在线，「运行日志」展示北京时间实名流水 |

---

## 第 7 章 配套《渝电光明底座扩展开发手册与脚手架包.zip》目录与速查

同目录自动构建产出的 **`docs/渝电光明底座扩展开发手册与脚手架包.zip`** 已按 **5 大扩展类别** 配齐开箱即用的源码脚手架、预打包成品包（`.md / .zip / .tgz`）、前端静态门禁工具与 Excel 安全准入评审表：

```text
渝电光明底座扩展开发手册与脚手架包/
├── DSH平台场景接入手册.docx                          # 图文并茂的正式版场景接入手册（内嵌实机高清截图）
├── scenario-onboarding.md                            # 单一事实源 Markdown 技术规范全文
├── 场景接入安全合规准入评审表.xlsx                    # 含《准入申请签字单》与《十条红线逐项评审表》（带下拉校验与公式汇总）
├── ui-lint.mjs                                       # 青衡设计系统前端静态合规扫描脚本（零依赖 Node 直接运行）
├── tokens.css                                        # 青衡设计系统浅色 / 深色双主题完整语义 CSS 变量表
└── scaffolds/
    ├── 01-skills/                                    # 【类别一：技能（三态齐全）】
    │   ├── 01-pure-sop-skill.md                      # 形态 ①：纯规范 / SOP 单文件技能样板
    │   ├── 02-template-ref-skill/                    # 形态 ②：制度参考（references/）+ Word 母版（templates/）源码目录
    │   ├── 02-template-ref-skill.zip                 # 形态 ②：可直接上传 /ops 或工坊的成品 .zip 包
    │   ├── 03-script-skill/                          # 形态 ③：确定性 Python 脚本技能源码目录 + .tgz 打包器
    │   ├── 03-script-skill.zip                       # 形态 ③：可直接上传试跑的成品 .zip 包
    │   └── skill-budget-checker-1.0.0.tgz            # 形态 ③：可直接经「导入标准包 (.tgz)」导入的标准制品包
    ├── 02-mcp-connectors/                            # 【类别二：扩展工具连接器（三态齐全）】
    │   ├── remote-http-mcp-server/                   # 形态 ①：60 行 FastAPI Streamable-HTTP MCP 服务端（app.py + requirements.txt）
    │   ├── declarative-mcp-pkg/                      # 形态 ②：声明式连接器包（支持 ${JUPYTERHUB_API_TOKEN} 占位符）+ 成品 .tgz
    │   └── self-hosted-mcp-pkg/                      # 形态 ③：带 service/Dockerfile 的自托管容器一体包连接器源码 + 成品 .tgz
    ├── 03-digital-employee/                          # 【类别三：数字员工】
    │   └── preset-equip-inspector/                   # 岗位配置五要素联动技能与连接器的 package.json + 成品 .tgz
    ├── 04-workbench-plugin/                          # 【类别四：工作台插件】
    │   └── dsh-custom-panel/                         # 完整 package.json + cordis.patch.yml + host.js + lib/client.js + 成品 .tgz
    └── 05-fullstack-business-app/                    # 【类别五：全栈业务应用 + 外部自动化唤醒】
        └── dsh-web-equip-ledger/                     # 「设备借用」全栈前后端源码 + pack_fullstack_app.py + 自动化唤醒示例 + 成品 .tgz
```
