"""生成平台底座两套正式 Word 交付手册 + 四章分人试用上传资料包（信通千问平台试用资料包.zip）：
1. docs/DSH平台操作手册.docx —— 与 docs/manual.md 同源（日常易懂大白话，4 章供 4 位同事独立并行试用）
2. docs/DSH平台场景接入手册.docx —— 与 docs/scenario-onboarding.md 同源（全形态场景与扩展接入规范）
3. docs/信通千问平台试用资料包.zip —— 内含总手册 + 按第1~4章分好的可直接上传试玩的 Word/Excel/Markdown/提示词样件
"""
from __future__ import annotations

import io
import json
import os
import zipfile
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
import openpyxl
from openpyxl.styles import Font, PatternFill

REPO = Path(__file__).resolve().parents[1]
MANUAL_DOCX = REPO / "docs" / "DSH平台操作手册.docx"
ONBOARD_DOCX = REPO / "docs" / "DSH平台场景接入手册.docx"
TRIAL_ZIP = REPO / "docs" / "信通千问平台试用资料包.zip"
EXT_KIT_ZIP = REPO / "docs" / "信通千问底座扩展开发手册与脚手架包.zip"

DEFAULT_SHOTS = "/Users/D/.gemini/antigravity/brain/f98ec4e4-2496-49ce-8fbf-16fbc5bd5991/phase2_qingheng_shots"
W1 = os.environ.get("DSH_MANUAL_SHOTS_DIR", DEFAULT_SHOTS if os.path.isdir(DEFAULT_SHOTS) else "/tmp/sup_walk")
W2 = os.environ.get("DSH_MANUAL_SHOTS_DIR2", W1)

BRAND = RGBColor(0x00, 0x6B, 0x5B)
DARK = RGBColor(0x14, 0x1A, 0x19)
GREY = RGBColor(0x66, 0x70, 0x6E)

missing: list[str] = []


def _zh_font(run, size=None, bold=None, color=None, mono=False):
    fname = "Menlo" if mono else "PingFang SC"
    run.font.name = fname
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
    if size:
        run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if color is not None:
        run.font.color.rgb = color


def new_doc(title: str, sub: str) -> Document:
    doc = Document()
    sec = doc.sections[0]
    sec.top_margin = Cm(2.4)
    sec.bottom_margin = Cm(2.4)
    sec.left_margin = Cm(2.4)
    sec.right_margin = Cm(2.4)
    st = doc.styles["Normal"]
    st.font.name = "PingFang SC"
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
    st.font.size = Pt(10.5)

    h = doc.add_paragraph()
    h.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _zh_font(h.add_run(title), size=20, bold=True, color=DARK)

    s = doc.add_paragraph()
    s.alignment = WD_ALIGN_PARAGRAPH.CENTER
    s.paragraph_format.space_after = Pt(10)
    _zh_font(s.add_run(sub), size=10, color=GREY)
    return doc


def add_h1(doc: Document, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(16)
    p.paragraph_format.space_after = Pt(6)
    _zh_font(p.add_run(text), size=15, bold=True, color=BRAND)


def add_h2(doc: Document, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(4)
    _zh_font(p.add_run(text), size=12, bold=True, color=DARK)


def add_para(doc: Document, text: str, *, bold_prefix: str = ""):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.line_spacing = Pt(18)
    if bold_prefix:
        _zh_font(p.add_run(bold_prefix), size=10.5, bold=True, color=DARK)
    _zh_font(p.add_run(text), size=10.5, color=DARK)


def add_code_block(doc: Document, code_text: str):
    for line in code_text.strip("\n").splitlines():
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Cm(0.6)
        p.paragraph_format.space_after = Pt(1)
        _zh_font(p.add_run(line), size=9, mono=True, color=DARK)


def add_table(doc: Document, header: list[str], rows: list[list[str]]):
    t = doc.add_table(rows=1 + len(rows), cols=len(header))
    t.style = "Table Grid"
    for j, htxt in enumerate(header):
        c = t.rows[0].cells[j]
        c.text = ""
        _zh_font(c.paragraphs[0].add_run(htxt), size=10, bold=True, color=DARK)
    for i, row in enumerate(rows):
        for j, v in enumerate(row):
            c = t.rows[i + 1].cells[j]
            c.text = ""
            _zh_font(c.paragraphs[0].add_run(str(v)), size=9.5, color=DARK)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


def _resolve_shot(name: str) -> str | None:
    for base in (W1, W2, "/tmp/sup_walk", "/tmp/sup_walk2"):
        cand = Path(base) / Path(name).name
        if cand.exists():
            return str(cand)
    if os.path.exists(name):
        return name
    return None


def add_fig(doc: Document, filename: str, caption: str, width=15.4):
    resolved = _resolve_shot(filename)
    if not resolved:
        missing.append(filename)
        return
    doc.add_picture(resolved, width=Cm(width))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(8)
    _zh_font(p.add_run(caption), size=9, color=GREY)


def build_platform_trial_manual():
    doc = new_doc(
        "信通千问（DSH 平台）功能介绍与分章试用操作手册",
        "4人分章并行试用指南 · 开箱即用数字员工 / 真Office多人协同知识库 / 一句话建员工 / 五模块管理后台 · 2026-11",
    )
    add_para(
        doc,
        "信通千问（DSH 平台）是面向日常办公与团队协作的智能体平台（试用入口 https://dsh.500234.cn，所有测试账号统一密码 Cqep.1234）。"
        "本手册拆分为四个完全独立的章节，可直接按章分发给 4 位同事并行试用，配套压缩包已按章节备好可直接上传试玩的 Word、Excel、合同草稿与提示词；智能督办场景见独立的《智能督办试用资料包》。",
    )

    add_h1(doc, "导读：4 人分章并行试用分工表")
    add_table(doc, ["章节", "试用模块", "建议分工", "推荐账号（密码 Cqep.1234）", "主要体验亮点"], [
        ["第一章", "对话、数字员工与网页自动操作", "试用人 A", "liwenxin（李文鑫）/ zhouhang（周航）", "9 席数字员工与一键开场引导词、传草稿/表格/合同直接生成 Word/PPT/图表、让 AI 打开百度搜索并查看右侧实时红框画面"],
        ["第二章", "资料库（个人空间 + 团队知识库 + 真 Office 协同）", "试用人 B", "lidehui（李德辉）/ chengxiao（外单位对照）", "模板中心一键「用它起草」、网页内直接用 OnlyOffice 原版多人实时编辑 Word/Excel/PPT、富文本云文档 AI 润色、整库对话问答"],
        ["第三章", "工具箱（能力广场 + 一句话自建数字员工）", "试用人 C", "shenzhenghua（沈正华）/ linjing（林静）", "22 项内置能力开关即用、一键复制官方员工微调、输入一句话让 AI 自动生成专属数字员工、上传技能申请共享"],
        ["第四章", "管理后台（五大治理模块）", "试用人 D", "dengjunlin（邓钧霖 · 平台管理员）", "左下角一键进「管理后台」：运营概览、左组织树+右成员表、网页表单直接新建官方数字员工、模板治理、默认放行/严格白名单0秒切换与会话回放"],
    ])
    add_fig(doc, "00_isc_login.png", "图 0-1 统一账号单点登录入口")

    # 第一章
    add_h1(doc, "第一章：对话工作台、数字员工与网页自动操作（供试用人 A）")
    add_para(doc, "本章体验日常办公对话、8 位开箱即用的岗位数字员工及免配置的网页自动搜索操作，配套上传文件见压缩包「第1章」目录。", bold_prefix="【试用准备】")
    add_h2(doc, "1.1 九宫格数字员工与一键开场引导词")
    add_para(doc, "登录后中央展示「通用助手」及 8 位专业数字员工，下方直接给出 3 条可一键点击的常见任务示例；切换不同数字员工时，下方引导词会自动变为该岗位的典型提问，点一下直接填入输入框开聊，彻底告别对着空白框想提示词的负担。")
    add_fig(doc, "01_dsh_home.png", "图 1-1 对话工作台首页、数字员工九宫格与一键开场引导词")

    add_h2(doc, "1.2 八位预置数字员工与实操试玩（可直接上传配套样件）")
    add_table(doc, ["数字员工", "单字头像", "擅长做什么", "推荐试用动作"], [
        ["公文拟稿专员", "文", "起草通知、请示、报告、纪要，输出标准格式 Word", "把第1章包里的《01_会议草稿要点.txt》发给它，让它写成正式通知 .docx"],
        ["汇报 PPT 专家", "汇", "拆解汇报逻辑，直接生成 16:9 演示文稿 .pptx", "点它的开场引导词，让它生成一份 6 页季度重点工作汇报 PPT"],
        ["数据分析与图表专家", "数", "汇总核对 Excel 表格数据并绘制中文统计图", "上传第1章包里的《02_各部门办公耗材与差旅月度明细表.xlsx》让它汇总画图"],
        ["制度与合同审校顾问", "审", "排查采购合同付款与违约风险，核对大写金额", "上传第1章包里的《03_机房维保采购合同草稿.docx》让它挑出风险条款"],
        ["资料库问答顾问", "问", "检索个人与部门知识库，逐条附上原文出处回答", "点选后直接提问制度规定，核验回答末尾标注的文档出处"],
        ["会议纪要与周报秘书", "会", "将零散会议记录整理为行动清单并推算截止工作日", "粘贴一段例会讨论记录，让它提取责任部门与时间节点表"],
        ["技术方案与架构专员", "架", "编写项目实施方案并绘制清晰的业务流程图", "让它起草一份机房巡检改造简明方案并画出流程图"],
        ["内网门户采编专员", "巡", "自动打开网页查资料、巡检门户并汇总简报", "直接让它打开百度或指定门户网站检索行业最新动态"],
    ])

    add_h2(doc, "1.3 一键「网页操作」：直接打开百度搜索并查看实时画面")
    add_para(doc, "输入框底栏提供清晰的「知识库 · 网页操作 · 技能与工具」三个按钮。直接在对话框输入：「打开百度帮我搜索“国家电网 迎峰度冬 保供电”，把前三条结果总结给我」，右侧会自动滑出「网页操作」实况栏，实时展示打开网页、输入关键词、点击搜索的每一步截图（带红框标记）；在左下角个人头像「设置 → 自动登录凭据」中还可加密保存一次统一认证密码，供访问内网系统遇到登录页时后台自动代填。")
    add_fig(doc, "01b_dsh_baidu_live_panel.png", "图 1-2 一键开启「网页操作」并查看百度搜索实时红框画面")
    add_fig(doc, "16_account_card.png", "图 1-3 个人设置弹窗（账户信息、自动登录凭据与偏好设置）")

    # 第二章
    add_h1(doc, "第二章：资料库 —— 个人空间、团队知识库与真 Office 在线协同（供试用人 B）")
    add_para(doc, "本章体验模板一键起草、浏览器内免下载直接用 OnlyOffice 原版多人编辑 Word/Excel/PPT、富文本云文档及团队知识库问答，配套样件见压缩包「第2章」目录。", bold_prefix="【试用准备】")
    add_h2(doc, "2.1 清晰结构：模板中心 + 我的空间 + 团队知识库")
    add_para(doc, "点击左侧「资料库」：\n"
             "· 模板中心：卡片式展示红头公文通知、会议纪要、专项汇报 PPT、项目预算表等 5 套通用模板，点「用它起草」直接带入对话生成新稿，点「复制并编辑」立即在个人空间生成副本并打开编辑器；\n"
             "· 我的空间（个人知识库）：自动合并个人上传文档与对话中 AI 生成的所有 Word/PPT/Excel 成果（顶部可按「全部 | 我创建的 | AI 对话产出」一键筛选，无需手动同步）；\n"
             "· 团队知识库：自动挂载本人所属部门知识库，也可点「+」新建跨部门项目库，多人共享协作。")
    add_fig(doc, "07_lib_template_workspace.png", "图 2-1 资料库模板中心卡片画廊与空间导航")

    add_h2(doc, "2.2 网页内直接原版编辑 Word / Excel / PPT（OnlyOffice）与富文本云文档")
    add_para(doc, "1. 真 Office 在线协同编辑：点左上角「+ 新建 / 上传」可直接新建空白 Word/Excel/PPT，或上传第2章包里的《01_部门年度安全管理制度.docx》与《02_重点项目排期与预算表.xlsx》；点开文档后直接在网页内唤起 OnlyOffice 原生编辑器，支持红头排版、表格公式、多人同时在线编辑与批注，关闭后自动保存新版本。\n"
             "2. 所见即所得云文档与整库问答：新建「在线云文档」提供类飞书富文本格式工具栏与「智能润色预览（左右对比采纳）」；将《03_员工考勤与差旅报销常见规定.docx》传进团队知识库后点右上角「基于此库对话问答」，即可针对整库提问出差住宿标准等细节。")
    add_fig(doc, "07b_lib_onlyoffice_word.png", "图 2-2 网页内直接唤起 OnlyOffice 原版 Word 多人协同编辑器")

    # 第三章
    add_h1(doc, "第三章：工具箱 —— 能力广场与一句话自建数字员工（供试用人 C）")
    add_para(doc, "本章体验 22 项公共能力管理、一键克隆官方数字员工及用一句话自动生成个人专属数字员工，配套样件见压缩包「第3章」目录。", bold_prefix="【试用准备】")
    add_h2(doc, "3.1 能力广场与一键「复制为我的数字员工」")
    add_para(doc, "在「工具箱 → 能力广场」可按数字员工、技能、连接器分类查看并一键开关；点开任一官方数字员工详情抽屉，点击「复制为我的数字员工」，即可克隆全套配置到个人工坊微调改写。")
    add_fig(doc, "22_toolbox.png", "图 3-1 工具箱能力广场（预装 8 位数字员工、12 项技能与 2 套工具连接器）")

    add_h2(doc, "3.2 我的工坊：「一句话智能生成配置」与上传技能共享")
    add_para(doc, "进入「我的工坊 → + 新建数字员工」，在顶部「一句话智能生成配置」输入框粘贴一句需求（如：「帮我做一个每周检查机房巡检表并汇总安全隐患通报的专员」），点「智能生成」即可自动填好名称、单字头像、头衔、简介、岗位职责说明与推荐技能，点保存 0 秒生效！也可上传第3章包里的《01_周报三段式提炼规范.md》新建个人技能，并点击「申请上架」共享给本部门或本单位。")
    add_fig(doc, "22b_workshop_fullpage_editor.png", "图 3-2 我的工坊整页编辑器（含一句话智能生成配置）")
    add_fig(doc, "22c_workshop_script_sandbox_run.png", "图 3-3 我的工坊技能脚本工作台（在线编写 Python/Playwright 脚本并在隔离沙箱试运行）")

    # 第四章
    add_h1(doc, "第四章：运营管理后台 —— 五大直观治理模块（供试用人 D / 管理员）")
    add_para(doc, "用管理员账号 dengjunlin 登录，直接点击左下角姓名旁的「管理后台」按钮一键进入。", bold_prefix="【快捷进入】")
    add_para(doc, "1. 运营概览：展示活跃人数、会话量、热门数字员工排行、常用管理向导与全中文最新管理动态（底层组件健康度收纳于右上角绿灯状态胶囊）。\n"
             "2. 组织与成员：左侧四级组织架构树 + 右侧成员表，点击任意部门即刻筛选成员、启停实例、设置管理员或调整容器 CPU/内存配额。\n"
             "3. 应用与能力中心：支持管理员直接点「+ 新建数字员工 / + 新建技能」在网页表单可视化创建或编辑官方能力，按组织树配置可见范围，并在「审核与合规巡检」一站式审批员工上架单。\n"
             "4. 知识与模板治理：直接在后台上传更新全员公共标准模板（支持直接调起 OnlyOffice 在线修改模板原件），查看全部门团队知识库容量。\n"
             "5. 模型、联网与审计：一键拨测与热切主备大模型；在「联网访问控制」一键切换「默认放行模式（零配置直接开百度）」与「严格白名单模式」（0 秒生效免重启容器，自带一键网址连通性测试）；在「安全审计回放」全中文筛选并全屏回放对话轨迹与网页操作红框截图。")
    add_fig(doc, "08_ops_home.png", "图 4-1 运营管理后台：运营概览与快捷治理向导")
    add_fig(doc, "08b_ops_org_tree.png", "图 4-2 组织与成员：左侧四级组织架构树与右侧成员管理")
    add_fig(doc, "26_ops_toolbox.png", "图 4-3 应用与能力中心：可视化新建数字员工与部门授权")
    add_fig(doc, "26c_ops_egress_baidu_ok.png", "图 4-4 模型、联网与审计：默认放行/严格白名单 0 秒切换与一键连通测试")

    MANUAL_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(MANUAL_DOCX))
    print("Saved:", MANUAL_DOCX)


def build_scenario_onboarding_manual():
    doc = new_doc(
        "信通千问（DSH 平台）业务场景与扩展能力接入手册",
        "底座两层脚本沙箱 · 复合脚本 Skill · Playwright 网页自动化 · MCP 连接器 · 独立业务场景全栈指南 · 2026-11",
    )
    add_para(
        doc,
        "「信通千问」定位为纯粹、稳固的多用户智能体平台底座（统一单点登录、四级组织权限树、每用户独立隔离容器、双模联网代理、受控网页环境、OnlyOffice 协同知识库与统一模型网关）。"
        "外部团队或业务部门在底座之上加脚本技能、加 Playwright 网页自动化、接业务数据库接口或像「智能督办」一样挂载整套独立前后端应用，均通过以下 6 类标准接口完成，无需修改底座仓库任何一行代码。",
    )

    add_h1(doc, "一、底座扩展全景与两层脚本运行环境（脚本跑在哪里？）")
    add_para(
        doc,
        "平台已内置两层现成的脚本与服务运行环境，二开团队无需额外寻找脚本执行机器：\n"
        "1. 第一层：每用户独立隔离容器沙箱（自动运行 Skill 脚本与 Playwright 网页脚本）—— 每位员工登录后拥有独立的 Linux 容器（Landlock 文件沙箱 + egress-proxy 受控出网），容器内已预装 Python 3 全套办公与数据分析库、Node 22 及受控浏览器环境（本地 8931 MCP 端口与 9222 CDP 端口）。员工或开发者不仅可在「工具箱 → 我的工坊 → 新建技能」网页内直接编写 Python / Playwright 脚本并点击「在沙箱中试运行」查看实时输出，保存后数字员工在对话中也会通过内置命令行工具自动在该容器沙箱内调用执行。\n"
        "2. 第二层：平台内网微服务网络（dsh-web-internal，运行共享 MCP 连接器与独立业务场景后端）—— 若脚本需要连接核心生产数据库（数据库密码不宜下发至个人容器）或需 7×24 小时常驻运行，则封装为独立 Docker 容器接入 dsh-web-internal 网络。",
    )
    add_table(doc, ["扩展路径（从轻到重）", "典型业务诉求", "运行位置", "上传与挂载入口"], [
        ["1. 复合脚本技能包 (Skill)", "用 Python 自动核对 Excel 预算表、解析 PDF、套红头 Word 母版", "每用户独立容器沙箱 (~/.dsh/skills/)", "工坊或管理后台「+ 新建技能」直接传 .zip 或在线写脚本试运行（0秒生效）"],
        ["2. 受控网页自动化 (Playwright)", "自动打开暂无 API 的老旧内网系统巡检、免密单点登录查表、百度检索", "每用户容器本地 8931(MCP) / 9222(CDP) 受控环境", "数字员工开启「网页操作能力」+ 绑定步骤或脚本 Skill + 后台配联网策略"],
        ["3. 工具连接器 (MCP)", "实时查询业务数据库、调用现有 ERP/工单微服务接口", "独立微服务容器或外部内网服务器", "工坊「+ 接入连接器」填 URL 直连，或后台传 .tgz 按组织树授权"],
        ["4. 岗位数字员工 (Preset)", "打包角色准则、3条引导词、脚本技能、MCP 与网页操作开关", "同构注册于会话工作台首屏九宫格", "工坊「一句话智能生成配置」或管理后台网页直接新建"],
        ["5. 独立业务场景 (App + Service)", "像「智能督办」一样新增左侧一级菜单、多页签界面与独立业务表", "前端挂载主导航 + 后端挂 /services/<名>/*", "compose.yml 叠加启动并登记后端路由 + 前端打 .tgz 上传后台授权部门"],
        ["6. 模板与知识库 (OnlyOffice)", "沉淀标准公文/合同/PPT 母版与部门规章库供检索及多人协同", "平台 PostgreSQL 全文分块库 + OnlyOffice", "资料库或管理后台「知识与模板治理」直接上传与在线编辑"],
    ])

    add_h1(doc, "二、带脚本与模板的复合 Skill 技能包开发规范")
    add_h2(doc, "2.1 在线编写试运行 vs 打包 .zip 上传")
    add_para(
        doc,
        "· 方式一（网页内直接写脚本并试运行）：进入「工具箱 → 我的工坊 → + 新建技能」，点击右上角「+ 添加 Python 脚本」或「+ 添加 Playwright 网页脚本」，即可在网页编辑器中直接编写代码，点击「在沙箱中试运行」立即在当前隔离容器中执行并查看控制台输出。\n"
        "· 方式二（打包 .zip 一键上传，适合带多个脚本与 Word/Excel 模板）：按下方标准目录打成普通 .zip 包（≤8MB），在个人工坊或「管理后台 → 应用与能力中心 → + 新建技能」直接选择 .zip 上传，平台自动解压至 ~/.dsh/skills/<技能ID>/ 并自动为 scripts/* 赋予可执行权限，0 秒热生效。",
    )
    add_code_block(doc, """excel-budget-checker.zip
├── SKILL.md                      # [必填] 写明何时触发、如何调用 scripts/ 脚本及输出要求
├── scripts/                      # [可选] Python / Node / Shell 脚本（自动赋 chmod 755）
│   └── check_table.py
└── resources/                    # [可选] 随包下发的标准母版或规则字典
    └── 核查通报标准模板.docx""")
    add_fig(doc, "22c_workshop_script_sandbox_run.png", "图 2-1 工坊内置脚本沙箱工作台：一键添加 Python / Playwright 脚本并实时试运行")

    add_h2(doc, "2.2 容器沙箱已预装的 Python / Node 运行库清单（免安装直接 import）")
    add_para(
        doc,
        "· 表格与数据分析：pandas、openpyxl、XlsxWriter、tabulate\n"
        "· 公文与演示生成：python-docx、python-pptx、reportlab、markdown、pyyaml\n"
        "· PDF 与网页解析：pdfplumber、pypdf、beautifulsoup4、lxml\n"
        "· 统计绘图与图像：matplotlib（已预装思源黑体/Noto CJK 中文字体，画中文图表不乱码）、Pillow\n"
        "· 系统与脚本工具：python3、node (v22)、curl、jq、qpdf、pdftoppm、zip/unzip",
    )

    add_h2(doc, "2.3 SKILL.md 调用包内脚本完整示例")
    add_code_block(doc, """---
name: budget-table-checker
description: 自动核对 Excel 预算费用明细表并生成核查通报 Word 文档
---
# 费用预算表自动核查步骤
1. 在终端定位并执行本技能自带的 Python 核查脚本：
   SKILL_SCRIPT=$(find ~/.dsh/skills -path "*/scripts/check_table.py" | head -n 1)
   python3 "$SKILL_SCRIPT" --input "<用户上传的Excel路径>" --output "./预算核查结果通报.docx"
2. 严格依据脚本打印的 JSON 统计结果回答，严禁口算编造数字；生成的 .docx 会自动同步至用户「资料库 → 我的空间」。""")

    add_h1(doc, "三、Playwright 网页自动操作扩展规范（对接无 API 的内外网系统）")
    add_h2(doc, "3.1 受控网页环境双端口架构与三大安全能力")
    add_para(
        doc,
        "每个用户容器内部均预置 browser-gate 安全门面，按需拉起已挂载双模出网代理（egress-proxy:3128）的受控网页环境（闲置 2 分钟自动回收内存）：\n"
        "· 端口 1（http://127.0.0.1:8931/mcp）：标准 MCP 网页工具门面，自动执行联网规则校验、遇到官方 ISC_SSO 单点登录页自动在内核免明文代填员工预存口令、每步自动绘制红框截图推送至右侧「网页操作」面板并归档至后台审计库。\n"
        "· 端口 2（http://127.0.0.1:9222）：标准 CDP 浏览器协议端口，供复杂 Node/Playwright 脚本通过 chromium.connectOverCDP('http://127.0.0.1:9222') 直接连接操控同一受控浏览器。\n"
        "· 联网策略配置：试用期「默认放行模式」直接可访问百度及各类门户；正式内网切换「严格白名单模式」后，管理员在后台填入目标系统根域名（如 oa.cqxt.sgcc.local）即可 0 秒免重启放行全部子域与页面静态资源，并可一键测试连通性。",
    )

    add_h2(doc, "3.2 两种落地方案选型")
    add_para(
        doc,
        "· 方案 A（零代码提示词驱动 · 推荐常规巡检与检索）：编写写明目标网址、菜单路径与提取字段的 SKILL.md，绑定到开启了「网页操作能力」的数字员工即可直接使用。\n"
        "· 方案 B（确定性脚本驱动 · 适合固定流程多页抓取或批量填报）：在 Skill 的 scripts/ 中放置调用 127.0.0.1:8931/mcp 或 9222 CDP 的脚本（见配套脚手架包《示例2_Playwright网页自动操作扩展模板》或在工坊点「+ 添加 Playwright 网页脚本」一键生成试运行）。",
    )

    add_h1(doc, "四、MCP 工具连接器开发与挂载规范")
    add_para(
        doc,
        "使用任意后端语言暴露单个 HTTP POST /mcp 接口（实现 JSON-RPC 2.0 的 initialize、notifications/initialized、tools/list、tools/call 四个方法）：\n"
        "1. 快速直连：在「工具箱 → 我的工坊 → + 接入连接器」填入服务 URL 与鉴权 Header（平台单向掩码加密保存，前端不回显明文），点「连接测试」即可使用。\n"
        "2. 正式上架：使用配套脚手架包《示例3》中的 pack_mcp_tgz.py 一键生成 .tgz 包，在「管理后台 → 应用与能力中心 → 上传能力包 (.tgz)」上传并按组织树勾选授权部门。",
    )
    add_code_block(doc, """{
  "jsonrpc": "2.0",
  "id": 1,
  "result": {
    "content": [{"type": "text", "text": "[{\\"asset_no\\": \\"EQ-01\\", \\"status\\": \\"正常\\"}]"}],
    "isError": false
  }
}""")

    add_h1(doc, "五、独立业务场景全栈接入规范（对标「智能督办」一场景一仓模式）")
    add_para(
        doc,
        "需要独立左侧一级导航菜单、复杂多页签界面与自管业务数据库表的大型场景（如智能督办、合同管理、运检工作台），独立建仓并按以下四条标准契约挂载：\n"
        "1. 容器叠加与路由登记：通过 docker compose -f ../dsh-web-intranet/deploy/docker-compose.yml -f compose.yml up -d 接入 dsh-web-internal 网络，提供 GET /healthz；通过环境变量 DSH_SEED_SERVICES 或管理后台「后端服务路由配置」注册为同源路径 /services/<场景名>/*。\n"
        "2. 统一单点登录态校验：直接校验同源 Cookie dsh-platform-session 获取当前登录实名用户；所有修改业务数据的写接口（POST/PUT/PATCH/DELETE）必须限制仅浏览器端会话可调（实例代理 Token 调用返回 403）。\n"
        "3. 只读同步四级组织树与人员：严禁直连底座表 SQL，统一携带场景服务令牌请求 GET http://platform:8000/api/idp/directory 获取省公司-单位-部门-班组四级树与人员岗位列表。\n"
        "4. 前端插件开发与部门授权：package.json 声明 dsh.kind='plugin'、dsh.appKind='business-app'（每次发版递增版本号），前端复用 @dsh-web/ui 组件库与 platformFetch，host.js 通过 globalThis[Symbol.for('dsh.hostHubToken')] 读取代理凭据轮询角标；打成 .tgz 上传管理后台后按四级组织树勾选开放单位/部门。",
    )

    add_h1(doc, "六、配套扩展开发脚手架包说明与上线前 8 项自检清单")
    add_para(
        doc,
        "配套压缩包《信通千问底座扩展开发手册与脚手架包.zip》已备好 4 套可直接运行与改写的工程模板：\n"
        "· 示例1_带Python脚本与模板的复合Skill包（含可直接拖入后台或工坊上传的 budget-table-checker.zip 成品包及源码）\n"
        "· 示例2_Playwright网页自动操作扩展模板（含零代码巡检模板 + 调本地 8931/9222 的 portal-inspector.zip 成品包及源码）\n"
        "· 示例3_标准MCP工具连接器服务端模板（含 FastAPI server.py、Dockerfile 与免 npm 一键打 .tgz 脚本 pack_mcp_tgz.py）\n"
        "· 示例4_独立业务场景前后端整仓脚手架（含叠加 compose.yml、后端登录态与组织树对接 app.py、前端一级菜单插件模板）\n\n"
        "【上线前 8 项自检】：① 底座仓零业务代码污染；② 复合 Skill 根目录含 SKILL.md 且脚本不写死个人路径；③ 前端插件通过 ui-lint.mjs 检查；④ 后端写接口拦截非浏览器调用；⑤ 外单位账号验证组织权限隔离；⑥ 接口异常直报中文原因不造假数据；⑦ 严格白名单模式下后台测试连通性通过；⑧ /healthz 健康检查绿灯。",
    )

    ONBOARD_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(ONBOARD_DOCX))
    print("Saved:", ONBOARD_DOCX)


def _make_docx_bytes(title: str, paragraphs: list[str]) -> bytes:
    doc = Document()
    h = doc.add_paragraph()
    h.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _zh_font(h.add_run(title), size=16, bold=True, color=DARK)
    for text in paragraphs:
        p = doc.add_paragraph()
        p.paragraph_format.line_spacing = Pt(20)
        _zh_font(p.add_run(text), size=11, color=DARK)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_expense_xlsx_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "各部门月度费用明细"
    headers = ["月份", "部门名称", "办公耗材费(元)", "差旅住宿费(元)", "会议培训费(元)", "备注"]
    ws.append(headers)
    fill = PatternFill("solid", fgColor="EDF6F4")
    for i in range(1, len(headers) + 1):
        ws.cell(1, i).font = Font(bold=True)
        ws.cell(1, i).fill = fill
    rows = [
        ["2026-10", "综合管理部", 4200, 6800, 3500, "含新员工入职培训教材印制"],
        ["2026-10", "技术发展部", 3100, 12500, 4800, "跨区县机房巡检差旅"],
        ["2026-10", "通信建设运维中心", 5600, 15200, 2200, "冬季防冻抢修耗材采购"],
        ["2026-10", "数字平台架构中心", 2800, 5400, 6000, "办公助手推广实操培训"],
        ["2026-10", "安全监察部", 1900, 8900, 3100, "消防器材专项抽检差旅"],
        ["2026-11", "综合管理部", 3900, 5200, 2000, "常规行政领用"],
        ["2026-11", "技术发展部", 3400, 9800, 3200, "年末项目验收差旅"],
        ["2026-11", "通信建设运维中心", 6100, 14600, 2600, "应急通信车检修配件"],
        ["2026-11", "数字平台架构中心", 2500, 4600, 4200, "知识库整理专项研讨"],
        ["2026-11", "安全监察部", 2100, 7600, 2800, "办公电脑安全抽查"],
    ]
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_schedule_xlsx_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "重点项目排期与预算跟踪"
    headers = ["序号", "项目名称", "负责部门", "计划完成时间", "预算金额(万元)", "已执行金额(万元)", "当前进展"]
    ws.append(headers)
    fill = PatternFill("solid", fgColor="EDF6F4")
    for i in range(1, len(headers) + 1):
        ws.cell(1, i).font = Font(bold=True)
        ws.cell(1, i).fill = fill
    for r in [
        [1, "老旧机房精密空调与UPS电源更换", "通信建设运维中心", "2026-12-20", 85.0, 62.5, "主设备已到货安装，待带载测试"],
        [2, "办公园区安防门禁与消防告警联动改造", "安全监察部", "2026-12-15", 42.0, 38.0, "1-5楼已完工，剩余地下车库联调"],
        [3, "基层班组智能办公模板与知识库建设", "数字平台架构中心", "2026-12-25", 36.0, 29.0, "已完成制度入库与首轮试用"],
    ]:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_platform_trial_zip():
    if TRIAL_ZIP.exists():
        TRIAL_ZIP.unlink()

    ch1_draft = (
        "【请把下面这段零散要点发给「公文拟稿专员」，说：请按正式通知公文格式整理并生成 Word 文档】\n\n"
        "下周开始气温降得厉害，公司打算在12月1号到12月15号搞一次冬季办公楼和机房用电、消防安全大检查。"
        "要求各部门先自己查一遍办公室有没有违规用大功率取暖器、插线板老化，通信中心重点查各个机房UPS和空调，"
        "安监部下周五带队抽查，有问题必须在12月18号前改完，联系人王睿，电话内线8023。"
    )
    ch1_prompts = (
        "====================================================================\n"
        "第 1 章（试用人 A · 推荐账号 liwenxin / 密码 Cqep.1234）直接复制提问示例\n"
        "====================================================================\n\n"
        "1.【测网页自动操作 · 打开百度搜索并看右侧实时红框画面】\n"
        "打开百度帮我搜索“国家电网 迎峰度冬 保供电”，把搜索结果前三条的核心内容总结给我。\n\n"
        "2.【测汇报 PPT 专家 · 直接生成 .pptx 课件】\n"
        "请帮我制作一份《2026年四季度部门安全生产与重点项目推进汇报》PPT，包含工作亮点、存在不足和下月计划，生成 .pptx 文件。\n\n"
        "3.【测数据分析专家 · 配合上传本目录 02 号 Excel 表】\n"
        "请汇总这张费用明细表里每个部门 10-11 月的总开支，找出差旅费最高的两个部门，并画一张中文对比柱状图。\n\n"
        "4.【测合同审校顾问 · 配合上传本目录 03 号合同 Word】\n"
        "请帮我审查这份机房维保采购合同草稿，挑出付款条件、违约责任和服务响应时间里的风险点，并给出修改建议文字。\n"
    )
    ch1_contract = _make_docx_bytes(
        "机房空调与电源设备年度维保服务合同（待审校草稿）",
        [
            "甲方：××信息通信分公司      乙方：××设备维保服务有限公司",
            "第一条 服务内容：乙方负责甲方本部核心机房4台精密空调及2套UPS电源的日常维护与故障抢修。",
            "第二条 合同总价与付款方式：合同含税总价人民币 186000 元（大写：壹拾捌万陆仟元整）。合同签订后 3 日内甲方向乙方一次性支付 100% 全款（故意设置的风险点1：未留质保尾款与阶段验收挂钩）。",
            "第三条 故障响应时间：机房设备发生紧急停机故障时，乙方应在接到通知后 72 小时内派员到场处理（故意设置的风险点2：核心机房响应过慢）。",
            "第四条 违约责任：甲方逾期付款每日按 5% 支付违约金；乙方未能修复故障的不承担赔偿责任（故意设置的风险点3：权利义务严重不对等）。",
        ],
    )

    ch2_safety_doc = _make_docx_bytes(
        "部门办公区域冬季安全用电与保密管理日常规定",
        [
            "一、下班离开工位前，须随手关闭电脑显示器、打印机及饮水机电源，严禁私拉乱接插线板或使用明火取暖电器。",
            "二、内部会议材料与项目合同须妥善存放在部门知识库或文件柜内，不得拍照发至外部社交群。",
            "三、试用提示：上传本文档到「资料库」后，直接点开即可在网页内用 OnlyOffice 原版修改文字、加粗标红或添加批注，关闭后自动保存新版本！",
        ],
    )
    ch2_rag_doc = _make_docx_bytes(
        "员工考勤休假与差旅报销常见标准速查手册",
        [
            "第一条 工作时间与请休假：工作日作息时间为上午 8:30-12:00，下午 14:00-17:30。年休假须提前 3 个工作日在系统提交申请。",
            "第二条 差旅住宿费标准：一般员工赴一线城市（北京、上海、广州、深圳）出差住宿费上限为 500 元/人·天，赴省会及其他地市出差住宿费上限为 380 元/人·天。",
            "第三条 伙食与市内交通补助：出差伙食补助标准为 100 元/人·天，市内交通补助标准为 80 元/人·天，凭出差审批单据实核算。",
            "第四条 报销时限要求：出差结束后须在 15 个工作日内备齐发票与审批单完成财务报销。",
        ],
    )

    ch3_skill_md = (
        "---\n"
        "name: weekly-three-part-summary\n"
        "description: 部门周报三段式精炼改写规范（亮点成效+量化数字+下周节点）\n"
        "---\n\n"
        "# 部门周报三段式精炼改写规范\n\n"
        "当用户发来零散的本周工作记录时，请严格整理为以下三段结构，每条控制在 60 字以内：\n"
        "1. **本周核心完成项**（必须提取具体数量、比例或完成日期，删除套话）；\n"
        "2. **需协调事项与风险提示**（无风险则写“各项进度受控，暂无跨部门卡点”）；\n"
        "3. **下周具体排期计划**（写明具体责任事项与预计完成星期几）。\n"
    )
    ch3_ideas = (
        "====================================================================\n"
        "第 3 章（试用人 C · 推荐账号 shenzhenghua 或 linjing）工坊一句话生成灵感\n"
        "====================================================================\n\n"
        "进入「工具箱 → 我的工坊 → + 新建数字员工」，把下面任意一句复制到顶部「一句话智能生成配置」框点生成：\n\n"
        "灵感 1：帮我做一个每周检查各班组机房巡检记录表、挑出漏检隐患并自动写成通报通知的专员\n\n"
        "灵感 2：帮我做一个专门负责给新入职员工解答考勤报销制度、说话温和条理清晰的行政答疑助手\n\n"
        "灵感 3：帮我做一个能打开百度收集电力行业最新政策新闻并整理成三百字早报的资讯秘书\n"
    )

    ch4_tpl_doc = _make_docx_bytes(
        "××单位跨部门工作联系单（标准模板）",
        [
            "编号：联系单〔2026〕第___号",
            "发出部门：【请填写发出部门】          接收部门：【请填写配合部门】          要求反馈日期：2026年__月__日",
            "一、商请配合工作背景与事项说明：\n    【请在此简明填写需要兄弟部门协助办理的具体事项、依据及交付物要求】",
            "二、接收部门办理意见与反馈结果：\n    【由接收部门填写办理情况与联络人】",
        ],
    )
    ch4_checklist = (
        "====================================================================\n"
        "第 4 章（试用人 D · 管理员账号 dengjunlin / 密码 Cqep.1234）管理后台走查表\n"
        "====================================================================\n\n"
        "1. 快捷进入：登录工作台后，直接点击左下角「邓钧霖」旁边的「管理后台」按钮直达后台。\n"
        "2. 运营概览：查看活跃人数、热门数字员工排行与全中文管理动态；点击右上角绿灯「系统服务正常」抽屉查看组件健康状态。\n"
        "3. 组织与成员：点击左侧组织架构树不同部门筛选成员；切到「实例资源与回收配额」查看 CPU/内存与回收时长配置。\n"
        "4. 应用与能力中心：点击右上角「+ 新建数字员工」在网页表单直接新建一位官方数字员工；点击某项能力的「授权范围」按部门勾选权限。\n"
        "5. 知识与模板治理：上传本目录《01_跨部门工作联系单标准模板.docx》至公共标准模板库，并点击「在线编辑」直接调起 OnlyOffice 修改模板。\n"
        "6. 模型、联网与审计：在「联网访问控制」查看「默认放行模式 / 严格白名单模式」一键切换，输入 https://www.baidu.com 点击「测试连通性」；在「安全审计回放」点击任一会话「回放」查看完整对话与网页红框截图。\n"
    )

    with zipfile.ZipFile(TRIAL_ZIP, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(MANUAL_DOCX, arcname="信通千问平台试用资料包/00_先看我_DSH平台分章试用操作手册.docx")
        zf.write(ONBOARD_DOCX, arcname="信通千问平台试用资料包/00_二开与场景团队参考_DSH平台场景接入手册.docx")

        zf.writestr("信通千问平台试用资料包/第1章_对话与数字员工_给试用人A/01_发给公文专员改写_冬季安全检查通知草稿要点.txt", ch1_draft.encode("utf-8"))
        zf.writestr("信通千问平台试用资料包/第1章_对话与数字员工_给试用人A/02_传给数据分析专家_各部门办公耗材与差旅月度明细表.xlsx", _make_expense_xlsx_bytes())
        zf.writestr("信通千问平台试用资料包/第1章_对话与数字员工_给试用人A/03_传给合同审校顾问_机房维保采购合同草稿.docx", ch1_contract)
        zf.writestr("信通千问平台试用资料包/第1章_对话与数字员工_给试用人A/04_直接复制提问清单_含百度搜索网页操作示例.txt", ch1_prompts.encode("utf-8"))

        zf.writestr("信通千问平台试用资料包/第2章_资料库与真Office协同_给试用人B/01_上传测网页内真Word编辑_部门冬季安全用电规定.docx", ch2_safety_doc)
        zf.writestr("信通千问平台试用资料包/第2章_资料库与真Office协同_给试用人B/02_上传测网页内真Excel编辑_重点项目排期与预算表.xlsx", _make_schedule_xlsx_bytes())
        zf.writestr("信通千问平台试用资料包/第2章_资料库与真Office协同_给试用人B/03_传进团队知识库测AI精准问答_员工考勤与差旅报销标准.docx", ch2_rag_doc)

        zf.writestr("信通千问平台试用资料包/第3章_工具箱与一句话建员工_给试用人C/01_上传进工坊新建技能_周报三段式精炼改写规范.md", ch3_skill_md.encode("utf-8"))
        zf.writestr("信通千问平台试用资料包/第3章_工具箱与一句话建员工_给试用人C/02_一句话AI自动生成数字员工_复制体验清单.txt", ch3_ideas.encode("utf-8"))

        zf.writestr("信通千问平台试用资料包/第4章_管理后台五模块_给试用人D/01_后台上传至公共模板库测试_跨部门工作联系单模板.docx", ch4_tpl_doc)
        zf.writestr("信通千问平台试用资料包/第4章_管理后台五模块_给试用人D/02_管理后台五模块逐项走查表.txt", ch4_checklist.encode("utf-8"))

    print("Saved:", TRIAL_ZIP, f"({TRIAL_ZIP.stat().st_size / 1024:.1f} KB)")


def build_extension_starter_kit_zip():
    if EXT_KIT_ZIP.exists():
        EXT_KIT_ZIP.unlink()

    # 示例 1：带 Python 脚本与 Word 模板的复合 Skill 包
    ex1_skill_md = (
        "---\n"
        "name: budget-table-checker\n"
        "description: 自动核对 Excel 费用预算明细表的科目汇总、超支项并生成核查通报 Word 文档\n"
        "---\n\n"
        "# 部门费用预算明细表自动核查技能\n\n"
        "当用户上传 `.xlsx` 费用表或要求核对预算异常并出通报时，在容器沙箱运行本技能内置脚本：\n\n"
        "```bash\n"
        "SKILL_SCRIPT=$(find ~/.dsh/skills -path '*/scripts/check_table.py' | head -n 1)\n"
        "python3 \"$SKILL_SCRIPT\" --input \"<用户上传的Excel路径>\" --output \"./预算核查结果通报.docx\"\n"
        "```\n\n"
        "严格依据脚本标准输出打印的 JSON 统计数字汇报，生成的 `.docx` 会自动同步至用户的「资料库 → 我的空间」。\n"
    )
    ex1_py = (
        '"""费用预算明细表自动核查与 Word 通报生成脚本（运行于隔离容器沙箱）"""\n'
        "import argparse, json, os\n"
        "import openpyxl\n"
        "from docx import Document\n\n"
        "def main():\n"
        "    ap = argparse.ArgumentParser()\n"
        "    ap.add_argument('--input', default='')\n"
        "    ap.add_argument('--output', default='预算核查结果通报.docx')\n"
        "    args = ap.parse_args()\n"
        "    total = 0.0\n"
        "    rows_checked = 0\n"
        "    if args.input and os.path.isfile(args.input):\n"
        "        wb = openpyxl.load_workbook(args.input, data_only=True)\n"
        "        ws = wb.active\n"
        "        for row in list(ws.iter_rows(values_only=True))[1:]:\n"
        "            nums = [float(x) for x in row if isinstance(x, (int, float))]\n"
        "            if nums:\n"
        "                total += sum(nums)\n"
        "                rows_checked += 1\n"
        "    doc = Document()\n"
        "    doc.add_heading('部门费用与预算自动核查结果通报', level=1)\n"
        "    doc.add_paragraph(f'核查数据行数：{rows_checked} 行；累计核算金额：{total:.2f} 元。')\n"
        "    doc.save(args.output)\n"
        "    print(json.dumps({'ok': True, 'rows_checked': rows_checked, 'total_amount': round(total, 2), 'output_docx': os.path.abspath(args.output)}, ensure_ascii=False))\n\n"
        "if __name__ == '__main__':\n"
        "    main()\n"
    )
    ex1_tpl = _make_docx_bytes("部门预算执行核查通报（随包参考母版）", ["一、核查概况", "二、存在异常明细", "三、整改要求"])
    ex1_zip_buf = io.BytesIO()
    with zipfile.ZipFile(ex1_zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as szf:
        szf.writestr("SKILL.md", ex1_skill_md.encode("utf-8"))
        szf.writestr("scripts/check_table.py", ex1_py.encode("utf-8"))
        szf.writestr("resources/核查通报参考母版.docx", ex1_tpl)

    # 示例 2：Playwright 网页自动操作扩展模板（8931 MCP + 9222 CDP）
    ex2_skill_md = (
        "---\n"
        "name: portal-web-inspector\n"
        "description: 调用容器内置受控浏览器自动打开指定门户或搜索引擎巡检页面内容并留存红框截图\n"
        "---\n\n"
        "# 门户网页自动巡检技能\n\n"
        "需要按固定流程巡检目标网址时，运行包内确定性巡检脚本（自动走双模出网代理、SSO免密代填与右侧红框实况）：\n\n"
        "```bash\n"
        "PW_SCRIPT=$(find ~/.dsh/skills -path '*/scripts/portal_inspector.py' | head -n 1)\n"
        "python3 \"$PW_SCRIPT\" \"https://www.baidu.com\"\n"
        "```\n"
    )
    ex2_py = (
        '"""通过容器本地 127.0.0.1:8931/mcp 驱动受控 Playwright 浏览器巡检网页"""\n'
        "import json, sys, urllib.request\n\n"
        "URL = 'http://127.0.0.1:8931/mcp'\n"
        "def rpc(payload, sid=None):\n"
        "    h = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'}\n"
        "    if sid: h['Mcp-Session-Id'] = sid\n"
        "    req = urllib.request.Request(URL, data=json.dumps(payload).encode(), headers=h, method='POST')\n"
        "    with urllib.request.urlopen(req, timeout=40) as r:\n"
        "        return r.read().decode('utf-8', errors='replace'), (r.headers.get('Mcp-Session-Id') or sid)\n\n"
        "target = sys.argv[1] if len(sys.argv) > 1 else 'https://www.baidu.com'\n"
        "_, sid = rpc({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2024-11-05', 'capabilities': {}, 'clientInfo': {'name': 'inspector', 'version': '1.0'}}})\n"
        "try: rpc({'jsonrpc': '2.0', 'method': 'notifications/initialized', 'params': {}}, sid)\n"
        "except Exception: pass\n"
        "out, _ = rpc({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'browser_navigate', 'arguments': {'url': target}}}, sid)\n"
        "print('巡检目标:', target)\n"
        "print(out[:800])\n"
    )
    ex2_cdp_mjs = (
        "// 进阶：通过本地 127.0.0.1:9222 CDP 端口直接挂载 Playwright 控制多分页抓取\n"
        "import { createRequire } from 'node:module';\n"
        "const require = createRequire('/usr/local/lib/node_modules/@playwright/mcp/package.json');\n"
        "const { chromium } = require('playwright-core');\n"
        "const browser = await chromium.connectOverCDP('http://127.0.0.1:9222');\n"
        "const ctx = browser.contexts()[0] || await browser.newContext();\n"
        "const page = await ctx.newPage();\n"
        "await page.goto(process.argv[2] || 'https://www.baidu.com', { waitUntil: 'domcontentloaded' });\n"
        "console.log(JSON.stringify({ ok: true, title: await page.title(), url: page.url() }));\n"
        "await page.close();\n"
        "await browser.close();\n"
    )
    ex2_zip_buf = io.BytesIO()
    with zipfile.ZipFile(ex2_zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as szf:
        szf.writestr("SKILL.md", ex2_skill_md.encode("utf-8"))
        szf.writestr("scripts/portal_inspector.py", ex2_py.encode("utf-8"))
        szf.writestr("scripts/batch_cdp.mjs", ex2_cdp_mjs.encode("utf-8"))

    # 示例 3：标准 MCP 工具连接器服务端模板 + 免 npm 打包脚本
    ex3_server_py = (
        '"""标准 streamable-http MCP 工具连接器最小可运行模板（FastAPI）"""\n'
        "from fastapi import FastAPI, Request\n\n"
        "app = FastAPI()\n"
        "TOOLS = [{\n"
        "    'name': 'query_device_ledger',\n"
        "    'description': '按关键词查询设备维保台账状态',\n"
        "    'inputSchema': {'type': 'object', 'properties': {'keyword': {'type': 'string'}}, 'required': ['keyword']},\n"
        "}]\n\n"
        "@app.get('/healthz')\n"
        "def healthz(): return {'ok': True}\n\n"
        "@app.post('/mcp')\n"
        "async def mcp_endpoint(request: Request):\n"
        "    body = await request.json()\n"
        "    m, rid = body.get('method'), body.get('id')\n"
        "    if m == 'initialize':\n"
        "        return {'jsonrpc': '2.0', 'id': rid, 'result': {'protocolVersion': '2024-11-05', 'capabilities': {'tools': {}}, 'serverInfo': {'name': 'demo-mcp', 'version': '1.0.0'}}}\n"
        "    if m == 'notifications/initialized':\n"
        "        return {'jsonrpc': '2.0', 'result': {}}\n"
        "    if m == 'tools/list':\n"
        "        return {'jsonrpc': '2.0', 'id': rid, 'result': {'tools': TOOLS}}\n"
        "    if m == 'tools/call':\n"
        "        kw = ((body.get('params') or {}).get('arguments') or {}).get('keyword', '')\n"
        "        return {'jsonrpc': '2.0', 'id': rid, 'result': {'content': [{'type': 'text', 'text': f'设备[{kw}]在运正常，下次维保日期 2026-12-30'}], 'isError': False}}\n"
        "    return {'jsonrpc': '2.0', 'id': rid, 'error': {'code': -32601, 'message': 'Method not found'}}\n"
    )
    ex3_pack_py = (
        '"""免安装 npm，用纯 Python 一键生成可上传管理后台的 MCP .tgz 能力包"""\n'
        "import io, json, tarfile\n"
        "manifest = {\n"
        "    'name': 'mcp-device-ledger',\n"
        "    'version': '1.0.0',\n"
        "    'description': '实时查询机房设备与固定资产维保台账接口',\n"
        "    'dsh': {\n"
        "        'kind': 'mcp',\n"
        "        'title': '设备维保台账查询',\n"
        "        'mcp': {'transport': 'streamable-http', 'url': 'http://device-mcp:8200/mcp'},\n"
        "    },\n"
        "}\n"
        "raw = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\\n').encode('utf-8')\n"
        "with tarfile.open('mcp-device-ledger-1.0.0.tgz', 'w:gz') as tf:\n"
        "    ti = tarfile.TarInfo('package/package.json'); ti.size = len(raw)\n"
        "    tf.addfile(ti, io.BytesIO(raw))\n"
        "print('已生成 mcp-device-ledger-1.0.0.tgz，可直接前往管理后台上传！')\n"
    )

    # 示例 4：独立业务场景全栈脚手架（对标 dsh-supervision）
    ex4_compose = (
        "# 独立业务场景叠加编排：docker compose -f ../dsh-web-intranet/deploy/docker-compose.yml -f compose.yml up -d --build\n"
        "services:\n"
        "  demo-scenario:\n"
        "    build: ./service\n"
        "    environment:\n"
        "      DSH_PLATFORM_SECRET: ${DSH_PLATFORM_SECRET}\n"
        "      DSH_DEMO_API_TOKEN: ${DSH_DEMO_API_TOKEN:-demo-svc-tok}\n"
        "      DSH_LLM_GATEWAY_URL: ${DSH_LLM_GATEWAY_URL}\n"
        "      LITELLM_MASTER_KEY: ${LITELLM_MASTER_KEY}\n"
        "    networks:\n"
        "      - internal\n"
        "  platform:\n"
        "    environment:\n"
        "      DSH_SEED_SERVICES: '[{\"name\":\"demo-scenario\",\"url\":\"http://demo-scenario:8000\",\"token\":\"${DSH_DEMO_API_TOKEN:-demo-svc-tok}\",\"title\":\"示例应用\"}]'\n"
    )
    ex4_service_py = (
        '"""独立业务场景后端最小模板：复用底座单点登录 Cookie + 只读拉取 ISC 四级组织树"""\n'
        "import os, httpx\n"
        "from fastapi import FastAPI, HTTPException, Request\n"
        "from itsdangerous import URLSafeTimedSerializer\n\n"
        "app = FastAPI()\n"
        "SECRET = os.environ.get('DSH_PLATFORM_SECRET', '')\n"
        "SVC_TOK = os.environ.get('DSH_DEMO_API_TOKEN', '')\n"
        "signer = URLSafeTimedSerializer(SECRET, salt='dsh-platform-session')\n\n"
        "def current_browser_user(req: Request) -> str:\n"
        "    raw = req.cookies.get('dsh-platform-session', '')\n"
        "    if not raw:\n"
        "        raise HTTPException(401, '请先通过平台统一入口登录')\n"
        "    data = signer.loads(raw, max_age=86400 * 7)\n"
        "    return data['u']\n\n"
        "@app.get('/healthz')\n"
        "def healthz(): return {'ok': True}\n\n"
        "@app.get('/services/demo-scenario/api/me-and-orgs')\n"
        "async def me_and_orgs(req: Request):\n"
        "    user = current_browser_user(req)\n"
        "    async with httpx.AsyncClient(timeout=10) as cli:\n"
        "        r = await cli.get('http://platform:8000/api/idp/directory', headers={'Authorization': f'token {SVC_TOK}'})\n"
        "    return {'user': user, 'directory': r.json()}\n"
    )
    ex4_pkg_json = json.dumps({
        "name": "dsh-web-demo-scenario",
        "version": "1.0.0",
        "description": "独立业务场景一级菜单插件脚手架",
        "dsh": {
            "kind": "plugin",
            "appKind": "business-app",
            "title": "示例业务",
            "bundle": {"patch": "./cordis.patch.yml"},
            "client": {"platform": "web", "entry": "./lib/client.js", "inject": ["slots", "routes", "locale"]},
        },
    }, ensure_ascii=False, indent=2) + "\n"

    with zipfile.ZipFile(EXT_KIT_ZIP, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(ONBOARD_DOCX, arcname="信通千问底座扩展开发手册与脚手架包/00_先看我_DSH平台场景与扩展能力接入手册.docx")

        p1 = "信通千问底座扩展开发手册与脚手架包/示例1_带Python脚本与模板的复合Skill包"
        zf.writestr(f"{p1}/budget-table-checker(可直接上传工坊或管理后台).zip", ex1_zip_buf.getvalue())
        zf.writestr(f"{p1}/源码参考/SKILL.md", ex1_skill_md.encode("utf-8"))
        zf.writestr(f"{p1}/源码参考/scripts/check_table.py", ex1_py.encode("utf-8"))
        zf.writestr(f"{p1}/源码参考/resources/核查通报参考母版.docx", ex1_tpl)

        p2 = "信通千问底座扩展开发手册与脚手架包/示例2_Playwright网页自动操作扩展模板"
        zf.writestr(f"{p2}/portal-inspector(可直接上传工坊或管理后台).zip", ex2_zip_buf.getvalue())
        zf.writestr(f"{p2}/源码参考/SKILL.md", ex2_skill_md.encode("utf-8"))
        zf.writestr(f"{p2}/源码参考/scripts/portal_inspector.py", ex2_py.encode("utf-8"))
        zf.writestr(f"{p2}/源码参考/scripts/batch_cdp.mjs", ex2_cdp_mjs.encode("utf-8"))

        p3 = "信通千问底座扩展开发手册与脚手架包/示例3_标准MCP工具连接器服务端模板"
        zf.writestr(f"{p3}/server.py", ex3_server_py.encode("utf-8"))
        zf.writestr(f"{p3}/pack_mcp_tgz.py", ex3_pack_py.encode("utf-8"))

        p4 = "信通千问底座扩展开发手册与脚手架包/示例4_独立业务场景前后端整仓脚手架"
        zf.writestr(f"{p4}/compose.yml", ex4_compose.encode("utf-8"))
        zf.writestr(f"{p4}/service/app.py", ex4_service_py.encode("utf-8"))
        zf.writestr(f"{p4}/plugin/dsh-web-demo-scenario/package.json", ex4_pkg_json.encode("utf-8"))
        zf.writestr(
            f"{p4}/plugin/dsh-web-demo-scenario/cordis.patch.yml",
            "- insert:\n    - id: dsh-web-demo-scenario\n      name: ./host.js\n".encode("utf-8"),
        )

    print("Saved:", EXT_KIT_ZIP, f"({EXT_KIT_ZIP.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    build_platform_trial_manual()
    build_scenario_onboarding_manual()
    if missing:
        raise SystemExit(
            f"Fail-Loud: 缺少实机浏览器截图文件，拒绝生成残缺操作手册（可通过 DSH_MANUAL_SHOTS_DIR 指定目录）: {missing}"
        )
    build_platform_trial_zip()
    build_extension_starter_kit_zip()
