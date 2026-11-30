# 平台目标态（platform）

> 底座唯一权威行为规格。2026-11-25 经 `grilling` + `domain-modeling` 对齐升级至 2.0 目标契约（见 [GLOSSARY.md](../../GLOSSARY.md) 与 [ADR 0003](../adr/0003-digital-employees-library-and-egress-guard.md)）。垂直业务场景（如 `dsh-supervision`）由各自独立仓库维护，本仓严守底座边界。

## 定位

内网自持的企业级多用户智能体与数字员工平台「信通千问」：内网员工持统一权限（ISC）实名账号单点登录，获得隔离的个人工作台，围绕 **「对话（数字员工坐镇 + 技能/MCP 自由组合）、资料库（个人与团队协同知识库 + 公文/PPT 母版沉淀）、工具箱（能力广场 + 个人自建工坊）、已授权业务应用」** 四大一级工作面开展日常办公；平台底座统一收口组织级授权、唯一模型池网关、三合一内网软件与依赖源中心、容器网络出口白名单、受控无头浏览器逐帧留痕与静态合规审计。

## 核心行为契约

### 1. 身份、组织权限与四大一级工作面

- **账号与组织权威（ISC_SSO）**：支持国网标准 SOAP WebServices（`POST /api/idp/isc/soap`）与 JSON（`POST /api/idp/sync`）同步四级组织树（省公司 → 直属单位/市公司 → 部门/中心 → 班组）与多组织兼职人员，对外向已注册业务应用暴露只读名录契约 `GET /api/idp/directory`；账号停用或标删立即吊销会话并停止运行中实例。支持多标签并发 OAuth `state` 池、换号自动清理跨端会话 Cookie 与中文友好拦截页。
- **平台使用准入控制（Platform Access Policy）**：
  - 在 `/ops`「组织与成员 → 平台准入范围」支持双模准入（持久化于 `platform_config.platform_access_policy`，经 `GET/PUT /api/admin/access-policy` 管理）：① **`scoped`（按授权范围准入）**——按勾选的 ISC 组织子树 `org_ids`（勾选父单位自动覆盖全部下属处室与班组）叠加跨单位特批个人白名单 `usernames` 双维准入；② **`all`（全员开放）**——仅排除已停用账号；**平台管理员（`platform-admin`）始终自动保底放行**，严防误操作锁死后台。线上试用环境默认配置为开放「信息通信分公司 (`o1`)」全员 + 特批测试小号 `waibuce`；
  - **双层拦截与零实例唤醒边界**：未纳入准入范围的 ISC 账号通过统一认证后，在 Hub（`IscAuthenticator` 登录及 `refresh_user`）与平台（`identify` / `/api/idp/user_groups/{u}` 返回 `platform_allowed` 与 `deny_reason`）双层硬拦截并返回 `403` 中文友好受限页（「当前账号暂未开通平台使用权限，请联系管理员开通」，附切换账号重新登录入口），**绝不创建或唤醒个人实例容器**；管理员缩窄准入范围保存时记录 `access_policy_update` 审计，并自动停止被移出人员的运行中容器、吊销其会话。
- **员工端四大一级导航布局**：
  1. **对话（新建对话 + 按数字员工分组的历史会话列表）**：侧栏左上角与对话欢迎页彻底清空上游小鲸鱼图形徽标（接管 `sidebar.brand.mark` 与 `conversation.hero.brand.mark` 为空节点并统一页签图标），仅展示干净的「信通千问」字标；上方保留唯一 **`+ 新会话`** 入口，未发出首条消息的空白草稿会话（`blank=true`）不在左侧历史会话列表中重复露出，发出首条消息后自动归入对应「数字员工」折叠分组（支持切回按时间排序，分组头配 `+` 快捷开启该员工新对话）；左侧会话栏操作支持重命名、归档与 **「删除会话」**（带二次确认，删除当前激活会话后自动切回新建会话页）；
  2. **资料库**：独立整页双栏文档与知识协作空间（彻底取代原窄栏简易文件切页）；
  3. **工具箱**：唯一的能力获取与个人组装工坊（含「能力广场」与「我的工坊」）；
  4. **业务应用（启动静态履约 + 运行期免重启热挂载）**：重型 GUI 业务应用（`category="app"`，如「督办」「设备借用」）不再混入工具箱，由管理员在 `/ops` 按 ISC 单位/部门子树或指定人员授权。除实例启动期由 `fulfill-plugins.sh` 自动履约外，前端工作台通过定时轮询与窗口焦点（`focus` / `visibilitychange`）事件同步本人已授权的托管业务应用，**对新上架授权或刚下架/撤权的全栈业务应用动态挂载或即时移除左侧主导航入口与页内同源视图，无需员工手动点击「重启工作台」即可生效**。
- **精简个人「设置」弹窗与管理员快捷入口**：由 `dsh-web-nav` 接管，包含 **「账户」**（`/api/whoami` 返回 `employ_no`；展示 ISC 实名档案并明确展示 **「员工工号」**［未登记时显示 `未配置`］，当 `position` 已包含 `duty` 后缀时自动去重［如显示 `数字平台架构中心专责` 而非 `数字平台架构中心专责 · 专责`］，提供重启实例二次确认与退出登录）、**「自动登录凭据」**（双层业务登录代填保险箱：除默认 **「统一认证（ISC_SSO）凭据」** `GET/PUT/DELETE /api/me/vault` 外，新增支持员工按需登记多套 **「具体业务系统登录凭据」** `GET/POST/PUT/DELETE /api/me/vault/systems`［含系统名称、登录页地址/域名、登录账号与口令］；全量采用 `AES-256-GCM` 加密存储、前端零明文回显、支持更新与二次确认删除，供网页自动操作单点或独立登录内网具体业务系统使用；`mock-isc` 配套提供 `/biz-demo/sso` 统一认证跳转业务演示页与 `/biz-demo/login` 独立登录业务演示页供本地与端到端验证）与 **「偏好设置」**（6 项精选外观与交互偏好）；平台管理员在左侧栏底部头像条旁额外享有直达 `/services/platform/ops` 的 **「管理后台」** 快捷按钮。会话内「轨迹」页签面向全员保留并按青衡设计系统统一排版。

### 2. 数字员工（DSH Preset）与零负担对话交互契约

- **同构 Preset 机制（`@deepseek-ai/dsh-agent-preset-registry`）**：
  - 官方发布的数字员工与员工在「我的工坊」组装的数字员工，底层统一为声明式 `PresetDefinition`（封装岗位职责说明、开场引导词、绑定的技能、绑定的扩展工具连接器及是否启用网页自动操作）；`presets.mjs` 对 `standard`（通用助手）及全部数字员工统一收口内置 `tool-web` 为 `{ fetch: true, search: false }`，彻底消除未配置 `web_search` 报错，同时将 `standard` 英文编码提示词全面收敛为中文日常办公助手指令并剥离上游面向框架开发者的 `dsh-doc` 技能目录。
  - **内置标杆通用办公数字员工（8 名开箱即用）**：底座默认启用 8 名通用办公专家（各自具备不重复的单字岗位头像，去除技术栈标签）——**「公文拟稿专员」**、**「汇报 PPT 专家」**、**「资料库问答顾问」**、**「数据分析与图表专家」**、**「会议纪要与周报秘书」**、**「制度与合同审校顾问」**、**「技术方案与架构专员」** 与 **「内网门户采编专员」**。
- **三幕空间定场、样式一专员抬头与顶部引用条带交互**：
  1. **新建对话 · 开场点将与引导词态**：主画布按北京时间展示问候语与无框输入框，下方以 `3×3` 无框网格陈列「通用助手」与已启用数字员工（最多 9 席），并随当前选中身份动态展示 **3 条可一键填入的典型任务引导词（Starter Prompts）**，消除空白页冷启动负担；
  2. **发出首条消息 · 轻量顶栏定格与每轮回复正上方专员抬头（样式一）**：
     - **每轮回复头部说话人节点（`dsh-turn-speaker`）**：每轮 AI 回复正上方（Turn 起始头部，排在思考过程与正文之前）展示 `24×24px` 紧凑专员头像（`@dsh-web/ui` 的 `Avatar` 组件满足 `kind` 与 `size` 正交契约：同时传入 `kind="employee"` 与 `size="sm"` 时严格渲染为 `24×24px`、圆角 `6px`、字号 `12px`，严禁被默认 `40×40px` 色块覆盖）+ 专员名称及精炼浅灰职责副标题，营造与专员面对面交谈的自然对话感；彻底移除回复末尾 `conversation.chat.turnTail` 的重复徽标（`ReplyBadge`）；
     - **会话顶栏极轻量只读标注**：会话顶栏（`conversation.session.header.actions`）移除带框按钮与点击弹窗，改为与上游原生 `AgentPresetLabel` 一致的 `22px` 无框浅灰只读标注，窄屏（`@container (max-width: 540px)`）自动隐藏让位；
     - **上游原生交互零干预**：上游原生的左右列宽拖拽热区（`.widthHandle`）与会话顶部「对话 | 轨迹」切换栏保持原生行为完全不干预；
  3. **输入框顶部显著引用条带、`@` 资料库检索与内嵌底栏**：
     - **顶部引用条带与草稿模板自动替换**：当前会话已选的资料库文档/模板引用胶囊与技能胶囊上移至**输入框正上方的显著浅底条带**（按 `sessionKey` 独立隔离）；从模板中心点击「用它起草」进入未发消息的草稿会话时，自动替换未发草稿中的旧模板引用而不重复叠加；
     - **`@` 快捷检索资料库**：在对话框输入 `@` 即刻触发资料库文档检索选择浮层，点选文档后直接挂载至输入框顶部引用条带；
     - **去术语化内嵌底栏**：输入框底部左起依次为 **`＋`**、`│` 分隔符、直观轻按钮 **`资料库` · `网页操作`（一键开关） · `技能与工具 ▾`**（合并技能与扩展工具连接器菜单），最右为 **`发送`** 按钮。
- **静默工作区规范与底层路径/无桌面提示隔离契约**：
  - 容器内固定单一默认工作空间 `/home/dsh/工作空间`，保留 `YYYY-MM/<中文项目名>/`、`知识收件箱/` 与 `README.md` 目录结构（存量实例未手动改动的旧版默认 `AGENTS.md` 在启动期自动平滑升级替换；`dsh-web-workspace.mjs` 彻底移除早已退役无调用方的 `/files`、`/file`、`/mkdir`、`/upload` 路由，仅保留扁平会话初始化与 `POST /api/dsh-web-workspace/delete-session`）；
  - **日常对话秒回、受阻信源透明说明、禁擅改 `README.md` 与禁自写登录脚本**：面对日常问答、单次拟稿或寒暄测试消息，直接响应业务问题，**严禁无故预先读取 `README.md` 或扫描 `示例项目` 目录**；除非用户明确要求维护项目总表，生成办公文档时**严禁擅自修改工作区 `README.md`**，**严禁智能体自行编写爬虫或登录脚本存入用户空间**；遇到目标站点访问受阻、超时或人机验证时如实告知用户受阻，**若需切换其他权威信源检索，必须先向用户说明受阻原因并在回复中明确标注实际来源网址**；
  - **底层路径与上游无桌面英文警告清零**：严禁在对话回复、工坊脚本沙箱试运行输出或资料库界面中向用户暴露 `/home/dsh/...` 路径及 `Browser MCP`、`Bash` 等底层工具英文名；彻底清理生成文件卡片下方的上游容器无桌面英文提示（`This host has no desktop available...`，替换为自然中文下载/查看提示或隐藏），面向用户统一表述为 **「资料库 → 我的空间」**。

### 3. 工具箱（能力广场 + 工作台插件 + 智能生成工坊 + 扩展工具连接器与内网软件源）

- **能力广场（按 ISC 组织权限可见 + 工作台插件分层启停 + 内网软件源只读目录）**：
  - 统一通过分段控件管理四类组织级能力与一类全员研发底座资源：**`数字员工` | `技能` | `扩展工具连接器` | `工作台插件` | `内网软件源`**（内置预装 **8 名数字员工、12 项通用办公技能、2 套内置连接器共 10 项工具、16 款精选离线工作台增强与办公插件** 及内置基础 Python 轮子与 `@dsh-web/ui` 前端组件包，登录即用）；前四类采用三列无框网格展示，右侧开关乐观更新（切换 `工作台插件` 开关后由 `fulfill-plugins.sh` / 实例重载幂等增删 `web` profile 依赖，顶部温和提示一键「重启工作台立即生效」），点击条目滑出详情抽屉查阅完整职责说明，官方数字员工支持一键 **「复制为我的数字员工」** 克隆至个人工坊微调；**`内网软件源`** 视图内含 **`Python (pip)` | `Node (npm)` | `驱动与工具包`** 三个子切换（分别对接只读接口 `GET /api/pypi/packages`、`GET /api/mirrors/npm`、`GET /api/mirrors/artifacts`），向全体员工只读展示本机 `pip`/`npm` 一键配置命令、智能体免配置直连说明，以及已收录离线包/工具搜索列表与一键复制安装或下载命令（不含 `dsh.kind` 的普通 npm 包天然不混入能力广场能力卡片，专供 `npm/pnpm` 安装）。
  - **16 款离线精选「工作台插件」（`category="plugin"`，与左侧一级栏 `category="app"` 业务应用严格分离）及 Office 统一分工契约**：
    1. **Office 一条链路贯通（绝不各用各的）**：全平台人工阅读、排版微调、划词批注与多人实时协同 **唯一归口至「资料库」的 OnlyOffice（`.docx/.xlsx/.pptx`）与 Tiptap（`.md`）**，严禁引入第二套网页 Office 预览器；对话侧插件（`dsh-office-tools`、`dsh-excel-chat`、`gongwen-skill`）专注担任 **AI 底层结构化生成、Excel 公式体检修复与 GB/T 9704 公文版式/红字修订引擎**，产出的标准文件经 `dsh-web-library` 自动同步入「资料库 → 我的空间」交由同一套 OnlyOffice 在线编辑；同时当员工在对话框 `@资料库` 引用 `.docx/.xlsx/.pptx/.drawio` 文档时，宿主自动在会话工作区 `资料库引用/` 落盘工作副本供上述工具直接读写，`.drawio` 流程图则由右侧栏 `dsh-drawai` 可编辑画布补位并同步归集至「我的空间」。
    2. **6 项高频无感「默认开启」（`default_enabled=True`，全员开箱即用，仍支持员工手动关闭）**：`@deepseek-ai/dsh-experimental-session-titles-bundle`（随对话主旨动态刷新标题）、`@deepseek-ai/dsh-experimental-session-search`（跨历史会话检索）、`dsh-genui`（对话内联交互图表/看板/表单/计算器）、`dsh-message-rewind`（历史消息编辑与回滚）、`@showin2333/dsh-plugin-share-image`（对话勾选导出 PNG 分享长图）、`dsh-office-tools`（工作区 Word/Excel/PPT 原生读写工具集）。
    3. **10 项垂直场景「按需可选开启」（`default_enabled=False`，在工具箱按需开关）**：`gongwen-skill`（GB/T 9704 国标 24 类公文格式检查修复与红字修订留痕，入库剥离被停用的原生设置子页引用）、`dsh-excel-chat`（对话式 Excel 建表清洗与公式自动体检修复）、`dsh-drawai`（右侧栏 `.drawio` 可编辑流程图/架构图画布）、`@tt-a1i/archify-dsh`（交互式流程/时序/生命周期图技能）、`dsh-deepread`（长篇制度/报告精读与 XMind/Mermaid 思维导图导出）、`dsh-notify-me`（后台完成浏览器闪烁与系统通知提醒）、`dsh-agent-compare`（2～4 套方案/公文初稿并排盲选比选）、`meow-memory`（跨会话个人长期记忆）、`dsh-context`（会话上下文 Token 占用透视与压缩面板）、`dsh-mask`（涉敏文本手机号/身份证/银行卡前置脱敏）；全部连同依赖闭包离线打入内网 `verdaccio` 源。
  - 业务应用（`category=app`）注册时默认无人可见（`visibility_mode=orgs, org_ids=[]`），须由管理员显式勾选授权组织子树后生效。
- **我的工坊（整页创作态 + 一句话 AI 生成配置 + 标准连接器鉴权拨测）**：
  - **整页双栏防丢稿与智能辅助**：顶部支持输入一句自然语言需求 **「AI 自动生成岗位配置」**（自动填充名称、头像字、头衔、简介、结构化岗位职责说明与推荐技能）；左侧基本信息与**扩展工具连接器**口令式请求头配置（编辑不回显原值），右侧 `720px` 版心 `16/28`「岗位职责说明」编辑器，自动生成后台标识并支持草稿自动保存与离开拦截。
  - **生产环境零演示代码与联调模拟端点隔离**：生产 `platform` 服务严守底座纯净边界，不含任何演示连接器代码；本地与试用环境由模拟身份容器 `mock-isc` 独立提供标准 Streamable-HTTP 联调端点 `POST http://mock-isc:9100/mcp-demo`（校验 `Authorization: Bearer demo-secret-2026`，提供会议室空闲查询与值班排班查询演示工具），正式投产切换真实 ISC 时天然零测试端点残留。
  - **申请审核上架**：提交上架申请时必须选择拟共享的组织可见范围（默认本部门，禁止空范围回退全员公开）；管理员在 `/ops` 审批通过后生效。

### 4. 资料库（个人空间 + 团队知识库 + OnlyOffice 真 Office 协同 + Tiptap 云文档）

- **清晰二元空间、全渠道个人文件自动归集与模板中心架构**：
  - 左侧导航同级图标对齐并收敛为：**`+ 新建 / 上传`**（按钮文案随当前所在空间显式标明目标落点：在「最近与收藏 / 模板中心 / 我的空间」显示 **`+ 新建 / 上传（我的空间）`**，进入可写部门或项目知识库时显示 **`+ 新建 / 上传至本库`**；支持直接新建空白 Word `.docx`、Excel `.xlsx`、PPT `.pptx`、在线云文档 `.md`、文件夹及批量拖拽上传）、**`最近与收藏`**、**`模板中心`**（可视化卡片画廊）、**`我的空间`**（个人知识库，支持显著对比度的 `全部 / 我创建的 / AI 对话产出` 筛选与空状态直达新建对话按钮）与 **`团队知识库`**（自动挂载 ISC 二级部门空间与跨部门项目空间，支持一键「在对话中问答此库」）。
  - **「我的空间」全渠道归集与「我创建的」跨空间本人视图契约**：
    1. **对话输入框上传附件自动归集**：员工在对话框底部通过 `＋` 上传的本地附件（落盘于 `/home/dsh/.dsh/attachments/v1/files/<hash>/<filename>`），由 `dsh-web-library` 宿主轮询按路径与哈希幂等去重自动同步入本人「我的空间」（`source='chat_upload'`，同时纳入 `全部` 与 `我创建的`），确保对话中上传的资料在「我的空间」立即可见可管；
    2. **工作区与工作根目录产物完整扫描**：宿主产物轮询同时覆盖 `/home/dsh/工作空间` 各子目录及容器默认工作根目录 `/home/dsh` 顶层直接生成的办公/图片/流程图/脚本文件（支持 `.md/.docx/.xlsx/.pptx/.pdf/.csv/.html/.drawio/.png/.jpg/.jpeg/.webp/.svg/.txt/.json/.py` 等后缀）；仅排除工作区顶层引导与初始示例文件（`/home/dsh/工作空间/README.md`、`知识收件箱/README.md`、`AGENTS.md`、`资料库引用/` 工作副本目录及 `示例项目/` 下的默认样例），**完整保留真实业务项目子目录下的 `README.md`**；
    3. **「我创建的」跨空间聚合展示**：在「我的空间」选中 **`我创建的`** 筛选时，同时聚合展示本人在「我的空间」内新建/上传的文档（含对话上传附件）以及本人在各共享「团队知识库」中亲手上传或新建的文档（共享空间文档旁显式标注所属知识库名称角标），彻底消除在部门/项目库上传文件后切回个人空间“找不到自己文件”的割裂感。
  - **模板中心（去单位化全员共享，预置 5 份标准母版）**：全员可见，母版原件仅平台管理员可新建/替换或用 OnlyOffice 直接在线修订；全体员工提供 **「用它起草」**（新开对话自动匹配公文/PPT 专员并替换未发草稿中的旧模板引用）、**「复制并编辑」**（在「我的空间」生成副本、左侧菜单高亮同步切换至「我的空间」并立即打开编辑器）与 **「下载」**。
- **OnlyOffice 真 Office 多人实时协同与 Tiptap 富文本云文档**：
  - **`.docx / .xlsx / .pptx` 原生协同编辑（收敛重复批注入口）**：集成开源 `onlyoffice/documentserver`（经 `/onlyoffice/*` 同源代理与 `JWT` 令牌鉴权），具备编辑权限的成员点开文档直接在页内进行原版式多人实时协同编辑、原生划词定位批注与修订，**外层顶栏隐藏重复的留言式「批注」按钮、仅保留干净的「历史版本」入口**；回调 `POST /api/onlyoffice/callback/{doc_id}` 自动落盘新版本并重算 PostgreSQL 分块全文索引；只读空间自动以纯净阅读视图打开；
  - **`.md` 所见即所得云文档与显式历史版本回滚**：采用成熟开源 `Tiptap` 富文本块编辑器（支持标题、列表、待办清单、表格、引用与代码块格式工具栏），外层保留「批注 | 历史版本」与前后对比式「智能润色」；**每次实质修改保存或采纳润色自动生成递增历史版本快照（`v2`、`v3`...）**，并在历史版本抽屉中醒目标注 `当前版本`、对全部旧版本直接展示显式 **「恢复此版本」** 按钮；
  - `.pdf` 支持免下载高清在线预览；**`.html` 文件不做网页或源码墙预览**，统一展示安全文件卡片（提供「下载」与「在对话中引用」）。

### 5. 唯一模型网关、双模受控出站代理与受控浏览器防反控边界

- **唯一模型主备池**：员工端彻底隐藏模型选择器，后台收敛为唯一逻辑模型 `dsh-default` 到主用/热备上游模型的映射与一键确认切换；实例空闲回收时间设置下限保护（`≥ 60s`）。
- **受控双模出站代理网关（`egress-proxy`）**：实例容器 `iptables` 默认拒绝直连外部网络并阻断云元数据与敏感内部地址（显式放行 `platform`、`model-gateway`、`verdaccio`、`pypi` 等底座内部服务并将 `pypi` 纳入 `NO_PROXY`），受控 Chromium 与容器 `HTTP(S)_PROXY` 统一经 `egress-proxy:3128` 动态鉴权出站，支持管理员在 `/ops` **0 秒免重启实时切换两种模式**：
  - **默认放行模式（试用期默认）**：放行常规网页与搜索引擎访问，仅拦截黑名单目标与敏感内网管理段；
  - **严格白名单模式（正式封闭内网）**：仅放行白名单登记的 IP/CIDR 与域名（登记根域如 `baidu.com` 自动覆盖根域、子域 `*.baidu.com` 及受控浏览器已放行页面的静态资源）。
- **网页自动操作、防级联超时、双层同步前置代填与防反控管理后台**：
  - 受控浏览器工具默认按需就绪，员工既可点击底栏「网页操作」开关，也可直接以自然语言指令打开网页并同步唤起右侧只读 **「网页操作」** 实时红框画面面板；
  - **防级联超时与存活进程禁强杀契约**：`playwright-mcp.json` 显式配置合理的动作与导航超时（如 `action: 8000ms`、`navigation: 15000ms`）并启用 `snapshot.boxes: true`；`browser-gate.mjs` 将单次上游工具调用超时收敛至约 `22s`——当页面加载或操作超时但受控 Chromium / `@playwright/mcp` 进程仍存活时，**严禁强杀重启 Chromium 或重放超时请求**，立即向模型返回清晰中文超时提示，根除慢站引发的 `6~13` 分钟级联重启卡死；仅当上游 `@playwright/mcp` 进程真正异常退出或连接断开时，自动清理重拉并透明重试当前请求一次；
  - **强制阻断反控平台管理后台**：`browser-gate.mjs` 与平台凭据保险箱双层硬性拦截受控浏览器访问或代填平台自身管理后台与管理接口（任何匹配 `/services/platform/ops`、`/api/admin/*`、`/hub/admin` 的路由或在平台页面触发管理后台入口均立即阻断并返回中文安全策略提示，且严禁向平台管理后台代填任何凭据），杜绝智能体借管理员会话反向操作后台；
  - **双层业务系统同步前置代填与登录后快照返回**：实例侧受控代填接口 `POST /api/instance/vault/autofill` 强制校验宿主门禁密钥 `X-DSH-Vault-Gate-Key` 与目标页面精确 `origin` 匹配（命中唯一官方 `ISC_SSO` 认证源或本人已登记的具体业务系统登录页 `origin`）；`browser-gate.mjs` 在浏览器工具调用触发导航后、将响应返回给模型前，若检测到页面命中官方 `ISC_SSO` 或已登记具体业务系统登录页且存在密码框，**立即在 CDP 内核同步完成脱敏填表与登录提交、抓拍掩码态「自动登录已代填」关键帧，并刷新提取登录成功后的业务页面快照返回给模型**，全程阻断任何针对登录页与密码框的 `browser_evaluate` 脚本读取；
  - **精准红框关键帧与全中文步骤标题**：`browser-gate.mjs` 缓存快照中的 `[ref=...] [box=x,y,w,h]`（转发模型前剥离 `[box=...]`），在 `browser_click` / `browser_type` 等交互执行前抓拍精准红框高亮画面（过滤全屏容器伪框与纯重复快照），并将所有步骤标题与 `LivePanel` 状态统一映射为中文（如 `打开网页`、`输入内容`、`点击元素`、`提取页面数据`、`自动登录已代填`）；
  - **宿主令牌单点收敛与冗余空壳清零**：智能体子进程环境剥离 `JUPYTERHUB_API_TOKEN`，所有实例宿主模块统一通过 `/opt/dsh-web/host-token.mjs` 读取宿主令牌（经 `globalThis[Symbol.for('dsh.hostHubToken')]` 注入）；平台侧 `deploy/platform/app/identity.py` 移除恒返回 `False` 的冗余空壳 `mirror_audit`。

### 6. 运营管理台（`/services/platform/ops`）五大企业级治理模块

- 仅 `platform-admin`（且限浏览器会话来源）可访问，禁止吊销当前登录管理员自身的 `platform-admin` 权限，全局顶栏右侧常驻系统服务健康状态胶囊（纳入 `pypi` / `verdaccio` 内网软件源健康探针，容器日志与启动时间统一按 `Asia/Shanghai` 北京时间展示）；收敛为五大直观中文模块：
  1. **运营概览**：采用率核心指标、热门数字员工与部门活跃排行、管理员快捷向导与全中文语义管理动态；
  2. **组织与成员**：含 **`成员与实例` | `平台准入范围` | `运行配额`** 三子页签——左侧 ISC 四级组织架构树严格按 `bizorg_id` 子树去重统计人数并联动筛选，右侧全量成员表清晰区分 `未开通准入`、`账号已停用` 与实例状态（支持一键加入个人白名单）；「平台准入范围」提供 `scoped`（递归勾选组织子树 + 搜索增删跨单位特批白名单）与 `all` 双模切换并实时展示已授权可登录人数；
  3. **应用与能力中心**：组织可见范围抽屉严格按 `parent_bizorg_id` 先序深度优先缩进排列；分栏治理 `业务应用`（含服务路由配置抽屉与 **全栈一体包 `.tgz` 一键部署引擎**：上传含 `package/service/` 的单个 `.tgz` 即由 `guardian` 在 `dsh-web-internal` 自动注入 `--index-url http://pypi:8080/simple/ --trusted-host pypi` 构建启动后端容器 `dsh-app-<服务名>`、签发专用只读名录令牌与模型虚拟密钥、探活 `/healthz` 并经免重启同源网关 `/services/platform/apps/<服务名>/*` 鉴权转发，配合员工端前端动态热挂载与下架即时清理；同时支持含 `package/service/` 的自托管连接器 `.tgz` 一键起容器）、`官方数字员工`与`技能与扩展工具连接器`（支持可视化新建/编辑官方数字员工与上传 `.zip`/`.tgz` 复合技能包 0 秒下发）、**`内网软件源`**（内含 **`Python (pip)` | `Node (npm)` | `驱动与工具包`** 三个子视图，提供本机一键配置命令复制、多文件批量上传、版本/SHA256/体积检索及二次确认移除）、`审核与合规巡检`；
  4. **知识与模板治理**：后台直接上传/用 OnlyOffice 在线编辑全员公共标准模板、全局查看与治理各部门团队知识库空间；
  5. **模型、联网与审计**：主备模型在线拨测与热切、双模联网访问策略切换与一键连通性拨测（管理员手动拨测不写入 `egress_blocked` 安全审计流水，受阻结果框内联提供「加入白名单」一键预填规则表单入口，保持员工受控外联拦截账本纯净）、全中文静态合规审计与会话图文轨迹回放（工具标签全量映射中文语义）。

### 7. 三合一「内网软件与依赖源中心」与数据库底层运行库预装契约

- **纯手动托管边界与底座镜像数据库底层 C 库预装（不内置 `apt` 源与 Docker Registry）**：
  - 全链路严禁穿透或回源任何外部公网源；**底座明确不内置系统级 `apt` 软件源与容器镜像仓库（Docker Registry）**，容器镜像统一归口信通云现有 Harbor 仓库或 `deploy/offline-export.sh` 离线 `.tar` 导入；
  - `deploy/instance/Dockerfile` 与 `deploy/platform/Dockerfile`（含全栈 `.tgz` 默认基座镜像）预先安装 `libpq5`、`unixodbc`、`libmariadb3` 等数据库客户端底层 C 动态库及 `pymysql`、`psycopg2-binary`，配合离线源上传的数据库驱动轮子（如达梦 `dmPython`）与客户端动态库，开箱直连 PostgreSQL / 瀚高 / 金仓、MySQL、达梦 DM8 等内网数据库。
- **三合一离线源「读免密、写严控」物理双面架构**：
  1. **① Python 依赖源（`/pypi/simple/`）**：
     - 底座基础服务 `pypi`（`deploy/pypi/`，基于 `python:3.12-slim`，挂载持久卷 `pypi-data` 下 `/data/packages/`，随 `deploy/backup.sh` 自动纳入全量卷备份），容器启动期按文件名幂等差量同步镜像内置 **「内网黄金标准 Python 包集」**（覆盖办公三件套 `python-docx/python-pptx/openpyxl/XlsxWriter/pypdf/pdfplumber/pillow/markdown`、数据分析 `pandas/numpy/tabulate`、Web 与接口 `requests/httpx/fastapi/uvicorn/pydantic`、数据库与研发常用 `sqlalchemy/pymysql/psycopg2-binary/redis/pyyaml/beautifulsoup4/lxml/jinja2/python-dotenv/pytest/loguru` 及其 `py3.11 + py3.12` 轮子闭包，存量卷升级自动补齐缺失内置轮子），运行期经 `/ops` 批量上传或 `tools/pypi-import.py` 审核入库；
     - `pypi:8080` **仅挂载只读 PEP 503 Simple Repository 接口**（`GET/HEAD /simple/`、`/simple/{project}/`、`/packages/{filename}` 及 `/healthz`，采用相对路径链接 `#sha256=...`），经 Hub `ConfigurableHTTPProxy.extra_routes` 同源免密暴露于 **`https://<平台域名>/pypi/simple/`**（及 `/services/pypi/simple/`，可选宿主机端口映射 `DSH_PYPI_PORT`）；`pypi:8081` **仅对 `dsh-web-internal` 内网暴露受控管理接口**（`GET/POST/DELETE /internal/packages`，强制校验 `Authorization: Bearer ${DSH_PLATFORM_API_TOKEN}`），由 `platform` 校验 `platform-admin` + 浏览器同源 `Origin` 后执行 `POST /api/admin/pypi/packages`（支持同步指定分类、中文说明与是否设为推荐主包）与 `DELETE /api/admin/pypi/packages/{filename}`（二次确认移除并记 `action_log`），`GET /api/pypi/packages` 提供带业务分类与主次分层的只读清单；
     - **三端闭环**：同事本机终端直跑 `pip install <包名> -i https://<平台域名>/pypi/simple/`（或 `pip config set global.index-url ...`）；`deploy/instance/start.sh` 在 `iptables` 放行 `pypi` 并加入 `NO_PROXY`、自动写入 `/etc/pip.conf` 与 `/home/dsh/.config/pip/pip.conf`（指向 `http://pypi:8080/simple/`、`trusted-host = pypi`、`break-system-packages = true`、`user = true`，`/home/dsh/.local/bin` 纳入 `PATH`）免参秒装至 `/home/dsh/.local`；`deploy/hub/guardian.py` 在 `dsh-web-internal` 构建扩展后端镜像时自动注入 `--index-url http://pypi:8080/simple/ --trusted-host pypi`。
  2. **② Node / 前端包源（`/npm/`，复用离线 `Verdaccio 6` + DSH 专属包展示隔离与黄金前端包预置）**：
     - `deploy/verdaccio/config.yaml` 收紧为 `publish: $authenticated`、`unpublish: $authenticated`（保持 `uplinks: {}` 零外网穿透与 `access: $all`），`platform` 与 `market-sync` 统一凭受控账号 `market-bot`（`MARKET_BOT_PASSWORD`）发包/删包；除 `@dsh-web/ui` 外，构建期同步预置 **「内网黄金标准前端/Node 包集」**（`axios`、`dayjs`、`lodash-es`、`echarts`、`lucide-react`、`zustand`、`clsx`、`xlsx`、`marked`、`dompurify`、`zod` 及其依赖闭包）自动发布进 `verdaccio`；
     - **DSH 专属件隔离与主包/底层依赖分层**：底层 `verdaccio` 物理保留 DSH 插件与引擎依赖供容器离线解析，但面向员工的 `GET /api/mirrors/npm` 目录**默认彻底隐藏 `@deepseek-ai/*` 内部引擎包以及已在「工作台插件 / 业务应用」纳管的 DSH 专属插件包**（各归其位、绝不两头重复），默认视图仅清爽展示已归类的「推荐通用主包」，提供 `显示底层依赖包（N 个）` 开关按需展开传递子依赖（管理员 `/ops` 另配 `查看系统底层与插件包` 巡检开关）；
     - 对外经 Hub `ConfigurableHTTPProxy.extra_routes`（`"/npm": "http://pypi:8080"`）由 `pypi:8080` 提供**严格只读**（仅放行 `GET/HEAD`，拦截一切外部 `PUT/POST/DELETE` 注册或发包请求）反向代理至 `verdaccio:4873`，并动态将包元数据中的 tarball 地址重写为同源 `${PUBLIC_ORIGIN}/npm/...`，使研发本机可直接执行 `npm install <pkg> --registry https://<平台域名>/npm/`（实例容器内继续直连 `http://verdaccio:4873`）；
     - 管理与查询通过 `platform` 提供 `GET /api/mirrors/npm`、`POST /api/admin/mirrors/npm`（上传通用 `.tgz` 并设置分类/中文简介/主推标记）、`PUT /api/admin/mirrors/meta`（在线维护任意 `pip`/`npm` 包的分类、中文说明与主推标记）与 `DELETE /api/admin/mirrors/npm/{pkg_spec}`（删除非系统预置包并记 `action_log`）。
  3. **③ 通用驱动与离线工具库（`/artifacts/`，与 `pypi` 同容器共享 `pypi-data` 卷 `/data/artifacts/`）**：
     - 托管非 `pip`/`npm` 的内网刚需离线二进制文件，固定四分类：`db-drivers`（国产数据库如达梦 DM8 / Oracle 客户端动态库）、`runtimes`（Python / Node 安装包）、`cli-tools`（命令行工具与 VS Code `.vsix` 插件）、`fonts-docs`（字体与办公组件）；
     - `pypi:8080` 暴露只读直链下载 `GET/HEAD /artifacts/{category}/{filename}`（经 Hub `extra_routes` 同源映射为 `https://<平台域名>/artifacts/{category}/{filename}`，网页点击即下，容器或 `Dockerfile` 可直接 `curl -fsSLO`）；`pypi:8081` 受控管理口与 `platform` 暴露只读列表 `GET /api/mirrors/artifacts` 及管理员专属 `POST /api/admin/mirrors/artifacts`、`DELETE /api/admin/mirrors/artifacts/{category}/{filename}`（防路径穿越并记 `action_log`）。
- **分类治理、组合按需拉取与缺包申请闭环（双端一致呈现）**：
  - **多维业务分类与主次分层**：`Python (pip)` 按 **`全部 | 数据分析与表格 | 文档与办公处理 | Web 与接口开发 | 数据库与存储 | 网络爬虫与解析 | 基础依赖库`** 分类；`Node (npm)` 按 **`全部 | UI 组件与图标 | 图表与可视化 | 文档与表格 | 网络与工具函数 | 构建与工程化`** 分类；默认首屏突出带中文用途说明的「推荐主包」，底层支撑依赖自动收折，点击右上角开关可展开全量依赖；
  - **购物车式多选组合拉取与三端指引**：员工可在列表中多选勾选所需包，顶部组合栏支持**一键复制合并安装命令**（`pip install a b c -i ...` / `npm install a b c --registry ...`）及**一键导出 `requirements.txt` 或 `package.json` 依赖片段**；顶部指引区清晰分列 `本机终端配源（macOS/Linux | Windows PowerShell）`、`平台对话与工坊直用说明` 与单文件离线直链下载；
  - **缺包需求申请闭环（`GET/POST /api/mirrors/requests` & `PATCH /api/admin/mirrors/requests/{id}`）**：员工找不到所需包时可点击右上角 **「申请补充新包」** 提交生态类型、包名、版本与用途并查看个人申请状态；管理员在 `/ops → 应用与能力中心 → 内网软件源` 查看待补包需求角标与清单，离线导包入库后一键标记 **`已上线`**（或填写说明驳回）并记录 `action_log`。

## 修订记录

| 日期 | 决定 | 落点 |
| --- | --- | --- |
| 2026-11-19 ~ 11-24 | 1.0 阶段地基、ISC 四级组织同步、工具箱 ADR 0001、访问面分层 ADR 0002、轨迹级审计与僵尸表清零（0028–0030） | 历史提交 / ADR 0001–0002 |
| 2026-11-25 | **平台 2.0 架构拍板落档（ADR 0003）**：确立四大一级导航、同构数字员工 Preset、独立团队资料库、唯一模型入口、无头浏览器自动代填留痕与容器默认拒绝白名单 | 本文件 / GLOSSARY.md / ADR 0003 |
| 2026-11-26 | **青衡设计系统与去 AI 化深度重构落档（ADR 0004）**：① 建立共享设计系统 `@dsh-web/ui`（构建期打包注入）与「扫视决策态 / 深度阅读创作态」密度分层，清退全平台 Emoji、套娃边框、糖果胶囊与技术黑话（`MCP→连接器`、`System Prompt→岗位职责说明`）；② 保留全员会话「轨迹」页签（K1）；③ 母版库更名「公文与 PPT 母版库」去单位化全员共享，新增「用它起草」与「复制到我的资料」，数字员工改为可选用母版（K3）；④ 资料库取消 `.html` 预览改为文件下载/引用卡片，批注栏默认收起、AI 润色改为前后对比采纳（K4）；⑤ 工坊改为整页编辑器防丢稿、能力目录默认不公开、退役多档 `model_tiers` 保留主备热切、`/ops` 模块化重构 | 本文件 / GLOSSARY.md / ADR 0004 |
| 2026-11-27 | **工作台品牌去鲸鱼化与会话列表去重收口**：接管 `sidebar.brand.mark` 与 `conversation.hero.brand.mark` 清零上游小鲸鱼图标，隐藏左侧列表未发言空白「新会话」草稿行（消除与顶部 `+ 新会话` 按钮的视觉重复），运营管理台入口保持收纳于管理员「设置 → 账户」内 | 本文件 / dsh-web-nav / dsh-web-market |
| 2026-11-27（试用交付） | **全量交互审查加固、开箱公共能力扩充与双手册落档**：① 修复 `@dsh-web/ui` 抽屉/弹窗 `z-index` 与 `Esc` 级联冲突、跨插件 `warmSession` OAuth 竞态、`/ops` 回放遮罩层级及管理员自撤权防锁死；② 预置公共能力扩充至 8 名数字员工、12 项通用技能、2 套内置连接器（10 项工具）与 5 份公共母版；③ 落档四章分人试用版 [manual.md](../manual.md) 与六类形态 [scenario-onboarding.md](../scenario-onboarding.md)（含配套 `.docx`） | 本文件 / docs/manual.md / docs/scenario-onboarding.md |
| 2026-11-27（体验跃迁 ADR 0005） | **OnlyOffice 真 Office 协同知识库、双模受控出站代理与五域运营管理台重构**：① 资料库重构为「我的空间（合一 AI 产物）+ 团队知识库 + 模板中心」，接入 `OnlyOffice Document Server` 实现 `.docx/.xlsx/.pptx` 页内多人实时协同编辑，接入 `Tiptap` 实现所见即所得富文本云文档；② 新增 `egress-proxy` 网关实现双模联网访问控制（默认放行 / 严格白名单 0 秒切换免重启容器），根治网页自动化百度搜索报错；③ 运营管理台对标飞书/扣子重构为五大业务模块（含组织树、可视化创建数字员工/技能与模板库后台治理），员工端补齐引导词、一键网页操作开关、AI 生成岗位配置与左下角管理后台快捷入口 | 本文件 / GLOSSARY.md / [ADR 0005](../adr/0005-onlyoffice-collaborative-kb-egress-proxy-and-ops-ia.md) |
| 2026-11-27（全栈一体包与对话打磨） | **全栈 `.tgz` 一键部署引擎、对话流「样式一」专员抬头与工作空间静默归档契约**：① `/ops` 应用与能力中心新增含 `package/service/` 的全栈一体包 `.tgz` 自动起容器、免重启同源网关鉴权转发与下架自动清理；② 对话流改为每轮 AI 回复正上方 `dsh-turn-speaker`（`24×24px` 专员头像 + 名称 + 职责副标题），彻底移除末尾 `turnTail` 重复 `ReplyBadge`，会话顶栏收敛为 `22px` 无框浅灰只读标注（窄屏自动让位），保持上游 `.widthHandle` 列宽拖拽与「对话 \| 轨迹」切换原生不干预；③ 修复 `@dsh-web/ui` 的 `Avatar` 在 `kind="employee"` + `size="sm"` 下严格正交渲染 `24×24px`（圆角 `6px`）；④ 工作空间保留月度项目归档结构但日常问答禁止无故预读 `README.md`/`示例项目`，全链路禁向用户裸露 `/home/dsh/...` 路径（统一表述为「资料库 → 我的空间」） | 本文件 / docs/agents/customization.md / GLOSSARY.md |
| 2026-11-28（平台准入控制与全链路体验收口） | **双模平台准入门禁、全栈业务应用免重启热挂载、受控浏览器防反控后台与资料库/连接器体验打磨**：① `/ops`「组织与成员 → 平台准入范围」新增 `scoped`（ISC 组织子树 `org_ids` + 特批白名单 `usernames`，线上默认开放 `o1` + `waibuce`）与 `all` 双模准入（`platform-admin` 保底放行），Hub 与平台双层 `403` 中文受限拦截绝不唤醒实例，缩窄范围自动停运行中容器；② 前端轮询与窗口焦点同步动态热挂载/移除已授权全栈业务应用（免重启工作台）；③ `browser-gate.mjs` 硬阻断受控浏览器反登 `/ops`、`/api/admin/*`、`/hub/admin` 并支持断连无感重拉，工作空间禁擅改 `README.md` 与自写登录脚本，清零文件卡片无桌面英文提示；④ Office 文档隐藏外层重复批注、云文档实质保存/润色自动递增版本并显式提供「恢复此版本」，输入框顶部显著引用条带 + `@` 资料库检索 + 草稿模板替换不叠加 + 左栏「删除会话」，统一术语「扩展工具连接器」 | 本文件 / GLOSSARY.md / docs/architecture.md / docs/agents/customization.md / docs/plugins.md |
| 2026-11-29（试用反馈收口、业务系统双层自动登录与防级联超时加固） | **个人账户工号与岗位去重、双层业务系统同步自动登录代填、网页自动操作防级联超时与僵尸胶水清零**：① `/api/whoami` 补齐 `employ_no`，「设置 → 账户」展示「员工工号」（未登记显示 `未配置`）并在 `position` 已含 `duty` 后缀时自动去重；② 「设置 → 自动登录凭据」扩展为「统一认证（ISC_SSO）凭据」+ 多套「具体业务系统登录凭据」（`/api/me/vault/systems`：系统名称、登录页地址/域名、账号、AES-256-GCM 密文口令），`browser-gate.mjs` 经 `/api/instance/vault/autofill`（`X-DSH-Vault-Gate-Key` + 精确 `origin` 校验，禁平台后台）在导航后、返回模型前于 CDP 内核同步完成脱敏填表提交、抓拍掩码态「自动登录已代填」关键帧并返回登录后业务页面快照，阻断登录页/密码框 `browser_evaluate` 读取，`mock-isc` 新增 `/biz-demo/sso` 与 `/biz-demo/login` 双演示入口；③ `presets.mjs` 对 `standard`（中文办公化并剥离 `dsh-doc`）及全部数字员工统一收口 `tool-web` 为 `{ fetch: true, search: false }` 清零 `web_search` 报错，`playwright-mcp.json`（`action: 8000ms, navigation: 15000ms, snapshot.boxes: true`）与 `browser-gate.mjs` 单次 `~22s` 超时且进程存活不强杀不重放，缓存 `[box=...]` 抓拍交互前精准红框关键帧并全量映射中文步骤标题，提示词要求受阻切换信源须先说明原因并标注来源网址；④ **产品边界提纯与僵尸胶水清零**：将 `/mcp-demo` 联调演示端点从生产 `platform` 彻底剥离迁入 `mock-isc`，移除管理员手动连通性拨测写入 `egress_blocked` 安全审计表的逻辑（改为拨测结果框内联一键预填加白），清理 `dsh-web-workspace.mjs` 退役 `/files`/`/file`/`/mkdir`/`/upload` 路由、抽取 `/opt/dsh-web/host-token.mjs` 单点宿主令牌模块、移除 `identity.py` 空壳 `mirror_audit` | 本文件 / GLOSSARY.md / docs/agents/customization.md / docs/architecture.md / docs/manual.md |
| 2026-11-29（三合一内网软件与依赖源中心与数据库底层库预装） | **建立三合一「内网软件与依赖源中心」（Python `pip` + Node `npm` + 通用驱动与离线工具库）并预装常用数据库底层 C 库**：① **Python 源（`/pypi/simple/`）**：新增 `deploy/pypi/`（`python:3.12-slim`，持久卷 `pypi-data` 随 `backup.sh` 备份，启动播种基础轮子，支持 `tools/pypi-import.py` 导入，零外网穿透），`:8080` 只读 PEP 503 Simple `#sha256` 经 Hub `extra_routes` 免密暴露、`:8081` 仅内网 `Bearer ${DSH_PLATFORM_API_TOKEN}` 受控管理（经 `platform` `/api/pypi/packages` 与 `/api/admin/pypi/packages`），打通本机、`start.sh` 沙箱 `~/.local` 与 `guardian.py` 全栈 `.tgz` 构建三端闭环；② **Node 源（`/npm/`）**：收紧 `verdaccio` 为 `publish/unpublish: $authenticated`（受控账号 `market-bot` / `MARKET_BOT_PASSWORD`）并自动同步 `@dsh-web/ui`（普通包不混入能力广场），经 Hub `extra_routes` → `pypi:8080` 提供严格只读（仅 `GET/HEAD`，重写 tarball 为同源 `${PUBLIC_ORIGIN}/npm/...`）反向代理与 `/api/mirrors/npm`、`/api/admin/mirrors/npm` 管理接口；③ **驱动与工具库（`/artifacts/`）**：共享 `pypi-data` 卷 `/data/artifacts/` 托管 `db-drivers` / `runtimes` / `cli-tools` / `fonts-docs` 四类离线二进制，经 `pypi:8080` 暴露同源直链 `/artifacts/{category}/{filename}` 与 `/api/mirrors/artifacts`、`/api/admin/mirrors/artifacts` 管理接口；④ **双端界面与数据库底层库预装**：`/ops → 应用与能力中心` 与员工 `工具箱 → 能力广场` 统一新增 **`内网软件源`**（`Python (pip) | Node (npm) | 驱动与工具包`）；明确不内置 `apt` 源与 Docker Registry（归口信通云 Harbor 或 `offline-export.sh`），`instance` 与 `platform`（含全栈基座）镜像预装 `libpq5`、`unixodbc`、`libmariadb3` 及 `pymysql`、`psycopg2-binary` | 本文件 / GLOSSARY.md / docs/architecture.md / docs/deployment.md / docs/scenario-onboarding.md / docs/manual.md |
| 2026-11-30（离线源缓存防重拉、深色样式单例升级、资料库全量归集与16款通用办公DSH插件一体化集成） | **冷重启零重拉缓存加固、青衡样式表版本化升级、「资料库 → 我的空间」全量归集及 16 款官方/社区通用办公 DSH 插件统一链路接入**：① `dsh-web-market` 宿主与前端热挂载对齐启动期 `profiles/web/node_modules` 版本识别、`.cache/app-clients` 本地客户端包缓存与 `<pkg>/panel` 槽位前缀匹配，冷销毁重建实例实现 `verdaccio` 零重复拉包；② `@dsh-web/ui` 单例 `<style id="qingheng-ds-styles">` 引入 `QINGHENG_STYLE_VERSION` 原地升级与 `[data-ds-theme-source="dark"]` 适配；③ `dsh-web-library` 自动同步对话框 `＋` 上传附件至「我的空间」，补齐 `/home/dsh` 顶层生成物、真实项目 `README.md` 及 `.drawio/.txt/.jpg/.jpeg/.webp/.json/.py` 后缀扫描，上传按钮显式标明目标空间，「我的空间 → 我创建的」跨空间聚合展示本人全部文档；④ 「工具箱 → 能力广场」与 `/ops` 新增 **`工作台插件`** 分类，离线闭包引入 16 款零安全红线插件（6 项默认开启：`session-titles`、`session-search`、`dsh-genui`、`dsh-message-rewind`、`share-image`、`dsh-office-tools`；10 项按需开启：`gongwen-skill`、`dsh-excel-chat`、`dsh-drawai`、`archify-dsh`、`dsh-deepread`、`dsh-notify-me`、`dsh-agent-compare`、`meow-memory`、`dsh-context`、`dsh-mask`），并打通 `@资料库` Office 引用自动落盘工作副本 → AI 插件结构化生成/公式体检/公文排版 → 产物自动回流「资料库 → OnlyOffice」唯一协同阅读器的一体化链路 | 本文件 / docs/plugins.md / docs/agents/customization.md / deploy/instance/ / deploy/platform/ |
