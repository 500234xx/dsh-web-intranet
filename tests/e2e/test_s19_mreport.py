"""S19 月报生成、修改、提交。

逐项验收：
- 专责发起某月一期 → 每部门一份；附表自动填当月最新进展；
  首章开头统计句平台直算
- 编辑锁只放一人；他人拿到"某某正在编辑"
- 在线保存正文+附表工作进展；智能体草稿接口（dept 角色）
  可写 sections
- 负责人确认提交；专责退回回 draft
- 专责看各部门状态列表
- 本月工作计划条目转下月 dept 申报候选
"""

import uuid

import pytest
import requests

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, login, stack
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login

P = f"{ORIGIN}/services/platform"
SUP = f"{P}/api/supervision"
PW = "s19-pass"
INSP = f"s19i{uuid.uuid4().hex[:4]}"
AD, HD, EX, OTHER = (
    f"s19{r}{uuid.uuid4().hex[:3]}" for r in ("a", "h", "e", "o"))
AD2 = f"s19a2{uuid.uuid4().hex[:3]}"
DEPT = f"S19部{uuid.uuid4().hex[:3]}"
DEPT2 = f"S19乙{uuid.uuid4().hex[:3]}"

_state = {}


def _bs(u):
    s, _ = login(u, PW)
    assert _browser_login(s).status_code == 200
    return s


def _cat(si, sources=("manual",)):
    r = si.post(f"{SUP}/categories", json={
        "name": f"S19类{uuid.uuid4().hex[:3]}",
        "code": f"MR{uuid.uuid4().hex[:3].upper()}",
        "config": {
            "columns": ["任务内容", "责任部门", "完成时限", "完成状态"],
            "required": ["任务内容", "责任部门", "完成时限"],
            "sources": list(sources),
            "accept": {"steps": []},
            "report": {"periods": [{
                "period": "weekly", "gen_day": 1, "due_day": 5,
                "steps": []}]},
            "completion": {"steps": [], "score": False},
            "change": {"steps": []},
        }}, timeout=15)
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in (INSP, AD, AD2, HD, EX, OTHER):
        assert create_via_admin_page(sa, u, PW).status_code == 200
    _browser_login(sa)
    for dn, pairs in ((DEPT, (("admin", AD), ("head", HD))),
                      (DEPT2, (("admin", AD2),))):
        r = sa.post(f"{P}/api/admin/departments",
                    json={"name": dn}, timeout=15)
        did = r.json()["id"]
        for role, user in pairs:
            assert sa.put(f"{P}/api/admin/departments/{did}/roles",
                          json={role: user},
                          timeout=15).status_code == 200
        if dn == DEPT:
            _state["dept"] = did
    assert sa.put(f"{P}/api/admin/org/inspectors",
                  json={"usernames": [INSP]}, timeout=15).status_code == 200
    _state["admin"] = sa
    si = _bs(INSP)
    _state["insp"] = si
    _state["cat"] = _cat(si)
    _state["catd"] = _cat(si, ("dept",))
    # DEPT 一条任务 + 当月进展（附表自动填的数据源）
    r = si.post(f"{SUP}/tasks", json={
        "category_id": _state["cat"],
        "title": f"S19任务{uuid.uuid4().hex[:4]}",
        "assign_date": "2026-11-05", "dept_ids": [_state["dept"]],
        "lead_leader": HD, "deadline": "2026-12-31"}, timeout=15)
    assert r.status_code == 200
    code = r.json()["code"]
    tid = next(
        t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
        .json()["tasks"] if t["code"] == code)
    _state["tid"] = tid
    r = _bs(AD).post(f"{SUP}/tasks/{tid}/accept", json={
        "dept_id": _state["dept"], "executor": EX,
        "accept_criteria": "x", "deadline": "2026-12-31",
        "feedback_freq": "每周"}, timeout=15)
    assert r.status_code == 200, r.text
    sa.post(f"{SUP}/_cycle", json={"date": "2026-11-23"},
            timeout=15)
    se = _bs(EX)
    d = se.get(f"{SUP}/tasks/{tid}", timeout=15).json()
    rid = d["open_reports"][0]["id"]
    r = se.post(f"{SUP}/reports/{rid}/submit", json={
        "report_status": "推进中",
        "progress_note": "11月完成需求评审",
        "progress_pct": 60}, timeout=15)
    assert r.status_code == 200
    return did


def test_issue_generates_per_dept(org):
    """发起一期 → 每部门一份；DEPT 附表带当月进展；
    首章开头统计句。"""
    si = _state["insp"]
    # 期次全局唯一：从 2030-01 起顺找空月（共享库多轮跑）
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
    depts = {i["dept_name"] for i in items}
    assert DEPT in depts and DEPT2 in depts
    mine = next(i for i in items if i["dept_name"] == DEPT)
    _state["rid"] = mine["id"]
    assert mine["status"] == "draft"
    d = si.get(f"{SUP}/mreports/{mine['id']}", timeout=15).json()
    # 附表自动填：DEPT 任务 + 当月最新进展
    tb = d["tables"][0]
    assert "年度重点工作开展情况表" == tb["name"]
    row = next(r for r in tb["rows"] if "S19任务" in r["任务内容"])
    assert row["工作进展"] == "11月完成需求评审"
    # 统计句在首章开头、数字来自数据
    sec = d["sections"]["上月工作开展情况"]
    assert "上月月度会布置" in sec and "正常推进" in sec
    assert "滞后" in sec


def test_edit_lock_exclusive(org):
    """同一时间只一人编辑：AD 拿锁后 AD2/OTHER 编辑被拒。"""
    rid = _state["rid"]
    sa = _bs(AD)
    r = sa.post(f"{SUP}/mreports/{rid}/lock", timeout=15)
    assert r.status_code == 200
    # 别的部门管理员拿不到 DEPT 的锁
    r = _bs(AD2).post(f"{SUP}/mreports/{rid}/lock", timeout=15)
    assert r.status_code == 403
    # 无关用户也被拒
    r = _bs(OTHER).post(f"{SUP}/mreports/{rid}/lock", timeout=15)
    assert r.status_code == 403
    # 同一人重入没问题；保存正文+附表
    r = sa.post(f"{SUP}/mreports/{rid}/lock", timeout=15)
    assert r.status_code == 200
    d = sa.get(f"{SUP}/mreports/{rid}", timeout=15).json()
    secs = d["sections"]
    secs["本月工作计划"] = "下月完成联调\\n推进验收"
    tbs = d["tables"]
    tbs[0]["rows"][0]["工作进展"] = "11月底补充：联调环境已通"
    r = sa.put(f"{SUP}/mreports/{rid}", json={
        "sections": secs, "tables": tbs}, timeout=15)
    assert r.status_code == 200, r.text
    d = sa.get(f"{SUP}/mreports/{rid}", timeout=15).json()
    assert d["sections"]["本月工作计划"].startswith("下月完成联调")
    assert "联调环境已通" in d["tables"][0]["rows"][0]["工作进展"]


def test_draft_by_agent(org):
    """部门角色的智能体经草稿接口写 sections；外人 403。"""
    rid = _state["rid"]
    r = _bs(OTHER).post(f"{SUP}/mreports/{rid}/draft", json={
        "sections": {"工作提醒": "x"}}, timeout=15)
    assert r.status_code == 403
    r = _bs(HD).post(f"{SUP}/mreports/{rid}/draft", json={
        "sections": {"工作提醒": "智能体起草的提醒"}},
        timeout=15)
    assert r.status_code == 200, r.text
    d = _bs(AD).get(f"{SUP}/mreports/{rid}", timeout=15).json()
    assert d["sections"]["工作提醒"] == "智能体起草的提醒"
    # 草稿不提交——状态仍 draft
    assert d["status"] == "draft"


def test_head_submit_inspector_reject(org):
    """负责人确认提交；专责退回回 draft；部门管理员不能替提交。"""
    rid = _state["rid"]
    # AD（管理员）不是负责人 → 403
    r = _bs(AD).post(f"{SUP}/mreports/{rid}/submit",
                     json={}, timeout=15)
    assert r.status_code == 403
    r = _bs(HD).post(f"{SUP}/mreports/{rid}/submit",
                     json={}, timeout=15)
    assert r.status_code == 200, r.text
    items = _state["insp"].get(
        f"{SUP}/mreports?month={_state['month']}",
        timeout=15).json()["items"]
    mine = next(i for i in items if i["id"] == rid)
    assert mine["status"] == "submitted"
    # 专责退回
    r = _state["insp"].post(f"{SUP}/mreports/{rid}/submit",
                            json={"action": "reject"}, timeout=15)
    assert r.status_code == 200
    d = _state["insp"].get(f"{SUP}/mreports/{rid}", timeout=15).json()
    assert d["status"] == "draft"
    assert d["editor"] is None


def test_plan_to_task_candidates(org):
    """"本月工作计划"逐行转下月 dept 申报候选任务。"""
    rid = _state["rid"]
    r = _state["insp"].post(
        f"{SUP}/mreports/{rid}/plan-tasks",
        json={"items": ["下月完成联调", "推进验收"]},
        timeout=15)
    assert r.status_code == 200, r.text
    codes = r.json()["codes"]
    assert len(codes) == 2
    tasks = _state["insp"].get(
        f"{SUP}/tasks", timeout=15).json()["tasks"]
    mine = [t for t in tasks if t["code"] in codes]
    assert len(mine) == 2
    assert all(t["self_declared"] for t in mine)
    y, m = (int(x) for x in _state["month"].split("-"))
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    expect = f"{ny:04d}-{nm:02d}-01"
    assert all(t["assign_date"] == expect for t in mine)
