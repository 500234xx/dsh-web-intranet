"""生成脱敏样例纪要（S12 测试夹具）。改样例跑一遍：
    .venv/bin/python tests/e2e/ledgers/make_minutes.py
"""

from pathlib import Path

from docx import Document

OUT = Path(__file__).parent


def minutes():
    d = Document()
    d.add_heading("2026年第X次办公会议纪要", 0)
    d.add_paragraph("时间：2026年11月18日　地点：办公楼会议室")
    d.add_paragraph(
        "议定事项：一、由办公室牵头完成信息化建设方案编制，"
        "2026年11月30日前报主要负责人审定。")
    d.add_paragraph(
        "二、由人事部负责完善年度考核办法，2026年12月15日前"
        "印发执行，办公室配合。")
    d.add_paragraph(
        "三、各部门按周报送重点工作进展，当月最后一周一并报"
        "月度总结。")
    d.save(OUT / "sample_minutes_纪要.docx")


if __name__ == "__main__":
    minutes()
    print("wrote sample minutes to", OUT)
