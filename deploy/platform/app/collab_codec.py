"""纯开源 `.docx` / `.xlsx` 与平台协同状态（Plan B1）双向高保真编解码器。

严格使用 Apache-2.0 / MIT 依赖（`python-docx` / `openpyxl`），零商业授权过期锁、跨架构同构，
完整保留 Word 标题层级、段落顺序与表格结构（供上层业务场景精确解析附表 1/2）及 Excel 多工作表/公式。
"""

from __future__ import annotations

import hashlib
import io
import uuid
from typing import Any

from docx import Document as DocxDocument
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.shared import Pt
from docx.table import Table as DocxTable
from docx.text.paragraph import Paragraph as DocxParagraph
import openpyxl
from openpyxl.utils import get_column_letter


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


def default_docx_state(title: str = "未命名协同文档") -> dict[str, Any]:
    return {
        "kind": "docx",
        "title": title or "未命名协同文档",
        "blocks": [
            {"id": "b1", "type": "heading", "level": 1, "text": title or "未命名协同文档"},
            {"id": "b2", "type": "paragraph", "text": ""},
        ],
    }


def docx_bytes_to_state(raw_bytes: bytes, title: str = "") -> dict[str, Any]:
    if not raw_bytes:
        return default_docx_state(title)
    try:
        doc = DocxDocument(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise ValueError(f"无法解析 .docx 文档：{exc}") from exc

    blocks: list[dict[str, Any]] = []
    idx = 0
    for item in _iter_docx_body_items(doc):
        idx += 1
        bid = f"b{idx}"
        if isinstance(item, DocxParagraph):
            lvl = _heading_level_of(item)
            runs = []
            for r in item.runs:
                if not r.text:
                    continue
                r_meta: dict[str, Any] = {"text": r.text}
                if r.bold:
                    r_meta["bold"] = True
                if r.italic:
                    r_meta["italic"] = True
                if r.underline:
                    r_meta["underline"] = True
                runs.append(r_meta)
            entry: dict[str, Any] = {
                "id": bid,
                "type": "heading" if lvl > 0 else "paragraph",
                "text": item.text,
            }
            if lvl > 0:
                entry["level"] = lvl
            if runs:
                entry["runs"] = runs
            blocks.append(entry)
        elif isinstance(item, DocxTable):
            rows_data: list[list[str]] = []
            for row in item.rows:
                rows_data.append([cell.text for cell in row.cells])
            blocks.append({"id": bid, "type": "table", "rows": rows_data})

    if not blocks:
        blocks = [{"id": "b1", "type": "paragraph", "text": ""}]
    return {
        "kind": "docx",
        "title": title or "未命名协同文档",
        "blocks": blocks,
    }


def docx_state_to_bytes(state: dict[str, Any]) -> bytes:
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
                lvl = int(blk.get("level") or 1)
                lvl = max(1, min(6, lvl))
                doc.add_heading(str(blk.get("text") or ""), level=lvl)
            elif btype == "table":
                raw_rows = blk.get("rows")
                if not isinstance(raw_rows, list) or not raw_rows:
                    continue
                col_count = max(
                    (len(r) for r in raw_rows if isinstance(r, list)),
                    default=1,
                )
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
                        val = str(row_vals[c_idx]) if c_idx < len(row_vals) and row_vals[c_idx] is not None else ""
                        cell = tbl.cell(r_idx, c_idx)
                        cell.text = val
                        if r_idx == 0 and cell.paragraphs and cell.paragraphs[0].runs:
                            cell.paragraphs[0].runs[0].bold = True
            else:
                runs = blk.get("runs")
                text_val = str(blk.get("text") or "")
                para = doc.add_paragraph()
                if isinstance(runs, list) and runs and "".join(str(r.get("text") or "") for r in runs if isinstance(r, dict)) == text_val:
                    for r in runs:
                        if not isinstance(r, dict):
                            continue
                        run = para.add_run(str(r.get("text") or ""))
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


def default_xlsx_state(title: str = "未命名协同表格") -> dict[str, Any]:
    return {
        "kind": "xlsx",
        "title": title or "未命名协同表格",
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

    sheets: list[dict[str, Any]] = []
    for s_idx, name in enumerate(wb.sheetnames, 1):
        ws = wb[name]
        max_r = max(ws.max_row or 1, 1)
        max_c = max(ws.max_column or 1, 1)
        rows: list[list[Any]] = []
        for r in range(1, max_r + 1):
            row_vals: list[Any] = []
            for c in range(1, max_c + 1):
                v = ws.cell(row=r, column=c).value
                if v is None:
                    row_vals.append("")
                elif isinstance(v, (int, float, bool, str)):
                    row_vals.append(v)
                else:
                    row_vals.append(str(v))
            rows.append(row_vals)
        merges = [str(rng) for rng in ws.merged_cells.ranges]
        col_widths: dict[str, float] = {}
        for col_key, dim in ws.column_dimensions.items():
            if dim.width is not None:
                col_widths[str(col_key)] = float(dim.width)
        sheets.append(
            {
                "id": f"sheet-{s_idx}",
                "name": name,
                "rows": rows,
                "merges": merges,
                "colWidths": col_widths,
            }
        )
    if not sheets:
        return default_xlsx_state(title)
    return {
        "kind": "xlsx",
        "title": title or "未命名协同表格",
        "sheets": sheets,
    }


def xlsx_state_to_bytes(state: dict[str, Any]) -> bytes:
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
