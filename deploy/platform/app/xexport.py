"""S20 导出：月报 Word（docxtpl+python-docx 补合并）、
类别台账 Excel（openpyxl，可经 S11 回导）。"""

import io
import json
from pathlib import Path

from docxtpl import DocxTemplate
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

_TPL = str(Path(__file__).parent / "templates" / "mreport.docx")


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
    # 纵向合并：每个附表里 责任部门 列（c3）同值连续行合并
    import docx

    buf.seek(0)
    d = docx.Document(buf)
    for t_i, tb in enumerate(tables):
        cols = tb["columns"]
        merge_cols = [
            i for i, c in enumerate(cols[:6])
            if c == "责任部门"
        ]
        if not merge_cols:
            continue
        table = d.tables[t_i]
        for ci in merge_cols:
            start = 1
            while start < len(table.rows):
                end = start + 1
                while (end < len(table.rows)
                       and table.rows[end].cells[ci].text
                       == table.rows[start].cells[ci].text):
                    end += 1
                if end - start > 1:
                    merged = table.rows[start].cells[ci]
                    for ri in range(start + 1, end):
                        merged = merged.merge(
                            table.rows[ri].cells[ci])
                start = end
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


_BOLD = Font(bold=True)


def export_tasks_xlsx(cat_name: str, columns: list,
                      classify_levels: list, rows: list,
                      summary: str) -> bytes:
    """台账导出：首行汇总说明（平台按数据生成）+ 表头 +
    数据行；分类层级列连续同值纵向合并。"""
    wb = Workbook()
    ws = wb.active
    headers = list(classify_levels) + list(columns)
    span = max(len(headers), 1)
    ws.cell(row=1, column=1, value=summary)
    if span > 1:
        ws.merge_cells(
            start_row=1, start_column=1,
            end_row=1, end_column=span)
    ws.cell(row=1, column=1).font = _BOLD
    for ci, h in enumerate(headers, 1):
        c = ws.cell(row=2, column=ci, value=h)
        c.font = _BOLD
        c.alignment = Alignment(horizontal="center")
    for ri, row in enumerate(rows, 3):
        for ci, v in enumerate(row, 1):
            ws.cell(row=ri, column=ci, value=v)
    # 分类层级列连续同值合并（从首列逐级）
    for ci in range(1, len(classify_levels) + 1):
        start = 3
        while start < 3 + len(rows):
            end = start + 1
            while (end < 3 + len(rows)
                   and ws.cell(row=end, column=ci).value
                   == ws.cell(row=start, column=ci).value):
                end += 1
            if end - start > 1:
                ws.merge_cells(
                    start_row=start, start_column=ci,
                    end_row=end - 1, end_column=ci)
            start = end
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
