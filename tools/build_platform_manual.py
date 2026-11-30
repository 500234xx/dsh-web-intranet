#!/usr/bin/env python3
"""生成正式上线版《「信通千问」人工智能平台底座 · 系统功能与操作说明书》（docs/DSH平台操作手册.docx）。

与 docs/manual.md 保持 100% 单一事实对齐（ADR 0006 纯底座收敛定版）：
- 四大一级员工工作面 + 四大运营管理模块 + 五子栈解耦集群；
- 纯个人多级层级资料库（五源分流自动归口）+ 现成 DSH 编辑插件三剑客（Univer / MarkPilot / FileReview）；
- 单一清单 15 款工作台插件（8 默认开启 + 7 按需开启）+ 全员默认开启内置图文技能 skill-platform-help；
- 零密码托管 + 受控浏览器持久会话与登录页暂停实时交互手登；
- 单用户常驻保活（keep_alive）+ 外部自动化按需唤醒接口（POST /services/platform/api/automation/trigger）；
- 全模块内嵌 1440×900 零黄条高清实机截图（不含任何垂直业务场景词条或内测明文口令）。
"""
from __future__ import annotations

import io
import os
from pathlib import Path

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor
from PIL import Image

REPO = Path(__file__).resolve().parents[1]
OUTPUT_DOCX = REPO / "docs" / "DSH平台操作手册.docx"

E2E_V0006_DIR = Path(
    "/Users/D/.gemini/antigravity/brain/f98ec4e4-2496-49ce-8fbf-16fbc5bd5991/e2e_v0006"
)
HELP_ASSETS_DIR = REPO / "deploy" / "platform" / "assets" / "help"

# 国网青衡色彩令牌
HEX_BRAND = "0F6B58"
HEX_BRAND_LIGHT = "E7F2EF"
HEX_ZEBRA = "F5F8F7"
HEX_BORDER = "CFDAD6"
HEX_FRAME_BORDER = "C4D1CD"

RGB_BRAND = RGBColor(0x0F, 0x6B, 0x58)
RGB_DARK = RGBColor(0x16, 0x1E, 0x1C)
RGB_BODY = RGBColor(0x24, 0x2E, 0x2C)
RGB_MUTED = RGBColor(0x5C, 0x69, 0x66)
RGB_WHITE = RGBColor(0xFF, 0xFF, 0xFF)


def resolve_shot(filename: str) -> Path:
    custom_dir = os.environ.get("DSH_PLATFORM_SHOTS_DIR")
    candidates: list[Path] = []
    if custom_dir:
        candidates.append(Path(custom_dir) / filename)
    candidates.extend([E2E_V0006_DIR / filename, HELP_ASSETS_DIR / filename])
    for p in candidates:
        if p.is_file() and p.stat().st_size > 1024:
            return p
    raise FileNotFoundError(
        f"Required screenshot not found or empty: {filename} (searched {candidates})"
    )


def set_run_font(
    run,
    *,
    size: float = 10.5,
    bold: bool = False,
    color: RGBColor = RGB_BODY,
    east_asia: str = "Microsoft YaHei",
    ascii_font: str = "Microsoft YaHei",
):
    run.font.name = ascii_font
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), ascii_font)
    rfonts.set(qn("w:hAnsi"), ascii_font)
    rfonts.set(qn("w:eastAsia"), east_asia)


def shade_cell(cell, fill_hex: str):
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    cell._tc.get_or_add_tcPr().append(shd)


def set_cell_margins(cell, *, top=110, bottom=110, left=140, right=140):
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tc_mar.append(node)
    tc_pr.append(tc_mar)


def set_table_borders(table, color_hex: str = HEX_BORDER, sz: str = "4"):
    tbl_pr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'  <w:top w:val="single" w:sz="{sz}" w:space="0" w:color="{color_hex}"/>'
        f'  <w:bottom w:val="single" w:sz="{sz}" w:space="0" w:color="{color_hex}"/>'
        f'  <w:left w:val="single" w:sz="{sz}" w:space="0" w:color="{color_hex}"/>'
        f'  <w:right w:val="single" w:sz="{sz}" w:space="0" w:color="{color_hex}"/>'
        f'  <w:insideH w:val="single" w:sz="{sz}" w:space="0" w:color="{color_hex}"/>'
        f'  <w:insideV w:val="single" w:sz="{sz}" w:space="0" w:color="{color_hex}"/>'
        f"</w:tblBorders>"
    )
    tbl_pr.append(borders)


def mark_row_header_and_nosplit(row, is_header: bool = False):
    tr_pr = row._tr.get_or_add_trPr()
    tr_pr.append(OxmlElement("w:cantSplit"))
    if is_header:
        tr_pr.append(OxmlElement("w:tblHeader"))


def configure_styles(doc: Document):
    sec = doc.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(2.3)
    sec.bottom_margin = Cm(2.2)
    sec.left_margin = Cm(2.2)
    sec.right_margin = Cm(2.2)
    sec.different_first_page_header_footer = True

    normal = doc.styles["Normal"]
    normal.font.name = "Microsoft YaHei"
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGB_BODY
    normal.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "Microsoft YaHei")

    for level, size, color, before, after in (
        ("Heading 1", 16.0, RGB_BRAND, 18, 8),
        ("Heading 2", 13.0, RGB_DARK, 13, 5),
        ("Heading 3", 11.5, RGB_BRAND, 9, 4),
    ):
        st = doc.styles[level]
        st.font.name = "Microsoft YaHei"
        st.font.size = Pt(size)
        st.font.bold = True
        st.font.color.rgb = color
        st.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "Microsoft YaHei")
        st.paragraph_format.space_before = Pt(before)
        st.paragraph_format.space_after = Pt(after)
        st.paragraph_format.keep_with_next = True

    hdr_p = sec.header.paragraphs[0]
    hdr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    set_run_font(
        hdr_p.add_run("「信通千问」人工智能平台底座 · 系统功能与操作说明书（ADR 0006 正式版）"),
        size=8.5,
        color=RGB_MUTED,
    )

    ftr_p = sec.footer.paragraphs[0]
    ftr_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_run_font(
        ftr_p.add_run("企业内网自持多用户智能体与数字员工平台底座  |  规范化产品操作手册"),
        size=8.5,
        color=RGB_MUTED,
    )


def add_cover_page(doc: Document):
    bar_tbl = doc.add_table(rows=1, cols=1)
    bar_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    bar_cell = bar_tbl.cell(0, 0)
    bar_cell.width = Cm(16.6)
    shade_cell(bar_cell, HEX_BRAND)
    set_cell_margins(bar_cell, top=60, bottom=60, left=140, right=140)
    bp = bar_cell.paragraphs[0]
    bp.alignment = WD_ALIGN_PARAGRAPH.LEFT
    set_run_font(
        bp.add_run("STATE GRID QINGHENG  ·  ENTERPRISE AI PLATFORM FOUNDATION"),
        size=8.5,
        bold=True,
        color=RGB_WHITE,
    )

    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_before = Pt(46)

    tag_p = doc.add_paragraph()
    tag_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    tag_p.paragraph_format.space_after = Pt(10)
    set_run_font(tag_p.add_run("企业内网多用户智能体与数字员工平台底座"), size=13, bold=True, color=RGB_BRAND)

    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_p.paragraph_format.space_after = Pt(8)
    set_run_font(title_p.add_run("「信通千问」人工智能平台底座"), size=25, bold=True, color=RGB_DARK)

    sub_p = doc.add_paragraph()
    sub_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub_p.paragraph_format.space_after = Pt(26)
    set_run_font(sub_p.add_run("系统功能与操作说明书"), size=20, bold=True, color=RGB_BRAND)

    desc_p = doc.add_paragraph()
    desc_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    desc_p.paragraph_format.left_indent = Cm(1.4)
    desc_p.paragraph_format.right_indent = Cm(1.4)
    desc_p.paragraph_format.line_spacing = Pt(20)
    desc_p.paragraph_format.space_after = Pt(36)
    set_run_font(
        desc_p.add_run(
            "本说明书全面阐述「信通千问」平台底座的五子栈解耦架构、多重网络安全基线、两级实名角色模型、"
            "五大能力域 32 项标准功能点清单，以及对话工作台、纯个人多级层级资料库与可视化编辑、"
            "工具箱 15 款精选插件与我的工坊、三合一离线内网软件源、运营管理后台与自动化唤醒的分模块图文规程。"
        ),
        size=10.5,
        color=RGB_MUTED,
    )

    meta_rows = [
        ("文档名称", "《「信通千问」人工智能平台底座 · 系统功能与操作说明书》"),
        ("文档版本", "V2.1 正式上线版（纯底座收敛 · 五子栈集群规范版）"),
        ("适用对象", "全体内网获准入员工、研发与数据分析骨干、平台运营与集群运维管理员"),
        ("覆盖范围", "统一门户与智能对话 · 个人多级资料库与可视化编辑 · 工具箱与工坊 · 三合一内网软件源 · 四模块管理台与五子栈运维"),
        ("安全基线", "ISC_SSO 实名准入 · 一人一隔离容器 · 零密码托管实时手登 · 双模受控出站代理 · 全接口同源防护与静态审计"),
        ("编制日期", "2026 年 12 月"),
    ]
    tbl = doc.add_table(rows=len(meta_rows), cols=2)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(tbl, HEX_BORDER, sz="4")
    widths = [Cm(3.8), Cm(12.2)]
    for idx, (k, v) in enumerate(meta_rows):
        row = tbl.rows[idx]
        mark_row_header_and_nosplit(row, is_header=False)
        c0, c1 = row.cells[0], row.cells[1]
        c0.width, c1.width = widths[0], widths[1]
        shade_cell(c0, HEX_BRAND_LIGHT)
        shade_cell(c1, "FFFFFF" if idx % 2 == 0 else HEX_ZEBRA)
        set_cell_margins(c0, top=120, bottom=120, left=150, right=150)
        set_cell_margins(c1, top=120, bottom=120, left=150, right=150)
        c0.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        c1.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        p0 = c0.paragraphs[0]
        p0.paragraph_format.space_after = Pt(0)
        set_run_font(p0.add_run(k), size=10, bold=True, color=RGB_BRAND)
        p1 = c1.paragraphs[0]
        p1.paragraph_format.space_after = Pt(0)
        set_run_font(p1.add_run(v), size=10, color=RGB_DARK)

    doc.add_page_break()


def add_h1(doc: Document, text: str):
    p = doc.add_paragraph(style="Heading 1")
    set_run_font(p.add_run(text), size=15.5, bold=True, color=RGB_BRAND)
    p_bdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'  <w:bottom w:val="single" w:sz="6" w:space="4" w:color="{HEX_BRAND}"/>'
        f"</w:pBdr>"
    )
    p._p.get_or_add_pPr().append(p_bdr)
    return p


def add_h2(doc: Document, text: str):
    p = doc.add_paragraph(style="Heading 2")
    set_run_font(p.add_run(text), size=12.5, bold=True, color=RGB_DARK)
    return p


def add_para(doc: Document, text: str, *, bold_prefix: str = "", space_after: float = 4.5):
    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = Pt(18.5)
    p.paragraph_format.space_after = Pt(space_after)
    if bold_prefix:
        set_run_font(p.add_run(bold_prefix), size=10.5, bold=True, color=RGB_DARK)
    set_run_font(p.add_run(text), size=10.5, color=RGB_BODY)
    return p


def add_bullet(doc: Document, text: str, *, bold_prefix: str = ""):
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Cm(0.55)
    p.paragraph_format.first_line_indent = Cm(-0.35)
    p.paragraph_format.line_spacing = Pt(17.5)
    p.paragraph_format.space_after = Pt(3.0)
    set_run_font(p.add_run("▪  "), size=9.5, bold=True, color=RGB_BRAND)
    if bold_prefix:
        set_run_font(p.add_run(bold_prefix), size=10.0, bold=True, color=RGB_DARK)
    set_run_font(p.add_run(text), size=10.0, color=RGB_BODY)
    return p


def add_module_spec_block(
    doc: Document,
    *,
    overview: str,
    entry: str,
    rules: list[tuple[str, str]],
    steps: list[str],
):
    add_para(doc, overview, bold_prefix="【功能说明】")
    add_para(doc, entry, bold_prefix="【适用对象与入口】")

    p_r = doc.add_paragraph()
    p_r.paragraph_format.space_before = Pt(2)
    p_r.paragraph_format.space_after = Pt(2)
    p_r.paragraph_format.keep_with_next = True
    set_run_font(p_r.add_run("【核心规则】"), size=10.5, bold=True, color=RGB_DARK)
    for title_prefix, body in rules:
        add_bullet(doc, body, bold_prefix=title_prefix)

    p_s = doc.add_paragraph()
    p_s.paragraph_format.space_before = Pt(3)
    p_s.paragraph_format.space_after = Pt(2)
    p_s.paragraph_format.keep_with_next = True
    set_run_font(p_s.add_run("【操作步骤】"), size=10.5, bold=True, color=RGB_DARK)
    for idx, st in enumerate(steps, 1):
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Cm(0.55)
        p.paragraph_format.first_line_indent = Cm(-0.42)
        p.paragraph_format.line_spacing = Pt(17.5)
        p.paragraph_format.space_after = Pt(3.0)
        set_run_font(p.add_run(f"{idx}. "), size=10.0, bold=True, color=RGB_BRAND)
        set_run_font(p.add_run(st), size=10.0, color=RGB_BODY)


def add_styled_table(
    doc: Document,
    headers: list[str],
    rows: list[list[str]],
    col_widths_cm: list[float],
    *,
    font_size: float = 9.0,
    bold_first_col: bool = True,
):
    tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(tbl, HEX_BORDER, sz="4")

    hdr_row = tbl.rows[0]
    mark_row_header_and_nosplit(hdr_row, is_header=True)
    for ci, h_text in enumerate(headers):
        cell = hdr_row.cells[ci]
        cell.width = Cm(col_widths_cm[ci])
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        shade_cell(cell, HEX_BRAND)
        set_cell_margins(cell, top=115, bottom=115, left=110, right=110)
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER if ci == 0 else WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.space_after = Pt(0)
        set_run_font(p.add_run(h_text), size=font_size + 0.3, bold=True, color=RGB_WHITE)

    for ri, r_vals in enumerate(rows):
        row = tbl.rows[ri + 1]
        mark_row_header_and_nosplit(row, is_header=False)
        bg = "FFFFFF" if ri % 2 == 0 else HEX_ZEBRA
        for ci, val in enumerate(r_vals):
            cell = row.cells[ci]
            cell.width = Cm(col_widths_cm[ci])
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            shade_cell(cell, bg)
            set_cell_margins(cell, top=95, bottom=95, left=110, right=110)
            p = cell.paragraphs[0]
            p.paragraph_format.line_spacing = Pt(14.5)
            p.paragraph_format.space_after = Pt(0)
            is_bold = bold_first_col and ci == 0
            set_run_font(
                p.add_run(val),
                size=font_size,
                bold=is_bold,
                color=RGB_BRAND if (ci == 0 and val.startswith("P-")) else RGB_BODY,
            )

    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(4)
    return tbl


def add_figure(doc: Document, filename: str, caption: str, *, width_cm: float = 15.8):
    img_path = resolve_shot(filename)
    with Image.open(img_path) as im:
        buf = io.BytesIO()
        im.save(buf, format="PNG", optimize=True)
        buf.seek(0)

    frame = doc.add_table(rows=1, cols=1)
    frame.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(frame, HEX_FRAME_BORDER, sz="6")
    mark_row_header_and_nosplit(frame.rows[0], is_header=False)
    cell = frame.cell(0, 0)
    cell.width = Cm(width_cm + 0.3)
    shade_cell(cell, "FFFFFF")
    set_cell_margins(cell, top=70, bottom=70, left=70, right=70)
    p_img = cell.paragraphs[0]
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.paragraph_format.space_before = Pt(0)
    p_img.paragraph_format.space_after = Pt(0)
    p_img.paragraph_format.keep_with_next = True
    p_img.add_run().add_picture(buf, width=Cm(width_cm))

    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap.paragraph_format.space_before = Pt(4)
    cap.paragraph_format.space_after = Pt(10)
    set_run_font(cap.add_run(caption), size=9.2, bold=True, color=RGB_MUTED)


FEATURE_MATRIX_ROWS: list[list[str]] = [
    ["P-01", "统一门户与实例稳定性", "登录准入与主导航", "ISC 统一单点登录与双模准入门禁", "对接企业统一身份认证（ISC_SSO）与四级组织树，未纳入准入范围或已停用账号返回中文 403 受限页，绝不分配或唤醒个人实例容器。", "全体用户"],
    ["P-02", "统一门户与实例稳定性", "登录准入与主导航", "防抖无感恢复看门狗与参数净空", "进入工作台自动剥离 ?redirects=1 参数；每 15 秒经实例同源轻量心跳口无感续期代理会话，连续 3 次抖动方提示非阻塞胶囊且恢复即隐，杜绝静置误刷。", "全体用户"],
    ["P-03", "统一门户与实例稳定性", "登录准入与主导航", "四大固定主导航与历史会话分组管理", "左栏固定呈现「对话、资料库、工具箱、已授权业务应用」；空白草稿不入历史列表，已发言会话支持「按员工 / 按时间」折叠、重命名、归档与二次确认删除。", "普通员工 / 管理员"],
    ["P-04", "统一门户与实例稳定性", "个人设置与双主题", "设置严格双栏与浅色/深色双模外观", "「设置」弹窗左侧严格锁定为「账户、偏好设置」两栏；外观严格仅提供「浅色 | 深色」两项，深色高对比度实时切换。", "全体用户"],
    ["P-05", "智能对话与受控浏览器", "数字员工点将台", "九宫格点将席位与动态任务引导词", "新建对话首屏以 3×3 网格展示「通用助手」与 8 名内置岗位数字员工，点击卡片实时切换 3 条典型办公引导词并支持一键填入；推理进行态统一显示「思考中」。", "普通员工 / 管理员"],
    ["P-06", "智能对话与受控浏览器", "数字员工点将台", "每轮回复专员抬头与透明执行轨迹", "首条消息发出后锁定本会话主责专员，每轮回复正上方展示 24×24 单字岗位头像、名称与职责副标题；顶栏支持「对话 | 轨迹」切换查阅完整工具调用记录。", "普通员工 / 管理员"],
    ["P-07", "智能对话与受控浏览器", "内置平台使用帮助", "全员默认开启 skill-platform-help 图文直出", "预置唯一全员默认开启内置技能「平台使用帮助」，询问平台功能、资料库规则或网页手登方法时直接在对话气泡内输出同源实机配图与分步排障指引。", "全体用户"],
    ["P-08", "智能对话与受控浏览器", "多模态输入与挂载", "本地附件上传与 @个人资料库快捷引用", "底栏「+」上传附件并自动归入「个人上传与笔记/」；输入「@」唤起个人多级资料库检索浮层，选中文档挂载至输入框正上方浅底「当前引用」条带；支持技能与连接器单轮叠加。", "普通员工 / 管理员"],
    ["P-09", "智能对话与受控浏览器", "受控网页自动操作", "持久登录目录与登录页暂停实时手登", "启用个人容器持久化浏览器目录；命中登录页或密码框时自动暂停并在右侧弹出实时 CDP 交互画布由本人输入口令或扫码（零按键日志落盘），点击「我已登录，继续任务」切回只读红框审计并自动预填续跑指令。", "普通员工 / 管理员"],
    ["P-10", "个人资料库与可视化编辑", "同源目录架构", "资料库与工作空间无缝合一（无日期层）", "「资料库」直接映射个人容器 /home/dsh/工作空间 真实目录树（彻底取消 YYYY-MM 日期套娃及共享空间/模板中心复杂概念），对话生成与手动维护实时双向可见。", "普通员工 / 管理员"],
    ["P-11", "个人资料库与可视化编辑", "五源自动分流归口", "数字员工建夹、个人上传与笔记、待整理", "① 指定专员产出落 <数字员工名称>/；② 通用助手产出落 通用助手/；③ 对话上传附件与根级上传/新建落 个人上传与笔记/；④ 根目录无主散落文件归入 待整理/（清理临时锁文件）；⑤ 手建多级目录 100% 原样保护。", "普通员工 / 管理员"],
    ["P-12", "个人资料库与可视化编辑", "多级目录文件管理", "无限层级子目录、跨夹移动与「一键整理」", "左侧目录树支持新建任意深度多级文件夹、展开折叠、重命名、跨目录移动文件、批量上传（含 .json/.csv/.md/.docx/.xlsx/.pptx/.pdf）及顶栏手动「一键整理」。", "普通员工 / 管理员"],
    ["P-13", "个人资料库与可视化编辑", "检索与安全预览", "多级子目录全文分块检索与页内公式预览", "顶部搜索框跨任意嵌套子目录按文件名与正文检索并绿底高亮片段；资料库内联预览 .xlsx 自动求值 =SUM/AVERAGE/COUNT/MIN/MAX 公式，.html 展示安全下载卡片。", "普通员工 / 管理员"],
    ["P-14", "个人资料库与可视化编辑", "现成办公编辑三剑客", "dsh-univer-office 三件套可视化深度编辑", "默认启用现成 DSH 插件 dsh-univer-office，在工作台右侧栏以完整中文工具栏、公式栏与可编辑网格深度编辑 .xlsx/.docx/.pptx 并自动回写资料库原文件。", "普通员工 / 管理员"],
    ["P-15", "个人资料库与可视化编辑", "现成办公编辑三剑客", "MarkPilot 所见即所得 .md 编辑与差异审阅", "默认启用 dsh-markdown-editor-typora 在右侧栏标准页签全宽所见即所得编辑 .md 并实时保存（零双栏挤压、零路径裸露）；配套 dsh-file-review 提供纯文本与代码红绿差异审阅。", "普通员工 / 管理员"],
    ["P-16", "工具箱与我的工坊", "能力广场", "五栏分类浏览、即时开关与克隆官方专员", "按本人 ISC 组织权限浏览「数字员工、技能、扩展工具连接器、工作台插件、内网软件源」五栏；支持详情抽屉查阅说明并将官方数字员工一键「复制为我的数字员工」。", "普通员工 / 管理员"],
    ["P-17", "工具箱与我的工坊", "单一清单插件市场", "8 款高频默认开启工作台插件", "由 deploy/plugins-manifest.json 统一驱动，默认开启会话标题刷新、跨会话检索、Univer Office、MarkPilot、文本代码差异审阅、对话内联图表看板、消息回滚、导出分享长图 8 款插件。", "普通员工 / 管理员"],
    ["P-18", "工具箱与我的工坊", "单一清单插件市场", "7 款通用场景插件按需开启与平滑升级", "市场提供国标公文格式修复、右侧栏 .drawio 流程图、敏感信息脱敏、后台完成提醒、长文精读导图、多方案盲选比稿、跨会话长期记忆 7 款插件按需启用；升级时自动校验指纹重置缓存。", "普通员工 / 管理员"],
    ["P-19", "工具箱与我的工坊", "我的工坊", "一句话 AI 生成配置与双栏防丢稿编辑", "输入一句自然语言岗位需求自动生成单字头像、名称、头衔简介、结构化「岗位职责说明」与推荐技能；双栏整页编辑器具备 720px 版心与未保存离开确认拦截。", "普通员工 / 管理员"],
    ["P-20", "工具箱与我的工坊", "我的工坊", "复合技能沙箱试运行、连接器探活与上架申请", "支持上传 .md/.zip 复合技能包（≤ 8MB）或在线试运行 Python 脚本；连接器探活内置内网 SSRF 防护与密钥单向掩码；提交「申请上架」强制勾选共享组织范围。", "普通员工 / 管理员"],
    ["P-21", "内网软件与依赖源中心", "三端接入与只读管控", "本机终端、工作台沙箱与镜像构建三端闭环", "提供 macOS/Linux 与 Windows PowerShell 永久配源命令一键复制；个人容器与业务应用构建预配免参直连；对外 /pypi/simple/、/npm/、/artifacts/ 严格只读零外网回源。", "全体员工 / 研发人员"],
    ["P-22", "内网软件与依赖源中心", "Python 与 Node 源", "35 款 Python 主包与 12 款前端主包分类检索", "预置 6 大类 35 款 Python 黄金主包与 5 大类 12 款前端黄金主包（含 @dsh-web/ui 青衡组件库），默认折叠底层传递依赖并隔离平台内部包。", "全体员工 / 研发人员"],
    ["P-23", "内网软件与依赖源中心", "组合拉取与缺包闭环", "购物车多选合并命令、四类驱动与申请补包", "支持勾选多包一键复制合并安装命令、导出 requirements.txt 或 package.json 片段；独立托管四类离线驱动直链下载，并提供「+ 申请补充新包」提报追踪。", "全体员工 / 研发人员"],
    ["P-24", "运营管理与五子栈运维", "概览与健康监控", "四大治理模块与全局 8 项核心服务探针", "运营管理台收敛为四大模块；右上角常驻「系统服务正常」胶囊，实时探测平台治理、数据库、调度中心、模型网关、制品库、软件源、联网代理与统一认证 8 项核心服务延迟。", "平台管理员"],
    ["P-25", "运营管理与五子栈运维", "组织与成员治理", "四级组织树去重、scoped/all 准入与防自锁", "左侧 ISC 四级组织树按子树去重统计人数，支持「按授权范围准入 + 跨单位特批白名单」与「全员开放」切换（缩窄即时回收容器），锁定当前管理员自身撤权与停用按钮。", "平台管理员"],
    ["P-26", "运营管理与五子栈运维", "保活与外部自动唤醒", "单用户「常驻保活」开关与 8h 默认保活", "默认空闲保活提升至 8 小时；管理员可在「成员与实例」按用户一键开启「常驻保活」（跳过空闲回收并支持按常驻保活筛选），保障重点账号全天候热待命。", "平台管理员"],
    ["P-27", "运营管理与五子栈运维", "保活与外部自动唤醒", "外部自动化唤醒执行接口 automation/trigger", "暴露服务令牌鉴权接口 POST /services/platform/api/automation/trigger，对离线休眠容器自动拉起唤醒、执行无头智能体任务归档个人资料库并记录审计事件。", "平台管理员 / 外部调度"],
    ["P-28", "运营管理与五子栈运维", "应用与能力中心", "全栈 .tgz 业务应用免重启热上下架与日志", "上传全栈 .tgz 自动构建启动隔离容器 dsh-app-*，勾选组织授权后在线员工左侧栏免重启挂出菜单；支持查看北京时间启动状态与实名业务日志，一键下架回收容器。", "平台管理员"],
    ["P-29", "运营管理与五子栈运维", "应用与能力中心", "官方能力、15 款插件授权、软件源与上架审批", "可视化发布官方专员与技能包、配置 15 款工作台插件组织可见范围与默认策略；批量上传软件源离线包并一键办结「缺包需求」；逐字审阅员工上架单执行批准/退回与封禁。", "平台管理员"],
    ["P-30", "运营管理与五子栈运维", "模型联网与审计", "主备大模型热切换与双模联网 0 秒加白", "支持候选模型在线拨测与主备无感热切换；支持联网「默认放行 / 严格白名单」0 秒实时切换，连通性拨测受阻内联提供「加入白名单」一键预填。", "平台管理员"],
    ["P-31", "运营管理与五子栈运维", "模型联网与审计", "全中文静态合规审计与会话图文轨迹回放", "按部门、操作人、全中文事件类型检索审计记录并导出 CSV；点击「回放会话」全屏还原提问、思考、中文工具标签与网页操作只读审计帧，全程零口令泄露。", "平台管理员"],
    ["P-32", "运营管理与五子栈运维", "五子栈集群运维", "dshctl.sh 分栈独立编排与 export/import 迁移", "支持 dshctl.sh 对 data/mirrors/llm/core/worker 五子栈独立启停升级，以及 export/import 带 SHA256 校验的全站备份与跨机恢复。", "平台运维管理员"],
]


def build_manual() -> Path:
    doc = Document()
    configure_styles(doc)
    add_cover_page(doc)

    # ==========================================================================
    # 第 1 章：产品概述与整体架构
    # ==========================================================================
    add_h1(doc, "第 1 章  产品概述与整体架构")

    add_h2(doc, "1.1 平台定位与纯底座建设边界")
    add_para(
        doc,
        "「信通千问」是面向企业内网环境自主建设的多用户智能体与数字员工平台底座。"
        "平台深度对接企业统一身份认证（ISC_SSO）与四级组织架构树，为每位获准入员工分配独立隔离的个人工作台容器"
        "（支持核心账号常驻保活与外部自动化按需唤醒），围绕日常公文拟稿、制度溯源问答、数据精算分析、演示汇报、"
        "个人多级层级资料库、Office 与 Markdown 页内可视化编辑、受控浏览器实时手登自动化及内网离线软件源供给，"
        "提供开箱即用、安全可控的一体化智能办公支撑。",
    )
    add_para(
        doc,
        "平台严格执行「纯底座收敛与垂直业务场景解耦」原则：底座集中负责实名准入、个人容器编排、唯一逻辑模型网关、"
        "纯个人层级资料库、通用 DSH 插件市场、数字员工与工坊、三合一离线软件源、受控出站代理、五子栈集群运维与静态合规审计；"
        "各类垂直业务应用（如专项督办、设备台账、业务工单等）一律按独立仓库开发打包为标准全栈 .tgz，经运营管理台免重启热挂载至获授权员工左侧栏。",
    )

    add_h2(doc, "1.2 四大一级员工工作面与四大运营治理模块")
    add_styled_table(
        doc,
        ["访问面", "一级工作面 / 模块", "核心业务职责与定位"],
        [
            ["员工个人工作台", "1. 对话工作台", "选定「通用助手」或 8 名内置岗位「数字员工」开展拟稿、核算、审校与网页采编；内置全员默认开启的「平台使用帮助」图文技能，支持 @个人资料库引用。"],
            ["员工个人工作台", "2. 个人资料库", "与个人容器工作空间无缝同源（无日期层套娃），按数字员工与双兜底目录五源自动分流归口，联动 Univer Office、MarkPilot 与差异审阅器原位编辑。"],
            ["员工个人工作台", "3. 工具箱", "在「能力广场」按组织权限启停数字员工、技能、连接器与单一清单纳管的 15 款工作台插件、检索三合一内网软件源；在「我的工坊」自建并申请共享。"],
            ["员工个人工作台", "4. 已授权业务应用", "由平台管理员上传全栈 .tgz 并按 ISC 单位/部门子树授权后，免重启自动呈现在左侧主导航栏的独立图形界面业务系统。"],
            ["独立运营管理台", "管理后台（/ops）", "面向平台管理员收敛开放「运营概览、组织与成员、应用与能力中心、模型联网与审计」四大治理模块。"],
        ],
        [3.0, 3.6, 10.0],
        font_size=9.2,
    )

    add_h2(doc, "1.3 五子栈解耦集群与五重安全基线")
    add_bullet(
        doc,
        "底层拆分为 01-data（数据库）、02-mirrors（离线软件源）、03-llm-gateway（大模型网关）、04-core（入口调度与治理台）、"
        "05-worker（工作台镜像与插件同步）五个解耦子栈，支持单机或跨主机分栈独立升级及 dshctl.sh export/import 完整性校验迁移。",
        bold_prefix="五子栈解耦与平滑迁移：",
    )
    add_bullet(
        doc,
        "每位获准入员工独享隔离容器与持久化卷，未准入账号网关双层硬拦截绝不分配容器；默认空闲超时延长至 8 小时，"
        "支持单用户「常驻保活」及服务令牌接口 POST /services/platform/api/automation/trigger 按需唤醒离线容器执行自动化任务。",
        bold_prefix="一人一容器隔离与保活唤醒：",
    )
    add_bullet(
        doc,
        "员工端隐藏繁琐的模型参数切换器，全平台对话统一走单一逻辑模型入口；后台维护主备模型在线拨测与一键无感热切换。",
        bold_prefix="唯一逻辑模型池网关：",
    )
    add_bullet(
        doc,
        "平台彻底不采集或存储任何员工密码；受控浏览器启用个人持久化会话目录，遇到登录页自动暂停并在右侧弹出实时 CDP 交互画布"
        "由员工亲手输入密码或扫码（全程零按键日志落盘），完成后一键恢复只读红框审计模式，且硬阻断反向访问管理后台。",
        bold_prefix="零密码托管与登录页暂停实时手登：",
    )
    add_bullet(
        doc,
        "内部 Verdaccio 严格锁定仅允许构建机器人凭令牌发包，对外 /npm/、/pypi/、/artifacts/ 严格只读并剥离第三方生命周期脚本与遥测；"
        "全平台 Cookie 写接口强制校验同源 Origin / Sec-Fetch-Site 防护。",
        bold_prefix="软件源写锁死与同源安全防护：",
    )

    # ==========================================================================
    # 第 2 章：角色权限与全量功能点总表
    # ==========================================================================
    add_h1(doc, "第 2 章  角色权限与全量功能点总表")

    add_h2(doc, "2.1 用户角色与权限范围矩阵")
    add_styled_table(
        doc,
        ["角色名称", "授权来源与识别条件", "核心可操作权限范围", "安全隔离边界"],
        [
            [
                "普通员工",
                "通过 ISC_SSO 实名认证，且所属组织子树或个人账号已纳入「平台准入范围」",
                "使用对话工作台、8 名内置专员与内置「平台使用帮助」技能；管理本人多级「资料库」并使用 Univer / MarkPilot / 差异审阅可视化编辑；使用受控浏览器实时手登完成网页操作；在「我的工坊」自建能力并申请上架；只读检索与组合拉取「内网软件源」并申请补包；使用已获授权的侧栏业务应用。",
                "严格仅可访问本人容器与个人资料库；左下角不显示「管理后台」，直连管理路由返回 403；个人工坊未审批能力仅本人可见。",
            ],
            [
                "平台管理员（platform-admin）",
                "在运营管理台「组织与成员」显式授予平台管理员角色（内置当前登录管理员防自撤权保护）",
                "左下角享有「管理后台」直达入口，统管 8 项核心服务健康探针、四级组织树与双模准入门禁、单用户「常驻保活」与实例配额、全栈 .tgz 业务应用热上下架、15 款插件与官方能力授权、工坊上架审核、软件源入库与缺包办结、主备模型热切、联网白名单与全中文安全审计回放。",
                "准入策略对平台管理员自动保底放行防锁死；禁止撤销自身管理员角色或停用自身账号；受控浏览器同样禁止反向访问管理后台。",
            ],
        ],
        [2.8, 3.6, 5.8, 4.4],
        font_size=8.8,
    )

    add_h2(doc, "2.2 平台底座全量功能点清单总表（P-01 ～ P-32）")
    add_styled_table(
        doc,
        ["功能编号", "一级能力域", "二级模块", "功能点名称", "功能说明与核心规则", "适用对象"],
        FEATURE_MATRIX_ROWS,
        [1.5, 2.5, 2.3, 3.0, 5.4, 1.9],
        font_size=8.3,
    )

    # ==========================================================================
    # 第 3 章：统一门户、数字员工与受控浏览器工作台
    # ==========================================================================
    add_h1(doc, "第 3 章  统一门户、数字员工与受控浏览器工作台")

    add_h2(doc, "3.1 登录准入、防抖恢复看门狗与双模外观设置（P-01 ～ P-04）")
    add_module_spec_block(
        doc,
        overview="提供企业内网统一实名门户、防抖无感续期的实例恢复看门狗、左侧四大一级工作面固定导航，以及严格收敛为「账户 + 偏好设置」两栏与「浅色 + 深色」双主题的个人设置弹窗。",
        entry="适用全体获准入员工；通过浏览器访问平台统一入口登录即达，点击左下角本人姓名打开「设置」弹窗。",
        rules=[
            ("未授权账号 403 中文受限拦截：", "未纳入平台准入范围或已停用的账号返回中文友好提示页并提供切换账号重登入口，后台绝不创建任何容器资源。"),
            ("无感剥离跳转参数与同源心跳续期：", "自动抹除地址栏 ?redirects=1 参数；每 15 秒通过实例同源 /api/dsh-web-recover/ping 无感续期会话，偶发波动连续 3 次才显示非阻塞轻量提示且恢复即隐，严禁静置误跳刷新。"),
            ("设置严格双栏与浅色/深色双外观：", "设置弹窗左栏严格仅保留「账户、偏好设置」两项；账户页展示工号与去重岗位，偏好设置外观严格仅提供「浅色 | 深色」两项，深色高对比度实时生效。"),
        ],
        steps=[
            "通过企业统一身份认证登录平台，进入「信通千问」个人工作台对话首屏；",
            "通过左侧主导航在「+ 新会话（对话）」「资料库」「工具箱」及已授权「业务应用」之间一键切换，在会话栏按员工分组查阅或二次确认删除历史会话；",
            "点击左下角个人姓名打开「设置」，在「账户」核对工号与部门岗位，在「偏好设置」切换浅色或深色外观。",
        ],
    )
    add_figure(doc, "01_access_denied_403.png", "图 3-1  未纳入准入范围账号登录返回中文 403 受限提示页（零容器资源分配）")
    add_figure(doc, "02_workbench_hero_light.png", "图 3-2  个人工作台浅色首屏、左侧纯净导航与 8 名内置岗位数字员工九宫格点将席位")
    add_figure(doc, "08_settings_appearance_two_options.png", "图 3-3  个人设置弹窗严格收敛为「账户 / 偏好设置」双栏且外观仅提供「浅色 / 深色」双选项")
    add_figure(doc, "09_workbench_dark_mode.png", "图 3-4  深色外观主题下的对话工作台首屏（高对比度语义令牌适配）")

    add_h2(doc, "3.2 数字员工透明轨迹、@资料库引用与内置「平台使用帮助」技能（P-05 ～ P-08）")
    add_module_spec_block(
        doc,
        overview="预置 8 名标杆岗位数字员工与全员默认开启的「平台使用帮助」图文技能，配合规范「思考中」状态、24×24 专员抬头、轨迹页签及输入框上方显著「当前引用」条带，实现低门槛专业协同。",
        entry="适用全体员工；位于新建会话点将页、会话顶栏「对话 | 轨迹」及底部多模态输入区。",
        rules=[
            ("专员抬头定格与成稿自动归口：", "推理过程统一显示「思考中」，每轮回复正上方固定展示 24×24 专员头像与职责副标题；生成的办公文档不裸露服务器底层路径，自动归入对应数字员工文件夹。"),
            ("内置「平台使用帮助」图文直出：", "全员默认开启 skill-platform-help，在对话中直接询问平台用法或排障问题，回复气泡内直接展示同源高清界面配图与分步指引。"),
            ("@个人资料库快捷挂载：", "在输入框键入「@」或点击底栏「资料库」按钮，即可跨个人资料库多级目录检索挂载文件至输入框正上方「当前引用」条带。"),
        ],
        steps=[
            "在新建会话页点选目标专员（如「公文拟稿专员」）或点击下方引导词发起任务，点击会话顶部「轨迹」页签可透明查阅工具调用步骤；",
            "需要咨询平台功能时，在「通用助手」直接提问（如“个人资料库怎么分类整理”），直接查看气泡内嵌实机截图指引；",
            "在输入框输入「@」检索点选个人资料库文档，核对上方「当前引用」胶囊后发送指令。",
        ],
    )
    add_figure(doc, "03_chat_employee_reply.png", "图 3-5  「公文拟稿专员」成稿回复、24×24 专员说话抬头与零路径裸露成稿归档")
    add_figure(doc, "04_chat_trajectory_tab.png", "图 3-6  会话顶部切换「轨迹」页签透明查看工具调用步骤与耗时")
    add_figure(doc, "06_help_skill_inline_images.png", "图 3-7  全员默认开启内置技能「平台使用帮助」在对话气泡内直接渲染高清实机配图")
    add_figure(doc, "12_chat_at_citation_strip.png", "图 3-8  对话输入框 @个人资料库跨多级目录挂载文档至正上方显著「当前引用」条带")

    add_h2(doc, "3.3 受控网页自动操作：持久会话与「登录页暂停 + 实时交互手登」（P-09）")
    add_module_spec_block(
        doc,
        overview="采用个人专属持久化浏览器目录与「登录页自动暂停 + 右侧实时 CDP 画布手登」机制，在不保存任何员工账号口令的前提下流畅完成需要登录认证的内网门户采集与网页协同操作。",
        entry="适用全体员工；入口为对话底栏「网页操作」开关及右侧「网页操作」实况与交互面板。",
        rules=[
            ("登录页自动暂停与实时键鼠透传：", "导航命中登录页或可见密码框时自动置为「等待人工登录」，右侧面板弹出琥珀色提示条、实时交互画布与「我已登录，继续任务」按钮；员工直接在画布中输入口令或扫码，后台全程零按键日志落盘。"),
            ("持久登录态与一键恢复只读审计：", "登录态持久保存在个人浏览器配置目录内免重复手登；点击「我已登录，继续任务」立即切回只读红框关键帧审计时间线，并在对话输入框自动填入续跑指令。"),
            ("硬阻断访问管理后台：", "受控浏览器双层门禁硬性拦截访问 /services/platform* 与 /hub/admin，严防借用会话反向操作后台。"),
        ],
        steps=[
            "点亮对话底栏「网页操作」并发送访问目标业务系统网址的指令；",
            "当右侧面板弹出「等待人工登录 · 实时交互已开启」画面时，直接在下方网页输入框亲手输入账号密码完成登录；",
            "画面进入业务主页后点击右上角绿色「我已登录，继续任务」，在对话输入框按回车即可继续执行后续提取任务。",
        ],
    )
    add_figure(doc, "16_browser_login_pause_interactive.png", "图 3-9  受控浏览器检测到登录页自动暂停并在右侧开启实时交互画布供本人亲手登录")
    add_figure(doc, "17_browser_post_login_resumed.png", "图 3-10  人工登录完成后点击「我已登录，继续任务」切回只读审计时间线并自动预填续跑指令")

    # ==========================================================================
    # 第 4 章：个人多级层级资料库与现成办公可视化编辑
    # ==========================================================================
    add_h1(doc, "第 4 章  个人多级层级资料库与现成办公可视化编辑")

    add_h2(doc, "4.1 五源分流个人多级目录树与「一键整理」（P-10 ～ P-12）")
    add_module_spec_block(
        doc,
        overview="将「资料库」与个人容器 /home/dsh/工作空间 无缝同源合一（无日期层套娃），通过五源自动分流建夹与多级目录管理，让各数字员工成稿、个人上传笔记与自建项目文件夹清晰有序。",
        entry="适用全体员工；点击工作台左侧一级导航「资料库」。",
        rules=[
            ("五源分流自动归口：", "专员对话产出归入 <数字员工名称>/，通用助手产出归入 通用助手/，对话框上传附件与资料库根级新建/上传归入 个人上传与笔记/，根目录无主散落文件归入 待整理/（自动清除 ~$*/*.tmp 锁文件）。"),
            ("手建多级目录 100% 保护：", "员工可自由创建任意深度多级业务目录（如 2026电网迎峰度冬/通信巡检台账/），定时与手动「一键整理」对员工手建目录及内部文件 100% 原样保留不动。"),
        ],
        steps=[
            "进入「资料库」，通过左侧多级目录树浏览各专员成果夹、个人上传与笔记、待整理及自建业务文件夹；",
            "点击顶栏「+ 新建文件夹」「新建文档」或「上传文件」维护多级目录资产，点击「一键整理」即时归整根目录散落文件。",
        ],
    )
    add_figure(doc, "10_library_tree_five_sources.png", "图 4-1  纯个人多级层级资料库五源目录树、多级子文件夹与「一键整理」完成提示")

    add_h2(doc, "4.2 多级全文检索、内联公式求值与现成编辑插件三剑客（P-13 ～ P-15）")
    add_module_spec_block(
        doc,
        overview="支持跨深层子目录全文分块检索高亮与页内 .xlsx 公式自动求值预览，并深度集成 dsh-univer-office、MarkPilot（dsh-markdown-editor-typora）与 dsh-file-review 三款现成 DSH 专业编辑插件。",
        entry="适用全体员工；位于资料库顶栏搜索框、文档内联预览页及工作台右侧栏编辑器页签。",
        rules=[
            ("多级全文检索与页内公式自动求值：", "顶部搜索框精准命中深层子目录正文并绿底高亮摘要；页内 .xlsx 预览自动计算 =SUM/AVERAGE/COUNT/MIN/MAX 公式确保合计行准确呈现。"),
            ("Univer Office 可视化三件套编辑：", "点击「在工作台 Univer 中深度编辑」在右侧栏打开完整中文工具栏、公式栏与可编辑电子表格网格，修改自动回写个人资料库。"),
            ("MarkPilot 全宽所见即所得与文本差异审阅：", ".md 文档在右侧栏标准页签全宽运行 MarkPilot 所见即所得编辑并实时保存（零双栏挤压、零路径裸露）；纯文本与代码配置由 dsh-file-review 提供逐行差异审阅。"),
        ],
        steps=[
            "在资料库搜索框输入正文关键词检索深层文件，点击「在对话中引用」或「工作台编辑」；",
            "点开 .xlsx 文件查看自动求值预览，点击右上角「在工作台 Univer 中深度编辑」在右侧栏修改公式与单元格；",
            "点开 .md 文档在右侧栏 MarkPilot 全宽所见即所得增补内容并按 Ctrl+S 保存落盘。",
        ],
    )
    add_figure(doc, "11_library_nested_search.png", "图 4-2  个人资料库跨多级子目录全文检索命中与正文关键词绿底高亮")
    add_figure(doc, "13_library_inline_preview.png", "图 4-3  资料库页内 .xlsx 表格预览与 =SUM(...) 汇总公式自动求值展示")
    add_figure(doc, "14_univer_office_xlsx_editor.png", "图 4-4  工作台右侧栏 dsh-univer-office 可视化电子表格中文工具栏、公式栏与可编辑网格")
    add_figure(doc, "15_markpilot_markdown_editor.png", "图 4-5  工作台右侧栏全宽 MarkPilot 所见即所得 Markdown 编辑器与实时保存状态")

    # ==========================================================================
    # 第 5 章：工具箱：能力广场、15 款精选插件与我的工坊
    # ==========================================================================
    add_h1(doc, "第 5 章  工具箱：能力广场、15 款精选插件与我的工坊")

    add_h2(doc, "5.1 能力广场与单一清单 15 款工作台插件（P-16 ～ P-18）")
    add_module_spec_block(
        doc,
        overview="由全仓唯一清单 deploy/plugins-manifest.json 驱动管理 15 款精选 DSH 工作台插件（8 款高频核心默认开启 + 7 款通用增强放入市场按需开启），消除重复造轮子与功能碰撞。",
        entry="适用全体员工；入口为左侧主导航「工具箱 → 能力广场 → 工作台插件」。",
        rules=[
            ("8 款默认开启插件：", "涵盖动态刷新会话标题、跨历史会话检索、Office 表格与文档可视化编辑（Univer）、Markdown 所见即所得编辑（MarkPilot）、文本与代码差异审阅编辑、对话内联交互图表看板（GenUI）、历史消息编辑与回滚、对话勾选导出分享长图。"),
            ("7 款按需加载市场插件：", "涵盖国标公文格式修复与修订留痕（GB/T 9704）、右侧栏 .drawio 可编辑流程图画布、敏感个人信息前置脱敏护栏、长任务后台完成浏览器提醒、长篇制度报告精读与思维导图提取、多方案并排盲选比稿、跨会话个人长期记忆。"),
            ("一键平滑重启与离线指纹自愈：", "连续勾选多项工作台插件后点击顶部提示栏「立即重启工作台生效」统一挂载，历史对话与资料库 100% 保留；平台更新插件包时自动校验 .bundle-sha256 重置锁缓存平滑升级。"),
        ],
        steps=[
            "进入「工具箱 → 能力广场 → 工作台插件」，查阅 8 款默认开启插件与 7 款按需市场插件；",
            "按岗位诉求点亮所需插件开关，点击顶部绿色提示栏「立即重启工作台生效」完成加载。",
        ],
    )
    add_figure(doc, "18_toolbox_plugins_15_market.png", "图 5-1  「能力广场 → 工作台插件」单一清单 15 款精选插件市场与一键重启生效提示条")

    add_h2(doc, "5.2 我的工坊：一句话智能生成、沙箱试运行与共享上架（P-19 ～ P-20）")
    add_module_spec_block(
        doc,
        overview="提供整页双栏防丢稿编辑器，支持一句话 AI 智能生成岗位数字员工配置、上传或在线试运行 Python 复合技能、防 SSRF 安全探活接入扩展工具连接器，并按组织范围申请共享上架。",
        entry="适用全体员工；入口为「工具箱 → 我的工坊」。",
        rules=[
            ("一句话生成岗位配置与防丢稿拦截：", "输入一句自然语言诉求点击「智能生成」即可自动填齐头像、名称、职责头衔、简介与结构化「岗位职责说明」；未保存返回自动触发离开确认。"),
            ("Python 沙箱试运行与连接器 SSRF 防护：", "技能支持上传 .md/.zip（≤ 8MB）或在线试运行脚本；连接器「测试连接」内置主机与 DNS 双层校验拦截探测内网敏感服务，鉴权密钥单向掩码落库零回显。"),
            ("强制勾选共享组织范围：", "提交「申请上架」必须显式勾选拟开放的部门或单位范围（默认本部门），经管理员审批通过后进入对应组织能力广场。"),
        ],
        steps=[
            "进入「工具箱 → 我的工坊」，新建数字员工并输入一句话岗位需求点击「智能生成」；",
            "微调职责说明与配套装备点击「保存」即刻自用，或点击「申请上架」勾选目标部门提交审批。",
        ],
    )
    add_figure(doc, "20_workshop_ai_gen_mcp.png", "图 5-2  「我的工坊」一句话智能生成岗位专员配置、即时保存与提交部门上架申请")

    # ==========================================================================
    # 第 6 章：三合一离线「内网软件与依赖源中心」
    # ==========================================================================
    add_h1(doc, "第 6 章  三合一离线「内网软件与依赖源中心」")

    add_h2(doc, "6.1 三端配源指引、主包购物车组合拉取与缺包提报闭环（P-21 ～ P-23）")
    add_module_spec_block(
        doc,
        overview="内置纯离线托管的 Python (pip) 依赖源、Node (npm) 前端包源（含官方青衡组件库 @dsh-web/ui）与四类通用驱动工具库，支持多选购物车合并安装与员工线上缺包申请。",
        entry="适用全体员工与研发人员；入口为「工具箱 → 能力广场 → 内网软件源」。",
        rules=[
            ("零外网回源与写权限锁死：", "对外 /pypi/simple/、/npm/、/artifacts/ 严格只读免密拉取，内部发包仅限构建机器人令牌，杜绝未授权篡改。"),
            ("黄金主包分层与购物车合并拉取：", "预置 35 款 Python 主包（6 类）与 12 款前端主包（5 类），默认折叠底层传递依赖；勾选多包后一键复制合并安装命令或下载依赖清单片段。"),
            ("缺包提报透明追踪：", "点击右上角「+ 申请补充新包」提交生态、包名、版本与用途直推管理后台，实时跟踪「待处理 / 已上线 / 已驳回」进度。"),
        ],
        steps=[
            "在「内网软件源」顶部选择操作系统一键复制永久配源命令；",
            "勾选所需多个主包点击「复制合并安装命令」或导出清单，缺包时点击「+ 申请补充新包」在线提报。",
        ],
    )
    add_figure(doc, "19_toolbox_mirrors_cart.png", "图 6-1  三合一离线内网软件源、三端配源指引、多选购物车合并安装与补包申请提报")

    # ==========================================================================
    # 第 7 章：运营管理后台（/ops）与五子栈集群运维
    # ==========================================================================
    add_h1(doc, "第 7 章  运营管理后台（/ops）与五子栈集群运维")

    add_h2(doc, "7.1 四大治理模块概览与全局 8 项核心服务探针（P-24）")
    add_module_spec_block(
        doc,
        overview="运营管理台收敛为「运营概览、组织与成员、应用与能力中心、模型联网与审计」四大治理模块，顶栏常驻健康状态胶囊实时探测 8 项底座核心服务响应延迟。",
        entry="适用平台管理员；点击工作台左下角「管理后台」按钮（或访问 /services/platform/ops）。",
        rules=[
            ("四大模块清晰治理：", "彻底剥离团队知识库与公共母版后台负担，聚焦人员准入保活、应用与能力授权、软件源及模型联网安全审计。"),
            ("常驻 8 项底座服务探针：", "实时探测平台治理服务、平台数据库、工作台调度中心、大模型网关、内部能力制品库、内网软件源、联网受控代理与统一身份认证毫秒级延迟。"),
        ],
        steps=[
            "由工作台左下角进入「管理后台 → 运营概览」，巡检活跃成员数、在线实例与热门数字员工排行；",
            "点击右上角「系统服务正常」胶囊展开底层服务健康巡检抽屉，核验全部核心组件绿灯在线。",
        ],
    )
    add_figure(doc, "21_ops_overview_4modules_health.png", "图 7-1  运营管理台四大治理模块收敛与全局 8 项底层核心服务健康巡检抽屉")

    add_h2(doc, "7.2 组织与成员：准入范围、单用户「常驻保活」与外部自动化唤醒（P-25 ～ P-27）")
    add_module_spec_block(
        doc,
        overview="基于 ISC 四级组织树管理平台准入范围、监控实例资源、按人员开启「常驻保活」，并通过标准自动化接口支持外部调度按需唤醒离线容器执行无头任务。",
        entry="适用平台管理员；入口为「运营管理台 → 组织与成员」及 POST /services/platform/api/automation/trigger。",
        rules=[
            ("四级树去重与单用户常驻保活：", "默认空闲超时延长至 8 小时；对重点账号点亮「常驻保活」开关后容器将跳过空闲自动回收全天候热待命，并支持顶部一键筛选常驻保活成员。"),
            ("外部自动化冷态唤醒执行：", "外部调度携带服务令牌调用 automation/trigger 时，平台自动通过 Hub 拉起未运行的获准入员工容器、执行无头任务归档至个人资料库并写入中文审计流水。"),
        ],
        steps=[
            "在「组织与成员 → 成员与实例」按四级组织树筛选成员，按需切换「常驻保活」开关、调整管理员角色或回收异常实例；",
            "在「平台准入范围」维护授权组织子树与跨单位特批个人白名单，在「运行配额」核定单容器计算与空闲回收阈值。",
        ],
    )
    add_figure(doc, "22_ops_users_keep_alive.png", "图 7-2  「组织与成员」ISC 四级组织树去重统计、岗位后缀去重与单用户「常驻保活」开关")

    add_h2(doc, "7.3 应用与能力中心：全栈 .tgz 热接入、软件源办结与上架审核（P-28 ～ P-29）")
    add_module_spec_block(
        doc,
        overview="统一承载独立业务场景全栈 .tgz 免重启热上下架、官方能力发布、15 款工作台插件组织授权、内网软件源入库与缺包办结，以及员工工坊上架审核。",
        entry="适用平台管理员；入口为「运营管理台 → 应用与能力中心」。",
        rules=[
            ("正规插件化业务场景热接入：", "上传业务场景全栈 .tgz 自动构建启动隔离容器 dsh-app-*，勾选授权组织后在线员工左侧栏免重启自动挂出入口，下架即时回收容器。"),
            ("缺包办结与工坊逐字审批：", "在「内网软件源 → 缺包需求」一键标记已上线；在「审核与合规巡检」逐字核查员工待审能力详情并执行批准、退回或违规封禁。"),
        ],
        steps=[
            "接入垂直业务场景时，点击右上角「上传能力包 (.tgz)」并配置组织授权范围与查阅实名运行日志；",
            "切至「内网软件源」办结员工缺包单，切至「审核与合规巡检」审批员工共享上架申请。",
        ],
    )
    add_figure(doc, "23_ops_catalog_mirrors_review.png", "图 7-3  「应用与能力中心」内网软件源缺包上线办结与员工工坊上架申请审批闭环")

    add_h2(doc, "7.4 模型主备热切、双模联网 0 秒切换、全中文审计与五子栈运维（P-30 ～ P-32）")
    add_module_spec_block(
        doc,
        overview="集中管控唯一逻辑模型通道主备热切换、出站联网「默认放行 / 严格白名单」0 秒切换、全中文语义安全审计与会话轨迹回放，以及五子栈集群分栈升级与导出导入迁移。",
        entry="适用平台管理员与集群运维人员；入口为「运营管理台 → 模型、联网与审计」及 deploy/dshctl.sh。",
        rules=[
            ("双模联网 0 秒实时切换：", "「默认放行模式」与「严格白名单模式」一键切换所有在线实例 0 秒生效，拨测受阻内联提供「加入白名单」一键预填。"),
            ("全中文安全审计与会话图文回放：", "所有操作（含变更实例常驻保活、触发外部自动唤醒、访问目标网页等）全量采用规范中文事件标签并支持导出 CSV 与全屏会话轨迹回放。"),
            ("五子栈 dshctl.sh 编排与备份迁移：", "通过 ./dshctl.sh up [data|mirrors|llm|core|worker] 分栈独立升级，通过 ./dshctl.sh export/import 执行 SHA256 完整性校验跨机恢复。"),
        ],
        steps=[
            "在「大模型网关」在线拨测并维护主备热切，在「联网访问控制」配置联网模式与域名规则；",
            "在「安全审计回放」按部门与中文事件类型检索记录，或点击「回放会话」核查完整对话与网页审计帧；",
            "运维变更时使用 deploy/dshctl.sh 按子栈平滑重启更新或导出全站迁移归档包。",
        ],
    )
    add_figure(doc, "24_ops_model_egress_audit.png", "图 7-4  「模型、联网与审计」全中文安全事件流水与双模联网管控 0 秒即时切换")
    add_figure(doc, "24b_ops_session_replay_drawer.png", "图 7-5  「安全审计回放」对话提问、思考过程与中文工具调用轨迹全屏回放抽屉")

    OUTPUT_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(OUTPUT_DOCX))
    return OUTPUT_DOCX


def verify_docx(path: Path):
    doc = Document(str(path))
    n_paras = len(doc.paragraphs)
    n_tables = len(doc.tables)
    blips = doc.element.xpath(".//*[local-name()='blip']")
    n_images = len(blips)
    print(
        f"[OK] Generated {path} ({path.stat().st_size:,} bytes) | "
        f"paragraphs={n_paras}, tables={n_tables}, embedded_images={n_images}"
    )
    assert n_images >= 18, f"Expected >= 18 embedded images, got {n_images}"


if __name__ == "__main__":
    out = build_manual()
    verify_docx(out)
