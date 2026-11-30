"""内置图文技能 `skill-platform-help`（「平台使用帮助」）、同源配图路由与《DSH平台快速上手与常见问答》单一事实源。

严守底座纯净边界：仅覆盖「信通千问」平台通用底座能力（四大一级工作面、8 位核心办公数字员工、
纯个人多级层级资料库与 Univer/MarkPilot/差异审阅可视化编辑、网页操作持久会话与登录页暂停手登、
工具箱 15 款工作台插件、我的工坊、三合一离线内网软件源与运营管理台四大治理模块），不含任何垂直业务场景内容。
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
    "「信通千问」平台功能图文使用指南与常见问答，涵盖四大工作面、个人多级资料库、"
    "Office/Markdown 可视化编辑、网页操作登录页暂停手动登录、工具箱插件与内网软件源。"
)

HELP_ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets" / "help"
_HELP_ASSET_NAME_RE = re.compile(r"^[a-zA-Z0-9._-]+\.png$")

# (asset_key, filename, caption)
HELP_IMAGE_SPECS: tuple[tuple[str, str, str], ...] = (
    (
        "home",
        "01_home_hero_and_nav.png",
        "图 1：「信通千问」工作台首页、四大一级工作面与 8 位核心办公数字员工引导词",
    ),
    (
        "chat",
        "02_chat_citation_and_tools.png",
        "图 2：对话输入框上方「当前引用」条带、@个人资料库挂载与底栏网页操作开关",
    ),
    (
        "library",
        "03_library_personal_space.png",
        "图 3：个人多级层级资料库（五源自动归口与自由新建多级目录）",
    ),
    (
        "search",
        "04_library_nested_search.png",
        "图 4：个人资料库多级全文分块检索与一键带入对话引用",
    ),
    (
        "editor",
        "05_chat_employee_and_diff_review.png",
        "图 5：数字员工对话成稿归档与工作台页内文档差异对比审阅",
    ),
    (
        "browser_login",
        "06_browser_login_pause_handoff.png",
        "图 6：网页操作遇到登录页自动暂停并在右侧实时画布亲手完成登录",
    ),
    (
        "plugins",
        "07_toolbox_workbench_plugins.png",
        "图 7：工具箱「能力广场」五大分类与 15 款精选工作台插件开关",
    ),
    (
        "workshop",
        "08_workshop_ai_generator.png",
        "图 8：「我的工坊」整页双栏编辑器与一句话智能生成数字员工配置",
    ),
    (
        "mirrors",
        "09_mirrors_pip_multiselect.png",
        "图 9：三合一离线内网软件源分类检索、多选购物车拉取与申请补充新包",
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
        "所有对话上传附件与智能体产出文档均自动归口沉淀至您本人的多级个人资料库。",
        "打开左侧「资料库」，即可在对应数字员工同名目录（如「公文拟稿专员/」「汇报 PPT 专家/」「通用助手/」）、或「个人上传与笔记/」「待整理/」目录中直接查看，也可自由新建多级子目录并拖拽整理。",
        "library",
    ),
    (
        "Q3：如何在浏览器内直接可视化修改 Excel 表格公式、Word 公文或 Markdown 笔记？",
        "平台默认启用了 Univer Office、MarkPilot 与文本代码差异审阅三款可视化编辑插件。",
        "在对话文件卡片或个人资料库中点击 `.xlsx / .docx / .pptx` 即可通过 Univer 在页内排版编辑与重算公式；点击 `.md` 进入 MarkPilot 所见即所得编辑；纯文本与脚本支持逐行红绿差异审阅保存。",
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
        "当网页操作检测到登录页或密码框时会自动暂停，并在右侧「网页操作」面板弹出实时交互画面；请您直接在右侧画面中亲手输入账号密码或验证码完成登录，再点击上方「我已登录，继续任务」，登录态将持久保存在个人专属浏览器目录中，后续免重复登录。",
        "browser_login",
    ),
    (
        "Q6：网页操作访问外部或内网目标网址时提示访问受阻怎么办？",
        "正式内网「严格白名单模式」默认拦截未登记域名，或目标站点触发了访问限制。",
        "若属联网白名单拦截，联系管理员在「管理后台 → 模型、联网与审计 → 联网访问控制」执行连通性测试并一键加入白名单（0 秒免重启即时生效）。",
        "ops",
    ),
    (
        "Q7：工作台外观支持哪些主题模式？在哪里切换？",
        "工作台提供清晰的「浅色」与「深色」两套青衡视觉主题。",
        "点击左下角个人姓名打开「设置 → 偏好设置」，在外观选项中一键切换「浅色」或「深色」即可即时生效。",
        "home",
    ),
    (
        "Q8：在「工具箱 → 工作台插件」开启了某款按需增强插件后如何生效？",
        "工作台插件涉及前端视图与编辑组件挂载，变更开关后重载一次个人工作台即可装载。",
        "拨动插件开关后，点击工具箱顶部提示条中的「重启工作台立即生效」（或在左下角「设置 → 账户 → 重启工作台」确认），历史对话与个人资料库文件完整保留。",
        "plugins",
    ),
    (
        "Q9：编写脚本或本地研发时找不到所需的 Python (pip) / Node (npm) 包或数据库驱动怎么办？",
        "内网环境统一由平台三合一内网软件源纯离线托管全部依赖。",
        "前往「工具箱 → 能力广场 → 内网软件源」检索并多选复制安装命令；若尚未收录，点击右上角「+ 申请补充新包」填写包名版本与业务用途提交申请，管理员导入上线后即可免密拉取。",
        "mirrors",
    ),
    (
        "Q10：在「我的工坊」自建的好用数字员工或技能，怎样分享给本部门同事？",
        "个人工坊作品默认仅本人可见，组织共享需经可见范围核定与管理员审批。",
        "在「工具箱 → 我的工坊」打开目标作品点击右上角「申请上架」，选择拟共享的组织子树范围（如本部门或本单位）提交申请，管理员在「应用与能力中心 → 审核与合规巡检」审批通过后即向目标范围同事开放。",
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

# 「信通千问」平台使用帮助（官方图文指南）

当用户询问「信通千问」平台底座的功能入口、个人资料库目录管理、Office/Markdown 可视化编辑、网页操作登录页手动登录、工具箱插件启停、我的工坊、内网软件源或管理后台操作方法时，请严格依据本指南分步作答，并在对应步骤下方原样保留配图 Markdown（`![图题](/services/platform/api/help/assets/<name>.png)`），切勿编造不存在的菜单或修改配图地址。

## 一、四大一级工作面、8 位办公数字员工与外观设置

1. **左侧四大核心工作面**：
   - **`+ 新会话`（对话工作台）**：新建对话以网格展示「通用助手」与 **8 位核心办公数字员工**（公文拟稿专员、汇报 PPT 专家、资料库问答顾问、数据分析与图表专家、会议纪要与周报秘书、制度与合同审校顾问、技术方案与架构专员、内网门户采编专员），点选卡片可一键填入典型任务引导词；历史会话支持按员工或按时间分组检索。
   - **`资料库`（纯个人多级层级资料库）**：管理本人全部办公文档、对话上传附件与智能体产出文件，支持多级文件夹新建、拖拽归档与全文检索。
   - **`工具箱`**：整合组织级「能力广场」（数字员工、技能、扩展工具连接器、工作台插件、内网软件源）与个人自建「我的工坊」。
   - **已授权业务应用**：管理员按组织子树授权的独立业务应用自动挂载在左侧导航栏，免重启即点即用。
2. **个人设置与浅色/深色主题**：点击左下角个人姓名可查看实名工号与部门信息，在「设置 → 偏好设置」中切换 **`浅色 | 深色`** 外观主题，或在「设置 → 账户」中一键重启个人工作台（平台管理员旁设「管理后台」入口）。

{_img_md("home", "platform_api", "工作台首页、左侧主导航与8位核心办公数字员工")}

## 二、对话附件引用与网页操作（登录页暂停实时手登）

1. **带入个人资料与工具**：点击输入框底栏 **`＋`** 上传本地办公文档，或键入 **`@`** 检索挂载个人资料库中的既有文档至输入框上方「当前引用」条带；底栏可按需点亮 **`网页操作`** 或临时选用技能与扩展工具连接器。
2. **网页操作持久会话与登录页手动登录**：
   - 平台为每位员工维护独立持久的个人浏览器会话目录，**严禁在对话中输入账号密码**；
   - 当网页操作遇到统一认证或业务系统登录页（含密码输入框）时，将自动暂停自动化步骤并在右侧 **「网页操作」** 面板展示琥珀色提示与实时交互画布；
   - 请您直接在右侧画布中亲手输入账号、口令或验证码完成登录，随后点击 **`我已登录，继续任务`**，智能体即接续完成后续网页查询，且已登录会话跨轮次持久保留。

{_img_md("chat", "platform_api", "对话输入框引用条带与底栏网页操作开关")}

{_img_md("browser_login", "platform_api", "网页操作遇到登录页自动暂停并在右侧实时画布手动登录")}

## 三、个人多级层级资料库与页内可视化编辑

1. **自动智能归口与多级目录管理**：
   - 个人资料库默认按来源自动归口至四大标准一级目录：**`<数字员工中文名>/`**（各专员对话产出）、**`通用助手/`**（通用对话产出）、**`个人上传与笔记/`**（手动上传与新建笔记）与 **`待整理/`**（根目录散落文件一键归整）；
   - 支持任意深度子文件夹新建、重命名、拖拽移动、树形展开折叠、批量上传下载及一键带入对话引用，所有检索索引严格按本人账号物理与逻辑双重隔离。
2. **三款默认开启的页内可视化编辑器**：
   - **Univer Office（`.xlsx / .docx / .pptx`）**：页内直接进行表格公式编辑与实时重算、Word 排版修订及演示文稿预览导出；
   - **MarkPilot（`.md`）**：Markdown 文档所见即所得章节排版、表格与任务清单编辑；
   - **文本与代码差异审阅编辑**：支持纯文本、配置与脚本页内编辑及修改前后逐行差异比对。

{_img_md("library", "platform_api", "个人多级层级资料库目录结构与五源归口")}

{_img_md("search", "platform_api", "个人资料库多级全文检索与一键引用")}

{_img_md("editor", "platform_api", "数字员工成稿归档与工作台页内差异审阅")}

## 四、工具箱：15 款工作台插件、我的工坊与三合一内网软件源

1. **15 款精选工作台插件（8 款默认开启 + 7 款按需开启）**：
   - **8 款默认开启**：动态刷新会话标题、跨历史会话检索、Office 表格与文档可视化编辑 (Univer)、Markdown 所见即所得编辑 (MarkPilot)、文本与代码差异审阅编辑、对话内联交互图表看板、历史消息编辑与回滚、对话勾选导出分享长图；
   - **7 款按需开启**：国标公文格式修复与修订留痕（GB/T 9704）、右侧栏 `.drawio` 可编辑流程图画布、敏感个人信息前置脱敏护栏、长任务后台完成浏览器提醒、长篇制度报告精读与思维导图提取、多方案并排盲选比稿、跨会话个人长期记忆（切换开关后点击顶部「重启工作台立即生效」即可加载）。
2. **我的工坊**：支持一句话智能生成专属数字员工岗位配置、编写上传个人技能与配置受控连接器，并可点击「申请上架」指定组织范围共享。
3. **三合一内网软件源**：涵盖 `Python (pip)`、`Node (npm)` 与 `驱动与工具包` 三大离线生态，支持本机配源命令复制、多包勾选合并拉取及右上角 **`+ 申请补充新包`**。

{_img_md("plugins", "platform_api", "工具箱能力广场与工作台插件开关")}

{_img_md("workshop", "platform_api", "我的工坊整页编辑器与一句话智能生成配置")}

{_img_md("mirrors", "platform_api", "三合一内网软件源多选拉取与申请补充新包")}

## 五、运营管理台（/ops）四大模块与常见排障 FAQ

具备 `platform-admin` 权限的管理员在 `/services/platform/ops` 通过四大模块完成日常治理：
1. **运营概览**：查看活跃成员数、运行实例数、今日会话、热门数字员工排行、算力统计与管理动态，支持一键回收闲置实例（自动跳过常驻保活成员）。
2. **组织与成员**：基于 ISC 组织树管理成员启停、平台准入范围与运行配额（默认空闲回收时长为 **8 小时**），并支持在成员列表逐人开启 **「常驻保活」**（后台每 60s 自动续期并在未运行时拉起实例，配合外部受控自动唤醒接口支撑定时值守任务）。
3. **应用与能力中心**：上传 `.tgz` 全栈业务应用包并配置组织子树授权、维护官方数字员工/技能/插件可见性、管理内网软件源离线包并审批工坊上架申请。
4. **模型、联网与审计**：在线拨测与一键热切主备大模型、0 秒免重启切换「默认放行 / 严格白名单」联网模式、查阅合规审计流水与网页操作关键帧轨迹回放。

{faq_blocks}
"""


def build_platform_quickstart_markdown(*, image_mode: str = "docs_rel") -> str:
    """生成《DSH平台快速上手与常见问答》完整 Markdown（与内置 `skill-platform-help` 共享单一事实源）。"""
    faq_rows = "\n".join(
        f"| {idx} | {q.split('：', 1)[-1]} | {why} | {how} |"
        for idx, (q, why, how, _img) in enumerate(QUICKSTART_FAQS, start=1)
    )
    return f"""# 「信通千问」（DSH 平台）快速上手与常见问答

> **适用范围**：平台全体员工与系统管理员日常案头速查（纯平台通用底座指南，与全员默认开启的内置技能「平台使用帮助」共享同一事实源）。

---

## 卡片一：普通员工 5 分钟极速上手卡

| 步骤 | 核心动作 | 关键入口与操作要领 |
| --- | --- | --- |
| **第 1 步** | **实名登录认准四大入口** | 使用统一权限（ISC）账号单点登录，左侧依次为 **`+ 新会话`**（对话）、**`资料库`**（个人多级资料库）、**`工具箱`** 及按组织权限热挂载的业务应用；左下角点击姓名打开 **「设置」**（支持切换 **`浅色 | 深色`** 主题）。 |
| **第 2 步** | **选数字员工点引导词开聊** | 在新建会话网格点选「公文拟稿专员」「汇报 PPT 专家」「数据分析与图表专家」等 8 位核心办公数字员工，点击下方 **引导词** 一键填入需求开聊；遇到任何平台用法疑问可直接向助手提问（内置「平台使用帮助」技能自动附实机截图解答）。 |
| **第 3 步** | **传附件、`@` 引文档、可视化改稿** | 点底栏 **`＋`** 上传本地文件，或键入 **`@`** 引用个人资料库文档；点击 `.xlsx / .docx / .pptx` 由 **Univer** 页内可视化编辑与重算公式，点击 `.md` 由 **MarkPilot** 所见即所得排版。 |
| **第 4 步** | **网页操作遇登录页亲手登录** | 点亮底栏 **`网页操作`** 访问门户或业务系统；遇到登录页时自动暂停并在右侧面板弹出实时交互画面，**请直接在右侧画面亲手完成登录**再点 **`我已登录，继续任务`**（会话持久保留，严禁在对话中发密码）。 |

{_img_md("home", image_mode, "图1：工作台首页、数字员工网格与典型任务引导词")}

{_img_md("chat", image_mode, "图2：输入框上方当前引用条带、@资料库与底栏工具栏")}

{_img_md("browser_login", image_mode, "图3：网页操作遇到登录页自动暂停并在右侧实时画布亲手完成登录")}

---

## 卡片二：个人多级资料库、可视化编辑与工具箱进阶速查卡

### 1. 个人多级层级资料库与自动归口
- **四大标准一级目录自动归口**：`<数字员工中文名>/`（各专员产出文件）、`通用助手/`（通用对话产出）、`个人上传与笔记/`（手动上传与新建文档）与 `待整理/`（散落文件一键归整）。
- **多级文件夹与严格个人隔离**：支持新建任意深度子文件夹、重命名、拖拽移动文件、目录树折叠展开与全文分块检索，检索索引按本人账号严格隔离。

{_img_md("library", image_mode, "图4：个人多级层级资料库目录归口")}

{_img_md("search", image_mode, "图5：个人资料库多级全文分块检索与一键引用")}

### 2. 页内 Office / Markdown 可视化编辑与差异审阅
- **Univer Office（`.xlsx / .docx / .pptx`）**：免装桌面软件直接在页内编辑单元格公式、调整公文段落样式与预览幻灯片。
- **MarkPilot（`.md`）与文本差异审阅**：提供 Markdown 所见即所得编辑体验，并对配置文件、脚本与纯文本稿件提供逐行红绿差异对比审阅。

{_img_md("editor", image_mode, "图6：数字员工成稿归档与工作台页内文档差异审阅")}

### 3. 工具箱：15 款工作台插件、我的工坊与三合一内网软件源
- **工作台插件（8 款默认开启 + 7 款按需开启）**：除默认开启的会话检索、动态标题、Univer、MarkPilot、差异审阅、内联图表、消息回滚、分享长图外，可在「工具箱 → 能力广场 → 工作台插件」按需开启国标公文修复、`.drawio` 流程图画布、前置脱敏护栏、后台完成提醒、长文精读导图、多方案盲选比稿与跨会话长期记忆。
- **我的工坊**：输入一句话需求智能生成专属数字员工配置，测试满意后可点击右上角 **「申请上架」** 指定组织范围共享。
- **三合一内网软件源（`Python (pip) | Node (npm) | 驱动与工具包`）**：支持复制本机配源命令、多包勾选合并安装或下载 `requirements.txt`；缺包点击 **`+ 申请补充新包`** 提交管理员入库。

{_img_md("plugins", image_mode, "图7：工具箱能力广场与15款工作台插件开关")}

{_img_md("workshop", image_mode, "图8：我的工坊整页编辑器与一句话智能生成配置")}

{_img_md("mirrors", image_mode, "图9：三合一内网软件源分类检索、多选购物车拉取与申请补充新包")}

---

## 卡片三：平台管理员（/ops）四大模块日常治理速查卡

管理员通过工作台左下角 **「管理后台」** 进入运营管理台（顶栏右侧实时展示系统服务健康状态胶囊）：

| 治理模块 | 日常高频操作与生效机制 |
| --- | --- |
| **1. 运营概览** | 查看活跃人数、运行中实例、今日会话、热门数字员工排行与北京时间审计动态；支持一键回收闲置实例（自动保护常驻保活成员）。 |
| **2. 组织与成员** | 按 ISC 四级组织树管理成员与实例、设置单用户 **「常驻保活」** 开关（后台自动续期与断线拉起）、配置 **「平台准入范围」** 及调整运行配额（默认 8 小时空闲回收）。 |
| **3. 应用与能力中心** | 上传 `.tgz` 全栈业务应用包一键起容器并配置组织子树授权（员工端免重启热挂载）；维护官方数字员工、技能与插件；管理内网离线软件包并审批工坊上架请求。 |
| **4. 模型、联网与审计** | 在线拨测并一键热切主备大模型；**0 秒免重启** 切换「默认放行模式 / 严格白名单模式」；查看合规审计流水与网页操作关键帧轨迹回放。 |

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
    _font(title_p.add_run("「信通千问」（DSH 平台）快速上手与常见问答"), size=18.0, bold=True, color=DARK)

    sub_p = doc.add_paragraph()
    sub_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub_p.paragraph_format.space_after = Pt(10)
    _font(
        sub_p.add_run("普通员工 5 分钟速查卡 · 个人多级资料库与软件源速查卡 · 管理员四大模块速查卡 · 10 条高频排障 FAQ"),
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
                "持统一权限（ISC）实名账号单点登录；左侧依次为「+ 新会话」、「资料库」（个人多级资料库）、「工具箱」及已授权业务应用；左下角「设置 → 偏好设置」可切换浅色/深色外观。",
            ],
            [
                "第 2 步",
                "点选数字员工与引导词",
                "在新建会话网格点选公文拟稿、汇报 PPT、资料库问答、数据分析等 8 位办公数字员工，点击下方引导词一键开聊；询问任何平台操作用法时自动触发「平台使用帮助」技能图文解答。",
            ],
            [
                "第 3 步",
                "引用文档与页内可视化编辑",
                "点底栏「＋」上传附件或输入「@」引用个人资料库文档；点击 .xlsx/.docx/.pptx 由 Univer 页内编辑与重算公式，点击 .md 由 MarkPilot 所见即所得编辑。",
            ],
            [
                "第 4 步",
                "网页操作登录页手动登录",
                "开启「网页操作」遇到登录页时自动暂停并在右侧面板弹出实时交互画布，请亲手输入账号密码登录后点「我已登录，继续任务」，会话持久保留（严禁在对话中发密码）。",
            ],
        ],
        [2.0, 3.8, 11.2],
    )
    _fig("home", "图 1：工作台首页、左侧主导航与数字员工引导词")
    _fig("chat", "图 2：输入框上方「当前引用」条带、@资料库检索与底栏工具栏")

    _h1("卡片二：个人多级资料库、可视化编辑与工具箱进阶速查卡")
    _h2("1. 个人多级层级资料库与页内编辑")
    _bullet(
        "自动按智能体归口与自由多级目录",
        "产出与上传文件自动归入「<数字员工名>/」「通用助手/」「个人上传与笔记/」「待整理/」，支持新建任意深度子文件夹、拖拽移动与全文检索。",
    )
    _bullet(
        "Univer / MarkPilot / 差异审阅",
        "默认开启 Office 表格文档可视化编辑、Markdown 所见即所得排版与纯文本代码差异审阅三大高频编辑能力。",
    )
    _fig("library", "图 3：个人多级层级资料库目录结构与全文检索")
    _fig("editor", "图 4：工作台页内文档所见即所得排版与差异审阅")

    _h2("2. 工具箱：15 款工作台插件、我的工坊与三合一内网软件源")
    _bullet(
        "15 款精选工作台插件",
        "8 款高频插件默认开启，另有国标公文修复、.drawio 流程图画布、前置脱敏护栏、后台提醒、长文导图、多方案盲选比稿与长期记忆 7 款插件按需开启后重启工作台生效。",
    )
    _bullet(
        "我的工坊与三合一内网软件源",
        "在「我的工坊」一句话生成专属数字员工并可申请组织共享；在「内网软件源」切换 pip / npm / 驱动工具包多选拉取或申请补充新包。",
    )
    _fig("plugins", "图 5：工具箱能力广场与 15 款工作台插件开关")
    _fig("workshop", "图 6：我的工坊整页双栏编辑器与一句话智能生成配置")
    _fig("mirrors", "图 7：三合一内网软件源分类检索、多选拉取与申请补充新包")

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
                "上传 .tgz 全栈业务应用一键起容器并配置组织权限；维护官方数字员工、技能与插件；管理内网离线软件包并审批工坊上架申请。",
            ],
            [
                "4. 模型、联网与审计",
                "在线拨测并热切主备大模型；0 秒免重启切换「默认放行 / 严格白名单」联网模式；核查合规审计与网页操作关键帧轨迹回放。",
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
