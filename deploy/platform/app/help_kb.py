"""内置图文技能 `skill-platform-help`（「平台使用帮助」）、同源配图路由与《DSH平台快速上手与常见问答》单一事实源。

严守底座纯净边界：仅覆盖「渝电小信」平台通用底座能力（四大一级工作面、4 位内置工具型数字员工、4 项通用内置技能、
4 款官方开源本地连接器、10 款纯离线工作台插件［8 款通用默认开启（含去水印同源 Univer 0.6.2 办公编辑、
dsh-md-plus 流程图与排版增强、全量隐藏底栏按钮的 dsh-genui 图表看板）+ 2 款专项按需开启］、纯个人多级层级资料库
与 Univer 在线编辑及原生侧栏预览分工、全库/目录/文件三级问答、网页操作持久会话与
登录页暂停手登自动续跑、我的工坊、三合一离线内网软件源与运营管理台四大治理模块），不含任何垂直业务场景内容。
"""

from __future__ import annotations

import io
from pathlib import Path
import re

from fastapi import Request
from fastapi.responses import JSONResponse, Response

HELP_SKILL_ID = "skill-platform-help"
HELP_SKILL_TITLE = "平台使用帮助"
HELP_SKILL_DESC = (
    "「渝电小信」平台功能图文使用指南与常见问答，涵盖四大工作面、4 位工具型数字员工、个人多级资料库、"
    "Univer 办公在线编辑与原生侧栏预览、对话可视化图表配置、网页操作登录页暂停手动登录、工具箱 10 款纯离线插件与内网软件源。"
)

HELP_ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets" / "help"
_HELP_ASSET_NAME_RE = re.compile(r"^[a-zA-Z0-9._-]+\.png$")

# (asset_key, filename, caption)
HELP_IMAGE_SPECS: tuple[tuple[str, str, str], ...] = (
    (
        "home",
        "01_home_hero_and_nav.png",
        "图 1：「渝电小信」工作台首页、四大一级工作面与 4 位内置工具型数字员工引导词",
    ),
    (
        "chat",
        "02_chat_citation_and_tools.png",
        "图 2：对话底栏「上传文件 · 资料库 · 网页操作 · 技能与工具」与全库/目录/文件三级问答范围挂载",
    ),
    (
        "library",
        "03_library_personal_space.png",
        "图 3：个人多级层级资料库（按已启用数字员工实建专属目录与自由多级文件夹）",
    ),
    (
        "search",
        "04_library_nested_search.png",
        "图 4：个人资料库多级全文分块检索与一键带入对话引用",
    ),
    (
        "editor",
        "05_chat_employee_and_diff_review.png",
        "图 5：Univer 去水印办公在线编辑与对话右侧栏原生预览联动",
    ),
    (
        "browser_login",
        "06_browser_login_pause_handoff.png",
        "图 6：网页操作遇到登录页自动暂停并在右侧实时画布亲手完成登录",
    ),
    (
        "plugins",
        "07_toolbox_workbench_plugins.png",
        "图 7：工具箱「能力广场」五大分类与 10 款纯离线工作台插件开关",
    ),
    (
        "workshop",
        "08_workshop_ai_generator.png",
        "图 8：「我的工坊」整页双栏编辑器与一句话智能生成数字员工配置",
    ),
    (
        "mirrors",
        "09_mirrors_pip_multiselect.png",
        "图 9：三合一离线内网软件源分类检索、折叠接入说明与申请补充新包",
    ),
    (
        "ops",
        "10_ops_four_modules_overview.png",
        "图 10：运营管理台四大治理模块与底层核心服务健康状态巡检",
    ),
)

_IMG_MAP = {key: (fname, cap) for key, fname, cap in HELP_IMAGE_SPECS}

QUICKSTART_FAQS: tuple[tuple[str, str, str, str], ...] = (
    (
        "Q1：统一认证登录后提示「当前账号暂未开通平台使用权限」怎么办？",
        "平台启用了「按授权部门与人员准入」策略，当前账号所属组织尚未纳入准入范围。",
        "联系平台管理员进入「管理后台 → 组织与成员 → 平台准入范围」，勾选所在单位/部门子树（自动覆盖下属处室与班组）或将该账号加入「跨单位特批个人白名单」，保存后重新登录即可。",
        "home",
    ),
    (
        "Q2：在对话中上传的附件或让数字员工生成的 Word/Excel/PPT 文件保存在哪里？",
        "所有对话上传附件与智能体产出文档均自动归口沉淀至您本人的多级个人资料库（个人工作空间正常文件全开放访问）。",
        "打开左侧导航中的资料库（界面语言为 English 时，该入口显示为 Library），系统已为每位已启用的数字员工自动实建专属目录，连同「通用助手/」「个人上传与笔记/」「待整理/」分类存放，也可自由新建任意深度子目录。",
        "library",
    ),
    (
        "Q3：如何预览和在线编辑 Word/Excel/PPT 办公文档或查看 PDF/Markdown 文件？",
        "平台将办公文档预览与在线编辑统一归口至内网去水印同源定制版 `dsh-univer-office`（预览即编辑一体），非办公文件走右侧栏轻量秒开预览。",
        "在「资料库」、右侧文件树或对话链接中点击任意 `.xlsx / .csv / .tsv / .docx / .pptx / .univer` 文件，右侧栏直接满幅打开零水印 Univer 画布，浏览同时可直接修改内容并自动防抖保存回原文件；在对话中让数字员工新建或修改办公文档亦全程通过 Univer 实时展示并交付标准 `.xlsx/.docx/.pptx`；点击 `.pdf / .md / .txt / 图片` 则秒开原生右侧栏轻量预览。",
        "editor",
    ),
    (
        "Q4：为什么在资料库中点开 .html 文件不会直接执行网页脚本？",
        "根据内网前端同源安全隔离规范，工作台对静态 HTML 采取沙箱隔离保护以防跨站脚本风险。",
        "您可以下载该文件至本地浏览器查看完整交互效果，或在对话中通过 `@` 引用让数字员工读取并分析正文内容。",
        "library",
    ),
    (
        "Q5：使用「网页操作」访问内网业务系统遇到登录页时，需要把密码发在对话里吗？",
        "严禁在对话中输入任何账号密码，平台亦不存储业务系统口令，采用安全的「登录页自动暂停 + 本人实时手登」机制。",
        "当网页操作检测到登录页或密码框时会自动暂停，并在右侧「网页操作」面板弹出实时交互画面；请您直接在右侧画面中亲手输入账号密码或验证码完成登录，再点击上方「我已登录，继续任务」，系统将自动提交续跑指令继续执行，且登录态持久保存在个人专属浏览器目录中。",
        "browser_login",
    ),
    (
        "Q6：网页操作访问外部或内网目标网址时提示访问受阻怎么办？",
        "正式内网「严格白名单模式」默认拦截未登记域名，或目标站点触发了访问限制。",
        "若属联网白名单拦截，联系管理员在「管理后台 → 模型、联网与审计 → 联网访问控制」执行连通性测试并一键加入白名单（0 秒免重启即时生效）。",
        "ops",
    ),
    (
        "Q7：工作台外观主题与「对话可视化卡片」在哪里配置？",
        "工作台提供清晰的「浅色 / 深色」双主题，并将对话内联图表看板档位统一收口在个人偏好设置中（默认全量，不在聊天底栏堆叠多余按钮）。",
        "点击左下角个人姓名打开「设置 → 偏好设置」，可一键切换「浅色 | 深色」外观，并按需将「对话可视化卡片」在「全量 / 标准 / 精简 / 关闭」之间调整。",
        "home",
    ),
    (
        "Q8：工具箱 10 款纯离线工作台插件哪些默认开启？开启专项插件后如何生效？",
        "平台清退一切依赖公网或功能冗余的插件，遵循「纯离线、通用默认开启、专项按需开启」原则：8 款通用办公与对话可视化插件默认开启，2 款专项插件按需开启。",
        "在「工具箱 → 工作台插件」拨动所需的专项插件开关（国标公文格式修复、敏感个人信息前置脱敏护栏）后，点击顶部提示条「重启工作台立即生效」即可加载，历史对话与个人资料库文件完整保留。",
        "plugins",
    ),
    (
        "Q9：编写脚本或本地研发时找不到所需的 Python (pip) / Node (npm) 包或数据库驱动怎么办？",
        "内网环境统一由平台三合一内网软件源纯离线托管全部依赖。",
        "前往「工具箱 → 能力广场 → 内网软件源」点击「接入说明」复制本机配源命令，支持多选购物车合并安装；若尚未收录，点击右上角「+ 申请补充新包」填写包名版本与用途提交申请，管理员入库后即可免密拉取。",
        "mirrors",
    ),
    (
        "Q10：在「我的工坊」自建的好用数字员工、技能或连接器，怎样分享给本部门同事？",
        "个人工坊作品默认仅本人可见，组织共享需经可见范围核定与管理员审批。",
        "在「工具箱 → 我的工坊」打开目标作品点击右上角「申请上架」，勾选拟共享的组织子树范围提交申请；管理员在「应用与能力中心 → 审核与合规巡检」审批通过后即向目标部门开放，同事点击「去对话使用」即可一键挂载。",
        "workshop",
    ),
)


def _img_md(asset_key: str, mode: str = "platform_api", custom_alt: str = "") -> str:
    fname, default_cap = _IMG_MAP[asset_key]
    alt = custom_alt or default_cap
    if mode == "docs_rel":
        return f"![{alt}](../deploy/platform/assets/help/{fname})"
    return f"![{alt}](/services/platform/api/help/assets/{fname})"


def load_help_image_bytes(asset_key_or_filename: str) -> bytes:
    fname = _IMG_MAP[asset_key_or_filename][0] if asset_key_or_filename in _IMG_MAP else asset_key_or_filename
    path = HELP_ASSETS_DIR / fname
    if not path.is_file():
        raise FileNotFoundError(f"缺少平台帮助配图资源：{path}")
    return path.read_bytes()


EMPLOYEE_PHRASE_TOKEN = "__BUILTIN_EMPLOYEE_PHRASE__"


def apply_employee_roster(markdown: str, titles: list[str]) -> str:
    """把帮助文案里的员工名单占位换成能力清单的真实标题，避免写死人数。"""
    clean = [str(t).strip() for t in titles if str(t).strip()]
    if not clean:
        phrase = "内置工具型数字员工"
    else:
        named = "、".join(f"**{title}**" for title in clean)
        phrase = f"{len(clean)} 位内置工具型数字员工——{named}"
    return markdown.replace(EMPLOYEE_PHRASE_TOKEN, phrase)


def build_platform_help_skill_md() -> str:
    """构建内置技能 `skill-platform-help` 的完整 `SKILL.md`（内嵌同源 `/services/platform/api/help/assets/*.png` 图文指引）。"""
    faq_blocks = "\n\n".join(
        f"### {q}\n- **原因说明**：{why}\n- **解决方法**：{how}\n\n{_img_md(img_key, 'platform_api')}"
        for q, why, how, img_key in QUICKSTART_FAQS
    )
    return f"""---
name: {HELP_SKILL_ID}
description: {HELP_SKILL_DESC}
---

# 「渝电小信」平台使用帮助（官方图文指南）

当用户询问「渝电小信」平台底座的功能入口、内置数字员工与工具链、个人资料库目录管理、Univer 办公在线编辑与原生侧栏预览、对话可视化卡片配置、网页操作登录页手动登录、工具箱 10 款纯离线插件、我的工坊、内网软件源或管理后台操作方法时，请严格依据本指南分步作答，并在对应步骤下方原样保留配图 Markdown（`![图题](/services/platform/api/help/assets/<name>.png)`），切勿编造不存在的菜单或修改配图地址。

## 一、四大一级工作面、4 位内置工具型数字员工与双主题外观

1. **左侧四大核心工作面**：
   - **`+ 新会话`（对话工作台）**：新建对话首屏展示「通用助手」与全员默认开启的 **{EMPLOYEE_PHRASE_TOKEN}**；点选任一专员即自动预挂其绑定的确定性脚本技能与连接器，并动态展示 3 条可一键填入的典型任务引导词。界面语言为 English 时，左侧「资料库」显示为 Library，「工具箱」显示为 Toolbox。
   - **`资料库`（纯个人多级层级资料库）**：管理本人全部办公文档、对话上传附件与智能体产出文件，个人工作空间正常文件全开放访问，支持多级文件夹新建、拖拽归档与全文检索。
   - **`工具箱`**：整合组织级「能力广场」（数字员工、技能、扩展工具连接器、工作台插件、内网软件源）、**「服务中心」**（OpenAPI 3.1 正规接口手册与在线调试台）、个人自建「我的工坊」及 **「兼容性自测」**（扩展包零副作用离线体检）。通用助手是系统助手，在能力广场数字员工列表中与其他专员一并可见。界面语言为 English 时，左侧「工具箱」显示为 Toolbox。
   - **已授权业务应用**：管理员按 ISC 组织子树授权的独立业务应用自动热挂载在左侧导航栏，免重启即点即用。
2. **全员默认开启的内置技能与本地连接器底座**：
   - **4 项通用内置技能（全部默认开启）**：平台使用帮助、Excel 双表对账与异常稽核、Word 修订比对与合同金额核验、PDF 表格提取与拆并工具箱；
   - **4 款官方开源本地连接器（全部默认开启）**：PDF 分页精读连接器、SQLite 数据分析连接器、网页正文速抓连接器、精准时间与工期连接器。
3. **个人设置、浅色/深色主题与对话可视化卡片**：点击左下角个人姓名可查看实名工号与部门信息，在「设置 → 偏好设置」中切换 **`浅色 | 深色`** 外观主题，并按需调整 **「对话可视化卡片」**（默认 **全量**，可选全量/标准/精简/关闭），或在「设置 → 账户」中一键重启个人工作台（平台管理员旁设「管理后台」入口）。

{_img_md("home", "platform_api", "工作台首页、左侧主导航与 4 位内置工具型数字员工")}

## 二、对话上传、全量资料库问答范围与网页操作（登录页暂停实时手登）

1. **上传文件与三级资料库问答范围**：点击输入框底栏 **`上传文件`** 可一键选取本机文档存入资料库「个人上传与笔记」并关联至当前对话；点击 **`资料库`** 可一键选择 **「全量个人资料库」**、按文件夹限定范围或勾选多份具体文件（高阶用户亦可直接键入 `@` 检索文件或 `/` 调用指令）；底栏可按需点亮 **`网页操作`** 或在 **`技能与工具`** 中选用扩展能力。
2. **网页操作持久会话与登录页手动登录**：
   - 平台为每位员工维护独立持久的个人浏览器会话目录，**严禁在对话中输入账号密码**；
   - 当网页操作遇到统一认证或业务系统登录页（含密码输入框）时，将自动暂停自动化步骤并在右侧 **「网页操作」** 面板展示琥珀色提示与实时交互画布；
   - 请您直接在右侧画布中亲手输入账号、口令或验证码完成登录，随后点击 **`我已登录，继续任务`**，系统将自动发送续跑请求接续执行网页任务，且已登录会话跨轮次持久保留。

{_img_md("chat", "platform_api", "对话输入框问答范围条带与底栏主入口")}

{_img_md("browser_login", "platform_api", "网页操作遇到登录页自动暂停并在右侧实时画布手动登录")}

## 三、个人多级层级资料库、Univer 在线编辑与原生侧栏预览

1. **按已启用数字员工自动实建专属目录与多级文件夹管理**：
   - 个人资料库自动为每位已启用的数字员工幂等实建同名专属目录（如 **`表格对账与数据专员/`**、**`合同与制度审校专员/`**、**`门户采编与调研专员/`**、**`公文与汇报成稿专员/`**），配合 **`通用助手/`**（通用对话产出）、**`个人上传与笔记/`**（手动上传资料）与 **`待整理/`**（散落无主文件定时或一键归整）构成清晰层级，个人工作空间内一切正常文件均全开放访问；
   - 支持任意深度子文件夹新建、拖拽上传、重命名、移动、下载、全文分块检索及顶栏一键 **「基于全库提问 / 基于本目录提问」**，所有检索索引严格按本人账号物理隔离。
2. **Univer 零水印办公预览即编辑一体与非办公轻量预览**：
   - **办公文档预览即编辑一体（自动防抖回写原文件）**：默认开启内网去水印同源定制版 **`dsh-univer-office`** 套件，独家接管 `.xlsx / .csv / .tsv / .docx / .pptx / .univer`——无论在资料库、右侧文件树还是对话链接点开，均直接在右侧栏满幅打开零水印 Univer 画布，浏览同时可就地修改并自动防抖保存回原文件；数字员工新建或修改办公文档亦统一产出标准 `.xlsx / .docx / .pptx`；
   - **非办公文件轻量预览与旧版 Office 安全预览转换**：点击 `.pdf / .md / .txt / 图片 / 代码` 直接通过 DSH 原生右侧栏秒开预览；针对历史 `.doc / .xls / .ppt` 二进制文件支持原件零篡改 PDF 保真预览及一键另存为可编辑 `.docx / .xlsx / .pptx`。

{_img_md("library", "platform_api", "个人多级层级资料库专属目录实建与分类归口")}

{_img_md("search", "platform_api", "个人资料库多级全文检索与一键引用")}

{_img_md("editor", "platform_api", "Univer 办公在线编辑与对话右侧栏原生预览联动")}

## 四、工具箱：10 款纯离线工作台插件、我的工坊与三合一内网软件源

1. **10 款纯离线工作台插件（零公网依赖、零功能冗余，8 款通用默认开启 + 2 款专项按需开启）**：
   - **8 款默认开启**：**Univer 全功能办公文档在线编辑套件（`dsh-univer-office`，内网去水印同源版）**、**对话排版增强与流程图直渲（`dsh-md-plus`，内联 Mermaid 缩放导出、长表折叠与语义卡片）**、**对话内联交互图表看板（`dsh-genui`，默认全量且在偏好设置可调）**、动态刷新会话标题、跨历史会话检索、历史消息编辑与回滚、对话勾选导出分享长图、跨会话个人长期记忆（`meow-memory`）；
   - **2 款按需开启**：国标公文格式修复与修订留痕（`gongwen-skill`，GB/T 9704 纯离线净化版）、敏感个人信息前置脱敏护栏（`dsh-mask`）（切换开关后点击顶部「重启工作台立即生效」即可加载）；技能与连接器支持一键 **「去对话使用」** 自动跳回对话挂载。
2. **我的工坊**：支持一句话智能生成专属数字员工岗位配置、导入三态技能（纯规范 `.md` / 模板资料 `.zip` / 复合脚本）与配置受控连接器，并可点击「申请上架」指定组织范围共享。
3. **三合一内网软件源**：涵盖 `Python (pip)`、`Node (npm)` 与 `驱动与工具包` 三大离线生态，点击工具栏 **「接入说明」** 可展开本机配源命令，支持多包勾选合并拉取及右上角 **`+ 申请补充新包`**。

{_img_md("plugins", "platform_api", "工具箱能力广场与 10 款纯离线工作台插件开关")}

{_img_md("workshop", "platform_api", "我的工坊整页编辑器与一句话智能生成配置")}

{_img_md("mirrors", "platform_api", "三合一内网软件源多选拉取与申请补充新包")}

## 五、运营管理台（/ops）四大模块与常见排障 FAQ

具备 `platform-admin` 权限的管理员在 `/services/platform/ops` 通过国网风格四大模块完成日常治理：
1. **数据看板**：查看活跃成员数、运行实例数、今日会话、热门数字员工排行、算力统计与管理动态，支持一键回收闲置实例（自动跳过常驻保活成员）。
2. **运营管控**：统管业务应用、数字员工（含随包原生预设）、技能、连接器与工作台插件，支持顶栏 **`导入标准包 (.tgz)`** 与 **7 项离线兼容性预检**；管理开放公共能力纯透传服务池、`ak-...` 分权密钥、**服务中心（OpenAPI 3.1 接口手册）**及多节点加权模型路由池（支持自定义鉴权请求头与主备热切）。
3. **运维监控**：免命令行在线查看核心控制面、托管应用与个人工作台容器脱敏日志，支持一键导出脱敏诊断包（`.zip`）与一键重置成员黄金插件环境；0 秒切换联网安全围栏模式，查阅全中文合规审计流水与网页操作关键帧回放。
4. **基础管控**：基于 ISC 四级组织树管理成员与实例、网页一键导入 Excel/CSV 组织花名册、设置单用户 **「常驻保活」** 开关、配置平台准入范围与配额（默认 2 小时空闲回收），并统一治理三合一离线软件源与逻辑数据备份导出。

{faq_blocks}
"""


def build_platform_quickstart_markdown(*, image_mode: str = "docs_rel") -> str:
    """生成《DSH平台快速上手与常见问答》完整 Markdown（与内置 `skill-platform-help` 共享单一事实源）。"""
    faq_rows = "\n".join(
        f"| {idx} | {q.split('：', 1)[-1]} | {why} | {how} |"
        for idx, (q, why, how, _img) in enumerate(QUICKSTART_FAQS, start=1)
    )
    return f"""# 「渝电小信」（DSH 平台）快速上手与常见问答

> **适用范围**：平台全体员工与系统管理员日常案头速查（纯平台通用底座指南，与全员默认开启的内置技能「平台使用帮助」共享同一事实源）。

---

## 卡片一：普通员工 5 分钟极速上手卡

| 步骤 | 核心动作 | 关键入口与操作要领 |
| --- | --- | --- |
| **第 1 步** | **实名登录认准四大入口** | 使用统一权限（ISC）账号单点登录，左侧依次为 **`+ 新会话`**（对话）、**`资料库`**（个人多级资料库）、**`工具箱`** 及按组织权限热挂载的业务应用；左下角点击姓名打开 **「设置」**（支持切换 **`浅色 \\| 深色`** 主题）。 |
| **第 2 步** | **选 4 位工具型数字员工开聊** | 新建会话默认就绪 **4 位内置工具型数字员工**（表格对账与数据专员、合同与制度审校专员、门户采编与调研专员、公文与汇报成稿专员）以及 **4 项通用内置技能** 与 **4 款官方开源本地连接器**；点选卡片自动预挂工具链并可一键填入 **引导词** 开聊；询问任何平台用法自动触发「平台使用帮助」图文解答。 |
| **第 3 步** | **全库问答与 Univer 在线编辑** | 点底栏 **`上传文件`** 直传附件，或点 **`资料库`** 关联「全量个人资料库 / 指定文件夹 / 多份文件」；办公文档直接通过默认开启的 **`dsh-univer-office`**（去水印同源版）在线编辑与导入导出，常规文件点开直达右侧栏原生预览，对话中由 `dsh-md-plus` 与 `dsh-genui` 直接渲染高清流程图与交互看板。 |
| **第 4 步** | **网页操作遇登录页亲手登录** | 点亮底栏 **`网页操作`** 访问门户或业务系统；遇到登录页时自动暂停并在右侧面板弹出实时交互画面，**请直接在右侧画面亲手完成登录**再点 **`我已登录，继续任务`** 自动续跑（严禁在对话中发密码）。 |

{_img_md("home", image_mode, "图1：工作台首页、4位内置工具型数字员工与典型任务引导词")}

{_img_md("chat", image_mode, "图2：输入框上方问答范围条带与底栏直白主入口")}

{_img_md("browser_login", image_mode, "图3：网页操作遇到登录页自动暂停并在右侧实时画布亲手完成登录")}

---

## 卡片二：个人多级资料库、Univer 在线编辑与工具箱速查卡

### 1. 个人多级层级资料库与数字员工专属目录
- **按已启用数字员工实建目录**：系统自动为每位已启用数字员工实建专属一级目录（如 `表格对账与数据专员/`、`合同与制度审校专员/`、`门户采编与调研专员/`、`公文与汇报成稿专员/`），配合 `通用助手/`、`个人上传与笔记/` 与 `待整理/` 自动归口，个人工作空间正常文件全开放访问。
- **多级文件夹与全库/目录提问**：支持新建任意深度子文件夹、拖拽上传、重命名、移动、下载、全文分块检索及一键「基于全库提问 / 基于本目录提问」，检索索引按本人账号严格隔离。

{_img_md("library", image_mode, "图4：个人多级层级资料库专属目录与归口")}

{_img_md("search", image_mode, "图5：个人资料库多级全文分块检索与一键引用")}

### 2. Univer 零水印预览即编辑一体与非办公轻量预览
- **办公文档预览编辑一体（自动保存回原文件）**：默认开启内网去水印同源定制版 `dsh-univer-office`，点击任意 `.xlsx / .csv / .tsv / .docx / .pptx / .univer` 直接满幅打开零水印 Univer 画布，浏览同时可就地修改并自动防抖回写原文件；对话中让数字员工新建/精修亦统一交付标准 Office 文件。
- **非办公文件秒开轻量预览**：在资料库点击 `.pdf / .md / .txt / 图片` 直开 DSH 原生右侧栏轻量预览。

{_img_md("editor", image_mode, "图6：Univer 办公在线编辑与原生预览联动")}

### 3. 工具箱：10 款纯离线工作台插件、我的工坊与三合一内网软件源
- **内置通用能力全部默认开启**：4 位内置工具型数字员工、4 项通用内置技能（平台使用帮助、Excel 双表对账与异常稽核、Word 修订比对与合同金额核验、PDF 表格提取与拆并工具箱）与 4 款官方开源本地连接器（PDF 分页精读、SQLite 数据分析、网页正文速抓、精准时间与工期）开箱即用，支持一键「去对话使用」。
- **10 款纯离线工作台插件（8 款通用默认开启 + 2 款专项按需开启）**：默认开启 `dsh-univer-office` 办公在线编辑、`dsh-md-plus` 对话排版与流程图直渲、`dsh-genui` 交互图表看板（默认全量，可在「设置 → 偏好设置」调整）、动态标题、跨会话检索、消息编辑回滚、导出分享长图与跨会话长期记忆 8 款通用插件；可在「工具箱 → 能力广场 → 工作台插件」按需开启国标公文格式修复（纯离线净化版）与敏感信息前置脱敏护栏 2 款专项插件。
- **我的工坊与三合一内网软件源**：在「我的工坊」一句话生成专属数字员工或上传三态技能并申请部门共享；在「内网软件源」展开「接入说明」复制 `pip / npm` 配源命令、多选购物车合并安装或点击 **`+ 申请补充新包`**。

{_img_md("plugins", image_mode, "图7：工具箱能力广场与10款纯离线工作台插件开关")}

{_img_md("workshop", image_mode, "图8：我的工坊整页编辑器与一句话智能生成配置")}

{_img_md("mirrors", image_mode, "图9：三合一内网软件源分类检索、折叠接入说明与申请补充新包")}

---

## 卡片三：平台管理员（/ops）四大模块日常治理速查卡

管理员通过工作台左下角 **「管理后台」** 进入运营管理台（顶栏右侧实时展示系统服务健康状态胶囊）：

| 治理模块 | 日常高频操作与生效机制 |
| --- | --- |
| **1. 数据看板** | 查看活跃人数、运行中实例、今日会话、热门数字员工排行与北京时间审计动态；支持一键回收闲置实例（自动保护常驻保活成员）。 |
| **2. 运营管控** | 统一治理业务应用、数字员工、技能、连接器与工作台插件（支持 **`导入标准包 (.tgz)`** 与 **7 项离线兼容性预检**）；管理开放公共服务池、`ak-...` 密钥、**服务中心（OpenAPI 3.1）**及多节点加权模型路由池。 |
| **3. 运维监控** | 免命令行查看核心组件与个人容器日志、导出脱敏诊断包（`.zip`）、一键重置成员黄金插件环境；**0 秒免重启** 切换联网模式；查看合规审计流水与网页操作关键帧回放。 |
| **4. 基础管控** | 按 ISC 四级组织树管理成员、网页导入 Excel/CSV 组织花名册、设置单用户 **「常驻保活」**、配置 **「平台准入范围」** 与配额（默认 2 小时空闲回收），治理离线软件源并导出逻辑数据备份包。 |

{_img_md("ops", image_mode, "图10：运营管理台四大模块与核心服务健康巡检")}

---

## 卡片四：高频问题排障 FAQ（10 问速查表）

| 序号 | 常见问题现象 | 原因说明 | 一步解决路径 |
| --- | --- | --- | --- |
{faq_rows}
"""


def build_platform_quickstart_docx() -> bytes:
    """使用 python-docx 生成排版精美的可打印《DSH平台快速上手与常见问答.docx》字节流。"""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls, qn
    from docx.shared import Cm, Pt, RGBColor

    BRAND = RGBColor(0x00, 0x6B, 0x5B)
    DARK = RGBColor(0x14, 0x1A, 0x19)
    GREY = RGBColor(0x5A, 0x68, 0x65)

    doc = Document()
    sec = doc.sections[0]
    sec.top_margin = Cm(2.0)
    sec.bottom_margin = Cm(2.0)
    sec.left_margin = Cm(2.0)
    sec.right_margin = Cm(2.0)

    normal = doc.styles["Normal"]
    normal.font.name = "PingFang SC"
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
    normal.font.size = Pt(10.0)

    def _font(run, *, size: float = 10.0, bold: bool = False, color: RGBColor = DARK):
        run.font.name = "PingFang SC"
        run._element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
        run.font.size = Pt(size)
        run.font.bold = bold
        run.font.color.rgb = color

    def _shade(cell, hex_fill: str):
        cell._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_fill}"/>'))

    def _h1(text_str: str):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(14)
        p.paragraph_format.space_after = Pt(5)
        _font(p.add_run(text_str), size=14.0, bold=True, color=BRAND)

    def _h2(text_str: str):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(9)
        p.paragraph_format.space_after = Pt(3)
        _font(p.add_run(text_str), size=11.2, bold=True, color=DARK)

    def _bullet(prefix: str, body: str):
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Cm(0.35)
        p.paragraph_format.space_after = Pt(3)
        p.paragraph_format.line_spacing = Pt(16.0)
        _font(p.add_run(f"• {prefix}："), size=9.8, bold=True, color=DARK)
        _font(p.add_run(body), size=9.8, color=DARK)

    def _table(headers: list[str], rows: list[list[str]], col_widths_cm: list[float] | None = None):
        tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
        tbl.style = "Table Grid"
        for c_idx, h_text in enumerate(headers):
            cell = tbl.rows[0].cells[c_idx]
            cell.text = ""
            _shade(cell, "E6F2EF")
            _font(cell.paragraphs[0].add_run(h_text), size=9.5, bold=True, color=DARK)
            if col_widths_cm and c_idx < len(col_widths_cm):
                cell.width = Cm(col_widths_cm[c_idx])
        for r_idx, row in enumerate(rows, start=1):
            for c_idx, val in enumerate(row):
                cell = tbl.rows[r_idx].cells[c_idx]
                cell.text = ""
                if r_idx % 2 == 0:
                    _shade(cell, "F8FBFA")
                _font(cell.paragraphs[0].add_run(val), size=9.0, color=DARK)
                if col_widths_cm and c_idx < len(col_widths_cm):
                    cell.width = Cm(col_widths_cm[c_idx])
        spacer = doc.add_paragraph()
        spacer.paragraph_format.space_after = Pt(2)

    def _fig(asset_key: str, caption: str, width_cm: float = 15.6):
        img_bytes = load_help_image_bytes(asset_key)
        doc.add_picture(io.BytesIO(img_bytes), width=Cm(width_cm))
        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        cp = doc.add_paragraph()
        cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        cp.paragraph_format.space_after = Pt(7)
        _font(cp.add_run(caption), size=8.8, color=GREY)

    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _font(title_p.add_run("「渝电小信」（DSH 平台）快速上手与常见问答"), size=18.0, bold=True, color=DARK)

    sub_p = doc.add_paragraph()
    sub_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub_p.paragraph_format.space_after = Pt(10)
    _font(
        sub_p.add_run("普通员工 5 分钟速查卡 · 个人多级资料库与 10 款纯离线插件速查卡 · 管理员四大模块速查卡 · 10 条高频排障 FAQ"),
        size=9.5,
        color=GREY,
    )

    _h1("卡片一：普通员工 5 分钟极速上手速查卡")
    _table(
        ["步骤", "核心动作", "操作入口与实用要领"],
        [
            [
                "第 1 步",
                "实名登录与四大工作面",
                "持统一权限（ISC）实名账号单点登录；左侧依次为「+ 新会话」、「资料库」（个人多级资料库）、「工具箱」及已授权业务应用；左下角「设置 → 偏好设置」可切换浅色/深色外观并调整「对话可视化卡片」（默认全量）。",
            ],
            [
                "第 2 步",
                "点选 4 位工具型数字员工",
                "新建会话默认就绪表格对账与数据专员、合同与制度审校专员、门户采编与调研专员、公文与汇报成稿专员 4 位内置工具型数字员工（连同 4 项通用内置技能与 4 款官方本地连接器全部默认开启）；点选自动预挂工具并可一键带入引导词。",
            ],
            [
                "第 3 步",
                "全库问答与 Univer 在线编辑",
                "点底栏「上传文件」直传附件或点「资料库」选择全量个人资料库/指定文件夹/多选文件；办公文档通过默认开启的 dsh-univer-office（去水印同源版）在线协同编辑与导入导出，常规文件点击直开右侧栏原生预览，对话中由 dsh-md-plus 与 dsh-genui 直渲流程图与交互看板。",
            ],
            [
                "第 4 步",
                "网页操作登录页手动登录",
                "开启「网页操作」遇到登录页时自动暂停并在右侧面板弹出实时交互画布，请亲手输入账号密码登录后点「我已登录，继续任务」自动续跑（严禁在对话中发密码）。",
            ],
        ],
        [2.0, 3.8, 11.2],
    )
    _fig("home", "图 1：工作台首页、左侧主导航与 4 位内置工具型数字员工引导词")
    _fig("chat", "图 2：输入框上方问答范围条带与底栏直白主入口")

    _h1("卡片二：个人多级资料库、Univer 在线编辑与工具箱速查卡")
    _h2("1. 纯个人多级资料库、Univer 在线编辑与原生预览")
    _bullet(
        "按已启用数字员工自动实建目录",
        "系统自动为每位已启用数字员工实建专属文件夹（如「表格对账与数据专员/」「公文与汇报成稿专员/」），连同「通用助手/」「个人上传与笔记/」「待整理/」分类归档，聚焦纯净文件管理、全文检索与三级问答引用。",
    )
    _bullet(
        "Univer 预览即编辑一体与非办公轻量预览",
        "资料库已下线全部冗余旧编辑器；点击 .xlsx/.csv/.tsv/.docx/.pptx/.univer 统一由去水印同源版 dsh-univer-office 在右侧栏满幅打开并自动防抖回存原文件，点击 .pdf/.md/.txt/图片 则直开轻量原生预览。",
    )
    _fig("library", "图 3：个人多级层级资料库专属目录结构与全文检索")
    _fig("editor", "图 4：工作台右侧栏文档预览与 Univer 在线办公编辑视图")

    _h2("2. 工具箱：10 款纯离线工作台插件、我的工坊与三合一内网软件源")
    _bullet(
        "10 款纯离线工作台插件（8 款通用默认开启 + 2 款专项按需开启）",
        "8 款通用插件默认开启：Univer 去水印同源版办公文档编辑、对话排版增强与 Mermaid 流程图直渲（dsh-md-plus）、对话内联交互图表看板（dsh-genui，默认全量且可在「设置 → 偏好设置」调整，输入框零冗余按钮）、动态会话标题、跨会话检索、消息编辑回滚、导出分享长图与跨会话长期记忆；国标公文修复（纯离线净化版）与敏感信息前置脱敏护栏 2 款专项插件按需开启后重启工作台生效。",
    )
    _bullet(
        "我的工坊与三合一内网软件源",
        "在「我的工坊」一句话生成专属数字员工或上传三态技能并申请组织共享；在「内网软件源」展开「接入说明」复制配源命令、切换 pip / npm / 驱动工具包多选拉取或申请补充新包。",
    )
    _fig("plugins", "图 5：工具箱能力广场与 10 款纯离线工作台插件开关")
    _fig("workshop", "图 6：我的工坊整页双栏编辑器与一句话智能生成配置")
    _fig("mirrors", "图 7：三合一内网软件源分类检索、折叠接入说明与申请补充新包")

    _h1("卡片三：平台管理员（/ops）四大模块治理速查卡")
    _table(
        ["后台治理模块", "核心治理职责与生效方式"],
        [
            ["1. 运营概览", "查看活跃人数、运行实例、今日会话、热门数字员工排行与审计动态，支持一键回收闲置实例。"],
            [
                "2. 组织与成员",
                "按 ISC 组织树管理成员与实例、逐人配置「常驻保活」开关、管理「平台准入范围」与运行配额（默认 8 小时空闲回收）。",
            ],
            [
                "3. 应用与能力中心",
                "7 栏统一纳管「5 类业务用途 × 2 种装载通道」：在线新建编辑数字员工、技能与连接器，或经唯一「导入标准包 (.tgz)」导入插件与全栈应用并按组织授权。",
            ],
            [
                "4. 模型、联网与审计",
                "在线拨测并热切主备大模型；0 秒免重启切换「默认放行 / 严格白名单」联网模式；签发外部自动化独立密钥与导出逻辑备份；核查合规审计与网页轨迹回放。",
            ],
        ],
        [4.2, 12.8],
    )

    _h1("卡片四：高频问题排障 FAQ（10 问速查表）")
    _table(
        ["序号", "常见问题现象", "原因说明", "解决路径"],
        [
            [f"Q{i}", q.split("：", 1)[-1], why, how]
            for i, (q, why, how, _img) in enumerate(QUICKSTART_FAQS, start=1)
        ],
        [1.2, 4.3, 4.3, 7.2],
    )

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def register_help_routes(app, prefix: str) -> None:
    """挂载同源静态帮助配图路由 `GET /api/help/assets/{filename}`（严格拦截路径穿越与非 PNG 文件）。"""

    def get_help_asset(filename: str, request: Request):
        del request
        fname = str(filename or "").strip()
        if ".." in fname or not _HELP_ASSET_NAME_RE.fullmatch(fname):
            return JSONResponse({"error": "invalid help asset filename"}, status_code=400)
        assets_root = HELP_ASSETS_DIR.resolve()
        candidate = HELP_ASSETS_DIR / fname
        if candidate.is_symlink():
            return JSONResponse({"error": "symlink not allowed"}, status_code=400)
        resolved = candidate.resolve()
        if not resolved.is_relative_to(assets_root):
            return JSONResponse({"error": "path traversal blocked"}, status_code=400)
        if not resolved.is_file():
            return JSONResponse({"error": "help asset not found"}, status_code=404)
        return Response(
            content=resolved.read_bytes(),
            media_type="image/png",
            headers={
                "Cache-Control": "public, max-age=3600",
                "X-Content-Type-Options": "nosniff",
            },
        )

    app.add_api_route(prefix + "/api/help/assets/{filename:path}", get_help_asset, methods=["GET"])
