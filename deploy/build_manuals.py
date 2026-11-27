"""生成平台底座两套正式 Word 交付手册 + 四章分人试用上传资料包（信通千问平台试用资料包.zip）：
1. docs/DSH平台操作手册.docx —— 与 docs/manual.md 同源（日常易懂大白话，4 章供 4 位同事独立并行试用）
2. docs/DSH平台场景接入手册.docx —— 与 docs/scenario-onboarding.md 同源（全形态场景与扩展接入规范）
3. docs/信通千问平台试用资料包.zip —— 内含总手册 + 按第1~4章分好的可直接上传试玩的 Word/Excel/Markdown/提示词样件
"""
from __future__ import annotations

import io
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
        "覆盖前端业务应用 / 独立后端 / Skill 技能 / MCP 连接器 / 数字员工 / 受控 Playwright / OnlyOffice 协同全规范 · 2026-11",
    )
    add_para(
        doc,
        "本手册面向基于「信通千问」底座扩展垂直业务场景（如智能督办、知识问答、运检助手、合同审校等）的研发与实施团队。"
        "平台底座保持纯粹通用边界，一切业务应用与增强能力均通过以下六类标准接口规范开发、配置联网策略并按 ISC 组织架构树授权开放。",
    )

    add_h1(doc, "一、六类标准接入形态选型表")
    add_table(doc, ["接入类型", "适用业务诉求", "员工端入口位置", "权限与安全机制"], [
        ["1. 前端业务应用 (App Plugin)", "专属多页签界面、台账表单、统计驾驶舱", "左侧一级主导航栏自动平铺显示", "管理后台按 ISC 组织树授权 + 共享 @dsh-web/ui 设计系统"],
        ["2. 独立场景后端 (Service)", "独立业务表、多人审批流、定时任务与导出", "同源挂载于 /services/<服务名>/*", "复用 dsh-platform-session 登录态 + 只读调底座组织名录 API"],
        ["3. 专业技能包 (Skill)", "专业制度规则、公文体例、Python/Office 脚本", "对话左下角「技能与工具」或绑入数字员工", "支持后台网页直建或上传含 scripts/ 的 .zip/.tgz 包"],
        ["4. 工具连接器 (MCP)", "实时查业务库、精确公式计算、调内网微服务", "对话左下角「技能与工具」或绑入数字员工", "JSON-RPC 2.0 streamable-http + egress-proxy 实时放行 + 掩码密钥"],
        ["5. 数字员工预设 (Preset)", "按岗位打包角色指令、引导词、技能与工具", "新会话首屏九宫格 + 左栏按员工分组", "后台网页可视化新建或 .tgz 导入，0 秒热生效"],
        ["6. 受控网页操作 (Playwright)", "对接暂无接口的老旧 Web 系统巡检、填报与搜索", "对话左下角「网页操作」开关 + 右侧截图栏", "8931 门面 + 双模联网代理 + ISC 密码免明文代填 + 逐帧红框审计"],
    ])

    add_h1(doc, "二、前端业务应用与独立后端接入要点")
    add_para(doc, "1. 前端插件结构：包含 package.json（声明 dsh.kind='plugin'、dsh.appKind='business-app'，发版递增版本号）、cordis.patch.yml、host.js 与经 esbuild 编译包裹 window.__ModuleLoader__.load 的 lib/client.js；前端统一通过 @dsh-web/ui 的 platformFetch 请求后端，host.js 通过 globalThis[Symbol.for('dsh.hostHubToken')] 读取代理凭据。\n"
             "2. 后端服务契约：独立 compose.yml 接入 dsh-web-internal 网络并提供 /healthz，通过 DSH_SEED_SERVICES 或管理后台「应用与能力中心 → 后端服务路由配置」注册；严禁直连底座表 SQL，统一调 GET /api/idp/directory 消费组织架构与人员；AI 统一调 DSH_LLM_GATEWAY_URL（dsh-default）。")

    add_h1(doc, "三、Skills 技能包与 MCP 连接器开发规范")
    add_para(doc, "1. 技能包：简单规则可直接在管理后台或个人工坊网页新建；含 Python 脚本与模板的复合技能将 SKILL.md、scripts/、resources/ 打包为 .zip 或 .tgz 上传（容器已预装 python-docx、python-pptx、openpyxl、pandas、matplotlib、pdfplumber 及 LibreOffice 渲染工具）。\n"
             "2. MCP 连接器：暴露 HTTP POST JSON-RPC 2.0 端点（initialize / notifications/initialized / tools/list / tools/call）；严格白名单模式下在管理后台添加目标域名或网段即可 0 秒实时放行。")
    add_code_block(doc, """{
  "jsonrpc": "2.0",
  "id": 1,
  "result": {
    "content": [{"type": "text", "text": "{\\"status\\": \\"ok\\", \\"data\\": [...]}"}],
    "isError": false
  }
}""")

    add_h1(doc, "四、数字员工、受控 Playwright 网页自动化与 OnlyOffice 协同")
    add_para(doc, "1. 受控网页自动化四步落地：① 在管理后台「联网访问控制」确认策略（试用期默认放行直接可达；封闭内网切严格白名单后登记目标系统根域名，0 秒生效免重启并可一键测试连通性）；② 员工在个人设置「自动登录凭据」加密预存本人认证口令，命中官方 ISC_SSO 登录页时底层自动代填；③ 编写页面操作 Skill 绑定数字员工；④ 右侧栏实时查看红框截图，后台审计中心随时全屏回放。\n"
             "2. 知识库与 OnlyOffice 协同：数字员工通过内置 platform 工具检索授权个人空间与团队知识库，产出的 .docx/.xlsx/.pptx 自动归入用户「我的空间」并支持浏览器内 OnlyOffice 多人实时协同修订。")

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


if __name__ == "__main__":
    build_platform_trial_manual()
    build_scenario_onboarding_manual()
    if missing:
        raise SystemExit(
            f"Fail-Loud: 缺少实机浏览器截图文件，拒绝生成残缺操作手册（可通过 DSH_MANUAL_SHOTS_DIR 指定目录）: {missing}"
        )
    build_platform_trial_zip()
