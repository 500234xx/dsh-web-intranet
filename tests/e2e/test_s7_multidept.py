"""S7 一条任务多个责任部门。

逐项验收：
- 建任务可多选责任部门 / 一键"各部门" / 配合部门
- 每部门一条进展线：各自落实、各自填报、各自部门链审批
- 一个部门被退回不影响其他线；全员"已完成"才开销项
- 部门管理员/负责人只能操作本部门线，其他线只读
- 配合部门可查看并补充本部门进展（不走审批）
- 单部门任务行为不变（S1–S6 回归覆盖）
"""

import uuid

import pytest
import requests

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, login, stack
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login

P = f"{ORIGIN}/services/supervision"
SUP = f"{P}/api/supervision"
PW = "s7-pass"
INSP = f"s7i{uuid.uuid4().hex[:4]}"
A1, H1, L1 = (f"s7a1{uuid.uuid4().hex[:3]}", f"s7h1{uuid.uuid4().hex[:3]}",
              f"s7l1{uuid.uuid4().hex[:3]}")
A2, H2, L2 = (f"s7a2{uuid.uuid4().hex[:3]}", f"s7h2{uuid.uuid4().hex[:3]}",
              f"s7l2{uuid.uuid4().hex[:3]}")
A3, H3 = f"s7a3{uuid.uuid4().hex[:3]}", f"s7h3{uuid.uuid4().hex[:3]}"
E1, E2 = f"s7e1{uuid.uuid4().hex[:3]}", f"s7e2{uuid.uuid4().hex[:3]}"
OUT = f"s7o{uuid.uuid4().hex[:3]}"
DEPT1 = f"S7一部{uuid.uuid4().hex[:3]}"
DEPT2 = f"S7二部{uuid.uuid4().hex[:3]}"
DEPT3 = f"S7配合{uuid.uuid4().hex[:3]}"
CAT = f"S7类{uuid.uuid4().hex[:3]}"
CODE = f"M{uuid.uuid4().hex[:3].upper()}"
MON = "2026-11-23"

_state = {}


def _bs(u):
    s, _ = login(u, PW)
    assert _browser_login(s).status_code == 200
    return s


def _detail(s, tid):
    r = s.get(f"{SUP}/tasks/{tid}", timeout=15)
    assert r.status_code == 200
    return r.json()


def _line(detail, dept_id, kind="resp"):
    return next(l for l in detail["dept_lines"]
                if l["dept_id"] == dept_id and l["kind"] == kind)


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    users = [INSP, A1, H1, L1, A2, H2, L2, A3, H3, E1, E2, OUT]
    for u in users:
        r = create_via_admin_page(sa, u, PW)
        assert r.status_code == 200, f"建号 {u}: {r.status_code}"
    _browser_login(sa)
    _state["admin"] = sa
    ids = {}
    for name in (DEPT1, DEPT2, DEPT3):
        r = sa.post(f"{P}/api/admin/departments",
                    json={"name": name}, timeout=15)
        assert r.status_code == 201
        ids[name] = r.json()["id"]
    for did, role_map in (
        (ids[DEPT1], {"admin": A1, "head": H1, "leader": L1}),
        (ids[DEPT2], {"admin": A2, "head": H2, "leader": L2}),
        (ids[DEPT3], {"admin": A3, "head": H3}),
    ):
        for role, user in role_map.items():
            assert sa.put(f"{P}/api/admin/departments/{did}/roles",
                          json={role: user},
                          timeout=15).status_code == 200
    assert sa.put(f"{P}/api/admin/org/inspectors",
                  json={"usernames": [INSP]},
                  timeout=15).status_code == 200
    si = _bs(INSP)
    _state["insp"] = si
    # 类别：落实/填报各走 部门负责人→牵头领导 两步
    r = si.post(f"{SUP}/categories", json={
        "name": CAT, "code": CODE,
        "config": {
            "columns": ["交办时间", "任务内容", "责任部门",
                        "完成时限", "完成状态"],
            "required": ["任务内容", "责任部门", "完成时限",
                         "交办时间"],
            "sources": ["manual"],
            "accept": {"steps": [
                {"role": "dept_head", "kind": "approve"},
                {"role": "lead_leader", "kind": "approve"}]},
            "report": {"periods": [{
                "period": "weekly", "gen_day": 1, "due_day": 5,
                "steps": [
                    {"role": "dept_head", "kind": "approve"},
                    {"role": "lead_leader", "kind": "approve"}]}]},
            "completion": {"steps": [], "score": False},
            "change": {"steps": []},
        }}, timeout=15)
    assert r.status_code == 201, f"{r.status_code} {r.text}"
    _state["cat_id"] = r.json()["id"]
    return ids


def test_create_multi_dept(org):
    """两责任部门 + 一配合部门建单，部门线就位。"""
    si = _state["insp"]
    r = si.post(f"{SUP}/tasks", json={
        "category_id": _state["cat_id"],
        "title": "S7 多部门任务", "assign_date": "2026-11-18",
        "dept_ids": [org[DEPT1], org[DEPT2]],
        "assist_dept_ids": [org[DEPT3]],
        "deadline": "2026-12-31",
    }, timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    code = r.json()["code"]
    tid = next(t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
               .json()["tasks"] if t["code"] == code)
    _state["tid"] = tid
    d = _detail(si, tid)
    l1 = _line(d, org[DEPT1])
    l2 = _line(d, org[DEPT2])
    l3 = _line(d, org[DEPT3], "assist")
    assert l1["dept_admin"] == A1 and l2["dept_admin"] == A2
    assert l1["lead_leader"] == L1 and l2["lead_leader"] == L2
    assert l1["status"] == l2["status"] == "fill"
    assert d["stage"] == "accept_fill"


def test_visibility_and_acl(org):
    """各部门相关人员可见可写本线；配合部门可见；局外不可见。"""
    tid = _state["tid"]
    sa1, sa2, sa3, so = _bs(A1), _bs(A2), _bs(A3), _bs(OUT)
    assert _detail(sa1, tid)["id"] == tid
    assert _detail(sa3, tid)["id"] == tid  # 配合部门可见
    assert so.get(f"{SUP}/tasks/{tid}", timeout=15).status_code == 404
    # A1 不能落实 A2 的线，也不能给 A3 的配合线补进展
    r = sa1.post(f"{SUP}/tasks/{tid}/accept", json={
        "dept_id": org[DEPT2], "executor": E1,
        "accept_criteria": "x", "deadline": "2026-12-31",
        "feedback_freq": "每周五"}, timeout=15)
    assert r.status_code == 403
    assert sa1.post(f"{SUP}/tasks/{tid}/notes",
                    json={"note": "x"}, timeout=15).status_code == 403


def test_independent_accept(org):
    """两部门各自落实：一线审批中另一线仍待落实，互不影响。"""
    tid = _state["tid"]
    sa1, sa2 = _bs(A1), _bs(A2)
    r = sa1.post(f"{SUP}/tasks/{tid}/accept", json={
        "dept_id": org[DEPT1], "executor": E1,
        "accept_criteria": "标准1", "deadline": "2026-12-31",
        "feedback_freq": "每周五"}, timeout=15)
    assert r.status_code == 200, r.text
    d = _detail(_state["insp"], tid)
    assert _line(d, org[DEPT1])["status"] == "flow"
    assert _line(d, org[DEPT2])["status"] == "fill"
    # D1 线步骤属于 D1（dept_head→H1, lead_leader→L1）
    s1 = [s for s in d["steps"]
          if s["stage"] == "accept" and s["dept_id"] == org[DEPT1]]
    assert [s["approver"] for s in s1 if s["kind"] == "approve"] \
        == [H1, L1]
    # D2 落实走 D2 的链
    r = sa2.post(f"{SUP}/tasks/{tid}/accept", json={
        "dept_id": org[DEPT2], "executor": E2,
        "accept_criteria": "标准2", "deadline": "2026-12-31",
        "feedback_freq": "每周五"}, timeout=15)
    assert r.status_code == 200
    d = _detail(_state["insp"], tid)
    s2 = [s for s in d["steps"]
          if s["stage"] == "accept" and s["dept_id"] == org[DEPT2]]
    assert [s["approver"] for s in s2 if s["kind"] == "approve"] \
        == [H2, L2]


def test_reject_only_own_line(org):
    """D1 落实被退回：只有 D1 线回到待落实，D2 线不动。"""
    tid = _state["tid"]
    si = _state["insp"]
    d = _detail(si, tid)
    s1 = next(s for s in d["steps"]
              if s["stage"] == "accept" and s["dept_id"] == org[DEPT1]
              and s["status"] == "active")
    sh1 = _bs(H1)
    r = sh1.post(f"{SUP}/steps/{s1['id']}",
                 json={"action": "reject", "comment": "重写"},
                 timeout=15)
    assert r.status_code == 200
    d = _detail(si, tid)
    assert _line(d, org[DEPT1])["status"] == "fill"
    assert _line(d, org[DEPT2])["status"] == "flow"
    # D1 重新落实并过链 → 该线 active；D2 批完 → 任务 active
    sa1 = _bs(A1)
    sa1.post(f"{SUP}/tasks/{tid}/accept", json={
        "dept_id": org[DEPT1], "executor": E1,
        "accept_criteria": "标准1v2", "deadline": "2026-12-31",
        "feedback_freq": "每周五"}, timeout=15)
    # 两线各自走各自的链
    for dept, chain in ((org[DEPT1], (H1, L1)),
                        (org[DEPT2], (H2, L2))):
        for u in chain:
            d = _detail(si, tid)
            st = next(
                s for s in d["steps"]
                if s["stage"] == "accept" and s["dept_id"] == dept
                and s["status"] == "active")
            r = _bs(u).post(f"{SUP}/steps/{st['id']}",
                            json={"action": "approve"}, timeout=15)
            assert r.status_code == 200, f"{dept}/{u}: {r.text}"
    d = _detail(si, tid)
    assert _line(d, org[DEPT1])["status"] == "active"
    assert _line(d, org[DEPT2])["status"] == "active"
    assert d["stage"] == "active"


def test_reports_per_dept_and_completion_gate(org):
    """每部门线各出一期填报；全部"已完成"才开销项。"""
    tid = _state["tid"]
    si, sa = _state["insp"], _state["admin"]
    r = sa.post(f"{SUP}/_cycle", json={"date": MON}, timeout=15)
    assert r.status_code == 200
    reps = [x for x in si.get(f"{SUP}/reports?task_id={tid}",
                              timeout=15).json()["reports"]
            if x["period_start"] == MON]
    assert {x["dept_id"] for x in reps} == {org[DEPT1], org[DEPT2]}
    rep1 = next(x for x in reps if x["dept_id"] == org[DEPT1])
    rep2 = next(x for x in reps if x["dept_id"] == org[DEPT2])
    # 各自线的执行人填：E1 只能填 rep1
    se1, se2 = _bs(E1), _bs(E2)
    assert se1.post(f"{SUP}/reports/{rep2['id']}/submit",
                    json={"report_status": "推进中"},
                    timeout=15).status_code == 403
    r = se1.post(f"{SUP}/reports/{rep1['id']}/submit",
                 json={"report_status": "已完成",
                       "progress_note": "一部完成"},
                 timeout=15)
    assert r.status_code == 200, r.text
    # D1 链：H1→L1 批完 → 该线 done；D2 未报 → 无销项步骤
    for u in (H1, L1):
        d = _detail(si, tid)
        st = next(s for s in d["steps"]
                  if s["report_id"] == rep1["id"]
                  and s["status"] == "active")
        r = _bs(u).post(f"{SUP}/steps/{st['id']}",
                        json={"action": "approve"}, timeout=15)
        assert r.status_code == 200, f"{u}: {r.text}"
    d = _detail(si, tid)
    assert _line(d, org[DEPT1])["status"] == "done"
    assert _line(d, org[DEPT2])["status"] == "active"
    assert not any(s["stage"] == "completion" for s in d["steps"])
    assert d["stage"] == "active"
    # D2 报"已完成"并过链 → 全部完成 → 销项步骤出现
    r = se2.post(f"{SUP}/reports/{rep2['id']}/submit",
                 json={"report_status": "已完成",
                       "progress_note": "二部完成"},
                 timeout=15)
    assert r.status_code == 200, r.text
    for u in (H2, L2):
        d = _detail(si, tid)
        st = next(s for s in d["steps"]
                  if s["report_id"] == rep2["id"]
                  and s["status"] == "active")
        r = _bs(u).post(f"{SUP}/steps/{st['id']}",
                        json={"action": "approve"}, timeout=15)
        assert r.status_code == 200, f"{u}: {r.text}"
    d = _detail(si, tid)
    assert _line(d, org[DEPT2])["status"] == "done"
    # completion 无审批配置 → 直接归档
    assert d["stage"] == "archived"


def test_assist_note(org):
    """配合部门管理员可补本部门进展，记录挂在本部门线上。"""
    tid = _state["tid"]
    sa3 = _bs(A3)
    r = sa3.post(f"{SUP}/tasks/{tid}/notes",
                 json={"note": "配合部已提供材料"}, timeout=15)
    assert r.status_code == 200, r.text
    d = _detail(_state["insp"], tid)
    notes = _line(d, org[DEPT3], "assist")["notes"]
    assert any("配合部已提供材料" in n["note"] for n in notes)


def test_all_depts_shortcut(org):
    """all_depts：责任线铺开全部启用部门。"""
    si = _state["insp"]
    r = si.post(f"{SUP}/tasks", json={
        "category_id": _state["cat_id"],
        "title": "S7 各部门任务", "assign_date": "2026-11-18",
        "all_depts": True, "deadline": "2026-12-31",
    }, timeout=15)
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    tid = next(t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
               .json()["tasks"] if t["code"] == code)
    d = _detail(si, tid)
    resp = [l for l in d["dept_lines"] if l["kind"] == "resp"]
    org_map = si.get(f"{P}/api/org", timeout=15).json()
    enabled = {x["id"] for x in org_map["departments"] if x["enabled"]}
    assert {l["dept_id"] for l in resp} == enabled
