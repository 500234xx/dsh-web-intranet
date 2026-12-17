"""内置图文技能 `skill-platform-help`（「平台使用帮助」）、同源配图路由与《DSH平台快速上手与常见问答》单一事实源。

严守底座纯净边界：仅覆盖「渝电小信」平台通用底座能力（极简 4 项零横线中性左侧主导航与统一「工具箱 ›」右缘外弹浮层、全能通用助手与已授权场景数字员工、
8 项默认开启的通用技能、4 款官方开源本地连接器、15 款纯离线工作台插件［13 款通用与平台基础能力默认开启（含去水印同源
Univer 0.6.2 办公编辑、dsh-ppt 演示文稿核心工作台、dsh-md-plus 流程图与排版增强、dsh-genui 图表看板、个人长期记忆、消息回滚与中文思考过程锁定等）+ 2 款思维导图插件按需开启］、纯个人多级层级资料库
（含左侧固定「文档批处理」入口、透明三层索引详情抽屉、7 天防误删回收站、.docx/.xlsx Univer 在线直编与 .pptx/.ofd/.pdf/旧版 Office 高清逐页版式预览）、宿主原生右下角语音转文字与「工具箱 ›」直达的「会议纪要」独立工作台、
网页操作持久会话与登录页暂停手登自动续跑、工具箱单层五类用建合一［业务应用 | 数字员工 | 技能 | MCP 连接器 | 工作台插件 + 右上角开发者中心］与运营管理台七大扁平治理面板），不含任何垂直业务场景内容。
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
    "「渝电小信」平台功能图文使用指南与常见问答，涵盖极简 4 项中性左侧主导航与统一「工具箱 ›」右缘外弹浮层（平铺直达工作台与业务应用、星标钉选与底部「更多…」）、全能通用助手与场景数字员工、个人多级资料库（含文档批处理、透明索引详情抽屉、7 天回收站与 .ofd 预览）、"
    "Univer 办公在线编辑（.docx/.xlsx）、演示文稿工作台、原生语音转文字与会议纪要工作台、网页操作登录页暂停手动登录、工具箱单层五类用建合一（含开发者中心）与 15 款纯离线插件。"
)

HELP_ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets" / "help"
_HELP_ASSET_NAME_RE = re.compile(r"^[a-zA-Z0-9._-]+\.png$")

# (asset_key, filename, caption)
HELP_IMAGE_SPECS: tuple[tuple[str, str, str], ...] = (
    (
        "home",
        "01_home_hero_and_nav.png",
        "图 1：「渝电小信」工作台首页、四大一级工作面与通用助手及已授权场景数字员工",
    ),
    (
        "chat",
        "02_chat_citation_and_tools.png",
        "图 2：对话输入栏「极速 › / 思考 › · 场景胶囊 · 更多菜单 · 原生语音转文字」与问答范围挂载",
    ),
    (
        "library",
        "03_library_personal_space.png",
        "图 3：个人多级层级资料库（按需懒建清爽目录、自由多级文件夹与 7 天回收站）",
    ),
    (
        "search",
        "04_library_nested_search.png",
        "图 4：个人资料库多级全文分块检索与一键带入对话引用",
    ),
    (
        "editor",
        "05_chat_employee_and_diff_review.png",
        "图 5：Univer 去水印办公在线编辑与高清版式预览联动",
    ),
    (
        "browser_login",
        "06_browser_login_pause_handoff.png",
        "图 6：网页操作遇到登录页自动暂停并在右侧实时画布亲手完成登录",
    ),
    (
        "plugins",
        "07_toolbox_workbench_plugins.png",
        "图 7：工具箱单层五类用建合一与 15 款纯离线工作台插件开关",
    ),
    (
        "workshop",
        "08_workshop_ai_generator.png",
        "图 8：工具箱内新建数字员工/技能双栏编辑器与一句话智能生成配置",
    ),
    (
        "mirrors",
        "09_mirrors_pip_multiselect.png",
        "图 9：右上角「开发者中心」三合一离线内网软件源分类检索、折叠接入说明与申请补充新包",
    ),
    (
        "ops",
        "10_ops_four_modules_overview.png",
        "图 10：运营管理台七大扁平治理面板与底层核心服务健康状态巡检",
    ),
)

_IMG_MAP = {key: (fname, cap) for key, fname, cap in HELP_IMAGE_SPECS}

QUICKSTART_FAQS: tuple[tuple[str, str, str, str], ...] = (
    (
        "Q1：统一认证登录后提示「当前账号暂未开通平台使用权限」怎么办？",
        "平台启用了「按授权人员名单（assigned）」准入策略，当前账号尚未加入平台准入名单。",
        "联系平台管理员进入「运营管理台 → 人员与权限」，在列表中勾选该账号开通平台准入（或通过《用户与权限》Excel 批量导入授权），保存后重新登录即可秒级进入。",
        "home",
    ),
    (
        "Q2：在对话中上传的附件或让通用助手生成的 Word/Excel/PPT 文件保存在哪里？误删文件能找回吗？",
        "所有对话上传附件与智能体产出文档均自动归口沉淀至您本人的多级个人资料库，删除操作默认进入 7 天防误删回收站。",
        "打开左侧导航中的资料库（界面语言为 English 时，该入口显示为 Library），系统会在首次实际保存、上传或整理文档时按需创建「通用助手/」、数字员工专属目录、「个人上传与笔记/」与「待整理/」（启动不预建空目录，已退役的 0 文件空系统目录会自动清理）；左下角点击「回收站」可在 7 天内一键原位恢复误删文件。",
        "library",
    ),
    (
        "Q3：如何在线编辑 Word/Excel 办公文档，或预览 PPT/OFD/PDF 与旧版 Office 文件？",
        "平台将 `.docx / .xlsx / .csv / .tsv` 在线编辑统一归口至内网去水印同源定制版 `dsh-univer-office`（默认打开即编辑），而 `.pptx / .pdf / .ofd` 及旧版 `.doc / .xls / .ppt` 统一走高清逐页版式预览。",
        "在「资料库」、右侧文件树或对话链接中点击任意 `.docx / .xlsx / .csv / .tsv / .univer` 文件，直接打开零水印 Univer 画布就地修改并自动防抖保存回原文件；点击 `.pptx / .ofd / .pdf / .doc / .xls / .ppt` 则呈现带印章与精确排版的逐页高清版式预览（旧版 `.doc / .xls` 支持一键转为新版可编辑副本）。",
        "editor",
    ),
    (
        "Q4：为什么在资料库中点开 .html 文件不会直接执行网页脚本？",
        "根据内网前端同源安全隔离规范，工作台对静态 HTML 采取沙箱隔离保护以防跨站脚本风险。",
        "您可以下载该文件至本地浏览器查看完整交互效果，或在对话中通过 `@` 引用让通用助手读取并分析正文内容。",
        "library",
    ),
    (
        "Q5：使用「网页操作」访问内网业务系统遇到登录页时，需要把密码发在对话里吗？",
        "严禁在对话中输入任何账号密码，平台亦不存储业务系统口令，采用安全的「登录页自动暂停 + 本人实时手登」机制。",
        "当网页操作检测到登录页或密码框时会自动暂停，并在右侧「网页操作」面板弹出实时交互画面；请您直接在右侧画面中亲手输入账号密码或验证码完成登录，再点击上方「我已登录，继续任务」，系统将自动提交续跑指令继续执行，且登录态持久保存在个人专属浏览器目录中。",
        "browser_login",
    ),
    (
        "Q6：对话输入框右下角的麦克风按钮与「会议纪要」工作台有什么区别？",
        "平台将日常一句话语音转文字（宿主原生 `conversation.input.activity` 语音输入）与长时会议录音转纪要清晰分层解耦，共享同一套离线语音识别底座但互不干扰。",
        "紧贴发送按钮左侧的宿主原生语音输入按钮专用于对话语音转文字：点击展开原生声波录音条并将识别文字直接写入当前对话草稿；而点击左侧「工具箱 › → 会议纪要」（支持星标钉选至左侧栏），则进入独立的三栏会议纪要工作台（归档于 `资料库 → 会议纪要/`，删除自动进入 7 天回收站），支持 30 秒自动分片防丢录音、上传音频与点击发言时间戳跳播回放、通讯录同事一键声纹实名映射，以及通用标准格式一键导出 `.docx` 纪要与 `.xlsx` 行动待办台账。",
        "chat",
    ),
    (
        "Q7：工作台外观主题与「对话可视化卡片」在哪里配置？",
        "工作台提供清晰的「浅色 / 深色」双主题，并将对话内联图表看板档位统一收口在个人偏好设置中（默认标准，完整覆盖全部 12 类统计图表与交互看板，不在聊天底栏堆叠多余按钮）。",
        "点击左下角个人姓名打开「设置 → 偏好设置」，可一键切换「浅色 | 深色」外观，并按需将「对话可视化卡片」在「全量 / 标准 / 精简 / 关闭」之间调整。",
        "home",
    ),
    (
        "Q8：工具箱五个分类分别管什么？15 款纯离线工作台插件开启后如何生效？",
        "工具箱采用与后台同构的单层五类用建合一布局（业务应用 | 数字员工 | 技能 | MCP 连接器 | 工作台插件），全 5 类均支持个人上传/创建自用与申报共享；内置 15 款纯离线插件（13 款默认开启 + 2 款思维导图按需开启），右上角收口「开发者中心」。",
        "在「工具箱 → 工作台插件」中，高频扩展插件直接置顶，平台默认基础组件折叠收纳于底部（搜索命中自动展开，核心底座锁常开）；如需思维导图右侧栏查看编辑（@jeffreylong/dsh-mindmap）或导图转 Excel 推进台账（dsh-xmind-excel），拨动开关后点击顶部提示条「立即重启工作台生效」即可加载，历史对话与个人资料库文件完整保留。",
        "plugins",
    ),
    (
        "Q9：编写脚本或扩展研发时，在哪里查看开放 API 手册、下载脚手架或拉取 Python/Node 离线包？",
        "开放接口手册、三合一内网软件源与扩展兼容性自测已按三个清爽子页签整合在工具箱右上角的「开发者中心」。",
        "进入「工具箱」点击右上角「开发者中心」，可在「开放接口手册」查阅 OpenAPI 3.1 文档（含 `/api/open/v1/kb/*` 与文档处理工具接口），在「内网离线软件源」复制 `pip / npm` 配源命令或申请补充新包，在「扩展包离线自测与脚手架」下载标准样板包并运行 8 项离线与容器形态兼容性体检。",
        "mirrors",
    ),
    (
        "Q10：在工具箱里自建的好用数字员工、技能或连接器，怎样共享给同事使用？",
        "个人自建作品默认仅本人可见（标有「自建」标识），共享给他人需提交全员公开（public）或指定人员（assigned）上架申请并经管理员审批。",
        "在「工具箱」对应分类（业务应用 / 数字员工 / 技能 / MCP 连接器 / 工作台插件）筛选「我创建的」点击目标作品的「申请上架」，选择全员公开或指定授权人员提交申请；管理员在「运营管理台 → 能力目录 → 上架审批」审批通过后，被授权同事（含已获授权的管理员）即可在「+ 新会话」、「工具箱 ›」或 Ctrl+K 中直接使用。",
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
        phrase = "按需扩展数字员工"
    else:
        named = "、".join(f"**{title}**" for title in clean)
        phrase = f"内置扩展助手（{named}，可在工具箱按需开启）"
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

当用户询问「渝电小信」平台底座的功能入口、全能通用助手与技能工具链、个人长期记忆管理、定时任务、个人资料库目录与文档批处理及回收站、Univer 办公在线编辑与高清版式预览、演示文稿工作台、宿主原生语音转文字与会议纪要工作台、网页操作登录页手动登录、工具箱单层五类用建合一与开发者中心、15 款纯离线插件或运营管理台操作方法时，请严格依据本指南分步作答，并在对应步骤下方原样保留配图 Markdown（`![图题](/services/platform/api/help/assets/<name>.png)`），切勿编造不存在的菜单或修改配图地址。

## 一、极简左侧主导航、统一「工具箱 ›」浮层、全能通用助手与个人记忆

1. **极简 4 项零横线中性左侧主导航 + 统一「工具箱 ›」右缘外弹浮层（支持星标钉选）**：
   - **左侧常驻 4 项底座入口（顶栏纯净无多余胶囊、无生硬分割线）**：
     - **`新会话`（对话工作台）**：点击左侧 `新会话` 会弹出当前全部已启用数字员工列表（全能默认主助手 **「通用助手」** 排在最前，默认集成写作、国标 Word、PPT、表格对账、PDF 抽表、统计图与多模态全部通用能力；其后为已授权的独立业务场景专员、个人自建专员与 {EMPLOYEE_PHRASE_TOKEN}），选定后直接开启对话；空白对话页顶部提供紧凑的 `切换助手` 下拉选择器，左侧历史会话保留 `按员工 | 按时间` 分组切换。界面语言为 English 时，左侧「资料库」显示为 Library，「工具箱」显示为 Toolbox。
     - **`资料库`**：管理本人全部办公文档、「共享协同」文档及「公司知识库」（支持平台 1~N 公共知识令牌 + 个人 1~N 专属加密令牌接入）；点击文件名旁索引圆点或 `⋯ → 查看索引大纲` 可直接检视 L1 摘要、章节目录树与 L2 检索切片；左侧栏固定入口 **`实用工具 → 文档批处理`**（顶栏与文件行 `⋯` 同步可达）提供离线 Word 国标清洗/合册/旧版升级、PDF/OFD 斜向水印/混排合并/拆分删页旋转/抽表/OCR 转 Word 及压缩包预览解压；所有删除操作统一进入 7 天防误删回收站。
     - **`定时任务`**：集中查看、新建与管理个人周期或单次定时任务；即使实例处于休眠状态，平台也会在到期前自动拉起实例完成执行并在无人操作时自动休眠。
     - **`工具箱 ›`（唯一应用与能力总入口）**：点击左侧 `工具箱 ›`（展开与收起窄栏均支持）紧贴左侧栏右缘向外弹出紧凑单行平铺浮层，一键直达 **`演示文稿`**（核心 PPT 工作台，归档于 `资料库 → 演示文稿/`）、**`会议纪要`**（三栏 30 秒分片录音/声纹实名映射/标准格式直出 `.docx` 与 `.xlsx`，归档于 `资料库 → 会议纪要/`）以及已获精准授权（`public | assigned`，管理员工作台侧遵循同等可见性策略）或本人上传试用的独立 `.tgz` 业务应用，点击行尾星标可将其常驻钉选至左侧栏 `已钉选` 区（跨刷新持久化）；点击浮层底部 **`更多…`** 即进入完整 5 分类工具箱页面（`业务应用` | `数字员工` | `技能` | `MCP 连接器` | `工作台插件` 用建合一 + 右上角 **`开发者中心`**）。
2. **全员默认开启的通用技能与本地连接器底座**：
   - **8 项默认开启的通用技能**：平台使用帮助、Excel 双表对账与异常稽核、PDF 表格提取与拆页技能、国网内网邮箱纯 API 技能、国网材料写作与审读规范、国网公文排版与合稿引擎（统一覆盖新建、已有 Word 套模板清洗与多材料合稿成册）、高清中文统计图 PNG 生成技能、多模态与快速决策协同编排指南（另有扩展研发规范技能按需开启）；
   - **4 款官方开源本地连接器（全部默认开启）**：PDF 分页精读连接器、SQLite 数据分析连接器、网页正文速抓连接器、精准时间与工期连接器。
3. **个人设置、个人记忆、外观与简洁工作步骤**：点击左下角个人姓名可打开居中设置弹窗——在 **「个人记忆」** 中按分类或数字员工标签查看、检索、新增、编辑与删除跨会话个人长期记忆并浏览「记忆时间线」；在 **「偏好设置」** 中切换 **`浅色 | 深色`** 外观主题、调整 **「工作步骤展示」**（默认 **简洁**）与 **「对话可视化卡片」**（默认 **全量**）；在 **「账户」** 中查看实名工号部门或一键「重启工作台」（平台管理员旁设「运营管理台」入口）。

{_img_md("home", "platform_api", "工作台首页、左侧主导航与通用助手")}

## 二、折叠式极速/思考档位、底栏高频按需工具、原生语音转文字与网页操作

1. **极速/思考单胶囊菜单、底栏正交高频工具、单层「技能与连接器」与宿主原生语音转文字**：
   - 底栏左侧 `+` 右旁通过折叠式单胶囊按钮切换 **`极速 ›`（快速获取答案与日常办公，默认开启带语法自愈护栏的多工具并发加速）** 与 **`思考 ›`（擅长复杂推理与深度分析）**；
   - 底栏中部提供 3 个跨数字员工通用的正交对话伴随胶囊：**`引用资料库`**（支持选择全量个人资料库 / 共享资料 / 公司知识库 / 指定文件夹与文件）、**`网页操作`**（一键开启受控浏览器）与 **`内网邮箱`**（按需挂载纯 API 查信发信能力，未认证时自动弹出内网账号登录框，已认证亮绿点，亦可在 `设置 → 账户信息` 切换退出）；点击 **`技能与连接器`** 直接展开单层勾选清单按需挂载会话技能与连接器；
   - 右下角紧贴发送键左侧挂载**宿主原生语音转文字入口（`conversation.input.activity`）**，点击展开原生声波录音条并将识别结果直接填入当前输入框；长时会议录音与纪要统一归口于左侧 **`工具箱 › → 会议纪要`** 独立工作台（支持星标钉选至左侧栏）。
2. **网页操作持久会话与登录页手动登录**：
   - 平台为每位员工维护独立持久的个人浏览器会话目录，**严禁在对话中输入账号密码**；
   - 当网页操作遇到统一认证或业务系统登录页（含密码输入框）时，自动暂停并在右侧 **「网页操作」** 面板展示实时交互画布；
   - 请直接在右侧画布中亲手输入账号、口令或验证码完成登录，随后点击 **`我已登录，继续任务`**，系统自动续跑且会话跨轮次保留。

{_img_md("chat", "platform_api", "对话输入框问答范围条带与底栏主入口")}

{_img_md("browser_login", "platform_api", "网页操作遇到登录页自动暂停并在右侧实时画布手动登录")}

## 三、个人多级层级资料库、Univer 在线编辑与高清版式预览

1. **按需懒建清爽目录、自动清理退役空目录与 7 天回收站**：
   - 个人资料库不预先铺设空数字员工目录，仅在首次实际保存、上传或一键整理时按需创建 **`通用助手/`**、数字员工专属目录、**`个人上传与笔记/`** 或 **`待整理/`**，自动清理已退役或停用的 0 文件空系统目录（100% 保护含文件目录与用户手建空目录），个人工作空间正常文件全开放访问；
   - 默认删除操作移入左下角 **「回收站」** 保留 7 天，支持一键原位恢复或彻底删除。
2. **Univer 零水印办公在线直编与 PPT/OFD/PDF/旧版 Office 高清预览**：
   - **Word/Excel 默认在线直编（自动防抖回写原文件）**：全平台统一复用内网去水印同源定制版 **`dsh-univer-office`** 与 `@dsh-web/ui` 文档表面，点开 `.docx / .xlsx / .csv / .tsv / .univer` 直接满幅打开零水印 Univer 画布（支持工作表与单元格锚点定位）并自动回存原文件；
   - **版式文档高清逐页预览**：点击 `.pptx / .ofd / .pdf / .doc / .xls / .ppt` 由公共文档服务渲染含公章与国标字体的逐页高清版式卡片（旧版 `.doc / .xls` 支持一键转为可编辑新版 `.docx / .xlsx` 副本）。

{_img_md("library", "platform_api", "个人多级层级资料库专属目录实建与分类归口")}

{_img_md("search", "platform_api", "个人资料库多级全文检索与一键引用")}

{_img_md("editor", "platform_api", "Univer 办公在线编辑与高清版式预览联动")}

## 四、工具箱单层五类用建合一（15 款纯离线插件）与开发者中心

1. **单层五类平铺（与 `/ops → 能力目录` 100% 同构）**：
   - **`业务应用` / `工作台插件`（原生 `.tgz` 个人自用 + 申报共享）**：除已获授权的平台业务应用与 15 款纯离线工作台插件外，员工也可点击右上角上传符合 8 项预检的标准 `.tgz` 扩展包（纯前端应用热挂载即用、纯实例插件隔离安装重启生效、含 `service/` 全栈应用经管理员审批上架启动），点击卡片「申请上架」即可申报共享；
   - **`数字员工` / `技能` / `MCP 连接器`（全开放标准用建合一）**：全 5 类均提供 **`全部 / 平台提供 / 我创建的`** 轻量筛选与右上角情景新建/上传按钮——`技能` 100% 遵循 `agentskills.io` 多目录规范（`SKILL.md` + `scripts/` + `references/` + `assets/`，支持本地文件夹 / `.zip` / `.md` 导入导出与沙箱试运行）；`MCP 连接器` 遵循 MCP `2025-03-26` 规范，分为「标准 MCP 服务」（`Streamable HTTP` / `SSE` / 隔离容器 `stdio` 与多服务 `mcpServers` JSON 互转）和「HTTP 接口转 MCP」（`cURL / OpenAPI / Postman`），内置右侧实时 **MCP Inspector**（`Tools / Resources / Prompts / mcp.json`）；「技能」底部默认折叠「平台默认基础技能」（搜索自动展开）；
   - **`工作台插件`（15 款纯离线：高频扩展置顶 + 平台默认基础组件底部折叠）**：
     - **13 款默认开启**：涵盖 **Univer 在线办公编辑（`dsh-univer-office` · 核心锁常开）**、**演示文稿 PPT 工作台（`dsh-ppt` · 核心锁常开）**、**去 AI 味三维质检（`dsh-kill-ai-slop`）**、**跨会话个人长期记忆（`meow-memory`）**、**内网统一认证与邮箱弹窗（`dsh-sgcc-sso-auth`）**、**对话排版增强与流程图直渲（`dsh-md-plus`）**、**对话内联交互图表看板（`dsh-genui`）**、**划词右键追问改稿（`dsh-ask-selection`）**、**对话分享长图（`@showin2333/dsh-plugin-share-image`）**、**动态刷新会话标题**、**跨历史会话检索**、**历史消息编辑与回滚（`dsh-message-rewind`）**与**中文思考与过程语言锁定（`dsh-language-guard`）**；
     - **2 款按需开启**：**思维导图查看编辑（`@jeffreylong/dsh-mindmap`）**与**导图转 Excel 台账（`dsh-xmind-excel`）**。
2. **开发者中心（工具箱右上角次级按钮一键切换）**：一站式收口 **「开放接口手册」**（离线 Scalar OpenAPI 3.1 文档）、**「内网离线软件源」**（`pip / npm / 驱动工具包` 离线镜像与补包申请）及 **「扩展包离线自测与脚手架」**（标准样板包下载与 8 项离线及 Web 容器形态体检）。

{_img_md("plugins", "platform_api", "工具箱单层五类用建合一与 15 款纯离线工作台插件开关")}

{_img_md("workshop", "platform_api", "工具箱新建编辑器与一句话智能生成配置")}

{_img_md("mirrors", "platform_api", "开发者中心三合一内网软件源与开放接口")}

## 五、运营管理台（/ops）七大面板与常见排障 FAQ

具备 `platform-admin` 权限的管理员在 `/services/platform/ops` 通过七大无编号扁平治理面板完成日常运维：
1. **运行总览**：查看活跃成员数、运行实例数、今日会话、分场景与分单位去重成效表、三表合一 `.xlsx` 导出及一键回收闲置实例。
2. **服务与模型**（`大模型服务` | `HTTP 服务与基础引擎`）：用 5 要素极简直连配置大模型多实例节点池；在基础引擎管理 `vision`（可内联切换复用对话模型或独立 OCR）、`speech`、`decision`（TypeSafe Jev）、`image`、`embedding` 与自定义 HTTP 服务，并展示支撑能力反向跳转胶囊及一键「转 MCP」。
3. **路由与编排**（`逻辑档位与前置路由` | `接入密钥 (ak-*)` | `网关韧性与限流`）：配置 `极速 / 思考` 双档模型池负载均衡与 System-One 前置自动升档规则、签发带 `scopes + subjects` 边界的 `ak-...` 密钥，并设置网关超时熔断。
4. **能力目录**（`业务应用` | `数字员工` | `技能` | `MCP 连接器` | `工作台插件` | `上架审批`）：按行业标准分流治理——`业务应用`与`工作台插件`导入标准 `.tgz`（通过 8 项预检）；`技能`遵循 `agentskills.io` 多目录规范在线编辑与 `.zip / .md` 导入导出；`MCP 连接器` 支持 `Streamable HTTP`、真实 `SSE`、本地 `stdio` 与 `OpenAPI/HTTP 转 MCP`，内置 `Tools / Resources / Prompts / mcp.json` 在线调试；统一「配置与展陈」抽屉（随包专员只读锁定核心绑定项），除 4 项核心底座能力外全品类均支持真实下架且不自动复活。
5. **人员与权限**：以用户为中心管理平台准入与按人能力批量赋权（管理员在自身工作台侧同样受 `assigned` 授权边界约束，须配置授权后可见；支持《用户与权限》双表 Excel 预检导入）、配置单实例默认 `4 GiB` 内存与 `24 小时` 空闲保留、开启重点账号「常驻保活」及热实例预热池。
6. **操作审计**：查阅全中文管理员操作审计流水，并一键新标签页打开成员原生轨迹只读巡检。
7. **运维与安全**：处理员工反馈工单、在线查看容器日志与导出诊断包、治理三合一 `内网软件源` 与缺包办结、0 秒切换联网白名单，以及导出全站逻辑数据备份。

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
| **第 1 步** | **实名登录秒进极简工作台** | 使用统一权限（ISC）账号单点登录，依托后台热实例预热池秒级进入工作台；左侧常驻 4 项极简主入口（**`新会话`、`资料库`［含左侧固定文档批处理］、`定时任务`、`工具箱 ›`**），点击 **`工具箱 ›`** 贴边展开平铺浮层一键直达 `演示文稿`、`会议纪要` 与已授权业务应用（支持星标钉选至左侧栏），点底部 **`更多…`** 进入完整 5 分类工具箱；按 **`Ctrl/Cmd + K`** 全局搜索直达任意应用、数字员工与近期文件。 |
| **第 2 步** | **全能通用助手与精简底栏** | 新建会话默认由全能 **通用助手** 一站承接日常问答、公文写作排版、PPT 制作、表格对账与多模态任务，空白页与历史列表保留 `切换助手` 与 `按员工 \| 按时间` 分组供快速切换业务专员或自建数字员工；底栏左侧切换 **`极速 ›` / `思考 ›`**，中部按需点亮 **`引用资料库 / 网页操作 / 内网邮箱`** 与单层 **`技能与连接器`**，右下角宿主原生语音按钮一键**语音转文字**。 |
| **第 3 步** | **全库问答与 Univer 统一在线直编** | 点击底栏 **`引用资料库`** 关联「全量个人资料库 / 共享协同 / 公司公共知识库 / 指定文件夹与文件」；`.docx/.xlsx/.csv/.tsv` 统一通过去水印同源版 **`dsh-univer-office`** 打开即在线编辑并自动回存，`.pptx/.ofd/.pdf/旧版 Office` 走高清逐页版式预览。 |
| **第 4 步** | **网页操作遇登录页亲手登录** | 点亮底栏 **`网页操作`** 访问门户或业务系统；遇到登录页时自动暂停并在右侧面板弹出实时交互画面，**请直接在右侧画面亲手完成登录**再点 **`我已登录，继续任务`** 自动续跑（严禁在对话中发密码）。 |

{_img_md("home", image_mode, "图1：工作台首页、统一通用助手与场景数字员工")}

{_img_md("chat", image_mode, "图2：输入框上方问答范围条带与底栏统一主入口")}

{_img_md("browser_login", image_mode, "图3：网页操作遇到登录页自动暂停并在右侧实时画布亲手完成登录")}

---

## 卡片二：个人多级资料库、Univer 在线编辑与工具箱五类速查卡

### 1. 个人多级层级资料库与 7 天防误删回收站
- **清晰目录归口与 7 天回收站**：系统在首次保存、上传或一键整理时按需懒创建 `通用助手/`、数字员工目录、`个人上传与笔记/` 或 `待整理/`（自动清理已退役 0 文件空系统目录，保护含文件与手建目录），支持任意深度子文件夹、全文分块检索及左下角 **7 天回收站**一键原位恢复。

{_img_md("library", image_mode, "图4：个人多级层级资料库专属目录与回收站")}

{_img_md("search", image_mode, "图5：个人资料库多级全文分块检索与一键引用")}

### 2. Univer 零水印在线直编与 PPT/OFD/PDF 高清版式预览
- **全平台统一文档表面**：点击任意 `.docx / .xlsx / .csv / .tsv / .univer` 直接满幅打开零水印 Univer 画布（支持工作表与单元格定位）并自动防抖回写原文件；点击 `.pptx / .ofd / .pdf / .doc / .xls / .ppt` 呈现含公章与国标字体的高清逐页版式预览。

{_img_md("editor", image_mode, "图6：Univer 办公在线编辑与高清版式预览联动")}

### 3. 工具箱单层五类用建合一（15 款纯离线插件）与右上角开发者中心
- **业务应用 / 数字员工 / 技能 / MCP 连接器 / 工作台插件**：与 `/ops → 能力目录` 100% 五类同构且全 5 类支持 `全部 / 平台提供 / 我创建的` 筛选与个人上传/创建自用及申报共享：「业务应用 / 工作台插件」支持上传标准 `.tgz` 并经 8 项预检隔离试用或申请上架；「技能」遵循 `agentskills.io` 多目录规范与 `.zip/.md`/目录导入导出；「MCP 连接器」支持 `Streamable HTTP / SSE / stdio` 与 `HTTP 转 MCP` 及实时 `MCP Inspector`；「技能」与「工作台插件」将平台默认基础能力折叠收纳于底部（搜索自动展开，核心底座锁常开），**15 款纯离线工作台插件**（13 款默认开启含 `dsh-univer-office`、`dsh-ppt`、`dsh-md-plus`、`meow-memory`、`dsh-language-guard` 等 + 2 款思维导图按需开启）一目了然。
- **开发者中心（右上角一键切换）**：统一收口 **开放接口手册**（OpenAPI 3.1）、**内网离线软件源**（`pip / npm / 驱动工具包`）与 **扩展包离线自测与脚手架**。

{_img_md("plugins", image_mode, "图7：工具箱单层五类用建合一与15款纯离线工作台插件开关")}

{_img_md("workshop", image_mode, "图8：工具箱新建编辑器与一句话智能生成配置")}

{_img_md("mirrors", image_mode, "图9：开发者中心三合一内网软件源与开放接口")}

---

## 卡片三：平台管理员（/ops）七大面板日常治理速查卡

管理员通过工作台左下角 **「运营管理台」** 进入 `/services/platform/ops`（顶栏右侧实时展示系统服务健康状态胶囊与浅色/深色外观切换）：

| 治理面板 | 日常高频操作与生效机制 |
| --- | --- |
| **1. 运行总览** | 查看活跃人数、运行中实例、今日会话、分场景与分单位去重成效表、三表合一 `.xlsx` 导出及一键回收闲置实例。 |
| **2. 服务与模型** | 5 要素直连配置大模型多实例节点池；在「HTTP 服务与基础引擎」配置 `vision`（复用模型或独立 OCR）、`speech`、`decision` (Jev)、`image`、`embedding` 与自定义 HTTP 接口，支持一键「转 MCP」及与能力目录双向健康联动。 |
| **3. 路由与编排** | 配置 `极速 / 思考` 双档逻辑模型路由池、开启 TypeSafe Jev System-One 前置自动升档、签发 `ak-...` 分权密钥与配置网关韧性熔断。 |
| **4. 能力目录** | 按行业标准分流治理：`业务应用`与`工作台插件`导入标准 `.tgz`（8 项预检）；`技能`遵循 `agentskills.io` 多目录导入/导出 `.zip / .md`；`MCP 连接器` 支持 `Streamable HTTP / SSE / stdio` 与 `OpenAPI 转 MCP` 及 `Tools/Resources/Prompts` 调试；统一「配置与展陈」抽屉并支持除 4 项核心底座外全品类真下架及上架审批。 |
| **5. 人员与权限** | 按人员管理准入与能力批量赋权（管理员在自身工作台侧与普通员工遵循同等授权可见性边界；支持《用户与权限》Excel 预检与正式导入）、配置单实例默认 `4 GiB` 内存与 `24 小时` 空闲保留、重点账号「常驻保活」及热实例预热池。 |
| **6. 操作审计** | 检索管理员操作审计流水，并一键新标签页打开成员原生轨迹只读巡检。 |
| **7. 运维与安全** | 处理反馈工单、查看容器运行日志与诊断包、治理三合一 `内网软件源` 与缺包办结、**0 秒免重启** 切换联网白名单，并导出全站逻辑数据备份。 |

{_img_md("ops", image_mode, "图10：运营管理台七大扁平治理面板与核心服务健康巡检")}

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
        sub_p.add_run("普通员工 5 分钟速查卡 · 个人多级资料库与工具箱五类速查卡 · 管理员七大面板速查卡 · 10 条高频排障 FAQ"),
        size=9.5,
        color=GREY,
    )

    _h1("卡片一：普通员工 5 分钟极速上手速查卡")
    _table(
        ["步骤", "核心动作", "操作入口与实用要领"],
        [
            [
                "第 1 步",
                "实名登录秒进极简工作台",
                "持统一权限（ISC）实名账号单点登录，依托热实例预热池秒级进入工作台；左侧常驻 4 项极简入口（新会话、资料库、定时任务、工具箱 ›），点击「工具箱 ›」在侧栏右缘展开平铺浮层一键直达演示文稿、会议纪要与已授权业务应用（支持星标钉选），点底部「更多…」进入完整 5 分类工具箱；按 Ctrl/Cmd + K 全局搜索直达任意应用、数字员工与近期文件。",
            ],
            [
                "第 2 步",
                "通用助手、精简底栏与语音输入",
                "新建会话默认由全能「通用助手」承接日常办公；底栏左侧单胶囊切换极速/思考，中部点亮引用资料库/网页操作/内网邮箱与单层技能连接器清单，右下角宿主原生语音按钮一键语音转文字直填输入框（长时会议归口左侧「工具箱 › → 会议纪要」，支持星标钉选至左侧栏）。",
            ],
            [
                "第 3 步",
                "全库问答与 Univer 统一在线直编",
                "点左侧「+」直传附件或通过「更多 → 引用个人资料库」选择全量个人资料库/指定文件夹/多选文件；.docx/.xlsx/.csv/.tsv 统一由去水印同源版 dsh-univer-office 在线预览即编辑并自动回存，.pptx/.ofd/.pdf/旧版 Office 呈现高清逐页版式预览。",
            ],
            [
                "第 4 步",
                "网页操作登录页手动登录",
                "开启「网页操作」遇到登录页时自动暂停并在右侧面板弹出实时交互画布，请亲手输入账号密码登录后点「我已登录，继续任务」自动续跑（严禁在对话中发密码）。",
            ],
        ],
        [2.0, 3.8, 11.2],
    )
    _fig("home", "图 1：工作台首页、左侧主导航与通用助手及场景数字员工")
    _fig("chat", "图 2：输入框上方问答范围条带与底栏统一主入口")

    _h1("卡片二：个人多级资料库、Univer 在线编辑与工具箱五类速查卡")
    _h2("1. 纯个人多级资料库、7 天回收站与统一文档表面")
    _bullet(
        "按需懒建归口目录与 7 天防误删回收站",
        "系统在首次保存、上传或一键整理时按需创建「通用助手/」、数字员工目录、「个人上传与笔记/」或「待整理/」（自动清理已退役 0 文件空系统目录，保护含文件与用户手建目录），删除默认移入 7 天回收站支持一键原位恢复。",
    )
    _bullet(
        "Univer 在线直编与 PPT/OFD/PDF 高清预览",
        "全平台统一复用 dsh-univer-office 与 @dsh-web/ui 文档表面；点击 .docx/.xlsx/.csv/.tsv/.univer 直接满幅打开零水印 Univer 画布并自动防抖回存原文件，点击 .pptx/.ofd/.pdf/.doc/.xls/.ppt 呈现含印章的高清逐页版式卡片。",
    )
    _fig("library", "图 3：个人多级层级资料库专属目录结构与全文检索")
    _fig("editor", "图 4：工作台右侧栏文档预览与 Univer 在线办公编辑视图")

    _h2("2. 工具箱单层五类用建合一（15 款纯离线插件）与右上角开发者中心")
    _bullet(
        "单层五类平铺与 15 款纯离线工作台插件（13 款默认开启 + 2 款思维导图按需开启）",
        "顶部单排「业务应用 | 数字员工 | 技能 | MCP 连接器 | 工作台插件」与后台能力目录 100% 同构；高频扩展插件置顶展示、平台默认基础组件折叠收纳于底部（核心底座锁常开），2 款思维导图插件按需开启后重启生效。",
    )
    _bullet(
        "全五类用建合一与右上角开发者中心",
        "五个分类均支持「全部/平台提供/我创建的」筛选与个人自建/上传试用及申报上架（应用与插件传标准 .tgz 经 8 项预检，技能遵循 agentskills.io 多目录规范，MCP 支持 Streamable HTTP/SSE/stdio 与 HTTP 转 MCP）；点右上角「开发者中心」查阅 OpenAPI 3.1 接口手册、复制 pip/npm 离线配源命令或下载扩展脚手架执行 8 项兼容性自测。",
    )
    _fig("plugins", "图 5：工具箱单层五类用建合一与 15 款纯离线工作台插件开关")
    _fig("workshop", "图 6：工具箱新建双栏编辑器与一句话智能生成配置")
    _fig("mirrors", "图 7：开发者中心三合一内网软件源与开放接口")

    _h1("卡片三：平台管理员（/ops）七大面板治理速查卡")
    _table(
        ["后台治理面板", "核心治理职责与生效方式"],
        [
            ["1. 运行总览", "查看活跃人数、运行实例、今日会话、分场景与分单位去重成效表、三表合一 .xlsx 导出及一键回收闲置实例。"],
            [
                "2. 服务与模型",
                "5 要素极简直连大模型多实例池；管理「HTTP 服务与基础引擎」（vision 复用模型或独立 OCR、speech、Jev decision、image、embedding 及自定义接口），支持一键转 MCP 与双向健康联动。",
            ],
            [
                "3. 路由与编排",
                "配置极速/思考双档逻辑模型路由、开启 TypeSafe Jev 前置自动升档、签发 ak-... 分权密钥及设置网关熔断策略。",
            ],
            [
                "4. 能力目录",
                "按标准分流：业务应用与插件导 .tgz，技能导入/导出 .zip/.md，MCP 支持远程 HTTP/SSE、本地 stdio 与 OpenAPI 转 MCP；统一「配置与展陈」及除 4 项核心能力外全品类真下架。",
            ],
            [
                "5. 人员与权限",
                "按人员管理准入与能力批量赋权（支持《用户与权限》Excel 批量导入）、配置单实例默认 4 GiB 内存与 24 小时空闲保留及重点账号「常驻保活」与热实例预热池。",
            ],
            [
                "6. 操作审计",
                "检索全中文管理员操作审计流水，并一键新标签页打开成员原生轨迹只读巡检。",
            ],
            [
                "7. 运维与安全",
                "回复反馈工单、查看容器运行日志与诊断包、治理三合一内网软件源与缺包办结、0 秒切换联网白名单，并导出全站逻辑数据备份。",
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
