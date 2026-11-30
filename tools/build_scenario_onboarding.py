#!/usr/bin/env python3
"""从单一事实源 docs/scenario-onboarding.md 生成《DSH平台场景接入手册.docx》与《信通千问底座扩展开发手册与脚手架包.zip》。

严守 ADR 0006 纯底座边界：
- 手册正文、五级准入体系、十条安全红线与六大技术契约直接解析 docs/scenario-onboarding.md，杜绝双份维护漂移；
- 配套脚手架压缩包内置准入安全评审表（.xlsx）、前端合规扫描器（ui-lint.mjs + tokens.css）及 4 套可直接改写运行的模板；
- 全程不含任何内测明文口令、不含任何具体垂直业务场景名称、不含已退役的 OnlyOffice/团队知识库/凭据保险箱旧词。
"""
from __future__ import annotations

import io
import json
import math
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

REPO = Path(__file__).resolve().parents[1]
SRC_MD = REPO / "docs" / "scenario-onboarding.md"
ONBOARD_DOCX = REPO / "docs" / "DSH平台场景接入手册.docx"
EXT_KIT_ZIP = REPO / "docs" / "信通千问底座扩展开发手册与脚手架包.zip"

HEX_BRAND = "0F6B58"
HEX_BRAND_LIGHT = "E7F2EF"
HEX_ZEBRA = "F5F8F7"
HEX_BORDER = "CFDAD6"

RGB_BRAND = RGBColor(0x0F, 0x6B, 0x58)
RGB_DARK = RGBColor(0x16, 0x1E, 0x1C)
RGB_BODY = RGBColor(0x24, 0x2E, 0x2C)
RGB_MUTED = RGBColor(0x5C, 0x69, 0x66)
RGB_WHITE = RGBColor(0xFF, 0xFF, 0xFF)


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
        _set_run_font(p.add_run(_clean_md_inline(htxt)), size=9.2, bold=True, color=RGB_WHITE)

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
                size=8.8,
                bold=(ci == 0),
                color=RGB_BODY,
            )

    doc.add_paragraph().paragraph_format.space_after = Pt(3)


def build_scenario_onboarding_docx() -> Path:
    md_text = SRC_MD.read_text(encoding="utf-8")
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
    _set_run_font(
        hdr_p.add_run("「信通千问」人工智能平台底座 · 扩展能力准入与业务场景接入开发手册"),
        size=8.5,
        color=RGB_MUTED,
    )
    ftr_p = sec.footer.paragraphs[0]
    ftr_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run_font(
        ftr_p.add_run("平台底座与垂直业务场景解耦标准契约  |  五级准入与安全评审规范"),
        size=8.5,
        color=RGB_MUTED,
    )

    # 封面标题区
    bar = doc.add_table(rows=1, cols=1)
    bar.alignment = WD_TABLE_ALIGNMENT.CENTER
    bc = bar.cell(0, 0)
    bc.width = Cm(16.6)
    _shade_cell(bc, HEX_BRAND)
    _set_cell_margins(bc, top=60, bottom=60, left=140, right=140)
    _set_run_font(
        bc.paragraphs[0].add_run("STATE GRID QINGHENG  ·  SCENARIO ONBOARDING & EXTENSION SDK"),
        size=8.5,
        bold=True,
        color=RGB_WHITE,
    )

    tp = doc.add_paragraph()
    tp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    tp.paragraph_format.space_before = Pt(28)
    tp.paragraph_format.space_after = Pt(6)
    _set_run_font(tp.add_run("「信通千问」平台底座扩展能力与业务场景接入手册"), size=20, bold=True, color=RGB_DARK)

    sp = doc.add_paragraph()
    sp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sp.paragraph_format.space_after = Pt(16)
    _set_run_font(
        sp.add_run("五级扩展准入机制 · 十条安全红线 · 全栈 .tgz 正规插件化接入契约 · 自动化唤醒集成"),
        size=10.5,
        bold=True,
        color=RGB_BRAND,
    )

    lines = md_text.splitlines()
    in_code = False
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
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.5)
            p.paragraph_format.space_after = Pt(4)
            _set_run_font(
                p.add_run("【架构流转示意】详见同目录 scenario-onboarding.md 交互式架构图与下方表格契约。"),
                size=9.5,
                color=RGB_MUTED,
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
            _set_run_font(p.add_run("\n".join(code_buf)), size=8.3, mono=True, color=RGB_DARK)
            doc.add_paragraph().paragraph_format.space_after = Pt(3)
        code_buf = []
        code_lang = ""

    for raw in lines:
        if raw.startswith("```"):
            flush_table()
            if not in_code:
                in_code = True
                code_lang = raw[3:].strip().lower()
                code_buf = []
            else:
                in_code = False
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
        else:
            flush_table()

        if not stripped or stripped == "---":
            continue
        if stripped.startswith("# "):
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
        else:
            p = doc.add_paragraph()
            p.paragraph_format.line_spacing = Pt(18.0)
            p.paragraph_format.space_after = Pt(4)
            _set_run_font(p.add_run(_clean_md_inline(stripped)), size=10.2, color=RGB_BODY)

    flush_table()
    flush_code()

    ONBOARD_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(ONBOARD_DOCX))
    print(f"[onboarding] Generated {ONBOARD_DOCX.relative_to(REPO)} ({ONBOARD_DOCX.stat().st_size / 1024:.1f} KB)")
    return ONBOARD_DOCX


def _make_docx_bytes(title: str, paragraphs: list[str]) -> bytes:
    d = Document()
    d.add_heading(title, level=1)
    for p in paragraphs:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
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
    ws_chk["A1"] = "「信通千问」扩展能力与垂直业务场景准入安全及技术契约评审清单"
    ws_chk["A1"].fill = f_banner
    ws_chk["A1"].font = font_banner
    ws_chk["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws_chk.row_dimensions[1].height = 32

    headers = ["编号", "评审维度", "准入红线与技术验收标准", "适用级别", "承建方自检", "自检举证说明", "平台复核", "复核意见"]
    ws_chk.row_dimensions[2].height = 26
    for ci, h in enumerate(headers, 1):
        c = ws_chk.cell(2, ci, h)
        c.fill = f_head
        c.font = font_head
        c.border = border
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    check_items = [
        ("R-01", "底座解耦红线", "一场景一独立仓库，严禁修改平台底座源码或直接混写底座核心表", "L1-L5", "已满足"),
        ("R-02", "口令零留存红线", "严禁在代码、SKILL.md、日志或配置中硬编码任何账号口令/私钥；受控网页认证统一走个人持久会话实时手登", "L1-L5", "已满足"),
        ("R-03", "离线依赖红线", "构建与运行期 100% 走平台内网软件源（/pypi/simple/、/npm/、/artifacts/），严禁回源公网仓库或带 postinstall 脚本", "L2-L5", "已满足"),
        ("R-04", "网络出站与防 SSRF", "外部 HTTP 请求严守平台出站代理策略，严禁探测 127.0.0.1、云元数据及平台内部容器端口", "L2-L5", "已满足"),
        ("R-05", "实名身份与写防伪", "全栈应用后端通过同源网关注入的 X-DSH-User 识别实名身份，状态修改写接口强制校验 X-DSH-Source: browser", "L5", "不涉及"),
        ("R-06", "个人资料库目录契约", "对话技能产出文件输出至当前专员目录或相对路径，严禁写死 /home/dsh 绝对路径向用户回显，严禁创建 YYYY-MM 日期层", "L1-L3", "已满足"),
        ("R-07", "双主题与界面合规", "前端代码通过 node tools/ui-lint.mjs 扫描 0 违规，全量使用 var(--q-*) 语义令牌完美兼容浅色与深色双外观", "L4-L5", "不涉及"),
        ("R-08", "健康探针与持久化卷", "全栈后端暴露 200 OK 的 GET /healthz 探针，状态数据统一持久化于 /data 挂载卷或独立业务库表", "L4-L5", "不涉及"),
        ("R-09", "最小可见范围授权", "上架默认可见范围为空或指定试点部门子树，严禁未经审批默认向全员强推挂载", "L1-L5", "已满足"),
        ("R-10", "实名业务审计留痕", "关键业务新增、修改、导出、审批动作向标准输出打印含操作人账号与姓名的中文审计日志供 /ops 查阅", "L4-L5", "不涉及"),
    ]
    r_start = 3
    for idx, (cid, dim, std, lvl, def_v) in enumerate(check_items):
        r = r_start + idx
        ws_chk.row_dimensions[r].height = 34
        vals = [cid, dim, std, lvl, def_v, "", "待复核", ""]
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
    for ci, w in enumerate([9, 18, 48, 12, 14, 28, 14, 26], 1):
        ws_chk.column_dimensions[get_column_letter(ci)].width = w

    ws_info.merge_cells("A1:D1")
    ws_info["A1"] = "「信通千问」扩展能力与垂直业务场景准入申请审批单"
    ws_info["A1"].fill = f_banner
    ws_info["A1"].font = font_banner
    ws_info["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws_info.row_dimensions[1].height = 34

    form_rows = [
        ("扩展能力 / 业务场景名称", "", "版本号（语义化版本）", "1.0.0"),
        ("申请单位 / 承建团队", "", "技术负责人及联系方式", ""),
        ("扩展能力分级", "L5-独立全栈业务系统(App)", "标准交付物形态", "全栈业务一体包(.tgz)"),
        ("拟灰度试点组织范围（ISC部门）", "", "正式推广目标组织范围", ""),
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
    for ci, w in enumerate([28, 36, 28, 36], 1):
        ws_info.column_dimensions[get_column_letter(ci)].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_extension_starter_kit_zip() -> Path:
    if EXT_KIT_ZIP.exists():
        EXT_KIT_ZIP.unlink()

    # 示例 1：带 Python 脚本与参考母版的复合 Skill 包
    ex1_skill_md = (
        "---\n"
        "name: budget-table-checker\n"
        "description: 自动核对 Excel 费用预算明细表的科目汇总、超支项并生成核查通报 Word 文档\n"
        "---\n\n"
        "# 部门费用预算明细表自动核查技能\n\n"
        "当用户上传 `.xlsx` 费用预算表或要求核对预算异常并输出通报时，运行本技能内置 Python 核查脚本：\n\n"
        "```bash\n"
        "SKILL_SCRIPT=$(find ~/.dsh/skills -path '*/scripts/check_table.py' | head -n 1)\n"
        "python3 \"$SKILL_SCRIPT\" --input \"<待核查Excel路径>\" --output \"./预算核查结果通报.docx\"\n"
        "```\n\n"
        "严格依据脚本标准输出 JSON 汇报核查结论；生成的 `.docx` 自动归入员工个人资料库对应专员目录（严禁向用户输出服务器底层绝对路径，严禁创建 YYYY-MM 日期文件夹）。\n"
    )
    ex1_py = (
        '"""费用预算明细表自动核查与 Word 通报生成脚本（运行于用户个人隔离容器沙箱）"""\n'
        "import argparse, json, os\n"
        "import openpyxl\n"
        "from docx import Document\n\n"
        "def main():\n"
        "    ap = argparse.ArgumentParser()\n"
        "    ap.add_argument('--input', default='')\n"
        "    ap.add_argument('--output', default='预算核查结果通报.docx')\n"
        "    args = ap.parse_args()\n"
        "    budget_sum, actual_sum, rows_checked = 0.0, 0.0, 0\n"
        "    over_items = []\n"
        "    if args.input and os.path.isfile(args.input):\n"
        "        wb = openpyxl.load_workbook(args.input, data_only=True)\n"
        "        ws = wb.active\n"
        "        for row in list(ws.iter_rows(values_only=True))[1:]:\n"
        "            nums = [float(x) for x in row if isinstance(x, (int, float))]\n"
        "            if len(nums) >= 2:\n"
        "                b_val, a_val = nums[0], nums[1]\n"
        "                budget_sum += b_val; actual_sum += a_val; rows_checked += 1\n"
        "                if a_val > b_val:\n"
        "                    over_items.append({'item': str(row[1] or row[0]), 'over_amount': round(a_val - b_val, 2)})\n"
        "    doc = Document()\n"
        "    doc.add_heading('部门费用与预算自动核查结果通报', level=1)\n"
        "    doc.add_paragraph(f'共核验有效科目 {rows_checked} 项，预算总额 {budget_sum:.2f} 元，实际发生总额 {actual_sum:.2f} 元。')\n"
        "    doc.save(args.output)\n"
        "    print(json.dumps({'ok': True, 'rows_checked': rows_checked, 'over_budget_items': over_items, 'output_file': os.path.basename(args.output)}, ensure_ascii=False))\n\n"
        "if __name__ == '__main__':\n"
        "    main()\n"
    )
    ex1_tpl = _make_docx_bytes("部门预算执行核查通报（随包参考母版）", ["一、核查总体概况", "二、超预算异常明细", "三、整改要求"])
    ex1_zip_buf = io.BytesIO()
    with zipfile.ZipFile(ex1_zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as szf:
        szf.writestr("SKILL.md", ex1_skill_md.encode("utf-8"))
        szf.writestr("scripts/check_table.py", ex1_py.encode("utf-8"))
        szf.writestr("resources/核查通报参考母版.docx", ex1_tpl)

    # 示例 2：受控网页自动操作巡检模板（零口令托管，命中登录页自动触发右侧实时交互手登）
    ex2_skill_md = (
        "---\n"
        "name: portal-web-inspector\n"
        "description: 调用容器内置受控浏览器巡检指定内网门户（遇到登录页自动暂停由员工右侧实时手登）\n"
        "---\n\n"
        "# 门户网页自动巡检技能\n\n"
        "调用本地受控浏览器网关 `127.0.0.1:8931/mcp` 访问目标门户；若返回 `waiting_user_login`，请提示员工在右侧「网页操作」画布亲手完成登录并点击「我已登录，继续任务」：\n\n"
        "```bash\n"
        "PW_SCRIPT=$(find ~/.dsh/skills -path '*/scripts/portal_inspector.py' | head -n 1)\n"
        "python3 \"$PW_SCRIPT\" \"https://www.baidu.com\"\n"
        "```\n"
    )
    ex2_py = (
        '"""通过容器本地 127.0.0.1:8931/mcp 驱动受控浏览器（严守零密码存储与登录页暂停手登契约）"""\n'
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
        "out, _ = rpc({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'browser_navigate', 'arguments': {'url': target}}}, sid)\n"
        "print('巡检目标:', target)\n"
        "print(out[:800])\n"
    )
    ex2_zip_buf = io.BytesIO()
    with zipfile.ZipFile(ex2_zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as szf:
        szf.writestr("SKILL.md", ex2_skill_md.encode("utf-8"))
        szf.writestr("scripts/portal_inspector.py", ex2_py.encode("utf-8"))

    # 示例 3：标准 Streamable-HTTP MCP 连接器模板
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
        "        return {'jsonrpc': '2.0', 'id': rid, 'result': {'content': [{'type': 'text', 'text': f'设备[{kw}]在运正常'}], 'isError': False}}\n"
        "    raise HTTPException(status_code=400, detail=f'Unsupported method: {m}')\n"
    )
    ex3_pack_py = (
        '"""纯 Python 一键生成可上传管理后台的 MCP .tgz 能力包"""\n'
        "import io, json, tarfile\n"
        "manifest = {\n"
        "    'name': 'mcp-device-ledger',\n"
        "    'version': '1.0.0',\n"
        "    'description': '实时查询机房设备与固定资产维保台账接口',\n"
        "    'dsh': {'kind': 'mcp', 'title': '设备维保台账查询', 'mcp': {'transport': 'streamable-http', 'url': 'http://device-mcp:8200/mcp'}},\n"
        "}\n"
        "raw = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\\n').encode('utf-8')\n"
        "with tarfile.open('mcp-device-ledger-1.0.0.tgz', 'w:gz') as tf:\n"
        "    ti = tarfile.TarInfo('package/package.json'); ti.size = len(raw)\n"
        "    tf.addfile(ti, io.BytesIO(raw))\n"
    )

    # 示例 4：正规插件化全栈业务应用一键 .tgz 样板（dsh-web-equip-ledger）
    ex4_pkg_json = json.dumps(
        {
            "name": "dsh-web-equip-ledger",
            "version": "1.0.0",
            "type": "module",
            "main": "host.js",
            "exports": {".": "./host.js", "./client": "./lib/client.js", "./package.json": "./package.json"},
            "description": "巡检仪器借用登记台账（全栈业务应用 .tgz 标准接入样板）",
            "dsh": {
                "kind": "plugin",
                "appKind": "business-app",
                "title": "设备借用",
                "backend": {"serviceName": "equip-ledger", "port": 8000},
                "bundle": {"patch": "./cordis.patch.yml"},
                "client": {
                    "platform": "web",
                    "inject": ["@deepseek-ai/dsh-client-locale", "@deepseek-ai/dsh-client-ui-sidebar"],
                },
            },
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"
    ex4_patch_yml = "- insert:\n    - id: dsh-web-equip-ledger\n      name: ./host.js\n"
    ex4_host_js = "export const name = 'dsh-web-equip-ledger';\nexport function apply() {}\n"
    ex4_client_js = (
        "window.__ModuleLoader__.load({\n"
        "  id: 'dsh-web-equip-ledger',\n"
        "  factory: (require) => {\n"
        "    var module = { exports: {} };\n"
        "    var exports = module.exports;\n"
        "    const { jsx } = require('react/jsx-runtime');\n"
        "    const NS = 'dsh-web-equip-ledger';\n"
        "    function Icon() {\n"
        "      return jsx('svg', { width: 16, height: 16, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 1.8, children: jsx('rect', { x: 3, y: 4, width: 18, height: 16, rx: 2 }) });\n"
        "    }\n"
        "    function Panel() {\n"
        "      return jsx('div', { style: { padding: 28, color: 'var(--q-text-1)', background: 'var(--q-bg)' }, children: '巡检仪器借用登记台账（全栈 .tgz 接入样板）' });\n"
        "    }\n"
        "    exports.inject = ['slots', 'locale'];\n"
        "    exports.apply = (ctx) => {\n"
        "      ctx.locale.register(NS, { zh: { panel: '设备借用' }, en: { panel: '设备借用' } });\n"
        "      const t = ctx.locale.bind(NS);\n"
        "      ctx.slots.register({ name: 'main', key: NS, locale: NS }, Panel);\n"
        "      ctx.slots.inject('sidebar.panellist', () => ctx.slots.register({ name: 'sidebar.panellist', id: NS, order: 88, locale: NS, label: () => t('panel') }, Icon));\n"
        "    };\n"
        "    return module.exports;\n"
        "  },\n"
        "});\n"
    )
    ex4_service_py = (
        '"""全栈业务应用后端样板（校验同源网关 X-DSH-User 与 X-DSH-Source: browser）"""\n'
        "from fastapi import FastAPI, HTTPException, Request\n\n"
        "app = FastAPI()\n\n"
        "@app.get('/healthz')\n"
        "def healthz(): return {'ok': True}\n\n"
        "@app.get('/api/records')\n"
        "def list_records(request: Request):\n"
        "    user = request.headers.get('x-dsh-user') or ''\n"
        "    if not user: raise HTTPException(401, '未检测到平台同源网关实名身份')\n"
        "    return {'user': user, 'records': []}\n"
    )
    ex4_pack_py = (
        '"""纯 Python 一键打包全栈独立业务系统 .tgz（确定性归档）"""\n'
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
            ti.mtime = 0
            tf_app.addfile(ti, io.BytesIO(raw_b))

    review_xlsx = _make_admission_review_workbook_bytes()
    root = "信通千问底座扩展开发手册与脚手架包"
    with zipfile.ZipFile(EXT_KIT_ZIP, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(ONBOARD_DOCX, arcname=f"{root}/00_先看我_DSH平台场景接入手册.docx")
        zf.writestr(f"{root}/01_扩展能力与业务场景准入安全评审表.xlsx", review_xlsx)

        tools_dir = f"{root}/工具与检查脚本"
        zf.write(REPO / "tools" / "ui-lint.mjs", arcname=f"{tools_dir}/ui-lint.mjs")
        tokens_css = REPO / "deploy" / "instance" / "ui-kit" / "src" / "tokens.css"
        if tokens_css.is_file():
            zf.write(tokens_css, arcname=f"{tools_dir}/tokens.css")

        p1 = f"{root}/示例1_带Python脚本与模板的复合Skill包"
        zf.writestr(f"{p1}/budget-table-checker.zip", ex1_zip_buf.getvalue())
        zf.writestr(f"{p1}/源码参考/SKILL.md", ex1_skill_md.encode("utf-8"))
        zf.writestr(f"{p1}/源码参考/scripts/check_table.py", ex1_py.encode("utf-8"))

        p2 = f"{root}/示例2_受控网页自动操作巡检模板"
        zf.writestr(f"{p2}/portal-inspector.zip", ex2_zip_buf.getvalue())
        zf.writestr(f"{p2}/源码参考/SKILL.md", ex2_skill_md.encode("utf-8"))
        zf.writestr(f"{p2}/源码参考/scripts/portal_inspector.py", ex2_py.encode("utf-8"))

        p3 = f"{root}/示例3_标准MCP工具连接器服务端模板"
        zf.writestr(f"{p3}/server.py", ex3_server_py.encode("utf-8"))
        zf.writestr(f"{p3}/pack_mcp_tgz.py", ex3_pack_py.encode("utf-8"))

        p4 = f"{root}/示例4_全栈独立业务系统一键tgz包"
        zf.writestr(f"{p4}/dsh-web-equip-ledger-1.0.0.tgz", ex4_tgz_buf.getvalue())
        zf.writestr(f"{p4}/源码与打包器/pack_fullstack_app.py", ex4_pack_py.encode("utf-8"))
        zf.writestr(f"{p4}/源码与打包器/package.json", ex4_pkg_json.encode("utf-8"))
        zf.writestr(f"{p4}/源码与打包器/cordis.patch.yml", ex4_patch_yml.encode("utf-8"))
        zf.writestr(f"{p4}/源码与打包器/host.js", ex4_host_js.encode("utf-8"))
        zf.writestr(f"{p4}/源码与打包器/lib/client.js", ex4_client_js.encode("utf-8"))
        zf.writestr(f"{p4}/源码与打包器/service/app.py", ex4_service_py.encode("utf-8"))

    print(f"[onboarding] Generated {EXT_KIT_ZIP.relative_to(REPO)} ({EXT_KIT_ZIP.stat().st_size / 1024:.1f} KB)")
    return EXT_KIT_ZIP


def main():
    build_scenario_onboarding_docx()
    build_extension_starter_kit_zip()


if __name__ == "__main__":
    main()
