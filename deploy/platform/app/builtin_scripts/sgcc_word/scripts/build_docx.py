#!/usr/bin/env python3
"""Unified SGCC official-document Word engine (build / clean / merge / doctor).

Strictly implements the unit standard official-document specification (公文模板.wps):
- Paper & margins: A4 (210x297 mm), top 37 / bottom 35 / left 28 / right 26 mm,
  header 15 mm, footer 25 mm, 22 lines x 28 chars document grid.
- Fonts (FZ *_GBK family):
  - Title: 方正小标宋_GBK 22pt (2号), centered, unbold, exact 28pt line spacing, 1 blank line after.
  - Body: 方正仿宋_GBK 16pt (3号), justified, unbold, exact 29pt line spacing, 2-char first-line indent.
  - H1 (一、): 方正黑体_GBK 16pt unbold, exact 29pt, 2-char indent.
  - H2 (（一）): 方正楷体_GBK 16pt unbold, exact 29pt, 2-char indent.
  - H3 (1.) / H4 (（1）): 方正仿宋_GBK 16pt unbold, exact 29pt, 2-char indent.
- Tables: optional centered 16pt caption (表X XXX), 14pt (4号) 方正仿宋_GBK, single line spacing,
  thin black borders, #D7D7D7 shaded bold centered repeating header row, cantSplit rows.
- Attachments: body-end hanging-aligned 附件：1.XXX / 2.XXX list; new-page flush-left 16pt 方正黑体_GBK
  attachment label + 22pt 方正小标宋_GBK title + 1 blank line + body.
- Page numbers: 14pt (4号) 宋体, em-dash flanked (— PAGE —), odd-right / even-left with 1-char outer gap.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]

_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_L1_RE = re.compile(r"^[一二三四五六七八九十百]+、\s*\S+")
_L2_RE = re.compile(r"^[（(][一二三四五六七八九十百]+[)）]\s*\S+")
_L3_RE = re.compile(r"^\d+[\.．]\s*\S+")
_L4_RE = re.compile(r"^[（(]\d+[)）]\s*\S+")
_TABLE_CAPTION_RE = re.compile(r"^表\s*[\d一二三四五六七八九十A-Za-z\-]+(?:\s+.+)?$")
_ATT_LIST_HEAD_RE = re.compile(r"^附件[：:]\s*(.+)$")
_ATT_LIST_CONT_RE = re.compile(r"^(\d+)[\.．]\s*(.+)$")
_ATT_PAGE_LABEL_RE = re.compile(r"^附件(?:\s*\d+)?[：:]?\s*$")
_DATE_LINE_RE = re.compile(r"^(?:20\d{2}|19\d{2})年\d{1,2}月\d{1,2}日$")
_MD_HDR_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_HEX6_RE = re.compile(r"^[0-9A-Fa-f]{6}$")
_NUM_CELL_RE = re.compile(r"^\d+(?:\.\d+)?$")


def _safe_xml(value: object) -> str:
    return _XML_CTRL_RE.sub("", str(value if value is not None else ""))


def _cn_num(n: int) -> str:
    digits = ("", "一", "二", "三", "四", "五", "六", "七", "八", "九")
    if n <= 0:
        return str(n)
    if n <= 10:
        return "十" if n == 10 else digits[n]
    if n < 20:
        return "十" + digits[n - 10]
    if n < 100:
        return digits[n // 10] + "十" + (digits[n % 10] if n % 10 else "")
    return str(n)


def _split_md_bold_runs(text: str) -> list[dict]:
    """Parse inline **bold** segments into build() runs; returns [] if no bold segments."""
    if "**" not in text:
        return []
    parts: list[dict] = []
    pos = 0
    for m in re.finditer(r"\*\*(.+?)\*\*", text):
        if m.start() > pos:
            seg = text[pos : m.start()]
            if seg:
                parts.append({"text": seg, "bold": False})
        bold_txt = m.group(1)
        if bold_txt:
            parts.append({"text": bold_txt, "bold": True})
        pos = m.end()
    if pos == 0:
        return []
    if pos < len(text):
        tail = text[pos:]
        if tail:
            parts.append({"text": tail, "bold": False})
    return parts if any(p["bold"] for p in parts) else []


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def layout_config(path=None):
    config = read_json(ROOT / "templates" / "layout.json")
    if path:
        patch = read_json(path)
        if not isinstance(patch, dict) or set(patch) - set(config):
            raise ValueError("layout 含未知字段或不是对象")
        config.update(patch)
    for key, value in config.items():
        if key.endswith("_font"):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"字体名称无效: {key}")
        elif key == "table_header_bg":
            if not isinstance(value, str) or not _HEX6_RE.fullmatch(value.strip().lstrip("#")):
                raise ValueError("table_header_bg 必须为 6 位十六进制颜色值（如 D7D7D7）")
            config[key] = value.strip().lstrip("#").upper()
        elif key == "page_numbers":
            if not isinstance(value, bool):
                raise ValueError("page_numbers 必须为布尔值")
        elif key == "title_after_blank_lines":
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 5:
                raise ValueError("title_after_blank_lines 必须为 0–5 的整数")
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value < 1000:
            raise ValueError(f"尺寸无效: {key}")
        elif ("size_pt" in key or "spacing_pt" in key) and value == 0:
            raise ValueError(f"字号与行距须大于零: {key}")
    for axis, sides in [("width", ("left", "right")), ("height", ("top", "bottom"))]:
        if config[f"page_{axis}_mm"] <= sum(config[f"margin_{s}_mm"] for s in sides):
            raise ValueError("页边距超过纸张尺寸")
    return config


def font_inventory():
    if sys.platform == "win32":
        import winreg

        names = []
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts") as key:
                    for i in range(winreg.QueryInfoKey(key)[1]):
                        names.append(winreg.EnumValue(key, i)[0])
            except OSError:
                pass
        return "\n".join(names) or None
    if shutil.which("fc-list"):
        result = subprocess.run(["fc-list", "--format=%{family}\n"], capture_output=True, text=True, timeout=20)
        return result.stdout if result.returncode == 0 else None
    return None


def doctor(config):
    inventory = font_inventory()
    aliases = {
        "方正小标宋_GBK": ("FZXiaoBiaoSong-B05",),
        "方正仿宋_GBK": ("FZFangSong-Z02",),
        "方正黑体_GBK": ("FZHei-B01",),
        "方正楷体_GBK": ("FZKai-Z03",),
        "仿宋": ("FangSong", "FZFangSong-Z02"),
        "黑体": ("SimHei", "FZHei-B01"),
        "楷体": ("KaiTi", "FZKai-Z03"),
        "宋体": ("SimSun",),
    }
    requested = list(dict.fromkeys(v for k, v in config.items() if k.endswith("_font")))
    if inventory is None:
        missing = None
    else:
        inv_fold = inventory.casefold()
        missing = []
        for name in requested:
            candidates = (name, *aliases.get(name, ()))
            if not any(c.casefold() in inv_fold for c in candidates):
                missing.append(name)
    return {
        "python": sys.version.split()[0],
        "python_docx": importlib.util.find_spec("docx") is not None,
        "font_check": "unknown" if inventory is None else "checked",
        "requested_fonts": requested,
        "missing_fonts": missing,
        "visual_check": "not_performed",
    }


def fields(obj, allowed, required):
    if not isinstance(obj, dict) or set(obj) - set(allowed) or set(required) - set(obj):
        raise ValueError(f"字段错误: 允许 {allowed}，必填 {required}")


def string(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("标题和段落文本必须为非空字符串")


def _validate_blocks(blocks, *, allow_empty=False, depth=0):
    if not isinstance(blocks, list) or (not allow_empty and not blocks):
        raise ValueError("blocks 必须是非空数组")
    if depth > 2:
        raise ValueError("嵌套 blocks 层级过深")
    for b in blocks:
        if not isinstance(b, dict):
            raise ValueError("每个内容块必须是对象")
        kind = b.get("type")
        if kind == "paragraph":
            fields(b, ["type", "text", "runs", "align", "indent", "left_chars", "font"], ["type"])
            if ("text" in b) == ("runs" in b):
                raise ValueError("paragraph 必须且只能使用 text 或 runs")
            if "text" in b:
                string(b["text"])
            else:
                if not isinstance(b["runs"], list) or not b["runs"]:
                    raise ValueError("runs 必须为非空数组")
                for r in b["runs"]:
                    fields(r, ["text", "bold"], ["text"])
                    string(r["text"])
                    if "bold" in r and not isinstance(r["bold"], bool):
                        raise ValueError("bold 必须是布尔值")
            if b.get("align", "justify") not in ["left", "right", "center", "justify"]:
                raise ValueError("align 无效")
            if "font" in b and (not isinstance(b["font"], str) or not b["font"].strip()):
                raise ValueError("paragraph.font 必须为非空字符串")
            for num_k in ("indent", "left_chars"):
                val = b.get(num_k, 2 if num_k == "indent" else 0)
                if isinstance(val, bool) or not isinstance(val, (int, float)) or not 0 <= val <= 10:
                    raise ValueError(f"{num_k} 应为 0–10 字")
        elif kind == "heading":
            fields(b, ["type", "level", "text", "page_break_before"], ["type", "level", "text"])
            string(b["text"])
            if type(b["level"]) is not int or b["level"] not in range(1, 5):
                raise ValueError("heading level 必须为 1–4")
            if "page_break_before" in b and not isinstance(b["page_break_before"], bool):
                raise ValueError("heading.page_break_before 必须为布尔值")
        elif kind == "table":
            fields(b, ["type", "caption", "headers", "rows", "widths", "col_aligns"], ["type", "headers", "rows"])
            if "caption" in b and b["caption"] is not None:
                string(b["caption"])
            if not isinstance(b["headers"], list) or not b["headers"] or not isinstance(b["rows"], list):
                raise ValueError("table headers/rows 必须为数组，headers 不得为空")
            n = len(b["headers"])
            for row in [b["headers"]] + b["rows"]:
                if not isinstance(row, list) or len(row) != n or not all(isinstance(s, str) for s in row):
                    raise ValueError("表格各行列数须一致，单元格须为字符串")
            if "widths" in b and (
                not isinstance(b["widths"], list)
                or len(b["widths"]) != n
                or not all(type(v) in (int, float) and 0 < v < 1000 for v in b["widths"])
            ):
                raise ValueError("widths 须为各列正数比例")
            if "col_aligns" in b:
                if (
                    not isinstance(b["col_aligns"], list)
                    or len(b["col_aligns"]) != n
                    or not all(a in ("left", "center", "right") for a in b["col_aligns"])
                ):
                    raise ValueError("col_aligns 须与列数一致且仅含 left/center/right")
        elif kind == "attachments":
            fields(b, ["type", "items", "blank_before"], ["type", "items"])
            if not isinstance(b["items"], list) or not b["items"]:
                raise ValueError("attachments.items 必须为非空字符串数组")
            for item in b["items"]:
                string(item)
            if "blank_before" in b and not isinstance(b["blank_before"], bool):
                raise ValueError("attachments.blank_before 必须为布尔值")
        elif kind == "attachment_doc":
            fields(b, ["type", "label", "title", "blocks", "page_break"], ["type", "title"])
            string(b["title"])
            if "label" in b:
                string(b["label"])
            if "page_break" in b and not isinstance(b["page_break"], bool):
                raise ValueError("attachment_doc.page_break 必须为布尔值")
            if "blocks" in b:
                _validate_blocks(b["blocks"], allow_empty=True, depth=depth + 1)
        elif kind == "page_break":
            fields(b, ["type"], ["type"])
        else:
            raise ValueError(f"不支持的块类型: {kind}")


def validate(data):
    fields(data, ["title", "blocks"], ["title", "blocks"])
    string(data["title"])
    _validate_blocks(data["blocks"], allow_empty=False, depth=0)


def build(data, output, cfg):
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt, RGBColor

    def element(tag, **attrs):
        item = OxmlElement("w:" + tag)
        for key, value in attrs.items():
            item.set(qn("w:" + key), str(value))
        return item

    def set_font(obj, family, size, bold=False):
        obj.font.name = family
        obj.font.size = Pt(size)
        obj.font.bold = bold
        obj.font.color.rgb = RGBColor(0, 0, 0)
        obj.font.italic = False
        rpr = obj._element.get_or_add_rPr()
        rf = rpr.find(qn("w:rFonts"))
        if rf is None:
            rf = element("rFonts")
            rpr.insert(0, rf)
        for key in list(rf.attrib):
            if "Theme" in key or "theme" in key:
                del rf.attrib[key]
        for key in ("ascii", "hAnsi", "eastAsia", "cs"):
            rf.set(qn("w:" + key), family)
        rf.set(qn("w:hint"), "eastAsia")
        half_pt = str(int(round(size * 2)))
        for sz_tag in ("sz", "szCs"):
            sz_el = rpr.find(qn("w:" + sz_tag))
            if sz_el is None:
                sz_el = element(sz_tag, val=half_pt)
                rpr.append(sz_el)
            else:
                sz_el.set(qn("w:val"), half_pt)

    def set_indent(p, indent_chars=2, left_chars=0):
        pf = p.paragraph_format
        body_pt = cfg["body_size_pt"]
        pf.first_line_indent = Pt(body_pt * indent_chars) if indent_chars else Pt(0)
        pf.left_indent = Pt(body_pt * left_chars) if left_chars else Pt(0)
        ppr = p._p.get_or_add_pPr()
        ind = ppr.find(qn("w:ind"))
        if ind is None:
            ind = element("ind")
            ppr.append(ind)
        ind.set(qn("w:firstLineChars"), str(int(round(indent_chars * 100))))
        ind.set(qn("w:firstLine"), str(int(round(body_pt * indent_chars * 20))))
        if left_chars:
            ind.set(qn("w:leftChars"), str(int(round(left_chars * 100))))
            ind.set(qn("w:left"), str(int(round(body_pt * left_chars * 20))))
        else:
            for attr in ("leftChars", "startChars"):
                if qn("w:" + attr) in ind.attrib:
                    del ind.attrib[qn("w:" + attr)]

    def para(p, indent=2, align="justify", line=None, *, left_chars=0, single_line=False):
        pf = p.paragraph_format
        pf.space_before = Pt(0)
        pf.space_after = Pt(0)
        if single_line:
            pf.line_spacing_rule = WD_LINE_SPACING.SINGLE
        else:
            pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
            pf.line_spacing = Pt(line if line is not None else cfg["line_spacing_pt"])
        pf.widow_control = False
        p.alignment = {
            "left": WD_ALIGN_PARAGRAPH.LEFT,
            "center": WD_ALIGN_PARAGRAPH.CENTER,
            "right": WD_ALIGN_PARAGRAPH.RIGHT,
            "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
        }[align]
        set_indent(p, indent, left_chars)
        ppr = p._p.get_or_add_pPr()
        if ppr.find(qn("w:snapToGrid")) is None:
            ppr.append(element("snapToGrid", val="0"))

    def add_blank_lines(count: int):
        for _ in range(max(0, int(count))):
            bp = doc.add_paragraph(style="Normal")
            para(bp, 2, "justify", cfg["line_spacing_pt"])
            set_font(bp.add_run(""), cfg["body_font"], cfg["body_size_pt"])

    def set_cell_borders_and_shading(cell, *, shading_hex: str | None = None):
        tcpr = cell._tc.get_or_add_tcPr()
        borders = tcpr.find(qn("w:tcBorders"))
        if borders is not None:
            tcpr.remove(borders)
        borders = element("tcBorders")
        for side in ("top", "left", "bottom", "right"):
            borders.append(element(side, val="single", sz="4", space="0", color="000000"))
        tcpr.append(borders)
        old_shd = tcpr.find(qn("w:shd"))
        if old_shd is not None:
            tcpr.remove(old_shd)
        if shading_hex:
            tcpr.append(element("shd", val="clear", color="auto", fill=shading_hex))

    def set_table_props(tbl, total_mm):
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        tbl.autofit = False
        tblpr = tbl._tbl.tblPr
        if tblpr is None:
            tblpr = element("tblPr")
            tbl._tbl.insert(0, tblpr)
        for tag in ("tblW", "tblLayout", "tblCellMar"):
            old = tblpr.find(qn("w:" + tag))
            if old is not None:
                tblpr.remove(old)
        tblpr.append(element("tblW", w=str(int(round(total_mm * 1440 / 25.4))), type="dxa"))
        tblpr.append(element("tblLayout", type="fixed"))
        mar = element("tblCellMar")
        mar.append(element("top", w="0", type="dxa"))
        mar.append(element("left", w="108", type="dxa"))
        mar.append(element("bottom", w="0", type="dxa"))
        mar.append(element("right", w="108", type="dxa"))
        tblpr.append(mar)

    def render_blocks(blocks):
        for b in blocks:
            kind = b["type"]
            if kind == "page_break":
                doc.add_page_break()
            elif kind == "table":
                if b.get("caption"):
                    cp = doc.add_paragraph(style="Normal")
                    para(cp, 0, "center", cfg["line_spacing_pt"])
                    cp.paragraph_format.keep_with_next = True
                    set_font(cp.add_run(_safe_xml(b["caption"])), cfg["body_font"], cfg["body_size_pt"], False)
                t = doc.add_table(rows=1, cols=len(b["headers"]))
                weights = b.get("widths", [1] * len(b["headers"]))
                total_mm = cfg["page_width_mm"] - cfg["margin_left_mm"] - cfg["margin_right_mm"]
                set_table_props(t, total_mm)
                widths = [Mm(total_mm * n / sum(weights)) for n in weights]
                for col, w in zip(t.columns, widths):
                    col.width = w
                col_aligns = b.get("col_aligns")
                if not col_aligns:
                    first_hdr = str(b["headers"][0]).strip()
                    first_col_numeric = bool(b["rows"]) and all(
                        (not str(r[0]).strip()) or bool(_NUM_CELL_RE.match(str(r[0]).strip()))
                        for r in b["rows"]
                    )
                    col_aligns = [
                        "center" if (i == 0 and (first_hdr in ("序号", "编号", "项次") or first_col_numeric)) else "left"
                        for i in range(len(b["headers"]))
                    ]
                header_bg = cfg["table_header_bg"]
                for idx, values in enumerate([b["headers"]] + b["rows"]):
                    row = t.rows[0] if idx == 0 else t.add_row()
                    trpr = row._tr.get_or_add_trPr()
                    trpr.append(element("cantSplit"))
                    if idx == 0:
                        trpr.append(element("tblHeader"))
                    for c_idx, (cell, value, w) in enumerate(zip(row.cells, values, widths)):
                        cell.width = w
                        set_cell_borders_and_shading(cell, shading_hex=header_bg if idx == 0 else None)
                        p = cell.paragraphs[0]
                        align_c = "center" if idx == 0 else col_aligns[c_idx]
                        para(p, 0, align_c, single_line=True)
                        p.paragraph_format.keep_with_next = idx == 0
                        lines = _safe_xml(value).split("\n")
                        for l_i, line_txt in enumerate(lines):
                            tp = p if l_i == 0 else cell.add_paragraph()
                            if l_i > 0:
                                para(tp, 0, align_c, single_line=True)
                                tp.paragraph_format.keep_with_next = idx == 0
                            set_font(tp.add_run(line_txt), cfg["body_font"], cfg["table_size_pt"], idx == 0)
            elif kind == "attachments":
                if b.get("blank_before", True):
                    add_blank_lines(1)
                items = [_safe_xml(it).strip() for it in b["items"] if _safe_xml(it).strip()]
                if len(items) == 1:
                    ap = doc.add_paragraph(style="Normal")
                    para(ap, 2, "left", cfg["line_spacing_pt"])
                    text_val = items[0] if items[0].startswith("附件") else f"附件：{items[0]}"
                    set_font(ap.add_run(text_val), cfg["body_font"], cfg["body_size_pt"], False)
                else:
                    for idx, item_txt in enumerate(items, start=1):
                        cleaned = re.sub(r"^(?:附件[：:]\s*)?(?:\d{1,2}[\.．]\s*(?=\D|$))?", "", item_txt).strip()
                        ap = doc.add_paragraph(style="Normal")
                        if idx == 1:
                            para(ap, 2, "left", cfg["line_spacing_pt"])
                            set_font(ap.add_run(f"附件：1.{cleaned}"), cfg["body_font"], cfg["body_size_pt"], False)
                        else:
                            # 与「附件：1.XXX」的「1.」位严格悬挂对齐（leftChars=300 + firstLineChars=200）
                            para(ap, 2, "left", cfg["line_spacing_pt"], left_chars=3)
                            set_font(ap.add_run(f"{idx}.{cleaned}"), cfg["body_font"], cfg["body_size_pt"], False)
            elif kind == "attachment_doc":
                lbl = _safe_xml(b.get("label") or "附件：").strip()
                lp = doc.add_paragraph(style="Normal")
                para(lp, 0, "left", cfg["line_spacing_pt"])
                if b.get("page_break", True):
                    lp.paragraph_format.page_break_before = True
                lp.paragraph_format.keep_with_next = True
                set_font(lp.add_run(lbl), cfg["attachment_label_font"], cfg["body_size_pt"], False)

                tp = doc.add_paragraph(style="Title")
                para(tp, 0, "center", cfg["title_line_spacing_pt"])
                tp.paragraph_format.keep_with_next = True
                tp.paragraph_format.keep_together = True
                set_font(tp.add_run(_safe_xml(b["title"])), cfg["title_font"], cfg["title_size_pt"], False)
                add_blank_lines(cfg["title_after_blank_lines"])
                if b.get("blocks"):
                    render_blocks(b["blocks"])
            elif kind == "heading":
                lvl = b["level"]
                p = doc.add_paragraph(style=f"Heading {lvl}")
                para(p, 2, "justify", cfg["line_spacing_pt"])
                if b.get("page_break_before"):
                    p.paragraph_format.page_break_before = True
                p.paragraph_format.keep_with_next = True
                p.paragraph_format.keep_together = True
                family = cfg["h1_font"] if lvl == 1 else cfg["h2_font"] if lvl == 2 else cfg["body_font"]
                set_font(p.add_run(_safe_xml(b["text"])), family, cfg["body_size_pt"], False)
            else:
                p = doc.add_paragraph(style="Normal")
                para(p, b.get("indent", 2), b.get("align", "justify"), cfg["line_spacing_pt"], left_chars=b.get("left_chars", 0))
                p_font = b.get("font") or cfg["body_font"]
                for r in b.get("runs", [{"text": b.get("text", "")}]):
                    set_font(p.add_run(_safe_xml(r["text"])), p_font, cfg["body_size_pt"], r.get("bold", False))

    doc = Document()
    for border in list(doc.styles.element.iter(qn("w:pBdr"))):
        border.getparent().remove(border)
    doc.core_properties.title = data["title"]
    doc.core_properties.author = ""
    doc.core_properties.comments = ""

    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(cfg["page_width_mm"]), Mm(cfg["page_height_mm"])
    for side in ("top", "bottom", "left", "right"):
        setattr(sec, side + "_margin", Mm(cfg[f"margin_{side}_mm"]))
    sec.header_distance = Mm(cfg["header_distance_mm"])
    sec.footer_distance = Mm(cfg["footer_distance_mm"])
    sectpr = sec._sectPr
    old_grid = sectpr.find(qn("w:docGrid"))
    if old_grid is not None:
        sectpr.remove(old_grid)
    sectpr.append(element("docGrid", type="linesAndChars", linePitch="579", charSpace="-1025"))

    set_font(doc.styles["Normal"], cfg["body_font"], cfg["body_size_pt"])
    set_font(doc.styles["Title"], cfg["title_font"], cfg["title_size_pt"])
    for level in range(1, 5):
        style = doc.styles[f"Heading {level}"]
        fam = cfg["h1_font"] if level == 1 else cfg["h2_font"] if level == 2 else cfg["body_font"]
        set_font(style, fam, cfg["body_size_pt"], False)
        style.paragraph_format.keep_with_next = True
        style.paragraph_format.keep_together = True

    doc.settings.element.append(element("updateFields", val="true"))
    if cfg["page_numbers"]:
        doc.settings.odd_and_even_pages_header_footer = True
        for footer, alignment in [(sec.footer, "right"), (sec.even_page_footer, "left")]:
            fp = footer.paragraphs[0]
            para(fp, 0, alignment, cfg["page_size_pt"] + 4)
            fp.paragraph_format.left_indent = Pt(cfg["page_size_pt"] if alignment == "left" else 0)
            fp.paragraph_format.right_indent = Pt(cfg["page_size_pt"] if alignment == "right" else 0)
            for piece in ["— ", None, " —"]:
                run = fp.add_run()
                set_font(run, cfg["page_font"], cfg["page_size_pt"], False)
                if piece is not None:
                    run.text = piece
                else:
                    run._r.append(element("fldChar", fldCharType="begin"))
                    instr = element("instrText")
                    instr.set(qn("xml:space"), "preserve")
                    instr.text = " PAGE "
                    run._r.append(instr)
                    run._r.append(element("fldChar", fldCharType="separate"))
                    run._r.append(element("fldChar", fldCharType="end"))

    tp = doc.add_paragraph(style="Title")
    para(tp, 0, "center", cfg["title_line_spacing_pt"])
    tp.paragraph_format.keep_with_next = True
    tp.paragraph_format.keep_together = True
    set_font(tp.add_run(_safe_xml(data["title"])), cfg["title_font"], cfg["title_size_pt"], False)
    add_blank_lines(cfg["title_after_blank_lines"])

    render_blocks(data["blocks"])
    doc.save(str(output))


# ---------------------------------------------------------------------------
# Source parsers for `clean` (single doc) and `merge` (multi-file/dir)
# ---------------------------------------------------------------------------


def _natural_sort_key(path: Path):
    parts = re.split(r"(\d+)", path.name)
    return [int(p) if p.isdigit() else p.casefold() for p in parts]


def _extract_raw_elements_from_docx(path: Path) -> list[dict]:
    """Iterate body paragraphs and tables in exact document order."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.table import CT_Tbl
    from docx.oxml.text.paragraph import CT_P
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(str(path))
    elements: list[dict] = []
    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            p = Paragraph(child, doc)
            txt = _safe_xml(p.text or "").replace("\u3000", " ").strip()
            if not txt:
                continue
            style_name = str(getattr(p.style, "name", "") or "").lower()
            align_val = p.alignment
            align = (
                "right"
                if align_val == WD_ALIGN_PARAGRAPH.RIGHT
                else "center"
                if align_val == WD_ALIGN_PARAGRAPH.CENTER
                else "left"
                if align_val == WD_ALIGN_PARAGRAPH.LEFT
                else "justify"
            )
            raw_runs: list[dict] = []
            for r in p.runs:
                rt = _safe_xml(r.text or "")
                if not rt:
                    continue
                is_b = bool(r.bold)
                if raw_runs and raw_runs[-1]["bold"] == is_b:
                    raw_runs[-1]["text"] += rt
                else:
                    raw_runs.append({"text": rt, "bold": is_b})
            has_mixed_bold = len(raw_runs) > 1 and any(x["bold"] for x in raw_runs) and any(not x["bold"] for x in raw_runs)
            el_rec: dict = {"kind": "p", "text": txt, "style": style_name, "align": align}
            if has_mixed_bold:
                trimmed = [
                    {"text": r["text"].replace("\u3000", " "), "bold": r["bold"]}
                    for r in raw_runs
                    if r["text"].replace("\u3000", " ").strip()
                ]
                if trimmed:
                    trimmed[0]["text"] = trimmed[0]["text"].lstrip()
                    trimmed[-1]["text"] = trimmed[-1]["text"].rstrip()
                    if all(r["text"].strip() for r in trimmed):
                        el_rec["runs"] = trimmed
            elements.append(el_rec)
        elif isinstance(child, CT_Tbl):
            tbl = Table(child, doc)
            grid_rows = []
            for row in tbl.rows:
                vals = []
                for cell in row.cells:
                    cell_txt = "\n".join(
                        _safe_xml(cp.text or "").strip() for cp in cell.paragraphs if _safe_xml(cp.text or "").strip()
                    )
                    vals.append(cell_txt)
                grid_rows.append(vals)
            if not grid_rows:
                continue
            ncols = max(len(r) for r in grid_rows)
            if ncols == 0:
                continue
            norm_rows = [r + [""] * (ncols - len(r)) for r in grid_rows]
            elements.append({"kind": "tbl", "headers": norm_rows[0], "rows": norm_rows[1:]})
    return elements


def _extract_raw_elements_from_text(path: Path) -> tuple[str, list[dict]]:
    raw_bytes = path.read_bytes()
    try:
        raw = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        raw = raw_bytes.decode("gb18030", errors="replace")
    fm_title = ""
    lines = raw.splitlines()
    if lines and lines[0].strip() == "---":
        for idx in range(1, min(len(lines), 40)):
            if lines[idx].strip() == "---":
                for fm_ln in lines[1:idx]:
                    m = re.match(r"^\s*title\s*:\s*(.+?)\s*$", fm_ln, re.I)
                    if m:
                        fm_title = _safe_xml(m.group(1)).strip().strip("'\"")
                lines = lines[idx + 1 :]
                break

    elements: list[dict] = []
    i = 0
    in_fence = False
    while i < len(lines):
        ln = _safe_xml(lines[i]).strip()
        if not ln:
            i += 1
            continue
        if ln.startswith("```") or ln.startswith("~~~"):
            in_fence = not in_fence
            i += 1
            continue
        if in_fence:
            elements.append({"kind": "p", "text": ln, "style": "normal", "align": "left"})
            i += 1
            continue
        # Markdown table detection
        if ln.startswith("|") and "|" in ln[1:] and i + 1 < len(lines) and re.match(r"^\|[\s:\-|]+\|$", lines[i + 1].strip()):
            hdr = [_safe_xml(c).strip() for c in ln.strip("|").split("|")]
            rows = []
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                r_cells = [_safe_xml(c).strip() for c in lines[i].strip().strip("|").split("|")]
                if len(r_cells) < len(hdr):
                    r_cells += [""] * (len(hdr) - len(r_cells))
                rows.append(r_cells[: len(hdr)])
                i += 1
            elements.append({"kind": "tbl", "headers": hdr, "rows": rows})
            continue
        m_hdr = _MD_HDR_RE.match(ln)
        if m_hdr:
            lvl = min(4, len(m_hdr.group(1)))
            clean_txt = re.sub(r"\*\*(.+?)\*\*", r"\1", m_hdr.group(2).strip()).strip()
            if clean_txt:
                elements.append({"kind": "p", "text": clean_txt, "style": f"heading {lvl}", "align": "left"})
        else:
            unbulleted = re.sub(r"^\s*[-*+]\s+", "", ln).strip()
            bold_runs = _split_md_bold_runs(unbulleted)
            clean_txt = re.sub(r"\*\*(.+?)\*\*", r"\1", unbulleted).strip()
            if clean_txt:
                rec: dict = {"kind": "p", "text": clean_txt, "style": "normal", "align": "justify"}
                if bold_runs and all(r["text"].strip() for r in bold_runs):
                    rec["runs"] = bold_runs
                elements.append(rec)
        i += 1
    return fm_title, elements


def _elements_to_structured_doc(elements: list[dict], fallback_title: str) -> dict:
    """Convert raw extracted paragraphs/tables into structured build() JSON."""
    if not elements:
        return {"title": fallback_title, "blocks": [{"type": "paragraph", "text": "（空文档）"}]}

    title = fallback_title
    start_idx = 0
    first = elements[0]
    if first["kind"] == "p":
        t0 = first["text"]
        st0 = first.get("style", "")
        if (
            ("title" in st0 or "heading 1" in st0 or len(t0) <= 50)
            and not _L1_RE.match(t0)
            and not _L2_RE.match(t0)
            and not _ATT_LIST_HEAD_RE.match(t0)
        ):
            title = t0
            start_idx = 1

    blocks: list[dict] = []
    i = start_idx
    pending_caption: str | None = None
    in_attachment_doc: dict | None = None

    def append_block(blk: dict):
        if in_attachment_doc is not None:
            in_attachment_doc["blocks"].append(blk)
        else:
            blocks.append(blk)

    while i < len(elements):
        el = elements[i]
        if el["kind"] == "tbl":
            blk = {"type": "table", "headers": el["headers"], "rows": el["rows"]}
            if pending_caption:
                blk["caption"] = pending_caption
                pending_caption = None
            append_block(blk)
            i += 1
            continue

        txt = el["text"]
        st = el.get("style", "")
        al = el.get("align", "justify")

        # Flush pending caption if next element was NOT a table
        if pending_caption is not None:
            append_block({"type": "paragraph", "text": pending_caption, "align": "center", "indent": 0})
            pending_caption = None

        # Separate-page attachment label + title
        if _ATT_PAGE_LABEL_RE.match(txt) and i + 1 < len(elements) and elements[i + 1]["kind"] == "p":
            att_title = elements[i + 1]["text"]
            in_attachment_doc = {
                "type": "attachment_doc",
                "label": txt if txt.endswith(("：", ":")) or re.search(r"\d", txt) else "附件：",
                "title": att_title,
                "blocks": [],
            }
            blocks.append(in_attachment_doc)
            i += 2
            continue

        # Body-end attachments list (附件：1.XXX followed by 2.XXX ...)
        m_att = _ATT_LIST_HEAD_RE.match(txt)
        if m_att and in_attachment_doc is None:
            att_items = [m_att.group(1).strip()]
            j = i + 1
            while j < len(elements) and elements[j]["kind"] == "p":
                m_cont = _ATT_LIST_CONT_RE.match(elements[j]["text"])
                if not m_cont or len(elements[j]["text"]) > 80 or int(m_cont.group(1)) != len(att_items) + 1:
                    break
                att_items.append(m_cont.group(2).strip())
                j += 1
            blocks.append({"type": "attachments", "items": att_items})
            i = j
            continue

        # Table caption immediately before a table
        if _TABLE_CAPTION_RE.match(txt) and i + 1 < len(elements) and elements[i + 1]["kind"] == "tbl":
            pending_caption = txt
            i += 1
            continue

        if _L1_RE.match(txt) or ("heading 1" in st and not _L2_RE.match(txt)):
            append_block({"type": "heading", "level": 1, "text": txt})
        elif _L2_RE.match(txt) or "heading 2" in st:
            append_block({"type": "heading", "level": 2, "text": txt})
        elif _L3_RE.match(txt) or "heading 3" in st:
            append_block({"type": "heading", "level": 3, "text": txt})
        elif _L4_RE.match(txt) or "heading 4" in st:
            append_block({"type": "heading", "level": 4, "text": txt})
        elif al == "right" or _DATE_LINE_RE.match(txt):
            append_block({"type": "paragraph", "text": txt, "align": "right", "indent": 0})
        elif al == "center" and len(txt) <= 45:
            append_block({"type": "paragraph", "text": txt, "align": "center", "indent": 0})
        elif el.get("runs"):
            append_block({"type": "paragraph", "runs": el["runs"], "align": "justify", "indent": 2})
        else:
            append_block({"type": "paragraph", "text": txt, "align": "justify", "indent": 2})
        i += 1

    if pending_caption is not None:
        append_block({"type": "paragraph", "text": pending_caption, "align": "center", "indent": 0})

    if not blocks:
        blocks = [{"type": "paragraph", "text": title}]
    return {"title": title, "blocks": blocks}


def _collect_merge_files(raw_inputs: list[str], sort_by: str) -> list[Path]:
    allowed_exts = {".docx", ".md", ".txt"}
    collected: list[Path] = []
    for raw in raw_inputs:
        p = Path(raw).expanduser().resolve()
        if p.is_dir():
            files = [
                f.resolve()
                for f in p.iterdir()
                if not f.is_symlink() and f.is_file() and f.suffix.lower() in allowed_exts and not f.name.startswith("~$")
            ]
            if sort_by == "mtime":
                files.sort(key=lambda x: (x.stat().st_mtime, _natural_sort_key(x)))
            else:
                files.sort(key=_natural_sort_key)
            collected.extend(files)
        elif p.is_file():
            collected.append(p)
        else:
            raise ValueError(f"输入路径不存在: {raw}")
    return collected


def _demote_blocks_for_merge(blocks: list[dict]) -> list[dict]:
    out = []
    for b in blocks:
        if b["type"] == "heading":
            out.append({**b, "level": min(4, int(b["level"]) + 1)})
        else:
            out.append(b)
    return out


def _clean_single_file(src: Path, output: Path, cfg: dict) -> dict:
    ext = src.suffix.lower()
    if ext == ".docx":
        elements = _extract_raw_elements_from_docx(src)
    elif ext in (".md", ".txt"):
        _, elements = _extract_raw_elements_from_text(src)
    else:
        raise ValueError(f"clean 仅支持 .docx / .md / .txt，当前为 {ext or '未知'}")
    data = _elements_to_structured_doc(elements, src.stem)
    validate(data)
    build(data, output, cfg)
    return {"output": str(output), "title": data["title"], "blocks": len(data["blocks"]), "layout": cfg}


def _merge_files(args, cfg: dict) -> tuple[int, dict]:
    files = _collect_merge_files(args.inputs, args.sort)
    if not files:
        raise ValueError("未找到可合并的 .docx / .md / .txt 文件")
    out_resolved = Path(args.output).expanduser().resolve()
    if out_resolved in files:
        raise ValueError("输出文件不可与输入文件相同，请指定目录外的输出路径或新文件名")
    chapters: list[dict] = []
    skipped: list[dict] = []
    for idx, fpath in enumerate(files, start=1):
        ext = fpath.suffix.lower()
        if ext not in (".docx", ".md", ".txt"):
            skipped.append({"index": idx, "file": str(fpath), "reason": f"不支持的扩展名 {ext}"})
            continue
        try:
            fm_title = ""
            if ext == ".docx":
                elements = _extract_raw_elements_from_docx(fpath)
            else:
                fm_title, elements = _extract_raw_elements_from_text(fpath)
            parsed = _elements_to_structured_doc(elements, fpath.stem)
            src_title = parsed["title"]
            if args.title_from == "front-matter" and fm_title:
                ch_title = fm_title
            elif args.title_from == "first-line" and src_title:
                ch_title = src_title
            else:
                ch_title = fpath.stem
            ch_blocks = list(parsed["blocks"])
            if (
                not args.strip_title
                and src_title
                and src_title != ch_title
                and not (ch_blocks and ch_blocks[0].get("text") == src_title)
            ):
                ch_blocks.insert(0, {"type": "paragraph", "text": src_title, "align": "center", "indent": 0})
            if args.strip_title and ch_blocks and ch_blocks[0].get("type") == "heading" and ch_blocks[0].get("text") == ch_title:
                ch_blocks = ch_blocks[1:]
            chapters.append({"title": ch_title, "blocks": _demote_blocks_for_merge(ch_blocks), "source": str(fpath)})
        except Exception as exc:
            skipped.append({"index": idx, "file": str(fpath), "reason": str(exc)})

    if not chapters:
        raise ValueError(f"全部 {len(files)} 份文件解析失败: {skipped}")

    doc_title = (args.title or "").strip() or (out_resolved.stem if args.output else "材料汇编")
    blocks: list[dict] = []
    if args.toc and len(chapters) >= 2:
        blocks.append({"type": "paragraph", "text": "目\u3000录", "align": "center", "indent": 0, "font": cfg["h1_font"]})
        for idx, ch in enumerate(chapters, start=1):
            cn = _cn_num(idx)
            blocks.append({"type": "paragraph", "text": f"{cn}、{ch['title']}", "align": "left", "indent": 2})

    for idx, ch in enumerate(chapters, start=1):
        cn = _cn_num(idx)
        ch_heading = ch["title"] if _L1_RE.match(ch["title"]) else f"{cn}、{ch['title']}"
        h_blk: dict = {"type": "heading", "level": 1, "text": ch_heading}
        if (idx == 1 and args.toc and len(chapters) >= 2) or (idx > 1 and args.page_break):
            h_blk["page_break_before"] = True
        blocks.append(h_blk)
        blocks.extend(ch["blocks"])

    data = {"title": doc_title, "blocks": blocks}
    validate(data)

    summary = {
        "title": doc_title,
        "files": [str(f) for f in files],
        "merged_count": len(chapters),
        "skipped_count": len(skipped),
        "skipped": skipped,
        "toc_entries": [ch["title"] for ch in chapters],
        "blocks": len(blocks),
        "dry_run": bool(args.dry_run),
    }
    if not args.dry_run:
        if out_resolved.suffix.lower() != ".docx":
            raise ValueError("输出扩展名必须为 .docx")
        if not args.overwrite and out_resolved.exists():
            raise ValueError("输出已存在；请选择新文件名，或明确替换时使用 --overwrite")
        out_resolved.parent.mkdir(parents=True, exist_ok=True)
        build(data, out_resolved, cfg)
        summary["output"] = str(out_resolved)
    return (1 if skipped else 0), summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    d = sub.add_parser("doctor")
    d.add_argument("--layout")

    b = sub.add_parser("build")
    b.add_argument("--input", required=True)
    b.add_argument("--output", required=True)
    b.add_argument("--layout")
    b.add_argument("--report", help="可选：将版式与环境自检 JSON 写入指定路径")
    b.add_argument("--overwrite", action="store_true")

    c = sub.add_parser("clean", help="将已有 .docx / .md / .txt 一键按本单位公文模板规范重排")
    c.add_argument("--input", required=True)
    c.add_argument("--output", required=True)
    c.add_argument("--layout")
    c.add_argument("--overwrite", action="store_true")

    m = sub.add_parser("merge", help="将多份 .docx / .md / .txt 或整个目录自然序合并为标准公文汇编 .docx")
    m.add_argument("inputs", nargs="+", help="一个或多个文件或目录路径")
    m.add_argument("-o", "--output", required=True)
    m.add_argument("--title", default="", help="汇编文档总标题（默认取输出文件名）")
    m.add_argument("--toc", action=argparse.BooleanOptionalAction, default=True, help="是否自动生成目录页（默认开启）")
    m.add_argument("--page-break", action="store_true", help="每份文件另起一页")
    m.add_argument("--title-from", choices=["filename", "first-line", "front-matter"], default="filename")
    m.add_argument("--strip-title", action="store_true", help="去除原文档开头重复一级标题")
    m.add_argument("--sort", choices=["name", "mtime"], default="name")
    m.add_argument("--layout")
    m.add_argument("--dry-run", action="store_true")
    m.add_argument("--overwrite", action="store_true")

    args = parser.parse_args()
    cfg = layout_config(args.layout)
    env = doctor(cfg)
    if args.command == "doctor":
        print(json.dumps(env, ensure_ascii=False, indent=2))
        return 0 if env["python_docx"] else 2
    if not env["python_docx"]:
        raise ValueError("缺少 python-docx；请确认运行环境已安装 python-docx")

    if args.command == "build":
        data = read_json(args.input)
        validate(data)
        out = Path(args.output).resolve()
        report = Path(args.report).resolve() if args.report else None
        if out.suffix.lower() != ".docx":
            raise ValueError("输出扩展名必须为 .docx")
        if out == Path(args.input).resolve():
            raise ValueError("输入与输出不可相同")
        if not args.overwrite and (out.exists() or (report is not None and report.exists())):
            raise ValueError("输出已存在；请选择新文件名，或明确替换时使用 --overwrite")
        out.parent.mkdir(parents=True, exist_ok=True)
        build(data, out, cfg)
        result = {"output": str(out), "blocks": len(data["blocks"]), "layout": cfg, "environment": env}
        if report is not None:
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if args.command == "clean":
        src = Path(args.input).resolve()
        out = Path(args.output).resolve()
        if not src.is_file():
            raise ValueError(f"输入文件不存在: {args.input}")
        if out.suffix.lower() != ".docx":
            raise ValueError("输出扩展名必须为 .docx")
        if out == src:
            raise ValueError("输入与输出不可相同")
        if not args.overwrite and out.exists():
            raise ValueError("输出已存在；请选择新文件名，或明确替换时使用 --overwrite")
        out.parent.mkdir(parents=True, exist_ok=True)
        res = _clean_single_file(src, out, cfg)
        res["environment"] = env
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    code, summary = _merge_files(args, cfg)
    summary["environment"] = env
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except (ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(2)
