"""生成 4 份脱敏样例台账（S11 测试夹具）。改样例时跑一遍：
    .venv/bin/python tests/e2e/ledgers/make_samples.py
部门名是测试时动态占位的 {DEPT}/{DEPT2}——用例按 fixture 替换。
"""

from pathlib import Path

from openpyxl import Workbook
from openpyxl.utils import get_column_letter

OUT = Path(__file__).parent


def sample1():
    """标准通病件：标题合并 + 片区层级合并（真实台账的分类
    层级全靠合并单元格表达）+ 隐藏列 + 数字日期 + 小数进度
    + "推进中80%" 状态进度合写。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "台账"
    ws.merge_cells("A1:H1")
    ws["A1"] = "2026年重点督办台账"
    ws.append(["片区", "楼栋", "序号", "任务内容", "责任部门",
               "完成时限", "完成状态", "内部备注"])
    ws.append(["北区", "1栋", 1, "完成方案编制", "{DEPT}",
               46357, "推进中50%", "x"])
    ws.append(["北区", "2栋", 2, "完成试点建设", "{DEPT2}",
               46388, "推进中", "y"])
    ws.append(["南区", "1栋", 3, "完成系统联调", "{DEPT}",
               46400, "已完成100%", "z"])
    ws.merge_cells("A3:A4")
    ws.column_dimensions[get_column_letter(8)].hidden = True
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
    """真实"1388/235"形态：同一文件两张可见 sheet 各一张
    台账；外加一张隐藏 sheet 必须被跳过。"""
    wb = Workbook()
    ws1 = wb.active
    ws1.title = "1388台账"
    ws1.append(["序号", "任务", "部门", "时限"])
    ws1.append([1, "任务甲", "{DEPT}", "2026-11-20"])
    ws1.append([2, "任务乙", "{DEPT2}", "2026-11-25"])
    ws2 = wb.create_sheet("235台账")
    ws2.append(["序号", "任务", "部门", "时限"])
    ws2.append([9, "任务丙", "{DEPT}", "2026-12-01"])
    ws3 = wb.create_sheet("废弃")
    ws3.append(["序号", "任务", "部门", "时限"])
    ws3.append([1, "不该出现", "某部门", "2025-01-01"])
    ws3.sheet_state = "hidden"
    wb.save(OUT / "sample3_双可见表.xlsx")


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
    print("wrote 4 samples")
