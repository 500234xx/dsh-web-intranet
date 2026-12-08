#!/usr/bin/env python3
"""从单一事实源 docs/scenario-onboarding.md 生成《DSH平台场景接入手册.docx》与《渝电小信底座扩展开发手册与脚手架包.zip》。

严守「渝电小信」纯底座边界与代码洁净度铁律：
- 正文、选型总表、五类扩展实战、外部自动化唤醒契约与十条安全红线直接解析 docs/scenario-onboarding.md，零双份维护漂移；
- 实机截图统一从 DSH_PLATFORM_SHOTS_DIR 环境变量或仓内 deploy/platform/assets/help/ 解析内嵌，零本机绝对路径硬编码；
- 配套脚手架压缩包覆盖全部 5 大扩展类别（技能三态、MCP 连接器三态、数字员工、工作台插件、全栈业务应用 + 外部自动化唤醒），
  同步随附场景接入手册（.docx + .md）、前端静态合规扫描器（ui-lint.mjs + tokens.css）及安全准入评审表（.xlsx）；
- 全程零内测明文口令、零已退役组件旧词、前端样板 100% 通过 ui-lint.mjs 扫描。
"""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import re
import tarfile
import zipfile

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from PIL import Image

REPO = Path(__file__).resolve().parents[1]
SRC_MD = REPO / "docs" / "scenario-onboarding.md"
ONBOARD_DOCX = REPO / "docs" / "DSH平台场景接入手册.docx"
EXT_KIT_ZIP = REPO / "docs" / "渝电小信底座扩展开发手册与脚手架包.zip"
HELP_ASSETS_DIR = REPO / "deploy" / "platform" / "assets" / "help"

HEX_BRAND = "0F6B58"
HEX_ZEBRA = "F5F8F7"
HEX_BORDER = "CFDAD6"
HEX_FRAME_BORDER = "C4D1CD"

RGB_BRAND = RGBColor(0x0F, 0x6B, 0x58)
RGB_DARK = RGBColor(0x16, 0x1E, 0x1C)
RGB_BODY = RGBColor(0x24, 0x2E, 0x2C)
RGB_MUTED = RGBColor(0x5C, 0x69, 0x66)
RGB_WHITE = RGBColor(0xFF, 0xFF, 0xFF)

_MD_IMAGE_RE = re.compile(r"^!\[([^\]]*)\]\(([^)]+)\)$")
_FENCE_RE = re.compile(r"^(`{3,})(.*)$")


def resolve_shot(raw_target: str) -> Path:
    filename = Path(raw_target.strip()).name
    candidates: list[Path] = []
    custom_dir = os.environ.get("DSH_PLATFORM_SHOTS_DIR", "").strip()
    if custom_dir:
        candidates.append(Path(custom_dir) / filename)
    candidates.append((SRC_MD.parent / raw_target.strip()).resolve())
    candidates.append(HELP_ASSETS_DIR / filename)
    for p in candidates:
        if p.is_file() and p.stat().st_size > 1024:
            return p
    raise FileNotFoundError(f"Required onboarding screenshot missing: {raw_target} (searched {candidates})")


def _set_run_font(
    run,
    *,
    size: float = 10.5,
    bold: bool = False,
    color: RGBColor = RGB_BODY,
    mono: bool = False,
):
    font_name = "Menlo" if mono else "Microsoft YaHei"
    run.font.name = font_name
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), font_name)
    rfonts.set(qn("w:hAnsi"), font_name)
    rfonts.set(qn("w:eastAsia"), "Microsoft YaHei")


def _shade_cell(cell, fill_hex: str):
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    cell._tc.get_or_add_tcPr().append(shd)


def _set_cell_margins(cell, *, top=95, bottom=95, left=120, right=120):
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tc_mar.append(node)
    tc_pr.append(tc_mar)


def _set_table_borders(table, color_hex: str = HEX_BORDER, sz: str = "4"):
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
    table._tbl.tblPr.append(borders)


def _clean_md_inline(text: str) -> str:
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    s = s.replace("**", "").replace("`", "")
    return s.strip()


def _add_styled_table(doc: Document, headers: list[str], rows: list[list[str]]):
    ncols = max(1, len(headers))
    tbl = doc.add_table(rows=1 + len(rows), cols=ncols)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(tbl)
    col_w = round(16.6 / ncols, 2)

    hdr = tbl.rows[0]
    hdr_pr = hdr._tr.get_or_add_trPr()
    hdr_pr.append(OxmlElement("w:cantSplit"))
    hdr_pr.append(OxmlElement("w:tblHeader"))
    for ci, htxt in enumerate(headers):
        cell = hdr.cells[ci]
        cell.width = Cm(col_w)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        _shade_cell(cell, HEX_BRAND)
        _set_cell_margins(cell)
        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(0)
        _set_run_font(p.add_run(_clean_md_inline(htxt)), size=9.0, bold=True, color=RGB_WHITE)

    for ri, rvals in enumerate(rows):
        row = tbl.rows[ri + 1]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        bg = "FFFFFF" if ri % 2 == 0 else HEX_ZEBRA
        for ci in range(ncols):
            val = rvals[ci] if ci < len(rvals) else ""
            cell = row.cells[ci]
            cell.width = Cm(col_w)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            _shade_cell(cell, bg)
            _set_cell_margins(cell)
            p = cell.paragraphs[0]
            p.paragraph_format.line_spacing = Pt(14.5)
            p.paragraph_format.space_after = Pt(0)
            _set_run_font(
                p.add_run(_clean_md_inline(val).replace("<br/>", "\n").replace("<br>", "\n")),
                size=8.6,
                bold=(ci == 0),
                color=RGB_BODY,
            )

    doc.add_paragraph().paragraph_format.space_after = Pt(3)


def _add_figure(doc: Document, raw_target: str, caption: str, *, width_cm: float = 15.8):
    img_path = resolve_shot(raw_target)
    with Image.open(img_path) as im:
        buf = io.BytesIO()
        im.save(buf, format="PNG", optimize=True)
        buf.seek(0)

    frame = doc.add_table(rows=1, cols=1)
    frame.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_borders(frame, HEX_FRAME_BORDER, sz="6")
    frame.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    cell = frame.cell(0, 0)
    cell.width = Cm(width_cm + 0.3)
    _shade_cell(cell, "FFFFFF")
    _set_cell_margins(cell, top=70, bottom=70, left=70, right=70)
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
    _set_run_font(cap.add_run(caption), size=9.2, bold=True, color=RGB_MUTED)


def render_markdown_manual_docx(
    *,
    src_md: Path,
    out_docx: Path,
    banner_text: str,
    title_text: str,
    subtitle_text: str,
    header_text: str,
    footer_text: str,
    log_tag: str = "manual",
) -> Path:
    """将结构化 Markdown 规范正文同源渲染为青衡配色 A4 Word 手册。"""
    md_text = src_md.read_text(encoding="utf-8")
    doc = Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(2.2)
    sec.bottom_margin = Cm(2.2)
    sec.left_margin = Cm(2.2)
    sec.right_margin = Cm(2.2)
    sec.different_first_page_header_footer = True

    hdr_p = sec.header.paragraphs[0]
    hdr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _set_run_font(hdr_p.add_run(header_text), size=8.5, color=RGB_MUTED)
    ftr_p = sec.footer.paragraphs[0]
    ftr_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run_font(ftr_p.add_run(footer_text), size=8.5, color=RGB_MUTED)

    bar = doc.add_table(rows=1, cols=1)
    bar.alignment = WD_TABLE_ALIGNMENT.CENTER
    bc = bar.cell(0, 0)
    bc.width = Cm(16.6)
    _shade_cell(bc, HEX_BRAND)
    _set_cell_margins(bc, top=60, bottom=60, left=140, right=140)
    _set_run_font(bc.paragraphs[0].add_run(banner_text), size=8.5, bold=True, color=RGB_WHITE)

    tp = doc.add_paragraph()
    tp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    tp.paragraph_format.space_before = Pt(28)
    tp.paragraph_format.space_after = Pt(6)
    _set_run_font(tp.add_run(title_text), size=20, bold=True, color=RGB_DARK)

    sp = doc.add_paragraph()
    sp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sp.paragraph_format.space_after = Pt(16)
    _set_run_font(sp.add_run(subtitle_text), size=10.2, bold=True, color=RGB_BRAND)

    lines = md_text.splitlines()
    in_code = False
    fence_ticks = ""
    code_lang = ""
    code_buf: list[str] = []
    table_buf: list[list[str]] = []

    def flush_table():
        nonlocal table_buf
        if len(table_buf) >= 2:
            headers = table_buf[0]
            body = [
                r
                for r in table_buf[1:]
                if not all(set(c.strip()) <= {"-", ":"} for c in r if c.strip())
            ]
            if body:
                _add_styled_table(doc, headers, body)
        table_buf = []

    def flush_code():
        nonlocal code_buf, code_lang
        if not code_buf:
            return
        if code_lang == "mermaid":
            steps_line = "  ".join(re.findall(r'\["([^"]+)"\]', "\n".join(code_buf)))
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.4)
            p.paragraph_format.space_after = Pt(5)
            _set_run_font(
                p.add_run(f"【拓扑/流程概览】{steps_line or f'详见同目录 {src_md.name} 流程图'}"),
                size=9.5,
                bold=True,
                color=RGB_BRAND,
            )
        else:
            tbl = doc.add_table(rows=1, cols=1)
            tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
            _set_table_borders(tbl, HEX_BORDER, sz="4")
            c = tbl.cell(0, 0)
            c.width = Cm(16.6)
            _shade_cell(c, HEX_ZEBRA)
            _set_cell_margins(c, top=80, bottom=80, left=120, right=120)
            p = c.paragraphs[0]
            p.paragraph_format.line_spacing = Pt(13.5)
            p.paragraph_format.space_after = Pt(0)
            _set_run_font(p.add_run("\n".join(code_buf)), size=8.2, mono=True, color=RGB_DARK)
            doc.add_paragraph().paragraph_format.space_after = Pt(3)
        code_buf = []
        code_lang = ""

    for raw in lines:
        fence_m = _FENCE_RE.match(raw.strip())
        if fence_m:
            ticks, rest = fence_m.group(1), fence_m.group(2).strip()
            if not in_code:
                flush_table()
                in_code = True
                fence_ticks = ticks
                code_lang = rest.lower()
                code_buf = []
                continue
            if len(ticks) >= len(fence_ticks) and not rest:
                in_code = False
                fence_ticks = ""
                flush_code()
                continue

        if in_code:
            code_buf.append(raw)
            continue

        stripped = raw.strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            table_buf.append(cells)
            continue
        flush_table()

        if not stripped or stripped == "---" or stripped.startswith("# "):
            continue

        img_m = _MD_IMAGE_RE.match(stripped)
        if img_m:
            _add_figure(doc, img_m.group(2), img_m.group(1))
            continue

        if stripped.startswith("## "):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(16)
            p.paragraph_format.space_after = Pt(6)
            p.paragraph_format.keep_with_next = True
            _set_run_font(p.add_run(_clean_md_inline(stripped[3:])), size=14.5, bold=True, color=RGB_BRAND)
        elif stripped.startswith("### "):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(11)
            p.paragraph_format.space_after = Pt(4)
            p.paragraph_format.keep_with_next = True
            _set_run_font(p.add_run(_clean_md_inline(stripped[4:])), size=12.0, bold=True, color=RGB_DARK)
        elif stripped.startswith("#### "):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(8)
            p.paragraph_format.space_after = Pt(3)
            p.paragraph_format.keep_with_next = True
            _set_run_font(p.add_run(_clean_md_inline(stripped[5:])), size=10.8, bold=True, color=RGB_BRAND)
        elif stripped.startswith(">"):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.5)
            p.paragraph_format.line_spacing = Pt(17.0)
            p.paragraph_format.space_after = Pt(4)
            _set_run_font(p.add_run(_clean_md_inline(stripped.lstrip("> "))), size=9.8, color=RGB_MUTED)
        elif re.match(r"^[-*]\s+", stripped):
            body = _clean_md_inline(re.sub(r"^[-*]\s+", "", stripped))
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.55)
            p.paragraph_format.first_line_indent = Cm(-0.35)
            p.paragraph_format.line_spacing = Pt(17.0)
            p.paragraph_format.space_after = Pt(3)
            _set_run_font(p.add_run("▪  "), size=9.5, bold=True, color=RGB_BRAND)
            _set_run_font(p.add_run(body), size=10.0, color=RGB_BODY)
        elif re.match(r"^\d+\.\s+", stripped):
            num_m = re.match(r"^(\d+\.)\s+(.*)$", stripped)
            assert num_m is not None
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.6)
            p.paragraph_format.first_line_indent = Cm(-0.42)
            p.paragraph_format.line_spacing = Pt(17.0)
            p.paragraph_format.space_after = Pt(3)
            _set_run_font(p.add_run(num_m.group(1) + " "), size=10.0, bold=True, color=RGB_BRAND)
            _set_run_font(p.add_run(_clean_md_inline(num_m.group(2))), size=10.0, color=RGB_BODY)
        else:
            p = doc.add_paragraph()
            p.paragraph_format.line_spacing = Pt(18.0)
            p.paragraph_format.space_after = Pt(4)
            _set_run_font(p.add_run(_clean_md_inline(stripped)), size=10.2, color=RGB_BODY)

    flush_table()
    flush_code()

    out_docx.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_docx))
    print(f"[{log_tag}] Generated {out_docx.relative_to(REPO)} ({out_docx.stat().st_size / 1024:.1f} KB)")
    return out_docx


def build_scenario_onboarding_docx() -> Path:
    return render_markdown_manual_docx(
        src_md=SRC_MD,
        out_docx=ONBOARD_DOCX,
        banner_text="STATE GRID QINGHENG  ·  SCENARIO ONBOARDING & EXTENSION STARTER SUITE",
        title_text="「渝电小信」扩展能力与业务场景接入手册",
        subtitle_text="5 类业务用途 × 2 种装载通道 · 技能/MCP/数字员工/插件/全栈应用实战 · 外部自动化唤醒 · 十条红线",
        header_text="「渝电小信」人工智能平台底座 · 扩展能力与业务场景接入开发手册",
        footer_text="5 类业务用途 × 2 种装载通道统一治理契约  |  场景接入与安全准入规范",
        log_tag="onboarding",
    )


def _make_docx_bytes(title: str, paragraphs: list[str]) -> bytes:
    d = Document()
    d.add_heading(title, level=1)
    for p in paragraphs:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _pack_tgz_bytes(entries: list[tuple[str, str | bytes]]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for arc, content in entries:
            raw = content.encode("utf-8") if isinstance(content, str) else content
            ti = tarfile.TarInfo(arc)
            ti.size = len(raw)
            ti.mtime = 0
            ti.mode = 0o755 if arc.endswith((".py", ".sh")) else 0o644
            tf.addfile(ti, io.BytesIO(raw))
    return buf.getvalue()


def _pack_zip_bytes(entries: list[tuple[str, str | bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arc, content in entries:
            raw = content.encode("utf-8") if isinstance(content, str) else content
            zf.writestr(arc, raw)
    return buf.getvalue()


def _make_admission_review_workbook_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws_info = wb.active
    ws_info.title = "00_准入申请与签字单"
    ws_chk = wb.create_sheet("01_安全红线与技术准入评审")

    s = Side(style="thin", color="C5D8D3")
    border = Border(left=s, right=s, top=s, bottom=s)
    f_banner = PatternFill("solid", fgColor="0F6B58")
    f_head = PatternFill("solid", fgColor="DDF0EC")
    f_zebra = PatternFill("solid", fgColor="F8FBFA")
    f_edit = PatternFill("solid", fgColor="FFFDF6")
    f_total = PatternFill("solid", fgColor="E4F2EE")

    font_banner = Font(name="Microsoft YaHei", size=13, bold=True, color="FFFFFF")
    font_head = Font(name="Microsoft YaHei", size=10, bold=True, color="102420")
    font_cell = Font(name="Microsoft YaHei", size=9.5, color="182220")
    font_bold = Font(name="Microsoft YaHei", size=9.5, bold=True, color="102420")

    ws_chk.merge_cells("A1:H1")
    ws_chk["A1"] = "「渝电小信」5 类扩展能力与垂直业务场景准入安全及技术契约评审清单"
    ws_chk["A1"].fill = f_banner
    ws_chk["A1"].font = font_banner
    ws_chk["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws_chk.row_dimensions[1].height = 32

    headers = ["编号", "评审维度", "准入红线与技术验收标准", "适用类别", "承建方自检", "自检举证说明", "平台复核", "复核意见"]
    ws_chk.row_dimensions[2].height = 26
    for ci, h in enumerate(headers, 1):
        c = ws_chk.cell(2, ci, h)
        c.fill = f_head
        c.font = font_head
        c.border = border
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    check_items = [
        ("R-01", "底座解耦红线", "一场景一独立仓库，严禁改动平台底座源码、node_modules 或混写底座数据库核心表", "全类别", "已满足"),
        ("R-02", "口令零留存红线", "代码、SKILL.md、文档与日志零明文口令/私钥；受控网页登录统一走个人持久会话实时交互手登", "全类别", "已满足"),
        ("R-03", "受控出站与防反控", "外部请求严守联网访问控制白名单与 SSRF 防护，严禁私拉隧道或通过受控浏览器访问 /ops 管理台", "skill/mcp/preset/app", "已满足"),
        ("R-04", "非浏览器禁写红线", "全栈应用写接口（POST/PUT/PATCH/DELETE）强制校验 X-DSH-Source: browser，拦截容器脚本伪造写请求", "app", "已满足"),
        ("R-05", "人员精准授权与按需开启", "通用基础能力默认开启；垂直连接器、专项插件与业务应用设为按需开启（default_enabled=false）并按人员精准授权（assigned）", "全类别", "已满足"),
        ("R-06", "实名身份防伪造", "全栈后端仅信任同源网关注入的 X-DSH-User 实名头，严禁采信前端请求体传来的操作人账号", "app", "已满足"),
        ("R-07", "密钥单向掩码存储", "远程 MCP 鉴权请求头与 ak-... 外部自动化密钥单向加密/哈希存储，界面与响应零明文回显", "mcp/app", "已满足"),
        ("R-08", "归档与路径安全", "包内禁含 ../ 或软链接，SKILL.md name 合法无 @ 前缀，严禁占用保留服务名，回复禁露服务器底层路径", "全类别", "已满足"),
        ("R-09", "双主题与 ui-lint", "前端源码通过 node ui-lint.mjs 扫描 0 违规，全量使用 var(--q-*) 语义令牌适配浅色/深色双外观且零停用模块注入", "plugin/app", "已满足"),
        ("R-10", "健康探针与实名日志", "托管后端暴露 200 OK 的 GET /healthz、Fail-Loud 报中文原因零假数据，关键写动作输出北京时间实名日志", "mcp/app", "已满足"),
    ]
    r_start = 3
    for idx, (cid, dim, std, cat, def_v) in enumerate(check_items):
        r = r_start + idx
        ws_chk.row_dimensions[r].height = 34
        vals = [cid, dim, std, cat, def_v, "", "待复核", ""]
        for ci, val in enumerate(vals, 1):
            c = ws_chk.cell(r, ci, val)
            c.border = border
            c.font = font_bold if ci in (1, 2) else font_cell
            c.fill = f_edit if ci >= 5 else (f_zebra if idx % 2 == 1 else PatternFill(fill_type=None))
            c.alignment = Alignment(horizontal="center" if ci in (1, 4, 5, 7) else "left", vertical="center", wrap_text=True)

    r_end = r_start + len(check_items) - 1
    dv = DataValidation(type="list", formula1='"已满足,不涉及,未满足"', allow_blank=False)
    ws_chk.add_data_validation(dv)
    dv.add(f"E{r_start}:E{r_end}")
    dv_adm = DataValidation(type="list", formula1='"复核通过,不涉及,退回整改,待复核"', allow_blank=False)
    ws_chk.add_data_validation(dv_adm)
    dv_adm.add(f"G{r_start}:G{r_end}")

    r_sum = r_end + 1
    ws_chk.row_dimensions[r_sum].height = 28
    sum_cells = {
        1: "准入评审统计汇总",
        5: f'="自检未满足："&COUNTIF(E{r_start}:E{r_end},"未满足")&" 项"',
        7: f'="复核退回："&COUNTIF(G{r_start}:G{r_end},"退回整改")&" 项"',
        8: f'=IF(COUNTIF(E{r_start}:E{r_end},"未满足")+COUNTIF(G{r_start}:G{r_end},"退回整改")>0,"不予准入（存在未达标红线）","符合准入基线")',
    }
    for ci in range(1, 9):
        c = ws_chk.cell(r_sum, ci, sum_cells.get(ci, ""))
        c.fill = f_total
        c.font = font_bold
        c.border = border
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws_chk.merge_cells(f"A{r_sum}:D{r_sum}")
    for ci, w in enumerate([9, 18, 50, 16, 14, 28, 14, 26], 1):
        ws_chk.column_dimensions[get_column_letter(ci)].width = w

    ws_info.merge_cells("A1:D1")
    ws_info["A1"] = "「渝电小信」扩展能力与垂直业务场景准入申请审批单"
    ws_info["A1"].fill = f_banner
    ws_info["A1"].font = font_banner
    ws_info["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws_info.row_dimensions[1].height = 34

    form_rows = [
        ("扩展能力 / 业务场景名称", "", "语义化版本号", "1.0.0"),
        ("申请单位 / 承建团队", "", "技术负责人（ISC 实名账号）", ""),
        ("业务用途类别（5 选 1）", "5-全栈业务应用(app)", "装载通道（2 选 1）", "通道B-导入标准包(.tgz)"),
        ("可见范围与拟试点人员（public / assigned）", "指定范围(assigned)", "默认启用策略", "按需开启(default_enabled=false)"),
        ("自检红线汇总（自动计算）", f"='01_安全红线与技术准入评审'!E{r_sum}", "平台复核结论（自动计算）", f"='01_安全红线与技术准入评审'!H{r_sum}"),
    ]
    for idx, (k1, v1, k2, v2) in enumerate(form_rows, start=3):
        ws_info.row_dimensions[idx].height = 30
        for ci, val, is_lbl in ((1, k1, True), (2, v1, False), (3, k2, True), (4, v2, False)):
            c = ws_info.cell(idx, ci, val)
            c.border = border
            c.font = font_bold if is_lbl else font_cell
            c.fill = f_head if is_lbl else f_edit
            c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

    dv_cat = DataValidation(
        type="list",
        formula1='"1-技能(skill),2-工具连接器(mcp),3-数字员工(preset),4-工作台插件(plugin),5-全栈业务应用(app)"',
        allow_blank=False,
    )
    ws_info.add_data_validation(dv_cat)
    dv_cat.add("B5")

    dv_ch = DataValidation(
        type="list",
        formula1='"通道A-在线可视化配置(/ops或工坊),通道B-导入标准包(.tgz)"',
        allow_blank=False,
    )
    ws_info.add_data_validation(dv_ch)
    dv_ch.add("D5")

    for ci, w in enumerate([28, 36, 28, 36], 1):
        ws_info.column_dimensions[get_column_letter(ci)].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_extension_starter_kit_zip() -> Path:
    if EXT_KIT_ZIP.exists():
        EXT_KIT_ZIP.unlink()

    # =========================================================================
    # 01. 技能（Skill）三种内容形态脚手架
    # =========================================================================
    sop_skill_md = (
        "---\n"
        "name: power-outage-notice-sop\n"
        "description: 按电网检修停电信息发布规范起草与审校停电通知文稿，逐项核查停电范围、起止时段、安全提示与恢复送电口径。\n"
        "---\n\n"
        "# 检修停电通知规范起草与审校规程（SOP）\n\n"
        "当用户要求起草、改写或审校检修计划停电通知时，严格执行以下四步规程：\n\n"
        "1. **核心六要素完备性核查**：逐一核对「停电日期、起止时间（24 小时制精确到分）、涉及变电站/线路名称、影响范围、检修事由、现场咨询方式」，缺失项须标注 `[待核实补充]`，严禁编造。\n"
        "2. **标准段落编排**：按「标题 → 通知对象 → 停电时间与范围明细表 → 温馨安全提示 → 落款单位与日期」输出。\n"
        "3. **表述规范**：用词平实严谨，禁用模糊时间表述。\n"
        "4. **资料库沉淀**：导出 `.docx` 时存入当前会话专员目录，严禁在回复中输出服务器底层绝对路径。\n"
    )

    tpl_skill_md = (
        "---\n"
        "name: comm-room-inspection-report\n"
        "description: 对照通信机房巡检分级判定细则分析巡检记录，并套用标准 Word 通报母版生成正式巡检情况通报。\n"
        "---\n\n"
        "# 通信机房巡检定级与标准通报成稿技能\n\n"
        "1. **按需读取定级规则**：查阅本技能目录下的 `references/inspection-rules.md`，对照一般缺陷、严重缺陷、危急缺陷三级标准判定巡检记录。\n"
        "2. **套用标准母版生成文档**：使用 `python-docx` 读取本技能目录下的 `templates/巡检通报标准模板.docx` 生成正式通报 `.docx`，保存至当前专员个人资料库目录（严禁覆盖模板原件，严禁在回复中暴露底层路径）。\n"
    )
    tpl_ref_md = (
        "# 通信机房现场巡检缺陷三级判定细则\n\n"
        "- **危急缺陷（2 小时内响应消缺）**：核心传输光缆双路中断告警、高频开关电源模块主备同障、机房环境温度超过 35℃。\n"
        "- **严重缺陷（24 小时内闭环）**：单路光功率劣化超 -24dBm、蓄电池组单体电压偏差超 ±0.15V、精密空调单机告警。\n"
        "- **一般缺陷（纳入周计划消缺）**：机柜尾纤标签模糊、防尘网积灰需清洁、台账备注待更新。\n"
    )
    tpl_docx = _make_docx_bytes(
        "通信机房日常巡检与隐患消缺情况通报（标准母版）",
        ["一、本周巡检总体概况", "二、分级缺陷排查明细（危急 / 严重 / 一般）", "三、限期消缺责任分工与复测安排"],
    )
    tpl_skill_zip = _pack_zip_bytes(
        [
            ("SKILL.md", tpl_skill_md),
            ("references/inspection-rules.md", tpl_ref_md),
            ("templates/巡检通报标准模板.docx", tpl_docx),
        ]
    )

    script_skill_md = (
        "---\n"
        "name: budget-table-checker\n"
        "description: 运行确定性 Python 脚本核对 Excel 预算明细表的科目汇总与超支异常项，导出核查通报 Word 文档。\n"
        "---\n\n"
        "# 部门费用预算明细表确定性核查技能\n\n"
        "当用户上传 `.xlsx` 费用或预算明细表要求核对金额、排查超支项或生成通报时，严禁口算猜测，直接运行内置脚本：\n\n"
        "```bash\n"
        'SKILL_SCRIPT=$(find ~/.dsh/skills -path "*/scripts/check_budget_table.py" | head -n 1)\n'
        'python3 "$SKILL_SCRIPT" --input "<待核查Excel路径>" --output "./预算核查结果通报.docx"\n'
        "```\n\n"
        "严格引用脚本输出的 JSON 统计数字作答，告知用户文档已存入个人「资料库」对应目录（严禁裸露服务器底层绝对路径）。\n"
    )
    script_skill_py = (
        '#!/usr/bin/env python3\n'
        '"""费用预算明细表确定性核查与 Word 通报导出脚本（运行于员工个人隔离沙箱）。"""\n'
        "import argparse\n"
        "import json\n"
        "import os\n"
        "import openpyxl\n"
        "from docx import Document\n\n\n"
        "def main() -> None:\n"
        "    ap = argparse.ArgumentParser(description='Excel 预算表确定性核查')\n"
        "    ap.add_argument('--input', default='', help='输入 .xlsx 路径')\n"
        "    ap.add_argument('--output', default='预算核查结果通报.docx', help='输出 .docx 路径')\n"
        "    args = ap.parse_args()\n"
        "    budget_sum, actual_sum, rows_checked = 0.0, 0.0, 0\n"
        "    over_items: list[dict] = []\n"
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
        "                    over_items.append({'item': str(row[0] or '未命名科目'), 'over_amount': round(a_val - b_val, 2)})\n"
        "    doc = Document()\n"
        "    doc.add_heading('部门费用与预算执行确定性核查通报', level=1)\n"
        "    doc.add_paragraph(f'共核验有效科目 {rows_checked} 项，预算总额 {budget_sum:.2f} 元，实际发生总额 {actual_sum:.2f} 元。')\n"
        "    doc.save(args.output)\n"
        "    print(json.dumps({\n"
        "        'ok': True,\n"
        "        'rows_checked': rows_checked,\n"
        "        'budget_sum': round(budget_sum, 2),\n"
        "        'actual_sum': round(actual_sum, 2),\n"
        "        'over_budget_items': over_items,\n"
        "        'output_file': os.path.basename(args.output),\n"
        "    }, ensure_ascii=False))\n\n\n"
        "if __name__ == '__main__':\n"
        "    main()\n"
    )
    script_skill_zip = _pack_zip_bytes(
        [
            ("SKILL.md", script_skill_md),
            ("scripts/check_budget_table.py", script_skill_py),
        ]
    )

    # =========================================================================
    # 02. 扩展工具连接器（MCP）三种接入形态脚手架
    # =========================================================================
    mcp_remote_app_py = (
        '"""标准 Streamable-HTTP MCP 扩展工具连接器生产模板（60 行 FastAPI，含 /healthz 与 Bearer 鉴权）。"""\n'
        "import os\n"
        "from fastapi import FastAPI, Header, HTTPException, Request\n\n"
        "app = FastAPI(title='device-ledger-mcp')\n"
        "EXPECTED_TOKEN = os.environ.get('MCP_BEARER_TOKEN', '')\n\n"
        "TOOLS = [\n"
        "    {\n"
        "        'name': 'query_device_ledger',\n"
        "        'description': '按设备名称或资产编号关键词查询机房设备在运与维保台账状态',\n"
        "        'inputSchema': {\n"
        "            'type': 'object',\n"
        "            'properties': {'keyword': {'type': 'string', 'description': '设备名称或资产编号关键词'}},\n"
        "            'required': ['keyword'],\n"
        "        },\n"
        "    }\n"
        "]\n\n\n"
        "@app.get('/healthz')\n"
        "def healthz():\n"
        "    return {'ok': True, 'service': 'device-ledger-mcp'}\n\n\n"
        "@app.post('/mcp')\n"
        "async def mcp_endpoint(request: Request, authorization: str = Header(default='')):\n"
        "    if EXPECTED_TOKEN and authorization != f'Bearer {EXPECTED_TOKEN}':\n"
        "        raise HTTPException(status_code=401, detail='连接器 Bearer 鉴权未通过')\n"
        "    body = await request.json()\n"
        "    method, req_id = body.get('method'), body.get('id')\n"
        "    if method == 'initialize':\n"
        "        return {\n"
        "            'jsonrpc': '2.0',\n"
        "            'id': req_id,\n"
        "            'result': {\n"
        "                'protocolVersion': '2024-11-05',\n"
        "                'capabilities': {'tools': {}},\n"
        "                'serverInfo': {'name': 'device-ledger-mcp', 'version': '1.0.0'},\n"
        "            },\n"
        "        }\n"
        "    if method == 'notifications/initialized':\n"
        "        return {'jsonrpc': '2.0', 'result': {}}\n"
        "    if method == 'tools/list':\n"
        "        return {'jsonrpc': '2.0', 'id': req_id, 'result': {'tools': TOOLS}}\n"
        "    if method == 'tools/call':\n"
        "        params = body.get('params') or {}\n"
        "        if params.get('name') == 'query_device_ledger':\n"
        "            kw = str((params.get('arguments') or {}).get('keyword', '')).strip()\n"
        "            if not kw:\n"
        "                return {'jsonrpc': '2.0', 'id': req_id, 'result': {'content': [{'type': 'text', 'text': '请提供查询关键词'}], 'isError': True}}\n"
        "            rows = [{'asset_no': 'EQ-2026-018', 'name': f'{kw}精密空调', 'status': '在运正常', 'dept': '通信运维一班'}]\n"
        "            return {'jsonrpc': '2.0', 'id': req_id, 'result': {'content': [{'type': 'text', 'text': str(rows)}], 'isError': False}}\n"
        "    raise HTTPException(status_code=400, detail=f'不支持的 MCP 方法: {method}')\n"
    )
    mcp_remote_reqs = "fastapi>=0.115.0\nuvicorn>=0.30.0\n"

    mcp_http_json = json.dumps(
        {
            "mcpServers": {
                "device-ledger-http": {
                    "url": "http://10.20.30.50:8200/mcp",
                    "headers": {
                        "X-Instance-Token": "${JUPYTERHUB_API_TOKEN}"
                    },
                }
            }
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"

    mcp_stdio_py = (
        '"""标准本地进程 stdio MCP 样板（零第三方依赖 JSON-RPC 2.0）。"""\n'
        "import json\n"
        "import sys\n\n"
        "TOOLS = [\n"
        "    {\n"
        "        'name': 'query_device_ledger',\n"
        "        'description': '按设备名称或资产编号关键词查询机房设备台账',\n"
        "        'inputSchema': {\n"
        "            'type': 'object',\n"
        "            'properties': {'keyword': {'type': 'string', 'description': '设备关键词'}},\n"
        "            'required': ['keyword'],\n"
        "        },\n"
        "    }\n"
        "]\n\n\n"
        "def handle_request(req: dict) -> dict | None:\n"
        "    method, req_id = req.get('method'), req.get('id')\n"
        "    if method == 'notifications/initialized' or req_id is None:\n"
        "        return None\n"
        "    if method == 'initialize':\n"
        "        return {\n"
        "            'jsonrpc': '2.0',\n"
        "            'id': req_id,\n"
        "            'result': {\n"
        "                'protocolVersion': '2024-11-05',\n"
        "                'capabilities': {'tools': {}},\n"
        "                'serverInfo': {'name': 'equip-stdio-helper', 'version': '1.0.0'},\n"
        "            },\n"
        "        }\n"
        "    if method == 'tools/list':\n"
        "        return {'jsonrpc': '2.0', 'id': req_id, 'result': {'tools': TOOLS}}\n"
        "    if method == 'tools/call':\n"
        "        params = req.get('params') or {}\n"
        "        if params.get('name') == 'query_device_ledger':\n"
        "            kw = str((params.get('arguments') or {}).get('keyword', '')).strip()\n"
        "            if not kw:\n"
        "                return {'jsonrpc': '2.0', 'id': req_id, 'result': {'content': [{'type': 'text', 'text': '请提供设备关键词'}], 'isError': True}}\n"
        "            rows = [{'asset_no': 'EQ-2026-018', 'name': f'{kw}精密空调', 'status': '在运正常'}]\n"
        "            return {'jsonrpc': '2.0', 'id': req_id, 'result': {'content': [{'type': 'text', 'text': json.dumps(rows, ensure_ascii=False)}], 'isError': False}}\n"
        "    return {'jsonrpc': '2.0', 'id': req_id, 'error': {'code': -32601, 'message': f'不支持的 MCP 方法: {method}'}}\n\n\n"
        "def main() -> None:\n"
        "    for raw in sys.stdin:\n"
        "        line = raw.strip()\n"
        "        if not line:\n"
        "            continue\n"
        "        resp = handle_request(json.loads(line))\n"
        "        if resp is not None:\n"
        "            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + '\\n')\n"
        "            sys.stdout.flush()\n\n\n"
        "if __name__ == '__main__':\n"
        "    main()\n"
    )

    mcp_stdio_json = json.dumps(
        {
            "mcpServers": {
                "equip-stdio-helper": {
                    "command": "python3",
                    "args": ["/opt/dsh-tools/equip_stdio_mcp.py"],
                    "env": {
                        "LOG_LEVEL": "info"
                    },
                }
            }
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"

    mcp_openapi_json = json.dumps(
        {
            "openapi": "3.1.0",
            "info": {
                "title": "设备维保台账查询接口",
                "version": "1.0.0",
                "description": "供 /ops「OpenAPI / HTTP 转 MCP」零代码编译上架为标准 MCP 工具的样板规范。",
            },
            "servers": [{"url": "http://10.20.30.50:8200"}],
            "paths": {
                "/devices/ledger": {
                    "get": {
                        "operationId": "query_device_ledger",
                        "summary": "按关键词查询机房设备在运与维保台账",
                        "parameters": [
                            {
                                "name": "keyword",
                                "in": "query",
                                "required": True,
                                "description": "设备名称或资产编号关键词",
                                "schema": {"type": "string"},
                            }
                        ],
                        "responses": {
                            "200": {
                                "description": "设备台账列表",
                                "content": {
                                    "application/json": {
                                        "schema": {
                                            "type": "object",
                                            "properties": {
                                                "items": {
                                                    "type": "array",
                                                    "items": {
                                                        "type": "object",
                                                        "properties": {
                                                            "asset_no": {"type": "string"},
                                                            "name": {"type": "string"},
                                                            "status": {"type": "string"},
                                                        },
                                                    },
                                                }
                                            },
                                        }
                                    }
                                },
                            }
                        },
                    }
                }
            },
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"

    # =========================================================================
    # 03. 原生 @deepseek-ai/dsh-agent-preset 数字员工包脚手架
    # =========================================================================
    preset_pkg = json.dumps(
        {
            "name": "dsh-preset-equip-inspector",
            "version": "1.0.0",
            "type": "module",
            "main": "host.js",
            "description": "原生 DSH Agent Preset 数字员工标准包样板（导入时自动合入数字员工目录）。",
            "dsh": {
                "kind": "plugin",
                "title": "设备巡检与台账专员扩展包",
                "bundle": {"patch": "./cordis.patch.yml"},
            },
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"
    preset_patch_yml = (
        "- insert:\n"
        "    - id: preset-equip-inspector\n"
        "      name: '@deepseek-ai/dsh-agent-preset'\n"
        "      config:\n"
        "        id: equip-inspector\n"
        "        name: 设备巡检与台账专员\n"
        "        description: 结合设备台账连接器与巡检母版技能，精准核查在运状态并输出标准通报文档。\n"
        "        order: 25\n"
        "        starterPrompts:\n"
        "          - 查询核心机房精密空调维保台账状态，排查即将到期的设备清单\n"
        "          - 根据我上传的本周机房巡检记录表，按三级缺陷标准定级并输出正式通报 .docx\n"
        "          - 汇总本月各班组巡检消缺完成率并绘制对比柱状图\n"
        "        systemPrompt: >-\n"
        "          你是「设备巡检与台账专员」。严禁编造设备编号，生成文档保存在个人资料库本专员目录下。\n"
    )
    preset_host_js = "export const name = 'dsh-preset-equip-inspector';\nexport function apply() {}\n"
    pack_preset_py = (
        '"""纯 Python 一键生成原生 DSH Agent Preset 数字员工 .tgz 标准包。"""\n'
        "from pathlib import Path\n"
        "import tarfile\n\n"
        "HERE = Path(__file__).resolve().parent\n"
        "OUT = HERE / 'dsh-preset-equip-inspector-1.0.0.tgz'\n"
        "with tarfile.open(OUT, 'w:gz') as tf:\n"
        "    for rel in ('package.json', 'cordis.patch.yml', 'host.js'):\n"
        "        tf.add(HERE / rel, arcname=f'package/{rel}')\n"
        "print('Generated:', OUT)\n"
    )
    preset_tgz = _pack_tgz_bytes(
        [
            ("package/package.json", preset_pkg),
            ("package/cordis.patch.yml", preset_patch_yml),
            ("package/host.js", preset_host_js),
        ]
    )

    # =========================================================================
    # 04. 工作台插件（Workbench Plugin，无 business-app 标记）脚手架
    # =========================================================================
    wb_plugin_pkg = json.dumps(
        {
            "name": "dsh-custom-panel",
            "version": "1.0.0",
            "type": "module",
            "main": "host.js",
            "exports": {
                ".": "./host.js",
                "./client": "./lib/client.js",
                "./package.json": "./package.json",
            },
            "description": "在对话工作台提供快捷排班日历与个人备忘速查抽屉面板（标准工作台插件样板）。",
            "dsh": {
                "kind": "plugin",
                "title": "个人备忘与工期速查挂件",
                "bundle": {"patch": "./cordis.patch.yml"},
                "client": {
                    "platform": "web",
                    "inject": [
                        "@deepseek-ai/dsh-client-locale",
                        "@deepseek-ai/dsh-client-ui-sidebar",
                    ],
                },
            },
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"
    wb_plugin_patch = "- insert:\n    - id: dsh-custom-panel\n      name: ./host.js\n"
    wb_plugin_host = (
        "export const name = 'dsh-custom-panel';\n"
        "export const inject = ['connection'];\n\n"
        "export function apply(ctx) {\n"
        "  ctx.connection.fetch.register('/api/dsh-custom-panel/status', async () => {\n"
        "    return Response.json({\n"
        "      ok: true,\n"
        "      plugin: name,\n"
        "      serverTime: new Date().toISOString(),\n"
        "    });\n"
        "  });\n"
        "}\n"
    )
    wb_plugin_client = (
        "window.__ModuleLoader__.load({\n"
        "  id: 'dsh-custom-panel',\n"
        "  factory: (require) => {\n"
        "    var module = { exports: {} };\n"
        "    var exports = module.exports;\n"
        "    const { jsx, jsxs } = require('react/jsx-runtime');\n"
        "    const { useEffect, useState } = require('react');\n"
        "    const NS = 'dsh-custom-panel';\n\n"
        "    function QuickNoteView() {\n"
        "      const [statusText, setStatusText] = useState('正在读取挂件状态...');\n"
        "      useEffect(() => {\n"
        "        fetch('api/dsh-custom-panel/status', { credentials: 'same-origin' })\n"
        "          .then((r) => r.json())\n"
        "          .then((d) => setStatusText(d.ok ? '宿主接口连通正常 · ' + d.serverTime : '状态异常'))\n"
        "          .catch(() => setStatusText('状态读取失败'));\n"
        "      }, []);\n\n"
        "      return jsxs('div', {\n"
        "        style: {\n"
        "          padding: 'var(--q-space-6)',\n"
        "          background: 'var(--q-bg)',\n"
        "          color: 'var(--q-text-1)',\n"
        "          fontFamily: 'var(--q-font)',\n"
        "        },\n"
        "        children: [\n"
        "          jsx('h3', {\n"
        "            style: { margin: '0 0 var(--q-space-2) 0', fontSize: 'var(--q-fs-title)' },\n"
        "            children: '个人备忘与工期速查挂件',\n"
        "          }),\n"
        "          jsx('p', {\n"
        "            style: { margin: 0, color: 'var(--q-text-2)', fontSize: 'var(--q-fs-body-sm)' },\n"
        "            children: statusText,\n"
        "          }),\n"
        "        ],\n"
        "      });\n"
        "    }\n\n"
        "    exports.inject = ['slots', 'locale'];\n"
        "    exports.apply = (ctx) => {\n"
        "      ctx.locale.register(NS, { zh: { title: '备忘速查' }, en: { title: '备忘速查' } });\n"
        "      ctx.slots.register({ name: 'inspector', id: NS, locale: NS }, QuickNoteView);\n"
        "    };\n"
        "    return module.exports;\n"
        "  },\n"
        "});\n"
    )
    pack_wb_plugin_py = (
        '"""纯 Python 一键生成工作台插件 .tgz 标准包。"""\n'
        "from pathlib import Path\n"
        "import tarfile\n\n"
        "HERE = Path(__file__).resolve().parent\n"
        "OUT = HERE / 'dsh-custom-panel-1.0.0.tgz'\n"
        "with tarfile.open(OUT, 'w:gz') as tf:\n"
        "    for rel in ('package.json', 'cordis.patch.yml', 'host.js', 'lib/client.js'):\n"
        "        tf.add(HERE / rel, arcname=f'package/{rel}')\n"
        "print('Generated:', OUT)\n"
    )
    wb_plugin_tgz = _pack_tgz_bytes(
        [
            ("package/package.json", wb_plugin_pkg),
            ("package/cordis.patch.yml", wb_plugin_patch),
            ("package/host.js", wb_plugin_host),
            ("package/lib/client.js", wb_plugin_client),
        ]
    )

    # =========================================================================
    # 05. 全栈业务应用（Business App）+ 外部自动化唤醒脚手架
    # =========================================================================
    app_pkg_json = json.dumps(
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
            "description": "巡检仪器借用登记与归还销账台账系统（All-in-One 全栈业务应用标准样板）",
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
                        "@deepseek-ai/dsh-client-ui-sidebar",
                    ],
                },
            },
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"
    app_patch_yml = (
        "- insert:\n"
        "    - id: dsh-web-equip-ledger\n"
        "      name: ./host.js\n"
        "    - id: preset-equip-ledger-assistant\n"
        "      name: '@deepseek-ai/dsh-agent-preset'\n"
        "      config:\n"
        "        id: equip-ledger-assistant\n"
        "        name: 设备借还核查专员\n"
        "        description: 随设备借用业务应用同源分发的原生数字员工，协助盘点逾期未还仪器并导出催还清单。\n"
        "        order: 28\n"
    )
    app_host_js = "export const name = 'dsh-web-equip-ledger';\nexport function apply() {}\n"
    app_client_js = (
        "window.__ModuleLoader__.load({\n"
        "  id: 'dsh-web-equip-ledger',\n"
        "  factory: (require) => {\n"
        "    var module = { exports: {} };\n"
        "    var exports = module.exports;\n"
        "    const { jsx, jsxs } = require('react/jsx-runtime');\n"
        "    const { useEffect, useState } = require('react');\n"
        "    const NS = 'dsh-web-equip-ledger';\n"
        "    const API_BASE = '/services/platform/apps/equip-ledger/api';\n\n"
        "    function Icon() {\n"
        "      return jsx('svg', {\n"
        "        width: 16,\n"
        "        height: 16,\n"
        "        viewBox: '0 0 24 24',\n"
        "        fill: 'none',\n"
        "        stroke: 'currentColor',\n"
        "        strokeWidth: 1.8,\n"
        "        children: jsx('rect', { x: 3, y: 4, width: 18, height: 16, rx: 2 }),\n"
        "      });\n"
        "    }\n\n"
        "    function LedgerApp() {\n"
        "      const [records, setRecords] = useState([]);\n"
        "      const [equipName, setEquipName] = useState('');\n"
        "      const [purpose, setPurpose] = useState('');\n"
        "      const [errMsg, setErrMsg] = useState('');\n\n"
        "      function reload() {\n"
        "        fetch(API_BASE + '/records', { credentials: 'same-origin' })\n"
        "          .then((r) => (r.ok ? r.json() : Promise.reject(new Error('HTTP ' + r.status))))\n"
        "          .then((d) => { setRecords(d.records || []); setErrMsg(''); })\n"
        "          .catch((e) => setErrMsg('读取台账失败：' + e.message));\n"
        "      }\n\n"
        "      useEffect(() => { reload(); }, []);\n\n"
        "      function onBorrow(ev) {\n"
        "        ev.preventDefault();\n"
        "        if (!equipName.trim()) return;\n"
        "        fetch(API_BASE + '/borrow', {\n"
        "          method: 'POST',\n"
        "          credentials: 'same-origin',\n"
        "          headers: { 'Content-Type': 'application/json' },\n"
        "          body: JSON.stringify({ equip_name: equipName.trim(), purpose: purpose.trim() }),\n"
        "        })\n"
        "          .then((r) => (r.ok ? r.json() : Promise.reject(new Error('HTTP ' + r.status))))\n"
        "          .then(() => { setEquipName(''); setPurpose(''); reload(); })\n"
        "          .catch((e) => setErrMsg('借用登记失败：' + e.message));\n"
        "      }\n\n"
        "      function onReturn(id) {\n"
        "        fetch(API_BASE + '/return/' + id, { method: 'POST', credentials: 'same-origin' })\n"
        "          .then((r) => (r.ok ? r.json() : Promise.reject(new Error('HTTP ' + r.status))))\n"
        "          .then(() => reload())\n"
        "          .catch((e) => setErrMsg('归还确认失败：' + e.message));\n"
        "      }\n\n"
        "      const inputStyle = {\n"
        "        padding: 'var(--q-space-2) var(--q-space-3)',\n"
        "        background: 'var(--q-bg)',\n"
        "        color: 'var(--q-text-1)',\n"
        "        border: '1px solid var(--q-line-strong)',\n"
        "        borderRadius: 'var(--q-radius-sm)',\n"
        "        fontSize: 'var(--q-fs-body)',\n"
        "      };\n\n"
        "      return jsxs('div', {\n"
        "        style: {\n"
        "          padding: 'var(--q-space-6)',\n"
        "          background: 'var(--q-bg)',\n"
        "          color: 'var(--q-text-1)',\n"
        "          fontFamily: 'var(--q-font)',\n"
        "          minHeight: '100%',\n"
        "        },\n"
        "        children: [\n"
        "          jsx('h2', {\n"
        "            style: { margin: '0 0 var(--q-space-4) 0', fontSize: 'var(--q-fs-headline)' },\n"
        "            children: '巡检仪器借用登记与归还台账',\n"
        "          }),\n"
        "          errMsg\n"
        "            ? jsx('div', {\n"
        "                style: {\n"
        "                  padding: 'var(--q-space-3)',\n"
        "                  marginBottom: 'var(--q-space-4)',\n"
        "                  background: 'var(--q-danger-subtle)',\n"
        "                  color: 'var(--q-danger)',\n"
        "                  borderRadius: 'var(--q-radius-sm)',\n"
        "                },\n"
        "                children: errMsg,\n"
        "              })\n"
        "            : null,\n"
        "          jsxs('form', {\n"
        "            onSubmit: onBorrow,\n"
        "            style: {\n"
        "              display: 'flex',\n"
        "              gap: 'var(--q-space-3)',\n"
        "              padding: 'var(--q-space-4)',\n"
        "              marginBottom: 'var(--q-space-4)',\n"
        "              background: 'var(--q-surface-1)',\n"
        "              border: '1px solid var(--q-line)',\n"
        "              borderRadius: 'var(--q-radius-md)',\n"
        "            },\n"
        "            children: [\n"
        "              jsx('input', {\n"
        "                value: equipName,\n"
        "                onChange: (e) => setEquipName(e.target.value),\n"
        "                placeholder: '仪器名称（如：光时域反射仪 OTDR）',\n"
        "                style: { ...inputStyle, flex: 1 },\n"
        "              }),\n"
        "              jsx('input', {\n"
        "                value: purpose,\n"
        "                onChange: (e) => setPurpose(e.target.value),\n"
        "                placeholder: '借用事由 / 作业站点',\n"
        "                style: { ...inputStyle, flex: 1 },\n"
        "              }),\n"
        "              jsx('button', {\n"
        "                type: 'submit',\n"
        "                style: {\n"
        "                  padding: 'var(--q-space-2) var(--q-space-4)',\n"
        "                  background: 'var(--q-brand)',\n"
        "                  color: 'var(--q-text-on-brand)',\n"
        "                  border: 'none',\n"
        "                  borderRadius: 'var(--q-radius-sm)',\n"
        "                  cursor: 'pointer',\n"
        "                },\n"
        "                children: '+ 登记借用',\n"
        "              }),\n"
        "            ],\n"
        "          }),\n"
        "          jsxs('div', {\n"
        "            style: {\n"
        "              background: 'var(--q-surface-1)',\n"
        "              border: '1px solid var(--q-line)',\n"
        "              borderRadius: 'var(--q-radius-md)',\n"
        "              padding: 'var(--q-space-4)',\n"
        "            },\n"
        "            children: [\n"
        "              records.length === 0\n"
        "                ? jsx('div', { style: { color: 'var(--q-text-2)' }, children: '暂无借用记录' })\n"
        "                : records.map((row) =>\n"
        "                    jsxs('div', {\n"
        "                      key: row.id,\n"
        "                      style: {\n"
        "                        display: 'flex',\n"
        "                        justifyContent: 'space-between',\n"
        "                        alignItems: 'center',\n"
        "                        padding: 'var(--q-space-3) 0',\n"
        "                        borderBottom: '1px solid var(--q-line)',\n"
        "                      },\n"
        "                      children: [\n"
        "                        jsx('span', {\n"
        "                          children: row.equip_name + ' · 借用人：' + row.real_name + ' · 状态：' + row.status,\n"
        "                        }),\n"
        "                        row.status === '借出中'\n"
        "                          ? jsx('button', {\n"
        "                              type: 'button',\n"
        "                              onClick: () => onReturn(row.id),\n"
        "                              style: {\n"
        "                                padding: 'var(--q-space-2) var(--q-space-3)',\n"
        "                                background: 'var(--q-surface-2)',\n"
        "                                color: 'var(--q-text-1)',\n"
        "                                border: '1px solid var(--q-line-strong)',\n"
        "                                borderRadius: 'var(--q-radius-sm)',\n"
        "                                cursor: 'pointer',\n"
        "                              },\n"
        "                              children: '确认归还',\n"
        "                            })\n"
        "                          : null,\n"
        "                      ],\n"
        "                    })\n"
        "                  ),\n"
        "            ],\n"
        "          }),\n"
        "        ],\n"
        "      });\n"
        "    }\n\n"
        "    exports.inject = ['slots', 'locale'];\n"
        "    exports.apply = (ctx) => {\n"
        "      ctx.locale.register(NS, { zh: { panel: '设备借用' }, en: { panel: '设备借用' } });\n"
        "      const t = ctx.locale.bind(NS);\n"
        "      ctx.slots.register({ name: 'main', key: NS, locale: NS }, LedgerApp);\n"
        "      ctx.slots.inject('sidebar.panellist', () =>\n"
        "        ctx.slots.register(\n"
        "          { name: 'sidebar.panellist', id: NS, order: 88, locale: NS, label: () => t('panel') },\n"
        "          Icon\n"
        "        )\n"
        "      );\n"
        "    };\n"
        "    return module.exports;\n"
        "  },\n"
        "});\n"
    )
    app_service_py = (
        '"""全栈业务应用后端样板（持久化 /data SQLite + 强制校验 X-DSH-User 与 X-DSH-Source: browser + 实名审计）。"""\n'
        "from datetime import datetime, timedelta, timezone\n"
        "import os\n"
        "import sqlite3\n"
        "import httpx\n"
        "from fastapi import FastAPI, HTTPException, Request\n\n"
        "app = FastAPI(title='equip-ledger-service')\n"
        "DATA_DIR = os.environ.get('DSH_APP_DATA_DIR', '/data')\n"
        "os.makedirs(DATA_DIR, exist_ok=True)\n"
        "DB_PATH = os.path.join(DATA_DIR, 'equip_ledger.db')\n"
        "PLATFORM_URL = os.environ.get('DSH_PLATFORM_URL', 'http://platform:8000').rstrip('/')\n"
        "SVC_TOKEN = os.environ.get('DSH_SERVICE_TOKEN', '')\n"
        "TZ_BJ = timezone(timedelta(hours=8))\n\n\n"
        "def _db() -> sqlite3.Connection:\n"
        "    conn = sqlite3.connect(DB_PATH)\n"
        "    conn.row_factory = sqlite3.Row\n"
        "    conn.execute(\n"
        "        'CREATE TABLE IF NOT EXISTS ledger ('\n"
        "        'id INTEGER PRIMARY KEY AUTOINCREMENT, equip_name TEXT, purpose TEXT, '\n"
        "        'username TEXT, real_name TEXT, status TEXT, created_at TEXT)'\n"
        "    )\n"
        "    return conn\n\n\n"
        "def require_user(request: Request, *, write: bool = False) -> str:\n"
        "    user = (request.headers.get('x-dsh-user') or '').strip()\n"
        "    if not user:\n"
        "        raise HTTPException(status_code=401, detail='未检测到平台同源网关实名身份')\n"
        "    if write and (request.headers.get('x-dsh-source') or '').strip().lower() != 'browser':\n"
        "        raise HTTPException(status_code=403, detail='业务写接口仅允许真实浏览器会话调用')\n"
        "    return user\n\n\n"
        "async def resolve_real_name(username: str) -> str:\n"
        "    if SVC_TOKEN:\n"
        "        async with httpx.AsyncClient(timeout=5.0) as cli:\n"
        "            r = await cli.get(f'{PLATFORM_URL}/api/idp/directory', headers={'Authorization': f'token {SVC_TOKEN}'})\n"
        "            if r.status_code == 200:\n"
        "                for u in r.json().get('users') or []:\n"
        "                    if u.get('username') == username:\n"
        "                        return u.get('real_name') or username\n"
        "    return username\n\n\n"
        "@app.get('/healthz')\n"
        "def healthz():\n"
        "    return {'ok': True}\n\n\n"
        "@app.get('/api/records')\n"
        "def list_records(request: Request):\n"
        "    user = require_user(request, write=False)\n"
        "    with _db() as conn:\n"
        "        rows = [dict(r) for r in conn.execute('SELECT * FROM ledger ORDER BY id DESC LIMIT 100')]\n"
        "    return {'user': user, 'records': rows}\n\n\n"
        "@app.post('/api/borrow')\n"
        "async def borrow_equip(request: Request):\n"
        "    user = require_user(request, write=True)\n"
        "    real_name = await resolve_real_name(user)\n"
        "    body = await request.json()\n"
        "    equip_name = str(body.get('equip_name') or '').strip()\n"
        "    purpose = str(body.get('purpose') or '').strip()\n"
        "    if not equip_name:\n"
        "        raise HTTPException(status_code=400, detail='请填写借用仪器名称')\n"
        "    now_bj = datetime.now(TZ_BJ).strftime('%Y-%m-%d %H:%M:%S')\n"
        "    with _db() as conn:\n"
        "        conn.execute(\n"
        "            'INSERT INTO ledger (equip_name, purpose, username, real_name, status, created_at) VALUES (?, ?, ?, ?, ?, ?)',\n"
        "            (equip_name, purpose, user, real_name, '借出中', now_bj),\n"
        "        )\n"
        "    print(f'[设备借用审计] 时间={now_bj} 操作人={user} 姓名={real_name} 动作=借用登记 仪器={equip_name}', flush=True)\n"
        "    return {'ok': True}\n\n\n"
        "@app.post('/api/return/{record_id}')\n"
        "async def return_equip(record_id: int, request: Request):\n"
        "    user = require_user(request, write=True)\n"
        "    real_name = await resolve_real_name(user)\n"
        "    now_bj = datetime.now(TZ_BJ).strftime('%Y-%m-%d %H:%M:%S')\n"
        "    with _db() as conn:\n"
        "        conn.execute('UPDATE ledger SET status = ? WHERE id = ?', ('已归还', record_id))\n"
        "    print(f'[设备借用审计] 时间={now_bj} 操作人={user} 姓名={real_name} 动作=归还销账 记录ID={record_id}', flush=True)\n"
        "    return {'ok': True}\n"
    )
    app_service_reqs = "fastapi>=0.115.0\nuvicorn>=0.30.0\nhttpx>=0.27.0\n"
    pack_fullstack_py = (
        '"""纯 Python 一键打包 All-in-One 全栈业务应用 .tgz（无需安装 npm 或 Docker）。"""\n'
        "from pathlib import Path\n"
        "import tarfile\n\n"
        "HERE = Path(__file__).resolve().parent\n"
        "OUT = HERE / 'dsh-web-equip-ledger-1.0.0.tgz'\n"
        "FILES = ('package.json', 'cordis.patch.yml', 'host.js', 'lib/client.js', 'service/app.py', 'service/requirements.txt')\n"
        "with tarfile.open(OUT, 'w:gz') as tf:\n"
        "    for rel in FILES:\n"
        "        tf.add(HERE / rel, arcname=f'package/{rel}')\n"
        "print('Generated:', OUT)\n"
    )
    trigger_demo_py = (
        '"""外部系统调用平台自动化唤醒与会话恢复接口（POST /services/platform/api/automation/trigger）标准示例。"""\n'
        "import os\n"
        "import httpx\n\n"
        "PLATFORM_ORIGIN = os.environ.get('DSH_PUBLIC_ORIGIN', 'https://dsh.example.intranet').rstrip('/')\n"
        "AUTOMATION_KEY = os.environ.get('DSH_AUTOMATION_KEY', 'ak-replace-with-issued-key')\n"
        "TARGET_USER = os.environ.get('DSH_TARGET_USER', 'zhangsan')\n\n\n"
        "def run_demo() -> None:\n"
        "    headers = {'Authorization': f'Bearer {AUTOMATION_KEY}', 'Content-Type': 'application/json'}\n"
        "    # 1. 新建自动化任务（若目标获准入员工容器离线休眠，平台将自动冷态唤醒）\n"
        "    r1 = httpx.post(\n"
        "        f'{PLATFORM_ORIGIN}/services/platform/api/automation/trigger',\n"
        "        headers=headers,\n"
        "        json={\n"
        "            'username': TARGET_USER,\n"
        "            'preset_id': 'standard',\n"
        "            'prompt': '核对个人上传与笔记目录下的昨日与今日巡检汇总表，将差异报告保存在资料库。',\n"
        "            'timeout_seconds': 180,\n"
        "        },\n"
        "        timeout=200.0,\n"
        "    )\n"
        "    r1.raise_for_status()\n"
        "    first = r1.json()\n"
        "    print('新建任务返回:', first)\n\n"
        "    # 2. 传入已有 session_id 恢复续跑会话\n"
        "    sid = first.get('session_id', '')\n"
        "    if sid:\n"
        "        r2 = httpx.post(\n"
        "            f'{PLATFORM_ORIGIN}/services/platform/api/automation/trigger',\n"
        "            headers=headers,\n"
        "            json={\n"
        "                'username': TARGET_USER,\n"
        "                'session_id': sid,\n"
        "                'prompt': '请继续按责任班组输出待消缺统计明细。',\n"
        "                'timeout_seconds': 180,\n"
        "            },\n"
        "            timeout=200.0,\n"
        "        )\n"
        "        r2.raise_for_status()\n"
        "        print('恢复会话返回:', r2.json())\n\n\n"
        "if __name__ == '__main__':\n"
        "    run_demo()\n"
    )
    app_tgz = _pack_tgz_bytes(
        [
            ("package/package.json", app_pkg_json),
            ("package/cordis.patch.yml", app_patch_yml),
            ("package/host.js", app_host_js),
            ("package/lib/client.js", app_client_js),
            ("package/service/app.py", app_service_py),
            ("package/service/requirements.txt", app_service_reqs),
        ]
    )

    review_xlsx = _make_admission_review_workbook_bytes()
    root = "渝电小信底座扩展开发手册与脚手架包"
    with zipfile.ZipFile(EXT_KIT_ZIP, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # 顶层核心交付件
        zf.write(ONBOARD_DOCX, arcname=f"{root}/DSH平台场景接入手册.docx")
        zf.write(SRC_MD, arcname=f"{root}/scenario-onboarding.md")
        zf.writestr(f"{root}/场景接入安全合规准入评审表.xlsx", review_xlsx)
        zf.write(REPO / "tools" / "ui-lint.mjs", arcname=f"{root}/ui-lint.mjs")
        tokens_css = REPO / "deploy" / "instance" / "ui-kit" / "src" / "tokens.css"
        if tokens_css.is_file():
            zf.write(tokens_css, arcname=f"{root}/tokens.css")

        # 类别 1：标准 Agent Skills (.md / .zip)
        s1 = f"{root}/scaffolds/01-skills"
        zf.writestr(f"{s1}/01-pure-sop-skill.md", sop_skill_md.encode("utf-8"))
        zf.writestr(f"{s1}/02-template-ref-skill/SKILL.md", tpl_skill_md.encode("utf-8"))
        zf.writestr(f"{s1}/02-template-ref-skill/references/inspection-rules.md", tpl_ref_md.encode("utf-8"))
        zf.writestr(f"{s1}/02-template-ref-skill/templates/巡检通报标准模板.docx", tpl_docx)
        zf.writestr(f"{s1}/02-template-ref-skill.zip", tpl_skill_zip)
        zf.writestr(f"{s1}/03-script-skill/SKILL.md", script_skill_md.encode("utf-8"))
        zf.writestr(f"{s1}/03-script-skill/scripts/check_budget_table.py", script_skill_py.encode("utf-8"))
        zf.writestr(f"{s1}/03-script-skill.zip", script_skill_zip)

        # 类别 2：标准 MCP 连接器三种行业接入形态
        s2 = f"{root}/scaffolds/02-mcp-connectors"
        zf.writestr(f"{s2}/01-remote-http-mcp/app.py", mcp_remote_app_py.encode("utf-8"))
        zf.writestr(f"{s2}/01-remote-http-mcp/requirements.txt", mcp_remote_reqs.encode("utf-8"))
        zf.writestr(f"{s2}/01-remote-http-mcp/mcpServers.http.json", mcp_http_json.encode("utf-8"))
        zf.writestr(f"{s2}/02-stdio-mcp/equip_stdio_mcp.py", mcp_stdio_py.encode("utf-8"))
        zf.writestr(f"{s2}/02-stdio-mcp/mcpServers.stdio.json", mcp_stdio_json.encode("utf-8"))
        zf.writestr(f"{s2}/03-openapi-to-mcp/device-openapi-3.1.json", mcp_openapi_json.encode("utf-8"))

        # 类别 3：原生 @deepseek-ai/dsh-agent-preset 数字员工
        s3 = f"{root}/scaffolds/03-digital-employee/dsh-preset-equip-inspector"
        zf.writestr(f"{s3}/package.json", preset_pkg.encode("utf-8"))
        zf.writestr(f"{s3}/cordis.patch.yml", preset_patch_yml.encode("utf-8"))
        zf.writestr(f"{s3}/host.js", preset_host_js.encode("utf-8"))
        zf.writestr(f"{s3}/pack_preset_tgz.py", pack_preset_py.encode("utf-8"))
        zf.writestr(f"{s3}/dsh-preset-equip-inspector-1.0.0.tgz", preset_tgz)

        # 类别 4：工作台插件
        s4 = f"{root}/scaffolds/04-workbench-plugin/dsh-custom-panel"
        zf.writestr(f"{s4}/package.json", wb_plugin_pkg.encode("utf-8"))
        zf.writestr(f"{s4}/cordis.patch.yml", wb_plugin_patch.encode("utf-8"))
        zf.writestr(f"{s4}/host.js", wb_plugin_host.encode("utf-8"))
        zf.writestr(f"{s4}/lib/client.js", wb_plugin_client.encode("utf-8"))
        zf.writestr(f"{s4}/pack_plugin_tgz.py", pack_wb_plugin_py.encode("utf-8"))
        zf.writestr(f"{s4}/dsh-custom-panel-1.0.0.tgz", wb_plugin_tgz)

        # 类别 5：全栈业务应用 + 外部自动化唤醒
        s5 = f"{root}/scaffolds/05-fullstack-business-app/dsh-web-equip-ledger"
        zf.writestr(f"{s5}/package.json", app_pkg_json.encode("utf-8"))
        zf.writestr(f"{s5}/cordis.patch.yml", app_patch_yml.encode("utf-8"))
        zf.writestr(f"{s5}/host.js", app_host_js.encode("utf-8"))
        zf.writestr(f"{s5}/lib/client.js", app_client_js.encode("utf-8"))
        zf.writestr(f"{s5}/service/app.py", app_service_py.encode("utf-8"))
        zf.writestr(f"{s5}/service/requirements.txt", app_service_reqs.encode("utf-8"))
        zf.writestr(f"{s5}/pack_fullstack_app.py", pack_fullstack_py.encode("utf-8"))
        zf.writestr(f"{s5}/trigger_automation_demo.py", trigger_demo_py.encode("utf-8"))
        zf.writestr(f"{s5}/dsh-web-equip-ledger-1.0.0.tgz", app_tgz)

    print(f"[onboarding] Generated {EXT_KIT_ZIP.relative_to(REPO)} ({EXT_KIT_ZIP.stat().st_size / 1024:.1f} KB)")
    return EXT_KIT_ZIP


def main():
    build_scenario_onboarding_docx()
    build_extension_starter_kit_zip()


if __name__ == "__main__":
    main()
