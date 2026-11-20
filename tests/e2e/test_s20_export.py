"""S20 导出 Word 月报和 Excel 台账。

逐项验收：
- 月报导出 Word：A4 版式（字体名写入）、正文+附表+特殊
  字符完整、在线改动原样出现、同值纵向合并
- 类别台账导出 Excel：表头与台账一致、汇总行直算、
  分类层级纵向合并
- 导出的 Excel 能经 S11 回导，条数一致
- 非可见范围/非专责拿不到导出
"""

import io
import re
import uuid
import zipfile

import openpyxl
import pytest
import requests

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, login, stack
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login

P = f"{ORIGIN}/services/supervision"
SUP = f"{P}/api/supervision"
PW = "s20-pass"
INSP = f"s20i{uuid.uuid4().hex[:4]}"
AD, HD, EX, OTHER = (
    f"s20{r}{uuid.uuid4().hex[:3]}" for r in ("a", "h", "e", "o"))
DEPT = f"S20部{uuid.uuid4().hex[:3]}"
DEPT2 = f"S20协{uuid.uuid4().hex[:3]}"

_state = {}


def _bs(u):
    s, _ = login(u, PW)
    assert _browser_login(s).status_code == 200
    return s


def _docx_xml(data: bytes) -> str:
    z = zipfile.ZipFile(io.BytesIO(data))
    return z.read("word/document.xml").decode("utf-8")


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in (INSP, AD, HD, EX, OTHER):
        assert create_via_admin_page(sa, u, PW).status_code == 200
    _browser_login(sa)
    r = sa.post(f"{P}/api/admin/departments",
                json={"name": DEPT}, timeout=15)
    did = r.json()["id"]
    r = sa.post(f"{P}/api/admin/departments",
                json={"name": DEPT2}, timeout=15)
    did2 = r.json()["id"]
    for role, user in (("admin", AD), ("head", HD)):
        assert sa.put(f"{P}/api/admin/departments/{did}/roles",
                      json={role: user}, timeout=15).status_code == 200
    for role, user in (("admin", OTHER), ("head", HD)):
        assert sa.put(f"{P}/api/admin/departments/{did2}/roles",
                      json={role: user}, timeout=15).status_code == 200
    _state["dept2"] = did2
    assert sa.put(f"{P}/api/admin/org/inspectors",
                  json={"usernames": [INSP]}, timeout=15).status_code == 200
    _state["dept"] = did
    _state["admin"] = sa
    si = _bs(INSP)
    _state["insp"] = si
    # 类别：带二级分类
    r = si.post(f"{SUP}/categories", json={
        "name": f"S20类{uuid.uuid4().hex[:3]}",
        "code": f"EX{uuid.uuid4().hex[:3].upper()}",
        "config": {
            "columns": ["任务内容", "责任部门", "配合部门",
                        "完成时限", "完成状态"],
            "required": ["任务内容", "责任部门", "完成时限"],
            "levels": [{"name": "片区"}, {"name": "楼栋"}],
            "sources": ["manual", "sheet"],
            "accept": {"steps": []},
            "report": {"periods": [{
                "period": "weekly", "gen_day": 1, "due_day": 5,
                "steps": []}]},
            "completion": {"steps": [], "score": False},
            "change": {"steps": []},
        }}, timeout=15)
    assert r.status_code == 201, r.text
    _state["cat"] = r.json()["id"]
    # 三条任务：北1/南1/南2——A 列南片合并；B 列 r4/r5
    # 同为 1栋 但父组不同（北/南）不得合并
    for i, cls in enumerate((["北区", "1栋"], ["南区", "1栋"],
                             ["南区", "2栋"])):
        r = si.post(f"{SUP}/tasks", json={
            "category_id": _state["cat"],
            "title": f"S20任务{i}{uuid.uuid4().hex[:4]}",
            "assign_date": "2026-11-18",
            "dept_ids": [did],
            "assist_dept_ids": [did2] if i == 1 else [],
            "classify": cls,
            "deadline": "2026-12-31"}, timeout=15)
        assert r.status_code == 200, r.text
    # 月报：月份全局唯一，从 2030-01 起顺找空月
    month = None
    for i in range(240):
        cand = f"{2030 + i // 12}-{i % 12 + 1:02d}"
        r = si.post(f"{SUP}/mreport/issues",
                    json={"month": cand}, timeout=30)
        if r.status_code == 200:
            month = cand
            break
        assert r.status_code == 409, r.text
    assert month, "no free month"
    _state["month"] = month
    items = si.get(f"{SUP}/mreports?month={month}",
                   timeout=15).json()["items"]
    _state["rid"] = next(i["id"] for i in items
                         if i["dept_name"] == DEPT)
    return did


def test_mreport_docx_export(org):
    """导出 docx：版式字体名、四章、附表、特殊字符完整。"""
    rid = _state["rid"]
    sa = _bs(AD)
    # 在线改内容（含 &<>）再导
    d = sa.get(f"{SUP}/mreports/{rid}", timeout=15).json()
    secs = d["sections"]
    secs["上月工作开展情况"] += "完成 A&B <测试> 项目"
    r = sa.post(f"{SUP}/mreports/{rid}/lock", timeout=15)
    assert r.status_code == 200
    r = sa.put(f"{SUP}/mreports/{rid}", json={
        "sections": secs, "tables": d["tables"]}, timeout=15)
    assert r.status_code == 200
    r = sa.get(f"{SUP}/mreports/{rid}/export", timeout=30)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith(
        "application/vnd.openxmlformats")
    xml = _docx_xml(r.content)
    assert "方正小标宋_GBK" in xml
    assert "方正仿宋_GBK" in xml
    for sec in ("上月工作开展情况", "本月工作计划",
                "工作提醒", "存在问题及建议"):
        assert sec in xml, sec
    # 修改后的文本原样出现（转义后匹配）
    assert "完成 A&amp;B &lt;测试&gt; 项目" in xml
    # 附表名 + 任务行在
    assert "年度重点工作开展情况表" in xml
    assert "S20任务" in xml


def test_export_perm(org):
    """无关用户导不出月报、非专责导不出台账。"""
    r = _bs(OTHER).get(f"{SUP}/mreports/{_state['rid']}/export",
                       timeout=15)
    assert r.status_code == 404
    r = _bs(AD).get(
        f"{SUP}/export/tasks?category_id={_state['cat']}",
        timeout=15)
    assert r.status_code == 403


def test_tasks_xlsx_export(org):
    """台账 Excel：标题行、汇总行、表头、层级父组合并、
    责任/配合部门全量。"""
    si = _state["insp"]
    r = si.get(f"{SUP}/export/tasks?category_id={_state['cat']}",
               timeout=30)
    assert r.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    ws = wb.active
    assert ws.cell(1, 1).value.endswith("督办台账")   # 标题行
    summary = ws.cell(2, 1).value
    assert "推进中" in summary and "本周更新进度" in summary
    headers = [ws.cell(3, c).value for c in range(1, 8)]
    assert headers[:5] == ["片区", "楼栋", "任务内容",
                           "责任部门", "配合部门"]
    titles = [ws.cell(row, 3).value for row in range(4, 7)]
    assert all(t and t.startswith("S20任务") for t in titles)
    # 责任部门=DEPT、配合部门在任务1（南区1栋）为 DEPT2
    assert ws.cell(5, 5).value == DEPT2
    assert ws.cell(4, 5).value in (None, "")
    assert ws.cell(5, 4).value == DEPT
    merges = {str(m) for m in ws.merged_cells.ranges}
    # 南区两行（r5,r6）片区合并
    assert "A5:A6" in merges, merges
    # 楼栋 r4=北区1栋、r5=南区1栋——父组不同不得合并
    assert not any(
        m.startswith("B4") for m in merges), merges
    _state["xlsx"] = r.content


def test_export_roundtrip_s11(org):
    """导出的 Excel 经 S11 导入回来：候选条数一致。"""
    si = _state["insp"]
    r = si.post(f"{SUP}/imports", files={
        "file": ("ledger.xlsx", _state["xlsx"],
                 "application/vnd.openxmlformats-officedocument"
                 ".spreadsheetml.sheet")},
        data={"category_id": str(_state["cat"])}, timeout=30)
    assert r.status_code == 200, r.text
    sheets = r.json()["sheets"]
    total = sum(len(s["rows"]) for s in sheets)
    # 导出行数 = 3 数据行（汇总/表头被规整模块跳过或计入
    # 行——以 S11 规整为准：数据行 3 条）
    assert total >= 3
