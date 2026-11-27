# 信通千问（DSH 平台）场景接入与扩展开发规范手册

> **正式交付件**：同目录 [DSH平台场景接入手册.docx](DSH平台场景接入手册.docx) 与工程脚手架压缩包 `docs/信通千问底座扩展开发手册与脚手架包.zip`（内含《01_扩展能力与业务场景准入安全评审表.xlsx》及 4 套可直接运行改写的工程模板，均由 [build_manuals.py](../deploy/build_manuals.py) 同源生成）。
> **核心边界铁律**：「信通千问」严守多用户内网智能体平台底座边界（统一单点登录 `ISC_SSO`、四级组织权限树、每用户独立隔离容器、双模受控出站代理 `egress-proxy`、受控网页操作环境 `browser-gate`、OnlyOffice 在线协同知识库与唯一模型网关），**底座仓库不含任何业务场景代码与测试**。各部门及外部承建团队新增知识母版、复合脚本技能、网页自动化、远程连接器或独立全栈业务系统，一律遵循本手册规定的分级准入机制与六类标准技术契约挂载，零侵入底座源码。

---

## 导读：场景接入测试与准入准备专属账号说明

- **统一访问地址**：员工工作台 `https://dsh.500234.cn` ｜ 运营管理后台 `https://dsh.500234.cn/services/platform/ops`（登录后点击左下角姓名旁的 **「管理后台」** 按钮即可一键直达）
- **统一登录密码**：`Cqep.1234`
- **权限与实操说明**：本次场景接入测试与准入准备负责人的账号均已开通平台管理员（`/ops`）权限，可在工作台「工具箱 → 我的工坊」与「运营管理后台」完整实操配套脚手架包中的 `.zip` 复合脚本技能、MCP 连接器、`.tgz` 全栈业务系统一键部署、容器「运行日志」查看、ISC 四级组织树授权与联网白名单配置（体验完 `dsh-web-equip-ledger-1.0.0.tgz` 等演示包后，请点击「下架」回收容器以保持线上环境整洁）。

| 角色定位 | 负责人 / 姓名 | 登录账号（密码 `Cqep.1234`） | 所属组织与权限等级 | 可实操验证范围 |
|---|---|---|---|---|
| **场景接入测试与准入准备负责人** | **黄正杰** | `huangzhengjie` | 信息通信分公司 · 已开通平台管理员（`/ops`）权限 | 工坊沙箱试运行、`.zip` 脚本技能上传、MCP 连接器接入探活、`/ops` 全栈 `.tgz` 业务系统一键部署、容器运行日志巡检、ISC 组织授权与联网白名单配置 |
| **场景接入测试与准入准备负责人** | **何闯** | `hechuang` | 信息通信分公司 · 已开通平台管理员（`/ops`）权限 | 同上，具备工坊与 `/ops` 运营管理后台完整实操、准入安全审查、组织灰度授权及能力包上下架权限 |
| **跨单位 403 权限隔离验证小号** | **张外**（对照小号） | `waibuce` | 星河供电公司 · 综合管理部（外单位普通账号） | 专用于验证红线 04「跨单位 403 权限隔离」：核验外单位账号看不到信通公司专属业务应用与内部团队知识库，直连 `/ops` 或业务网关均严格返回 `403` |

---

## 一、平台扩展与业务场景准入管理机制

为确保各业务部门与研发团队在底座之上敏捷创新的同时，实现运行隔离、权限受控、数据不越界与管理员全局可观测，平台建立 **「五级能力分级、六步生命周期闭环、十条安全合规红线」** 准入管理制度。

### 1.1 五级扩展能力分级矩阵（L1 ~ L5）

按技术复杂度、运行位置与资源隔离等级，平台扩展能力划分为 **L1 至 L5 五个等级**：

| 分级 | 扩展形态与技术载体 | 开发/维护主体 | 运行沙箱与网络数据边界 | 准入审批与可见性权限 | 典型适用场景 |
|---|---|---|---|---|---|
| **L1** | **知识库与标准母版**<br>（`OnlyOffice + RAG`） | 部门文秘、业务专责、平台管理员 | 存储于平台 PostgreSQL 分块索引库与受控文件卷；经同源 `/onlyoffice/*` + JWT 令牌在线协同；禁止内联执行 `.html` 脚本 | 个人空间即传即用；团队知识库由空间成员共管；全员「模板中心」母版由平台管理员统一审定发布 | 沉淀标准红头公文/合同/汇报 PPT 母版、部门规章制度入库溯源问答、多人实时协同修订 |
| **L2** | **提示词与复合脚本技能**<br>（`Preset + Skill`） | 业务技术骨干、专业室自动化专责、扩展开发组 | 运行于每位员工独享的隔离工作台容器（非特权 `dsh` 用户 + Landlock 文件隔离 + `iptables` 默认禁直连外网），解压至 `~/.dsh/skills/`，单 `.zip` 包 `≤ 8MB` | 「我的工坊」保存后 0 秒本人自用；跨人共享须显式勾选组织范围提交「上架审核」，由平台管理员审批发布 | 公文/合同审校规范、岗位数字员工封装、用 Python 脚本精确核算 Excel 预算表/解析 PDF/输出中文图表与 Word 通报 |
| **L3** | **受控网页自动化**<br>（`Playwright · browser-gate`） | 业务专责（零代码步骤）、自动化工程师（脚本驱动） | 运行于用户容器本地 `127.0.0.1:8931/mcp` 与 `9222(CDP)` 受控 Chromium，强制经 `egress-proxy:3128` 出站；`ISC_SSO` 口令内核层脱敏代填，逐帧红框抓图归档审计，闲置 2 分钟自动回收 | 受平台全局「联网访问控制」策略（默认放行 / 严格白名单）管控；新增封闭内网域名由管理员加白拨测，共享技能须经上架审批 | 暂无开放 API 的老旧内网 Web 系统巡检、免密单点登录查表、跨页公告采集、公开搜索引擎动态汇总 |
| **L4** | **远程工具连接器**<br>（`MCP · Streamable-HTTP`） | 信息化研发人员、系统集成团队 | 运行于 `dsh-web-internal` 独立微服务容器或受控内网业务主机；暴露标准 JSON-RPC 2.0 `POST /mcp`；数据库凭据留存服务端容器，请求头密钥单向加密零回显 | 个人直连受出站白名单约束；共享上架或上传 `.tgz` 制品包须经平台管理员核验连通性、最小权限与授权组织范围 | 让大模型实时安全查询 MySQL/PostgreSQL/达梦业务库、调用 ERP/工单接口、执行专业公式精算 |
| **L5** | **独立全栈业务系统**<br>（`Business App · .tgz / Compose`） | 专业研发团队、场景承建商（一场景一独立仓） | 前端侧栏插件推入内网 `verdaccio`；后端运行于 `dsh-web-internal` 非特权隔离容器 `dsh-app-<服务名>`（独占 `/data` 持久卷），统一经 `/services/platform/apps/<服务名>/*` 同源网关验签转发 | 仅限平台管理员在 `/ops` 上传发布；上架默认全员不可见（`org_ids=[]`），须显式按 ISC 四级组织树勾选授权单位/部门后挂载左侧主导航 | 拥有独立左侧一级菜单、多视图专属业务界面、独立业务数据库表与多角色闭环流转的业务系统（如智能督办、设备借用台账） |

### 1.2 六步标准准入生命周期闭环

任何拟在部门或全公司范围共享上线的扩展能力与业务场景，须严格履行以下六步闭环：

```mermaid
flowchart LR
    S1["① 本地脚手架 / 工坊沙箱开发自测"] --> S2["② 安全红线与青衡 UI 合规自检"]
    S2 --> S3["③ 提交准入申请 / 交付标准能力包"]
    S3 --> S4["④ 管理员安全审查与组织树灰度授权"]
    S4 --> S5["⑤ 线上健康监控、日志巡检与审计留痕"]
    S5 --> S6["⑥ 异常一键封禁 / 下架与容器自动回收"]
```

1. **步骤 ①：本地脚手架 / 工坊沙箱开发自测**
   - L2/L3 技能与数字员工可直接在「工具箱 → 我的工坊」编写并在隔离沙箱点击「在沙箱中试运行」验证；
   - L4/L5 研发团队基于《脚手架包》中的 4 套标准模板独立建仓开发，严禁触碰底座仓库源码。
2. **步骤 ②：安全红线与青衡 UI 合规自检**
   - 开发负责人逐项对照 **1.3 节「十条安全合规红线」** 完成代码与包结构自查，如实填写配套《`01_扩展能力与业务场景准入安全评审表.xlsx`》；
   - 凡涉及前端界面的业务应用插件，必须执行 `node tools/ui-lint.mjs` 静态扫描并确保 **0 错误、0 违规**；后端服务必须配齐免鉴权 `GET /healthz` 探针。
3. **步骤 ③：提交准入申请 / 交付标准能力包**
   - 员工工坊自建能力点击右上角「申请上架」，显式勾选拟共享的 ISC 部门或单位（禁止空范围回退全员公开）；
   - 专业研发团队向平台管理员提交打包完毕的复合 `.zip`（`≤ 8MB`）、全栈 `.tgz`（`≤ 50MB`）或独立场景仓编排说明及签字版《准入安全评审表》。
4. **步骤 ④：平台管理员安全审查与组织树灰度授权**
   - 平台管理员在运营管理台（`/services/platform/ops`）**「应用与能力中心 → 审核与合规巡检」** 点击 **「详情」** 抽屉逐字复核提示词、`SKILL.md`、附属脚本列表、脱敏连接器配置、压缩包安全性与出站域名；
   - 首次上线遵循 **最小灰度原则**：先勾选试点班组或单一部门验证业务闭环与跨组织隔离无误后，再按 ISC 四级组织树扩面授权至目标单位。
5. **步骤 ⑤：线上运行监控、容器日志巡检与审计留痕**
   - 运行期由底座自动轮询 `/healthz` 汇总至管理台顶栏健康状态胶囊；管理员可在「应用与能力中心 → 业务应用」实时查看全栈应用容器状态并点击 **「运行日志」** 抽屉查阅 `/healthz` 探活耗时、内存配额与脱敏标准输出日志，在「联网访问控制」查看「最近受控联网拦截记录」，在「安全审计回放」查阅全量会话提问、工具调用及网页操作逐帧红框截图。
6. **步骤 ⑥：异常一键封禁 / 下架与容器自动回收**
   - 巡检发现员工自建能力存在提示词越界或异常外联时，管理员在「审核与合规巡检」一键点击 **「封禁」** 即时阻断调用；
   - 独立业务应用或扩展包需停用回滚时，管理员点击 **「下架」**，底座自动撤销目录授权、清理制品源记录并停止移除托管容器 `dsh-app-<服务名>`（持久化数据卷 `dsh-app-data-<服务名>` 保留备查）。

### 1.3 平台安全合规十条强制红线（一票否决项）

以下十条红线为扩展能力与业务场景准入的 **刚性一票否决项**，任一条目不满足即退回整改，严禁带病上线：

| 红线编号 | 强制合规红线名称 | 技术核验标准与刚性边界 |
|---|---|---|
| **红线 01** | **底座仓零业务代码污染** | 垂直业务代码、私有表结构、场景专属提示词及业务测试 100% 独立维护于场景仓或扩展包内；严禁修改底座仓源码或直接篡改容器 `node_modules` 构建产物。 |
| **红线 02** | **容器网络默认隔离与双模出站管控** | 用户容器受 `iptables` 默认拒绝直连公网保护；一切网页访问与远程连接器请求必须经平台 `egress-proxy:3128` 出站，严禁私建代理隧道或访问 `169.254.169.254` 等云元数据与敏感管理网段。 |
| **红线 03** | **浏览器同源鉴权与非浏览器写接口 `403` 硬拦截** | 管理接口与业务应用全部 `POST / PUT / PATCH / DELETE` 写接口强制核验真实浏览器登录 Cookie（`source="browser"`）；对容器内 `JUPYTERHUB_API_TOKEN`（`source="instance"`）发起的写请求 100% 返回 `403`，严防脚本横向篡改业务台账。 |
| **红线 04** | **ISC 四级组织树可见性强制校验** | 菜单导航与后端 API 同步执行 ISC 组织子树授权校验；业务应用注册默认无人可见，未授权外单位账号（如 `waibuce`，张外 · 星河供电公司）访问前端面板或直调 `/services/platform/apps/<服务名>/*` 必须 100% 拦截返回 `403`。 |
| **红线 05** | **`X-DSH-*` 可信身份头防伪造** | 平台同源网关在转发前强制剥离外部请求携带的一切 `X-DSH-User`、`X-DSH-Is-Admin`、`X-DSH-Source` 伪造头并注入验签后的真实身份；业务后端严禁采信前端 Query/Body 传入的用户名作为操作人依据。 |
| **红线 06** | **密钥单向掩码与 `DSH_SERVICE_TOKEN` 最小只读权限** | 连接器认证请求头、自动登录凭据保险箱、模型网关密钥一律单向加密存储，浏览器接口、工坊编辑页与审计回放 100% 零明文回显；注入业务容器的 `DSH_SERVICE_TOKEN` 仅限只读调用 `GET /api/idp/directory`。 |
| **红线 07** | **禁止硬编码路径、压缩包穿越与越权卷挂载** | `.zip` 与 `.tgz` 包严禁包含 `../` 或反斜杠 `\` 路径穿越（Zip-Slip）、UNIX 符号链接/硬链接/设备文件或占用保留服务名（`platform/hub/supervision/onlyoffice/verdaccio/egress-proxy/model-gateway`）；托管容器强制非特权运行（`privileged=false`、`no-new-privileges`、`cap_drop`、`512m` 内存与 `pids_limit=256` 限制、禁挂 `docker.sock`）；严禁向员工裸露 `/home/dsh/...` 底层路径。 |
| **红线 08** | **Fail-Loud 严禁静默造假数据兜底** | 外部接口不可达、模型推理超时或文件格式异常时，必须直接返回清晰的中文原因与重试引导，严禁捕获异常后静默返回硬编码假数据误导业务判断。 |
| **红线 09** | **前端青衡设计规范与员工端零开发黑话** | 前端扩展插件必须遵循 `@dsh-web/ui` 青衡设计令牌（90% 中性灰阶 + 8% 国网绿 `#006B5B` + 2% 警示色），通过 `node tools/ui-lint.mjs` 扫描 **0 违规**（零 Emoji、零套娃边框、员工界面零 `MCP / Playwright / System Prompt / slug / 幂等` 等开发黑话）。 |
| **红线 10** | **必配 `/healthz` 健康探针与标准输出日志** | 所有独立 MCP 服务与业务应用后端必须暴露轻量 `GET /healthz` 接口（HTTP `200` 返回 `{"ok": true}`），并将启动与运行异常打印至容器标准输出供管理台实时巡检。 |

---

## 二、技术契约一：复合脚本技能包（`Skill`）接入规范

当纯文本提示词难以保证数值精度或排版一致性（例如**跨表核算 Excel 预算明细、提取长篇 PDF 跨页报表、绘制中文统计图表、按标准公文模板生成 `.docx` / `.pptx`**）时，可将 **指令文档 + Python/Node/Shell 脚本 + Office 母版资源** 封装为标准 `.zip` 复合技能包。

### 2.1 标准 `.zip` 目录结构与元数据字段表

```text
budget-table-checker.zip          # 标准 .zip 压缩包（支持个人工坊与管理后台直接拖拽上传，≤ 8MB）
├── SKILL.md                      # 【必填】技能主指令文件（含 YAML Frontmatter 与脚本调用步骤）
├── scripts/                      # 【可选】可执行脚本目录（平台同步时自动赋予 chmod 755 执行权限）
│   ├── check_table.py            # Python 数据核查 / 图表绘制 / Office 文档生成脚本
│   └── export_helper.sh          # Shell 辅助批处理脚本
└── resources/                    # 【可选】随包静态资源目录（严禁包含符号链接或 .. 路径）
    ├── 核查通报参考母版.docx     # 标准 Word / PPT / Excel 母版文件
    └── 科目映射字典.json         # 业务科目编码字典或规则表
```

| 字段 / 路径 | 是否必填 | 格式约束与安全校验规则 | 说明 |
|---|---|---|---|
| `SKILL.md` (`name`) | 必填 | `^[a-z0-9][a-z0-9-]{1,48}$` | 技能英文短标识（如 `budget-table-checker`），不含大写与特殊字符 |
| `SKILL.md` (`description`) | 必填 | 中文精炼说明（建议 `≤ 120` 字） | 告知模型何时触发该技能，并展示于能力广场卡片摘要 |
| `scripts/*` | 可选 | UTF-8 脚本文件（`.py` / `.mjs` / `.sh`） | 下发至容器 `~/.dsh/skills/<技能ID>/scripts/` 后自动赋 `0755` 权限 |
| `resources/*` | 可选 | `.docx` / `.xlsx` / `.pptx` / `.json` / `.csv` | 随包只读参考模板或配置字典，总解压体积受限于单包 `8MB` 配额 |

### 2.2 用户隔离容器预装运行环境（开箱即 `import`）

脚本在每位员工独享的隔离工作台容器（Debian Bookworm + Python 3 + Node 22，非特权 `dsh` 账号）中运行，已预装以下常用库，无需联网安装：

- **表格核算与数据分析**：`pandas`、`openpyxl`、`XlsxWriter`、`tabulate`
- **公文与演示课件生成**：`python-docx`、`python-pptx`、`reportlab`、`markdown`、`pyyaml`
- **PDF 与文档结构解析**：`pdfplumber`、`pypdf`、`beautifulsoup4`、`lxml`
- **中文统计绘图与图像**：`matplotlib`（已内置 `Noto Sans CJK SC` 思源黑体，中文坐标轴与图例零乱码）、`Pillow`
- **系统命令行工具**：`python3`、`node`（v22）、`curl`、`jq`、`qpdf`、`pdftoppm`、`pdftotext`、`zip/unzip`

### 2.3 `SKILL.md` 与包内脚本协同可复用模板

- **官方目录技能同步位置**：`~/.dsh/skills/<技能标识>/`
- **员工工坊自建技能位置**：`~/.dsh/skills/custom-<技能标识>/`
- **最佳实践**：在 `SKILL.md` 中使用 `find ~/.dsh/skills -path "*/scripts/<脚本名>" | head -n 1` 动态定位脚本，彻底解耦个人自测与正式上架后的目录前缀差异，且**严禁在面向用户的文字回复中打印底层容器绝对路径**（统一表述为已保存至「资料库 → 我的空间」）。

```markdown
---
name: budget-table-checker
description: 自动核对 Excel 费用预算明细表的科目汇总、超支异常项并生成核查通报 Word 文档
---

# 部门费用预算明细表自动核查技能

当用户上传 `.xlsx` 费用或预算明细表并要求核对数据、排查异常或输出通报文档时，严格执行以下步骤：

1. **调用内置核查脚本精确计算**：
   ```bash
   SKILL_SCRIPT=$(find ~/.dsh/skills -path "*/scripts/check_table.py" | head -n 1)
   python3 "$SKILL_SCRIPT" --input "<用户上传的Excel文件名>" --output "./预算核查结果通报.docx"
   ```
2. **严守精确数字**：严格依据脚本标准输出返回的 JSON 统计结果撰写结论，严禁口算猜测。
3. **合规交付成稿**：告知用户核查通报 `.docx` 已生成并自动归入「资料库 → 我的空间」，可直接点击使用 OnlyOffice 在线审阅修订（严禁向用户输出服务器底层目录路径）。
```

### 2.4 在线沙箱试运行与零命令行上传发布

1. **工坊在线编写与沙箱试运行**：「工具箱 → 我的工坊 → + 新建技能」内置代码工作台，点击「+ 添加 Python 脚本」即可在线编辑代码，点击 **「在沙箱中试运行」** 即时在隔离临时目录执行并返回脱敏后的标准输出与耗时；
2. **后台一键发布全员技能**：管理员进入「管理后台 → 应用与能力中心 → + 新建技能」，直接拖入 `.zip` 复合技能包并勾选授权组织范围，0 秒热下发至授权员工容器。

---

## 三、技术契约二：受控网页自动化（`Playwright · browser-gate`）接入规范

针对暂无 API 的老旧内网 Web 系统巡检、跨系统单点登录查表或外部公开政策采编，底座在每个用户容器内预置了 **受控无头浏览器安全门面（`browser-gate`）**。

### 3.1 双端口受控架构与三大内建安全保障

```text
数字员工 / 复合技能脚本
   │
   ├── 端口 1：MCP 工具门面 ──► http://127.0.0.1:8931/mcp  (联网校验 + ISC_SSO 免密代填 + 红框抓图推送与审计)
   │
   └── 端口 2：CDP 调试端口 ──► http://127.0.0.1:9222      (供复杂 Playwright 脚本 connectOverCDP 操控同一实例)
                                      │
                                      ▼
                     受控无头 Chromium (--proxy-server=http://egress-proxy:3128)
```

1. **双模出站代理实时管控（`egress-proxy:3128`）**：支持管理员在后台 **0 秒免重启容器** 切换「默认放行模式」与「严格白名单模式」（登记根域如 `oa.cqxt.sgcc.local` 或 `baidu.com` 自动放行子域及受控页面关联 CSS/JS/字体静态资源）；
2. **统一认证口令保险箱内核级免明文代填**：员工在「设置 → 自动登录凭据」加密预存一次统一认证密码后，当受控浏览器重定向至唯一官方 `ISC_SSO` 登录源时，由 `browser-gate` 在 CDP 内核层直接代填提交——**口令全程不进大模型上下文、不落日志、截图保持圆点掩码，且底层阻断一切尝试读取密码框 DOM 值的脚本**；
3. **右侧实时红框实况与静态合规审计**：每步点击、输入、跳转自动绘制红色高亮操作框，实时同步至对话右侧「网页操作」只读面板并持久化归档至管理后台「安全审计回放」；闲置满 2 分钟自动关闭 Chromium 释放容器内存。

### 3.2 零代码编排与确定性脚本模板选型

- **方案 A（零代码步骤 `SKILL.md` · 覆盖 90% 门户检索与常规查表）**：编写写明目标 URL、菜单点击顺序与摘录字段格式的 `SKILL.md`，绑定至开启了「默认开启网页操作能力」的数字员工即可直接对话执行。
- **方案 B（确定性脚本驱动 · 适合固定流程多页批量采集）**：在复合 Skill 的 `scripts/` 中放置调用本地 `8931/mcp`（推荐，完整保留 SSO 代填与红框审计）或 `9222` CDP 端口的脚本：

```javascript
// scripts/batch_cdp.mjs —— 复用容器预装 playwright-core 连接本地 9222 受控浏览器
import { createRequire } from 'node:module';
const require = createRequire('/usr/local/lib/node_modules/@playwright/mcp/package.json');
const { chromium } = require('playwright-core');

const browser = await chromium.connectOverCDP('http://127.0.0.1:9222');
const context = browser.contexts()[0] || (await browser.newContext());
const page = await context.newPage();

await page.goto(process.argv[2] || 'https://www.baidu.com', { waitUntil: 'domcontentloaded' });
console.log(JSON.stringify({ ok: true, title: await page.title(), url: page.url() }, null, 2));
await page.close();
await browser.close();
```

---

## 四、技术契约三：远程工具连接器（`MCP · Streamable-HTTP`）接入规范

当需要让数字员工实时查询业务数据库（数据库账密严禁下发个人容器）或调用现有微服务接口时，封装为标准 `streamable-http` MCP 服务接入。

### 4.1 协议方法与上架包 `package.json` 字段契约

服务端暴露 `GET /healthz` 健康探针与 `POST /mcp` JSON-RPC 2.0 端点，实现以下 4 个标准方法：

| JSON-RPC `method` | 用途说明 | 返回结构要求 |
|---|---|---|
| `initialize` | 协议握手与能力协商 | 返回 `protocolVersion: "2024-11-05"`、`capabilities: {"tools": {}}` 与 `serverInfo` |
| `notifications/initialized` | 客户端握手确认通知 | 返回 HTTP `200`（`{"jsonrpc": "2.0", "result": {}}`） |
| `tools/list` | 枚举可用工具及 JSON Schema 入参定义 | 返回 `result.tools` 数组（含 `name`、`description`、`inputSchema`） |
| `tools/call` | 执行指定工具函数并返回文本结果 | 返回 `result: {"content": [{"type": "text", "text": "..."}], "isError": false}` |

### 4.2 60 行 Python FastAPI 标准连接器模板

```python
from fastapi import FastAPI, Header, HTTPException, Request

app = FastAPI()

TOOLS = [
    {
        "name": "query_device_ledger",
        "description": "按设备名称或资产编号查询机房设备维保台账状态",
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
    return {"ok": True}

@app.post("/mcp")
async def mcp_endpoint(request: Request, authorization: str = Header(default="")):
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
            kw = (params.get("arguments") or {}).get("keyword", "").strip()
            if not kw:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"content": [{"type": "text", "text": "请提供设备名称或编号关键词"}], "isError": True},
                }
            rows = [{"asset_no": "EQ-2026-008", "name": f"{kw}精密空调", "status": "在运正常"}]
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": str(rows)}], "isError": False},
            }
    raise HTTPException(status_code=400, detail=f"不支持的方法: {method}")
```

### 4.3 三种接入与发布路径

1. **工坊免打包直连**：在「工具箱 → 我的工坊 → + 接入连接器」填写服务 URL 与认证请求头（单向掩码存储，前端不回显），点击 **「测试连接」** 验证握手与工具列表后保存，也可点击「申请上架」报批共享；
2. **外部已部署服务打 `.tgz` 上架**：使用配套脚手架包 `示例3/pack_mcp_tgz.py` 生成声明 `dsh.kind="mcp"` 的 `.tgz`，在管理后台上传并勾选授权组织；
3. **带 `package/service/` 自托管容器 `.tgz` 一键上架**：在 `.tgz` 内附带 `package/service/app.py`，上传管理后台后由 `guardian` 自动构建拉起独立 MCP 容器并注册连接路由。

---

## 五、技术契约四：岗位数字员工（`Preset`）封装规范

官方数字员工与员工工坊自建数字员工底层采用同构 `PresetDefinition` 声明契约，将角色准则、引导词、技能、连接器与网页操作能力组装为开箱即用的岗位专员。

### 5.1 `PresetDefinition` 核心配置字段表

| 字段名 | 类型 | 约束与视觉呈现规范 |
|---|---|---|
| `presetId` | `string` | 唯一英文短横线标识（如 `doc-writer`） |
| `title` | `string` | 岗位数字员工中文名称（如 `公文拟稿专员`），展示于首屏九宫格与每轮回复说话抬头 |
| `avatarChar` | `string` | 单字岗位标识（如 `文`、`数`、`审`）；在首屏渲染标准头像，在每轮回复正上方 `dsh-turn-speaker` 严格按正交尺寸渲染为 `24×24px`（圆角 `6px`） |
| `roleTitle` | `string` | 精炼职责副标题（如 `综合行政 · 标准公文拟稿`），展示于回复抬头名称右侧，禁止堆砌底层技术栈词汇 |
| `starterPrompts` | `string[3]` | 3 条典型任务开场引导词，选中该数字员工时动态呈现在输入框下方，支持一键填入 |
| `skills` / `mcps` | `string[]` | 默认挂载的技能与连接器标识列表 |
| `playwright` | `boolean` | 是否默认开启受控网页自动操作能力 |
| `systemPrompt` | `string` | 岗位职责说明（员工界面统一称「岗位职责说明」）：须遵守「日常对话直接响应、禁无故预扫工作空间目录、严禁裸露 `/home/dsh/...` 路径」契约 |

---

## 六、技术契约五：独立业务场景全栈接入规范（单 `.tgz` 一体包 vs `compose.yml` 叠加）

当需要建设像「智能督办」或「设备借用台账」一样拥有 **左侧主导航独立一级入口、多视图专属业务界面、独立业务数据库表与后端服务** 的完整业务场景系统时，底座提供 **单 `.tgz` 前后端全栈一体包** 与 **大型多容器 `compose.yml` 编排叠加** 两种标准挂载机制。

### 6.1 两种全栈接入机制选型边界对比表

| 对比维度 | 模式 A：单 `.tgz` 前后端全栈一体包（中小业务系统首选） | 模式 B：多容器 `compose.yml` 叠加 + 前端 `.tgz`（超大型复杂系统） |
|---|---|---|
| **适用场景边界** | 单后端服务 + 嵌入式持久化库（SQLite `/data`）或直连企业既有数据库的中小型业务系统（如设备借用、值班排班、资产盘点、专项台账） | 自带独立 PostgreSQL / Redis 多容器集群、异步后台工作队列或定制重型系统依赖的大型核心业务系统（如 `dsh-supervision` 智能督办） |
| **交付物形态** | **仅 1 个 `.tgz` 文件**（`≤ 50MB`，同时封装前端侧栏插件与 `package/service/` 后端源码） | 独立 Git 仓库（含 `compose.yml` + 后端镜像工程 + 纯前端侧栏插件 `.tgz`） |
| **部署上线操作** | **零 SSH、零命令行**：平台管理员直接在 `/ops` 网页点击「上传能力包 (.tgz)」一键自动构建并拉起后端容器 | 运维通过 `docker compose -f ../dsh-web-intranet/deploy/docker-compose.yml -f compose.yml up -d` 启动服务，再在 `/ops` 登记后端路由并上传前端 `.tgz` |
| **持久化与升级** | 自动挂载独立命名卷 `dsh-app-data-<服务名>:/data`；上传 `1.0.1.tgz` 热升级容器时 `/data` 业务数据完整保留 | 由场景仓自身 `compose.yml` 定义独立数据库卷与 Alembic 迁移脚本 |
| **同源网关与鉴权** | 自动挂载免重启同源网关 `/services/platform/apps/<服务名>/*`，网关层统一完成登录验签、非浏览器写请求 `403` 拦截、组织子树 ACL 拦截与 `X-DSH-*` 实名头注入 | 可选走 `/services/platform/apps/<服务名>/*` 免重启网关，或经 `/ops` 服务注册表派生 `/services/<服务名>/*` 同源代理并共享签名验证 |
| **下架与容器回收** | 在 `/ops` 点击「下架」即时自动停止清理 `dsh-app-<服务名>` 容器与目录路由 | 在 `/ops` 下架前端包并吊销服务路由，通过 `docker compose` 停止场景容器组 |

### 6.2 单 `.tgz` 全栈一体包标准目录结构与 `package.json` 规范

```text
package/
├── package.json                  # 声明 dsh.kind="plugin", dsh.appKind="business-app", dsh.backend
├── cordis.patch.yml              # 宿主插件补丁声明（挂载 ./host.js）
├── host.js                       # 宿主侧入口（严禁直读 process.env.JUPYTERHUB_API_TOKEN）
├── lib/client.js                 # 前端界面产物（遵循青衡设计令牌，通过 ui-lint.mjs 扫描）
└── service/                      # 【独立业务后端目录 —— 随包上传自动构建并启动隔离容器】
    ├── app.py                    # FastAPI 后端（免写 Dockerfile 时基于本地基础镜像 0.3s 离线极速构建）
    └── Dockerfile                # 【可选】如需 Go / Java / 额外依赖可自备 Dockerfile（禁特权指令）
```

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
  "description": "巡检仪器与办公设备借用登记台账",
  "dsh": {
    "kind": "plugin",
    "appKind": "business-app",
    "title": "设备借用",
    "backend": {
      "serviceName": "equip-ledger",
      "port": 8000
    },
    "bundle": { "patch": "./cordis.patch.yml" },
    "client": {
      "platform": "web",
      "inject": [
        "@deepseek-ai/dsh-client-locale",
        "@deepseek-ai/dsh-client-ui-layout",
        "@deepseek-ai/dsh-client-ui-sidebar",
        "@deepseek-ai/dsh-client-ui-workspace",
        "@deepseek-ai/dsh-client-ui-primitives"
      ]
    }
  }
}
```

> **安全保留名约束**：`dsh.backend.serviceName` 严禁占用平台核心服务名（`platform`、`hub`、`supervision`、`onlyoffice`、`verdaccio`、`egress-proxy`、`model-gateway`、`postgres`、`guardian`），否则上传时将被 `400/403` 直接阻断。

### 6.3 同源网关请求头契约与托管容器环境变量表

管理员上传全栈 `.tgz` 后，前端统一使用同源相对路径 `/services/platform/apps/<serviceName>/api/...`（`credentials: 'same-origin'`）请求自身后端。平台网关与 `guardian` 自动提供以下标准运行契约：

| 注入类型 | 名称 | 值与安全语义说明 |
|---|---|---|
| **网关转发请求头** | `X-DSH-User` | 经平台验签后的当前登录员工实名账号（如 `huangzhengjie` 或 `liyou`）；外部伪造同名头在网关层被 100% 剥离覆盖 |
| **网关转发请求头** | `X-DSH-Source` | 请求来源（`browser` 或 `instance`）；非 `browser` 来源的 `POST/PUT/PATCH/DELETE` 写请求已在网关层被直接 `403` 拦截 |
| **网关转发请求头** | `X-DSH-Is-Admin` | 当前用户是否具备 `platform-admin` 管理员角色（`"1"` 或 `"0"`） |
| **容器环境变量** | `DSH_APP_DATA_DIR` | 固定为 `/data`，自动挂载独立持久化卷 `dsh-app-data-<serviceName>` |
| **容器环境变量** | `DSH_PLATFORM_URL` | 平台内网服务地址 `http://platform:8000` |
| **容器环境变量** | `DSH_SERVICE_TOKEN` | 自动签发的专用只读服务令牌，供后端调用 `GET http://platform:8000/api/idp/directory` 读取 ISC 四级组织树与实名人员名录 |
| **容器环境变量** | `DSH_LLM_BASE_URL` / `DSH_LLM_API_KEY` | 唯一模型网关内网地址 `http://model-gateway:4000/v1` 及应用专用虚拟密钥（统一调用逻辑模型 `dsh-default`） |

---

## 七、技术契约六：资料库、标准母版与 OnlyOffice 在线协同联动规范

各类数字员工、复合脚本技能与独立业务系统均可直接复用底座的资料库与在线协同能力：

1. **内置 `platform` 连接器知识与母版接口**：
   - `library_search`：在当前登录员工有权访问的「我的空间」与所属部门「团队知识库」中执行分块全文检索并返回精确段落出处；
   - `library_list_templates` / `library_read_document`：读取「模板中心」全员标准母版及授权文档正文，支撑按标准版式拟稿。
2. **对话产出文档自动静默入库与 OnlyOffice 多人协同**：
   - 数字员工或技能脚本在工作空间生成的 `.docx`、`.xlsx`、`.pptx` 文件，由容器后台同步服务自动归入该员工的 **「资料库 → 我的空间（AI 对话产出）」**；
   - 员工在「我的空间」或「团队知识库」点击任意 Office 文档，无需下载即可在页内唤起开源 **OnlyOffice** 原版多人实时协同编辑、添加批注，关闭后经 JWT 回调自动落盘新版本并刷新全文索引。

---

## 八、配套工程脚手架包与《准入安全评审表》说明

同目录生成的 **`docs/信通千问底座扩展开发手册与脚手架包.zip`** 已打包配齐制度表单与 4 套开箱即改工程模板：

1. **`00_先看我_DSH平台场景接入手册.docx`**：图文完整版准入制度与技术规范手册（内嵌最新实机运行与管理台截图）；
2. **`01_扩展能力与业务场景准入安全评审表.xlsx`**：含《准入申请基本信息与审批签字单》与《十条强制红线与技术准入逐项评审表》双工作表（内置下拉选项与合规通过率统计公式，供开发团队上线前逐项勾选自检、平台管理员逐项审查签字留档）；
3. **`示例1_带Python脚本与模板的复合Skill包/`**：含可直接上传试跑的成品包 `budget-table-checker.zip` 及 `SKILL.md`、`scripts/check_table.py`、`resources/` 完整源码；
4. **`示例2_Playwright网页自动操作扩展模板/`**：含零代码网页巡检模板与调用本地 `8931/mcp`、`9222/CDP` 的确定性采集包 `portal-inspector.zip`；
5. **`示例3_标准MCP工具连接器服务端模板/`**：含 FastAPI `server.py` 与免安装 `npm` 纯 Python 一键打包脚本 `pack_mcp_tgz.py`；
6. **`示例4_全栈独立业务系统一键tgz包/`**：含可直接上传管理后台一键拉起前后端体验的成品包 `dsh-web-equip-ledger-1.0.0.tgz`（「设备借用」台账系统）、完整前后端源码及纯 Python 打包器 `pack_fullstack_app.py`。
