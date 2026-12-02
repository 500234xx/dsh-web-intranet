#!/usr/bin/env python3
"""生成正式上线版《「渝电光明」人工智能平台底座 · 系统功能与操作说明书》（docs/DSH平台操作手册.docx）。

与 docs/manual.md 保持 100% 单一事实对齐：
- 四大一级员工工作面 + 四大运营管理模块（含 7 栏应用与能力中心）+ 五子栈解耦集群；
- 4 位内置工具型数字员工 + 4 项通用内置技能 + 4 款官方开源本地连接器（全部默认开启）；
- 10 款纯离线工作台插件（8 款通用默认开启：dsh-univer-office 去水印同源办公编辑、dsh-md-plus 对话排版与流程图直渲、dsh-genui 交互图表看板〔默认全量、输入框隐藏晦涩按钮、可在设置调整〕、动态标题、跨会话检索、消息回滚、分享长图、长期记忆；2 款专项按需开启：gongwen-skill 离线净化版、dsh-mask）；
- 纯个人多级层级资料库（按已启用数字员工幂等实建专属目录、工作空间正常文件全开放、下线冗余自研页内编辑器与内核旧办公组件，.xlsx/.csv/.tsv/.docx/.pptx/.univer 统一由 Univer 直开预览即编辑并自动回存原文件，非办公文件走原生轻量预览）；
- 零密码托管 + 受控浏览器持久会话与登录页暂停实时交互手登自动续跑；
- 单用户常驻保活（keep_alive）+ 独立密钥外部自动化唤醒与会话恢复接口（POST /services/platform/api/automation/trigger）；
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
        hdr_p.add_run("「渝电光明」人工智能平台底座 · 系统功能与操作说明书（正式版）"),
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
    set_run_font(title_p.add_run("「渝电光明」人工智能平台底座"), size=25, bold=True, color=RGB_DARK)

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
            "本说明书全面阐述「渝电光明」平台底座的五子栈解耦架构、多重网络安全基线、两级实名角色模型、"
            "五大能力域 32 项标准功能点清单，以及 4 位内置工具型数字员工、4 项通用内置技能、4 款官方开源本地连接器、"
            "纯个人多级层级资料库（纯净文件管理、内网去水印同源版 dsh-univer-office 在线协同编辑与原生侧栏预览）、"
            "工具箱 10 款纯离线工作台插件（含 dsh-md-plus 流程图直渲与 dsh-genui 交互看板）、三合一离线内网软件源、"
            "运营管理后台与外部自动化唤醒的分模块图文规程。"
        ),
        size=10.5,
        color=RGB_MUTED,
    )

    meta_rows = [
        ("文档名称", "《「渝电光明」人工智能平台底座 · 系统功能与操作说明书》"),
        ("文档版本", "V2.8 正式上线版（纯离线插件收敛 · Univer 去水印编辑 · 五子栈集群规范版）"),
        ("适用对象", "全体内网获准入员工、研发与数据分析骨干、平台运营与集群运维管理员"),
        ("覆盖范围", "统一门户与 4 位工具型专员 · 个人层级资料库与 Univer 在线编辑 · 10 款纯离线插件 · 内网软件源 · 四模块管理台"),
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
    ["P-01", "统一门户与实例稳定性", "登录准入与主导航", "ISC 统一单点登录与双模准入门禁", "对接企业统一身份认证（ISC_SSO）与四级组织树，全站挂载「渝电光明」CQ 品牌徽标；未纳入准入范围账号返回中文 403 受限页，零容器分配。", "全体用户"],
    ["P-02", "统一门户与实例稳定性", "登录准入与主导航", "防抖无感恢复看门狗与参数净空", "进入工作台自动剥离 ?redirects=1 参数；每 15 秒经实例同源轻量心跳口无感续期代理会话，连续 3 次抖动方提示非阻塞胶囊且恢复即隐。", "全体用户"],
    ["P-03", "统一门户与实例稳定性", "登录准入与主导航", "四大固定主导航与历史会话分组管理", "左栏固定呈现「对话、资料库、工具箱、已授权业务应用」；已发言会话支持「按员工 / 按时间」折叠、重命名、归档与二次确认删除。", "普通员工 / 管理员"],
    ["P-04", "统一门户与实例稳定性", "个人设置与双主题", "设置严格双栏、双模外观与对话可视化卡片偏好", "「设置」弹窗左侧严格锁定为「账户、偏好设置」两栏；外观仅提供「浅色 | 深色」两项，并收纳「对话可视化卡片」（全量/标准/精简/关闭，默认全量）。", "全体用户"],
    ["P-05", "智能对话与受控浏览器", "数字员工点将台", "4 位内置工具型数字员工与自动武装工具链", "默认启用表格对账与数据专员、合同与制度审校专员、门户采编与调研专员、公文与汇报成稿专员 4 位真工具链专员；点选自动预挂绑定技能与连接器。", "普通员工 / 管理员"],
    ["P-06", "智能对话与受控浏览器", "数字员工点将台", "每轮回复专员抬头与透明执行轨迹", "首条消息发出后锁定本会话主责专员，每轮回复正上方展示 24×24 单字岗位头像、名称与职责副标题；顶栏支持「对话 | 轨迹」查阅工具记录。", "普通员工 / 管理员"],
    ["P-07", "智能对话与受控浏览器", "默认技能与连接器", "4 项通用内置技能与 4 款官方本地连接器默认开启", "全员默认开启平台使用帮助（图文直出）、Excel 双表对账、Word 合同金额核验、PDF 抽表拆并 4 项技能，及 PDF 精读、SQLite 分析、网页速抓、精准时间 4 款本地连接器。", "全体用户"],
    ["P-08", "智能对话与受控浏览器", "多模态输入与挂载", "显眼上传文件、全库/目录/文件三级资料库问答与 @引用", "底栏提供「上传文件」「资料库」（支持全量个人资料库、指定文件夹或多选具体文件）「网页操作」「技能与工具」，输入框零第三方晦涩冗余按钮。", "普通员工 / 管理员"],
    ["P-09", "智能对话与受控浏览器", "受控网页自动操作", "持久登录目录与登录页暂停实时手登自动续跑", "启用个人容器持久化浏览器目录；命中登录页或密码框时自动暂停并在右侧弹出实时 CDP 交互画布由本人输入口令或扫码，点「我已登录，继续任务」自动续跑。", "普通员工 / 管理员"],
    ["P-10", "个人资料库与文档", "同源全开放架构", "资料库与工作空间实时同源且正常文件全开放", "「资料库」直接映射个人容器 /home/dsh/工作空间 真实目录树（无 YYYY-MM 日期层），工作空间内一切正常文件（含 AGENTS.md、.log）全开放访问。", "普通员工 / 管理员"],
    ["P-11", "个人资料库与文档", "专属目录与五源归口", "按已启用数字员工实建目录、个人上传与笔记、待整理", "自动为每位已启用数字员工幂等实建 <数字员工中文名称>/ 专属目录，连同 通用助手/、个人上传与笔记/、待整理/ 自动归口，手建多级目录 100% 保护。", "普通员工 / 管理员"],
    ["P-12", "个人资料库与文档", "多级目录文件管理", "无限层级子目录、跨夹移动与「一键整理」", "左侧目录树支持新建任意深度多级文件夹、展开折叠、重命名、跨目录移动、批量上传、下载、顶栏「基于全库提问」及「一键整理」。", "普通员工 / 管理员"],
    ["P-13", "个人资料库与文档", "检索与安全下载", "多级子目录全文分块检索与安全沙箱隔离", "顶部搜索框跨任意嵌套子目录按文件名与正文检索并绿底高亮片段；.html / .svg 强制附件下载并附 nosniff 防止跨站脚本风险。", "普通员工 / 管理员"],
    ["P-14", "个人资料库与文档", "Univer 预览即编辑一体", "去水印同源版 dsh-univer-office 独家接管办公文档并自动回存", "停用内核旧办公组件，由 dsh-univer-office@0.6.2 独家接管 .xlsx/.csv/.tsv/.docx/.pptx/.univer，点开即满幅零水印在线编辑并自动防抖回写原文件，AI 统一交付标准 Office 格式。", "普通员工 / 管理员"],
    ["P-15", "个人资料库与文档", "非办公轻量预览", "下线自研页内编辑器，保留 .pdf/.md/图片/代码 秒开预览", "彻底下线资料库冗余页内文件编辑器；点击 .pdf/.md/.txt/图片/代码 等非办公文件直开 DSH 原生右侧栏轻量预览并支持引用或带入对话加工。", "普通员工 / 管理员"],
    ["P-16", "工具箱与我的工坊", "能力广场", "五栏分类、焦点自动同步与一键「去对话使用」", "浏览「数字员工、技能、扩展工具连接器、工作台插件、内网软件源」五栏，窗口切回自动同步最新目录，技能与连接器支持一键「去对话使用」。", "普通员工 / 管理员"],
    ["P-17", "工具箱与我的工坊", "10 款纯离线插件矩阵", "8 款高价值纯离线通用办公与可视化插件默认开启", "由 deploy/plugins-manifest.json 驱动，默认开启 dsh-univer-office、dsh-md-plus（流程图直渲与表格增强）、dsh-genui（默认全量看板）、动态标题、会话检索、消息回滚、分享长图、长期记忆 8 款插件。", "普通员工 / 管理员"],
    ["P-18", "工具箱与我的工坊", "10 款纯离线插件矩阵", "2 款专项插件按需开启与全员零公网回源", "国标公文修复（gongwen-skill 纯离线净化版）与敏感信息前置脱敏护栏（dsh-mask）按需启用；清退 7 款公网依赖或功能重叠插件，镜像指纹变更自动刷新缓存。", "普通员工 / 管理员"],
    ["P-19", "工具箱与我的工坊", "我的工坊", "一句话 AI 生成配置与双栏防丢稿编辑", "输入一句自然语言岗位需求自动生成单字头像、名称、头衔简介、结构化「岗位职责说明」与推荐装备；双栏整页编辑器具备未保存离开确认拦截。", "普通员工 / 管理员"],
    ["P-20", "工具箱与我的工坊", "我的工坊", "三态技能沙箱试运行、连接器探活与上架申请", "支持上传纯规范 .md、模板资料 .zip 或复合脚本技能包在线沙箱试运行；连接器探活内置 SSRF 防护与密钥单向掩码；提交上架强制勾选组织范围。", "普通员工 / 管理员"],
    ["P-21", "内网软件与依赖源中心", "折叠说明与只读管控", "默认折叠「接入说明」、IP:Port 覆盖与三端直连", "工具栏提供默认折叠的「接入说明」按钮复制本机配源命令（支持 DSH_MIRROR_PUBLIC_ORIGIN 固定 IP:Port）；对外 /pypi/simple/、/npm/、/artifacts/ 严格只读。", "全体员工 / 研发人员"],
    ["P-22", "内网软件与依赖源中心", "Python 与 Node 源", "35 款 Python 主包与 17 款 Node 黄金主包分类检索", "预置 6 大类 35 款 Python 黄金主包与 5 大类 17 款前端及宿主文档黄金主包（含 @dsh-web/ui、jszip、@xmldom/xmldom、pdfjs-dist、@napi-rs/canvas、sharp），默认折叠底层传递依赖并隔离平台内部包。", "全体员工 / 研发人员"],
    ["P-23", "内网软件与依赖源中心", "组合拉取与缺包闭环", "购物车多选合并命令、四类驱动与申请补包", "支持勾选多包一键复制合并安装命令、导出依赖清单片段；独立托管四类离线驱动直链下载，并提供「+ 申请补充新包」提报追踪。", "全体员工 / 研发人员"],
    ["P-24", "运营管理与五子栈运维", "概览与健康监控", "四大治理模块与全局 8 项核心服务探针", "运营管理台收敛为四大模块；右上角常驻「系统服务正常」胶囊，实时探测平台治理、数据库、调度中心、模型网关、制品库、软件源、联网代理与统一认证 8 项服务延迟。", "平台管理员"],
    ["P-25", "运营管理与五子栈运维", "组织与成员治理", "四级组织树去重、scoped/all 准入与防自锁", "左侧 ISC 四级组织树按子树去重统计人数，支持「按授权范围准入 + 跨单位特批白名单」与「全员开放」切换，锁定当前管理员自身撤权与停用按钮。", "平台管理员"],
    ["P-26", "运营管理与五子栈运维", "保活与外部自动唤醒", "单用户「常驻保活」开关与 8h 默认保活", "默认空闲保活提升至 8 小时；管理员可在「成员与实例」按用户一键开启「常驻保活」（跳过空闲回收并断线拉起），保障重点账号全天候热待命。", "平台管理员"],
    ["P-27", "运营管理与五子栈运维", "开放公共服务与唤醒", "统一开放公共能力网关（/api/open/v1/*）、分权 ak-... 密钥与自动化唤醒", "在「公共服务与外部接入」提供公共服务目录墙（doc 文档转换提取、idp、llm、automation、vision、speech 双协议 REST + 独立 MCP 地址）、scopes 分权 ak-... 密钥签发及会话恢复唤醒。", "平台管理员 / 外部调用方"],
    ["P-28", "运营管理与五子栈运维", "应用与能力中心", "7 栏治理架构与唯一导入标准包 (.tgz) 自动分流", "按「5 类用途 × 2 种装载通道」拆为 7 栏，唯一「导入标准包 (.tgz)」自动识别归类并托管启动全栈 dsh-app-* 容器，支持免重启热挂载与运行日志查看。", "平台管理员"],
    ["P-29", "运营管理与五子栈运维", "应用与能力中心", "三态技能保真编辑、连接器在线测通与上架审批", "支持数字员工、三态技能（保留附属文件）与远程 HTTP 连接器（单向掩码 Header + 一键测试连通并预览工具）在线维护；管理 10 款纯离线插件、软件源与上架单审批。", "平台管理员"],
    ["P-30", "运营管理与五子栈运维", "模型联网与审计", "主备大模型热切换与双模联网 0 秒加白", "支持候选模型在线拨测与主备无感热切换；支持联网「默认放行 / 严格白名单」0 秒实时切换，连通性拨测受阻内联提供「加入白名单」一键预填。", "平台管理员"],
    ["P-31", "运营管理与五子栈运维", "模型联网与审计", "全中文静态合规审计与会话图文轨迹回放", "按部门、操作人、全中文事件类型检索审计记录并导出 CSV；点击「回放会话」全屏还原提问、思考、中文工具标签与网页操作只读审计帧。", "平台管理员"],
    ["P-32", "运营管理与五子栈运维", "五子栈与多节点池运维", "dshctl.sh 分栈编排、DSH_DOCKER_HOSTS 多节点调度与逻辑备份导出导入", "支持 dshctl.sh 对五子栈单机或跨多节点（DSH_DOCKER_HOSTS 轻实例池 + doc-service 弹性池）独立升级，以及 export/import 与 /ops 一键下载逻辑数据备份包。", "平台运维管理员"],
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
        "「渝电光明」是面向企业内网环境自主建设的多用户智能体与数字员工平台底座。"
        "平台深度对接企业统一身份认证（ISC_SSO）与四级组织架构树，配备专属青衡绿 CQ 矢量品牌徽标，"
        "为每位获准入员工分配独立隔离的个人工作台容器（支持重点账号常驻保活与外部自动化唤醒/会话恢复），"
        "围绕日常表格对账核算、合同制度审校、门户采编调研、公文汇报成稿、个人多级层级资料库、"
        "内网去水印同源版 dsh-univer-office 全功能办公文档在线编辑、对话内高可读可视化排版（dsh-md-plus + dsh-genui）、"
        "受控浏览器实时手登自动化与三合一离线软件源，提供开箱即用、安全可控的一体化智能办公支撑。",
    )
    add_para(
        doc,
        "平台严格执行「纯底座收敛与垂直业务场景解耦」原则：底座集中负责实名准入、个人容器编排、唯一逻辑模型网关、"
        "纯个人层级资料库、通用能力默认就绪矩阵（4 位内置工具型数字员工 + 4 项通用内置技能 + 4 款官方开源本地连接器 + "
        "10 款纯离线工作台插件）、我的工坊、三合一离线软件源、受控出站代理、五子栈集群运维与静态合规审计；"
        "各类垂直业务应用一律按独立仓库打包为标准全栈 .tgz，经运营管理台免重启热挂载至获授权员工左侧栏。",
    )

    add_h2(doc, "1.2 四大一级员工工作面与四大运营治理模块")
    add_styled_table(
        doc,
        ["访问面", "一级工作面 / 模块", "核心业务职责与定位"],
        [
            ["员工个人工作台", "1. 对话工作台", "选定「通用助手」或 4 位内置工具型数字员工（表格对账与数据专员、合同与制度审校专员、门户采编与调研专员、公文与汇报成稿专员）开展工作；默认开启 4 项通用内置技能、4 款官方本地连接器及 Univer 办公编辑与对话可视化插件（输入框零晦涩冗余按钮）。"],
            ["员工个人工作台", "2. 资料库（与工作空间同源）", "直接映射个人容器工作空间（正常文件全开放、无日期层），自动为每位已启用数字员工实建专属目录，聚焦纯净文件管理、全文检索与三级问答；下线冗余自研页内编辑器，.univer 直开 Univer 协同编辑，常规文件直开侧栏原生预览。"],
            ["员工个人工作台", "3. 工具箱", "在「能力广场」按组织权限管理数字员工、技能、连接器与 10 款纯离线工作台插件（8 款通用默认开启 + 2 款专项按需开启）、一键「去对话使用」、检索三合一内网软件源；在「我的工坊」自建并申请共享。"],
            ["员工个人工作台", "4. 已授权业务应用", "由平台管理员经唯一「导入标准包 (.tgz)」上传并按 ISC 单位/部门子树授权后，免重启自动呈现在左侧主导航栏的独立图形界面业务系统。"],
            ["独立运营管理台", "管理后台（/ops）", "面向平台管理员收敛开放「运营概览、组织与成员、应用与能力中心（7 栏）、模型联网与审计」四大治理模块。"],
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
        "每位获准入员工独享隔离容器与持久化卷，未准入账号网关双层硬拦截绝不分配容器；默认空闲超时延长至 8 小时，"
        "支持单用户「常驻保活」及独立密钥接口 POST /services/platform/api/automation/trigger 冷态唤醒容器新建任务或传 session_id 恢复续跑会话。",
        bold_prefix="一人一容器隔离与保活续跑唤醒：",
    )
    add_bullet(
        doc,
        "员工端隐藏繁琐的模型参数切换器，全平台对话统一走单一逻辑模型入口；后台维护主备模型在线拨测与一键无感热切换。",
        bold_prefix="唯一逻辑模型池网关：",
    )
    add_bullet(
        doc,
        "平台彻底不采集或存储任何员工密码；受控浏览器启用个人持久化会话目录，遇到登录页自动暂停并在右侧弹出实时 CDP 交互画布"
        "由员工亲手输入密码或扫码（全程零按键日志落盘），完成后点「我已登录，继续任务」恢复只读红框审计并自动续跑，且硬阻断反向访问管理后台。",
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
                "使用对话工作台、4 位内置工具型数字员工、4 项通用内置技能、4 款官方本地连接器及 10 款纯离线工作台插件；使用内网去水印同源版 dsh-univer-office 在线协同编辑办公文档并在个人多级「资料库」开展文件管理、全文检索与原生预览；使用受控浏览器实时手登；在「我的工坊」自建能力并申请上架；只读检索「内网软件源」并申请补包；使用已获授权的侧栏业务应用。",
                "严格仅可访问本人容器与个人资料库；左下角不显示「管理后台」，直连管理路由返回 403；个人工坊未审批能力仅本人可见。",
            ],
            [
                "平台管理员（platform-admin）",
                "在运营管理台「组织与成员」显式授予平台管理员角色（内置当前登录管理员防自撤权保护）",
                "左下角享有「管理后台」直达入口，统管 8 项核心服务探针、四级组织树与双模准入、单用户「常驻保活」、7 栏应用与能力中心（在线新建编辑 + 唯一导入标准包 .tgz）、10 款纯离线插件授权、工坊审批、软件源入库与缺包办结、主备模型热切、联网白名单、外部自动化密钥与全中文安全审计回放。",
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
    # 第 3 章：统一门户、4 位内置工具型数字员工与受控浏览器工作台
    # ==========================================================================
    add_h1(doc, "第 3 章  统一门户、4 位工具型数字员工与受控浏览器工作台")

    add_h2(doc, "3.1 统一认证门户、防抖恢复看门狗与双模外观设置（P-01 ～ P-04）")
    add_module_spec_block(
        doc,
        overview="提供挂有「渝电光明」CQ 品牌徽标的企业统一单点登录门户、防抖无感续期的实例看门狗、左侧四大固定主导航，以及严格收敛为「账户 + 偏好设置」双栏与「浅色 + 深色」双主题的设置弹窗。",
        entry="适用全体获准入员工；通过浏览器访问平台统一入口经 ISC_SSO 单点登录即达，点击左下角本人姓名打开「设置」弹窗。",
        rules=[
            ("未授权账号 403 中文受限拦截：", "未纳入平台准入范围或已停用的账号返回中文友好提示页并提供切换账号重登入口，后台绝不创建任何容器资源。"),
            ("无感剥离跳转参数与同源心跳续期：", "自动抹除地址栏 ?redirects=1 参数；每 15 秒通过实例同源 /api/dsh-web-recover/ping 无感续期会话，杜绝静置误刷。"),
            ("设置严格双栏、双模外观与对话可视化偏好：", "设置弹窗左栏严格仅保留「账户、偏好设置」两项；外观仅提供「浅色 | 深色」两项，并收纳「对话可视化卡片」（全量 / 标准 / 精简 / 关闭，默认全量），输入框零冗余按钮。"),
        ],
        steps=[
            "通过企业统一身份认证登录「渝电光明」个人工作台首屏；",
            "通过左侧主导航在「+ 新会话」「资料库」「工具箱」及已授权「业务应用」之间一键切换；",
            "点击左下角个人姓名打开「设置」，核对实名工号与岗位或在「偏好设置」切换浅色/深色外观与对话可视化卡片档位。",
        ],
    )
    add_figure(doc, "11_sso_login_cq_logo.png", "图 3-1  「渝电光明」统一身份认证（ISC_SSO）单点登录入口")
    add_figure(doc, "01_home_hero_and_nav.png", "图 3-2  个人工作台浅色首屏、左侧纯净导航与 4 位内置工具型数字员工点将席位")
    add_figure(doc, "20_settings_appearance_two_options.png", "图 3-3  个人设置弹窗严格收敛为「账户 / 偏好设置」双栏，支持浅色/深色外观与对话可视化卡片档位")
    add_figure(doc, "21_workbench_dark_mode.png", "图 3-4  深色外观主题下的对话工作台视图（青衡高对比度语义令牌适配）")

    add_h2(doc, "3.2 4 位内置工具型数字员工、4 项通用技能与 4 款本地连接器（P-05 ～ P-08）")
    add_module_spec_block(
        doc,
        overview="全员默认开启 4 位绑定真实工具链的数字员工（表格对账与数据专员、合同与制度审校专员、门户采编与调研专员、公文与汇报成稿专员）、4 项通用内置技能与 4 款官方开源本地连接器，点选专员自动预挂工具并支持全库/目录/文件三级资料库问答。",
        entry="适用全体员工；位于新建会话点将页、会话顶栏「对话 | 轨迹」及底部多模态输入区。",
        rules=[
            ("点选专员自动武装工具链：", "点选任一内置数字员工即自动下发并预挂其绑定的确定性 Python 脚本技能与本地 MCP 连接器，在输入框正上方呈现绿底「当前已启用」胶囊条带。"),
            ("4 项内置技能与 4 款本地连接器默认就绪：", "默认开启平台使用帮助（图文直出）、Excel 双表对账与异常稽核、Word 修订比对与合同金额核验、PDF 表格提取与拆并工具箱 4 项技能，及 PDF 分页精读、SQLite 数据分析、网页正文速抓、精准时间与工期 4 款官方本地连接器。"),
            ("三级资料库问答与显眼上传：", "点击底栏「资料库」可一键勾选「全量个人资料库」、指定文件夹或多选具体文件；点击「上传文件」直传附件存入「个人上传与笔记/」。"),
        ],
        steps=[
            "在新建会话页点选目标数字员工（如「表格对账与数据专员」），确认输入框上方已自动挂载对账脚本与 SQL 分析工具后一键带入引导词；",
            "点击底栏「资料库」选择「全量个人资料库」或具体文件开展溯源问答；",
            "遇到平台功能疑问时直接向助手提问，通过内置「平台使用帮助」技能获取实机截图指引。",
        ],
    )
    add_figure(doc, "12_preset_auto_arms_tools.png", "图 3-5  点选「表格对账与数据专员」自动切换专属引导词并在输入框上方预挂绑定技能与连接器")
    add_figure(doc, "02_chat_citation_and_tools.png", "图 3-6  对话底栏「资料库」支持全量个人资料库 / 文件夹 / 多文件三级问答范围挂载")

    add_h2(doc, "3.3 受控网页自动操作：持久会话与「登录页暂停 + 实时交互手登」（P-09）")
    add_module_spec_block(
        doc,
        overview="采用个人专属持久化浏览器目录与「登录页自动暂停 + 右侧实时 CDP 画布手登」机制，在不保存任何员工账号口令的前提下安全完成需登录认证的内网门户采编与巡检。",
        entry="适用全体员工；入口为对话底栏「网页操作」开关及右侧「网页操作」实况与交互面板。",
        rules=[
            ("登录页自动暂停与实时键鼠透传：", "导航命中登录页或可见密码框时自动置为「等待人工登录」，右侧弹出实时交互画布与「我已登录，继续任务」按钮；员工直接在画布中输入口令或扫码，后台全程零按键日志落盘。"),
            ("持久登录态与一键自动发送续跑：", "登录态持久保存在个人浏览器配置目录内免重复手登；点击「我已登录，继续任务」立即切回只读红框审计模式并自动发送续跑指令。"),
            ("硬阻断访问管理后台：", "受控浏览器双层门禁硬性拦截访问 /services/platform* 与 /hub/admin。"),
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

    add_h2(doc, "4.1 按已启用数字员工自动实建专属目录与工作空间全开放（P-10 ～ P-12）")
    add_module_spec_block(
        doc,
        overview="「资料库」直接映射个人容器 /home/dsh/工作空间（无日期层套娃，工作空间内一切正常文件全开放访问），并自动为每位已启用数字员工幂等实建专属一级目录，聚焦纯净文件管理、全文检索与三级问答引用。",
        entry="适用全体员工；点击工作台左侧一级导航「资料库」。",
        rules=[
            ("已启用专员目录自动实建与五源归口：", "系统自动实建各 <数字员工中文名称>/（如表格对账与数据专员/、公文与汇报成稿专员/）、通用助手/、个人上传与笔记/，散落无主裸文件（含 .univer 办公文档）定时或一键归入 待整理/。"),
            ("工作空间全开放与手建目录 100% 保护：", "工作空间内一切正常文件（含 AGENTS.md、.log 等）均可正常访问下载与引用；员工手建任意深度业务目录受最高优先级保护永不拆散。"),
        ],
        steps=[
            "进入「资料库」，通过左侧目录树浏览各已启用数字员工专属文件夹、个人上传与笔记、待整理及自建多级文件夹；",
            "点击顶栏「+ 新建文件夹」「上传文件」「基于全库提问」或「一键整理」，对任意文件执行打开、下载、移动、重命名或删除。",
        ],
    )
    add_figure(doc, "03_library_personal_space.png", "图 4-1  个人多级层级资料库目录树、五源归口与顶栏快捷操作")

    add_h2(doc, "4.2 多级全文检索、Univer 预览即编辑一体与非办公轻量预览（P-13 ～ P-15）")
    add_module_spec_block(
        doc,
        overview="支持跨深层子目录全文分块检索高亮；已彻底下线资料库自研编辑器与内核冗余旧办公组件，办公文档（.xlsx/.csv/.tsv/.docx/.pptx/.univer）预览与在线编辑全部由去水印同源版 dsh-univer-office@0.6.2 独家承载并自动防抖回写原文件，非办公文件点击直开轻量预览。",
        entry="适用全体员工；位于资料库顶栏搜索框、文件列表及对话右侧栏 Univer / 预览面板。",
        rules=[
            ("多级全文检索高亮与安全下载沙箱：", "顶部搜索框精准命中深层子目录正文并绿底高亮摘要；.html / .svg 强制以附件下载并附 nosniff 防止跨站脚本风险。"),
            ("Univer 去水印同源版预览即编辑一体：", "点击任意 .xlsx/.csv/.tsv/.docx/.pptx/.univer 直开右侧栏零水印满幅 Univer 画布，浏览同时可直接在线修改并自动防抖回写原文件（顶栏实时显示已自动保存与重新加载）；AI 在对话中新建或修改亦统一产出标准 .xlsx/.docx/.pptx。"),
            ("非办公文件原生轻量预览与带入对话加工：", "点击 .pdf/.md/.txt/图片/代码 直开 DSH 原生右侧栏秒开预览，并支持一键下载原件、加入引用或「带入对话加工」。"),
        ],
        steps=[
            "在资料库搜索框输入关键词检索深层文件，点击「打开」或「在对话中引用」；",
            "在资料库或右侧文件树点击任意 .xlsx/.docx/.pptx，直接在右侧栏零水印 Univer 画布查看修改并自动回存原文件；",
            "对 PDF、Markdown、图片或代码文件直接点开右侧栏轻量预览。",
        ],
    )
    add_figure(doc, "04_library_nested_search.png", "图 4-2  个人资料库跨多级子目录全文检索命中与正文关键词绿底高亮")
    add_figure(doc, "05_chat_employee_and_diff_review.png", "图 4-3  Univer 去水印同源版点开 .xlsx 满幅预览编辑与自动保存至原文件")
    add_figure(doc, "24_library_native_preview.png", "图 4-4  Univer 去水印同源版点开 .docx 公文纪要高清排版与在线编辑")
    add_figure(doc, "23_chat_md_plus_mermaid_table.png", "图 4-5  对话排版增强与流程图直渲（Mermaid 矢量缩放导出与宽表格多格式复制）")

    # ==========================================================================
    # 第 5 章：工具箱：能力广场、10 款纯离线插件与我的工坊
    # ==========================================================================
    add_h1(doc, "第 5 章  工具箱：能力广场、10 款纯离线插件与我的工坊")

    add_h2(doc, "5.1 能力广场、一键「去对话使用」与 10 款纯离线工作台插件（P-16 ～ P-18）")
    add_module_spec_block(
        doc,
        overview="由全仓唯一清单 deploy/plugins-manifest.json 纳管 10 款纯离线高价值工作台插件（8 款通用办公与对话可视化插件默认开启 + 2 款专项插件按需开启），已彻底清理 7 款公网依赖或功能重叠旧插件；技能与连接器支持一键「开启并去对话使用」无缝跳回对话挂载。",
        entry="适用全体员工；入口为左侧主导航「工具箱 → 能力广场」。",
        rules=[
            ("8 款纯离线通用插件默认开启：", "涵盖 Univer 全功能办公文档在线编辑套件（dsh-univer-office 去水印同源版）、对话排版增强与流程图直渲（dsh-md-plus，支持 Mermaid 缩放全屏导出及宽表格吸顶折叠复制）、对话内联交互图表看板（dsh-genui，默认全量且可在「设置 → 偏好设置」调整，输入框隐藏晦涩按钮）、动态刷新会话标题、跨历史会话检索、历史消息编辑与回滚、对话勾选导出分享长图、跨会话个人长期记忆。"),
            ("2 款专项插件按需开启（100% 纯离线）：", "涵盖国标公文格式修复与修订留痕（gongwen-skill 纯离线净化版，已剥离全部公网检查与自动更新接口）与敏感个人信息前置脱敏护栏（dsh-mask）。"),
            ("窗口切回自动同步与一键去对话使用：", "切回工作台自动同步最新授权能力；点开技能或连接器详情抽屉点击「开启并去对话使用」即自动跳回新对话预挂该能力。"),
        ],
        steps=[
            "进入「工具箱 → 能力广场 → 工作台插件」，查阅 8 款默认开启纯离线通用插件并按需开启 2 款专项插件；",
            "在「技能」或「扩展工具连接器」点开详情抽屉，点击右下角「开启并去对话使用」直达对话开聊。",
        ],
    )
    add_figure(doc, "07_toolbox_workbench_plugins.png", "图 5-1  「能力广场 → 工作台插件」10 款纯离线工作台插件清单（8 默认开启 + 2 按需开启）")
    add_figure(doc, "13_toolbox_skill_drawer_use_btn.png", "图 5-2  「能力广场 → 技能」详情抽屉核查脚本要点并一键点击「开启并去对话使用」")

    add_h2(doc, "5.2 我的工坊：一句话智能生成、沙箱试运行与共享上架（P-19 ～ P-20）")
    add_module_spec_block(
        doc,
        overview="提供整页双栏防丢稿编辑器，支持一句话 AI 智能生成岗位数字员工配置、上传三态技能包在线沙箱试运行、防 SSRF 探活接入扩展工具连接器，并按组织范围申请共享上架。",
        entry="适用全体员工；入口为「工具箱 → 我的工坊」。",
        rules=[
            ("一句话生成岗位配置与防丢稿拦截：", "输入一句自然语言诉求点击「智能生成」自动填齐头像、名称、职责头衔、简介与结构化「岗位职责说明」；未保存返回自动触发离开确认。"),
            ("三态技能试跑与连接器单向掩码：", "支持上传 .md / .zip 技能并在线沙箱试运行；连接器请求头密钥单向掩码落库零明文回显。"),
            ("强制勾选共享组织范围：", "提交「申请上架」必须显式勾选拟开放的部门或单位范围，经管理员审批后向对应组织开放。"),
        ],
        steps=[
            "进入「工具箱 → 我的工坊」，新建数字员工并输入一句话岗位需求点击「智能生成」；",
            "保存自测无误后点击右上角「申请上架」勾选目标部门提交审批。",
        ],
    )
    add_figure(doc, "08_workshop_ai_generator.png", "图 5-3  「我的工坊」一句话智能生成岗位专员配置、即时保存与提交部门上架申请")

    # ==========================================================================
    # 第 6 章：三合一离线「内网软件与依赖源中心」
    # ==========================================================================
    add_h1(doc, "第 6 章  三合一离线「内网软件与依赖源中心」")

    add_h2(doc, "6.1 折叠「接入说明」、主包购物车组合拉取与缺包提报闭环（P-21 ～ P-23）")
    add_module_spec_block(
        doc,
        overview="内置纯离线托管的 Python (pip) 依赖源、Node (npm) 前端包源（含官方青衡组件库 @dsh-web/ui）与四类通用驱动工具库，工具栏默认收折「接入说明」并支持多选购物车合并安装与缺包提报。",
        entry="适用全体员工与研发人员；入口为「工具箱 → 能力广场 → 内网软件源」。",
        rules=[
            ("默认折叠接入说明与零外网回源：", "点击右上角「接入说明」展开本机永久配源与单次安装命令（支持 DSH_MIRROR_PUBLIC_ORIGIN 固定 IP:Port 覆盖）；对外 /pypi/simple/、/npm/、/artifacts/ 严格只读。"),
            ("黄金主包分层与购物车合并拉取：", "预置 35 款 Python 主包与 17 款前端及宿主文档黄金主包，默认折叠底层传递依赖；支持勾选多包一键复制合并安装命令。"),
            ("缺包提报透明追踪：", "点击右上角「+ 申请补充新包」提交包名、版本与用途直推管理后台并跟踪办结进度。"),
        ],
        steps=[
            "在「内网软件源」点击工具栏「接入说明」选择操作系统一键复制配源命令；",
            "按分类检索复制安装命令，缺包时点击「+ 申请补充新包」在线提报。",
        ],
    )
    add_figure(doc, "16_mirrors_guide_expanded.png", "图 6-1  三合一离线内网软件源展开「接入说明」获取本机配源命令与「+ 申请补充新包」入口")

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
            ("四大模块清晰治理：", "聚焦活跃采用监控、组织准入与保活、7 栏能力与全栈应用治理，以及模型联网审计与外部自动化密钥管理。"),
            ("常驻 8 项底座服务探针：", "实时探测平台治理、数据库、调度中心、模型网关、制品库、软件源、联网代理与统一认证毫秒级延迟。"),
        ],
        steps=[
            "进入「管理后台 → 运营概览」，巡检活跃成员数、在线实例、热门数字员工排行与安全动态；",
            "点击右上角「系统服务正常」胶囊核验全部底层核心组件绿灯在线。",
        ],
    )
    add_figure(doc, "10_ops_four_modules_overview.png", "图 7-1  「渝电光明」运营管理台四大治理模块概览、采用排行与顶栏健康状态胶囊")

    add_h2(doc, "7.2 组织与成员：准入范围、单用户「常驻保活」与运行配额（P-25 ～ P-26）")
    add_module_spec_block(
        doc,
        overview="基于 ISC 四级组织树管理平台准入范围、监控实例资源并按重点人员开启「常驻保活」（keep_alive）。",
        entry="适用平台管理员；入口为「运营管理台 → 组织与成员」。",
        rules=[
            ("四级树去重与单用户常驻保活：", "默认空闲超时延长至 8 小时；对值守专责账号点亮「常驻保活」开关后容器跳过空闲回收并在离线时自动拉起。"),
            ("scoped / all 双模准入与防自锁：", "缩窄准入范围保存时即时回收移出者容器；锁定当前登录管理员自身撤权与停用操作。"),
        ],
        steps=[
            "在「组织与成员 → 成员与实例」按四级组织树筛选成员，按需切换「常驻保活」开关；",
            "在「平台准入范围」维护授权组织子树与跨单位特批个人白名单。",
        ],
    )
    add_figure(doc, "25_ops_users_keep_alive.png", "图 7-2  「组织与成员」ISC 四级组织树去重统计与单用户「常驻保活」开关")

    add_h2(doc, "7.3 应用与能力中心：7 栏双通道装载、连接器在线测通与上架审核（P-28 ～ P-29）")
    add_module_spec_block(
        doc,
        overview="按「业务应用 | 官方数字员工 | 技能 | 扩展工具连接器 | 工作台插件 | 内网软件源 | 审核与合规巡检」7 栏统一纳管 5 类业务用途与 2 种装载通道。",
        entry="适用平台管理员；入口为「运营管理台 → 应用与能力中心」。",
        rules=[
            ("在线配置与唯一导入标准包 (.tgz) 分流：", "数字员工、三态技能（编辑可保留附属文件）与远程 HTTP 连接器（单向掩码 Header + 一键测试连通并预览工具）支持本栏直建编辑；工作台插件与全栈业务应用统一经顶栏「导入标准包 (.tgz)」自动识别入库。"),
            ("10 款纯离线插件治理、缺包办结与工坊审批：", "将通用能力设为默认开启时自动清除历史残留个人禁用覆盖；支持一键办结「缺包需求」并逐字审批员工工坊上架单。"),
        ],
        steps=[
            "在「技能」或「扩展工具连接器」点击右上角新建按钮在线配置并一键测试连通，或点击顶栏「导入标准包 (.tgz)」部署全栈应用；",
            "切至「内网软件源」办结缺包单，切至「审核与合规巡检」审批员工上架申请。",
        ],
    )
    add_figure(doc, "17_ops_skills_7tabs_and_inline_toggle.png", "图 7-3  「应用与能力中心」7 栏治理架构、三态技能列表与唯一「导入标准包 (.tgz)」入口")
    add_figure(doc, "18_ops_mcp_visual_drawer.png", "图 7-4  「新建扩展工具连接器」可视化抽屉、单向掩码请求头与「一键测试连通并预览工具」")
    add_figure(doc, "26_ops_catalog_mirrors_review.png", "图 7-5  内网软件源缺包上线办结与员工工坊上架申请审批闭环")

    add_h2(doc, "7.4 模型热切、双模联网、开放公共服务网关与五子栈运维（P-27、P-30 ～ P-32）")
    add_module_spec_block(
        doc,
        overview="集中管控唯一逻辑模型主备热切、出站联网「默认放行 / 严格白名单」0 秒切换、统一开放公共能力网关（/api/open/v1/*）目录墙与分权 ak-... 密钥签发、一键逻辑备份导出、全中文合规审计回放及五子栈多节点池运维。",
        entry="适用平台管理员与集群运维人员；入口为「运营管理台 → 模型、联网与审计」及 deploy/dshctl.sh。",
        rules=[
            ("双模联网 0 秒实时切换：", "「默认放行模式」与「严格白名单模式」一键切换所有在线实例 0 秒生效，拨测受阻内联提供一键加白。"),
            ("开放公共服务目录墙与分权密钥：", "在「公共服务与外部接入」提供 doc/idp/llm/automation/vision/speech 公共服务目录墙（一键复制 REST 与独立 MCP 地址）并签发带 scopes 权限的 ak-... 密钥，支持冷态唤醒续跑与一键导出逻辑备份包。"),
            ("五子栈 dshctl.sh 与 DSH_DOCKER_HOSTS 多节点池：", "通过 ./dshctl.sh up [data|mirrors|llm|core|worker] 与 DSH_DOCKER_HOSTS 支持单机或多台 Worker 节点自动负载均衡及 export/import SHA256 校验恢复。"),
        ],
        steps=[
            "在「大模型网关」在线拨测并维护主备热切，在「联网访问控制」配置联网模式与内网/域名放行规则；",
            "在「公共服务与外部接入」查看公共服务状态、复制 REST/MCP 接入地址、签发分权 ak-... 密钥或下载逻辑数据备份包，在「安全审计回放」检索导出全中文事件流水；",
            "运维变更时使用 deploy/dshctl.sh 按子栈平滑更新或执行全站迁移。",
        ],
    )
    add_figure(doc, "27_ops_model_egress_audit.png", "图 7-6  「模型、联网与审计」全中文安全事件流水与双模联网管控 0 秒即时切换")

    OUTPUT_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(OUTPUT_DOCX))
    return OUTPUT_DOCX


def main():
    out = build_manual()
    size_kb = out.stat().st_size / 1024
    print(f"[manual] Generated {out.relative_to(REPO)} ({size_kb:.1f} KB)")


if __name__ == "__main__":
    main()
