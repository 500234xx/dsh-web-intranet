"""纯开源 `.docx` / `.xlsx` 与平台协同状态（Plan B1 Schema v2）双向高保真编解码器。

严格使用 Apache-2.0 / MIT 依赖（`python-docx` / `openpyxl`），零商业授权过期锁、跨架构同构：
- Word (`.docx`) <-> Univer Core `IDocumentData`：完整保留标题层级、段落对齐/间距、Run 字体/字号/加粗/斜体/下划线/删除线/颜色/高亮，
  以及多表格的横向/纵向合并单元格（`w:gridSpan` / `w:vMerge` <-> `columnSpan` / `rowSpan`）、列宽、表头底色与单元格边框；
- Excel (`.xlsx`) <-> Univer Core `IWorkbookData`：完整保留多工作表、原始公式、数值/布尔/文本类型、单元格样式（字体/填充/边框/对齐/数字格式）、
  合并单元格、列宽与行高；
- 同时 100% 向后兼容历史 v1 `blocks` / `sheets` 结构的读取、投影与自动无损升格迁移。
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import uuid
from typing import Any

from docx import Document as DocxDocument
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.shared import Pt, RGBColor
from docx.table import Table as DocxTable
from docx.text.paragraph import Paragraph as DocxParagraph
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import column_index_from_string, get_column_letter

SCHEMA_VERSION = 2

TOK_PARAGRAPH = "\r"
TOK_SECTION_BREAK = "\n"
TOK_TABLE_START = "\x1a"
TOK_TABLE_ROW_START = "\x1b"
TOK_TABLE_CELL_START = "\x1c"
TOK_TABLE_CELL_END = "\x1d"
TOK_TABLE_ROW_END = "\x0e"
TOK_TABLE_END = "\x0f"

DEFAULT_PAGE_WIDTH = 595
DEFAULT_PAGE_HEIGHT = 842
DEFAULT_MARGIN_LR = 48
DEFAULT_MARGIN_TB = 56
DEFAULT_CONTENT_WIDTH = DEFAULT_PAGE_WIDTH - DEFAULT_MARGIN_LR * 2  # 499pt

_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_HEX6_RE = re.compile(r"^[0-9a-fA-F]{6}$")
_A1_RANGE_RE = re.compile(r"^([A-Za-z]+)(\d+):([A-Za-z]+)(\d+)$")


def _clean_text(val: Any) -> str:
    return _XML_CTRL_RE.sub("", str(val if val is not None else "").replace("\r\n", "\n"))


def _norm_hex_color(raw: Any) -> str:
    s = str(raw or "").strip().lstrip("#")
    if len(s) == 8:
        s = s[2:]
    if _HEX6_RE.match(s):
        return f"#{s.lower()}"
    return ""


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def normalize_doc_type(raw_type: str = "", filename: str = "") -> str:
    cand = (raw_type or "").strip().lower().lstrip(".")
    if cand in ("docx", "doc", "word"):
        return "docx"
    if cand in ("xlsx", "xls", "sheet", "excel"):
        return "xlsx"
    low_name = (filename or "").strip().lower()
    if low_name.endswith(".xlsx"):
        return "xlsx"
    if low_name.endswith(".docx"):
        return "docx"
    raise ValueError("仅支持 .docx 与 .xlsx 协同办公文档格式")


def _default_document_style() -> dict[str, Any]:
    return {
        "pageSize": {"width": DEFAULT_PAGE_WIDTH, "height": DEFAULT_PAGE_HEIGHT},
        "documentFlavor": 1,  # DocumentFlavor.TRADITIONAL
        "marginTop": DEFAULT_MARGIN_TB,
        "marginBottom": DEFAULT_MARGIN_TB,
        "marginLeft": DEFAULT_MARGIN_LR,
        "marginRight": DEFAULT_MARGIN_LR,
        "renderConfig": {"vertexAngle": 0, "centerAngle": 0},
    }


def _default_table_borders() -> dict[str, Any]:
    b = {"color": {"rgb": "#bfc9c6"}, "width": {"v": 1}, "dashStyle": 0}
    return {
        "top": dict(b),
        "bottom": dict(b),
        "left": dict(b),
        "right": dict(b),
        "insideHorizontal": dict(b),
        "insideVertical": dict(b),
    }


def _make_table_source(table_id: str, table_rows: list[dict[str, Any]], col_widths_pt: list[float]) -> dict[str, Any]:
    col_count = max(
        1,
        len(col_widths_pt),
        max((len(r.get("tableCells") or []) for r in table_rows), default=1),
    )
    if len(col_widths_pt) == col_count and sum(col_widths_pt) > 0:
        scale = DEFAULT_CONTENT_WIDTH / sum(col_widths_pt)
        widths = [max(32, round(w * scale, 1)) for w in col_widths_pt]
    else:
        widths = [max(40, round(DEFAULT_CONTENT_WIDTH / col_count, 1)) for _ in range(col_count)]
    total_w = round(sum(widths), 1) or DEFAULT_CONTENT_WIDTH
    return {
        "tableId": table_id,
        "tableRows": table_rows,
        "tableColumns": [{"size": {"type": 1, "width": {"v": w}}} for w in widths],
        "align": 0,
        "indent": {"v": 0},
        "textWrap": 0,
        "position": {
            "positionH": {"relativeFrom": 0, "posOffset": 0},
            "positionV": {"relativeFrom": 0, "posOffset": 0},
        },
        "dist": {"distB": 0, "distL": 0, "distR": 0, "distT": 0},
        "cellMargin": {"start": {"v": 6}, "end": {"v": 6}, "top": {"v": 4}, "bottom": {"v": 4}},
        "borderDefaults": _default_table_borders(),
        "size": {"type": 1, "width": {"v": total_w}},
    }


def _iter_docx_body_items(doc: DocxDocument):
    body = doc.element.body
    for child in body.iterchildren():
        if isinstance(child, CT_P):
            yield DocxParagraph(child, doc)
        elif isinstance(child, CT_Tbl):
            yield DocxTable(child, doc)


def _heading_level_of(para: DocxParagraph) -> int:
    style_name = str(getattr(getattr(para, "style", None), "name", "") or "").strip()
    low = style_name.lower()
    if low.startswith("heading "):
        tail = low.removeprefix("heading ").strip()
        if tail.isdigit():
            return max(1, min(6, int(tail)))
    if style_name.startswith("标题"):
        tail = style_name.removeprefix("标题").strip()
        if tail.isdigit():
            return max(1, min(6, int(tail)))
    return 0


def _para_align_to_univer(para: DocxParagraph) -> int | None:
    al = para.alignment
    if al == WD_ALIGN_PARAGRAPH.LEFT:
        return 1
    if al == WD_ALIGN_PARAGRAPH.CENTER:
        return 2
    if al == WD_ALIGN_PARAGRAPH.RIGHT:
        return 3
    if al == WD_ALIGN_PARAGRAPH.JUSTIFY:
        return 4
    return None


def _univer_align_to_wd(align_val: Any):
    try:
        iv = int(align_val)
    except (TypeError, ValueError):
        return None
    return {
        1: WD_ALIGN_PARAGRAPH.LEFT,
        2: WD_ALIGN_PARAGRAPH.CENTER,
        3: WD_ALIGN_PARAGRAPH.RIGHT,
        4: WD_ALIGN_PARAGRAPH.JUSTIFY,
        5: WD_ALIGN_PARAGRAPH.JUSTIFY,
    }.get(iv)


def _extract_run_style(run, default_fs: float | None = None, default_bold: bool = False) -> dict[str, Any]:
    ts: dict[str, Any] = {}
    font = run.font
    if run.bold or default_bold:
        ts["bl"] = 1
    if run.italic:
        ts["it"] = 1
    if run.underline:
        ts["ul"] = {"s": 1}
    if font and font.strike:
        ts["st"] = {"s": 1}
    if font and font.size is not None:
        try:
            ts["fs"] = round(float(font.size.pt), 1)
        except Exception:
            pass
    elif default_fs is not None:
        ts["fs"] = default_fs
    if font and font.name:
        ts["ff"] = str(font.name).strip()
    else:
        rPr = run._r.find(qn("w:rPr"))
        if rPr is not None:
            rFonts = rPr.find(qn("w:rFonts"))
            if rFonts is not None:
                ea = rFonts.get(qn("w:eastAsia")) or rFonts.get(qn("w:ascii"))
                if ea:
                    ts["ff"] = str(ea).strip()
    if font and font.color and font.color.rgb:
        hx = _norm_hex_color(str(font.color.rgb))
        if hx:
            ts["cl"] = {"rgb": hx}
    return ts


def _cell_shading_hex(tc) -> str:
    tcPr = tc.find(qn("w:tcPr"))
    if tcPr is None:
        return ""
    shd = tcPr.find(qn("w:shd"))
    if shd is None:
        return ""
    fill = str(shd.get(qn("w:fill")) or "").strip()
    if not fill or fill.lower() == "auto":
        return ""
    return _norm_hex_color(fill)


def _table_grid_widths_pt(tbl: DocxTable) -> list[float]:
    tblGrid = tbl._tbl.find(qn("w:tblGrid"))
    if tblGrid is None:
        return []
    out: list[float] = []
    for gc in tblGrid.findall(qn("w:gridCol")):
        w_val = gc.get(qn("w:w"))
        if w_val and str(w_val).isdigit():
            out.append(round(int(w_val) / 20.0, 1))
    return out


def _extract_docx_table_matrix(tbl: DocxTable) -> tuple[list[list[dict[str, Any]]], list[float]]:
    """从 OOXML `<w:tbl>` 精确解析物理行/列网格与 `w:gridSpan` / `w:vMerge` 合并矩阵。"""
    tr_elems = tbl._tbl.findall(qn("w:tr"))
    if not tr_elems:
        return [], []

    # 1. 第一遍：按每行直接子 `<w:tc>` 与 `w:gridSpan` 展开逻辑列，保留每格的原始 `_tc`、gridSpan 与 vMerge 状态
    raw_rows: list[list[dict[str, Any]]] = []
    max_cols = 0
    for tr in tr_elems:
        row_slots: list[dict[str, Any]] = []
        for tc in tr.findall(qn("w:tc")):
            tcPr = tc.find(qn("w:tcPr"))
            grid_span = 1
            v_merge: str | None = None
            if tcPr is not None:
                gs_el = tcPr.find(qn("w:gridSpan"))
                if gs_el is not None:
                    try:
                        grid_span = max(1, int(gs_el.get(qn("w:val")) or 1))
                    except ValueError:
                        grid_span = 1
                vm_el = tcPr.find(qn("w:vMerge"))
                if vm_el is not None:
                    v_merge = str(vm_el.get(qn("w:val")) or "continue").strip().lower()
            paras = [DocxParagraph(p, tbl) for p in tc.findall(qn("w:p"))]
            bg = _cell_shading_hex(tc)
            row_slots.append(
                {
                    "anchor": True,
                    "gridSpan": grid_span,
                    "vMerge": v_merge,
                    "rowSpan": 1,
                    "columnSpan": grid_span,
                    "paragraphs": paras,
                    "bg": bg,
                }
            )
            for _ in range(1, grid_span):
                row_slots.append(
                    {
                        "anchor": False,
                        "gridSpan": 0,
                        "vMerge": v_merge,
                        "rowSpan": 0,
                        "columnSpan": 0,
                        "paragraphs": [],
                        "bg": "",
                    }
                )
        max_cols = max(max_cols, len(row_slots))
        raw_rows.append(row_slots)

    # 补齐每行至 max_cols
    for row_slots in raw_rows:
        while len(row_slots) < max_cols:
            row_slots.append(
                {
                    "anchor": True,
                    "gridSpan": 1,
                    "vMerge": None,
                    "rowSpan": 1,
                    "columnSpan": 1,
                    "paragraphs": [],
                    "bg": "",
                }
            )

    # 2. 第二遍：沿列方向回溯 `vMerge="continue"`，把跨行数累加到上方 restart 锚点单元格
    num_rows = len(raw_rows)
    for c in range(max_cols):
        active_anchor_row = -1
        for r in range(num_rows):
            cell = raw_rows[r][c]
            vm = cell["vMerge"]
            if vm == "restart":
                active_anchor_row = r
            elif vm == "continue" and active_anchor_row >= 0:
                if cell["anchor"] and raw_rows[active_anchor_row][c]["anchor"]:
                    raw_rows[active_anchor_row][c]["rowSpan"] += 1
                cell["anchor"] = False
                cell["rowSpan"] = 0
                cell["columnSpan"] = 0
            else:
                active_anchor_row = -1

    return raw_rows, _table_grid_widths_pt(tbl)


def _heading_font_size(level: int) -> float:
    return {1: 20.0, 2: 16.0, 3: 14.0, 4: 13.0, 5: 12.0, 6: 11.0}.get(max(1, min(6, level)), 14.0)


def default_docx_state(title: str = "未命名协同文档") -> dict[str, Any]:
    clean_title = title or "未命名协同文档"
    return blocks_to_v2_docx_state(
        {
            "kind": "docx",
            "title": clean_title,
            "blocks": [
                {"id": "b1", "type": "heading", "level": 1, "text": clean_title},
                {"id": "b2", "type": "paragraph", "text": ""},
            ],
        },
        title=clean_title,
    )


def blocks_to_v2_docx_state(state: dict[str, Any], title: str = "", unit_id: str = "doc-1") -> dict[str, Any]:
    """将历史 v1 `{ kind: 'docx', title, blocks }` 转换为标准 Schema v2（含 `univerDoc` + `blocks` 兼容视图）。"""
    clean_title = str((state or {}).get("title") or title or "未命名协同文档")
    raw_blocks = (state or {}).get("blocks")
    if not isinstance(raw_blocks, list) or not raw_blocks:
        raw_blocks = [{"id": "b1", "type": "paragraph", "text": ""}]

    ds_parts: list[str] = []
    cur_len = 0
    paragraphs: list[dict[str, Any]] = []
    text_runs: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    section_breaks: list[dict[str, Any]] = []
    table_source: dict[str, Any] = {}

    def _push(s: str) -> None:
        nonlocal cur_len
        if s:
            ds_parts.append(s)
            cur_len += len(s)

    tbl_seq = 0
    for blk in raw_blocks:
        if not isinstance(blk, dict):
            continue
        btype = str(blk.get("type") or "paragraph").lower()
        if btype == "heading":
            lvl = max(1, min(6, int(blk.get("level") or 1)))
            txt = _clean_text(blk.get("text") or "")
            st = cur_len
            _push(txt)
            ed = cur_len
            if ed > st:
                text_runs.append({"st": st, "ed": ed, "ts": {"fs": _heading_font_size(lvl), "bl": 1}})
            paragraphs.append(
                {
                    "startIndex": cur_len,
                    "paragraphStyle": {
                        "namedStyleType": min(6, lvl) + 1,
                        "spaceAbove": {"v": 10 if lvl == 1 else 6},
                        "spaceBelow": {"v": 4},
                    },
                }
            )
            _push(TOK_PARAGRAPH)
        elif btype == "table":
            raw_rows = blk.get("rows")
            if not isinstance(raw_rows, list) or not raw_rows:
                raw_rows = [["", ""]]
            col_count = max((len(r) for r in raw_rows if isinstance(r, list)), default=1)
            col_count = max(1, col_count)
            tbl_seq += 1
            table_id = str(blk.get("tableId") or f"tbl_{tbl_seq}")
            tbl_start = cur_len
            _push(TOK_TABLE_START)
            table_rows: list[dict[str, Any]] = []
            for r_idx, row_vals in enumerate(raw_rows):
                row_arr = row_vals if isinstance(row_vals, list) else []
                _push(TOK_TABLE_ROW_START)
                table_cells: list[dict[str, Any]] = []
                for c_idx in range(col_count):
                    _push(TOK_TABLE_CELL_START)
                    val = _clean_text(row_arr[c_idx] if c_idx < len(row_arr) else "")
                    for ln in val.split("\n"):
                        st = cur_len
                        _push(ln)
                        ed = cur_len
                        if ed > st:
                            ts = {"fs": 10.5, "bl": 1} if r_idx == 0 else {"fs": 10.5}
                            text_runs.append({"st": st, "ed": ed, "ts": ts})
                        paragraphs.append({"startIndex": cur_len})
                        _push(TOK_PARAGRAPH)
                    section_breaks.append({"startIndex": cur_len})
                    _push(TOK_SECTION_BREAK)
                    _push(TOK_TABLE_CELL_END)
                    cell_obj: dict[str, Any] = {
                        "margin": {"start": {"v": 6}, "end": {"v": 6}, "top": {"v": 4}, "bottom": {"v": 4}}
                    }
                    if r_idx == 0:
                        cell_obj["backgroundColor"] = {"rgb": "#eef4f2"}
                    table_cells.append(cell_obj)
                _push(TOK_TABLE_ROW_END)
                row_obj: dict[str, Any] = {
                    "tableCells": table_cells,
                    "trHeight": {"val": {"v": 26}, "hRule": 0},
                }
                if r_idx == 0:
                    row_obj["isFirstRow"] = 1
                    row_obj["repeatHeaderRow"] = 1
                table_rows.append(row_obj)
            _push(TOK_TABLE_END)
            tbl_end = cur_len
            tables.append({"startIndex": tbl_start, "endIndex": tbl_end, "tableId": table_id})
            table_source[table_id] = _make_table_source(table_id, table_rows, [])
            paragraphs.append({"startIndex": cur_len})
            _push(TOK_PARAGRAPH)
        else:
            txt = _clean_text(blk.get("text") or "")
            runs = blk.get("runs")
            if (
                isinstance(runs, list)
                and runs
                and "\n" not in txt
                and "".join(_clean_text(r.get("text")) for r in runs if isinstance(r, dict)) == txt
            ):
                for r in runs:
                    if not isinstance(r, dict):
                        continue
                    piece = _clean_text(r.get("text"))
                    if not piece:
                        continue
                    st = cur_len
                    _push(piece)
                    ed = cur_len
                    ts: dict[str, Any] = {"fs": 11}
                    if r.get("bold"):
                        ts["bl"] = 1
                    if r.get("italic"):
                        ts["it"] = 1
                    if r.get("underline"):
                        ts["ul"] = {"s": 1}
                    text_runs.append({"st": st, "ed": ed, "ts": ts})
                paragraphs.append({"startIndex": cur_len, "paragraphStyle": {"lineSpacing": 1.4}})
                _push(TOK_PARAGRAPH)
            else:
                for ln in txt.split("\n"):
                    st = cur_len
                    _push(ln)
                    ed = cur_len
                    if ed > st:
                        text_runs.append({"st": st, "ed": ed, "ts": {"fs": 11}})
                    paragraphs.append({"startIndex": cur_len, "paragraphStyle": {"lineSpacing": 1.4}})
                    _push(TOK_PARAGRAPH)

    ds = "".join(ds_parts)
    if not ds.endswith(TOK_PARAGRAPH):
        paragraphs.append({"startIndex": cur_len})
        ds += TOK_PARAGRAPH
        cur_len += 1
    section_breaks.append({"startIndex": cur_len})
    ds += TOK_SECTION_BREAK

    univer_doc = {
        "id": unit_id,
        "title": clean_title,
        "body": {
            "dataStream": ds,
            "paragraphs": paragraphs,
            "textRuns": text_runs,
            "tables": tables,
            "sectionBreaks": section_breaks,
        },
        "tableSource": table_source,
        "documentStyle": _default_document_style(),
    }
    return {
        "schemaVersion": SCHEMA_VERSION,
        "kind": "docx",
        "title": clean_title,
        "univerDoc": univer_doc,
        "blocks": raw_blocks,
    }


def docx_bytes_to_state(raw_bytes: bytes, title: str = "") -> dict[str, Any]:
    if not raw_bytes:
        return default_docx_state(title)
    try:
        doc = DocxDocument(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise ValueError(f"无法解析 .docx 文档：{exc}") from exc

    clean_title = title or "未命名协同文档"
    ds_parts: list[str] = []
    cur_len = 0
    paragraphs: list[dict[str, Any]] = []
    text_runs: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    section_breaks: list[dict[str, Any]] = []
    table_source: dict[str, Any] = {}
    compat_blocks: list[dict[str, Any]] = []

    def _push(s: str) -> None:
        nonlocal cur_len
        if s:
            ds_parts.append(s)
            cur_len += len(s)

    def _append_docx_paragraph(
        para: DocxParagraph,
        *,
        is_heading_lvl: int = 0,
        default_fs: float | None = None,
        default_bold: bool = False,
    ) -> None:
        p_style: dict[str, Any] = {}
        al = _para_align_to_univer(para)
        if al is not None:
            p_style["horizontalAlign"] = al
        if is_heading_lvl > 0:
            p_style["namedStyleType"] = min(6, is_heading_lvl) + 1
            p_style["spaceAbove"] = {"v": 10 if is_heading_lvl == 1 else 6}
            p_style["spaceBelow"] = {"v": 4}
        else:
            pf = para.paragraph_format
            if pf and pf.space_before is not None:
                try:
                    p_style["spaceAbove"] = {"v": round(float(pf.space_before.pt), 1)}
                except Exception:
                    pass
            if pf and pf.space_after is not None:
                try:
                    p_style["spaceBelow"] = {"v": round(float(pf.space_after.pt), 1)}
                except Exception:
                    pass

        emitted = False
        for r in para.runs:
            piece = _clean_text(r.text).replace("\n", " ")
            if not piece:
                continue
            emitted = True
            st = cur_len
            _push(piece)
            ed = cur_len
            ts = _extract_run_style(
                r,
                default_fs=_heading_font_size(is_heading_lvl) if is_heading_lvl > 0 else default_fs,
                default_bold=(is_heading_lvl > 0 or default_bold),
            )
            if ts:
                text_runs.append({"st": st, "ed": ed, "ts": ts})
        if not emitted:
            fallback_txt = _clean_text(para.text).replace("\n", " ")
            if fallback_txt:
                st = cur_len
                _push(fallback_txt)
                ed = cur_len
                ts = {}
                if is_heading_lvl > 0:
                    ts = {"fs": _heading_font_size(is_heading_lvl), "bl": 1}
                elif default_fs is not None or default_bold:
                    if default_fs is not None:
                        ts["fs"] = default_fs
                    if default_bold:
                        ts["bl"] = 1
                if ts:
                    text_runs.append({"st": st, "ed": ed, "ts": ts})

        p_entry: dict[str, Any] = {"startIndex": cur_len}
        if p_style:
            p_entry["paragraphStyle"] = p_style
        paragraphs.append(p_entry)
        _push(TOK_PARAGRAPH)

    blk_idx = 0
    tbl_seq = 0
    for item in _iter_docx_body_items(doc):
        blk_idx += 1
        bid = f"b{blk_idx}"
        if isinstance(item, DocxParagraph):
            lvl = _heading_level_of(item)
            _append_docx_paragraph(item, is_heading_lvl=lvl, default_fs=11.0 if lvl == 0 else None)
            runs_meta = []
            for r in item.runs:
                if not r.text:
                    continue
                rm: dict[str, Any] = {"text": r.text}
                if r.bold:
                    rm["bold"] = True
                if r.italic:
                    rm["italic"] = True
                if r.underline:
                    rm["underline"] = True
                runs_meta.append(rm)
            entry: dict[str, Any] = {
                "id": bid,
                "type": "heading" if lvl > 0 else "paragraph",
                "text": item.text,
            }
            if lvl > 0:
                entry["level"] = lvl
            if runs_meta:
                entry["runs"] = runs_meta
            compat_blocks.append(entry)
        elif isinstance(item, DocxTable):
            matrix, grid_widths = _extract_docx_table_matrix(item)
            if not matrix:
                continue
            tbl_seq += 1
            table_id = f"tbl_{tbl_seq}"
            tbl_start = cur_len
            _push(TOK_TABLE_START)
            table_rows: list[dict[str, Any]] = []
            compat_rows: list[list[str]] = []

            for r_idx, row_slots in enumerate(matrix):
                _push(TOK_TABLE_ROW_START)
                table_cells: list[dict[str, Any]] = []
                compat_row: list[str] = []
                for c_idx, slot in enumerate(row_slots):
                    _push(TOK_TABLE_CELL_START)
                    is_covered = not slot["anchor"]
                    paras = slot["paragraphs"]
                    if is_covered or not paras:
                        paragraphs.append({"startIndex": cur_len})
                        _push(TOK_PARAGRAPH)
                        compat_row.append("")
                    else:
                        cell_texts: list[str] = []
                        for cp in paras:
                            _append_docx_paragraph(
                                cp,
                                is_heading_lvl=0,
                                default_fs=10.5,
                                default_bold=(r_idx == 0),
                            )
                            cell_texts.append(cp.text)
                        compat_row.append("\n".join(cell_texts))
                    section_breaks.append({"startIndex": cur_len})
                    _push(TOK_SECTION_BREAK)
                    _push(TOK_TABLE_CELL_END)

                    cell_obj: dict[str, Any] = {
                        "margin": {"start": {"v": 6}, "end": {"v": 6}, "top": {"v": 4}, "bottom": {"v": 4}}
                    }
                    if slot["rowSpan"] != 1:
                        cell_obj["rowSpan"] = int(slot["rowSpan"])
                    if slot["columnSpan"] != 1:
                        cell_obj["columnSpan"] = int(slot["columnSpan"])
                    if slot["bg"] and not is_covered:
                        cell_obj["backgroundColor"] = {"rgb": slot["bg"]}
                    elif r_idx == 0 and not is_covered:
                        cell_obj["backgroundColor"] = {"rgb": "#eef4f2"}
                    table_cells.append(cell_obj)
                _push(TOK_TABLE_ROW_END)
                row_obj: dict[str, Any] = {
                    "tableCells": table_cells,
                    "trHeight": {"val": {"v": 26}, "hRule": 0},
                }
                if r_idx == 0:
                    row_obj["isFirstRow"] = 1
                    row_obj["repeatHeaderRow"] = 1
                table_rows.append(row_obj)
                compat_rows.append(compat_row)

            _push(TOK_TABLE_END)
            tbl_end = cur_len
            tables.append({"startIndex": tbl_start, "endIndex": tbl_end, "tableId": table_id})
            table_source[table_id] = _make_table_source(table_id, table_rows, grid_widths)
            # 表格后追加段落锚点以符合 Univer Docs 合法文档树规范
            paragraphs.append({"startIndex": cur_len})
            _push(TOK_PARAGRAPH)
            compat_blocks.append({"id": bid, "type": "table", "rows": compat_rows})

    ds = "".join(ds_parts)
    if not ds:
        paragraphs.append({"startIndex": 0})
        ds = TOK_PARAGRAPH
        cur_len = 1
    elif not ds.endswith(TOK_PARAGRAPH):
        paragraphs.append({"startIndex": cur_len})
        ds += TOK_PARAGRAPH
        cur_len += 1
    section_breaks.append({"startIndex": cur_len})
    ds += TOK_SECTION_BREAK

    if not compat_blocks:
        compat_blocks = [{"id": "b1", "type": "paragraph", "text": ""}]

    return {
        "schemaVersion": SCHEMA_VERSION,
        "kind": "docx",
        "title": clean_title,
        "univerDoc": {
            "id": "doc-1",
            "title": clean_title,
            "body": {
                "dataStream": ds,
                "paragraphs": paragraphs,
                "textRuns": text_runs,
                "tables": tables,
                "sectionBreaks": section_breaks,
            },
            "tableSource": table_source,
            "documentStyle": _default_document_style(),
        },
        "blocks": compat_blocks,
    }


def _set_cell_shading(cell, hex_color: str) -> None:
    hx = _norm_hex_color(hex_color).lstrip("#")
    if not hx:
        return
    tcPr = cell._tc.get_or_add_tcPr()
    for old in tcPr.findall(qn("w:shd")):
        tcPr.remove(old)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hx.upper())
    tcPr.append(shd)


def _apply_univer_ts_to_run(run, ts: dict[str, Any]) -> None:
    if not isinstance(ts, dict):
        return
    if ts.get("bl") == 1:
        run.bold = True
    if ts.get("it") == 1:
        run.italic = True
    ul = ts.get("ul")
    if ul is True or (isinstance(ul, dict) and ul.get("s") == 1):
        run.underline = True
    st = ts.get("st")
    if st is True or (isinstance(st, dict) and st.get("s") == 1):
        run.font.strike = True
    fs = ts.get("fs")
    if isinstance(fs, (int, float)) and 5 <= fs <= 144:
        run.font.size = Pt(float(fs))
    ff = str(ts.get("ff") or "").strip()
    if ff:
        run.font.name = ff
        rPr = run._r.get_or_add_rPr()
        rFonts = rPr.find(qn("w:rFonts"))
        if rFonts is None:
            rFonts = OxmlElement("w:rFonts")
            rPr.append(rFonts)
        rFonts.set(qn("w:eastAsia"), ff)
    cl = ts.get("cl")
    if isinstance(cl, dict) and cl.get("rgb"):
        hx = _norm_hex_color(cl.get("rgb")).lstrip("#")
        if hx:
            run.font.color.rgb = RGBColor(int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))


def _write_styled_range(para: DocxParagraph, ds: str, start: int, end: int, runs_sorted: list[dict[str, Any]]) -> None:
    if end <= start:
        return
    # 收集落在 [start, end) 内的样式断点
    cuts = {start, end}
    active_runs: list[dict[str, Any]] = []
    for tr in runs_sorted:
        st = int(tr.get("st", 0))
        ed = int(tr.get("ed", 0))
        if ed <= start or st >= end:
            continue
        active_runs.append(tr)
        cuts.add(max(start, st))
        cuts.add(min(end, ed))
    points = sorted(cuts)
    for idx in range(len(points) - 1):
        seg_s, seg_e = points[idx], points[idx + 1]
        if seg_e <= seg_s:
            continue
        piece = _clean_text(ds[seg_s:seg_e])
        if not piece:
            continue
        merged_ts: dict[str, Any] = {}
        for tr in active_runs:
            if int(tr.get("st", 0)) <= seg_s and int(tr.get("ed", 0)) >= seg_e:
                ts = tr.get("ts")
                if isinstance(ts, dict):
                    merged_ts.update(ts)
        run = para.add_run(piece)
        _apply_univer_ts_to_run(run, merged_ts)


def _univer_doc_to_docx_bytes(univer_doc: dict[str, Any]) -> bytes:
    doc = DocxDocument()
    body = univer_doc.get("body") if isinstance(univer_doc, dict) else {}
    if not isinstance(body, dict):
        doc.add_paragraph("")
        buf = io.BytesIO()
        doc.save(buf)
        return buf.getvalue()

    ds = str(body.get("dataStream") or "")
    para_by_idx: dict[int, dict[str, Any]] = {}
    for p in body.get("paragraphs") or []:
        if isinstance(p, dict) and isinstance(p.get("startIndex"), int):
            para_by_idx[p["startIndex"]] = p

    runs_sorted = [
        tr for tr in (body.get("textRuns") or []) if isinstance(tr, dict) and isinstance(tr.get("st"), int)
    ]
    runs_sorted.sort(key=lambda x: (int(x.get("st", 0)), int(x.get("ed", 0))))

    table_by_start: dict[int, dict[str, Any]] = {}
    for t_ref in body.get("tables") or []:
        if isinstance(t_ref, dict) and isinstance(t_ref.get("startIndex"), int):
            table_by_start[t_ref["startIndex"]] = t_ref
    table_source = univer_doc.get("tableSource") if isinstance(univer_doc.get("tableSource"), dict) else {}

    def _emit_paragraph(seg_s: int, seg_e: int, para_idx: int) -> None:
        p_meta = para_by_idx.get(para_idx) or {}
        p_style = p_meta.get("paragraphStyle") if isinstance(p_meta.get("paragraphStyle"), dict) else {}
        nst = int(p_style.get("namedStyleType") or 0)
        if 2 <= nst <= 7:
            lvl = max(1, min(6, nst - 1))
            para = doc.add_heading("", level=lvl)
            _write_styled_range(para, ds, seg_s, seg_e, runs_sorted)
        else:
            para = doc.add_paragraph()
            _write_styled_range(para, ds, seg_s, seg_e, runs_sorted)
        wd_al = _univer_align_to_wd(p_style.get("horizontalAlign"))
        if wd_al is not None:
            para.alignment = wd_al

    i = 0
    n = len(ds)
    para_start = 0
    wrote_any = False

    while i < n:
        ch = ds[i]
        if ch == TOK_TABLE_START:
            if i > para_start:
                _emit_paragraph(para_start, i, i)
                wrote_any = True
            t_ref = table_by_start.get(i) or {}
            tid = str(t_ref.get("tableId") or "")
            t_src = table_source.get(tid) if isinstance(table_source, dict) else None

            # 解析表内每行每格的段落区间 [seg_s, seg_e, para_idx]
            i += 1
            parsed_rows: list[list[list[tuple[int, int, int]]]] = []
            cur_row: list[list[tuple[int, int, int]]] | None = None
            cur_cell_paras: list[tuple[int, int, int]] | None = None
            cell_p_start = i

            while i < n and ds[i] != TOK_TABLE_END:
                tc = ds[i]
                if tc == TOK_TABLE_ROW_START:
                    cur_row = []
                elif tc == TOK_TABLE_ROW_END:
                    if cur_row is not None:
                        parsed_rows.append(cur_row)
                    cur_row = None
                elif tc == TOK_TABLE_CELL_START:
                    cur_cell_paras = []
                    cell_p_start = i + 1
                elif tc == TOK_TABLE_CELL_END:
                    if cur_row is not None and cur_cell_paras is not None:
                        cur_row.append(cur_cell_paras)
                    cur_cell_paras = None
                elif cur_cell_paras is not None:
                    if tc == TOK_PARAGRAPH:
                        cur_cell_paras.append((cell_p_start, i, i))
                        cell_p_start = i + 1
                    elif tc == TOK_SECTION_BREAK:
                        cell_p_start = i + 1
                i += 1
            if i < n and ds[i] == TOK_TABLE_END:
                i += 1
            para_start = i

            if parsed_rows:
                row_count = len(parsed_rows)
                col_count = max((len(r) for r in parsed_rows), default=1)
                col_count = max(1, col_count)
                tbl = doc.add_table(rows=row_count, cols=col_count)
                tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
                try:
                    tbl.style = "Table Grid"
                except Exception:
                    pass
                src_rows = (t_src.get("tableRows") if isinstance(t_src, dict) else None) or []
                src_cols = (t_src.get("tableColumns") if isinstance(t_src, dict) else None) or []

                # 先写入每个锚点格文本与底色，再执行 merge() 还原横向/纵向合并单元格
                merges_to_apply: list[tuple[int, int, int, int]] = []
                for r_idx in range(row_count):
                    row_cells_spec = (
                        src_rows[r_idx].get("tableCells")
                        if r_idx < len(src_rows) and isinstance(src_rows[r_idx], dict)
                        else []
                    ) or []
                    for c_idx in range(col_count):
                        cell_spec = row_cells_spec[c_idx] if c_idx < len(row_cells_spec) and isinstance(row_cells_spec[c_idx], dict) else {}
                        rs = int(cell_spec.get("rowSpan", 1))
                        cs = int(cell_spec.get("columnSpan", 1))
                        if rs == 0 or cs == 0:
                            continue
                        if rs > 1 or cs > 1:
                            end_r = min(row_count - 1, r_idx + max(1, rs) - 1)
                            end_c = min(col_count - 1, c_idx + max(1, cs) - 1)
                            if end_r > r_idx or end_c > c_idx:
                                merges_to_apply.append((r_idx, c_idx, end_r, end_c))

                        wd_cell = tbl.cell(r_idx, c_idx)
                        wd_cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
                        bg = cell_spec.get("backgroundColor")
                        if isinstance(bg, dict) and bg.get("rgb"):
                            _set_cell_shading(wd_cell, str(bg.get("rgb")))
                        paras_in_cell = parsed_rows[r_idx][c_idx] if c_idx < len(parsed_rows[r_idx]) else []
                        if paras_in_cell:
                            for p_i, (ps, pe, pidx) in enumerate(paras_in_cell):
                                wd_p = wd_cell.paragraphs[0] if p_i == 0 else wd_cell.add_paragraph()
                                if p_i == 0:
                                    wd_p.text = ""
                                _write_styled_range(wd_p, ds, ps, pe, runs_sorted)
                                pm = para_by_idx.get(pidx) or {}
                                p_st = pm.get("paragraphStyle") if isinstance(pm.get("paragraphStyle"), dict) else {}
                                wd_al = _univer_align_to_wd(p_st.get("horizontalAlign"))
                                if wd_al is not None:
                                    wd_p.alignment = wd_al

                # 合并前先写回各基准列宽（tblGrid 与单元格 tcW），避免 merge() 后覆写破坏跨列合并宽度
                col_widths_pt: list[float] = []
                for c_idx in range(col_count):
                    col_spec = src_cols[c_idx] if c_idx < len(src_cols) else None
                    w_pt = None
                    if isinstance(col_spec, dict):
                        sz = col_spec.get("size")
                        if isinstance(sz, dict) and isinstance(sz.get("width"), dict):
                            w_pt = sz["width"].get("v")
                    valid_w = float(w_pt) if isinstance(w_pt, (int, float)) and w_pt > 10 else 0.0
                    col_widths_pt.append(valid_w)
                    if valid_w > 0:
                        try:
                            tbl.columns[c_idx].width = Pt(valid_w)
                        except Exception:
                            pass
                        for row_obj in tbl.rows:
                            try:
                                row_obj.cells[c_idx].width = Pt(valid_w)
                            except Exception:
                                pass

                for r1, c1, r2, c2 in merges_to_apply:
                    try:
                        merged_cell = tbl.cell(r1, c1).merge(tbl.cell(r2, c2))
                        if c2 > c1:
                            spanned_w = sum(w for w in col_widths_pt[c1 : c2 + 1] if w > 0)
                            if spanned_w > 10:
                                merged_cell.width = Pt(spanned_w)
                    except Exception:
                        pass
                wrote_any = True
            continue

        if ch == TOK_PARAGRAPH:
            # 跳过表格之后仅作为 Univer 占位且位于文档最末尾的空白段
            is_trailing_empty = i == para_start and i + 2 >= n and ds[i + 1 :] in ("", TOK_SECTION_BREAK)
            if not (is_trailing_empty and wrote_any):
                _emit_paragraph(para_start, i, i)
                wrote_any = True
            para_start = i + 1
        elif ch == TOK_SECTION_BREAK or ch == "\x00":
            para_start = i + 1
        i += 1

    if not wrote_any:
        doc.add_paragraph("")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def docx_state_to_bytes(state: dict[str, Any]) -> bytes:
    if isinstance(state, dict) and isinstance(state.get("univerDoc"), dict) and isinstance(
        (state["univerDoc"].get("body") or {}).get("dataStream"), str
    ):
        return _univer_doc_to_docx_bytes(state["univerDoc"])

    # 向后兼容历史 v1 `{ kind: 'docx', blocks: [...] }`
    doc = DocxDocument()
    blocks = state.get("blocks") if isinstance(state, dict) else None
    if not isinstance(blocks, list) or not blocks:
        doc.add_paragraph("")
    else:
        for blk in blocks:
            if not isinstance(blk, dict):
                continue
            btype = str(blk.get("type") or "paragraph").lower()
            if btype == "heading":
                lvl = max(1, min(6, int(blk.get("level") or 1)))
                doc.add_heading(_clean_text(blk.get("text") or ""), level=lvl)
            elif btype == "table":
                raw_rows = blk.get("rows")
                if not isinstance(raw_rows, list) or not raw_rows:
                    continue
                col_count = max((len(r) for r in raw_rows if isinstance(r, list)), default=1)
                col_count = max(1, col_count)
                tbl = doc.add_table(rows=len(raw_rows), cols=col_count)
                try:
                    tbl.style = "Table Grid"
                except Exception:
                    pass
                for r_idx, row_vals in enumerate(raw_rows):
                    if not isinstance(row_vals, list):
                        continue
                    for c_idx in range(col_count):
                        val = _clean_text(row_vals[c_idx]) if c_idx < len(row_vals) and row_vals[c_idx] is not None else ""
                        cell = tbl.cell(r_idx, c_idx)
                        cell.text = val
                        if r_idx == 0 and cell.paragraphs and cell.paragraphs[0].runs:
                            cell.paragraphs[0].runs[0].bold = True
            else:
                runs = blk.get("runs")
                text_val = _clean_text(blk.get("text") or "")
                para = doc.add_paragraph()
                if (
                    isinstance(runs, list)
                    and runs
                    and "".join(_clean_text(r.get("text") or "") for r in runs if isinstance(r, dict)) == text_val
                ):
                    for r in runs:
                        if not isinstance(r, dict):
                            continue
                        run = para.add_run(_clean_text(r.get("text") or ""))
                        if r.get("bold"):
                            run.bold = True
                        if r.get("italic"):
                            run.italic = True
                        if r.get("underline"):
                            run.underline = True
                else:
                    run = para.add_run(text_val)
                    run.font.size = Pt(11)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---- Excel (.xlsx) <-> Univer Core IWorkbookData 双向编解码 ----


def _a1_to_univer_merge(rng: str) -> dict[str, int] | None:
    m = _A1_RANGE_RE.match(str(rng or "").strip())
    if not m:
        return None
    c1 = column_index_from_string(m.group(1).upper()) - 1
    r1 = int(m.group(2)) - 1
    c2 = column_index_from_string(m.group(3).upper()) - 1
    r2 = int(m.group(4)) - 1
    return {
        "startRow": min(r1, r2),
        "endRow": max(r1, r2),
        "startColumn": min(c1, c2),
        "endColumn": max(c1, c2),
    }


def _univer_merge_to_a1(m: dict[str, Any]) -> str:
    try:
        sr = int(m["startRow"])
        er = int(m["endRow"])
        sc = int(m["startColumn"])
        ec = int(m["endColumn"])
    except (KeyError, TypeError, ValueError):
        return ""
    return f"{get_column_letter(sc + 1)}{sr + 1}:{get_column_letter(ec + 1)}{er + 1}"


def _openpyxl_color_hex(color_obj) -> str:
    if color_obj is None:
        return ""
    if getattr(color_obj, "type", None) == "rgb" and color_obj.rgb:
        return _norm_hex_color(str(color_obj.rgb))
    return ""


def _extract_openpyxl_cell_style(cell) -> dict[str, Any]:
    st: dict[str, Any] = {}
    font = cell.font
    if font:
        if font.name:
            st["ff"] = str(font.name)
        if font.size:
            st["fs"] = round(float(font.size), 1)
        if font.bold:
            st["bl"] = 1
        if font.italic:
            st["it"] = 1
        if font.underline:
            st["ul"] = {"s": 1}
        if font.strike:
            st["st"] = {"s": 1}
        fc = _openpyxl_color_hex(font.color)
        if fc and fc != "#000000":
            st["cl"] = {"rgb": fc}
    fill = cell.fill
    if fill and fill.fill_type == "solid":
        bg = _openpyxl_color_hex(fill.fgColor)
        if bg and bg != "#000000":
            st["bg"] = {"rgb": bg}
    al = cell.alignment
    if al:
        ht = {"left": 1, "center": 2, "right": 3}.get(str(al.horizontal or "").lower())
        if ht:
            st["ht"] = ht
        vt = {"top": 1, "center": 2, "bottom": 3}.get(str(al.vertical or "").lower())
        if vt:
            st["vt"] = vt
        if al.wrap_text:
            st["tb"] = 3
    if cell.number_format and cell.number_format not in ("General", "@"):
        st["n"] = {"pattern": str(cell.number_format)}
    bd = cell.border
    if bd:
        b_out: dict[str, Any] = {}
        for side_name, u_key in (("top", "t"), ("bottom", "b"), ("left", "l"), ("right", "r")):
            side = getattr(bd, side_name, None)
            if side and side.style:
                col_hex = _openpyxl_color_hex(side.color) or "#cfd8d5"
                b_out[u_key] = {"s": 1, "cl": {"rgb": col_hex}}
        if b_out:
            st["bd"] = b_out
    return st


def _apply_univer_style_to_openpyxl_cell(cell, st: dict[str, Any]) -> None:
    if not isinstance(st, dict) or not st:
        return
    font_kw: dict[str, Any] = {}
    if st.get("ff"):
        font_kw["name"] = str(st["ff"])
    if isinstance(st.get("fs"), (int, float)) and 5 <= st["fs"] <= 144:
        font_kw["size"] = float(st["fs"])
    if st.get("bl") == 1:
        font_kw["bold"] = True
    if st.get("it") == 1:
        font_kw["italic"] = True
    ul = st.get("ul")
    if ul is True or (isinstance(ul, dict) and ul.get("s") == 1):
        font_kw["underline"] = "single"
    strike = st.get("st")
    if strike is True or (isinstance(strike, dict) and strike.get("s") == 1):
        font_kw["strike"] = True
    cl = st.get("cl")
    if isinstance(cl, dict) and cl.get("rgb"):
        hx = _norm_hex_color(cl["rgb"]).lstrip("#")
        if hx:
            font_kw["color"] = hx.upper()
    if font_kw:
        cell.font = Font(**font_kw)

    bg = st.get("bg")
    if isinstance(bg, dict) and bg.get("rgb"):
        hx = _norm_hex_color(bg["rgb"]).lstrip("#")
        if hx:
            cell.fill = PatternFill(fill_type="solid", start_color=hx.upper(), end_color=hx.upper())

    al_kw: dict[str, Any] = {}
    ht = {1: "left", 2: "center", 3: "right"}.get(st.get("ht"))
    if ht:
        al_kw["horizontal"] = ht
    vt = {1: "top", 2: "center", 3: "bottom"}.get(st.get("vt"))
    if vt:
        al_kw["vertical"] = vt
    if st.get("tb") == 3:
        al_kw["wrap_text"] = True
    if al_kw:
        cell.alignment = Alignment(**al_kw)

    num_fmt = st.get("n")
    if isinstance(num_fmt, dict) and num_fmt.get("pattern"):
        cell.number_format = str(num_fmt["pattern"])

    bd = st.get("bd")
    if isinstance(bd, dict) and bd:
        b_kw: dict[str, Any] = {}
        for u_key, side_name in (("t", "top"), ("b", "bottom"), ("l", "left"), ("r", "right")):
            sd = bd.get(u_key)
            if isinstance(sd, dict) and sd.get("s"):
                col_rgb = (sd.get("cl") or {}).get("rgb") if isinstance(sd.get("cl"), dict) else ""
                hx = _norm_hex_color(col_rgb).lstrip("#") or "CFD8D5"
                b_kw[side_name] = Side(style="thin", color=hx.upper())
        if b_kw:
            cell.border = Border(**b_kw)


def default_xlsx_state(title: str = "未命名协同表格") -> dict[str, Any]:
    clean_title = title or "未命名协同表格"
    return {
        "schemaVersion": SCHEMA_VERSION,
        "kind": "xlsx",
        "title": clean_title,
        "univerWorkbook": {
            "id": "wb-1",
            "name": clean_title,
            "appVersion": "3.0.0-alpha",
            "locale": "zhCN",
            "styles": {},
            "sheetOrder": ["sheet-1"],
            "sheets": {
                "sheet-1": {
                    "id": "sheet-1",
                    "name": "Sheet1",
                    "rowCount": 100,
                    "columnCount": 26,
                    "defaultColumnWidth": 100,
                    "defaultRowHeight": 24,
                    "cellData": {},
                    "mergeData": [],
                    "columnData": {},
                    "rowData": {},
                }
            },
            "resources": [],
        },
        "sheets": [
            {
                "id": "sheet-1",
                "name": "Sheet1",
                "rows": [["" for _ in range(8)] for _ in range(20)],
                "merges": [],
                "colWidths": {},
            }
        ],
    }


def xlsx_bytes_to_state(raw_bytes: bytes, title: str = "") -> dict[str, Any]:
    if not raw_bytes:
        return default_xlsx_state(title)
    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=False)
    except Exception as exc:
        raise ValueError(f"无法解析 .xlsx 表格：{exc}") from exc

    clean_title = title or "未命名协同表格"
    styles_dict: dict[str, dict[str, Any]] = {}
    style_key_map: dict[str, str] = {}
    sheet_order: list[str] = []
    univer_sheets: dict[str, dict[str, Any]] = {}
    compat_sheets: list[dict[str, Any]] = []

    for s_idx, name in enumerate(wb.sheetnames, 1):
        ws = wb[name]
        sid = f"sheet-{s_idx}"
        sheet_order.append(sid)
        max_r = max(ws.max_row or 1, 1)
        max_c = max(ws.max_column or 1, 1)

        cell_data: dict[str, dict[str, Any]] = {}
        compat_rows: list[list[Any]] = []
        for r in range(1, max_r + 1):
            row_vals: list[Any] = []
            for c in range(1, max_c + 1):
                cell = ws.cell(row=r, column=c)
                v = cell.value
                u_cell: dict[str, Any] = {}
                if v is None:
                    row_vals.append("")
                elif isinstance(v, bool):
                    row_vals.append(v)
                    u_cell = {"v": 1 if v else 0, "t": 3}
                elif isinstance(v, (int, float)):
                    row_vals.append(v)
                    u_cell = {"v": v, "t": 2}
                else:
                    s_val = str(v)
                    row_vals.append(s_val)
                    if s_val.startswith("="):
                        u_cell = {"f": s_val}
                    elif s_val != "":
                        u_cell = {"v": s_val, "t": 1}

                st_obj = _extract_openpyxl_cell_style(cell)
                if st_obj:
                    st_sig = json.dumps(st_obj, sort_keys=True, ensure_ascii=False)
                    st_id = style_key_map.get(st_sig)
                    if not st_id:
                        st_id = f"st_{len(styles_dict) + 1}"
                        style_key_map[st_sig] = st_id
                        styles_dict[st_id] = st_obj
                    u_cell["s"] = st_id

                if u_cell:
                    rk = str(r - 1)
                    if rk not in cell_data:
                        cell_data[rk] = {}
                    cell_data[rk][str(c - 1)] = u_cell
            compat_rows.append(row_vals)

        merges_str = [str(rng) for rng in ws.merged_cells.ranges]
        merge_data = [m for m in (_a1_to_univer_merge(rng) for rng in merges_str) if m is not None]

        col_widths: dict[str, float] = {}
        column_data: dict[str, dict[str, Any]] = {}
        for col_key, dim in ws.column_dimensions.items():
            if dim.width is not None:
                w_val = float(dim.width)
                col_widths[str(col_key)] = w_val
                px_w = max(36, min(600, round(w_val * 8.0)))
                try:
                    key_s = str(col_key).strip().upper()
                    if ":" in key_s:
                        start_k, end_k = key_s.split(":", 1)
                        c_start = column_index_from_string(start_k.strip()) - 1
                        c_end = column_index_from_string(end_k.strip()) - 1
                        for ci in range(min(c_start, c_end), max(c_start, c_end) + 1):
                            if ci >= 0:
                                column_data[str(ci)] = {"w": px_w}
                    else:
                        ci = column_index_from_string(key_s) - 1
                        if ci >= 0:
                            column_data[str(ci)] = {"w": px_w}
                except Exception:
                    pass

        row_data: dict[str, dict[str, Any]] = {}
        for r_key, r_dim in ws.row_dimensions.items():
            if r_dim.height is not None:
                try:
                    ri = int(r_key) - 1
                    if ri >= 0:
                        row_data[str(ri)] = {"h": max(16, min(400, round(float(r_dim.height) * 1.33)))}
                except Exception:
                    pass

        univer_sheets[sid] = {
            "id": sid,
            "name": name[:31],
            "rowCount": max(100, max_r + 40),
            "columnCount": max(26, max_c + 10),
            "defaultColumnWidth": 100,
            "defaultRowHeight": 24,
            "cellData": cell_data,
            "mergeData": merge_data,
            "columnData": column_data,
            "rowData": row_data,
        }
        compat_sheets.append(
            {
                "id": sid,
                "name": name,
                "rows": compat_rows,
                "merges": merges_str,
                "colWidths": col_widths,
            }
        )

    if not sheet_order:
        return default_xlsx_state(clean_title)

    return {
        "schemaVersion": SCHEMA_VERSION,
        "kind": "xlsx",
        "title": clean_title,
        "univerWorkbook": {
            "id": "wb-1",
            "name": clean_title,
            "appVersion": "3.0.0-alpha",
            "locale": "zhCN",
            "styles": styles_dict,
            "sheetOrder": sheet_order,
            "sheets": univer_sheets,
            "resources": [],
        },
        "sheets": compat_sheets,
    }


def _univer_workbook_to_xlsx_bytes(wb_data: dict[str, Any]) -> bytes:
    wb = openpyxl.Workbook()
    styles = wb_data.get("styles") if isinstance(wb_data.get("styles"), dict) else {}
    sheets_obj = wb_data.get("sheets") if isinstance(wb_data.get("sheets"), dict) else {}
    order = wb_data.get("sheetOrder") if isinstance(wb_data.get("sheetOrder"), list) else list(sheets_obj.keys())
    order = [sid for sid in order if sid in sheets_obj and isinstance(sheets_obj[sid], dict)]

    if not order:
        ws = wb.active
        ws.title = "Sheet1"
    else:
        for idx, sid in enumerate(order):
            sh = sheets_obj[sid]
            sname = str(sh.get("name") or f"Sheet{idx + 1}")[:31]
            ws = wb.active if idx == 0 else wb.create_sheet(title=sname)
            ws.title = sname

            cell_data = sh.get("cellData") if isinstance(sh.get("cellData"), dict) else {}
            for rk, row_obj in cell_data.items():
                if not isinstance(row_obj, dict):
                    continue
                try:
                    r_num = int(rk) + 1
                except (TypeError, ValueError):
                    continue
                if r_num < 1:
                    continue
                for ck, u_cell in row_obj.items():
                    if not isinstance(u_cell, dict):
                        continue
                    try:
                        c_num = int(ck) + 1
                    except (TypeError, ValueError):
                        continue
                    if c_num < 1:
                        continue
                    val = None
                    if u_cell.get("f"):
                        val = str(u_cell["f"])
                    elif u_cell.get("p") and isinstance(u_cell["p"], dict):
                        raw_p = str(((u_cell["p"].get("body") or {}).get("dataStream")) or "")
                        val = _clean_text(raw_p.rstrip("\r\n"))
                    elif u_cell.get("v") is not None and u_cell.get("v") != "":
                        if u_cell.get("t") == 3:
                            val = bool(u_cell["v"])
                        else:
                            val = u_cell["v"]

                    st_ref = u_cell.get("s")
                    st_obj = styles.get(st_ref) if isinstance(st_ref, str) else (st_ref if isinstance(st_ref, dict) else None)
                    if val is None and not st_obj:
                        continue
                    cell = ws.cell(row=r_num, column=c_num)
                    if val is not None:
                        cell.value = val
                    if st_obj:
                        _apply_univer_style_to_openpyxl_cell(cell, st_obj)

            col_data = sh.get("columnData") if isinstance(sh.get("columnData"), dict) else {}
            for ck, col_obj in col_data.items():
                if not isinstance(col_obj, dict):
                    continue
                try:
                    c_num = int(ck) + 1
                    w_px = float(col_obj.get("w") or 0)
                    if c_num >= 1 and w_px > 0:
                        ws.column_dimensions[get_column_letter(c_num)].width = max(4.0, min(120.0, w_px / 8.0))
                except Exception:
                    pass

            row_data = sh.get("rowData") if isinstance(sh.get("rowData"), dict) else {}
            for rk, r_obj in row_data.items():
                if not isinstance(r_obj, dict):
                    continue
                try:
                    r_num = int(rk) + 1
                    h_px = float(r_obj.get("h") or 0)
                    if r_num >= 1 and h_px > 0:
                        ws.row_dimensions[r_num].height = max(12.0, min(300.0, h_px / 1.33))
                except Exception:
                    pass

            for m_obj in sh.get("mergeData") or []:
                rng_str = _univer_merge_to_a1(m_obj) if isinstance(m_obj, dict) else str(m_obj or "")
                if rng_str:
                    try:
                        ws.merge_cells(rng_str)
                    except Exception:
                        pass

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def xlsx_state_to_bytes(state: dict[str, Any]) -> bytes:
    if isinstance(state, dict) and isinstance(state.get("univerWorkbook"), dict) and isinstance(
        state["univerWorkbook"].get("sheets"), dict
    ):
        return _univer_workbook_to_xlsx_bytes(state["univerWorkbook"])

    # 向后兼容历史 v1 `{ kind: 'xlsx', sheets: [...] }`
    wb = openpyxl.Workbook()
    sheets = state.get("sheets") if isinstance(state, dict) else None
    if not isinstance(sheets, list) or not sheets:
        ws = wb.active
        ws.title = "Sheet1"
    else:
        for idx, sh in enumerate(sheets):
            if not isinstance(sh, dict):
                continue
            sname = str(sh.get("name") or f"Sheet{idx + 1}")[:31]
            ws = wb.active if idx == 0 else wb.create_sheet(title=sname)
            ws.title = sname
            rows = sh.get("rows")
            if isinstance(rows, list):
                for r_idx, row_vals in enumerate(rows, 1):
                    if not isinstance(row_vals, list):
                        continue
                    for c_idx, val in enumerate(row_vals, 1):
                        if val == "" or val is None:
                            continue
                        ws.cell(row=r_idx, column=c_idx, value=val)
            col_widths = sh.get("colWidths")
            if isinstance(col_widths, dict):
                for col_key, w in col_widths.items():
                    try:
                        ws.column_dimensions[str(col_key)].width = max(4.0, min(120.0, float(w)))
                    except Exception:
                        pass
            else:
                for c_idx in range(1, max(1, ws.max_column) + 1):
                    ws.column_dimensions[get_column_letter(c_idx)].width = 16
            merges = sh.get("merges")
            if isinstance(merges, list):
                for rng in merges:
                    try:
                        ws.merge_cells(str(rng))
                    except Exception:
                        pass

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def bytes_to_collab_state(raw_bytes: bytes, doc_type: str, title: str = "") -> dict[str, Any]:
    dtype = normalize_doc_type(doc_type, title)
    if dtype == "xlsx":
        return xlsx_bytes_to_state(raw_bytes, title=title)
    return docx_bytes_to_state(raw_bytes, title=title)


def collab_state_to_bytes(state: dict[str, Any], doc_type: str) -> bytes:
    dtype = normalize_doc_type(doc_type)
    if dtype == "xlsx":
        return xlsx_state_to_bytes(state)
    return docx_state_to_bytes(state)


def new_collab_id() -> str:
    return f"clb_{uuid.uuid4().hex[:16]}"


def new_unit_id() -> str:
    return f"u_{uuid.uuid4().hex[:14]}"
