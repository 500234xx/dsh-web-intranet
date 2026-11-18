"""台账 Excel 规整（S11）

真实台账的通病：表头上方有标题行、分类层级/部门分组全用合并
单元格表达、有隐藏列、日期存纯数字（Excel 序列值）、百分比
存 0~1 小数。这里统一规整成 [{sheet, headers, rows}] 交给智能体
做字段映射。
"""

import datetime
import io
import re

from openpyxl import load_workbook
from openpyxl.utils import column_index_from_string
from openpyxl.utils.datetime import from_excel

_DATE_HINTS = ("时限", "日期", "时间", "下达", "交办", "期限")
_STATUS_PCT = re.compile(
    r"^(推进中|已完成|未开始|滞后|暂停|终止)\s*"
    r"(\d{1,3}(?:\.\d+)?)\s*%?$")

_PCT_HINTS = ("进度", "%", "完成率")


def _col_hidden(ws, idx: int) -> bool:
    for letter, dim in ws.column_dimensions.items():
        try:
            lo = column_index_from_string(letter)
        except ValueError:
            continue
        if lo == idx and dim.hidden:
            return True
    return False


def _looks_header(cells) -> bool:
    """表头行：>=2 个非空文本格（标题行通常单格跨行合并，
    回填后整行同值——文本格仍会 >=2，靠"重复值占比"区分）。"""
    texts = [c for c in cells if isinstance(c, str) and c.strip()]
    if len(texts) < 2:
        return False
    # 标题行回填后是同一个值重复；表头是不同列名
    return len(set(t.strip() for t in texts)) >= 2


def normalize_xlsx(data: bytes) -> list[dict]:
    wb = load_workbook(io.BytesIO(data), data_only=True)
    out = []
    for ws in wb.worksheets:
        if ws.sheet_state != "visible":
            continue
        # 1) 原值 + 合并单元格回填
        grid = {}
        max_r = ws.max_row or 0
        max_c = ws.max_column or 0
        for row in ws.iter_rows():
            for c in row:
                grid[(c.row, c.column)] = c.value
        for mr in ws.merged_cells.ranges:
            v = grid.get((mr.min_row, mr.min_col))
            for r in range(mr.min_row, mr.max_row + 1):
                for c in range(mr.min_col, mr.max_col + 1):
                    if grid.get((r, c)) in (None, ""):
                        grid[(r, c)] = v
        # 2) 隐藏列
        keep_cols = [
            c for c in range(1, max_c + 1) if not _col_hidden(ws, c)]
        # 3) 表头行：跳过其上的标题行
        header_row = None
        for r in range(1, max_r + 1):
            cells = [grid.get((r, c)) for c in keep_cols]
            if _looks_header(cells):
                header_row = r
                break
        if header_row is None:
            continue  # 空表/纯说明表
        headers = [
            str(grid.get((header_row, c)) or "").strip()
            for c in keep_cols
        ]
        date_cols = {
            i for i, h in enumerate(headers)
            if any(k in h for k in _DATE_HINTS)
        }
        pct_cols = {
            i for i, h in enumerate(headers)
            if any(k in h for k in _PCT_HINTS)
        }
        rows = []
        for r in range(header_row + 1, max_r + 1):
            cells = []
            for i, c in enumerate(keep_cols):
                v = grid.get((r, c))
                # 4) 纯数字日期（Excel 序列值）转 ISO 日期
                if i in date_cols and isinstance(v, (int, float)) \
                        and 20000 < v < 80000:
                    v = from_excel(v)
                if isinstance(v, (datetime.datetime, datetime.date)):
                    v = v.date().isoformat() \
                        if isinstance(v, datetime.datetime) \
                        else v.isoformat()
                # 5) 0~1 小数百分比转百分数
                if i in pct_cols and isinstance(v, (int, float)) \
                        and 0 < v <= 1:
                    v = round(v * 100, 2)
                cells.append(v)
            if any(v not in (None, "") for v in cells):
                rows.append(cells)
        # 6) 完成状态列的"推进中80%"拆成状态 + 形象进度；
        #    该列没有任何带数字的值时不造空列
        for hi, h in enumerate(headers):
            if "完成状态" not in h:
                continue
            m = [
                _STATUS_PCT.match(str(r[hi] or "").strip())
                for r in rows
            ]
            if not any(mm and mm.group(2) for mm in m):
                continue
            headers.append("形象进度(%)")
            for row, mm in zip(rows, m):
                if mm:
                    row[hi] = mm.group(1)
                    row.append(mm.group(2))
                else:
                    row.append(None)
            break
        if rows:
            out.append({
                "sheet": ws.title, "headers": headers, "rows": rows})
    return out
