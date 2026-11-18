"""生成 4 份脱敏样例台账（S11 测试夹具）。改样例时跑一遍：
    .venv/bin/python tests/e2e/ledgers/make_samples.py
部门名是测试时动态占位的 {DEPT}/{DEPT2}——用例按 fixture 替换。
"""

from pathlib import Path

from openpyxl import Workbook
from openpyxl.utils import get_column_letter

OUT = Path(__file__).parent


def sample1():
    """标准通病件：标题合并 + 部门列合并 + 隐藏列 + 数字日期 +
    小数进度。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "台账"
    ws.merge_cells("A1:F1")
    ws["A1"] = "2026年重点督办台账"
    ws.append(["序号", "任务内容", "责任部门", "完成时限",
               "进度%", "内部备注"])
    ws.append([1, "完成方案编制", "{DEPT}", 46357, 0.5, "x"])
    ws.append([2, "完成试点建设", "{DEPT}", 46388, 0.25, "y"])
    ws.merge_cells("C3:C4")
    ws.column_dimensions[get_column_letter(6)].hidden = True
    wb.save(OUT / "sample1_标准台账.xlsx")


def sample2():
    """两行表头（大类+小类）：第一行表头不足两个不同文本，
    真正表头在第二行。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "月度"
    ws.append(["", "", "", "", ""])
    ws.append(["编号", "工作事项", "责任单位", "完成期限", "进展情况"])
    ws.append([1, "建设指挥中心", "{DEPT}", "2026-11-30", "推进中"])
    ws.append([2, "完善考核办法", "{DEPT2}", "2026-12-15", "推进中"])
    wb.save(OUT / "sample2_空首行.xlsx")


def sample3():
    """多 sheet：隐藏 sheet 整表跳过；可见 sheet 正常出。"""
    wb = Workbook()
    ws1 = wb.active
    ws1.title = "在办"
    ws1.append(["序号", "任务", "部门", "时限"])
    ws1.append([1, "任务甲", "{DEPT}", "2026-11-20"])
    ws2 = wb.create_sheet("归档")
    ws2.append(["序号", "任务", "部门", "时限"])
    ws2.append([9, "旧任务", "某部门", "2025-01-01"])
    ws2.sheet_state = "hidden"
    wb.save(OUT / "sample3_多表含隐藏.xlsx")


def sample4():
    """空行夹杂 + 百分比已写成文本/整数混合。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "清单"
    ws.append(["序号", "任务内容", "责任部门", "完成时限", "进度%"])
    ws.append([1, "任务A", "{DEPT}", "2026-11-28", 80])
    ws.append([None, None, None, None, None])  # 空行
    ws.append([2, "任务B", "{DEPT2}", "2026-12-05", "60%"])
    wb.save(OUT / "sample4_空行混合进度.xlsx")


if __name__ == "__main__":
    sample1()
    sample2()
    sample3()
    sample4()
    print("wrote 4 samples to", OUT)
