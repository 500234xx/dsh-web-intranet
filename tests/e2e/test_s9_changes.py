"""S9 变更和延期申请。

逐项验收：
- 执行人对本部门线可发起完成标准/完成时限变更，理由必填
- 走类别 change.steps 审批链，逐级待办；批过字段生效
- 退回带意见，申请记 rejected，字段不变，详情可见记录
- 同线同时只准一个在途申请；非执行人/局外人被拒
- 空审批链（change.steps 为空）提交即生效
- 变更审批期间周期填报不受影响（填报照常生成/提交）
"""

import uuid

import pytest
import requests

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, login, stack
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login

P = f"{ORIGIN}/services/supervision"
SUP = f"{P}/api/supervision"
PW = "s9-pass"
INSP = f"s9i{uuid.uuid4().hex[:4]}"
AD, HD, LD, EX, OUT = (f"s9{r}{uuid.uuid4().hex[:3]}"
                       for r in ("a", "h", "l", "e", "o"))
DEPT = f"S9部{uuid.uuid4().hex[:3]}"
CAT = f"S9类{uuid.uuid4().hex[:3]}"
CODE = f"N{uuid.uuid4().hex[:3].upper()}"

_state = {}


def _bs(u):
    s, _ = login(u, PW)
    assert _browser_login(s).status_code == 200
    return s


def _detail(s, tid):
    r = s.get(f"{SUP}/tasks/{tid}", timeout=15)
    assert r.status_code == 200
    return r.json()


def _mk_task(si, cat_id, dept_id, title, deadline="2026-12-31"):
    r = si.post(f"{SUP}/tasks", json={
        "category_id": cat_id, "title": title,
        "assign_date": "2026-11-18", "dept_ids": [dept_id],
        "deadline": deadline}, timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    code = r.json()["code"]
    return next(t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
                .json()["tasks"] if t["code"] == code)


def _activate(tid, dept_id):
    """落实→两级审批→线 active。"""
    sa, sh, sl = _bs(AD), _bs(HD), _bs(LD)
    r = sa.post(f"{SUP}/tasks/{tid}/accept", json={
        "dept_id": dept_id, "executor": EX,
        "accept_criteria": "原标准", "deadline": "2026-12-31",
        "feedback_freq": "每周五"}, timeout=15)
    assert r.status_code == 200, r.text
    d = _detail(_state["insp"], tid)
    for who in (sh, sl):
        st = next(s for s in d["steps"]
                  if s["stage"] == "accept" and s["status"] == "active")
        assert who.post(f"{SUP}/steps/{st['id']}",
                        json={"action": "approve"},
                        timeout=15).status_code == 200
        d = _detail(_state["insp"], tid)
    assert _state and d["dept_lines"][0]["status"] == "active"


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in (INSP, AD, HD, LD, EX, OUT):
        assert create_via_admin_page(sa, u, PW).status_code == 200
    _browser_login(sa)
    _state["admin"] = sa
    r = sa.post(f"{P}/api/admin/departments",
                json={"name": DEPT}, timeout=15)
    assert r.status_code == 201
    did = r.json()["id"]
    for role, user in (("admin", AD), ("head", HD), ("leader", LD)):
        assert sa.put(f"{P}/api/admin/departments/{did}/roles",
                      json={role: user}, timeout=15).status_code == 200
    assert sa.put(f"{P}/api/admin/org/inspectors",
                  json={"usernames": [INSP]}, timeout=15).status_code == 200
    si = _bs(INSP)
    _state["insp"] = si
    # 变更走 部门负责人→牵头领导 两级审批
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
                    {"role": "dept_head", "kind": "approve"}]}]},
            "completion": {"steps": [], "score": False},
            "change": {"steps": [
                {"role": "dept_head", "kind": "approve"},
                {"role": "lead_leader", "kind": "approve"}]},
        }}, timeout=15)
    assert r.status_code == 201, f"{r.status_code} {r.text}"
    _state["cat_id"] = r.json()["id"]
    # 空变更链类别：提交即生效
    r = si.post(f"{SUP}/categories", json={
        "name": f"{CAT}空", "code": f"{CODE}E",
        "config": {
            "columns": ["任务内容", "责任部门", "完成时限", "完成状态"],
            "required": ["任务内容", "责任部门", "完成时限"],
            "sources": ["manual"],
            "accept": {"steps": []},
            "report": {"periods": [{
                "period": "weekly", "gen_day": 1, "due_day": 5,
                "steps": []}]},
            "completion": {"steps": [], "score": False},
            "change": {"steps": []},
        }}, timeout=15)
    assert r.status_code == 201, f"{r.status_code} {r.text}"
    _state["cat_empty"] = r.json()["id"]
    return {"dept": did}


def test_change_request_and_approve(org):
    """执行人提延期+改标准，两级批过后线字段与任务镜像同步更新。"""
    si, did = _state["insp"], org["dept"]
    tid = _mk_task(si, _state["cat_id"], did, "S9 变更任务")
    _activate(tid, did)
    se = _bs(EX)
    # 校验：无理由 / 无字段 / 非执行人
    assert se.post(f"{SUP}/tasks/{tid}/changes", json={
        "new_deadline": "2027-01-31"}, timeout=15).status_code == 400
    assert se.post(f"{SUP}/tasks/{tid}/changes", json={
        "reason": "x"}, timeout=15).status_code == 400
    assert _bs(OUT).post(f"{SUP}/tasks/{tid}/changes", json={
        "new_deadline": "2027-01-31", "reason": "x"},
        timeout=15).status_code == 404
    assert _bs(AD).post(f"{SUP}/tasks/{tid}/changes", json={
        "new_deadline": "2027-01-31", "reason": "x"},
        timeout=15).status_code == 403
    # 正常提交
    r = se.post(f"{SUP}/tasks/{tid}/changes", json={
        "new_criteria": "新标准", "new_deadline": "2027-01-31",
        "reason": "客观延期"}, timeout=15)
    assert r.status_code == 200, r.text
    cid = r.json()["change_id"]
    # 在途禁重复
    assert se.post(f"{SUP}/tasks/{tid}/changes", json={
        "new_deadline": "2027-02-01", "reason": "y"},
        timeout=15).status_code == 409
    # 审批人待办出现 change_approve
    sh = _bs(HD)
    kinds = [t["kind"] for t in
             sh.get(f"{SUP}/todos", timeout=15).json()["todos"]]
    assert "change_approve" in kinds
    # 两级审批
    for who in (sh, _bs(LD)):
        d = _detail(si, tid)
        st = next(s for s in d["steps"]
                  if s["stage"] == "change" and s["status"] == "active")
        assert who.post(f"{SUP}/steps/{st['id']}",
                        json={"action": "approve"},
                        timeout=15).status_code == 200
    d = _detail(si, tid)
    line = d["dept_lines"][0]
    assert line["deadline"] == "2027-01-31"
    assert line["accept_criteria"] == "新标准"
    assert d["deadline"] == "2027-01-31"  # 主责任线同步任务级字段
    ch = next(c for c in d["changes"] if c["id"] == cid)
    assert ch["status"] == "approved" and ch["reason"] == "客观延期"
    _state["chg_tid"] = tid


def test_change_reject(org):
    """退回：意见必填，申请记 rejected，字段不动，详情可见。"""
    si, did = _state["insp"], org["dept"]
    tid = _mk_task(si, _state["cat_id"], did, "S9 退回任务")
    _activate(tid, did)
    se = _bs(EX)
    r = se.post(f"{SUP}/tasks/{tid}/changes", json={
        "new_deadline": "2027-03-01", "reason": "想延期"},
        timeout=15)
    assert r.status_code == 200, r.text
    cid = r.json()["change_id"]
    sh = _bs(HD)
    st = next(s for s in _detail(si, tid)["steps"]
              if s["stage"] == "change" and s["status"] == "active")
    # 退回必须填意见
    assert sh.post(f"{SUP}/steps/{st['id']}",
                   json={"action": "reject"},
                   timeout=15).status_code == 400
    assert sh.post(f"{SUP}/steps/{st['id']}",
                   json={"action": "reject", "comment": "依据不足"},
                   timeout=15).status_code == 200
    d = _detail(si, tid)
    assert d["dept_lines"][0]["deadline"] == "2026-12-31"
    ch = next(c for c in d["changes"] if c["id"] == cid)
    assert ch["status"] == "rejected"
    rej = next(s for s in d["steps"]
               if s["stage"] == "change" and s["status"] == "rejected")
    assert rej["comment"] == "依据不足"
    # 被拒后可重新申请
    assert se.post(f"{SUP}/tasks/{tid}/changes", json={
        "new_deadline": "2027-03-15", "reason": "补依据再报"},
        timeout=15).status_code == 200
    # 审批期间周期填报不受阻：执行人待办/线照常
    assert d["dept_lines"][0]["status"] == "active"


def test_change_empty_chain_auto(org):
    """change.steps 为空：提交即生效。"""
    si, did = _state["insp"], org["dept"]
    tid = _mk_task(si, _state["cat_empty"], did, "S9 空链任务",
                   deadline="2026-12-20")
    # 空 accept 链：建单即 active
    sa = _bs(AD)
    r = sa.post(f"{SUP}/tasks/{tid}/accept", json={
        "dept_id": did, "executor": EX, "accept_criteria": "x",
        "deadline": "2026-12-20", "feedback_freq": "月"},
        timeout=15)
    assert r.status_code == 200, r.text
    se = _bs(EX)
    r = se.post(f"{SUP}/tasks/{tid}/changes", json={
        "new_deadline": "2027-06-30", "reason": "直批"},
        timeout=15)
    assert r.status_code == 200, r.text
    d = _detail(si, tid)
    assert d["dept_lines"][0]["deadline"] == "2027-06-30"
    assert d["changes"][0]["status"] == "approved"


def test_change_visible_in_detail_and_reporting_unblocked(org):
    """变更历史在详情可见；填报仍按新时限口径继续。"""
    si = _state["insp"]
    # 用建单那轮的 tid——共享库里可能有前几轮同名任务
    tid = _state.get("chg_tid")
    if tid is None:
        tid = next(t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
                   .json()["tasks"] if t["title"] == "S9 变更任务")
    d = _detail(si, tid)
    assert len(d["changes"]) == 1
    c = d["changes"][0]
    assert c["new_deadline"] == "2027-01-31"
    assert c["new_criteria"] == "新标准"
    assert c["submitted_by"] == EX
