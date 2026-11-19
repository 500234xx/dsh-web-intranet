"""S20 导出：月报 Word（docxtpl+python-docx 补合并）、
类别台账 Excel（openpyxl，可经 S11 回导）。"""

import io
import json
from pathlib import Path

from docxtpl import DocxTemplate
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

_TPL = str(Path(__file__).parent / "templates" / "mreport.docx")


def _merge_table_grouped(table, merge_cols):
    """按层级合并 table 的指定列：第 k 列只在前面各合并列
    值都相同的行段内按同值合并（父组内才并子级，
    [北区,1栋]/[南区,1栋] 不会把 1栋 并起来）。
    merge_cols 为列下标列表，顺序即层级。行 0 是表头。"""
    for k, ci in enumerate(merge_cols):
        start = 1
        while start < len(table.rows):
            end = start + 1
            while end < len(table.rows):
                row_e, row_s = table.rows[end], table.rows[start]
                if row_e.cells[ci].text != row_s.cells[ci].text:
                    break
                if any(
                    row_e.cells[p].text != row_s.cells[p].text
                    for p in merge_cols[:k]
                ):
                    break
                end += 1
            if end - start > 1:
                merged = table.rows[start].cells[ci]
                for ri in range(start + 1, end):
                    merged = merged.merge(table.rows[ri].cells[ci])
            start = end


def export_mreport_docx(title: str, sections: dict,
                        tables: list) -> bytes:
    """渲染模板（autoescape 必开：内容带 &<> 时不开会丢行
    不报错——spec 验证结论）；渲染后补纵向合并。"""
    tpl = DocxTemplate(_TPL)
    ctx = {
        "title": title,
        "sections": [
            {"name": k, "text": v} for k, v in sections.items()
        ],
        "tables": [
            {
                "name": tb["name"],
                "rows": [
                    {
                        f"c{i + 1}": (
                            row.get(col, "")
                            if i < len(tb["columns"]) else ""
                        )
                        for i, col in enumerate(
                            (tb["columns"] + [""] * 6)[:6])
                    }
                    for row in tb["rows"]
                ],
            }
            for tb in tables
        ],
        "c1": "", "c2": "", "c3": "",
        "c4": "", "c5": "", "c6": "",
    }
    # 表头列名也要进 context：首个表的列名
    for tb, ctx_tb in zip(tables, ctx["tables"], strict=False):
        for i, c in enumerate((tb["columns"] + [""] * 6)[:6]):
            ctx[f"c{i + 1}"] = c
    tpl.render(ctx, autoescape=True)
    buf = io.BytesIO()
    tpl.save(buf)
    # 纵向合并：附表的分类层级列（group_cols）按层级并，
    # 责任部门 列在层级组内再并
    import docx

    buf.seek(0)
    d = docx.Document(buf)
    for t_i, tb in enumerate(tables):
        if t_i >= len(d.tables):
            break
        cols = tb["columns"]
        group_names = [
            g for g in (tb.get("group_cols") or [])
            if g in cols[:6]
        ]
        merge_names = list(group_names)
        if "责任部门" in cols[:6]:
            merge_names.append("责任部门")
        if not merge_names:
            continue
        merge_cols = [cols.index(n) for n in merge_names]
        _merge_table_grouped(d.tables[t_i], merge_cols)
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


_BOLD = Font(bold=True)
_TITLE_FONT = Font(bold=True, size=16)


def _merge_col_grouped(ws, ci, parents, first_row, n_rows):
    """台账列合并：ci 列只在 parents 列值全同的行段内按
    同值纵向合并（分类层级父组约束）。"""
    start = first_row
    last = first_row + n_rows
    while start < last:
        end = start + 1
        while end < last:
            if ws.cell(row=end, column=ci).value \
                    != ws.cell(row=start, column=ci).value:
                break
            if any(
                ws.cell(row=end, column=p).value
                != ws.cell(row=start, column=p).value
                for p in parents
            ):
                break
            end += 1
        if end - start > 1:
            ws.merge_cells(
                start_row=start, start_column=ci,
                end_row=end - 1, end_column=ci)
        start = end


def export_tasks_xlsx(cat_name: str, columns: list,
                      classify_levels: list, rows: list,
                      summary: str) -> bytes:
    """台账导出：标题行（合并居中）+ 汇总说明 + 表头 +
    数据行；分类层级列按父组约束纵向合并。"""
    wb = Workbook()
    ws = wb.active
    headers = list(classify_levels) + list(columns)
    span = max(len(headers), 1)
    t = ws.cell(row=1, column=1, value=f"{cat_name}督办台账")
    t.font = _TITLE_FONT
    t.alignment = Alignment(horizontal="center")
    if span > 1:
        ws.merge_cells(
            start_row=1, start_column=1,
            end_row=1, end_column=span)
    s = ws.cell(row=2, column=1, value=summary)
    s.font = _BOLD
    if span > 1:
        ws.merge_cells(
            start_row=2, start_column=1,
            end_row=2, end_column=span)
    for ci, h in enumerate(headers, 1):
        c = ws.cell(row=3, column=ci, value=h)
        c.font = _BOLD
        c.alignment = Alignment(horizontal="center")
    for ri, row in enumerate(rows, 4):
        for ci, v in enumerate(row, 1):
            ws.cell(row=ri, column=ci, value=v)
    # 分类层级列：逐级合并，子级只在父级同值组内并
    for ci in range(1, len(classify_levels) + 1):
        _merge_col_grouped(
            ws, ci, range(1, ci), 4, len(rows))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
