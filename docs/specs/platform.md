# 平台目标态（platform）

> 底座唯一权威行为规格。经 `wayfinder` + `grilling` + `domain-modeling` 对齐收敛至基础扎实目标契约（见 [GLOSSARY.md](../../GLOSSARY.md) 与 [ADR 0006](../adr/0006-foundation-convergence-personal-library-and-five-stack-cluster.md)）。垂直业务场景（如 `dsh-supervision`）由各自独立仓库维护，本仓严守底座边界。

## 定位

内网自持的企业级多用户智能体与数字员工平台「渝电光明」：内网员工持统一权限（ISC）实名账号单点登录，获得隔离的个人工作台，围绕 **「对话（4 位真实工具链数字员工坐镇 + 内置平台使用帮助技能 + 渐进式直白输入框与高可读性排版/交互图表可视化）、资料库（纯个人多级层级文件管理与全库/目录/文件三级问答，配合 Univer 去水印定制包与原生侧栏预览）、工具箱（能力广场 + 个人自建工坊 + 内网软件源）、已授权业务应用」** 四大一级工作面开展日常办公；平台底座统一收口组织级授权、实例常驻保活与外部自动化唤醒、唯一模型池网关、三合一内网软件与依赖源中心、容器网络出口白名单、受控浏览器登录页暂停人工交互接管自动续跑、五子栈解耦集群编排与静态合规审计。

- **产品与演进总准则（统一语义层 · 渐进式披露禁阉割 · 开放健壮性）**：全平台跨桌面版、Web 版、独立业务应用面板与各数字员工会话**统一概念术语、工作空间目录结构与工具契约语义层**；通用普通用户的高频主入口与正式交付物显眼直达，高阶用户的底层文件、过程账本、细粒度参数、快捷键与原生轨迹完整保留且开放可达（不主动堆叠制造首屏噪音，但严禁阉割底层能力或靠隐藏真实文件防误触），并以原子写入、乐观锁、故障隔离与索引扫描自愈兜底开放环境下的系统健壮性。

## 核心行为契约

### 1. 身份、实例防误停保活、外部自动化唤醒与四大一级工作面

- **账号与组织权威（ISC_SSO）**：支持国网标准 SOAP WebServices（`POST /api/idp/isc/soap`）与 JSON（`POST /api/idp/sync`）同步四级组织树（省公司 → 直属单位/市公司 → 部门/中心 → 班组）与多组织兼职人员，对外向已注册业务应用暴露只读名录契约 `GET /api/idp/directory`；账号停用或标删立即吊销会话并停止运行中实例。支持多标签并发 OAuth `state` 池、换号自动清理跨端会话 Cookie 与中文友好拦截页。
- **平台使用准入控制（Platform Access Policy）**：
  - 在 `/ops`「组织与成员 → 平台准入范围」支持双模准入（持久化于 `platform_config.platform_access_policy`，经 `GET/PUT /api/admin/access-policy` 管理）：① **`scoped`（按授权范围准入）**——按勾选的 ISC 组织子树 `org_ids`（勾选父单位自动覆盖全部下属处室与班组）叠加跨单位特批个人白名单 `usernames` 双维准入；② **`all`（全员开放）**——仅排除已停用账号；**平台管理员（`platform-admin`）始终自动保底放行**，严防误操作锁死后台。线上环境默认开放「信息通信分公司 (`o1`)」全员 + 特批测试账号 `waibuce`；
  - **双层拦截与零实例唤醒边界**：未纳入准入范围的 ISC 账号通过统一认证后，在 Hub（`IscAuthenticator` 登录及 `refresh_user`）与平台（`identify` / `/api/idp/user_groups/{u}` 返回 `platform_allowed` 与 `deny_reason`）双层硬拦截并返回 `403` 中文友好受限页，**绝不创建或唤醒个人实例容器**；管理员缩窄准入范围保存时记录 `access_policy_update` 审计，并自动停止被移出人员的运行中容器、吊销其会话。
- **实例防误停看门狗、内部核心服务动态防火墙、OAuth 防并发撞车、单用户常驻保活（`keep_alive`）与外部自动唤醒触发接口**：
  - **核心基础设施动态防火墙刷新（`start.sh` `DSH_CORE_OUT`）**：实例容器保持 `OUTPUT DROP` 默认拒绝与实例间零互通边界，同时由 root 侧只读守护链按固定核心服务名单（`platform:8000`、`hub:8081`、`model-gateway:4000`、`egress-proxy:3128`、`verdaccio:4873`、`pypi:8080` 及已登记业务服务端口）启动等待解析并每 `10s` 动态对齐 DNS 新 IP，彻底杜绝五子栈分时启动或核心容器重建换 IP 后实例访问大模型失联；
  - **实例代理持久会话密钥与多状态 OAuth 池（`run-standaloneproxy.py` + `jupyterhub_config.py`）**：Hub OAuth 令牌有效期对齐空闲保活窗口（`≥ 16h`），实例代理将签名 `cookie_secret` 持久化于个人卷 `0600` 密钥文件并支持多并发 `oauth-state` 校验池，配合 `dsh-web-recover.mjs` 以 `redirect: 'follow'` 单飞静默探测 `/user/<name>/api/dsh-web-recover/ping`（顺带无感续期 OAuth 会话并自动剥离 `?redirects=1`、连续 `≥ 3` 次网络错误才显示顶部非阻塞弱提示条、恢复即隐绝不强刷，仅连续 2 次［`2s` 快速二次确认］回落至 `/hub/user/`、`/hub/spawn`、`424` 或 `/hub/login`、`/isc_sso/`、`401/403` 时才触发恢复跳转），根治多请求并发抢刷 Cookie 导致 `403 oauth state does not match` 与 `remote.mux` 断流；
  - **`8h` 空闲回收与跨服务活跃续期**：默认 `DSH_IDLE_TIMEOUT` 设为 `28800s`（`8 小时`，最低保护 `≥ 60s`）；除实例内 `dsh-web-activity.mjs` 在对话运行期每 `30s` 上报活跃外，员工在平台 API 与同源挂载业务应用发起浏览器操作时自动按节流窗口向 Hub 续期活跃状态，根除在业务面板长时间办公被误判闲置回收的问题；
  - **单用户「常驻保活」（`keep_alive`）**：`/ops → 组织与成员 → 成员与实例` 为每名成员提供 **「常驻保活」** 开关（`PUT /api/admin/instances/{username}/keep-alive`）；开启保活的账号由后台保活协程自动续期免除 `idle-culler` 回收，并在容器未运行时自动拉起保持常驻在线，保障定时与长周期自动化任务稳定执行；
  - **受控外部自动化触发与会话恢复 API（`POST /api/automation/trigger`）及独立接入密钥**：`/ops → 模型、联网与审计 → 外部服务与数据迁移` 支持管理员一键签发/吊销独立的外部自动化调用密钥（`ak-...` 单向哈希存储，亦兼容内部 `Bearer ${DSH_PLATFORM_API_TOKEN}`），接收目标 `username`、新建提示词 `prompt` 或已有会话 `session_id`（用于恢复/续跑中断的自动化任务）及可选 `preset_id` / 超时参数；若目标用户已获平台准入且容器当前未运行，平台自动调用 Hub Spawner API 拉起其实例、轮询等待就绪后投递或恢复执行自动化任务并记录 `automation_trigger` 审计流水。
- **员工端四大一级导航布局**：
  1. **对话（新建对话 + 按数字员工分组的历史会话列表）**：侧栏左上角与对话欢迎页彻底清空上游小鲸鱼图形徽标，仅展示干净的「渝电光明」字标；上方保留唯一 **`+ 新会话`** 入口，未发出首条消息的空白草稿会话不在左侧历史会话列表中重复露出，发出首条消息后自动归入对应「数字员工」折叠分组（支持切回按时间排序，分组头配 `+` 快捷开启该员工新对话）；左侧会话栏操作支持重命名、归档与 **「删除会话」**（带二次确认，删除当前激活会话后自动切回新建会话页）；
  2. **资料库**：与个人容器 `/home/dsh/工作空间` 完全合一的纯个人多级目录资料空间（按使用过的数字员工自动建立一级文件夹并定时归整，零共享空间切换负担）；
  3. **工具箱**：唯一的能力获取与个人组装工坊（含「能力广场」与「我的工坊」）；
  4. **业务应用（启动静态履约 + 运行期免重启热挂载、宿主服务保护与随包原生数字员工同源透出）**：重型 GUI 业务应用（`category="app"`，如独立场景业务应用）由管理员在 `/ops` 按 ISC 单位/部门子树或指定人员授权，实例启动期由 `fulfill-plugins.sh` 从内网 `verdaccio` 静态装入 `web` profile（个人工作台实例彻底剥离 LibreOffice/Java 等重型无状态套件，默认单实例内存配额收敛为 `DSH_INSTANCE_MEM_LIMIT=3g`，重型文档转换统一调用公共 `doc-service`）；已在线实例通过定时轮询与窗口焦点（`focus` / `visibilitychange`）事件免重启热挂载无宿主路由的全栈应用、即时隐藏被撤权应用，并对含 Node 宿主服务（`cordis.patch.yml` + `host.js` 或显式 `dsh.requiresHostBoot: true`）的新授权应用提供青衡重启引导面板与 React 错误边界隔离，杜绝动态预执行 `client.js` 导致宿主界面崩溃；若业务应用 `package.json` 同时声明 `dsh.digitalEmployee`（如 `{ presetId, nativePreset: true, title, avatar, roleTitle, welcomePrompt, starterPrompts, order }`），平台目录原样透传于 `spec.digitalEmployee`，实例已静态装载对应预设（`ctx.agentPresets.definitions.has(presetId)`）且当前获权时同步透出至首页数字员工卡片与专属工作空间目录，部门撤权或应用下架时从首页数字员工卡片同步移除。
- **精简个人「设置」弹窗与管理员快捷入口（零口令保险箱、双色主题收敛）**：
  - 由 `dsh-web-nav` 接管，仅保留清爽的两栏：**「账户」**（`/api/whoami` 返回 `employ_no`，展示 ISC 实名档案与「员工工号」［未登记显示 `未配置`］，`position` 已含 `duty` 后缀时自动去重，提供重启实例二次确认与退出登录）与 **「偏好设置」**（**彻底移除「自动登录凭据」页签**）；
  - **外观偏好仅保留「浅色 | 深色」二选一，并在偏好设置中收口「对话可视化卡片」档位**：接管外观设置项（`appearance`），彻底移除「跟随系统」（`system`）选项，仅提供明确的 **`浅色` | `深色`** 切换（调用 `ctx.theme.setTheme('light' | 'dark')`；若历史配置残留 `system`，初始化时自动归一化为 `light`）；同步在「偏好设置」内提供大白话 **「对话可视化卡片」** 四档设置（**`全量`［默认］ | `标准` | `精简` | `关闭`**，对接 `dsh-genui` 宿主口 `/api/dsh-genui/prompt`），取代聊天底栏费解的 `✨ 标准/全量` 按钮。
  - 平台管理员在左侧栏底部头像条旁额外享有直达 `/services/platform/ops` 的 **「管理后台」** 快捷按钮；会话内「轨迹」页签面向全员保留并按青衡设计系统统一排版。

### 2. 数字员工（DSH Preset）、全员内置「平台使用帮助」技能与对话交互契约

- **同构 Preset 机制（`@deepseek-ai/dsh-agent-preset-registry`）**：
  - 官方发布的数字员工与员工在「我的工坊」组装的数字员工，底层统一为声明式 `PresetDefinition`；`presets.mjs` 对 `standard`（通用助手）及全部声明式数字员工统一收口内置 `tool-web` 为 `{ fetch: true, search: false }`，彻底消除未配置 `web_search` 报错，并将 `standard` 提示词收敛为中文日常办公助手指令（剥离上游面向框架开发者的 `dsh-doc` 技能目录）；对于业务应用在 `package.json` 声明 `dsh.digitalEmployee` 且设 `nativePreset: true` 的随包原生数字员工，当实例已静态装载对应 `presetId`（`ctx.agentPresets.definitions.has(presetId)`）且当前用户获权时，`PresetHotManager` 仅在 UI 花名册（`rosterMeta` / `getRoster()`）与 `activeEmployeeFolders` 中登记其展示元数据，绝不调用 `clonePluginsWithPersona` 或 `agentPresets.register` 覆盖其原有的专属 Cordis 工具树，并在应用撤权或下架时从首页卡片同步移除。
  - **4 位真实工具链内置数字员工（清退原 8 名纯文字提示词空壳专员）**：底座默认启用 4 位均绑定真实可执行 Python 脚本技能与官方开源 MCP 服务的实战专员——**「表格对账与数据专员」**（`preset-table-reconciler`，预绑 `skill-excel-reconcile` + `mcp-sqlite` + `mcp-time`）、**「合同与制度审校专员」**（`preset-contract-auditor`，预绑 `skill-docx-audit` + `skill-pdf-toolkit` + `mcp-pdf`）、**「门户采编与调研专员」**（`preset-web-researcher`，预绑 `mcp-fetch` + 受控网页操作 `browser` + `mcp-time`）与 **「公文与汇报成稿专员」**（`preset-doc-publisher`，预绑内置公文/PPT 参考母版 `/opt/dsh-web/templates/` 与 `.docx/.pptx` 成稿校验）；点选任一专员时，其绑定的脚本技能与 MCP 连接器由宿主自动下发就绪并预挂至当前会话。
  - **通用基础能力全员默认开启、仅垂直业务强相关能力按需开启**：4 项内置通用技能（`skill-platform-help`「平台使用帮助」、`skill-excel-reconcile`「Excel 双表对账与异常稽核」、`skill-docx-audit`「Word 修订比对与合同金额核验」、`skill-pdf-toolkit`「PDF 表格提取与拆并工具箱」）及 4 款官方开源本地 MCP 连接器（`mcp-pdf`、`mcp-sqlite`、`mcp-fetch`、`mcp-time`）全部设为 **默认开启（`default_enabled=True`）** 开箱即用；未来垂直业务场景专属技能与远程业务系统连接器按需或按组织授权开启，彻底清退 `/mcp-demo` 假接口与一切凑数测试条目。
- **三幕空间定场、样式一专员抬头与顶部引用条带交互**：
  1. **新建对话 · 开场点将与引导词态**：主画布按北京时间展示问候语与无框输入框，下方无框网格陈列「通用助手」与已启用数字员工，并随当前选中身份动态展示 **3 条可一键填入的典型任务引导词（Starter Prompts）**；
  2. **发出首条消息 · 轻量顶栏定格与每轮回复正上方专员抬头（样式一）**：每轮 AI 回复正上方展示 `dsh-turn-speaker`（`24×24px` 专员圆角头像 + 专员名称及精炼职责副标题），移除末尾重复徽标，会话顶栏改为 `22px` 无框浅灰只读标注（窄屏自动让位），保持上游 `.widthHandle` 拖拽与「对话 | 轨迹」原生切换不干预；
  3. **输入框顶部问答范围条带、渐进式直白入口与极客快捷键并存**：
     - **顶部显著范围与引用条带**：清晰展示当前会话关联的 **「全量个人资料库」**、**「文件夹：<目录名>」**、多选具体文件胶囊及已开启附加技能/连接器，多轮追问自动延续、一键点 `×` 移除；
     - **普通用户一眼看懂的底栏主入口 + 极客快捷键完整保留**：底栏明面摆列直白主入口 **`上传文件`**（一键直选本机文档落入 `个人上传与笔记/` 并自动挂载至当前对话引用）· **`资料库`**（弹窗内支持一键选 **「全量个人资料库」**、按文件夹整目录选择或搜索勾选多份文件）· **`网页操作`**（一键切换点亮状态，未发消息前绝不提前弹出空白侧栏）· **`技能与工具`**，同时在最左侧保留原生 **`＋`** 及输入框 **`/` 指令、`@` 资料库检索** 等极客操作习惯（`dsh-genui` 默认启用且设为 **`全量（plus）`** 并强制隐藏底栏费解的 `✨ 标准/全量` 按钮，改为在「设置 → 偏好设置 → 对话可视化卡片」按需调整；同时默认启用纯离线 **`dsh-md-plus`** 直接在对话消息流渲染可缩放/全屏/导出 PNG·SVG 的 Mermaid 流程图、粘性表头折叠长表与 JSON/CSV/日志语义卡片，零新增底栏按钮）；
     - **数字员工能力预设自动就位**：新会话点选任一数字员工即自动挂载其绑定的脚本技能与连接器（如点选 **「门户采编与调研专员」** 自动点亮 `网页操作` 与 `mcp-fetch`）。
- **工作区按数字员工归类、定时自动整理与底层路径隔离契约**：
  - 容器内固定单一默认工作空间 `/home/dsh/工作空间`，**彻底废除 `YYYY-MM` 月度目录层级**，且工作空间内一切正常文件（含 `AGENTS.md`、`.log` 等）全部开放可读可改（仅拦截 `..` / 软链接越界与 `~$*`、`.DS_Store` 临时锁残留）；实例启动与目录同步时自动为当前已启用的每位数字员工幂等实建专属一级目录并遵循五源分流契约：① 具体数字员工会话产出归入实建的 **`<数字员工名称>/`**；② 默认对话产出归入实建的 **`通用助手/`**；③ 聊天框上传附件与资料库根级未选目录直接上传/新建文件归入实建的 **`个人上传与笔记/`**；④ 无会话归属的外部自动化/命令行/历史散落根级裸文件定时归入 **`待整理/`**；⑤ 用户自建业务子目录原位保留；
  - **后台定时与回合后自动归整**：实例宿主每 `30 分钟` 及对话回合空闲后运行轻量级工作区整理器，将散落在 `/home/dsh/工作空间` 或 `/home/dsh` 顶层的孤立裸文件：若能匹配最近活跃对话回合的数字员工则归入对应 `<数字员工名称>/`（或 `通用助手/`），若无活跃对话归属（如外部脚本或历史遗留裸文件）则归入 **`待整理/`**，同时自动清理 `.tmp`、`.log`、`~$*`、`.univer-cache` 等临时与历史残留，**绝不触碰或移动用户手建的任何多级子目录及其内部文件**；
  - **日常问答秒回与底层路径清零**：日常寒暄或纯问答严禁无故扫描工作区目录，严禁自写爬虫或登录脚本；严禁向员工裸露 `/home/dsh/...` 路径、`Browser MCP`、`Bash` 等底层英文术语及容器无桌面英文提示（统一表述为 **「资料库」** 对应文件夹）。

### 3. 工具箱（真实能力矩阵 + 全链路即时同步与一键使用 + 折叠接入说明软件源）

- **能力广场（按 ISC 组织权限可见 + `deploy/plugins-manifest.json` 单一事实源治理 + 全链路打通）**：
  - 统一通过分段控件管理：**`数字员工` | `技能` | `扩展工具连接器` | `工作台插件` | `内网软件源`**；当窗口切回（`focus` / `visibilitychange`）时前端自动静默同步最新目录与启用状态，已启用的数字员工、技能与连接器均支持一键 **「发起对话 / 去对话使用」** 自动跳回对话并挂载；
  - **单一清单源（`deploy/plugins-manifest.json`）与 11 款纯离线「工作台插件」（零公网依赖、零功能冗余、六维正交防撞车、通用默认开启、专项按需开启）**：
    1. **9 项纯离线通用办公、对话可读性与内网认证增强件「默认开启」（`default_enabled=True`）**：**`dsh-univer-office@0.6.2`（内网去水印同源定制包，覆盖 Word/Excel/PPT/`.univer`/多维表/画板实时可视化预览即编辑与 `1.2s` 防抖自动回写原文件，禁用公网遥测并复用容器内置 Chromium）**、**`dsh-sgcc-sso-auth@1.0.0`（内网统一认证与邮箱账号弹窗，经本人隔离容器纯 API 完成国网重庆 ISC 认证与邮箱会话同步，共享于隐藏目录 `.sgcc-sso-state/` 且密码不进入对话记录）**、**`dsh-md-plus@0.6.2`（纯离线对话排版增强与 Mermaid 流程图直渲、长表折叠复制、JSON/CSV/日志语义卡片，屏蔽右下角常驻悬浮齿轮防遮挡右侧栏）**、**`dsh-genui@0.3.4`（对话内联交互图表看板，默认全量 `plus`、隐藏输入框档位按钮统一收口于「设置 → 偏好设置」，内置示例外链图床替换为离线内联占位图）**、`@deepseek-ai/dsh-experimental-session-titles-bundle`（动态会话标题，自动接管并禁用单首句 `session-title-llm`）、`@deepseek-ai/dsh-experimental-session-search`（跨历史会话原始问答检索）、`dsh-message-rewind@1.4.1`（用户消息行重新编辑与会话回滚）、`@showin2333/dsh-plugin-share-image@1.1.3`（助手消息行勾选导出分享长图，替换为「渝电光明」青衡品牌水印）、`meow-memory@0.33.4`（个人隔离空间跨对话长期记忆，预设 `promptLang: zh` 与 `privacy.enabled: true`，消除首次建库容器路径裸露与停用设置页轮询）；
    2. **2 项特定文种与数据脱敏专项插件「按需开启」（`default_enabled=False`）**：`gongwen-skill@2.17.0`（GB/T 9704 国标公文版式修复与红字修订；**构建期剥离与官方专员及 Univer 冲突的私注 `gongwen-writing` 预设，并全量离线化 `netcheck/update_cmds/font_cmds/helpers/policy_cmds/fact_check/auto_optimizer` 公网调用**）、`dsh-mask@0.2.29`（涉敏手机号/身份证/银行卡在模型入站与工具结果双面自动打码，还原文件落入用户工作空间可访问目录）；
    3. *插件准入防撞车六维硬门禁（`P-CHECK-1` ~ `P-CHECK-6`）与清退退役契约*：任何引入或升级的工作台插件必须通过能力域唯一、前端槽位/浮层/品牌正交、JupyterHub 子路径与 WSS 同源适配、AI 工具/技能/预设零矛盾、100% 纯离线零公网、清单结构化声明六维审查（见 [customization.md](../agents/customization.md) 第六节），并在 `deploy/plugins-manifest.json` 完整声明 `capability_domain`、`surfaces` 与 `conflicts_resolved` 接受 `repo-check.py` 与契约单测校验；已彻底清退 7 款公网依赖或冗余插件（`dsh-office-kit`、`dsh-deepread`、`dsh-markdown-editor-typora`、`dsh-notify-me`、`dsh-drawai`、`dsh-file-review`、`dsh-agent-compare`）写入 `retired_builtin_ids`，并在 `admin-patch.mjs` / `presets.mjs` 中同步关停上游冗余 `office-kit`、`skill-office`、`tool-office`、`tool-plugin-manager`、`tool-schedule`、`message-feedback` 与 `command-feedback`；`market-publish.py` 比对 `.tgz` 内容 SHA-1 保证同版本号补丁制品必重发至内网 Verdaccio。
  - **我的工坊与申请审核上架**：整页双栏防丢稿编辑器支持「一句话 AI 自动生成岗位配置」、上传个人复合技能、登记受控出站范围内的远程扩展工具连接器（口令式请求头单向保存不回显）与必选组织可见范围发起共享上架申请。

### 4. 纯个人多级层级资料库与 Univer 在线办公编辑（零重复编辑器、零商业水印、零协同噪音）

- **彻底收敛资料库职责，关停内核旧 Office 三件套，统一归口 Univer 预览即编辑一体引擎**：
  - 彻底下线 `onlyoffice/documentserver` 容器、外置 `dsh-office-kit`、团队共享空间以及平台在 `dsh-web-library` 内自研的简易富文本/表格页内编辑器，并在 `admin-patch.mjs` 与 `presets.mjs` 中同步禁用 `@deepseek-ai/dsh` 内核冗余的 `office-kit`、`skill-office` 与 `tool-office`，确保员工端预览编辑与大模型办公工具 100% 唯一归口至内网去水印同源定制包 **`dsh-univer-office@0.6.2`**。
- **多级文件夹树 + 全库/目录/文件三级问答 + Univer 预览编辑一体与非办公轻量预览**：
  - **与 `/home/dsh/工作空间` 实时同源映射（按已启用数字员工实建专属目录）**：左侧目录树与右侧工作空间文件树自动实建并同步每位已启用数字员工的一级目录（各 `<数字员工名称>/`、`通用助手/`、`个人上传与笔记/`，散落无主件定时归 `待整理/`，无 `YYYY-MM` 日期层）以及员工自主创建的任意深度业务子文件夹，工作空间内一切正常文件（含 `AGENTS.md`、`.log`）均可正常访问；若同目录同时存在标准交付物 `<名>.<xlsx|docx|pptx>` 与底层 `<名>.univer`，资料库列表自动隐藏底层 `.univer` 仅展示标准办公文件；
  - **全套个人文件治理与一键范围提问**：支持在任意层级**新建子文件夹、批量拖拽上传、移动文件夹路径、重命名、下载、删除、一键整理、全文/文件名检索**；支持在「全部资料」一键发起 **「基于全库提问」**、在任意文件夹一键发起 **「基于本目录提问」**、在具体文档一键 **「在对话中引用」** 或 **「带入对话起草加工」**；
  - **Univer 零水印预览即编辑一体 + 自动防抖回存原文件**：`dsh-univer-office@0.6.2` 通过 `priority: "extension"` 的 `sidebarRightTabs` 独家接管 **`.xlsx / .csv / .tsv / .docx / .pptx / .univer`**；从资料库、右侧文件树或对话链接点击任意上述文件，均直接在右侧栏以满幅嵌入态打开零水印 Univer 画布（底层在隐藏目录 `.univer-office-cache/` 自动透明桥接，检测单元 `headRev` 变更后 `1.2s` 自动防抖导出回写原 `.xlsx/.csv/.tsv/.docx/.pptx`，顶栏实时展示「已自动保存」与「重新加载」）；AI 在对话中新建或修改办公文档统一经 Univer 工作树审阅并产出/回写标准 `.xlsx / .docx / .pptx`；`.pdf / .md / .txt / 图片 / 代码` 等非办公文件继续由 DSH 原生 `ui-sidebar-documentpreview` 秒开预览。

### 5. 唯一模型网关、双模受控出站代理与受控浏览器「登录页暂停实时交互手登」

- **唯一模型主备池与双模受控出站代理（`egress-proxy`）**：员工端隐藏模型选择器，后台维护 `dsh-default` 主备上游热切；实例容器 `iptables` 默认拒绝直连外网，统一经 `egress-proxy:3128` 实现 **0 秒免重启切换「默认放行模式」与「严格白名单模式」**。
- **网页自动操作、零口令存储与登录页暂停人工交互接管契约**：
  - **零口令存储铁律**：平台数据库与后端彻底移除一切用户 ISC 或业务系统账号密码存储与代填接口（清零 `/api/me/vault/*`、`/api/instance/vault/autofill` 与 `DSH_VAULT_GATE_KEY`）；
  - **容器内持久浏览器会话（Persistent Profile）**：实例内受控无头 Chromium 固定挂载本人专属持久会话目录 `/home/dsh/.dsh/browser-profile`，业务系统登录成功后的 Cookie / SessionStorage 自然留存于本人隔离容器卷内，会话有效期内跨对话免重复登录；
  - **强制阻断反控平台管理后台与防级联超时**：硬性拦截受控浏览器访问 `/services/platform/ops`、`/api/admin/*`、`/hub/admin`；单次工具超时收敛至约 `22s`，超时但进程存活严禁强杀重启 Chromium；
  - **登录页自动识别暂停 + 右侧面板实时交互手登接管**：
    1. 当 `browser-gate.mjs` 在导航或操作后检测到当前页面处于登录拦截态（URL 命中 `login` / `sso` / `oauth` / `authorize` / `cas` 登录特征或页面存在可见 `<input type="password">` 密码框）时，立即将状态置为 `waiting_user_login`，暂停后续自动化步骤并向智能体返回明确的中文等待提示（「已打开目标系统登录页并暂停自动操作，请用户在右侧『网页操作』面板中手动完成登录后继续」），同时禁止 `browser_evaluate` 读取登录页 DOM；
    2. 右侧栏「网页操作」面板（`LivePanel.jsx`）检测到 `waiting_user_login` 状态时，自动切换为 **CDP 实时交互投屏模式**：醒目提示「检测到登录页面，请直接在下方画面中点击输入账号密码或扫码登录」，通过实例本机受控接口（`/api/dsh-web-browser/interact/*`）实时流式展示当前画面并将员工的鼠标点击、滚轮与键盘输入直接转发至本容器 Chromium 内核（**全程仅在员工浏览器与本人实例容器间传输，绝不记录任何按键日志、绝不经过平台后端数据库或大模型上下文**）；
    3. 员工完成登录并看到进入业务主界面后，点击面板顶部的 **「我已登录，继续任务」** 按钮（`POST /api/dsh-web-browser/interact/resume`），面板立即切回安全的**只读红框关键帧审计模式**，并**自动提交对话续跑请求**（无需员工再回输入框敲击回车），智能体无缝继续执行后续网页操作。

### 6. 运营管理台（`/services/platform/ops`）四大高内聚治理模块

- 仅 `platform-admin`（且限浏览器同源会话）可访问，禁止吊销自身管理员权限，顶栏常驻系统服务健康状态胶囊（实时探测 `platform-db` / `hub` / `model-gateway` / `verdaccio` / `pypi` / `ISC` 及已注册业务场景服务，容器日志统一展示北京时间）；移除原第 4 模块「知识与模板治理」，收敛为**四大直观模块**：
  1. **运营概览**：采用率核心指标、热门数字员工与部门活跃排行、管理员快捷向导与全中文管理动态；
  2. **组织与成员**：含 **`成员与实例` | `平台准入范围` | `运行配额`** 三子页签——支持 ISC 四级组织树去重筛选、管理员授权、停用/恢复账号、停止实例、**单用户「常驻保活」（`keep_alive`）开关**，以及 `scoped` / `all` 双模平台准入配置；
  3. **应用与能力中心（5 类用途 × 2 种装载形式统一插件治理）**：按 **`业务应用` | `官方数字员工` | `技能` | `扩展工具连接器` | `工作台插件` | `内网软件源` | `审核与合规巡检`** 7 栏治理（前 5 栏与员工端工具箱 1:1 对齐）；顶栏按钮随当前标签页清爽联动——声明式三类（数字员工、三态技能［纯规范/参考模板/复合脚本，兼容 `.md/.zip/.tgz`］、连接器［支持远程 HTTP 在线测通预览工具列表与单向掩码 Header］）提供本栏专属 **`+ 新建…`** 与行内 **`编辑`**，工程制品统一收敛至唯一 **`导入标准包 (.tgz)`**（按 `package.json` 自动识别归类并跳转，含 `service/` 自动起容器探活），内网软件源与审核巡检页顶栏仅保留 **`刷新`**；
  4. **模型、联网与审计**：唯一逻辑模型主备在线拨测与热切换、双模受控出站策略 0 秒切换与一键连通性拨测（内联一键预填加白）、**公共服务与外部接入治理（6 大标准服务域在线目录墙、后端多节点池配置、带服务 `scopes` 分权的开放调用密钥签发与一键逻辑数据备份导出）**、全中文静态合规审计与会话图文轨迹回放。

### 7. 底座公共能力开放网关（`/api/open/v1/*`）、三合一内网软件源与五子栈弹性集群架构

- **「瘦个人工作台实例 + 无状态弹性公共服务池」职责分层与统一开放网关（`deploy/platform/app/open_gateway.py`）**：
  - **瘦个人实例边界（`DSH_INSTANCE_MEM_LIMIT=3g`）**：员工个人容器仅保留与本人强状态绑定的核心组件（DSH 工作台与个人资料库、Univer 0.6.2 在线办公画布、带个人持久 Cookie 的受控 Chromium 浏览器、基础 Python/Node 脚本解释器及轻量 `7z/poppler/qpdf` 工具），**彻底剥离 LibreOffice 与 OpenJDK 等 `1.5GB+` 重型无状态运行套件**；实例内通过宿主内存隔离令牌回环代理（`127.0.0.1:18935`）与内置 `dsh-open` CLI 免配密钥直连平台公共服务网关（`JUPYTERHUB_API_TOKEN` 绝不暴露给子进程）。
  - **单一根地址与双协议同构（REST + 按服务分路 MCP）**：对外统一收口于 `/services/platform/api/open/v1/*`（容器内网同构直连 `http://platform:8000/api/open/v1/*`），提供 `GET /api/open/v1/catalog` 在线服务活字典，按 **`idp`（组织人员名录）、`llm`（唯一大模型网关）、`automation`（实例自动唤醒与会话续跑）、`doc`（通用文档转换/PDF高清转图/结构化正文表格抽取/RAR·7z·ZIP安全解压）、`vision`（视觉/OCR 标准预留域）、`speech`（语音 ASR/TTS 标准预留域）** 六大域及动态注册扩展服务 `<service_id>` 组织；每一服务天然成对提供代码调用口 `/api/open/v1/<service_id>/<action>` 与智能体独立插头 `POST /api/open/v1/<service_id>/mcp`（另配按需组合口 `POST /api/open/v1/mcp?services=doc,idp`），内置多后端节点池（Upstream Pool）最少在途连接负载均衡与故障自动摘除。
  - **独立无状态文档公共服务容器（`deploy/doc-service/`）**：以非特权普通用户运行精简无头 LibreOffice、含 RAR4/RAR5 解码的 `7zip + p7zip-rar`、`poppler-utils` 及无头 OpenJDK 17（`java.desktop` AWT），内置并发信号量排队（`DSH_DOC_MAX_CONCURRENCY`）、文件大小上限（`DSH_DOC_MAX_FILE_MB`）、子进程组超时强杀与瞬态目录 `finally` 物理清零（**零业务文件留存**），提供 `/v1/convert`（含 `png_pages` 逐页光栅化）、`/v1/extract`（支持旧版 `.doc/.xls/.ppt` 自动转后抽取 Markdown 与表格 JSON）、`/v1/archive/list` 与 `/v1/archive/extract`（流式防炸弹限额提取）。
  - **三类调用方统一验票与 `scopes` 最小权限分权**：① Web 实例容器内凭实例内置身份免配直调无状态计算服务；② 已注册业务应用后端（`dsh-svc-*`）默认拥有 `idp + doc` 权限；③ 外部系统、人工脚本与办公机本地智能体使用 `/ops` 签发的单向哈希密钥 `ak-...`，按勾选的 `scopes`（如仅 `["doc"]` 或 `["idp","doc"]`）严格验权并逐笔写入 `open_api_call` 审计流水。
- **三合一纯手动托管离线软件源**：
  - 维持 `Python (pip)`（`/pypi/simple/`，`pypi:8080` 只读 + `:8081` 内网受控写，预置 40 款双 ABI 黄金标准 Python 轮子闭包）、`Node (npm)`（`/npm/` 只读反代 `verdaccio:4873` + `market-bot` 受控写，隐藏 `@deepseek-ai/*` 与 DSH 插件包，预置 `@dsh-web/ui` 与 16 款前端及宿主文档/图像黄金主包［含 `jszip@3.10.1`、`@xmldom/xmldom@0.9.12`、`pdfjs-dist@6.2.108`、`@napi-rs/canvas@1.0.8`、`sharp@0.35.4` 及 Linux x64 原生二进制子包］）及 `通用驱动与离线工具库`（`/artifacts/{category}/{filename}`），配齐数据库底层 C 动态库与缺包需求申请闭环；源地址默认跟随访问地址并支持 `DSH_MIRROR_PUBLIC_ORIGIN` 覆盖。
- **五子栈解耦集群编排与多节点员工池自动负载均衡（`deploy/stacks/` · `DSH_DOCKER_HOSTS`）**：
  - 按故障域与扩缩容边界拆分为五个独立子栈：
    1. **`deploy/stacks/01-data/`**：`platform-db`（PostgreSQL 业务与组织审计主库）；
    2. **`deploy/stacks/02-mirrors/`**：`pypi` + `verdaccio`（三合一离线软件与插件源）；
    3. **`deploy/stacks/03-llm-gateway/`**：`model-gateway` + `litellm-db`（唯一模型路由网关与虚拟密钥库）；
    4. **`deploy/stacks/04-core/`**：`hub` + `platform` + `egress-proxy` + `doc-service`（及联调可选 `mock-isc`；支持 `DSH_*_BIND/PORT` 跨机监听变量、`DSH_DOC_SERVICE_URLS` 多副本公共文档计算池与 **`DSH_DOCKER_HOSTS` 多 Worker 节点员工容器池按最少负载自动派单**，`guardian.py` 同步支持跨多节点池执行状态监控、崩溃自愈与无头自动化任务）；
    5. **`deploy/stacks/05-worker/`**：轻量用户实例镜像 `dsh-web-instance` 构建与 `market-sync` 能力包发布同步（计算节点池）；
  - 提供 `deploy/dshctl.sh`（支持 `up / down / restart / status / logs [all|data|mirrors|llm|core|worker]` 及 `export / import`），并保留根级 `deploy/docker-compose.yml` 确保单机一键开发部署体验不变。
- **版本平滑数据导出与导入迁移工具（`deploy/migration-tool.py` + `/ops` 一键逻辑备份导出）**：
  - 支持命令行执行 `./dshctl.sh export <输出归档目录或.tar.gz>` 与 `./dshctl.sh import <归档路径>`，并在 `/ops → 模型、联网与审计 → 外部服务与数据迁移` 提供 **`GET /api/admin/backup/export` 浏览器一键下载逻辑数据备份包（`.tar.gz`）**，均产出含 `manifest.json`（Schema 版本号、导出时间、各表行数与文件 `SHA256` 校验和）的标准化迁移包，覆盖平台逻辑数据库核心状态及持久卷制品，实现跨版本重构或跨服务器拆栈迁移时历史数据无损平滑承接。

## 暂缓与范围外说明

- **在线收集表单与外部分享链接**：根据「先收敛把基础功能做实，后续再深化」原则，反馈池中的在线表单与跨人分享链接明确列为后续阶段规划，不在当前底座契约范围内。

## 修订记录

| 日期 | 决定 | 落点 |
| --- | --- | --- |
| 2026-11-19 ~ 11-24 | 1.0 阶段地基、ISC 四级组织同步、工具箱 ADR 0001、访问面分层 ADR 0002、轨迹级审计与僵尸表清零（0028–0030） | 历史提交 / ADR 0001–0002 |
| 2026-11-25 | **平台 2.0 架构拍板落档（ADR 0003）**：确立四大一级导航、同构数字员工 Preset、唯一模型入口与容器默认拒绝白名单 | 本文件 / GLOSSARY.md / ADR 0003 |
| 2026-11-26 | **青衡设计系统与去 AI 化深度重构落档（ADR 0004）**：建立共享设计系统 `@dsh-web/ui` 与密度分层，清退 Emoji 与技术黑话，工坊改为整页防丢稿编辑器 | 本文件 / GLOSSARY.md / ADR 0004 |
| 2026-11-27 ~ 11-28 | **全栈 `.tgz` 一键部署、双模受控出站代理（`egress-proxy`）、双模平台准入门禁与业务应用免重启热挂载** | 本文件 / ADR 0005 / docs/architecture.md |
| 2026-11-29 | **个人账户工号展示、网页自动操作防级联超时（`~22s` 存活不强杀）与三合一内网软件与依赖源中心（`pip + npm + artifacts`）落档** | 本文件 / docs/deployment.md / docs/scenario-onboarding.md |
| 2026-11-30（上午） | **离线源缓存防重拉、青衡深色样式单例升级、正式版手册体系与第一轮僵尸代码清零** | 本文件 / docs/manual.md / docs/DSH平台快速上手与常见问答.md |
| 2026-11-30（收敛定版 ADR 0006） | **基础功能收敛做实、登录页暂停交互手登与五子栈集群拆分**：① 重写 `dsh-web-recover.mjs`、默认 `8h` 空闲回收与跨服务续期，新增 `/ops` 单用户 **「常驻保活」（`keep_alive`）** 与 **`POST /api/automation/trigger`** 外部自动唤醒接口；② 外观偏好移除「跟随系统」，仅留 **「浅色 \| 深色」**；③ **下线 `OnlyOffice` 容器与共享团队知识库**（`/ops` 收敛为四大模块），「资料库」合一 `/home/dsh/工作空间` 升级为**按数字员工自动建夹（无 `YYYY-MM`）+ 定时归整的纯个人多级层级资料库**，「平台使用帮助」转为全员默认开启内置技能 **`skill-platform-help`**；④ **清零口令凭据保险箱**，受控浏览器采用个人持久会话目录并在命中登录页时自动暂停、右侧 `LivePanel` 切换为 **CDP 实时交互投屏手登模式**；⑤ 拆分为 `01-data ~ 05-worker` **五子栈解耦集群**（`deploy/dshctl.sh`）并配套 **`deploy/migration-tool.py`** 无损数据导出/导入工具 | 本文件 / GLOSSARY.md / [ADR 0006](../adr/0006-foundation-convergence-personal-library-and-five-stack-cluster.md) / docs/architecture.md / docs/deployment.md / docs/plugins.md / docs/agents/customization.md |
| 2026-12-01（动线合一与稳定性根治） | **资料库与文档单人看改合一、全库问答动线收敛与网络断流三项根治**：① **网络稳定性根治**——`start.sh` 引入核心服务动态 DNS 防火墙刷新链 `DSH_CORE_OUT`（根治子栈重启换 IP 失联），实例代理持久化 `cookie_secret` 并支持多状态 `oauth-state` 池、Hub OAuth 令牌对齐长会话、`dsh-web-recover.mjs` 改 `redirect: 'manual'` 根治 `403 oauth state` 并发断流；② **资料库与在线文档彻底合一（零协同、零商业水印、零预览编辑两步跳转）**——退役 `dsh-univer-office`，资料库主视图与对话右侧栏（经 `ctx.documentPreviews.register`）共用同一套纯开源单人一步「即看即改」视图（`.md` Tiptap 富文本、`.xlsx/.csv` 多工作表表格与公式编辑、`.docx` 富文本编辑回写、文本直改、`.pptx/.pdf/图片` 原位查看）；③ **一事一唯一动线与渐进式输入框**——底栏明面提供 `上传文件` · `资料库`（支持 **全量个人资料库 / 指定文件夹 / 多选具体文件**）· `网页操作` · `技能与工具`，保留 `+`、`/`、`@` 极客快捷键，将 `dsh-genui`、`dsh-markdown-editor-typora`、`dsh-file-review` 移入能力广场按需启用（默认开启收敛为 4 款零干扰基础件），浏览器手登后点击「我已登录，继续任务」自动发送续跑 | 本文件 / GLOSSARY.md / [ADR 0006](../adr/0006-foundation-convergence-personal-library-and-five-stack-cluster.md) / docs/architecture.md / docs/plugins.md / docs/agents/customization.md |
| 2026-12-01（渝电光明定版与真实能力净化） | **全站品牌焕新「渝电光明」（含专属 CQ 矢量徽标）、统一插件双轴抽象（5 类用途 × 2 种装载形式）、凑数项清零切换真实工具矩阵、技能全链路打通与软件源折叠接入说明**：① 全站产品名统一为 **「渝电光明」** 并全端挂载青衡绿 **`CQ` 矢量品牌徽标**；② 确立 **「5 类业务用途 × 2 种装载形式（在线可视化配置 + 唯一 `导入标准包 (.tgz)` 自动分流）」** 统一插件模型，后台拆分为 7 栏与员工端 1:1 对齐，技能完整支持纯规范/模板资料/复合脚本三态（`.md/.zip/.tgz`），补齐连接器后台直建、单向掩码 Header、一键在线测通预览工具列表与行内编辑，以及数字员工关联连接器勾选；③ 清退原 8 名空壳专员与 `/mcp-demo`，换装 **4 位真工具链数字员工 + 4 项内置技能 + 4 款官方开源本地 MCP 连接器 + 15 款 DSH 插件（含 `dsh-office-kit@0.4.8`）**；④ 打通上架/授权到工具箱焦点自动同步与一键「去对话使用」全链路；⑤ 内网软件源顶部改为默认折叠 **「接入说明」** 并支持 `DSH_MIRROR_PUBLIC_ORIGIN` 固定 `IP:Port` 覆盖 | 本文件 / GLOSSARY.md / docs/architecture.md / docs/deployment.md / docs/plugins.md / docs/agents/customization.md |
| 2026-12-01（原生体验归位与通用默认开启） | **通用能力默认开启策略、工作空间全开放与数字员工实建目录、外部自动化接入密钥与会话恢复、五子栈真跨机寻址闭环**：① 确立 **「通用基础能力全部默认开启、仅业务强相关或专项插件按需开启」** 策略；② 撤除 `dsh-web-library` 对 `AGENTS.md/.log` 的误拦截与对 `documentPreviews` 的自研预览劫持，按已启用数字员工幂等实建专属目录；③ `/ops` 新增外部自动化独立接入密钥管理与一键逻辑数据备份导出，`POST /api/automation/trigger` 支持传 `session_id` 恢复续跑会话；④ 补齐 `04-core` 服务跨机绑定端口与 `DSH_INSTANCE_*` 远程 Worker 回连寻址闭环 | 本文件 / GLOSSARY.md / [ADR 0006](../adr/0006-foundation-convergence-personal-library-and-five-stack-cluster.md) / docs/architecture.md / docs/deployment.md / docs/plugins.md / docs/agents/customization.md |
| 2026-12-01（纯内网插件收敛、Univer 0.6.2 去水印接入与可视化增强） | **零公网零冗余 10 插件矩阵、接入同事去水印同源版 `dsh-univer-office@0.6.2`、隐藏底栏 `✨` 档位按钮并增强对话可读性、精简资料库移除自研页内编辑器**：① 清退 7 款含公网依赖或冗余插件（`dsh-office-kit`、`dsh-deepread`、`dsh-markdown-editor-typora`、`dsh-notify-me`、`dsh-drawai`、`dsh-file-review`、`dsh-agent-compare`），沉淀为 **10 款纯离线工作台插件（8 默认开启 + 2 专项按需开启）**，并在构建期对 `gongwen-skill` 执行 `netcheck.py`/`update_cmds.py` 纯离线净化；② 接入内网去水印同源定制包 **`dsh-univer-office@0.6.2`**（`deploy/instance/vendor-plugins/dsh-univer-office-0.6.2.tgz`，JupyterHub `/user/<username>` 子路径适配 HTTP/WS/静态资源、禁用遥测、对接 `/usr/bin/chromium`），同步物理删除 `dsh-web-library` 自研 `DocumentPage`/`RichMarkdownEditor`/`SpreadsheetEditor` 与 `start.sh` 旧版 `dsh-office-kit` 环境初始化；③ 新增纯离线 **`dsh-md-plus@0.6.2`**（Mermaid SVG 缩放/导出、折叠长表与语义卡片）；④ 将 **`dsh-genui@0.3.4`** 默认调为 **全量（`plus`）**、强制隐藏底栏费解的 `✨` 按钮，并在 `dsh-web-nav` 「设置 → 偏好设置」新增直白 **「对话可视化卡片」** 配置行 | 本文件 / GLOSSARY.md / [ADR 0006](../adr/0006-foundation-convergence-personal-library-and-five-stack-cluster.md) / docs/architecture.md / docs/plugins.md / docs/agents/customization.md |
| 2026-12-01（全量插件防撞车治理与六维门禁落档） | **三层插件全面正交治理、消除隐蔽碰撞并建立 `P-CHECK-1 ~ P-CHECK-6` 自动门禁**：① 确立 **「插件准入与防撞车六维审查规约（`P-CHECK-1 ~ P-CHECK-6`）」**，在 `deploy/plugins-manifest.json` 为全部 11 款插件登记唯一 `capability_domain`、`surfaces`（槽位/路由/子路径模式/工具/命令）与 `conflicts_resolved`，并由 `tools/repo-check.py` 与 `test_contracts.py` 强制校验；② 源头消解跨插件碰撞——剥离 `gongwen-skill` 私注 `gongwen-writing` 野生预设并全量离线化剩余公网调用、将 `dsh-plugin-share-image` 导出长图与弹窗小鲸鱼水印替换为「渝电光明」青衡品牌印记、为 `meow-memory` 预设 `promptLang: zh` 与 `privacy.enabled: true` 消除首轮容器路径裸露与停用设置页轮询、屏蔽 `dsh-md-plus` 右下角高 `z-index` 常驻悬浮齿轮防遮挡右侧栏、替换 `dsh-genui` 示例外链图床为离线内联占位图、收敛 `dsh-mask` 还原目录至工作空间可访问路径，并同步关停上游残留 `tool-plugin-manager`、`tool-schedule`、`message-feedback` 与 `command-feedback` | 本文件 / AGENTS.md / docs/agents/customization.md / docs/plugins.md / docs/scenario-onboarding.md / deploy/plugins-manifest.json / tools/repo-check.py |
| 2026-12-02（通用离线文档运行时与宿主黄金 npm 包补齐） | **补齐跨场景通用离线文档处理运行时（`/opt/dsh-runtime`）、5 款宿主文档与图像黄金 npm 包及宿主型 `business-app` 热装载防护**：① 补齐无头 LibreOffice（`libreoffice-*-nogui`）、完整 `.rar/.7z/.zip` 解压（Bookworm `non-free` `7zip` + `p7zip-rar`）、无头 Java 17（`openjdk-17-jre-headless` 含 `java.desktop` AWT 渲染）及 `DSH_DOC_RUNTIME_DIR=/opt/dsh-runtime` 同构寻址契约；② 内网离线 `verdaccio` 黄金包新增 `jszip@3.10.1`、`@xmldom/xmldom@0.9.12`、`pdfjs-dist@6.2.108`、`@napi-rs/canvas@1.0.8`、`sharp@0.35.4` 及 Linux x64 原生二进制闭包；③ 加固 `/ops` 导入与 `hotAppsManager` 对含 `cordis.patch.yml + host.js` 宿主型业务应用的 `peerDependencies` 离线清洗、未重启实例引导及 React 错误边界保护 | 本文件 / docs/scenario-onboarding.md / docs/plugins.md / docs/manual.md / deploy/plugins-manifest.json / deploy/instance/community-bundles.py / deploy/platform/app/mirrors.py |
| 2026-12-02（统一开放公共能力网关、瘦个人实例与多节点池弹性架构） | **确立「轻员工单容器 + 弹性无状态公共服务网关 + 多 Worker 节点池自动调度」长期架构，并落地全仓复用优先禁造轮子铁律**：① **员工单容器瘦身（`DSH_INSTANCE_MEM_LIMIT=3g`）**——将重型无状态 LibreOffice 与 OpenJDK 17 彻底移入独立无状态公共容器 `deploy/doc-service/`（复用上游 LibreOffice Headless、7-Zip RAR、PyMuPDF 与 pdfplumber，信号量并发护栏、超时强杀与 `finally:` 零业务文件留存），用户实例仅保留工作台、Univer 0.6.2、持久会话 Chromium、轻量 `7z/poppler/qpdf` 及本机内存隔离令牌回环代理（`127.0.0.1:18935`）+ `dsh-open` CLI + `/opt/dsh-runtime/office/program/soffice` 透明远端桥接；② **统一开放公共能力网关（`/api/open/v1/*`）**——面向 Web 实例、外部业务后端/脚本与本地 PC 智能体统一提供 `idp`、`llm`、`automation`、`doc`、`vision`（标准 OCR 预留/插拔）、`speech`（标准 ASR/TTS 预留/插拔）及动态注册服务，支持多后端节点池 `least-inflight` 负载均衡、REST + 按域独立 MCP（`/api/open/v1/<service>/mcp`）双同构协议、`scopes` 分权 `ak-...` 密钥与 `/ops`「公共服务与外部接入」目录墙；③ **多节点池自动调度（`DSH_DOCKER_HOSTS`）**——升级 `IntranetSpawner` 与 `guardian.py` 支持多台 Worker 服务器实例亲和续连与最少在线实例自动择优创建 | 本文件 / GLOSSARY.md / AGENTS.md / docs/architecture.md / docs/deployment.md / docs/scenario-onboarding.md / docs/manual.md / deploy/doc-service/ / deploy/platform/app/open_gateway.py / deploy/hub/jupyterhub_config.py / deploy/hub/guardian.py |
| 2026-12-02（产品与架构总准则提炼落档） | **确立「统一语义层、渐进式披露（禁阉割）与开放健壮性」跨端跨场景设计准则**：跨桌面版、Web 版、独立业务工作台与各数字员工统一术语、工作空间目录与工具契约语义层；普通用户高频主路径与正式成果显眼直达，高阶底层文件、过程数据、细粒度控制与原生轨迹完整保留开放（不主动制造首屏噪音，严禁阉割能力或黑盒隐藏真实文件），并以原子写入、乐观锁、故障隔离与索引自愈保障开放健壮性 | 本文件 / AGENTS.md / docs/agents/engineering.md / docs/scenario-onboarding.md |
| 2026-12-02（业务应用随包原生数字员工 `dsh.digitalEmployee` 同源透出） | **补齐业务应用自带原生数字员工同源透出与撤权联动契约**：① `catalog.py` 解析 `.tgz` 时原样保留 `dsh.digitalEmployee` 于目录项 `spec.digitalEmployee` 下发至获权实例（并保留显式 `requiresHostBoot: true`）；② `dsh-web-market` 同步 `availableApps` 时，若实例已静态装载 `ctx.agentPresets.definitions.has(presetId)`，将其纳入 `PresetHotManager.getRoster()` 与 `activeEmployeeFolders`，且在 `nativePreset === true` 时仅登记 UI 名录元数据而不覆盖其专属 Cordis 工具树，部门撤权或下架时同步从首页卡片移除 | 本文件 / docs/plugins.md / docs/scenario-onboarding.md / deploy/platform/app/catalog.py / deploy/instance/plugins/dsh-web-market/ |
