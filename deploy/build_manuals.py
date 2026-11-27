"""生成平台底座两套正式 Word 交付手册 + 五章分模块功能测试资料包 + 底座扩展开发脚手架包：
1. docs/DSH平台操作手册.docx —— 与 docs/manual.md 同源（5 章功能模块并行测试手册，1 人测 1 章）
2. docs/DSH平台场景接入手册.docx —— 与 docs/scenario-onboarding.md 同源（五级准入机制 + 十条安全红线 + 六大技术契约）
3. docs/信通千问平台试用资料包.zip —— 含测试手册 + 预填《01_信通千问平台分章试用走查与优化反馈表.xlsx》+ 第1~5章测试样件
4. docs/信通千问底座扩展开发手册与脚手架包.zip —— 含接入手册 + 《01_扩展能力与业务场景准入安全评审表.xlsx》+ 4套完整可运行工程脚手架
"""
from __future__ import annotations

import io
import json
import math
import os
import tarfile
import zipfile
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from pptx import Presentation
from pptx.util import Inches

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


# ==============================================================================
# Word (.docx) 排版工具函数
# ==============================================================================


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


def _shade_cell(cell, hex_color: str = "E6F2EF"):
    shading_elm = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>')
    cell._tc.get_or_add_tcPr().append(shading_elm)


def new_doc(title: str, sub: str) -> Document:
    doc = Document()
    sec = doc.sections[0]
    sec.top_margin = Cm(2.2)
    sec.bottom_margin = Cm(2.2)
    sec.left_margin = Cm(2.2)
    sec.right_margin = Cm(2.2)
    st = doc.styles["Normal"]
    st.font.name = "PingFang SC"
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "PingFang SC")
    st.font.size = Pt(10.5)

    h = doc.add_paragraph()
    h.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _zh_font(h.add_run(title), size=19, bold=True, color=DARK)

    s = doc.add_paragraph()
    s.alignment = WD_ALIGN_PARAGRAPH.CENTER
    s.paragraph_format.space_after = Pt(10)
    _zh_font(s.add_run(sub), size=9.5, color=GREY)
    return doc


def add_h1(doc: Document, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(16)
    p.paragraph_format.space_after = Pt(6)
    _zh_font(p.add_run(text), size=14.5, bold=True, color=BRAND)


def add_h2(doc: Document, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(4)
    _zh_font(p.add_run(text), size=11.5, bold=True, color=DARK)


def add_para(doc: Document, text: str, *, bold_prefix: str = ""):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.line_spacing = Pt(17.5)
    if bold_prefix:
        _zh_font(p.add_run(bold_prefix), size=10.5, bold=True, color=DARK)
    _zh_font(p.add_run(text), size=10.5, color=DARK)


def add_code_block(doc: Document, code_text: str):
    for line in code_text.strip("\n").splitlines():
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Cm(0.5)
        p.paragraph_format.space_after = Pt(1)
        _zh_font(p.add_run(line), size=8.8, mono=True, color=DARK)


def add_table(doc: Document, header: list[str], rows: list[list[str]]):
    t = doc.add_table(rows=1 + len(rows), cols=len(header))
    t.style = "Table Grid"
    for j, htxt in enumerate(header):
        c = t.rows[0].cells[j]
        c.text = ""
        _shade_cell(c, "E6F2EF")
        _zh_font(c.paragraphs[0].add_run(htxt), size=9.5, bold=True, color=DARK)
    for i, row in enumerate(rows):
        for j, v in enumerate(row):
            c = t.rows[i + 1].cells[j]
            c.text = ""
            if i % 2 == 1:
                _shade_cell(c, "F9FCFB")
            _zh_font(c.paragraphs[0].add_run(str(v)), size=9.2, color=DARK)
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


def add_fig(doc: Document, filename: str, caption: str, width=15.6):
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


# ==============================================================================
# 1. 平台功能分章测试手册（docs/DSH平台操作手册.docx）
# ==============================================================================


def build_platform_trial_manual():
    doc = new_doc(
        "信通千问（DSH 平台）分章功能测试手册",
        "5章功能模块并行测试指南 · 1人负责1章 · 配套全量测试数据与预填走查反馈表 · 2026-11",
    )
    add_para(
        doc,
        "统一测试地址：https://dsh.500234.cn ，全部测试账号统一密码：Cqep.1234 。"
        "本手册按平台实际功能模块划分为 5 个独立章节，已按排期对号入座 5 位负责同事（1 人负责 1 章），每章配备专属不冲突测试账号与独立测试数据子目录，可同步开展并行测试。"
        "请边测边打开资料包根目录《01_信通千问平台分章试用走查与优化反馈表.xlsx》对应工作表，勾选测试结果、评分并填写发现的问题或改进建议。"
        "（注：场景接入与扩展准入准备由黄正杰 huangzhengjie、何闯 hechuang 负责，详见独立的《DSH平台场景接入手册.docx》；智能督办业务系统单人测试见《智能督办试用资料包》。）",
        bold_prefix="【测试说明】",
    )

    add_h1(doc, "导读：5 章功能模块并行测试分工表")
    add_table(
        doc,
        ["章节", "测试功能模块", "测试负责人", "专属测试账号（密码 Cqep.1234）", "配套数据目录", "核心测试范围"],
        [
            [
                "第 1 章",
                "对话工作台与岗位数字员工测试",
                "李由",
                "liyou（李由 · 通信建设运维中心）",
                "第1章_对话工作台与数字员工_测试数据/",
                "首屏九宫格与引导词切换、每轮回复上方专员说话抬头、公文 Word 生成、Excel 统计与中文图表、合同风险审校、PPT 生成、会话分组与搜索",
            ],
            [
                "第 2 章",
                "网页自动操作与个人设置测试",
                "程晓",
                "chengxiao（程晓 · 信息通信分公司数字平台架构中心）",
                "第2章_网页自动操作与个人设置_测试数据/",
                "开启网页操作执行百度搜索、右侧红框实况面板逐帧核对、门户采编专员检索汇总、个人账户核对、自动登录凭据保存/零回显/清除、界面偏好设置",
            ],
            [
                "第 3 章",
                "资料库与在线协同编辑测试",
                "李德辉",
                "lidehui（李德辉 · 技术发展部）\n跨单位隔离小号：waibuce（张外 · 星河供电公司）",
                "第3章_资料库与在线协同编辑_测试数据/",
                "最近与收藏、模板中心「用它起草」/下载/复制、OnlyOffice 在线编辑 Word/Excel/PPT 自动存版本、重命名、云文档富文本与「智能润色对比」、团队知识库问答、@引用文档、外单位权限隔离",
            ],
            [
                "第 4 章",
                "工具箱与我的工坊测试",
                "王昭辉",
                "wangzhaohui（王昭辉 · 数字平台架构中心）",
                "第4章_工具箱与我的工坊_测试数据/",
                "能力广场筛选与开关启停、复制官方数字员工微调、一句话智能生成数字员工、上传 .md/.zip 新建技能、在线添加脚本并「在沙箱中试运行」、连接器「测试连接」与密钥掩码、申请上架",
            ],
            [
                "第 5 章",
                "运营管理后台测试",
                "沈正华",
                "shenzhenghua（沈正华 · 已开通管理员）\n越权验证小号：waibuce（张外 · 星河供电公司）",
                "第5章_运营管理后台_测试数据/",
                "运营概览与健康胶囊、组织树与成员实例/配额管理、应用与能力中心新建能力/组织授权/上架审批/全栈 .tgz 上下架、知识与模板治理、模型拨测热切、联网模式切换与百度连通测试、安全审计回放、普通/外单位账号越权拦截",
            ],
        ],
    )
    add_fig(doc, "00_isc_login.png", "图 0-1 统一权限平台单点登录入口")

    # ---------------- 第 1 章 ----------------
    add_h1(doc, "第 1 章：对话工作台与岗位数字员工测试（测试负责人：李由 · 账号：liyou）")
    add_para(
        doc,
        "李由登录账号 liyou / Cqep.1234 ，打开压缩包「第1章_对话工作台与数字员工_测试数据/」目录，同步在反馈表《第1章_对话工作台与数字员工》工作表中记录结果。",
        bold_prefix="【测试准备】",
    )
    add_h2(doc, "1.1 首屏九宫格、引导词切换与每轮回复专员抬头核对")
    add_para(
        doc,
        "1. 首屏九宫格与引导词联动：登录后进入新建对话页，核对中央陈列「通用助手」与 8 位岗位数字员工（左上角与欢迎页仅保留「信通千问」文字标识）；依次点击「公文拟稿专员」「数据分析与图表专家」「制度与合同审校顾问」，核对输入框下方的 3 条示例引导词随所选数字员工实时切换。\n"
        "2. 一键提问与常规响应：点击任意一条引导词自动填入输入框，或直接发送日常问题（如「请列出冬季机房消防检查的三项重点」），核对响应迅速且回复正文中不露出任何服务器底层目录路径。\n"
        "3. 每轮回复正上方专员说话抬头与会话顶栏核对：查看 AI 回复正上方（思考过程与正文之前）显示 24×24 紧凑单字头像 + 专员名称 + 职责副标题，回复末尾无重复徽标；会话顶栏右侧显示轻量浅灰只读标注，顶部可切换「对话 | 轨迹」查看执行步骤，左右分栏分隔线可正常按住拖拽调整宽度。",
    )
    add_fig(doc, "01_dsh_home.png", "图 1-1 新建会话首页、数字员工九宫格与动态开场引导词")
    add_fig(doc, "r3_01_chat_doc_writer.png", "图 1-2 对话流每轮回复正上方紧凑专员说话抬头与公文拟稿输出")

    add_h2(doc, "1.2 岗位数字员工文档生成、表格统计与合同审校测试")
    add_table(
        doc,
        ["测试子项", "选用数字员工", "配套测试文件", "操作步骤与核对要点"],
        [
            [
                "公文 Word 生成",
                "公文拟稿专员（文）",
                "01_冬季安全检查通知草稿要点.txt",
                "新开会话选中「公文拟稿专员」，粘贴或上传 01 号草稿要点要求生成正式通知 .docx；核对标题、主送、正文层级规范，支持下载且自动存入「资料库 → 我的空间」",
            ],
            [
                "Excel 统计与中文图表",
                "数据分析与图表专家（数）",
                "02_各部门办公耗材与差旅月度明细表.xlsx",
                "新开会话上传 02 号 Excel 表，复制 04 清单指令要求汇总 10-11 月各部门总开支并画对比柱状图；核对金额汇总准确、图表中文字体正常无乱码",
            ],
            [
                "采购合同风险排查",
                "制度与合同审校顾问（审）",
                "03_机房维保采购合同草稿.docx",
                "新开会话上传 03 号合同草稿要求排查风险；核对准确识别出「签订后付100%全款无质保金」「紧急故障72小时响应过慢」「违约责任不对等」3处预设风险及大写金额核验",
            ],
            [
                "演示课件 .pptx 生成",
                "汇报 PPT 专家（汇）",
                "04_第1章复制粘贴测试语句清单.txt",
                "新开会话选中「汇报 PPT 专家」，发送季度安全生产汇报生成指令；核对成功生成多页 16:9 .pptx 文件且排版无文字重叠",
            ],
        ],
    )

    add_h2(doc, "1.3 底栏技能叠加、会话分组与历史搜索测试")
    add_para(
        doc,
        "1. 输入框底栏「技能与工具」叠加：点击输入框底部「技能与工具」，勾选叠加一项通用办公技能，核对输入框上方出现对应浅灰标签胶囊。\n"
        "2. 空白草稿去重与「按员工 | 按时间」分组：点击左上角「+ 新会话」但暂不发消息，核对左侧历史列表不重复堆叠空白新会话行；切换左侧顶部「按员工 | 按时间」，核对历史会话按对应数字员工折叠归组，点击分组名右侧「+」可直接新开该专员对话。\n"
        "3. 搜索与会话管理：在左侧搜索框输入关键词筛选会话，并测试对历史会话执行重命名与删除操作。",
    )

    # ---------------- 第 2 章 ----------------
    add_h1(doc, "第 2 章：网页自动操作与个人设置测试（测试负责人：程晓 · 账号：chengxiao）")
    add_para(
        doc,
        "程晓登录账号 chengxiao / Cqep.1234（信息通信分公司数字平台架构中心），打开压缩包「第2章_网页自动操作与个人设置_测试数据/01_网页自动操作测试指令与设置核对清单.txt」，同步填写反馈表《第2章_网页自动操作与个人设置》工作表。",
        bold_prefix="【测试准备】",
    )
    add_h2(doc, "2.1 网页自动操作执行百度检索与右侧红框实况面板测试")
    add_para(
        doc,
        "1. 底栏开关与自然语言触发：核对输入框底栏提供「资料库 · 网页操作 · 技能与工具」按钮，点击「网页操作」可点亮状态；未手动点亮时直接输入打开网页指令也可自动触发。\n"
        "2. 百度搜索与右侧红框画面核对：复制发送「打开百度帮我搜索“国家电网 迎峰度冬 保供电”，把搜索结果前三条的核心内容总结给我。」核对右侧自动滑出「网页操作」只读实况面板，实时展示打开百度、输入关键词、点击搜索的每步截图（带红色高亮操作框），正文输出前三条准确摘要。\n"
        "3. 实况面板交互与门户采编专员测试：在右侧面板切换查看历史步骤帧截图、拖拽分隔条调整宽度、关闭并重新展开面板；随后新建会话选择「内网门户采编专员」，发送清单第 2 条指令验证自动检索网页并汇总结构化简报。",
    )
    add_fig(doc, "01b_dsh_baidu_live_panel.png", "图 2-1 开启网页操作执行百度检索并在右侧面板实时展示红框操作截图")

    add_h2(doc, "2.2 左下角个人「设置」弹窗三项测试")
    add_para(
        doc,
        "1. 账户信息与重启确认：点击左下角「程晓」打开设置弹窗，在「账户」栏核对实名（程晓）、工号、所属部门（信息通信分公司 / 数字平台架构中心）信息准确，且普通员工左下角不显示「管理后台」按钮；点击「重启工作台」验证弹出二次确认提示后点取消。\n"
        "2. 自动登录凭据加密保存、零明文回显与清除：切换到「自动登录凭据」，输入密码 Cqep.1234 点击「保存」，状态变为绿灯「已保存」；关闭弹窗刷新页面后再次打开「自动登录凭据」，核对密码输入框为空（仅提示「已保存，输入新密码可更新」，不回显任何原文）；随后测试更新密码及点击「清除」二次确认清除。\n"
        "3. 偏好设置切换：切换到「偏好设置」，测试浅色/深色外观主题切换与交互偏好设置即时生效。",
    )
    add_fig(doc, "16_account_card.png", "图 2-2 左下角个人设置弹窗（账户信息、自动登录凭据与偏好设置）")

    # ---------------- 第 3 章 ----------------
    add_h1(doc, "第 3 章：资料库与在线协同编辑测试（测试负责人：李德辉 · 账号：lidehui，隔离小号：waibuce）")
    add_para(
        doc,
        "李德辉先登录 lidehui / Cqep.1234 完成 3.1~3.3 功能测试，最后换登专用外单位对照小号 waibuce / Cqep.1234（张外 · 星河供电公司）验证跨组织权限隔离；配套文件见「第3章_资料库与在线协同编辑_测试数据/」。",
        bold_prefix="【测试准备】",
    )
    add_h2(doc, "3.1 四区导航、最近收藏与「模板中心」一键起草/复制测试")
    add_para(
        doc,
        "1. 分区导航与收藏：点击左侧「资料库」，核对展示「+ 新建 / 上传」及「最近与收藏」「模板中心」「我的空间」「团队知识库」四个分区；对任意文档点星标收藏并在「最近与收藏」核验。\n"
        "2. 模板中心「用它起草」「下载」与「复制并编辑」：进入「模板中心」查看 5 套标准母版卡片；点击公文通知模板的「用它起草」，验证自动跳回对话、自动选定公文专员并挂载该母版引用；返回模板中心测试「下载」至本地，再点「复制并编辑」验证自动在「我的空间」生成个人副本并打开在线编辑器。",
    )
    add_fig(doc, "07_lib_template_workspace.png", "图 3-1 资料库左侧四区导航与模板中心标准母版卡片画廊")
    add_fig(doc, "r3_02_library_draft_with_doc.png", "图 3-2 模板中心点击「用它起草」自动切回对话并挂载对应数字员工与母版引用")

    add_h2(doc, "3.2 OnlyOffice 在线编辑 Word/Excel/PPT、重命名与云文档润色对比")
    add_para(
        doc,
        "1. 上传并在网页内编辑 Word / Excel / PPT：进入「我的空间」，上传第 3 章包内 01 号 .docx、02 号 .xlsx、03 号 .pptx 三份样件；依次点击打开，核对无需下载直接在页内唤起 OnlyOffice 原版编辑器，修改文字或单元格并添加批注，关闭后重新打开核验修改内容已自动保存并生成新版本。\n"
        "2. 新建文档/文件夹、重命名与来源筛选：通过「+ 新建 / 上传」测试直接新建空白 Office 文档与文件夹，测试文档与文件夹重命名，切换顶部「全部 | 我创建的 | AI 对话产出」筛选器核对分类准确。\n"
        "3. 新建「在线云文档」富文本、「智能润色对比」与批注/版本回滚：新建在线云文档并粘贴 05 号文本素材，测试标题、加粗、列表、表格等所见即所得工具栏（无裸露 # 或 ** 符号）；输入改写要求点击「智能润色对比」采纳，并打开右侧「批注 | 历史版本」抽屉测试发表批注与历史版本回滚；在资料库顶部全局搜索框输入关键词核对跨文档全文搜索（可上传 06 号 .csv 测试表格在线浏览编辑、上传 07 号 .html 验证仅展示安全文件卡片而不直接执行网页脚本）。",
    )
    add_fig(doc, "07b_lib_onlyoffice_word.png", "图 3-3 网页内直接唤起 OnlyOffice 原生编辑器在线编修 Word 文档")
    add_fig(doc, "07c_lib_tiptap_wysiwyg.png", "图 3-4 在线云文档所见即所得富文本排版与智能润色入口")

    add_h2(doc, "3.3 团队知识库成员权限、整库问答、@引用文档与外单位权限隔离测试")
    add_para(
        doc,
        "1. 新建协作空间、成员权限与整库溯源问答：进入左侧「团队知识库」（可点「+」新建跨部门项目库，并在「成员权限」抽屉搜索添加同事配置可编辑/仅查看权限），在部门库上传《04_员工考勤休假与差旅报销标准手册.docx》，点击右上角「基于此库对话问答」，提问「一般员工赴一线城市和省会城市出差住宿费上限分别是多少？报销时限是几天？」，核对准确回答 500 元/人·天、380 元/人·天、15 个工作日并标明文档出处。\n"
        "2. 对话框 @ 引用指定文档：在新建对话输入框点击底栏「资料库」或输入 @ 符号，选中刚上传的文档发起提问。\n"
        "3. 外单位对照小号 waibuce 权限隔离验证：退出换登专用外单位对照小号 waibuce / Cqep.1234（张外 · 星河供电公司），进入「资料库 → 团队知识库」，核对看不到信息通信分公司各部门的内部团队知识库及文档。",
    )

    # ---------------- 第 4 章 ----------------
    add_h1(doc, "第 4 章：工具箱与我的工坊测试（测试负责人：王昭辉 · 账号：wangzhaohui）")
    add_para(
        doc,
        "王昭辉登录账号 wangzhaohui / Cqep.1234 ，打开压缩包「第4章_工具箱与我的工坊_测试数据/」目录，同步填写反馈表《第4章_工具箱与我的工坊》工作表。",
        bold_prefix="【测试准备】",
    )
    add_h2(doc, "4.1 能力广场筛选、启停开关与复制官方数字员工微调")
    add_para(
        doc,
        "1. 分类检索与开关启停：进入左侧「工具箱 → 能力广场」，切换「数字员工 | 技能 | 连接器」分类并测试搜索框过滤；拨动某一位数字员工右侧开关停用，切回新会话核对其从九宫格隐藏，再重新启用恢复。\n"
        "2. 详情抽屉与一键复制：点击「公文拟稿专员」打开右侧详情抽屉查阅职责说明，点击底部「复制为我的数字员工」，验证自动进入「我的工坊」生成个人副本，微调简介后点击「保存」。",
    )
    add_fig(doc, "22_toolbox.png", "图 4-1 工具箱能力广场：数字员工、技能与连接器分类浏览与启停开关")

    add_h2(doc, "4.2 一句话智能生成、上传 .md/.zip 技能、沙箱试运行、连接器探活与申请上架")
    add_para(
        doc,
        "1. 一句话智能生成数字员工：进入「我的工坊 → + 新建数字员工」，在顶部「一句话智能生成配置」粘贴 04 清单中的需求语句点「智能生成」，核对自动生成单字头像、名称、头衔、简介、岗位职责说明与推荐技能，点击「保存」后回新会话立即可用（同时测试修改后未保存点返回的防丢稿提示）。\n"
        "2. 上传 .md 新建技能与在线沙箱试运行：点击「+ 新建技能」上传《01_周报三段式精炼改写规范.md》保存；再点「+ 添加 Python 脚本」，点击「在沙箱中试运行」，核对下方实时返回运行输出与耗时，且不暴露底层服务器路径。\n"
        "3. 上传复合脚本技能包 .zip 核表实测：新建技能拖入《02_预算核查复合脚本技能包_budget-table-checker.zip》保存，在对话底栏「技能与工具」启用该技能并上传《03_待核查部门预算样表.xlsx》，验证调用脚本精准核算金额并输出通报 Word。\n"
        "4. 远程连接器测试连接与密钥单向掩码：进入「+ 接入连接器」，填入 http://platform:8000/mcp-toolkit 及测试 Authorization 请求头，点击「测试连接」核验实时探活提示，点击「保存」后重新进入核对密钥输入框为空不回显明文。\n"
        "5. 提交上架审核：在已保存的自建数字员工或技能右上角点击「申请上架」，验证必须勾选拟共享部门范围，填写说明提交申请单（留供第 5 章沈正华在管理后台测试审批）。",
    )
    add_fig(doc, "22b_workshop_fullpage_editor.png", "图 4-2 我的工坊整页编辑器与顶部「一句话智能生成配置」")
    add_fig(doc, "22c_workshop_script_sandbox_run.png", "图 4-3 技能脚本编辑器在线编写 Python 脚本并在隔离沙箱试运行")

    # ---------------- 第 5 章 ----------------
    add_h1(doc, "第 5 章：运营管理后台测试（测试负责人：沈正华 · 账号：shenzhenghua，越权小号：waibuce）")
    add_para(
        doc,
        "沈正华使用已开通平台管理员权限的账号 shenzhenghua / Cqep.1234 登录工作台，点击左下角姓名旁的「管理后台」按钮直达运营管理台；配套测试文件见「第5章_运营管理后台_测试数据/」。",
        bold_prefix="【测试准备】",
    )
    add_h2(doc, "5.1 运营概览与「组织与成员」管理测试")
    add_para(
        doc,
        "1. 运营概览与系统服务状态胶囊：核对活跃人数、会话统计、热门数字员工排行与全中文最新管理动态；点击右上角绿灯「系统服务正常」状态胶囊，核验各核心服务健康检查详情。\n"
        "2. 左组织树联动筛选、CPU/内存监控、「停用账号 / 恢复启用」与配额管理：进入「组织与成员」，点击左侧四级组织架构树与顶部「已停用」等状态胶囊筛选右侧成员，查看运行中实例实时 CPU/内存占用；对闲置账号 chenyu（切勿停用第 1~4 章正在测试的 liyou / chengxiao / lidehui / wangzhaohui）测试点击「停用账号」验证即时熔断，随后点「恢复启用」还原；尝试取消当前登录管理员 shenzhenghua 自身的管理员权限验证拦截保护；切到配额页签核对容器 CPU/内存与空闲回收时长（≥60 秒下限保护）。",
    )
    add_fig(doc, "08_ops_home.png", "图 5-1 运营管理台：运营概览核心指标、管理动态与顶栏健康状态胶囊")
    add_fig(doc, "08b_ops_org_tree.png", "图 5-2 组织与成员：左侧四级组织架构树与右侧成员实例管理")

    add_h2(doc, "5.2 「应用与能力中心」新建授权、「详情」审阅与全栈 .tgz 能力包「运行日志」/上下架测试")
    add_para(
        doc,
        "1. 可视化新建官方能力与组织树授权：在「应用与能力中心」点击「+ 新建数字员工」或「+ 新建技能」（可上传 03 号 .zip 包）创建测试官方能力，点击「授权范围」按组织树勾选指定部门保存。\n"
        "2. 上架单「详情」审阅审批与自建巡检封禁：在「审核与合规巡检」点击条目的「详情」按钮，在抽屉中逐字审阅岗位职责说明、技能 SKILL.md、附属脚本与脱敏连接器配置（核对密钥掩码），随后执行「批准/退回」与「封禁/解封」测试。\n"
        "3. 全栈业务能力包（.tgz）一键上架、「运行日志」抽屉巡检与一键下架回收：在「业务应用」页签点击「上传能力包 (.tgz)」上传《02_设备借用全栈能力包_dsh-web-equip-ledger-1.0.0.tgz》，将可见范围授权给「信息通信分公司」，核对容器状态显示「运行中」并点击「运行日志」按钮查看 /healthz 探活耗时、内存上限与容器标准输出日志；点击左下角「返回我的工作台」刷新查看左侧主导航挂出「设备借用」菜单，登记一条借用记录并点击归还验证数据持久化；测试完成后返回后台点击「下架」，核对菜单与后端容器自动回收清理（请务必完成下架以保持环境整洁）。",
    )
    add_fig(doc, "26_ops_toolbox.png", "图 5-3 应用与能力中心：新建能力、组织范围授权与审核巡检")
    add_fig(doc, "27a_ops_fullstack_tgz_uploaded.png", "图 5-4 上传单个全栈 .tgz 能力包自动拉起独立后端容器")
    add_fig(doc, "27b_fullstack_tgz_app_live.png", "图 5-5 工作台左侧主导航自动挂载「设备借用」菜单并读写持久化数据")

    add_h2(doc, "5.3 模板治理、模型拨测、联网拦截记录、安全审计回放与越权拦截测试")
    add_para(
        doc,
        "1. 知识与模板治理：上传《01_跨部门工作联系单标准模板.docx》至公共标准模板库，点击「在线编辑」直接调起 OnlyOffice 修改文字关闭保存，并查看各部门团队知识库文档数与容量。\n"
        "2. 大模型网关与联网访问控制：在「模型、联网与审计 → 大模型网关」点击「一键在线拨测」查看响应延迟与主备热切配置；切到「联网访问控制」，输入 https://www.baidu.com 点击「测试连通性」验证连通正常，测试切换「严格白名单模式」验证未加白外网域名拦截并在下方「最近受控联网拦截记录」查看拦截记录与一键预填加白功能，测完请务必切回「默认放行模式」（确保第 2 章程晓顺畅测试网页搜索）。\n"
        "3. 安全审计回放与普通/外单位小号越权拦截：在「安全审计回放」按中文事件类型（如发起对话提问、访问目标网页、受控联网拦截、账号启停变更）筛选并点击「回放」，查看完整对话提问、工具调用与网页红框截图且无密码明文泄露；最后换登专用外单位普通小号 waibuce / Cqep.1234（张外 · 星河供电公司）直接访问 /services/platform/ops 验证 403 拦截，且左侧不显示未授权的「督办」应用。",
    )
    add_fig(doc, "26b_ops_knowledge.png", "图 5-6 知识与模板治理：公共标准模板维护与团队知识库总览")
    add_fig(doc, "26c_ops_egress_baidu_ok.png", "图 5-7 模型、联网与审计：默认放行/严格白名单 0 秒切换与百度连通性测试")

    MANUAL_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(MANUAL_DOCX))
    print("Saved:", MANUAL_DOCX)


# ==============================================================================
# 2. 平台场景接入与扩展开发规范手册（docs/DSH平台场景接入手册.docx）
# ==============================================================================


def build_scenario_onboarding_manual():
    doc = new_doc(
        "信通千问（DSH 平台）场景接入与扩展开发规范手册",
        "企业级五级扩展能力准入机制 · 六步闭环与十条强制安全红线 · 六大标准技术契约与脚手架指南 · 2026-11",
    )
    add_para(
        doc,
        "「信通千问」严守内网多用户智能体平台底座边界（统一单点登录 ISC_SSO、四级组织权限树、每用户独立隔离容器、双模受控出站代理 egress-proxy、受控网页环境 browser-gate、OnlyOffice 协同知识库与唯一模型网关），底座仓库不含任何业务场景代码与测试。"
        "各部门及外部承建团队新增知识母版、复合脚本技能、受控网页自动化、远程工具连接器或独立全栈业务系统，一律按本手册规定的分级准入制度与六类标准技术契约挂载，无需修改底座仓库任何一行源码。",
        bold_prefix="【总则与边界铁律】",
    )
    add_h1(doc, "导读：场景接入测试与准入准备专属账号说明")
    add_para(
        doc,
        "访问地址：工作台 https://dsh.500234.cn ｜ 运营管理后台 https://dsh.500234.cn/services/platform/ops（登录后点左下角「管理后台」直达），统一登录密码：Cqep.1234 。"
        "场景接入测试与准入准备负责人黄正杰（huangzhengjie）、何闯（hechuang）均已开通平台管理员（/ops）权限，可在工作台工坊与运营管理后台完整实操 .zip 复合脚本技能、MCP 连接器、.tgz 全栈业务系统一键部署、容器运行日志查看、ISC 组织授权与联网白名单配置（体验完演示包如 dsh-web-equip-ledger-1.0.0.tgz 后请点击「下架」保持线上环境整洁）。",
    )
    add_table(
        doc,
        ["角色定位", "负责人 / 姓名", "登录账号（密码 Cqep.1234）", "所属组织与权限等级", "可实操验证范围"],
        [
            [
                "场景接入测试与准入准备负责人",
                "黄正杰",
                "huangzhengjie",
                "信息通信分公司 · 已开通平台管理员（/ops）权限",
                "工坊沙箱试运行、.zip 脚本技能上传、MCP 连接器探活、/ops 全栈 .tgz 业务系统一键部署、容器运行日志查看、ISC 组织授权与联网白名单配置",
            ],
            [
                "场景接入测试与准入准备负责人",
                "何闯",
                "hechuang",
                "信息通信分公司 · 已开通平台管理员（/ops）权限",
                "同上，具备工坊与 /ops 运营管理后台完整实操、准入安全审查、灰度组织授权与上下架权限",
            ],
            [
                "跨单位 403 权限隔离验证小号",
                "张外（对照小号）",
                "waibuce",
                "星河供电公司 · 综合管理部（外单位普通账号）",
                "专用于验证红线 04「跨单位 403 权限隔离」：看不到信通公司专属应用与内部知识库，直连 /ops 或业务网关返回 403",
            ],
        ],
    )

    # ---------------- 第一章：准入管理机制 ----------------
    add_h1(doc, "一、平台扩展与业务场景准入管理机制")
    add_h2(doc, "1.1 五级扩展能力分级矩阵（L1 ~ L5）")
    add_table(
        doc,
        ["分级", "扩展形态与载体", "开发/维护主体", "运行沙箱与网络数据边界", "准入审批与可见性权限", "典型适用场景"],
        [
            [
                "L1",
                "知识库与标准母版\n(OnlyOffice + RAG)",
                "部门文秘、业务专责、平台管理员",
                "平台 PostgreSQL 分块全文索引库 + 同源 /onlyoffice/* JWT 协同容器；禁止内联执行 .html 脚本",
                "个人空间即传即用；团队库成员共管；全员「模板中心」母版由平台管理员审定发布",
                "红头公文/合同/汇报 PPT 母版沉淀、部门规章制度溯源问答、多人实时在线协同修订",
            ],
            [
                "L2",
                "提示词与复合脚本技能\n(Preset + Skill)",
                "业务技术骨干、自动化专责、扩展开发组",
                "每用户独享隔离容器（非特权 dsh 用户 + Landlock 隔离 + 默认禁直连外网），解压至 ~/.dsh/skills/，单 .zip 包 ≤ 8MB",
                "个人工坊保存 0 秒自用；跨人共享须显式勾选组织范围提交「上架审核」，经管理员审批发布",
                "公文审校规范、岗位数字员工组装、Python 脚本精确核对 Excel 预算表/解析 PDF/输出中文图表与通报 Word",
            ],
            [
                "L3",
                "受控网页自动化\n(Playwright · browser-gate)",
                "业务专责（零代码）、自动化工程师（脚本）",
                "容器本地 127.0.0.1:8931/mcp 与 9222(CDP) 受控 Chromium，强制经 egress-proxy:3128 出站；ISC_SSO 内核免密代填、红框抓图审计、闲置 2 分钟回收",
                "受全局「联网访问控制」（默认放行/严格白名单）约束；封闭内网域名由管理员加白拨测，共享技能经上架审批",
                "无开放 API 的老旧内网 Web 系统巡检、免密单点登录查表、跨页公告摘编、搜索引擎资讯采编",
            ],
            [
                "L4",
                "远程工具连接器\n(MCP · Streamable-HTTP)",
                "信息化研发人员、系统集成团队",
                "运行于 dsh-web-internal 独立微服务容器或受控内网主机；暴露 JSON-RPC 2.0 POST /mcp；数据库账密留存服务端，请求头密钥单向掩码零回显",
                "个人直连受出站白名单约束；共享上架或传 .tgz 须经平台管理员核验连通性、最小权限与授权部门",
                "实时安全查询 MySQL/PostgreSQL/达梦业务库、调用 ERP/工单接口、执行高精度专业计算",
            ],
            [
                "L5",
                "独立全栈业务系统\n(Business App · .tgz / Compose)",
                "专业研发团队、场景承建商（一场景一独立仓）",
                "前端插件推入内网 verdaccio；后端运行于 dsh-web-internal 非特权隔离容器 dsh-app-<名>（独占 /data 持久卷），经 /services/platform/apps/<名>/* 同源网关验签转发",
                "仅限平台管理员在 /ops 上传发布；默认全员不可见（org_ids=[]），须按 ISC 四级组织树显式勾选授权单位/部门",
                "拥有左侧独立一级菜单、多视图专属业务界面、独立业务数据库表与多角色闭环流转的业务系统（如智能督办、设备借用台账）",
            ],
        ],
    )

    add_h2(doc, "1.2 六步标准准入生命周期闭环")
    add_para(
        doc,
        "① 本地脚手架 / 工坊沙箱开发自测：基于配套《脚手架包》4 套工程模板独立建仓开发，或在「我的工坊」点击「在沙箱中试运行」完成隔离自测，严禁触碰底座源码。\n"
        "② 安全红线与青衡 UI 合规自检：开发负责人对照「十条安全合规红线」逐项核查并填写《01_扩展能力与业务场景准入安全评审表.xlsx》；前端扩展插件必须通过 node tools/ui-lint.mjs 扫描（0 违规），后端配齐 GET /healthz。\n"
        "③ 提交准入申请 / 交付标准能力包：工坊自建能力点击「申请上架」并必选目标部门范围；正式研发团队提交 .zip（≤8MB）或全栈 .tgz（≤50MB）制品包及签字版《准入安全评审表》。\n"
        "④ 平台管理员安全审查与组织树灰度授权：管理员在 /ops「应用与能力中心 → 审核与合规巡检」点开「详情」抽屉逐字审查提示词、SKILL.md、附属脚本与连接器配置，先按试点班组/部门勾选 ISC 组织子树灰度验证，再扩面推广。\n"
        "⑤ 线上运行监控、容器日志巡检与审计留痕：顶栏健康胶囊实时轮询 /healthz，业务应用列表一键打开全栈容器「运行日志」抽屉查看探活耗时与标准输出，「联网访问控制」聚合展示「最近受控联网拦截记录」，「安全审计回放」完整留存会话提问、工具调用与网页红框截图。\n"
        "⑥ 异常一键封禁 / 下架与容器自动回收：发现违规自建能力一键点击「封禁」即时阻断；业务应用点击「下架」即时撤销授权、清理路由并自动停止移除 dsh-app-<服务名> 容器（保留 /data 数据卷备查）。",
    )

    add_h2(doc, "1.3 平台安全合规十条强制红线（一票否决项）")
    add_table(
        doc,
        ["红线编号", "强制合规红线名称", "技术核验标准与一票否决边界"],
        [
            ["红线 01", "底座仓零业务代码污染", "业务代码、私有表、场景提示词与测试 100% 独立维护于场景仓或扩展包内，严禁修改底座源码或篡改 node_modules 产物。"],
            ["红线 02", "容器网络默认隔离与双模出站管控", "用户容器 iptables 默认禁直连外网；网页与远程连接器统一经 egress-proxy:3128 出站，严禁私建隧道或访问云元数据/管理网段。"],
            ["红线 03", "浏览器同源鉴权与非浏览器写接口 403 拦截", "管理接口与业务应用全部 POST/PUT/PATCH/DELETE 写接口强制校验浏览器会话（source='browser'），对容器内脚本令牌写请求 100% 返回 403。"],
            ["红线 04", "ISC 四级组织树可见性强制校验", "导航菜单与后端 API 双重执行组织子树 ACL 校验；业务应用默认无人可见，未授权外单位账号（如 waibuce，张外 · 星河供电公司）访问界面或直调 API 100% 返回 403。"],
            ["红线 05", "X-DSH-* 可信身份头防伪造", "同源网关强制剥离外部伪造的 X-DSH-User / X-DSH-Is-Admin / X-DSH-Source 并重注验签身份；后端严禁信任前端传入的用户名参数。"],
            ["红线 06", "密钥单向掩码与 DSH_SERVICE_TOKEN 最小权限", "连接器认证头、自动登录凭据、模型密钥单向加密存储，前端/API/审计 100% 零明文回显；DSH_SERVICE_TOKEN 仅限只读 /api/idp/directory。"],
            ["红线 07", "禁止硬编码路径、包穿越与越权卷挂载", ".zip/.tgz 严禁含 ../ 路径穿越、符号/硬链接或占用保留服务名；托管容器禁开 privileged、禁挂 docker.sock；严禁向员工裸露 /home/dsh/... 底层路径。"],
            ["红线 08", "Fail-Loud 严禁静默造假数据兜底", "上游接口不可达、模型超时或解析异常时，必须直报清晰中文原因并提供重试，严禁吞掉异常后用硬编码模拟数据伪装成功。"],
            ["红线 09", "前端青衡设计规范与员工端零开发黑话", "前端插件遵循 @dsh-web/ui 青衡令牌，通过 ui-lint.mjs 扫描 0 违规（零 Emoji、零套娃边框、员工端零 MCP/Playwright/System Prompt/slug/幂等 黑话）。"],
            ["红线 10", "必配 /healthz 健康探针与标准输出日志", "所有独立 MCP 服务与业务应用后端必须提供免鉴权 GET /healthz 返回 200 {\"ok\": true}，关键运行日志输出至 stdout/stderr 供后台巡检。"],
        ],
    )

    # ---------------- 第二章：契约一 Skill ----------------
    add_h1(doc, "二、技术契约一：复合脚本技能包（Skill）接入规范")
    add_para(
        doc,
        "当需要精确计算 Excel 跨表公式、提取长篇 PDF 报表、绘制中文统计图表或套用标准公文母版输出 .docx/.pptx 时，将 SKILL.md + scripts/* 脚本 + resources/* 母版打成标准 .zip 包（≤8MB）上传工坊或管理后台，平台自动解压至 ~/.dsh/skills/<技能ID>/ 并赋予可执行权限，0 秒生效。\n"
        "隔离容器已预装开箱即用库：pandas、openpyxl、XlsxWriter、tabulate、python-docx、python-pptx、reportlab、pdfplumber、pypdf、beautifulsoup4、lxml、matplotlib（内置 Noto Sans CJK SC 思源黑体，画图中文零乱码）、Pillow 及 node (v22)、jq、qpdf、pdftotext。",
    )
    add_code_block(
        doc,
        """budget-table-checker.zip          # 标准 .zip 包（≤ 8MB，禁含 .. 路径或符号链接）
├── SKILL.md                      # [必填] YAML 头 (name, description) + 脚本调用步骤与输出约定
├── scripts/                      # [可选] Python / Node / Shell 脚本（自动赋 chmod 755）
│   └── check_table.py
└── resources/                    # [可选] 随包下发的 Word/Excel/PPT 标准母版或映射字典
    └── 核查通报参考母版.docx""",
    )
    add_code_block(
        doc,
        """---
name: budget-table-checker
description: 自动核对 Excel 费用预算明细表并生成核查通报 Word 文档
---
# 部门费用预算明细表自动核查步骤
1. 动态定位并运行本技能内置脚本：
   SKILL_SCRIPT=$(find ~/.dsh/skills -path "*/scripts/check_table.py" | head -n 1)
   python3 "$SKILL_SCRIPT" --input "<用户上传Excel路径>" --output "./预算核查结果通报.docx"
2. 严格依据脚本标准输出 JSON 汇报金额，生成的 .docx 自动归入「资料库 → 我的空间」（严禁向用户输出底层容器路径）。""",
    )
    add_fig(doc, "22c_workshop_script_sandbox_run.png", "图 2-1 工坊内置脚本沙箱工作台：在线编写 Python 脚本并隔离试运行，底层路径自动脱敏")

    # ---------------- 第三章：契约二 Playwright ----------------
    add_h1(doc, "三、技术契约二：受控网页自动化（Playwright · browser-gate）接入规范")
    add_para(
        doc,
        "每个用户容器内置 browser-gate 安全门面，按需拉起已挂载双模出网代理（egress-proxy:3128）的受控无头 Chromium（闲置 2 分钟自动回收内存）：\n"
        "· 端口 1（http://127.0.0.1:8931/mcp）：标准 MCP 网页工具门面，自动执行联网规则校验、遇到唯一官方 ISC_SSO 登录页在 CDP 内核层免明文代填托管密码（阻断 DOM 读密码脚本、截图圆点掩码）、每步绘制红框推送右侧「网页操作」实况栏并归档审计。\n"
        "· 端口 2（http://127.0.0.1:9222）：标准 CDP 协议端口，供确定性批量采集脚本通过 chromium.connectOverCDP('http://127.0.0.1:9222') 复用同一受控实例。\n"
        "· 方案选型：常规检索与门户巡检直接编写零代码步骤 SKILL.md 绑定开启「网页操作能力」的数字员工；固定多页循环抓取使用配套脚手架《示例2》中的 Python/Node 脚本模板。",
    )
    add_fig(doc, "01b_dsh_baidu_live_panel.png", "图 3-1 受控网页操作执行百度检索并在右侧实况面板实时展示红框操作截图")

    # ---------------- 第四章：契约三 MCP ----------------
    add_h1(doc, "四、技术契约三：远程工具连接器（MCP · Streamable-HTTP）接入规范")
    add_para(
        doc,
        "需实时查询生产业务数据库或调用内部微服务时，使用任意后端语言暴露 GET /healthz 与单个 POST /mcp 接口（实现 JSON-RPC 2.0 的 initialize、notifications/initialized、tools/list、tools/call 四个标准方法），确保数据库账密保留在独立服务端容器内。\n"
        "支持三种挂载方式：① 在「我的工坊 → + 接入连接器」填 URL 与单向掩码请求头并点「测试连接」直连；② 用脚手架 pack_mcp_tgz.py 打路由 .tgz 包在后台上架授权；③ 在 .tgz 内附带 package/service/app.py 上传后台自动拉起自托管 MCP 容器。",
    )
    add_code_block(
        doc,
        """from fastapi import FastAPI, HTTPException, Request
app = FastAPI()
TOOLS = [{"name": "query_device_ledger", "description": "按关键词查询设备维保台账",
          "inputSchema": {"type": "object", "properties": {"keyword": {"type": "string"}}, "required": ["keyword"]}}]

@app.get("/healthz")
def healthz(): return {"ok": True}

@app.post("/mcp")
async def mcp_endpoint(request: Request):
    body = await request.json()
    m, rid = body.get("method"), body.get("id")
    if m == "initialize":
        return {"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "ledger-mcp", "version": "1.0.0"}}}
    if m == "notifications/initialized":
        return {"jsonrpc": "2.0", "result": {}}
    if m == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}}
    if m == "tools/call":
        kw = ((body.get("params") or {}).get("arguments") or {}).get("keyword", "")
        return {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": f"设备[{kw}]在运正常"}], "isError": False}}
    raise HTTPException(status_code=400, detail="Unsupported method")""",
    )

    # ---------------- 第五章：契约四 Preset ----------------
    add_h1(doc, "五、技术契约四：岗位数字员工（Preset）封装规范")
    add_table(
        doc,
        ["配置字段", "类型", "呈现与行为契约规范"],
        [
            ["presetId / title", "string", "唯一英文短横线标识与中文岗位专员名称（展示于首屏九宫格与回复说话抬头）"],
            ["avatarChar", "string", "单字岗位标识（如「文」「数」「审」）；每轮回复正上方 dsh-turn-speaker 严格渲染为 24×24px（圆角 6px）紧凑头像"],
            ["roleTitle", "string", "精炼中文职责副标题（展示于说话抬头名称右侧，严禁出现底层技术名词）"],
            ["starterPrompts", "string[3]", "3 条典型任务开场引导词，选中该数字员工时动态展示于输入框下方支持一键填入"],
            ["skills / mcps / playwright", "array / bool", "默认挂载的办公技能列表、连接器标识列表及是否默认开启网页自动操作"],
            ["systemPrompt", "string", "岗位职责说明：日常问答秒回、严禁无故预扫工作空间目录、严禁向用户裸露 /home/dsh/... 底层路径"],
        ],
    )
    add_fig(doc, "r3_01_chat_doc_writer.png", "图 5-1 岗位数字员工对话流契约：每轮回复正上方 24×24 紧凑专员说话抬头与顶栏轻量标识")

    # ---------------- 第六章：契约五 独立全栈业务应用 ----------------
    add_h1(doc, "六、技术契约五：独立业务场景全栈接入规范（单 .tgz 一体包 vs compose.yml 叠加）")
    add_h2(doc, "6.1 单 .tgz 全栈一体包机制与大型 compose.yml 叠加机制选型边界")
    add_table(
        doc,
        ["对比维度", "模式 A：单 .tgz 前后端全栈一体包（中小业务系统首选）", "模式 B：多容器 compose.yml 叠加 + 前端 .tgz（超大型复杂系统）"],
        [
            [
                "适用场景规模",
                "单后端服务 + SQLite 持久卷（/data）或直连既有数据库的中小型业务应用（如设备借用、值班排班、资产盘点、专项台账）",
                "自带独立 PostgreSQL/Redis 多容器集群、异步任务队列或定制重型依赖的大型核心业务系统（如 dsh-supervision 智能督办）",
            ],
            [
                "交付物与部署方式",
                "仅 1 个 .tgz 文件（≤50MB，内含前端插件与 package/service/ 后端源码）；管理员在 /ops 网页一键上传自动构建起容器，零 SSH 零命令行",
                "独立 Git 仓库（compose.yml + 后端工程 + 纯前端 .tgz）；通过 docker compose 叠加启动服务，在 /ops 登记服务路由并上传前端包",
            ],
            [
                "数据持久化与热升级",
                "自动挂载独立命名卷 dsh-app-data-<服务名>:/data ；上传新版本 1.0.1.tgz 重建容器时 /data 历史数据完整保留",
                "由场景仓自身 compose.yml 管理独立数据库卷与版本迁移脚本",
            ],
            [
                "同源网关与鉴权隔离",
                "自动挂载免重启网关 /services/platform/apps/<服务名>/* ，网关层统一拦截未登录(401)、非浏览器写操作(403)、未授权部门(403)并注入 X-DSH-User",
                "支持接入 /services/platform/apps/<服务名>/* 网关，或经服务注册表派生 /services/<服务名>/* 同源代理",
            ],
            [
                "下架与容器回收",
                "在 /ops 点击「下架」即时自动停止清理 dsh-app-<服务名> 后端容器与能力路由",
                "在 /ops 下架前端包并吊销路由，通过 docker compose 停止场景容器组",
            ],
        ],
    )

    add_h2(doc, "6.2 全栈一体包目录结构、同源网关请求头与注入环境变量契约")
    add_code_block(
        doc,
        """package/
├── package.json         # dsh.kind="plugin", dsh.appKind="business-app", dsh.backend={"serviceName":"equip-ledger","port":8000}
├── cordis.patch.yml     # 挂载宿主入口 ./host.js
├── host.js              # 宿主侧入口
├── lib/client.js        # 前端界面（遵循青衡设计令牌，请求 /services/platform/apps/equip-ledger/api/...）
└── service/             # 独立后端目录（禁占 platform/hub/supervision/onlyoffice 等保留名）
    └── app.py           # FastAPI 后端（自动挂载 /data 持久卷，免写 Dockerfile 0.3s 离线极速起容器）""",
    )
    add_table(
        doc,
        ["契约类别", "名称", "安全语义与使用方式"],
        [
            ["网关注入请求头", "X-DSH-User", "平台验签后的当前实名登录账号（外部伪造同名头在网关层被 100% 剥离覆盖）"],
            ["网关注入请求头", "X-DSH-Source / X-DSH-Is-Admin", "请求来源（browser/instance，非 browser 写请求已在网关层 403 拦截）与管理员标识（1/0）"],
            ["容器环境变量", "DSH_APP_DATA_DIR", "固定为 /data ，对应独立持久化数据卷 dsh-app-data-<serviceName>"],
            ["容器环境变量", "DSH_PLATFORM_URL / DSH_SERVICE_TOKEN", "内网地址 http://platform:8000 与专用只读令牌（调用 GET /api/idp/directory 获取四级组织树与实名人员）"],
            ["容器环境变量", "DSH_LLM_BASE_URL / DSH_LLM_API_KEY", "唯一模型网关 http://model-gateway:4000/v1 与虚拟密钥（统一调用模型 dsh-default）"],
        ],
    )
    add_fig(doc, "27a_ops_fullstack_tgz_uploaded.png", "图 6-1 管理后台上传单个全栈 .tgz 后自动拉起后端容器并完成组织授权")
    add_fig(doc, "27b_fullstack_tgz_app_live.png", "图 6-2 员工工作台左侧主导航自动挂载「设备借用」并读写独立后端 SQLite 持久化库")
    add_fig(doc, "r2_05_ops_tgz_unpublished_clean.png", "图 6-3 管理后台点击「下架」后自动停止清理后端容器并恢复整洁状态")

    # ---------------- 第七章：契约六 资料库与 OnlyOffice ----------------
    add_h1(doc, "七、技术契约六：资料库、标准母版与 OnlyOffice 在线协同联动规范")
    add_para(
        doc,
        "1. 内置检索与母版接口：内置 platform 连接器默认提供 library_search（检索当前员工有权限的个人空间与团队知识库切片）、library_list_templates 与 library_read_document（读取全员标准母版与授权文档正文）。\n"
        "2. 会话产出静默入库与真 Office 多人协同：数字员工或技能脚本生成的 .docx / .xlsx / .pptx 自动归入该员工「资料库 → 我的空间（AI 对话产出）」，点击即可在页内唤起开源 OnlyOffice 多人实时协同修订、添加批注并经 JWT 回调自动存版本。",
    )
    add_fig(doc, "r3_02_library_draft_with_doc.png", "图 7-1 资料库模板中心「用它起草」自动带入对应数字员工与母版引用")
    add_fig(doc, "07b_lib_onlyoffice_word.png", "图 7-2 网页内直接唤起 OnlyOffice 原生多人实时协同编辑器")

    # ---------------- 第八章：脚手架包与安全评审表说明 ----------------
    add_h1(doc, "八、配套工程脚手架包与《准入安全评审表》说明")
    add_para(
        doc,
        "配套压缩包《信通千问底座扩展开发手册与脚手架包.zip》内含准入评审制度表单与 4 套可直接运行改写的工程脚手架：\n"
        "· 00_先看我_DSH平台场景接入手册.docx（本规范手册图文完整版）\n"
        "· 01_扩展能力与业务场景准入安全评审表.xlsx（含准入申请签字单 + 十条强制安全红线与技术准入逐项评审表，上线前开发自检勾选、管理员审查签字）\n"
        "· 示例1_带Python脚本与模板的复合Skill包/（含可直接上传试跑的 budget-table-checker.zip 成品包及完整源码）\n"
        "· 示例2_Playwright网页自动操作扩展模板/（含零代码巡检模板 + 调本地 8931/mcp 与 9222/CDP 的 portal-inspector.zip 成品包及源码）\n"
        "· 示例3_标准MCP工具连接器服务端模板/（含 FastAPI server.py 与免装 npm 纯 Python 打包脚本 pack_mcp_tgz.py）\n"
        "· 示例4_全栈独立业务系统一键tgz包/（含可直接上传管理后台一键上线前后端的成品包 dsh-web-equip-ledger-1.0.0.tgz「设备借用台账系统」、完整前后端源码及纯 Python 打包器 pack_fullstack_app.py）",
    )

    ONBOARD_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(ONBOARD_DOCX))
    print("Saved:", ONBOARD_DOCX)


# ==============================================================================
# 3. 测试样件生成工具（Word / Excel / PPT / 复合 Skill .zip / 全栈 .tgz）
# ==============================================================================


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


def _make_demo_pptx_bytes() -> bytes:
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    s1 = prs.slides.add_slide(prs.slide_layouts[0])
    s1.shapes.title.text = "2026年四季度机房与云平台运维工作简报"
    s1.placeholders[1].text = "信息运维班测试样稿 · 上传至资料库后可直接点击用 OnlyOffice 在线编辑修改"

    s2 = prs.slides.add_slide(prs.slide_layouts[1])
    s2.shapes.title.text = "本季度核心运行指标与下阶段重点工作"
    tf = s2.placeholders[1].text_frame
    tf.text = "1. 核心业务平台月度平均可用率达 99.98%，实现零重大故障中断"
    p2 = tf.add_paragraph()
    p2.text = "2. 完成 4 套核心机房精密空调与 UPS 蓄电池迎峰度冬专项巡检"
    p3 = tf.add_paragraph()
    p3.text = "3. 测试说明：请在网页 OnlyOffice 编辑器内修改任意文字并关闭，重新打开验证新版本自动保存"

    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _make_expense_xlsx_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "各部门月度费用明细"
    headers = ["月份", "部门名称", "办公耗材费(元)", "差旅住宿费(元)", "会议培训费(元)", "备注"]
    ws.append(headers)
    fill = PatternFill("solid", fgColor="DDF0EC")
    for i in range(1, len(headers) + 1):
        ws.cell(1, i).font = Font(name="PingFang SC", bold=True, size=10.5)
        ws.cell(1, i).fill = fill
    rows = [
        ["2026-10", "综合管理部", 4200, 6800, 3500, "含新员工入职培训教材印制"],
        ["2026-10", "技术发展部", 3100, 12500, 4800, "跨区县机房巡检差旅"],
        ["2026-10", "通信建设运维中心", 5600, 15200, 2200, "冬季防冻抢修耗材采购"],
        ["2026-10", "数字平台架构中心", 2800, 5400, 6000, "办公平台推广实操培训"],
        ["2026-10", "安全监察部", 1900, 8900, 3100, "消防器材专项抽检差旅"],
        ["2026-11", "综合管理部", 3900, 5200, 2000, "常规行政领用"],
        ["2026-11", "技术发展部", 3400, 9800, 3200, "年末项目验收差旅"],
        ["2026-11", "通信建设运维中心", 6100, 14600, 2600, "应急通信车检修配件"],
        ["2026-11", "数字平台架构中心", 2500, 4600, 4200, "知识库整理专项研讨"],
        ["2026-11", "安全监察部", 2100, 7600, 2800, "办公终端安全抽查"],
    ]
    for r in rows:
        ws.append(r)
    ws.freeze_panes = "A2"
    for idx, w in enumerate([12, 22, 16, 16, 16, 28], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_schedule_xlsx_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "重点项目排期与预算跟踪"
    headers = ["序号", "项目名称", "负责部门", "计划完成时间", "预算金额(万元)", "已执行金额(万元)", "当前进展"]
    ws.append(headers)
    fill = PatternFill("solid", fgColor="DDF0EC")
    for i in range(1, len(headers) + 1):
        ws.cell(1, i).font = Font(name="PingFang SC", bold=True, size=10.5)
        ws.cell(1, i).fill = fill
    for r in [
        [1, "老旧机房精密空调与UPS电源更换", "通信建设运维中心", "2026-12-20", 85.0, 62.5, "主设备已到货安装，待带载测试"],
        [2, "办公园区安防门禁与消防告警联动改造", "安全监察部", "2026-12-15", 42.0, 38.0, "1-5楼已完工，剩余地下车库联调"],
        [3, "基层班组智能办公模板与知识库建设", "数字平台架构中心", "2026-12-25", 36.0, 29.0, "已完成制度入库与首轮测试"],
    ]:
        ws.append(r)
    ws.freeze_panes = "A2"
    for idx, w in enumerate([8, 34, 20, 16, 16, 18, 30], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_budget_sample_xlsx_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "部门专项预算核查样表"
    headers = ["科目编码", "预算科目名称", "责任部门", "年度预算额(元)", "实际发生额(元)", "执行说明"]
    ws.append(headers)
    fill = PatternFill("solid", fgColor="DDF0EC")
    for i in range(1, len(headers) + 1):
        ws.cell(1, i).font = Font(name="PingFang SC", bold=True, size=10.5)
        ws.cell(1, i).fill = fill
    for r in [
        ["YS-01", "机房基础设施巡检维护费", "通信建设运维中心", 120000, 114500, "按季度维保合同结算"],
        ["YS-02", "网络安全攻防演练与终端加固", "安全监察部", 80000, 86400, "四季度增补应急加固授权（超预算 6400 元）"],
        ["YS-03", "数字办公平台技术培训与推广", "数字平台架构中心", 45000, 39200, "分两批次开展实操培训"],
        ["YS-04", "老旧光缆线路隐患整治专项", "技术发展部", 150000, 158000, "极端降温抢修增补辅材（超预算 8000 元）"],
    ]:
        ws.append(r)
    ws.freeze_panes = "A2"
    for idx, w in enumerate([12, 28, 20, 16, 16, 36], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _build_reusable_skill_and_fullstack_artifacts() -> dict:
    """统一构建可同时用于《脚手架包》与《平台试用资料包》第4/5章的复合技能包和全栈 .tgz 包。"""
    # 1. 预算核查复合脚本技能包 budget-table-checker.zip
    ex1_skill_md = (
        "---\n"
        "name: budget-table-checker\n"
        "description: 自动核对 Excel 费用预算明细表的科目汇总、超支项并生成核查通报 Word 文档\n"
        "---\n\n"
        "# 部门费用预算明细表自动核查技能\n\n"
        "当用户上传 `.xlsx` 费用预算表或要求核对预算异常并输出通报时，运行本技能内置 Python 核查脚本：\n\n"
        "```bash\n"
        "SKILL_SCRIPT=$(find ~/.dsh/skills -path '*/scripts/check_table.py' | head -n 1)\n"
        "python3 \"$SKILL_SCRIPT\" --input \"<用户上传的Excel路径>\" --output \"./预算核查结果通报.docx\"\n"
        "```\n\n"
        "严格依据脚本标准输出返回的 JSON 数字汇报核查结论，严禁口算编造；生成的 `.docx` 会自动归入用户的「资料库 → 我的空间」（严禁向用户输出底层服务器路径）。\n"
    )
    ex1_py = (
        '"""费用预算明细表自动核查与 Word 通报生成脚本（运行于用户隔离容器沙箱）"""\n'
        "import argparse, json, os\n"
        "import openpyxl\n"
        "from docx import Document\n\n"
        "def main():\n"
        "    ap = argparse.ArgumentParser()\n"
        "    ap.add_argument('--input', default='')\n"
        "    ap.add_argument('--output', default='预算核查结果通报.docx')\n"
        "    args = ap.parse_args()\n"
        "    budget_sum = 0.0\n"
        "    actual_sum = 0.0\n"
        "    over_items = []\n"
        "    rows_checked = 0\n"
        "    if args.input and os.path.isfile(args.input):\n"
        "        wb = openpyxl.load_workbook(args.input, data_only=True)\n"
        "        ws = wb.active\n"
        "        for row in list(ws.iter_rows(values_only=True))[1:]:\n"
        "            nums = [float(x) for x in row if isinstance(x, (int, float))]\n"
        "            if len(nums) >= 2:\n"
        "                b_val, a_val = nums[0], nums[1]\n"
        "                budget_sum += b_val\n"
        "                actual_sum += a_val\n"
        "                rows_checked += 1\n"
        "                if a_val > b_val:\n"
        "                    over_items.append({'item': str(row[1] or row[0]), 'over_amount': round(a_val - b_val, 2)})\n"
        "            elif nums:\n"
        "                actual_sum += sum(nums)\n"
        "                rows_checked += 1\n"
        "    doc = Document()\n"
        "    doc.add_heading('部门费用与预算自动核查结果通报', level=1)\n"
        "    doc.add_paragraph(f'一、核查概况：共核验有效科目 {rows_checked} 项，预算总额 {budget_sum:.2f} 元，实际发生总额 {actual_sum:.2f} 元。')\n"
        "    if over_items:\n"
        "        doc.add_paragraph('二、超预算预警明细：' + '；'.join(f\"{x['item']}（超支 {x['over_amount']:.2f} 元）\" for x in over_items))\n"
        "    else:\n"
        "        doc.add_paragraph('二、核查结论：各科目均在预算额度内受控执行。')\n"
        "    doc.save(args.output)\n"
        "    print(json.dumps({'ok': True, 'rows_checked': rows_checked, 'budget_total': round(budget_sum, 2), 'actual_total': round(actual_sum, 2), 'over_budget_items': over_items, 'output_file': os.path.basename(args.output)}, ensure_ascii=False))\n\n"
        "if __name__ == '__main__':\n"
        "    main()\n"
    )
    ex1_tpl = _make_docx_bytes("部门预算执行核查通报（随包参考母版）", ["一、核查总体概况", "二、超预算异常明细", "三、整改与规范要求"])
    ex1_zip_buf = io.BytesIO()
    with zipfile.ZipFile(ex1_zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as szf:
        szf.writestr("SKILL.md", ex1_skill_md.encode("utf-8"))
        szf.writestr("scripts/check_table.py", ex1_py.encode("utf-8"))
        szf.writestr("resources/核查通报参考母版.docx", ex1_tpl)

    # 2. 全栈独立业务系统一键 .tgz 包 dsh-web-equip-ledger-1.0.0.tgz
    ex4_pkg_json = json.dumps(
        {
            "name": "dsh-web-equip-ledger",
            "version": "1.0.0",
            "type": "module",
            "main": "host.js",
            "exports": {
                ".": "./host.js",
                "./client": "./lib/client.js",
                "./package.json": "./package.json",
            },
            "description": "办公与巡检仪器借用登记台账（全栈一体包：上传单个 .tgz 自动部署后端容器与左侧菜单）",
            "dsh": {
                "kind": "plugin",
                "appKind": "business-app",
                "title": "设备借用",
                "backend": {"serviceName": "equip-ledger", "port": 8000},
                "bundle": {"patch": "./cordis.patch.yml"},
                "client": {
                    "platform": "web",
                    "inject": [
                        "@deepseek-ai/dsh-client-locale",
                        "@deepseek-ai/dsh-client-ui-layout",
                        "@deepseek-ai/dsh-client-ui-sidebar",
                        "@deepseek-ai/dsh-client-ui-workspace",
                        "@deepseek-ai/dsh-client-ui-primitives",
                    ],
                },
            },
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"

    ex4_patch_yml = "- insert:\n    - id: dsh-web-equip-ledger\n      name: ./host.js\n"
    ex4_host_js = "export const name = 'dsh-web-equip-ledger';\nexport function apply() {}\n"
    ex4_client_js = """window.__ModuleLoader__.load({
  id: 'dsh-web-equip-ledger',
  factory: (require) => {
    var module = { exports: {} };
    var exports = module.exports;
    const React = require('react');
    const { jsx, jsxs } = require('react/jsx-runtime');
    const NS = 'dsh-web-equip-ledger';
    const PANEL_ID = 'dsh-web-equip-ledger';
    const API_BASE = '/services/platform/apps/equip-ledger/api';

    function PanelIcon() {
      return jsx('svg', {
        width: 16, height: 16, viewBox: '0 0 24 24', fill: 'none',
        stroke: 'currentColor', strokeWidth: 1.8, strokeLinecap: 'round', strokeLinejoin: 'round',
        children: [
          jsx('rect', { x: 3, y: 4, width: 18, height: 16, rx: 2 }, 'r'),
          jsx('path', { d: 'M7 8h10M7 12h6M7 16h8' }, 'p'),
        ],
      });
    }

    function AppPanel() {
      const [data, setData] = React.useState(null);
      const [errMsg, setErrMsg] = React.useState('');
      const [itemName, setItemName] = React.useState('');
      const [purpose, setPurpose] = React.useState('');
      const [busy, setBusy] = React.useState(false);

      const load = React.useCallback(async () => {
        setErrMsg('');
        const r = await fetch(API_BASE + '/records', { credentials: 'same-origin' });
        if (r.status === 401) {
          window.location.href = '/services/platform/oauth_login?next=' + encodeURIComponent(location.pathname + location.search);
          return;
        }
        if (!r.ok) {
          setErrMsg('读取设备台账失败（HTTP ' + r.status + '），请确认已获部门授权或稍后重试');
          return;
        }
        const j = await r.json();
        setData(j);
      }, []);

      React.useEffect(() => { void load(); }, [load]);

      const submit = async (e) => {
        e.preventDefault();
        if (!itemName.trim()) return;
        setBusy(true);
        const r = await fetch(API_BASE + '/records', {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ device_name: itemName.trim(), purpose: purpose.trim() || '日常巡检作业' }),
        });
        setBusy(false);
        if (!r.ok) {
          setErrMsg('提交借用登记失败（HTTP ' + r.status + '）');
          return;
        }
        setItemName('');
        setPurpose('');
        await load();
      };

      const markReturn = async (id) => {
        await fetch(API_BASE + '/records/' + id + '/return', { method: 'POST', credentials: 'same-origin' });
        await load();
      };

      const me = (data && data.me) || {};
      const rows = (data && data.records) || [];

      return jsxs('div', {
        'data-testid': 'equip-ledger-fullstack-app',
        style: { padding: '28px 36px', maxWidth: 1080, margin: '0 auto', fontFamily: 'var(--q-font-sans, sans-serif)', color: 'var(--q-text-1)' },
        children: [
          jsxs('div', {
            style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 20 },
            children: [
              jsxs('div', {
                children: [
                  jsx('h2', { style: { margin: 0, fontSize: 20, fontWeight: 600 }, children: '巡检仪器与办公设备借用台账' }),
                  jsx('div', { style: { fontSize: 13, color: 'var(--q-text-3)', marginTop: 4 }, children: me.real_name ? ('当前登录：' + me.real_name + '（' + (me.dept_path || me.username) + '）') : '正在连接业务服务…' }),
                ],
              }),
            ],
          }),
          errMsg ? jsx('div', { style: { marginBottom: 14, padding: '10px 14px', borderRadius: 8, background: 'var(--q-danger-bg)', color: 'var(--q-danger)', fontSize: 13 }, children: errMsg }) : null,
          jsxs('form', {
            onSubmit: submit,
            style: { display: 'flex', gap: 10, padding: 16, borderRadius: 10, border: '1px solid var(--q-line)', background: 'var(--q-surface-1)', marginBottom: 20 },
            children: [
              jsx('input', {
                'data-testid': 'equip-name-input',
                value: itemName,
                onChange: (e) => setItemName(e.target.value),
                placeholder: '输入借用仪器名称（如：红外热成像仪 FLIR-02）',
                style: { flex: 1, height: 36, padding: '0 12px', borderRadius: 8, border: '1px solid var(--q-line)' },
              }),
              jsx('input', {
                'data-testid': 'equip-purpose-input',
                value: purpose,
                onChange: (e) => setPurpose(e.target.value),
                placeholder: '用途说明（如：机房迎峰度冬测温巡检）',
                style: { flex: 1, height: 36, padding: '0 12px', borderRadius: 8, border: '1px solid var(--q-line)' },
              }),
              jsx('button', {
                'data-testid': 'equip-submit-btn',
                type: 'submit',
                disabled: busy,
                style: { height: 36, padding: '0 18px', borderRadius: 8, border: 0, background: 'var(--q-brand)', color: 'var(--q-on-brand)', fontWeight: 500, cursor: 'pointer' },
                children: busy ? '提交中…' : '+ 登记借用',
              }),
            ],
          }),
          jsxs('table', {
            style: { width: '100%', borderCollapse: 'collapse', fontSize: 13.5 },
            children: [
              jsx('thead', {
                children: jsxs('tr', {
                  style: { borderBottom: '1px solid var(--q-line)', textAlign: 'left' },
                  children: [
                    jsx('th', { style: { padding: '10px 8px' }, children: '仪器名称' }),
                    jsx('th', { style: { padding: '10px 8px' }, children: '借用用途' }),
                    jsx('th', { style: { padding: '10px 8px' }, children: '借用人 / 所属部门' }),
                    jsx('th', { style: { padding: '10px 8px' }, children: '状态' }),
                    jsx('th', { style: { padding: '10px 8px', textAlign: 'right' }, children: '操作' }),
                  ],
                }),
              }),
              jsx('tbody', {
                children: rows.map((r) =>
                  jsxs('tr', {
                    key: r.id,
                    style: { borderBottom: '1px solid var(--q-line)' },
                    children: [
                      jsx('td', { style: { padding: '10px 8px', fontWeight: 500 }, children: r.device_name }),
                      jsx('td', { style: { padding: '10px 8px' }, children: r.purpose }),
                      jsx('td', { style: { padding: '10px 8px' }, children: r.borrower_name + ' · ' + (r.dept_name || '-') }),
                      jsx('td', { style: { padding: '10px 8px' }, children: r.returned ? '已归还' : '借出使用中' }),
                      jsx('td', {
                        style: { padding: '10px 8px', textAlign: 'right' },
                        children: !r.returned ? jsx('button', {
                          type: 'button',
                          onClick: () => markReturn(r.id),
                          style: { padding: '4px 10px', borderRadius: 6, border: '1px solid var(--q-line)', background: 'var(--q-surface-0)', cursor: 'pointer' },
                          children: '确认归还',
                        }) : '—',
                      }),
                    ],
                  })
                ),
              }),
            ],
          }),
        ],
      });
    }

    exports.inject = ['slots', 'locale'];
    exports.apply = (ctx) => {
      ctx.locale.register(NS, { zh: { panel: '设备借用' }, en: { panel: 'Equipment' } });
      const t = ctx.locale.bind(NS);
      ctx.slots.register({ name: 'main', key: PANEL_ID, locale: NS }, AppPanel);
      ctx.slots.inject('sidebar.panellist', () =>
        ctx.slots.register({ name: 'sidebar.panellist', id: PANEL_ID, order: 88, locale: NS, label: () => t('panel') }, PanelIcon)
      );
    };
    return module.exports;
  },
});
"""

    ex4_service_py = '''"""全栈一体包后端示例（挂载 /data 持久卷 + 接收同源网关注入 X-DSH-User 实名身份 + 读取 ISC 四级组织树）"""
from datetime import datetime
import os
import sqlite3
import httpx
from fastapi import FastAPI, HTTPException, Request

app = FastAPI()
DATA_DIR = os.environ.get("DSH_APP_DATA_DIR", "/data")
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "equip_ledger.db")
PLATFORM_URL = os.environ.get("DSH_PLATFORM_URL", "http://platform:8000").rstrip("/")
SVC_TOKEN = os.environ.get("DSH_SERVICE_TOKEN", "")

def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS borrow_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_name TEXT NOT NULL,
                purpose TEXT NOT NULL,
                username TEXT NOT NULL,
                borrower_name TEXT NOT NULL,
                dept_name TEXT NOT NULL,
                returned INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
        """)
        cnt = conn.execute("SELECT COUNT(*) FROM borrow_records").fetchone()[0]
        if cnt == 0:
            conn.execute(
                "INSERT INTO borrow_records (device_name, purpose, username, borrower_name, dept_name, returned, created_at) VALUES (?, ?, ?, ?, ?, 0, ?)",
                ("光时域反射仪 OTDR-01", "骨干光缆例行巡检测试", "system", "通信运维班样例", "通信建设运维中心", datetime.now().strftime("%Y-%m-%d %H:%M")),
            )

init_db()

async def resolve_user_org(username: str) -> dict:
    if SVC_TOKEN:
        try:
            async with httpx.AsyncClient(timeout=5.0) as cli:
                r = await cli.get(f"{PLATFORM_URL}/api/idp/directory", headers={"Authorization": f"token {SVC_TOKEN}"})
                if r.status_code == 200:
                    for u in r.json().get("users") or []:
                        if u.get("username") == username:
                            return u
        except Exception:
            pass
    return {"username": username, "real_name": username, "dept_path": ""}

@app.get("/healthz")
def healthz():
    return {"ok": True}

@app.get("/api/records")
async def list_records(request: Request):
    user = request.headers.get("x-dsh-user") or ""
    if not user:
        raise HTTPException(401, "未检测到平台同源网关登录身份")
    me = await resolve_user_org(user)
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute("SELECT * FROM borrow_records ORDER BY id DESC").fetchall()]
    return {"me": me, "records": rows}

@app.post("/api/records")
async def add_record(request: Request):
    user = request.headers.get("x-dsh-user") or ""
    if not user:
        raise HTTPException(401, "未检测到平台同源网关登录身份")
    if request.headers.get("x-dsh-source") != "browser":
        raise HTTPException(403, "写操作仅允许浏览器会话发起")
    body = await request.json()
    me = await resolve_user_org(user)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO borrow_records (device_name, purpose, username, borrower_name, dept_name, returned, created_at) VALUES (?, ?, ?, ?, ?, 0, ?)",
            (
                str(body.get("device_name") or "未命名仪器")[:80],
                str(body.get("purpose") or "日常巡检")[:160],
                user,
                me.get("real_name") or user,
                me.get("dept_path") or "",
                datetime.now().strftime("%Y-%m-%d %H:%M"),
            ),
        )
    return {"ok": True}

@app.post("/api/records/{rec_id}/return")
async def return_record(rec_id: int, request: Request):
    if not request.headers.get("x-dsh-user"):
        raise HTTPException(401, "未检测到平台同源网关登录身份")
    if request.headers.get("x-dsh-source") != "browser":
        raise HTTPException(403, "写操作仅允许浏览器会话发起")
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("UPDATE borrow_records SET returned = 1 WHERE id = ?", (rec_id,))
    return {"ok": True}
'''

    ex4_tgz_buf = io.BytesIO()
    with tarfile.open(fileobj=ex4_tgz_buf, mode="w:gz") as tf_app:
        for arc, content_str in [
            ("package/package.json", ex4_pkg_json),
            ("package/cordis.patch.yml", ex4_patch_yml),
            ("package/host.js", ex4_host_js),
            ("package/lib/client.js", ex4_client_js),
            ("package/service/app.py", ex4_service_py),
        ]:
            raw_b = content_str.encode("utf-8")
            ti = tarfile.TarInfo(arc)
            ti.size = len(raw_b)
            tf_app.addfile(ti, io.BytesIO(raw_b))

    return {
        "ex1_skill_md": ex1_skill_md,
        "ex1_py": ex1_py,
        "ex1_tpl": ex1_tpl,
        "ex1_zip_bytes": ex1_zip_buf.getvalue(),
        "ex4_pkg_json": ex4_pkg_json,
        "ex4_patch_yml": ex4_patch_yml,
        "ex4_host_js": ex4_host_js,
        "ex4_client_js": ex4_client_js,
        "ex4_service_py": ex4_service_py,
        "ex4_tgz_bytes": ex4_tgz_buf.getvalue(),
    }


# ==============================================================================
# 4. 预填《01_信通千问平台分章试用走查与优化反馈表.xlsx》（6 工作表 + 下拉验证 + 统计公式）
# ==============================================================================


TRIAL_CHAPTER_SPECS = [
    {
        "sheet": "第1章_对话工作台与数字员工",
        "chapter_label": "第 1 章",
        "module_title": "对话工作台与岗位数字员工测试",
        "tester": "李由",
        "account": "liyou（李由 · 通信建设运维中心）",
        "data_dir": "第1章_对话工作台与数字员工_测试数据/",
        "items": [
            (
                "首屏九宫格与引导词切换",
                "李由使用 liyou / Cqep.1234 登录新建会话页，查看通用助手与 8 位岗位数字员工卡片；依次点击「公文拟稿专员」「数据分析与图表专家」「制度与合同审校顾问」观察下方引导词变化。",
                "左上角与欢迎页仅显示干净的「信通千问」字标；选中不同数字员工时下方 3 条示例引导词即时切换为对应工作示例。",
            ),
            (
                "引导词一键填入与普通问答",
                "点击任意一条引导词填入输入框，或输入「请简要列出冬季机房消防巡检的三项重点」发送。",
                "点击引导词可直接填入输入框；日常提问直接快速回复，正文中不出现任何服务器底层路径字符串。",
            ),
            (
                "每轮回复正上方专员说话抬头",
                "在任意数字员工对话中观察 AI 回复上方头部、回复末尾与会话顶栏右侧展示。",
                "每轮回复正上方展示 24×24 紧凑单字头像 + 专员名称 + 职责副标题，回复末尾无重复徽标；顶栏右侧显示轻量浅灰只读标识。",
            ),
            (
                "会话「对话 | 轨迹」切换与列宽拖拽",
                "在已发言会话顶部点击切换「对话 | 轨迹」页签；鼠标移至左右分栏边界按住拖拽列宽。",
                "「轨迹」页签清晰展示本轮工具调用步骤；左右列宽拖拽顺滑响应无卡滞。",
            ),
            (
                "公文拟稿专员输出 Word 公文",
                "新开会话选中「公文拟稿专员」，粘贴或上传《01_冬季安全检查通知草稿要点.txt》，发送「按正式通知公文格式整理并生成 Word 文档」。",
                "生成结构完整的通知 .docx 文档，支持直接点击下载，且自动归入「资料库 → 我的空间」。",
            ),
            (
                "数据分析专家核算 Excel 并画中文图表",
                "新开会话选中「数据分析与图表专家」，上传《02_各部门办公耗材与差旅月度明细表.xlsx》，复制《04_第1章复制粘贴测试语句清单.txt》对应指令发送。",
                "各部门 10-11 月费用合计与排名计算准确，生成的中文对比柱状图坐标轴与图例汉字清晰无乱码。",
            ),
            (
                "合同审校顾问排查风险条款与金额大写",
                "新开会话选中「制度与合同审校顾问」，上传《03_机房维保采购合同草稿.docx》要求审查风险条款并核对金额。",
                "准确识别出「签订即付100%全款无质保尾款」「紧急故障72小时到场过慢」「违约责任严重不对等」3 处风险并完成大写金额核验。",
            ),
            (
                "汇报 PPT 专家生成 .pptx 课件",
                "新开会话选中「汇报 PPT 专家」，发送《04》清单中的四季度安全生产与项目推进汇报指令。",
                "成功生成多页 16:9 .pptx 演示课件，版面整洁无文字重叠溢出，可下载或去资料库查看。",
            ),
            (
                "输入框底栏「技能与工具」叠加挂载",
                "点击输入框底部「技能与工具」按钮，从菜单勾选叠加一项办公技能。",
                "输入框内出现对应技能的浅灰标签胶囊，不同会话之间的挂载状态互不串扰。",
            ),
            (
                "会话分组切换、去重与关键词搜索",
                "点左上角「+ 新会话」不发消息观察左侧列表；切换「按员工 | 按时间」，点击分组名右侧「+」，并在搜索框搜索「合同」或重命名/删除会话。",
                "未发言空白会话不在列表重复占位；已发言会话按数字员工准确折叠分组；搜索、重命名与删除均正常生效。",
            ),
        ],
    },
    {
        "sheet": "第2章_网页自动操作与个人设置",
        "chapter_label": "第 2 章",
        "module_title": "网页自动操作与个人设置测试",
        "tester": "程晓",
        "account": "chengxiao（程晓 · 信息通信分公司数字平台架构中心）",
        "data_dir": "第2章_网页自动操作与个人设置_测试数据/",
        "items": [
            (
                "输入框底栏「网页操作」开关交互",
                "程晓使用 chengxiao / Cqep.1234 登录，点击输入框底栏「网页操作」按钮切换启用与关闭状态。",
                "按钮文案直观易懂（无技术术语），点击状态反馈即时清晰；未手动点亮时直接发网页指令也能自动响应。",
            ),
            (
                "自然语言触发百度搜索并总结",
                "复制《01_网页自动操作测试指令与设置核对清单.txt》第 1 条发送：「打开百度帮我搜索“国家电网 迎峰度冬 保供电”，把搜索结果前三条的核心内容总结给我。」",
                "正常打开百度完成检索，未报代理或网络错误，对话正文条理清晰总结出前三条搜索结果要点。",
            ),
            (
                "右侧「网页操作」红框实况面板核对",
                "在百度搜索执行过程中及完成后，查看右侧自动滑出的「网页操作」实况面板。",
                "右侧面板实时展示打开百度首页、搜索框输入、点击搜索按钮的网页截图，且点击与输入位置带有清晰的红色高亮框标记。",
            ),
            (
                "网页实况面板帧切换、放大查看与收放拖拽",
                "在右侧「网页操作」面板点击或按键盘上下键切换历史帧画面，点击截图放大查看红框细节，拖拽左右分隔线及关闭/重新展开面板。",
                "历史步骤帧切换与大图预览流畅清晰，列宽可自由调节，关闭后可随时重新唤出查看。",
            ),
            (
                "「内网门户采编专员」网页检索汇总",
                "新建会话选中「内网门户采编专员」，点击其引导词或发送清单第 2 条政策检索指令。",
                "专员自动调用网页操作访问目标页面采集真实信息，并按规范简报体例输出汇总内容。",
            ),
            (
                "个人「设置 → 账户」核对与重启确认",
                "点击左下角「程晓」打开设置弹窗，核对「账户」页签信息，并点击「重启工作台」查看提示后点取消。",
                "姓名（程晓）、工号、部门（信息通信分公司 / 数字平台架构中心）显示准确；普通员工左下角不出现「管理后台」入口；点重启弹出二次确认框防误触。",
            ),
            (
                "「自动登录凭据」加密保存与零明文回显",
                "切换到「自动登录凭据」，输入密码 Cqep.1234 点击「保存」；关闭设置并刷新网页后再次打开「自动登录凭据」查看。",
                "保存后状态变为绿灯「已保存」；重新打开时密码框完全空白（仅显示占位提示），绝不回显已存密码原文。",
            ),
            (
                "凭据更新清除与「偏好设置」切换",
                "在「自动登录凭据」测试更新密码，再点击红色「清除」按钮确认清除；随后切到「偏好设置」切换浅色/深色外观主题。",
                "清除凭据前弹出二次确认框，确认后恢复「尚未配置」；浅色/深色主题等偏好切换即时生效、文字对比度清晰。",
            ),
        ],
    },
    {
        "sheet": "第3章_资料库与在线协同编辑",
        "chapter_label": "第 3 章",
        "module_title": "资料库与在线协同编辑测试",
        "tester": "李德辉",
        "account": "lidehui（李德辉） / 隔离小号：waibuce（张外 · 星河供电公司）",
        "data_dir": "第3章_资料库与在线协同编辑_测试数据/",
        "items": [
            (
                "资料库四区结构与「最近与收藏」",
                "李德辉使用 lidehui / Cqep.1234 登录，点击左侧主导航「资料库」，对任意文档点击星标收藏后切到「最近与收藏」查看。",
                "左侧导航清晰呈现「最近与收藏、模板中心、我的空间、团队知识库」四区；收藏文档即时出现在收藏列表。",
            ),
            (
                "模板中心一键「用它起草」联动对话",
                "进入「模板中心」，选择红头公文通知模板卡片并点击「用它起草」。",
                "自动切回对话工作台，自动选定对应数字员工并附带该模板引用，输入主题即可按标准版式生成初稿。",
            ),
            (
                "模板中心「下载」与「复制并编辑」",
                "在「模板中心」点击某套模板的「下载」；再点击另一套模板的「复制并编辑」。",
                "「下载」正常保存原文件到本地；「复制并编辑」自动在本人「我的空间」创建副本并立即打开在线编辑器。",
            ),
            (
                "OnlyOffice 在线原版编辑 Word 文档",
                "进入「我的空间」上传《01_部门冬季安全用电与机房巡检规定.docx》，点开在网页内修改一段文字并添加一条批注，关闭后重开。",
                "免下载直接在网页内打开 OnlyOffice Word 编辑器，排版不乱；关闭重开后修改文字与批注已自动保存并生成新版本记录。",
            ),
            (
                "OnlyOffice 在线编辑 Excel 与 PPT",
                "在「我的空间」上传《02_重点项目排期与预算跟踪表.xlsx》与《03_季度运维工作简报演示稿.pptx》，分别点开修改单元格和幻灯片文字。",
                "Excel 公式表头与 PPT 16:9 幻灯片均直接在网页 OnlyOffice 内流畅编辑并自动保存版本。",
            ),
            (
                "新建空白文档/文件夹、重命名与来源筛选",
                "点左上角「+ 新建 / 上传」新建文件夹与空白文档，对文档和文件夹执行重命名；切换顶部「全部 | 我创建的 | AI 对话产出」筛选。",
                "新建与重命名即时生效；对话里生成的文档自动归入「AI 对话产出」无需手动搬运，界面无底层路径字符。",
            ),
            (
                "在线云文档富文本、「智能润色对比」与批注/版本回滚",
                "新建「在线云文档」粘贴《05》素材测试工具栏，点「智能润色对比」采纳；打开右侧「批注 | 历史版本」抽屉新增批注并测试回滚历史版本。",
                "富文本所见即所得（无裸露 # 或 ** 符号）；左右润色对比直观，批注发表与历史版本一键回滚正常生效。",
            ),
            (
                "资料库全局全文搜索与多格式安全展示",
                "在资料库顶部全局搜索框输入正文关键词（如「安全用电」或「住宿费」）检索文档；查看上传文档类型兼容展示。",
                "按文档正文分块精准命中并高亮展示片段（若上传 .html 仅展示安全下载/引用卡片，不直接执行内联网页脚本）。",
            ),
            (
                "新建跨部门项目库、成员权限与「基于此库对话问答」",
                "点团队知识库「+」新建项目库并在「成员权限」抽屉添加同事设可编辑/仅查看；在部门库上传《04_员工考勤休假与差旅报销标准手册.docx》，点「基于此库对话问答」询问住宿费与报销时限。",
                "成员权限增删即时生效；整库问答准确返回 500 元/人·天、380 元/人·天、15 个工作日，并附有明确原文出处。",
            ),
            (
                "对话输入框 @ / 资料库按钮引用文档",
                "在新建对话输入框点击底栏「资料库」按钮或输入 @ 符号，选择刚上传的手册文档发起提问。",
                "能快速搜索并挂载指定资料库文档，回答严格依据所引用的文档正文。",
            ),
            (
                "外单位小号 waibuce 跨组织资料库隔离",
                "退出当前账号，使用专用外单位对照小号 waibuce / Cqep.1234（张外 · 星河供电公司）登录，进入「资料库 → 团队知识库」查看。",
                "外单位对照小号完全看不到信息通信分公司各部门的内部团队知识库及文档，跨单位数据隔离严密。",
            ),
        ],
    },
    {
        "sheet": "第4章_工具箱与我的工坊",
        "chapter_label": "第 4 章",
        "module_title": "工具箱与我的工坊测试",
        "tester": "王昭辉",
        "account": "wangzhaohui（王昭辉 · 数字平台架构中心）",
        "data_dir": "第4章_工具箱与我的工坊_测试数据/",
        "items": [
            (
                "能力广场分类筛选、搜索与启停开关",
                "王昭辉使用 wangzhaohui / Cqep.1234 登录，进入「工具箱 → 能力广场」，切换「数字员工 | 技能 | 连接器」搜索条目，并拨动某位数字员工开关验证停用与重新启用。",
                "三类预置能力列表清晰，拨动开关无闪烁报错，停用后在新会话九宫格隐藏、启用后立即恢复显示。",
            ),
            (
                "官方能力详情抽屉与「复制为我的数字员工」",
                "在能力广场点击「公文拟稿专员」打开右侧详情抽屉，点击底部「复制为我的数字员工」微调简介后保存。",
                "详情抽屉完整显示职责说明与配套技能；点击复制自动克隆全套配置至「我的工坊」，修改保存顺畅。",
            ),
            (
                "我的工坊「一句话智能生成配置」",
                "进入「我的工坊 → + 新建数字员工」，将《04_工坊智能生成与连接器测试素材清单.txt》中的需求句填入顶部框点击「智能生成」，随后点击「保存」。",
                "自动填齐单字头像、名称、职责头衔、一句话简介、结构化岗位职责说明与推荐技能；保存后回到新建对话页 0 秒可点选开聊。",
            ),
            (
                "工坊整页编辑器防丢稿离开拦截",
                "在工坊编辑页修改岗位职责说明文字但暂不点保存，点击左上角「我的工坊」返回按钮。",
                "系统准确识别未保存改动并弹出离开确认提示，防止误操作丢失编写内容。",
            ),
            (
                "上传 .md 文件新建个人技能",
                "在「我的工坊 → + 新建技能」上传《01_周报三段式精炼改写规范.md》并点击「保存」，去对话底栏「技能与工具」查看。",
                ".md 内容自动解析填入名称与技能规范正文，保存后在个人对话「技能与工具」菜单中立即可勾选使用。",
            ),
            (
                "技能在线添加 Python 脚本与「在沙箱中试运行」",
                "在技能编辑页点击「+ 添加 Python 脚本」，使用默认代码或粘贴《04》清单脚本，点击「在沙箱中试运行」。",
                "隔离沙箱即时执行脚本并在下方返回标准输出与耗时，输出内容已做路径脱敏（不暴露 /home/dsh/... 等底层路径）。",
            ),
            (
                "上传复合脚本技能包 .zip 并在对话核对预算表",
                "新建技能拖入《02_预算核查复合脚本技能包_budget-table-checker.zip》保存；新开对话点亮该技能并上传《03_待核查部门预算样表.xlsx》要求核对超支项并生成通报。",
                ".zip 复合包一键上传成功；对话中自动执行包内 check_table.py 精准算出超预算科目（YS-02 超 6400 元、YS-04 超 8000 元）并输出 Word 通报。",
            ),
            (
                "接入远程连接器「测试连接」与密钥掩码",
                "在「我的工坊 → + 接入连接器」填入 http://platform:8000/mcp-toolkit ，点「+ Authorization」填入测试密钥，先点「测试连接」，再点「保存」后重新打开该连接器查看。",
                "点击「测试连接」即时返回真实探活与鉴权状态提示；保存后重新打开编辑页时密钥框为空且显示「已设置，留空则不修改」，零明文回显。",
            ),
            (
                "选择组织可见范围提交「申请上架」",
                "打开刚保存的自建数字员工或技能，点击右上角「申请上架」，查看可见范围选项并勾选本部门提交申请。",
                "上架弹窗强制要求选择拟共享的组织范围（默认本部门，不会默认全员公开），提交后显示待管理员审核状态。",
            ),
        ],
    },
    {
        "sheet": "第5章_运营管理后台",
        "chapter_label": "第 5 章",
        "module_title": "运营管理后台测试",
        "tester": "沈正华",
        "account": "shenzhenghua（沈正华 · 已开通管理员） / 越权小号：waibuce（张外 · 星河供电公司）",
        "data_dir": "第5章_运营管理后台_测试数据/",
        "items": [
            (
                "左下角直达管理后台与「运营概览」核对",
                "沈正华使用已开通平台管理员权限的账号 shenzhenghua / Cqep.1234 登录，点击左下角姓名旁「管理后台」按钮；查看运营概览指标并点开右上角绿灯「系统服务正常」状态胶囊。",
                "一键进入运营管理台；活跃人数、热门数字员工排行与全中文管理动态清晰准确；顶栏状态胶囊展开各核心服务健康绿灯。",
            ),
            (
                "四级组织树、实例监控、「停用账号 / 恢复启用」与防自删保护",
                "进入「组织与成员」，点左侧四级组织树与「已停用」筛选胶囊查看成员及实例 CPU/内存；对闲置账号 chenyu（勿停用第 1~4 章在测账号）测试「停用账号」验证熔断后点「恢复启用」还原；尝试取消 shenzhenghua 自身管理员权限；查看资源配额页签。",
                "左右联动秒级响应，停用账号即时阻断会话与重登；取消当前登录管理员自身权限时被拦截保护；空闲回收时长具备 ≥60s 下限保护。",
            ),
            (
                "可视化新建官方能力、服务路由抽屉与组织树授权",
                "进入「应用与能力中心」，查看「业务应用后端服务路由配置」抽屉；点「+ 新建数字员工 / + 新建技能」（可传 03 号 .zip）发布能力并点「授权范围」勾选部门。",
                "无需命令行即可在网页新建官方数字员工与复合技能，服务路由与 ISC 组织树可见范围授权清晰可控。",
            ),
            (
                "员工上架单「详情」审阅审批与自建巡检封禁",
                "切到「审核与合规巡检」，点击上架单或自建条目的「详情」按钮逐字审阅提示词、SKILL.md、脚本列表与脱敏连接器配置，随后执行「批准/退回」与「封禁/解封」。",
                "「详情」抽屉完整展示待审内容且连接器密钥完全掩码脱敏；审批流转与封禁熔断即时生效。",
            ),
            (
                "全栈业务能力包 (.tgz) 一键上线、「运行日志」抽屉与下架回收",
                "在「业务应用」点「上传能力包 (.tgz)」上传《02_设备借用全栈能力包_dsh-web-equip-ledger-1.0.0.tgz》并授权「信息通信分公司」；点击「运行日志」按钮查看容器状态与日志；回工作台左侧点「设备借用」登记并归还记录；最后回后台点击「下架」（必做）。",
                "上传后自动拉起非特权容器（512MB上限），「运行日志」抽屉实时展示 /healthz 耗时与脱敏输出；工作台「设备借用」读写正常；点「下架」后菜单与后端容器自动清理。",
            ),
            (
                "公共标准模板上传与 OnlyOffice 在线修订",
                "进入「知识与模板治理」，上传《01_跨部门工作联系单标准模板.docx》，点击「在线编辑」调起 OnlyOffice 修改文字关闭保存，并查看团队知识库容量表。",
                "新模板上传后全员模板中心可见，后台可直接用 OnlyOffice 在线修订母版原件自动存盘，各部门团队知识库统计清晰。",
            ),
            (
                "大模型网关候选池、在线拨测与主备热切换",
                "进入「模型、联网与审计 → 大模型网关」，点「一键在线拨测」，点开「+ 新增候选模型」核对密钥框掩码，查看主备配置与「一键主备热切换」。",
                "在线拨测实时返回模型响应耗时与可用状态，新增模型密钥不回显明文，主备无感热切换交互清晰。",
            ),
            (
                "联网访问控制双模 0 秒切换、「最近受控联网拦截记录」与连通测试",
                "切到「联网访问控制」，输入 https://www.baidu.com 点「测试连通性」；切「严格白名单模式」测试未加白网址拦截，查看下方「最近受控联网拦截记录」及一键预填加白功能，测完切回「默认放行模式」（必做）。",
                "默认放行下百度连通绿灯通过；切严格白名单 0 秒免重启拦截未登记域名并自动汇总在「最近受控联网拦截记录」面板；切回默认放行立即恢复。",
            ),
            (
                "安全审计回放全中文筛选与红框截图核验",
                "切到「安全审计回放」，按中文事件类型（发起对话提问、访问目标网页、受控联网拦截、账号启停变更）筛选记录，点击「回放」查看详情抽屉。",
                "事件名称全部为清晰中文语义；回放抽屉完整呈现提问、思考、工具调用与网页操作红框截图，无凭据明文泄露。",
            ),
            (
                "普通/外单位小号 waibuce 越权拦截验证",
                "换登专用外单位普通小号 waibuce / Cqep.1234（张外 · 星河供电公司），观察左下角并直接在浏览器访问 https://dsh.500234.cn/services/platform/ops 。",
                "左下角无管理后台按钮；直接访问 /services/platform/ops 返回 403 权限拦截提示；左侧主导航不显示未授权的「督办」应用。",
            ),
        ],
    },
]


def _style_thin_border(color: str = "C5D8D3") -> Border:
    s = Side(style="thin", color=color)
    return Border(left=s, right=s, top=s, bottom=s)


def _estimate_row_height(texts: list[tuple[str, int]], min_h: float = 28.0) -> float:
    max_lines = 1
    for txt, col_w in texts:
        s = str(txt or "")
        lines = 0
        for para in s.split("\n"):
            # 中文字符约占 1.8 个英文字符宽度
            visual_len = sum(1.85 if ord(ch) > 127 else 1.0 for ch in para)
            lines += max(1, math.ceil(visual_len / max(col_w - 3, 8)))
        if lines > max_lines:
            max_lines = lines
    return max(min_h, min(135.0, max_lines * 16.5 + 10.0))


def _make_trial_feedback_workbook_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws0 = wb.active
    ws0.title = "00_测试分工与汇总看板"

    border = _style_thin_border()
    f_banner = PatternFill("solid", fgColor="006B5B")
    f_sub = PatternFill("solid", fgColor="EEF6F4")
    f_head = PatternFill("solid", fgColor="DDF0EC")
    f_zebra = PatternFill("solid", fgColor="F8FBFA")
    f_edit = PatternFill("solid", fgColor="FFFDF6")
    f_total = PatternFill("solid", fgColor="E4F2EE")

    font_banner = Font(name="PingFang SC", size=14, bold=True, color="FFFFFF")
    font_sub = Font(name="PingFang SC", size=10, color="1D3330")
    font_head = Font(name="PingFang SC", size=10.5, bold=True, color="102420")
    font_cell = Font(name="PingFang SC", size=10, color="182220")
    font_bold = Font(name="PingFang SC", size=10, bold=True, color="102420")

    # ---- Sheet 0: 汇总看板 ----
    ws0.merge_cells("A1:J1")
    ws0["A1"] = "信通千问（DSH 平台）分章功能测试分工与结果汇总看板"
    ws0["A1"].fill = f_banner
    ws0["A1"].font = font_banner
    ws0["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws0.row_dimensions[1].height = 34

    ws0.merge_cells("A2:J2")
    ws0["A2"] = (
        "登录地址：https://dsh.500234.cn  ｜  统一测试密码：Cqep.1234  ｜  "
        "使用方法：5 位测试负责同事（李由、程晓、李德辉、王昭辉、沈正华）各负责 1 章，在下方第 1~5 章工作表逐项勾选结果与打分，本看板自动实时汇总各项统计指标。"
    )
    ws0["A2"].fill = f_sub
    ws0["A2"].font = font_sub
    ws0["A2"].alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws0.row_dimensions[2].height = 26

    dash_headers = [
        "章节",
        "测试功能模块",
        "专属测试账号（密码 Cqep.1234）",
        "测试负责人",
        "总测试点",
        "已测项数",
        "顺畅通过数",
        "存在问题数",
        "通过率",
        "平均体验分(满分5)",
    ]
    ws0.row_dimensions[4].height = 28
    for col_i, h_text in enumerate(dash_headers, start=1):
        c = ws0.cell(4, col_i, h_text)
        c.fill = f_head
        c.font = font_head
        c.border = border
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    score_num_exprs = []
    score_den_exprs = []
    for idx, ch in enumerate(TRIAL_CHAPTER_SPECS):
        r = 5 + idx
        sh = ch["sheet"]
        r_end = 3 + len(ch["items"])
        ws0.row_dimensions[r].height = 26

        num_expr = (
            f"COUNTIF('{sh}'!F4:F{r_end},\"5-*\")*5+"
            f"COUNTIF('{sh}'!F4:F{r_end},\"4-*\")*4+"
            f"COUNTIF('{sh}'!F4:F{r_end},\"3-*\")*3+"
            f"COUNTIF('{sh}'!F4:F{r_end},\"2-*\")*2+"
            f"COUNTIF('{sh}'!F4:F{r_end},\"1-*\")*1"
        )
        den_expr = f"COUNTA('{sh}'!F4:F{r_end})"
        score_num_exprs.append(f"({num_expr})")
        score_den_exprs.append(den_expr)

        vals = [
            ch["chapter_label"],
            ch["module_title"],
            ch["account"],
            ch["tester"],
            f"=COUNTA('{sh}'!A4:A{r_end})",
            f"=COUNTIF('{sh}'!E4:E{r_end},\"<>未测\")-COUNTBLANK('{sh}'!E4:E{r_end})",
            f"=COUNTIF('{sh}'!E4:E{r_end},\"顺畅通过\")",
            f"=COUNTIF('{sh}'!E4:E{r_end},\"存在问题\")",
            f"=IF(E{r}=0,\"0%\",TEXT(G{r}/E{r},\"0%\"))",
            f"=IF({den_expr}=0,\"待打分\",ROUND(({num_expr})/{den_expr},2))",
        ]
        for col_i, val in enumerate(vals, start=1):
            c = ws0.cell(r, col_i, val)
            c.font = font_cell
            c.border = border
            c.fill = f_edit if col_i == 4 else (f_zebra if idx % 2 == 1 else PatternFill(fill_type=None))
            c.alignment = Alignment(
                horizontal="left" if col_i in (2, 3) else "center",
                vertical="center",
                wrap_text=True,
            )

    r_tot = 5 + len(TRIAL_CHAPTER_SPECS)
    ws0.row_dimensions[r_tot].height = 28
    all_num = "+".join(score_num_exprs)
    all_den = "+".join(score_den_exprs)
    tot_vals = [
        "全平台合计",
        "5 大功能模块全覆盖汇总",
        "—",
        "—",
        f"=SUM(E5:E{r_tot - 1})",
        f"=SUM(F5:F{r_tot - 1})",
        f"=SUM(G5:G{r_tot - 1})",
        f"=SUM(H5:H{r_tot - 1})",
        f"=IF(E{r_tot}=0,\"0%\",TEXT(G{r_tot}/E{r_tot},\"0%\"))",
        f"=IF(({all_den})=0,\"待打分\",ROUND(({all_num})/({all_den}),2))",
    ]
    for col_i, val in enumerate(tot_vals, start=1):
        c = ws0.cell(r_tot, col_i, val)
        c.fill = f_total
        c.font = font_bold
        c.border = border
        c.alignment = Alignment(horizontal="center", vertical="center")

    # 整体意见反馈区
    r_fb_head = r_tot + 2
    ws0.merge_cells(f"A{r_fb_head}:J{r_fb_head}")
    ws0[f"A{r_fb_head}"] = "整体测试综合评价与优先优化建议栏（可汇总填写）"
    ws0[f"A{r_fb_head}"].fill = f_head
    ws0[f"A{r_fb_head}"].font = font_head
    ws0[f"A{r_fb_head}"].alignment = Alignment(horizontal="left", vertical="center")
    ws0.row_dimensions[r_fb_head].height = 26

    fb_prompts = [
        ("1. 本次测试觉得最实用、最顺手的功能亮点", "（例如：哪个数字员工出稿效果最好、OnlyOffice在线改文档、网页红框实况、一句话建员工等）"),
        ("2. 测试中遇到的功能异常、报错或明显卡顿位置", "（请注明在哪个章节、点的哪个按钮或上传哪个文件时出现什么现象）"),
        ("3. 界面布局、按钮命名或操作动线的改进建议", "（哪些地方第一次看容易找不到入口、提示语不够直白或步骤偏繁琐，希望怎么调整）"),
        ("4. 结合部门日常实际业务，希望优先新增的办公技能或业务场景", "（例如：特定台账核对脚本、某类专业报告母版、需要对接的内网业务系统等）"),
    ]
    for k, (q_label, q_hint) in enumerate(fb_prompts):
        rk = r_fb_head + 1 + k
        ws0.row_dimensions[rk].height = 38
        ws0.merge_cells(f"A{rk}:C{rk}")
        ws0.merge_cells(f"D{rk}:J{rk}")
        for ci in range(1, 11):
            ws0.cell(rk, ci).border = border
        ws0.cell(rk, 1, q_label).font = font_bold
        ws0.cell(rk, 1).fill = f_zebra
        ws0.cell(rk, 1).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        ws0.cell(rk, 4, q_hint).font = Font(name="PingFang SC", size=9.5, color="5A6B68")
        ws0.cell(rk, 4).fill = f_edit
        ws0.cell(rk, 4).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

    ws0.freeze_panes = "A5"
    for col_i, w in enumerate([12, 28, 28, 18, 12, 12, 13, 13, 12, 18], start=1):
        ws0.column_dimensions[get_column_letter(col_i)].width = w

    # ---- Sheets 1~5: 各章细分测试走查表 ----
    col_widths = [7, 24, 46, 40, 16, 18, 32, 34]
    col_headers = [
        "序号",
        "测试点",
        "操作步骤与所用测试文件",
        "预期结果",
        "是否正常通过",
        "体验打分",
        "发现的问题/Bug 或不顺手处",
        "优化建议（希望怎么改更顺手）",
    ]

    for ch in TRIAL_CHAPTER_SPECS:
        ws = wb.create_sheet(title=ch["sheet"])
        ws.merge_cells("A1:H1")
        ws["A1"] = f"{ch['chapter_label']}：{ch['module_title']}（测试负责人：{ch['tester']} · 账号：{ch['account']} · 密码：Cqep.1234）"
        ws["A1"].fill = f_banner
        ws["A1"].font = font_banner
        ws["A1"].alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[1].height = 32

        ws.merge_cells("A2:H2")
        ws["A2"] = (
            f"测试负责人：{ch['tester']}    测试日期：2026-__-__    配套测试数据文件夹：{ch['data_dir']}    "
            "【填表提示】请在 E 列、F 列点击下拉箭头选择是否通过与评分，在 G、H 列填写具体问题和改进建议。"
        )
        ws["A2"].fill = f_sub
        ws["A2"].font = font_sub
        ws["A2"].alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        ws.row_dimensions[2].height = 25

        ws.row_dimensions[3].height = 28
        for ci, h_txt in enumerate(col_headers, start=1):
            c = ws.cell(3, ci, h_txt)
            c.fill = f_head
            c.font = font_head
            c.border = border
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        items = ch["items"]
        r_start = 4
        r_end = r_start + len(items) - 1

        for idx, (pt_title, step_txt, exp_txt) in enumerate(items, start=1):
            r = r_start + idx - 1
            row_vals = [f"{idx:02d}", pt_title, step_txt, exp_txt, "未测", "", "", ""]
            ws.row_dimensions[r].height = _estimate_row_height(
                [(pt_title, col_widths[1]), (step_txt, col_widths[2]), (exp_txt, col_widths[3])]
            )
            for ci, val in enumerate(row_vals, start=1):
                c = ws.cell(r, ci, val)
                c.font = font_bold if ci == 2 else font_cell
                c.border = border
                if ci >= 5:
                    c.fill = f_edit
                elif idx % 2 == 0:
                    c.fill = f_zebra
                c.alignment = Alignment(
                    horizontal="center" if ci in (1, 5, 6) else "left",
                    vertical="center",
                    wrap_text=True,
                )

        # 下拉数据验证
        dv_pass = DataValidation(type="list", formula1='"顺畅通过,体验一般,存在问题,未测"', allow_blank=True)
        dv_pass.promptTitle = "选择测试结果"
        dv_pass.prompt = "请点击右侧下拉箭头选择测试结果"
        ws.add_data_validation(dv_pass)
        dv_pass.add(f"E{r_start}:E{r_end}")

        dv_score = DataValidation(type="list", formula1='"5-非常顺畅,4-较好,3-一般,2-较差,1-阻塞"', allow_blank=True)
        dv_score.promptTitle = "选择顺滑度评分"
        dv_score.prompt = "5分为最顺畅好用，1分为存在阻塞问题"
        ws.add_data_validation(dv_score)
        dv_score.add(f"F{r_start}:F{r_end}")

        # 底部章节汇总公式行（先赋值设样式再合并单元格，避免 openpyxl MergedCell 只读报错）
        r_sum = r_end + 1
        ws.row_dimensions[r_sum].height = 28
        score_num = (
            f"COUNTIF(F{r_start}:F{r_end},\"5-*\")*5+"
            f"COUNTIF(F{r_start}:F{r_end},\"4-*\")*4+"
            f"COUNTIF(F{r_start}:F{r_end},\"3-*\")*3+"
            f"COUNTIF(F{r_start}:F{r_end},\"2-*\")*2+"
            f"COUNTIF(F{r_start}:F{r_end},\"1-*\")*1"
        )
        sum_cells = {
            1: "本章测试统计汇总",
            3: f"=\"总测试点：\"&COUNTA(A{r_start}:A{r_end})&\" 项 ｜ 已测：\"&(COUNTIF(E{r_start}:E{r_end},\"<>未测\")-COUNTBLANK(E{r_start}:E{r_end}))&\" 项\"",
            4: f"=\"顺畅通过：\"&COUNTIF(E{r_start}:E{r_end},\"顺畅通过\")&\" 项 ｜ 存在问题：\"&COUNTIF(E{r_start}:E{r_end},\"存在问题\")&\" 项\"",
            5: f"=IF(COUNTA(A{r_start}:A{r_end})=0,\"0%\",\"通过率 \"&TEXT(COUNTIF(E{r_start}:E{r_end},\"顺畅通过\")/COUNTA(A{r_start}:A{r_end}),\"0%\"))",
            6: f"=IF(COUNTA(F{r_start}:F{r_end})=0,\"均分：待打分\",\"均分：\"&ROUND(({score_num})/COUNTA(F{r_start}:F{r_end}),2))",
            7: "感谢您的细致测试！",
            8: "结果自动汇总至《00_测试分工与汇总看板》",
        }
        for ci in range(1, 9):
            c = ws.cell(r_sum, ci)
            if ci in sum_cells:
                c.value = sum_cells[ci]
            c.fill = f_total
            c.font = font_bold
            c.border = border
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.merge_cells(f"A{r_sum}:B{r_sum}")

        ws.freeze_panes = "A4"
        for ci, w in enumerate(col_widths, start=1):
            ws.column_dimensions[get_column_letter(ci)].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ==============================================================================
# 5. 预填《01_扩展能力与业务场景准入安全评审表.xlsx》（打入脚手架包供开发自检与管理员签字）
# ==============================================================================


def _make_admission_review_workbook_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws_info = wb.active
    ws_info.title = "00_准入申请单与审查签字"
    ws_chk = wb.create_sheet(title="01_安全红线与技术准入评审")

    border = _style_thin_border()
    f_banner = PatternFill("solid", fgColor="006B5B")
    f_head = PatternFill("solid", fgColor="DDF0EC")
    f_zebra = PatternFill("solid", fgColor="F8FBFA")
    f_edit = PatternFill("solid", fgColor="FFFDF6")
    f_warn = PatternFill("solid", fgColor="FDF3F1")
    f_total = PatternFill("solid", fgColor="E4F2EE")

    font_banner = Font(name="PingFang SC", size=13.5, bold=True, color="FFFFFF")
    font_head = Font(name="PingFang SC", size=10.5, bold=True, color="102420")
    font_cell = Font(name="PingFang SC", size=10, color="182220")
    font_bold = Font(name="PingFang SC", size=10, bold=True, color="102420")
    font_red = Font(name="PingFang SC", size=10, bold=True, color="B42318")

    # ---- Sheet 1: 18 项安全红线与技术准入评审表 ----
    review_items = [
        ("红线 01 [一票否决]", "底座仓零业务代码污染", "业务代码、私有表、提示词与测试 100% 独立维护于场景仓或扩展包内，未修改底座源码或篡改 node_modules。"),
        ("红线 02 [一票否决]", "容器网络隔离与受控出站", "未私设隧道绕过 iptables 默认拒绝策略；网页与外部请求统一走 egress-proxy:3128，不访问云元数据与敏感管理网段。"),
        ("红线 03 [一票否决]", "浏览器同源鉴权与非浏览器写拦截", "管理接口与业务后端全部 POST/PUT/PATCH/DELETE 写接口校验浏览器会话（source=browser），容器令牌写请求 100% 返回 403。"),
        ("红线 04 [一票否决]", "ISC 四级组织树可见性硬隔离", "菜单与后端 API 均校验组织子树授权；业务应用默认无人可见，未授权外单位账号（如 waibuce，张外 · 星河供电公司）访问界面或直调 API 返回 403。"),
        ("红线 05 [一票否决]", "X-DSH-* 可信身份头防伪造", "仅采信平台同源网关剥离重注后的 X-DSH-User / X-DSH-Is-Admin / X-DSH-Source，不采信前端传入的 username/user_id。"),
        ("红线 06 [一票否决]", "密钥单向掩码与服务令牌最小只读权限", "连接器请求头、凭据与密钥单向存储不回显明文；DSH_SERVICE_TOKEN 仅用于只读查询 GET /api/idp/directory。"),
        ("红线 07 [一票否决]", "防压缩包路径穿越、越权挂载与路径泄露", ".zip/.tgz 无 ../ 穿越、无符号链接、不占保留服务名；托管容器无 privileged 与 docker.sock；界面与回复零裸露 /home/dsh/... 路径。"),
        ("红线 08 [一票否决]", "Fail-Loud 禁静默造假数据兜底", "外部接口或模型异常时直报清晰中文原因并支持重试，绝不吞掉异常后用硬编码假数据伪装成功。"),
        ("红线 09 [一票否决]", "青衡设计系统与员工端零开发黑话", "前端插件通过 node tools/ui-lint.mjs 扫描 0 违规（零 Emoji、零套娃边框、零 MCP/Playwright/System Prompt/slug/幂等 黑话）。"),
        ("红线 10 [一票否决]", "必配 /healthz 健康探针与运行日志", "独立 MCP 与业务应用后端提供免鉴权 GET /healthz 返回 200 {\"ok\": true}，关键日志输出至 stdout/stderr 供后台巡检。"),
        ("技术契约 11", "复合 Skill 包结构与动态脚本定位", "根目录包含合法 SKILL.md，包体积 ≤8MB，脚本通过动态查找或相对技能目录调用，不硬编码个人临时路径。"),
        ("技术契约 12", "受控网页操作合规调用", "网页自动化走本地 8931/mcp 或 9222/CDP 受控环境，不向用户索要统一认证明文密码，保留逐帧红框审计画面。"),
        ("技术契约 13", "MCP JSON-RPC 2.0 协议完备性", "完整实现 initialize、notifications/initialized、tools/list、tools/call 四方法及入参 Schema 校验，后台测试连接通过。"),
        ("技术契约 14", "全栈一体包 vs Compose 选型合规", "单服务中小应用优先打包为 ≤50MB 全栈 .tgz（数据落盘 /data 持久卷）；多容器重型系统使用独立 compose.yml 叠加。"),
        ("技术契约 15", "制品版本号规范（防源冲突）", "升级发布已递增 package.json 语义化版本号（如 1.0.0 → 1.0.1），避免内网制品源 Verdaccio 409 版本冲突。"),
        ("上线准备 16", "封闭内网白名单域名梳理与拨测", "已列出全部需访问的内外网域名/IP:端口，在「严格白名单模式」下经管理台「测试连通性」验证通过。"),
        ("上线准备 17", "试点部门最小灰度授权计划", "首次上线已明确试点班组或单一部门 ISC 组织节点，避免未经灰度直接向全公司全员默认推送。"),
        ("上线准备 18", "一键下架与异常回滚验证", "已在测试环境验证点击「下架」或「封禁」可即时清理容器路由、阻断异常访问且不影响底座其他服务。"),
    ]

    ws_chk.merge_cells("A1:H1")
    ws_chk["A1"] = "信通千问（DSH 平台）扩展能力与业务场景准入安全合规评审明细表"
    ws_chk["A1"].fill = f_banner
    ws_chk["A1"].font = font_banner
    ws_chk["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws_chk.row_dimensions[1].height = 32

    chk_headers = [
        "序号",
        "评审类别",
        "审查项名称",
        "强制技术标准与核验方法",
        "开发方自检结论",
        "自检核验说明 / 证据",
        "管理员复核结论",
        "安全审查与整改意见",
    ]
    ws_chk.row_dimensions[2].height = 28
    for ci, h_txt in enumerate(chk_headers, start=1):
        c = ws_chk.cell(2, ci, h_txt)
        c.fill = f_head
        c.font = font_head
        c.border = border
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    r0 = 3
    r1 = r0 + len(review_items) - 1
    chk_widths = [7, 18, 26, 48, 16, 28, 18, 28]
    for idx, (cat, name, desc) in enumerate(review_items, start=1):
        r = r0 + idx - 1
        is_redline = "一票否决" in cat
        ws_chk.row_dimensions[r].height = _estimate_row_height([(name, chk_widths[2]), (desc, chk_widths[3])], min_h=30.0)
        vals = [f"{idx:02d}", cat, name, desc, "待自检", "", "待复核", ""]
        for ci, val in enumerate(vals, start=1):
            c = ws_chk.cell(r, ci, val)
            c.border = border
            c.font = font_red if (ci == 2 and is_redline) else (font_bold if ci == 3 else font_cell)
            if ci >= 5:
                c.fill = f_edit
            elif is_redline:
                c.fill = f_warn
            elif idx % 2 == 0:
                c.fill = f_zebra
            c.alignment = Alignment(
                horizontal="center" if ci in (1, 2, 5, 7) else "left",
                vertical="center",
                wrap_text=True,
            )

    dv_dev = DataValidation(type="list", formula1='"已符合,不涉及,待整改,待自检"', allow_blank=True)
    ws_chk.add_data_validation(dv_dev)
    dv_dev.add(f"E{r0}:E{r1}")

    dv_adm = DataValidation(type="list", formula1='"审查通过,不涉及,一票否决退回,需整改,待复核"', allow_blank=True)
    ws_chk.add_data_validation(dv_adm)
    dv_adm.add(f"G{r0}:G{r1}")

    r_sum = r1 + 1
    ws_chk.row_dimensions[r_sum].height = 28
    sum_map = {
        1: "准入合规审查自动统计",
        4: f"=\"总审查项：\"&COUNTA(A{r0}:A{r1})&\" 项（其中十条强制红线 10 项）\"",
        5: f"=\"自检已符合/不涉及：\"&(COUNTIF(E{r0}:E{r1},\"已符合\")+COUNTIF(E{r0}:E{r1},\"不涉及\"))&\"/\"&COUNTA(A{r0}:A{r1})",
        6: f"=IF(COUNTIF(E{r0}:E{r1},\"待整改\")>0,\"存在待整改项，请完善后再报审\",\"自检状态正常\")",
        7: f"=\"复核通过/不涉及：\"&(COUNTIF(G{r0}:G{r1},\"审查通过\")+COUNTIF(G{r0}:G{r1},\"不涉及\"))&\"/\"&COUNTA(A{r0}:A{r1})",
        8: f"=IF(COUNTIF(G{r0}:G{r1},\"一票否决退回\")>0,\"【不予准入】触发安全红线一票否决\",IF((COUNTIF(G{r0}:G{r1},\"审查通过\")+COUNTIF(G{r0}:G{r1},\"不涉及\"))=COUNTA(A{r0}:A{r1}),\"【准予上线】全部审查项合格\",\"待完成全部复核\"))",
    }
    for ci in range(1, 9):
        c = ws_chk.cell(r_sum, ci)
        if ci in sum_map:
            c.value = sum_map[ci]
        c.fill = f_total
        c.font = font_bold
        c.border = border
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws_chk.merge_cells(f"A{r_sum}:C{r_sum}")

    ws_chk.freeze_panes = "A3"
    for ci, w in enumerate(chk_widths, start=1):
        ws_chk.column_dimensions[get_column_letter(ci)].width = w

    # ---- Sheet 0: 准入申请基本信息与审批签字单 ----
    ws_info.merge_cells("A1:D1")
    ws_info["A1"] = "信通千问（DSH 平台）扩展能力与业务场景准入申请审批单"
    ws_info["A1"].fill = f_banner
    ws_info["A1"].font = font_banner
    ws_info["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws_info.row_dimensions[1].height = 34

    ws_info.merge_cells("A2:D2")
    ws_info["A2"] = (
        "场景接入测试与准入准备负责人：黄正杰 (huangzhengjie)、何闯 (hechuang)（密码 Cqep.1234，均已开通 /ops 平台管理员权限）  ｜  "
        "跨单位 403 隔离验证对照小号：waibuce（张外 · 星河供电公司，密码 Cqep.1234）"
    )
    ws_info["A2"].fill = f_total
    ws_info["A2"].font = font_bold
    ws_info["A2"].alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws_info.row_dimensions[2].height = 26

    form_rows = [
        ("扩展能力 / 业务场景名称", "", "版本号（如 1.0.0）", "1.0.0"),
        ("申请部门 / 承建团队", "", "技术负责人及联系电话", ""),
        ("扩展能力分级（下拉选择）", "L2-提示词与复合脚本技能(Skill)", "交付物形态（下拉选择）", "复合技能压缩包(.zip)"),
        ("拟灰度试点组织范围（ISC部门/班组）", "", "正式推广目标组织范围", ""),
        ("涉及外部联网或内网服务地址", "无（或填写具体域名/IP:端口）", "后端 /healthz 探针地址", "不涉及（L4/L5必填）"),
        (
            "开发团队自检达标统计（自动引用）",
            f"='01_安全红线与技术准入评审'!E{r_sum}",
            "平台管理员复核统计（自动引用）",
            f"='01_安全红线与技术准入评审'!G{r_sum}",
        ),
        (
            "综合准入判定状态（自动计算）",
            f"='01_安全红线与技术准入评审'!H{r_sum}",
            "最终审批结论（管理员下拉选择）",
            "待审批",
        ),
        ("开发负责人承诺签字与日期", "本人确认已完成《01_安全红线与技术准入评审》全部自检且真实有效。\n签字：__________   日期：2026-__-__", "平台管理员审查签字与日期", "已核验包结构、安全边界与灰度组织范围。\n签字：__________   日期：2026-__-__"),
    ]

    for i, (k1, v1, k2, v2) in enumerate(form_rows, start=3):
        ws_info.row_dimensions[i].height = 46 if i == 10 else 30
        cells = [(1, k1, True), (2, v1, False), (3, k2, True), (4, v2, False)]
        for ci, val, is_label in cells:
            c = ws_info.cell(i, ci, val)
            c.border = border
            c.font = font_bold if is_label else font_cell
            c.fill = f_head if is_label else (f_total if i in (8, 9) and ci == 2 else f_edit)
            c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

    dv_lvl = DataValidation(
        type="list",
        formula1='"L1-知识库与标准母版,L2-提示词与复合脚本技能(Skill),L3-受控网页自动化(Playwright),L4-远程工具连接器(MCP),L5-独立全栈业务系统(App)"',
        allow_blank=True,
    )
    ws_info.add_data_validation(dv_lvl)
    dv_lvl.add("B5")

    dv_pkg = DataValidation(
        type="list",
        formula1='"标准Office/云文档母版,纯规则文件(.md),复合技能压缩包(.zip),远程连接器地址/制品包(.tgz),全栈业务一体包(.tgz),多容器编排叠加(compose.yml+.tgz)"',
        allow_blank=True,
    )
    ws_info.add_data_validation(dv_pkg)
    dv_pkg.add("D5")

    dv_final = DataValidation(
        type="list",
        formula1='"准予灰度上线,准予正式发布,退回整改后复审,一票否决不予准入,待审批"',
        allow_blank=True,
    )
    ws_info.add_data_validation(dv_final)
    dv_final.add("D9")

    for ci, w in enumerate([28, 36, 28, 36], start=1):
        ws_info.column_dimensions[get_column_letter(ci)].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ==============================================================================
# 6. 打包《信通千问平台试用资料包.zip》与《信通千问底座扩展开发手册与脚手架包.zip》
# ==============================================================================


def build_platform_trial_zip(shared_artifacts: dict):
    if TRIAL_ZIP.exists():
        TRIAL_ZIP.unlink()

    # 第 1 章测试数据
    ch1_draft = (
        "【使用方法：把下面这段会议草稿要点发给「公文拟稿专员」，要求按正式通知公文格式整理并生成 Word 文档】\n\n"
        "下周开始气温明显下降，公司决定在 12 月 1 日至 12 月 15 日开展冬季办公楼和核心机房用电、消防安全专项检查。"
        "要求各部门先自查办公区是否存在违规使用大功率取暖器、插线板老化串联情况；通信建设运维中心重点排查各机房 UPS 电源和精密空调运行状态；"
        "安全监察部将于下周五带队现场抽查，发现隐患须在 12 月 18 日前完成闭环整改。联系人：李由，内线电话：8023。\n"
    )
    ch1_prompts = (
        "====================================================================\n"
        "第 1 章：对话工作台与岗位数字员工测试（测试负责人：李由 · 账号 liyou / Cqep.1234）复制语句清单\n"
        "====================================================================\n\n"
        "1.【日常问答测试】\n"
        "请简要列出冬季核心机房消防与用电巡检的三项关键检查点。\n\n"
        "2.【公文拟稿专员 · 配合 01_冬季安全检查通知草稿要点.txt】\n"
        "请把这段会议要点按国家标准公文格式整理成一份正式检查通知，并直接生成 .docx 文档。\n\n"
        "3.【数据分析与图表专家 · 配合上传 02_各部门办公耗材与差旅月度明细表.xlsx】\n"
        "请汇总这张费用明细表里每个部门 10-11 月的总开支，找出差旅住宿费最高的两个部门，并画一张中文对比柱状图。\n\n"
        "4.【制度与合同审校顾问 · 配合上传 03_机房维保采购合同草稿.docx】\n"
        "请帮我审查这份机房维保采购合同草稿，挑出付款比例、故障响应时间和违约责任里的风险条款，核对人民币大写金额，并给出修改建议表格。\n\n"
        "5.【汇报 PPT 专家 · 直接生成 .pptx 演示课件】\n"
        "请制作一份《2026年四季度部门安全生产与重点项目推进情况汇报》6 页 PPT 课件，包含阶段成果、存在不足和下步计划，输出 .pptx 文件。\n"
    )
    ch1_contract = _make_docx_bytes(
        "机房空调与电源设备年度维保服务合同（待审校测试草稿）",
        [
            "甲方：××信息通信分公司      乙方：××设备维保服务有限公司",
            "第一条 服务范围：乙方负责甲方本部核心机房 4 台精密空调及 2 套 UPS 电源的日常巡检维护与故障抢修。",
            "第二条 合同总价与付款方式：合同含税总价人民币 186000 元（大写：壹拾捌万陆仟元整）。合同签订后 3 个工作日内甲方向乙方一次性支付 100% 全款。（预设风险点 1：未留分期验收款与质保尾款）",
            "第三条 故障响应时限：核心机房设备发生紧急停机告警时，乙方应在接到通知后 72 小时内派员到场处理。（预设风险点 2：核心机房应急响应时限过长）",
            "第四条 违约责任：甲方逾期付款每日按合同总额 5% 支付违约金；乙方未能按期修复设备故障的不承担赔偿责任。（预设风险点 3：双方违约责任严重不对等）",
        ],
    )

    # 第 2 章测试数据
    ch2_prompts = (
        "====================================================================\n"
        "第 2 章：网页自动操作与个人设置测试（测试负责人：程晓 · 账号 chengxiao / Cqep.1234，信息通信分公司数字平台架构中心）操作清单\n"
        "====================================================================\n\n"
        "1.【网页自动操作 · 百度搜索并核对右侧红框实况画面】\n"
        "打开百度帮我搜索“国家电网 迎峰度冬 保供电”，把搜索结果前三条的核心内容总结给我。\n\n"
        "2.【内网门户采编专员 · 网页政策动态检索与简报整理】\n"
        "请打开百度查询近期“电力安全生产 迎峰度冬”相关动态，提炼三条重点信息整理成一份值班简报。\n\n"
        "3.【左下角个人设置核对步骤】\n"
        "（1）点击左下角「程晓」打开设置 →「账户」：核对姓名（程晓）、工号、部门（信息通信分公司 / 数字平台架构中心），点「重启工作台」查看二次确认框后点取消；\n"
        "（2）切换到「自动登录凭据」：输入 Cqep.1234 点击「保存」，刷新网页后再次打开核对密码框为空不回显明文，随后测试「更新」与「清除」；\n"
        "（3）切换到「偏好设置」：切换浅色/深色外观主题体验界面变化。\n"
    )

    # 第 3 章测试数据
    ch3_safety_doc = _make_docx_bytes(
        "部门冬季安全用电与机房巡检日常规定（OnlyOffice在线编辑测试稿）",
        [
            "一、下班离开工位前，须关闭显示器、打印机及饮水机电源，严禁私拉乱接插线板或使用大功率取暖电器。",
            "二、值班人员每日上下午各巡检一次机房温湿度与 UPS 负载状态，发现异常立即登记上报。",
            "三、测试操作提示：在网页 OnlyOffice 编辑器中直接修改本段文字、加粗标红或插入批注，关闭后重新打开核验新版本已自动保存。",
        ],
    )
    ch3_rag_doc = _make_docx_bytes(
        "员工考勤休假与差旅报销标准手册（团队知识库问答测试稿）",
        [
            "第一条 作息与休假：工作日作息时间为上午 8:30-12:00，下午 14:00-17:30；年休假须提前 3 个工作日提交线上审批。",
            "第二条 差旅住宿费上限标准：一般员工赴一线城市（北京、上海、广州、深圳）出差住宿费上限为 500 元/人·天；赴省会及其他地市出差住宿费上限为 380 元/人·天。",
            "第三条 伙食与市内交通补助：出差伙食补助标准为 100 元/人·天，市内交通补助标准为 80 元/人·天。",
            "第四条 财务报销时限：出差任务结束后，须在 15 个工作日内备齐合规票据与出差审批单完成报销。",
        ],
    )
    ch3_cloud_notes = (
        "====================================================================\n"
        "第 3 章：资料库与在线协同编辑测试（测试负责人：李德辉 · 账号 lidehui，跨单位隔离验证小号 waibuce）\n"
        "====================================================================\n\n"
        "【一、新建「在线云文档」富文本与「智能润色对比」测试粘贴素材】\n"
        "本周我们班把二楼机房的4台空调滤网都洗了一遍，还顺便测了一下备用电池，发现2号UPS有一节电池内阻偏大，下周三前联系厂家过来换掉，另外各科室报上来的系统账号权限申请一共办完了19单。\n\n"
        "（粘贴上方口语段落到在线云文档后，在顶部润色输入框输入：“请改写为条理清晰的正式周工作简报”，点击「智能润色对比」查看左右对比效果并点采纳。）\n\n"
        "【二、团队知识库「基于此库对话问答」复制提问句（上传 04 号报销标准手册后使用）】\n"
        "一般员工赴一线城市和省会城市出差住宿费上限分别是多少？出差结束后多少个工作日内需要完成报销？请标明制度出处。\n\n"
        "【三、外单位跨组织权限隔离验证小号】\n"
        "账号：waibuce（张外 · 星河供电公司）   密码：Cqep.1234\n"
        "登录后进入「资料库 → 团队知识库」，验证看不到信息通信分公司各部门的团队知识库与内部文档。\n"
    )

    # 第 4 章测试数据
    ch4_skill_md = (
        "---\n"
        "name: weekly-three-part-summary\n"
        "description: 部门周报三段式精炼改写规范（量化成效+风险卡点+下周排期）\n"
        "---\n\n"
        "# 部门周报三段式精炼改写规范\n\n"
        "当用户发来零散的本周工作记录时，严格整理为以下三段结构，每条控制在 60 字以内：\n"
        "1. **本周核心完成项**（提取具体数量、比例或完成日期，删去空洞套话）；\n"
        "2. **需协调事项与风险提示**（无风险则写“各项进度受控，暂无跨部门卡点”）；\n"
        "3. **下周具体排期计划**（写明具体责任事项与预计完成时间节点）。\n"
    )
    ch4_materials = (
        "====================================================================\n"
        "第 4 章：工具箱与我的工坊测试（测试负责人：王昭辉 · 账号 wangzhaohui / Cqep.1234）复制粘贴素材\n"
        "====================================================================\n\n"
        "1.【我的工坊 → + 新建数字员工 → 顶部「一句话智能生成配置」复制输入】\n"
        "帮我做一个每周检查各班组机房巡检记录表、挑出漏检隐患并自动整理成整改通知的专员\n\n"
        "2.【新建技能 → + 添加 Python 脚本 →「在沙箱中试运行」示例脚本】\n"
        "import statistics\n"
        "scores = [96.5, 98.0, 99.2, 97.8, 98.5]\n"
        "print(f'机房巡检合格率样本数: {len(scores)}, 平均合格率: {statistics.mean(scores):.2f}%')\n\n"
        "3.【上传 02_预算核查复合脚本技能包_budget-table-checker.zip 保存后，在对话测试上传 03 号样表提问】\n"
        "请使用预算核查技能帮我核对这份部门专项预算样表，找出超预算科目金额并生成核查通报 Word 文档。\n\n"
        "4.【我的工坊 → + 接入连接器 → 测试连接与密钥单向掩码测试参数】\n"
        "连接器名称：办公精算测试连接器\n"
        "服务接口地址：http://platform:8000/mcp-toolkit\n"
        "点击「+ Authorization」填入测试密钥：Bearer demo-secret-2026\n"
        "操作：先点「测试连接」查看实时探活与鉴权提示，再点右上角「保存」；退出后重新点开该连接器，核验密钥框完全空白不回显明文。\n"
    )

    # 第 5 章测试数据
    ch5_tpl_doc = _make_docx_bytes(
        "××单位跨部门工作联系单（公共模板上传与在线编辑测试稿）",
        [
            "编号：联系单〔2026〕第___号",
            "发出部门：【请填写发出部门】          接收部门：【请填写配合部门】          要求反馈日期：2026年__月__日",
            "一、商请配合工作事项说明：\n    【请简明填写需要兄弟部门协助办理的具体事项及时间要求】",
            "二、接收部门办理反馈意见：\n    【由接收部门填写办理情况与联络人】",
        ],
    )
    ch5_guide = (
        "====================================================================\n"
        "第 5 章：运营管理后台测试（测试负责人：沈正华 · 管理员账号 shenzhenghua，越权验证小号 waibuce）参数与提示\n"
        "====================================================================\n\n"
        "1.【应用与能力中心 → 业务应用 → 上传能力包 (.tgz) 测试说明】\n"
        "· 上传文件：本目录《02_设备借用全栈能力包_dsh-web-equip-ledger-1.0.0.tgz》\n"
        "· 授权范围：点击「设备借用」的「授权范围」，按组织树勾选「信息通信分公司」保存；\n"
        "· 实操验证：点击左下角「返回我的工作台」（或刷新工作台），点击左侧主导航新增的「设备借用」，登记一条仪器借用记录并点击归还；\n"
        "· 必做还原：测试完毕后请返回管理后台「应用与能力中心 → 业务应用」，点击「设备借用」右侧的「下架」，确认后端容器与左侧菜单自动回收清理！\n\n"
        "2.【模型、联网与审计 → 联网访问控制测试网址】\n"
        "· 连通性测试输入网址：https://www.baidu.com （默认放行模式下返回绿灯连通正常）\n"
        "· 严格白名单拦截测试：切换为「严格白名单模式」后输入 https://www.bing.com 点测试连通性验证拦截；\n"
        "· 必做还原：验证完毕后请务必切回「默认放行模式」，以免影响第 2 章程晓同事测试网页搜索！\n\n"
        "3.【普通/外单位小号跨单位越权拦截测试】\n"
        "· 换登专用外单位对照小号：waibuce / Cqep.1234（张外 · 星河供电公司）\n"
        "· 直接访问管理台地址：https://dsh.500234.cn/services/platform/ops （验证返回 403 权限拦截，且左侧不显示仅授权给信通公司的「督办」应用）。\n"
    )

    feedback_xlsx_bytes = _make_trial_feedback_workbook_bytes()
    root = "信通千问平台试用资料包"

    with zipfile.ZipFile(TRIAL_ZIP, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(MANUAL_DOCX, arcname=f"{root}/00_先看我_DSH平台分章功能测试手册.docx")
        zf.writestr(f"{root}/01_信通千问平台分章试用走查与优化反馈表.xlsx", feedback_xlsx_bytes)

        c1 = f"{root}/第1章_对话工作台与数字员工_测试数据"
        zf.writestr(f"{c1}/01_冬季安全检查通知草稿要点.txt", ch1_draft.encode("utf-8"))
        zf.writestr(f"{c1}/02_各部门办公耗材与差旅月度明细表.xlsx", _make_expense_xlsx_bytes())
        zf.writestr(f"{c1}/03_机房维保采购合同草稿.docx", ch1_contract)
        zf.writestr(f"{c1}/04_第1章复制粘贴测试语句清单.txt", ch1_prompts.encode("utf-8"))

        c2 = f"{root}/第2章_网页自动操作与个人设置_测试数据"
        zf.writestr(f"{c2}/01_网页自动操作测试指令与设置核对清单.txt", ch2_prompts.encode("utf-8"))

        c3 = f"{root}/第3章_资料库与在线协同编辑_测试数据"
        zf.writestr(f"{c3}/01_部门冬季安全用电与机房巡检规定.docx", ch3_safety_doc)
        zf.writestr(f"{c3}/02_重点项目排期与预算跟踪表.xlsx", _make_schedule_xlsx_bytes())
        zf.writestr(f"{c3}/03_季度运维工作简报演示稿.pptx", _make_demo_pptx_bytes())
        zf.writestr(f"{c3}/04_员工考勤休假与差旅报销标准手册.docx", ch3_rag_doc)
        zf.writestr(f"{c3}/05_云文档润色测试素材与知识库提问清单.txt", ch3_cloud_notes.encode("utf-8"))
        zf.writestr(
            f"{c3}/06_月度机房温湿度巡检抽样表.csv",
            "巡检日期,机房区域,温度(℃),相对湿度(%),设备状态,巡检人\n2026-11-25,核心主机房A区,21.4,46,正常,李德辉\n2026-11-26,UPS配电室,22.1,44,正常,李德辉\n".encode("utf-8"),
        )
        zf.writestr(
            f"{c3}/07_安全文件卡片预览测试页.html",
            "<!doctype html><html><meta charset='utf-8'><title>历史公告归档页</title><body><h1>通知归档样例</h1><p>上传至资料库后仅展示安全下载与对话引用卡片，不直接执行内联脚本。</p></body></html>\n".encode("utf-8"),
        )

        c4 = f"{root}/第4章_工具箱与我的工坊_测试数据"
        zf.writestr(f"{c4}/01_周报三段式精炼改写规范.md", ch4_skill_md.encode("utf-8"))
        zf.writestr(f"{c4}/02_预算核查复合脚本技能包_budget-table-checker.zip", shared_artifacts["ex1_zip_bytes"])
        zf.writestr(f"{c4}/03_待核查部门预算样表.xlsx", _make_budget_sample_xlsx_bytes())
        zf.writestr(f"{c4}/04_工坊智能生成与连接器测试素材清单.txt", ch4_materials.encode("utf-8"))

        c5 = f"{root}/第5章_运营管理后台_测试数据"
        zf.writestr(f"{c5}/01_跨部门工作联系单标准模板.docx", ch5_tpl_doc)
        zf.writestr(f"{c5}/02_设备借用全栈能力包_dsh-web-equip-ledger-1.0.0.tgz", shared_artifacts["ex4_tgz_bytes"])
        zf.writestr(f"{c5}/03_预算核查复合技能包_budget-table-checker.zip", shared_artifacts["ex1_zip_bytes"])
        zf.writestr(f"{c5}/04_运营管理后台测试参数与注意事项.txt", ch5_guide.encode("utf-8"))

    print("Saved:", TRIAL_ZIP, f"({TRIAL_ZIP.stat().st_size / 1024:.1f} KB)")


def build_extension_starter_kit_zip(shared_artifacts: dict):
    if EXT_KIT_ZIP.exists():
        EXT_KIT_ZIP.unlink()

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
        '"""通过容器本地 127.0.0.1:8931/mcp 驱动受控浏览器巡检网页"""\n'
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
        "// 进阶：通过本地 127.0.0.1:9222 CDP 端口挂载受控浏览器执行多页采集\n"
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
        '"""标准 streamable-http MCP 工具连接器最小生产模板（FastAPI，含 /healthz 探针）"""\n'
        "from fastapi import FastAPI, HTTPException, Request\n\n"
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
        "        kw = ((body.get('params') or {}).get('arguments') or {}).get('keyword', '').strip()\n"
        "        if not kw:\n"
        "            return {'jsonrpc': '2.0', 'id': rid, 'result': {'content': [{'type': 'text', 'text': '请提供设备关键词'}], 'isError': True}}\n"
        "        return {'jsonrpc': '2.0', 'id': rid, 'result': {'content': [{'type': 'text', 'text': f'设备[{kw}]在运正常，下次维保日期 2026-12-30'}], 'isError': False}}\n"
        "    raise HTTPException(status_code=400, detail=f'Unsupported method: {m}')\n"
    )
    ex3_pack_py = (
        '"""免安装 npm，纯 Python 一键生成可上传管理后台的 MCP .tgz 能力包"""\n'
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
        "print('已生成 mcp-device-ledger-1.0.0.tgz，可前往管理后台上传发布！')\n"
    )

    ex4_pack_py = (
        '"""纯 Python 一键打包全栈独立业务系统 .tgz（免装 npm / 免装 Docker，上传管理后台一键拉起前后端）"""\n'
        "from pathlib import Path\n"
        "import tarfile\n\n"
        "HERE = Path(__file__).resolve().parent\n"
        "OUT = HERE / 'dsh-web-equip-ledger-1.0.0.tgz'\n"
        "FILES = ['package.json', 'cordis.patch.yml', 'host.js', 'lib/client.js', 'service/app.py']\n"
        "with tarfile.open(OUT, 'w:gz') as tf:\n"
        "    for rel in FILES:\n"
        "        tf.add(HERE / rel, arcname=f'package/{rel}')\n"
        "print('已生成全栈一体包:', OUT)\n"
    )

    review_xlsx_bytes = _make_admission_review_workbook_bytes()
    root = "信通千问底座扩展开发手册与脚手架包"

    with zipfile.ZipFile(EXT_KIT_ZIP, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(ONBOARD_DOCX, arcname=f"{root}/00_先看我_DSH平台场景接入手册.docx")
        zf.writestr(f"{root}/01_扩展能力与业务场景准入安全评审表.xlsx", review_xlsx_bytes)

        p1 = f"{root}/示例1_带Python脚本与模板的复合Skill包"
        zf.writestr(f"{p1}/budget-table-checker(可直接上传工坊或管理后台).zip", shared_artifacts["ex1_zip_bytes"])
        zf.writestr(f"{p1}/源码参考/SKILL.md", shared_artifacts["ex1_skill_md"].encode("utf-8"))
        zf.writestr(f"{p1}/源码参考/scripts/check_table.py", shared_artifacts["ex1_py"].encode("utf-8"))
        zf.writestr(f"{p1}/源码参考/resources/核查通报参考母版.docx", shared_artifacts["ex1_tpl"])

        p2 = f"{root}/示例2_Playwright网页自动操作扩展模板"
        zf.writestr(f"{p2}/portal-inspector(可直接上传工坊或管理后台).zip", ex2_zip_buf.getvalue())
        zf.writestr(f"{p2}/源码参考/SKILL.md", ex2_skill_md.encode("utf-8"))
        zf.writestr(f"{p2}/源码参考/scripts/portal_inspector.py", ex2_py.encode("utf-8"))
        zf.writestr(f"{p2}/源码参考/scripts/batch_cdp.mjs", ex2_cdp_mjs.encode("utf-8"))

        p3 = f"{root}/示例3_标准MCP工具连接器服务端模板"
        zf.writestr(f"{p3}/server.py", ex3_server_py.encode("utf-8"))
        zf.writestr(f"{p3}/pack_mcp_tgz.py", ex3_pack_py.encode("utf-8"))

        p4 = f"{root}/示例4_全栈独立业务系统一键tgz包"
        zf.writestr(f"{p4}/dsh-web-equip-ledger-1.0.0(可直接传管理后台一键上线前后端).tgz", shared_artifacts["ex4_tgz_bytes"])
        zf.writestr(f"{p4}/源码与打包器/pack_fullstack_app.py", ex4_pack_py.encode("utf-8"))
        zf.writestr(f"{p4}/源码与打包器/package.json", shared_artifacts["ex4_pkg_json"].encode("utf-8"))
        zf.writestr(f"{p4}/源码与打包器/cordis.patch.yml", shared_artifacts["ex4_patch_yml"].encode("utf-8"))
        zf.writestr(f"{p4}/源码与打包器/host.js", shared_artifacts["ex4_host_js"].encode("utf-8"))
        zf.writestr(f"{p4}/源码与打包器/lib/client.js", shared_artifacts["ex4_client_js"].encode("utf-8"))
        zf.writestr(f"{p4}/源码与打包器/service/app.py", shared_artifacts["ex4_service_py"].encode("utf-8"))

    print("Saved:", EXT_KIT_ZIP, f"({EXT_KIT_ZIP.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    build_platform_trial_manual()
    build_scenario_onboarding_manual()
    if missing:
        raise SystemExit(
            f"Fail-Loud: 缺少实机浏览器截图文件，拒绝生成残缺操作手册（可通过 DSH_MANUAL_SHOTS_DIR 指定目录）: {missing}"
        )
    shared = _build_reusable_skill_and_fullstack_artifacts()
    build_platform_trial_zip(shared)
    build_extension_starter_kit_zip(shared)
