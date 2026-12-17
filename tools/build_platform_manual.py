#!/usr/bin/env python3
"""生成正式上线版《「渝电小信」人工智能平台底座 · 系统功能与操作说明书》（docs/DSH平台操作手册.docx）。

与 docs/manual.md 保持 100% 单一事实对齐：
- 四大一级员工工作面 + 七大无编号扁平运营管理面板 + 五子栈跨节点集群；
- 全能「通用助手」+ 按需扩展开发助手 + 9 项正交内置技能 + 4 款官方开源本地连接器 + 「极速（默认关思考 + PTC 并发）| 思考」双档路由；
- 工具箱单层五类（业务应用 | 数字员工 | 技能 | MCP 连接器 | 工作台插件）+ 开发者中心与 15 款纯离线工作台插件（13 款通用与平台基础默认开启 + 2 款思维导图按需开启）；
- 纯个人多级层级资料库（49 套公文字库、.ofd 原生预览转换、7 天回收站、去水印 Univer 预览即编辑自动回存）；
- 零组织树强耦合按人员精准授权（public / assigned）+ 双表 Excel 批量导入 + 管理员原生轨迹只读巡检；
- 零密码托管 + 受控浏览器持久会话与登录页暂停实时交互手登自动续跑；
- 单用户常驻保活（keep_alive）+ 双向流式开放公共能力网关（agent/llm/decision/doc/library/idp/automation/vision/speech）；
- 实机截图统一从 DSH_PLATFORM_SHOTS_DIR 环境变量或仓内 deploy/platform/assets/help/ 解析，零本机会话绝对路径硬编码。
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
HELP_ASSETS_DIR = REPO / "deploy" / "platform" / "assets" / "help"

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
    custom_dir = os.environ.get("DSH_PLATFORM_SHOTS_DIR", "").strip()
    candidates: list[Path] = []
    if custom_dir:
        candidates.append(Path(custom_dir) / filename)
    candidates.append(HELP_ASSETS_DIR / filename)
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
        hdr_p.add_run("「渝电小信」人工智能平台底座 · 系统功能与操作说明书（正式版）"),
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
    set_run_font(title_p.add_run("「渝电小信」人工智能平台底座"), size=25, bold=True, color=RGB_DARK)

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
            "本说明书全面阐述「渝电小信」平台底座的五子栈解耦架构、青衡 2.0 视觉规范、按人员精准授权模型、"
            "「极速（默认关思考 + PTC 并发）| 思考」双档路由与非生成式快速判断服务、32 项标准功能点清单，以及全能通用助手与场景数字员工、"
            "8 项默认通用内置技能、4 款官方开源本地连接器、纯个人多级资料库（49 套公文字库、.ofd 原生预览转换、Univer 在线编辑与回收站）、"
            "工具箱单层五类与开发者中心（含 15 款纯离线插件）、宿主原生语音转文字与记录会议、管理员原生轨迹只读巡检与集群运维规程。"
        ),
        size=10.5,
        color=RGB_MUTED,
    )

    meta_rows = [
        ("文档名称", "《「渝电小信」人工智能平台底座 · 系统功能与操作说明书》"),
        ("文档版本", "V3.2 正式上线版（青衡 2.0 · 动态双档路由 · 15 款纯离线插件 · 统一国网公文引擎版）"),
        ("适用对象", "全体内网获准入员工、研发与数据分析骨干、平台运营与集群运维管理员"),
        ("覆盖范围", "统一门户与双档智能对话 · 个人资料库（49 字库 + .ofd + Univer）· 工具箱单层五类与 15 款离线插件 · 七面板运营管理台"),
        ("安全基线", "ISC_SSO 实名准入 · 零组织树强耦合按人授权 · 零密码托管实时手登 · 原生轨迹服务端 403 只读巡检"),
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
    ["P-01", "统一门户与实例稳定性", "登录准入与主导航", "ISC 统一单点登录与人员精准准入", "对接企业统一身份认证（ISC_SSO）与人员登录开关（零依赖组织树），全站挂载「渝电小信」几何矢量徽标；未授权账号返回中文 403 受限页，零容器分配。", "全体用户"],
    ["P-02", "统一门户与实例稳定性", "登录准入与主导航", "防抖无感恢复看门狗与参数净空", "进入工作台自动剥离 ?redirects=1 参数；每 15 秒经实例同源轻量心跳口无感续期代理会话，连续 3 次抖动方提示非阻塞胶囊且恢复即隐。", "全体用户"],
    ["P-03", "统一门户与实例稳定性", "登录准入与主导航", "四大固定主导航与历史会话分组折叠管理", "左栏固定呈现「对话、资料库、定时任务、工具箱、已授权业务应用」；已发言会话支持「按员工 / 按时间」分组且默认展示前 3 条（下方 ··· 按需展开全部并可收起）、重命名、归档与二次确认删除。", "普通员工 / 管理员"],
    ["P-04", "统一门户与实例稳定性", "个人设置与双主题", "设置严格双栏、双模外观与对话可视化卡片偏好", "「设置」弹窗左侧严格锁定为「账户、偏好设置」两栏；外观仅提供「浅色 | 深色」两项，并收纳「对话可视化卡片」（全量/标准/精简/关闭，默认标准）。", "全体用户"],
    ["P-05", "智能对话与受控浏览器", "数字员工点将台", "全能通用助手与已授权场景数字员工", "默认由全能「通用助手」承接通用办公任务，同时展示已授权的场景数字员工与按需开启的扩展开发助手；点选专员自动预挂绑定技能与连接器。", "普通员工 / 管理员"],
    ["P-06", "智能对话与受控浏览器", "数字员工点将台", "每轮回复专员抬头与透明执行轨迹", "首条消息发出后锁定本会话主责专员，每轮回复正上方展示 24×24 单字岗位头像、名称与职责副标题；顶栏支持「对话 | 轨迹」查阅工具记录。", "普通员工 / 管理员"],
    ["P-07", "智能对话与受控浏览器", "默认技能与连接器", "8 项通用内置技能与 4 款官方本地连接器默认开启", "全员默认开启平台使用帮助、国网材料写作、国网公文排版与合稿引擎、Excel 双表对账、PDF 抽表拆并、高清中文统计图、内网邮箱与多模态快速决策指南等 8 项技能，及 4 款本地连接器。", "全体用户"],
    ["P-08", "智能对话与受控浏览器", "对话输入栏与分层语音", "折叠极速/思考胶囊、场景胶囊、原生语音转文字与记录会议", "底栏左侧提供「极速 › / 思考 ›」折叠菜单，中部提供场景快捷胶囊与「更多」菜单，右下角紧邻发送键挂载宿主原生语音转文字，并与「记录会议」独立抽屉解耦。", "普通员工 / 管理员"],
    ["P-09", "智能对话与受控浏览器", "受控网页自动操作", "持久登录目录与登录页暂停实时手登自动续跑", "启用个人容器持久化浏览器目录；命中登录页或密码框时自动暂停并在右侧弹出实时 CDP 交互画布由本人输入口令或扫码，点「我已登录，继续任务」自动续跑。", "普通员工 / 管理员"],
    ["P-10", "个人资料库与文档", "同源全开放架构", "资料库与工作空间实时同源且正常文件全开放", "「资料库」直接映射个人容器 /home/dsh/工作空间 真实目录树（无 YYYY-MM 日期层），工作空间内一切正常文件（含 AGENTS.md、.log）全开放访问。", "普通员工 / 管理员"],
    ["P-11", "个人资料库与文档", "按需懒建与空目录清理", "按需懒建专属目录与自动清理退役空目录", "启动与同步阶段不预建空数字员工目录，首次实际保存/上传/整理时再按需创建专属目录与 个人上传与笔记/、待整理/，自动清理已退役 0 文件空系统目录，100% 保护含文件与手建目录。", "普通员工 / 管理员"],
    ["P-12", "个人资料库与文档", "多级目录文件管理", "无限层级子目录、跨夹移动与「一键整理」", "左侧目录树支持新建任意深度多级文件夹、展开折叠、重命名、跨目录移动、批量上传、下载、顶栏「基于全库提问」及「一键整理」。", "普通员工 / 管理员"],
    ["P-13", "个人资料库与文档", "检索与安全下载", "多级子目录全文分块检索与安全沙箱隔离", "顶部搜索框跨任意嵌套子目录按文件名与正文检索并绿底高亮片段；.html / .svg 强制附件下载并附 nosniff 防止跨站脚本风险。", "普通员工 / 管理员"],
    ["P-14", "个人资料库与文档", "Univer 在线直编一体", "去水印同源版 dsh-univer-office 在线直编 Word/Excel 并自动回存", "停用内核旧办公组件，由 dsh-univer-office@0.6.2 默认接管 .docx/.xlsx/.csv/.tsv/.univer，点开即满幅零水印在线编辑并自动防抖回写原文件。", "普通员工 / 管理员"],
    ["P-15", "个人资料库与文档", "高清版式逐页预览", ".pptx/.pdf/.ofd 与旧版 Office 高清逐页预览及一键转新版", "点击 .pptx/.pdf/.ofd 及旧版 .doc/.xls/.ppt 呈现含印章与国标字体的高清逐页版式预览（旧版 .doc/.xls 支持一键转为新版在线编辑）。", "普通员工 / 管理员"],
    ["P-16", "工具箱与开发者中心", "单层五类用建合一", "「业务应用 | 数字员工 | 技能 | MCP 连接器 | 工作台插件」单层五类 + 开发者中心", "全五类与 /ops 能力目录同构且均支持个人上传/创建自用与申报共享；开发者中心集中承载开放接口、软件源与 8 项扩展自测。", "普通员工 / 管理员"],
    ["P-17", "工具箱与开发者中心", "15 款纯离线插件矩阵", "13 款高价值纯离线通用办公与平台基础插件默认开启", "由 deploy/plugins-manifest.json 驱动，默认开启 dsh-univer-office、dsh-ppt、dsh-kill-ai-slop、dsh-sgcc-sso-auth、meow-memory、dsh-ask-selection、dsh-md-plus、dsh-genui、@showin2333/dsh-plugin-share-image、动态标题、跨会话检索、消息回滚、中文思考与过程语言锁定（dsh-language-guard）13 款插件（原公文与合稿插件已统一收敛至唯一 skill-sgcc-word 引擎）。", "普通员工 / 管理员"],
    ["P-18", "工具箱与开发者中心", "15 款纯离线插件矩阵", "2 款思维导图按需插件与侧挂视频手册展陈", "思维导图右侧栏查看编辑（@jeffreylong/dsh-mindmap）与思维导图转台账（dsh-xmind-excel）2 款插件按需启用；详情抽屉支持 HTTP 206 视频演示与手册下载。", "普通员工 / 管理员"],
    ["P-19", "工具箱与我的工坊", "我的工坊", "一句话 AI 生成配置与双栏防丢稿编辑", "输入一句自然语言岗位需求自动生成单字头像、名称、头衔简介、结构化「岗位职责说明」与推荐装备；双栏整页编辑器具备未保存离开确认拦截。", "普通员工 / 管理员"],
    ["P-20", "工具箱与我的工坊", "我的工坊", "三态技能沙箱试运行、连接器探活与上架申请", "支持上传纯规范 .md、模板资料 .zip 或复合脚本技能包在线沙箱试运行；连接器探活内置 SSRF 防护与密钥单向掩码；支持按 public 或 assigned 申报上架。", "普通员工 / 管理员"],
    ["P-21", "内网软件与依赖源中心", "折叠说明与只读管控", "默认折叠「接入说明」、IP:Port 覆盖与三端直连", "工具栏提供默认折叠的「接入说明」按钮复制本机配源命令（支持 DSH_MIRROR_PUBLIC_ORIGIN 固定 IP:Port）；对外 /pypi/simple/、/npm/、/artifacts/ 严格只读。", "全体员工 / 研发人员"],
    ["P-22", "内网软件与依赖源中心", "Python 与 Node 源", "41 款 Python 主包与 16 款 Node 黄金主包分类检索", "预置 41 款 Python 黄金主包与 16 款前端及宿主文档黄金主包（含 @dsh-web/ui、jszip、@xmldom/xmldom、pdfjs-dist、@napi-rs/canvas、sharp），默认折叠底层传递依赖并隔离平台内部包。", "全体员工 / 研发人员"],
    ["P-23", "内网软件与依赖源中心", "组合拉取与缺包闭环", "购物车多选合并命令、四类驱动与申请补包", "支持勾选多包一键复制合并安装命令、导出依赖清单片段；独立托管四类离线驱动直链下载，并提供「+ 申请补充新包」提报追踪。", "全体员工 / 研发人员"],
    ["P-24", "运营管理与五子栈运维", "运行总览与健康探针", "七大扁平治理面板（运行总览/服务与模型/路由与编排/能力目录/人员与权限/操作审计/运维与安全）", "运营管理台采用无编号七大扁平导航直达；右上角常驻「系统服务正常」胶囊，支持 7/30/90 天活跃趋势、双表去重成效与三 Sheet .xlsx 报表导出及一键回收闲置实例。", "平台管理员"],
    ["P-25", "运营管理与五子栈运维", "人员与权限治理", "以用户为中心的准入、按人能力勾选与 Excel 导入", "零依赖组织架构树，按人员管理登录准入与 assigned 能力授权（支持双表 Excel 批量导入与 0ms 缓存驱逐），锁定当前管理员自身撤权与停用按钮。", "平台管理员"],
    ["P-26", "运营管理与五子栈运维", "保活与热实例池", "单用户「常驻保活」开关、24h 保留与热实例预热池", "单实例默认 4g 内存与 24 小时空闲保留，后台自动预拉起热实例池实现登录秒进；重点账号可开启「常驻保活」跳过空闲回收。", "平台管理员"],
    ["P-27", "运营管理与五子栈运维", "服务与模型 / 网关", "4 要素 HTTP 基础引擎、双向能力联动胶囊、一键转 MCP 与原生调试", "在「服务与模型 → HTTP 服务与基础引擎」配置 vision（复用对话模型或独立 OCR）、speech、decision (Jev)、image、embedding 及自定义服务，展示支撑能力反向跳转胶囊与一键转 MCP。", "平台管理员 / 外部调用方"],
    ["P-28", "运营管理与五子栈运维", "能力目录治理", "行业标准接入分流（应用/插件 .tgz · 技能 .zip/.md · MCP 2025-03-26）与 8 项离线预检", "业务应用与工作台插件经 8 项预检后导 .tgz 并托管容器；技能遵循 agentskills.io 多目录在线编辑与 .zip/.md 导入导出；MCP 连接器支持 Streamable HTTP、SSE、stdio 与 OpenAPI 转 MCP。", "平台管理员"],
    ["P-29", "运营管理与五子栈运维", "能力目录治理", "统一「配置与展陈」、依赖引擎联动与除 4 项核心底座外全品类真下架", "合并编辑与展陈为单一抽屉（随包专员核心绑定只读锁定），列表显示依赖 HTTP 引擎实时健康胶囊；除通用助手、Univer 办公套件、演示文稿工作台、平台使用帮助外，其余内置及扩展项均支持真实下架且不自动复活。", "平台管理员"],
    ["P-30", "运营管理与五子栈运维", "路由与编排 / 围栏", "5 要素大模型直连、极速/思考双档、TypeSafe Jev 路由、分权密钥与联网围栏", "5 要素极简直连多实例模型节点（支持每实例独立密钥），在「路由与编排」配置极速/思考负载均衡、System-One 前置自动升档、签发 ak-* 密钥及「运维与安全」0 秒切联网白名单。", "平台管理员"],
    ["P-31", "运营管理与五子栈运维", "运维监控与巡检", "免 SSH 日志诊断、问题反馈闭环与跨实例原生轨迹只读巡检", "在「运维与安全」直接处理反馈工单、查看容器日志与管理内网软件源；在「操作审计」一键直达原生「轨迹」页签（front-proxy 服务端 403 硬拦截写操作）。", "平台管理员"],
    ["P-32", "运营管理与五子栈运维", "五子栈跨节点集群运维", "5×16C/32G 跨节点分栈编排、DSH_DOCKER_HOSTS 调度与逻辑备份恢复", "直接采用 5 节点跨机分栈生产部署（主控块盘 / 文档池 / 3×Worker 隔离池），配套 ./dshctl.sh doctor / export / import 与 /ops 一键下载逻辑数据备份包。", "平台运维管理员"],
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
        "「渝电小信」是面向企业内网环境自主建设的多用户智能体与数字员工平台底座。"
        "平台深度对接企业统一身份认证（ISC_SSO），支持零组织树强耦合的按人员精准授权与 Excel 批量导入，配备青衡 2.0 现代几何矢量品牌徽标，"
        "为每位获准入员工分配独立隔离的个人工作台容器（支持热实例预拉起秒进、重点账号常驻保活与外部自动化唤醒/会话恢复），"
        "围绕「极速（默认关思考 + PTC 并发）| 思考」双档智能对话、表格对账核算、公文与 PPT 成稿、智能会议纪要、"
        "个人多级层级资料库（49 套公文字库、.ofd 原生预览转换、7 天回收站）、内网去水印同源版 dsh-univer-office 全功能办公文档在线编辑、"
        "受控浏览器实时手登自动化与三合一离线软件源，提供开箱即用、安全可控的一体化智能办公支撑。",
    )
    add_para(
        doc,
        "平台严格执行「纯底座收敛与垂直业务场景解耦」原则：底座集中负责实名准入、个人容器编排、唯一逻辑模型网关、"
        "纯个人层级资料库、通用能力默认就绪矩阵（全能「通用助手」+ 8 项默认开启的通用内置技能 + 4 款官方开源本地连接器 + "
        "15 款纯离线工作台插件［13 默认开启 + 2 按需开启］）、工具箱单层五类与开发者中心、受控出站代理、五子栈集群运维与原生轨迹只读巡检审计；"
        "各类垂直业务应用一律按独立仓库打包为标准全栈 .tgz，经运营管理台 8 项离线与容器形态预检后热挂载至获授权员工左侧栏。",
    )

    add_h2(doc, "1.2 四大一级员工工作面与七大扁平运营治理面板")
    add_styled_table(
        doc,
        ["访问面", "一级工作面 / 模块", "核心业务职责与定位"],
        [
            ["员工个人工作台", "1. 对话工作台", "默认由全能「通用助手」承接日常问答、材料成稿、双表对账、PDF 抽表与内网邮件，并展示已授权的场景数字员工；底栏左侧提供「极速 › / 思考 ›」切换，中部提供高频场景胶囊与「更多」菜单，右下角提供宿主原生语音转文字。"],
            ["员工个人工作台", "2. 资料库（与工作空间同源）", "直接映射个人容器工作空间（正常文件全开放、7 天回收站），首次落盘或整理时按需懒创建目录并自动清理已退役 0 文件空系统目录；点击 .docx/.xlsx 直开 Univer 在线编辑，.pptx/.ofd/.pdf 呈现高清逐页版式预览。"],
            ["员工个人工作台", "3. 工具箱", "单层五类用建合一：统一管理「业务应用 | 数字员工 | 技能 | MCP 连接器 | 工作台插件」，支持全五类个人自建/上传试用与申报上架；右上角「开发者中心」查阅开放接口手册、内网离线软件源与 8 项扩展包自测。"],
            ["员工个人工作台", "4. 已授权业务应用", "由平台管理员经唯一「导入标准包 (.tgz)」上传并按人员勾选或 Excel 批量导入授权后，免重启自动呈现在左侧主导航栏的独立图形界面业务系统。"],
            ["独立运营管理台", "运营管理台（/ops · 七面板）", "面向平台管理员收敛开放「运行总览、服务与模型、路由与编排、能力目录、人员与权限、操作审计、运维与安全」七大无编号扁平治理面板。"],
        ],
        [3.0, 3.6, 10.0],
        font_size=9.2,
    )

    add_h2(doc, "1.3 五子栈解耦集群与五重安全基线")
    add_bullet(
        doc,
        "底层拆分为 01-data（数据库）、02-mirrors（离线软件源）、03-llm-gateway（大模型网关）、04-core（入口调度与治理台，支持远程 Worker 跨机回连寻址）、"
        "05-worker（工作台镜像与插件同步）五个解耦子栈，支持 dshctl.sh 分栈独立升级及 CLI / 网页端一键逻辑数据备份导出迁移。",
        bold_prefix="五子栈解耦与跨机寻址迁移：",
    )
    add_bullet(
        doc,
        "每位获准入员工独享隔离容器与持久化卷，未准入账号网关双层硬拦截绝不分配容器；单实例默认 4g 内存与 24 小时空闲保留，"
        "配合热实例预拉起池实现登录秒进，支持单用户「常驻保活」及分权 ak-... 密钥调用 /api/open/v1/agent/chat 无损唤醒与续跑会话。",
        bold_prefix="一人一容器隔离与保活续跑唤醒：",
    )
    add_bullet(
        doc,
        "员工端隐藏底层模型名称切换器，全平台对话统一提供「极速（默认关思考 + PTC 并发）| 思考」两档；后台维护多节点会话前缀粘滞模型路由池与思考协议方言热切。",
        bold_prefix="唯一逻辑模型池网关：",
    )
    add_bullet(
        doc,
        "平台彻底不采集或存储任何员工密码；受控浏览器启用个人持久化会话目录，遇到登录页自动暂停并在右侧弹出实时 CDP 交互画布"
        "由员工亲手输入密码或扫码（全程零按键日志落盘），完成后点「我已登录，继续任务」恢复只读红框审计并自动续跑，且硬阻断反向访问运营管理台。",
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
                "通过 ISC_SSO 实名认证，且个人账号已开启平台登录准入",
                "使用对话工作台、全能「通用助手」、8 项默认开启通用技能、4 款官方本地连接器及 15 款纯离线工作台插件（13 默认 + 2 按需）；使用内网去水印同源版 dsh-univer-office 在线编辑办公文档并在个人多级「资料库」开展文件管理、7 天回收站与高清版式预览；使用受控浏览器实时手登；在「我的工坊」自建能力并申报共享；在「开发者中心」查阅开放接口与离线软件源；使用已获授权的侧栏业务应用。",
                "严格仅可访问本人容器与个人资料库；左下角不显示「运营管理台」，直连管理路由返回 403；个人工坊未审批能力仅本人可见。",
            ],
            [
                "平台管理员（platform-admin）",
                "在运营管理台「人员与权限」显式授予平台管理员角色（内置防自撤权保护）",
                "左下角享有「运营管理台」直达入口，统管七大无编号扁平治理面板：运行总览、服务与模型（5 要素大模型、4 要素 HTTP/基础引擎、vision 复用/OCR 内联切换、支撑能力胶囊与转 MCP）、路由与编排（极速/思考池、TypeSafe Jev 前置路由、ak-* 密钥与网关限流）、能力目录（行业标准分流、统一配置与展陈、除 3 项核心能力外全品类真下架）、人员与权限（Excel 导入、常驻保活）、操作审计（原生轨迹只读巡检）及运维与安全。",
                "准入策略对平台管理员自动保底放行防锁死；禁止撤销自身管理员角色或停用自身账号；跨实例巡检由 front-proxy 服务端 403 硬阻断一切写操作。",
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
    # 第 3 章：统一门户、通用助手与受控浏览器工作台
    # ==========================================================================
    add_h1(doc, "第 3 章  统一门户、全能通用助手与受控浏览器工作台")

    add_h2(doc, "3.1 统一认证门户、防抖恢复看门狗与双模外观设置（P-01 ～ P-04）")
    add_module_spec_block(
        doc,
        overview="提供挂有「渝电小信」几何矢量徽标的企业统一单点登录门户、防抖无感续期的实例看门狗、左侧四大固定主导航，以及严格收敛为「账户 + 偏好设置」双栏与「浅色 + 深色」双主题的设置弹窗。",
        entry="适用全体获准入员工；通过浏览器访问平台统一入口经 ISC_SSO 单点登录即达，点击左下角本人姓名打开「设置」弹窗。",
        rules=[
            ("未授权账号 403 中文受限拦截：", "未开启平台准入或已停用的账号返回中文友好提示页并提供切换账号重登入口，后台绝不创建任何容器资源。"),
            ("无感剥离跳转参数与同源心跳续期：", "自动抹除地址栏 ?redirects=1 参数；每 15 秒通过实例同源 /api/dsh-web-recover/ping 无感续期会话，杜绝静置误刷。"),
            ("设置严格双栏、双模外观与对话可视化偏好：", "设置弹窗左栏严格仅保留「账户、偏好设置」两项；外观仅提供「浅色 | 深色」两项，并收纳「对话可视化卡片」（全量 / 标准 / 精简 / 关闭，默认标准），输入框零冗余按钮。"),
        ],
        steps=[
            "通过企业统一身份认证登录「渝电小信」个人工作台首屏；",
            "通过左侧主导航在「+ 新会话」「资料库」「工具箱」及已授权「业务应用」之间一键切换；",
            "点击左下角个人姓名打开「设置」，核对实名工号与岗位或在「偏好设置」切换浅色/深色外观与对话可视化卡片档位。",
        ],
    )
    add_figure(doc, "11_sso_login_cq_logo.png", "图 3-1  「渝电小信」统一身份认证（ISC_SSO）单点登录入口")
    add_figure(doc, "01_home_hero_and_nav.png", "图 3-2  个人工作台浅色首屏、左侧纯净导航与数字员工点将席位")
    add_figure(doc, "20_settings_appearance_two_options.png", "图 3-3  个人设置弹窗严格收敛为「账户 / 偏好设置」双栏，支持浅色/深色外观与对话可视化卡片档位")
    add_figure(doc, "21_workbench_dark_mode.png", "图 3-4  深色外观主题下的对话工作台视图（青衡高对比度语义令牌适配）")

    add_h2(doc, "3.2 统一通用助手、8 项默认通用技能与分层语音交互（P-05 ～ P-08）")
    add_module_spec_block(
        doc,
        overview="全员默认就绪全能「通用助手」、8 项默认开启的确定性通用技能与 4 款官方开源本地连接器，支持加载独立业务包随包场景专员，并将右下角宿主原生语音转文字与独立「记录会议」场景抽屉清晰分层解耦。",
        entry="适用全体员工；位于新建会话页、会话顶栏「对话 | 轨迹」及底部多模态输入区。",
        rules=[
            ("统一通用助手与场景专员自动武装：", "日常任务默认由通用助手处理；点选已授权场景专员自动预挂其绑定的脚本技能与连接器。"),
            ("8 项默认通用技能与 4 款本地连接器就绪：", "默认开启平台使用帮助、国网材料写作、国网公文排版与合稿引擎、Excel 双表对账、PDF 抽表、高清中文统计图、内网邮箱与多模态快速决策指南等 8 项技能，及 4 款官方本地连接器。"),
            ("宿主原生语音转文字、记录会议与三级资料库引用：", "点击右下角原生语音输入按钮可将语音口述转文字直接填入输入框；点击场景胶囊「记录会议」支持 30 秒分片防丢长录音与声纹分离纪要；通过「更多 → 引用个人资料库」选择全量库/文件夹/多文件。"),
        ],
        steps=[
            "在新建会话页直接使用通用助手，或点选已授权场景数字员工带入引导词；",
            "通过场景胶囊挂载写作/PPT/数据分析/记录会议技能，或使用右下角原生语音转文字快速输入；",
            "遇到平台功能疑问时直接向助手提问，通过内置「平台使用帮助」技能获取实机截图指引。",
        ],
    )
    add_figure(doc, "12_preset_auto_arms_tools.png", "图 3-5  点选已授权数字员工自动切换专属引导词并在输入框上方预挂绑定技能与连接器")
    add_figure(doc, "02_chat_citation_and_tools.png", "图 3-6  对话底栏「资料库」支持全量个人资料库 / 文件夹 / 多文件三级问答范围挂载")

    add_h2(doc, "3.3 受控网页自动操作：持久会话与「登录页暂停 + 实时交互手登」（P-09）")
    add_module_spec_block(
        doc,
        overview="采用个人专属持久化浏览器目录与「登录页自动暂停 + 右侧实时 CDP 画布手登」机制，在不保存任何员工账号口令的前提下安全完成需登录认证的内网门户采编与巡检。",
        entry="适用全体员工；入口为对话底栏「网页操作」开关及右侧「网页操作」实况与交互面板。",
        rules=[
            ("登录页自动暂停与实时键鼠透传：", "导航命中登录页或可见密码框时自动置为「等待人工登录」，右侧弹出实时交互画布与「我已登录，继续任务」按钮；员工直接在画布中输入口令或扫码，后台全程零按键日志落盘。"),
            ("持久登录态与一键自动发送续跑：", "登录态持久保存在个人浏览器配置目录内免重复手登；点击「我已登录，继续任务」立即切回只读红框审计模式并自动发送续跑指令。"),
            ("硬阻断访问运营管理台：", "受控浏览器双层门禁硬性拦截访问 /services/platform* 与 /hub/admin。"),
        ],
        steps=[
            "点亮对话底栏「网页操作」并发送访问目标业务系统网址的指令；",
            "当右侧面板弹出「等待人工登录 · 实时交互已开启」画面时，直接在下方网页输入框亲手输入账号密码完成登录；",
            "画面进入业务主页后点击右上角绿色「我已登录，继续任务」，数字员工即自动继续执行后续任务。",
        ],
    )
    add_figure(doc, "06_browser_login_pause_handoff.png", "图 3-7  受控浏览器检测到登录页自动暂停并在右侧开启实时交互画布供本人亲手登录")
    add_figure(doc, "22_browser_post_login_resumed.png", "图 3-8  人工登录完成后点击「我已登录，继续任务」切回只读审计时间线并自动发送续跑")

    # ==========================================================================
    # 第 4 章：个人多级层级资料库、Univer 在线编辑与原生预览
    # ==========================================================================
    add_h1(doc, "第 4 章  个人多级层级资料库、Univer 在线编辑与原生预览")

    add_h2(doc, "4.1 按需懒建目录、自动清理退役空目录与工作空间全开放（P-10 ～ P-12）")
    add_module_spec_block(
        doc,
        overview="「资料库」直接映射个人容器 /home/dsh/工作空间（无日期层套娃，工作空间内一切正常文件全开放访问），目录按需懒创建不预先铺设空文件夹，并自动清理已退役 0 文件空系统目录，聚焦纯净文件管理、全文检索与三级问答引用。",
        entry="适用全体员工；点击工作台左侧一级导航「资料库」。",
        rules=[
            ("按需懒建目录与五源归口：", "首次实际生成、上传或一键整理时再按需创建 <数字员工中文名称>/、通用助手/、个人上传与笔记/ 或 待整理/，自动清理已退役 0 文件空系统目录。"),
            ("工作空间全开放与手建目录 100% 保护：", "工作空间内一切正常文件（含 AGENTS.md、.log 等）均可正常访问下载与引用；员工手建任意深度业务目录（即使为空）受最高优先级保护永不误删。"),
        ],
        steps=[
            "进入「资料库」，通过左侧目录树浏览各已启用数字员工专属文件夹、个人上传与笔记、待整理及自建多级文件夹；",
            "点击顶栏「+ 新建文件夹」「上传文件」「基于全库提问」或「一键整理」，对任意文件执行打开、下载、移动、重命名或删除。",
        ],
    )
    add_figure(doc, "03_library_personal_space.png", "图 4-1  个人多级层级资料库目录树、五源归口与顶栏快捷操作")

    add_h2(doc, "4.2 多级全文检索、Univer 在线直编与 PPT/OFD/PDF 高清版式预览（P-13 ～ P-15）")
    add_module_spec_block(
        doc,
        overview="支持跨深层子目录全文分块检索高亮；已彻底下线资料库自研编辑器与内核冗余旧办公组件，.docx/.xlsx/.csv/.tsv/.univer 默认由去水印同源版 dsh-univer-office@0.6.2 在线直编并自动防抖回写原文件，.pptx/.pdf/.ofd 及旧版 Office 走高清逐页版式预览。",
        entry="适用全体员工；位于资料库顶栏搜索框、文件列表及对话右侧栏 Univer / 预览面板。",
        rules=[
            ("多级全文检索高亮与安全下载沙箱：", "顶部搜索框精准命中深层子目录正文并绿底高亮摘要；.html / .svg 强制以附件下载并附 nosniff 防止跨站脚本风险。"),
            ("Univer 去水印同源版 Word/Excel 在线直编：", "点击任意 .docx/.xlsx/.csv/.tsv/.univer 直开右侧栏零水印满幅 Univer 画布，直接在线修改并自动防抖回写原文件（仅管理员巡检态锁定只读）。"),
            ("PPT/PDF/OFD 高清逐页版式预览与旧版升级：", "点击 .pptx/.pdf/.ofd 及旧版 .doc/.xls/.ppt 呈现含公章与国标字体的高清逐页版式预览（旧版 .doc/.xls 支持一键转为新版 .docx/.xlsx 在线编辑）。"),
        ],
        steps=[
            "在资料库搜索框输入关键词检索深层文件，点击「打开」或「在对话中引用」；",
            "在资料库或右侧文件树点击任意 .docx/.xlsx，直接在右侧栏零水印 Univer 画布查看修改并自动回存原文件；",
            "对 .pptx/.pdf/.ofd 或 Markdown/图片/代码文件点开右侧栏高清版式或轻量预览。",
        ],
    )
    add_figure(doc, "04_library_nested_search.png", "图 4-2  个人资料库跨多级子目录全文检索命中与正文关键词绿底高亮")
    add_figure(doc, "05_chat_employee_and_diff_review.png", "图 4-3  Univer 去水印同源版点开 .xlsx 满幅预览编辑与自动保存至原文件")
    add_figure(doc, "24_library_native_preview.png", "图 4-4  Univer 去水印同源版点开 .docx 公文纪要高清排版与在线编辑")
    add_figure(doc, "23_chat_md_plus_mermaid_table.png", "图 4-5  对话排版增强与流程图直渲（Mermaid 矢量缩放导出与宽表格多格式复制）")

    # ==========================================================================
    # 第 5 章：工具箱单层五类、15 款纯离线插件与开发者中心
    # ==========================================================================
    add_h1(doc, "第 5 章  工具箱单层五类、15 款纯离线插件与开发者中心")

    add_h2(doc, "5.1 能力目录、侧挂展陈与 15 款纯离线工作台插件（P-16 ～ P-18）")
    add_module_spec_block(
        doc,
        overview="工具箱采用与 /ops 能力目录完全同构的单层五类（「业务应用 | 数字员工 | 技能 | MCP 连接器 | 工作台插件」），全五类支持个人创建/上传自用与申报共享；右上角「开发者中心」承载开放接口、离线软件源与 8 项预检；由 deploy/plugins-manifest.json 纳管 15 款纯离线工作台插件（13 款默认开启 + 2 款思维导图按需开启）。",
        entry="适用全体员工；入口为左侧主导航「工具箱 → 能力目录」。",
        rules=[
            ("13 款纯离线通用与平台基础插件默认开启：", "涵盖 Univer 办公在线编辑套件（dsh-univer-office）、演示文稿 PPT 工作台（dsh-ppt）、去 AI 味三维质检（dsh-kill-ai-slop）、跨会话个人长期记忆（meow-memory）、内网统一认证与邮箱账号弹窗（dsh-sgcc-sso-auth）、划词右键追问与局部改稿（dsh-ask-selection）、对话排版与流程图直渲（dsh-md-plus）、对话交互图表看板（dsh-genui）、对话勾选导出分享长图（@showin2333/dsh-plugin-share-image）、动态会话标题、跨会话检索、历史消息编辑回滚（dsh-message-rewind）与中文思考与过程语言锁定（dsh-language-guard）；公文新建、版式清洗与多稿合册已收敛至唯一内置技能 skill-sgcc-word。"),
            ("2 款思维导图插件按需开启（100% 纯离线）：", "涵盖思维导图右侧栏查看与编辑（@jeffreylong/dsh-mindmap）与思维导图转 Excel 推进台账（dsh-xmind-excel）。"),
            ("三栏职责清晰零冗余：", "能力目录仅管开关与演示文档，发起对话统一走「+ 新会话」或 Ctrl+K，避免多处重复入口。"),
        ],
        steps=[
            "进入「工具箱 → 能力目录 → 工作台插件」，查阅 13 款默认开启通用插件并按需开启 2 款思维导图插件；",
            "点开任意能力卡片查阅演示视频、配套手册与技能要点摘录。",
        ],
    )
    add_figure(doc, "07_toolbox_workbench_plugins.png", "图 5-1  「工具箱 → 能力目录」纯离线工作台插件开关与演示展陈")
    add_figure(doc, "13_toolbox_skill_drawer_use_btn.png", "图 5-2  「工具箱 → 能力目录」技能详情抽屉查阅确定性脚本要点")

    add_h2(doc, "5.2 我的工坊：一句话智能生成、沙箱试运行与共享上架（P-19 ～ P-20）")
    add_module_spec_block(
        doc,
        overview="提供整页双栏防丢稿编辑器与个人 .tgz 上传流程，支持一句话 AI 生成岗位数字员工、按 agentskills.io 多目录规范编写并沙箱试跑技能包、按 MCP 2025-03-26 接入 Streamable HTTP/SSE/stdio 与 HTTP 转 MCP（含实时 MCP Inspector），以及上传个人 .tgz 应用/插件隔离试用并按 public 或 assigned 申报共享上架。",
        entry="适用全体员工；入口为「工具箱 → 我的工坊」。",
        rules=[
            ("一句话生成岗位配置与防丢稿拦截：", "输入一句自然语言诉求点击「智能生成」自动填齐头像、名称、职责头衔、简介与结构化「岗位职责说明」；未保存返回自动触发离开确认。"),
            ("三态技能试跑与连接器单向掩码：", "支持上传 .md / .zip 技能并在线沙箱试运行；连接器请求头密钥单向掩码落库零明文回显。"),
            ("按 public / assigned 申报共享上架：", "提交「申请上架」可选择全员公开（public）或指定范围（assigned），经管理员审批后按人员开放。"),
        ],
        steps=[
            "进入「工具箱 → 我的工坊」，新建数字员工并输入一句话岗位需求点击「智能生成」；",
            "保存自测无误后点击右上角「申请上架」选择共享范围提交审批。",
        ],
    )
    add_figure(doc, "08_workshop_ai_generator.png", "图 5-3  「我的工坊」一句话智能生成岗位专员配置、即时保存与提交上架申请")

    # ==========================================================================
    # 第 6 章：三合一离线「内网软件与依赖源中心」
    # ==========================================================================
    add_h1(doc, "第 6 章  三合一离线「内网软件与依赖源中心」")

    add_h2(doc, "6.1 折叠「接入说明」、主包购物车组合拉取与缺包提报闭环（P-21 ～ P-23）")
    add_module_spec_block(
        doc,
        overview="内置纯离线托管的 Python (pip) 依赖源、Node (npm) 前端包源（含官方青衡组件库 @dsh-web/ui）与四类通用驱动工具库，工具栏默认收折「接入说明」并支持多选购物车合并安装与缺包提报。",
        entry="适用全体员工与研发人员；入口为「工具箱 → 开发者中心 → 内网离线软件源」。",
        rules=[
            ("默认折叠接入说明与零外网回源：", "点击右上角「接入说明」展开本机永久配源与单次安装命令（支持 DSH_MIRROR_PUBLIC_ORIGIN 固定 IP:Port 覆盖）；对外 /pypi/simple/、/npm/、/artifacts/ 严格只读。"),
            ("黄金主包分层与购物车合并拉取：", "预置 41 款 Python 主包与 16 款前端及宿主文档黄金主包，默认折叠底层传递依赖；支持勾选多包一键复制合并安装命令。"),
            ("缺包提报透明追踪：", "点击右上角「+ 申请补充新包」提交包名、版本与用途直推运营管理台并跟踪办结进度。"),
        ],
        steps=[
            "在「内网离线软件源」点击工具栏「接入说明」选择操作系统一键复制配源命令；",
            "按分类检索复制安装命令，缺包时点击「+ 申请补充新包」在线提报。",
        ],
    )
    add_figure(doc, "16_mirrors_guide_expanded.png", "图 6-1  三合一离线内网软件源展开「接入说明」获取本机配源命令与「+ 申请补充新包」入口")

    # ==========================================================================
    # 第 7 章：运营管理台（/ops）七面板治理与五子栈跨节点集群运维
    # ==========================================================================
    add_h1(doc, "第 7 章  运营管理台（/ops）七面板治理与五子栈跨节点运维")

    add_h2(doc, "7.1 运行总览与全局 8 项核心服务探针（P-24）")
    add_module_spec_block(
        doc,
        overview="运营管理台收敛为无编号的「运行总览、服务与模型、路由与编排、能力目录、人员与权限、操作审计、运维与安全」七大扁平治理面板，顶栏常驻健康状态胶囊实时探测 8 项底座核心服务响应延迟，支持浅色/深色外观同源切换、多周期趋势与三 Sheet .xlsx 成效报表导出。",
        entry="适用平台管理员；点击工作台左下角「运营管理台」按钮（或访问 /services/platform/ops）。",
        rules=[
            ("七大扁平导航清晰直达：", "去除复杂二级折叠，覆盖运行总览、服务与模型、路由与编排、能力目录、人员与权限、操作审计与运维安全全链路治理。"),
            ("常驻 8 项底座服务探针：", "实时探测平台治理、数据库、调度中心、模型网关、制品库、软件源、联网代理与统一认证毫秒级延迟。"),
        ],
        steps=[
            "进入「运营管理台 → 运行总览」，巡检活跃成员数、在线实例、分场景与分单位去重成效表并按需导出三 Sheet .xlsx 报表；",
            "点击右上角「系统服务正常」胶囊核验全部底层核心组件绿灯在线。",
        ],
    )
    add_figure(doc, "10_ops_four_modules_overview.png", "图 7-1  「渝电小信」运营管理台七大扁平治理面板、采用排行与顶栏健康状态胶囊")

    add_h2(doc, "7.2 人员与权限：以用户为中心的准入授权、Excel 导入与「常驻保活」（P-25 ～ P-26）")
    add_module_spec_block(
        doc,
        overview="零依赖组织架构树，在「人员与权限」面板以用户为中心统一管理平台准入开关、assigned 定向能力勾选、双表 Excel 批量导入、4g 默认配额、热实例预拉起池及重点账号「常驻保活」（keep_alive）。",
        entry="适用平台管理员；入口为「运营管理台 → 人员与权限」。",
        rules=[
            ("按人精准授权与双表 Excel 批量导入：", "支持单人勾选或下载附《已接入能力字典》的双表 Excel 模板批量导入准入与能力授权，停用或撤权 0ms 驱逐缓存。"),
            ("24h 默认保留、热实例池与单用户常驻保活：", "默认空闲保留 24 小时并后台自动预拉起热实例池；对值守专责账号点亮「常驻保活」开关后跳过空闲回收并断线自愈拉起。"),
        ],
        steps=[
            "在「人员与权限」按姓名/单位部门标签或状态筛选成员，配置登录准入、能力勾选与「常驻保活」开关；",
            "批量开通时下载标准 Excel 模板填写后试跑预检并一键导入。",
        ],
    )
    add_figure(doc, "25_ops_users_keep_alive.png", "图 7-2  「人员与权限」以用户为中心的准入授权与单用户「常驻保活」开关")

    add_h2(doc, "7.3 能力目录：行业标准接入分流、统一「配置与展陈」与全品类真下架（P-28 ～ P-29）")
    add_module_spec_block(
        doc,
        overview="在「能力目录」严格按行业标准分流治理业务应用、数字员工、技能、MCP 连接器与 15 款纯离线工作台插件：应用与插件导入标准 .tgz；技能支持 agentskills.io 多目录树编辑与 .zip / .md 导入导出；MCP 连接器支持 Streamable HTTP、SSE、stdio (command/args/env) 与 OpenAPI 转 MCP 及 Tools/Resources/Prompts 调试；合并「配置与展陈」抽屉并支持除 4 项核心底座外全品类真下架。",
        entry="适用平台管理员；入口为「运营管理台 → 能力目录」。",
        rules=[
            ("按行业/宿主标准拆分入口：", "仅业务应用与工作台插件保留「导入标准包 (.tgz)」与 8 项离线及容器形态兼容性预检；技能直传 .md/.zip 与导出 .zip；MCP 连接器支持多服务 mcpServers JSON 跨页签互认填入与 mcp.json 导出。"),
            ("依赖引擎健康联动与全品类真下架：", "列表展示「形态与来源」及依赖 HTTP 引擎实时健康胶囊（点击直跳服务配置）；仅通用助手、dsh-univer-office、dsh-ppt 与平台使用帮助 4 项核心能力受保护，其余全部内置及扩展能力均可真下架且重启绝不复活。"),
        ],
        steps=[
            "在「能力目录」对应分栏导入标准 .tgz、.zip/.md 技能或接入 HTTP/stdio/OpenAPI 连接器；",
            "点「配置与展陈」维护可见范围、依赖 HTTP 引擎及旁路视频手册，或审批员工工坊上架单。",
        ],
    )
    add_figure(doc, "17_ops_skills_7tabs_and_inline_toggle.png", "图 7-3  能力目录分栏治理、形态与来源、依赖引擎状态与行业标准接入入口")
    add_figure(doc, "18_ops_mcp_visual_drawer.png", "图 7-4  MCP 连接器接入与在线调试（支持 Streamable HTTP、SSE、本地 stdio 与 OpenAPI 转 MCP）")
    add_figure(doc, "26_ops_catalog_mirrors_review.png", "图 7-5  内网软件源缺包上线办结与员工工坊上架申请审批闭环")

    add_h2(doc, "7.4 服务与模型、路由与编排、操作审计与五子栈跨节点运维（P-27、P-30 ～ P-32）")
    add_module_spec_block(
        doc,
        overview="集中管控 5 要素大模型节点与 4 要素 HTTP 基础引擎（含双向支撑能力胶囊与 TypeSafe Jev 调试）、极速/思考双档路由、双模联网 0 秒切换、操作审计原生轨迹只读巡检及 5×16C/32G 五子栈跨节点集群运维。",
        entry="适用平台管理员与集群运维人员；入口为「运营管理台 → 服务与模型 / 路由与编排 / 操作审计 / 运维与安全」及 deploy/dshctl.sh。",
        rules=[
            ("极简 5 要素大模型与 4 要素 HTTP 引擎双向联动：", "大模型采用 5 要素多实例直连并在「路由与编排」编排极速/思考双档（对话模型原生多模态，vision 支持内联切换复用模型或独立 OCR）；HTTP 服务行实时展示关联能力胶囊且被依赖自定义服务禁止误删（409）。"),
            ("双模联网 0 秒热切与跨实例原生轨迹只读巡检：", "「默认放行 / 严格白名单」一键切换全实例生效；在「操作审计」点击巡检直达原生轨迹页签（front-proxy 服务端 403 硬拦截写操作）；在「运维与安全」治理工单、容器日志、内网软件源与全站备份。"),
            ("五子栈跨节点生产部署（5×16C/32G）：", "按节点 1 块盘主库/核心网关、节点 2 双副本 doc-service、节点 3~5 DSH_DOCKER_HOSTS 专职 Worker 池分栈部署，通过 ./dshctl.sh doctor/up/export/import 完成巡检与平滑迁移。"),
        ],
        steps=[
            "在「服务与模型」接入大模型多实例节点与语音/OCR/Jev/业务 HTTP 服务，并在「路由与编排」配置极速/思考双档及签发分权 ak-... 密钥；",
            "在「操作审计」检索审计流水与巡检成员原生轨迹，在「运维与安全」处理工单、配置联网围栏与管理软件源；",
            "集群运维使用 deploy/dshctl.sh 按五子栈跨节点拓扑平滑升级或导出备份。",
        ],
    )
    add_figure(doc, "27_ops_model_egress_audit.png", "图 7-6  「运维与安全 / 操作审计」全中文安全事件流水与双模联网 0 秒切换")

    OUTPUT_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(OUTPUT_DOCX))
    return OUTPUT_DOCX


def main():
    out = build_manual()
    size_kb = out.stat().st_size / 1024
    print(f"[manual] Generated {out.relative_to(REPO)} ({size_kb:.1f} KB)")


if __name__ == "__main__":
    main()
