"""S15 领导追加最新要求。

逐项验收：
- 牵头领导/下达领导/主要负责人可在可见任务上追加
- 追加后进专责待办（kind=directive），"知晓"后消失
- 详情保留历次记录；执行人填报时最新一条带出（前端横幅
  由 detail.directives 渲染，接口层验证数据到位）
- 不可见用户/非角色用户不能追加
"""

import uuid

import pytest
import requests

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, login, stack
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login

P = f"{ORIGIN}/services/supervision"
SUP = f"{P}/api/supervision"
PW = "s15-pass"
INSP = f"s15i{uuid.uuid4().hex[:4]}"
AD, HD, LD, IL, PR, EX, OUT = (
    f"s15{r}{uuid.uuid4().hex[:3]}"
    for r in ("a", "h", "l", "i", "p", "e", "o"))
DEPT = f"S15部{uuid.uuid4().hex[:3]}"

_state = {}


def _bs(u):
    s, _ = login(u, PW)
    assert _browser_login(s).status_code == 200
    return s


def _detail(s, tid):
    r = s.get(f"{SUP}/tasks/{tid}", timeout=15)
    assert r.status_code == 200
    return r.json()


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in (INSP, AD, HD, LD, IL, PR, EX, OUT):
        assert create_via_admin_page(sa, u, PW).status_code == 200
    _browser_login(sa)
    r = sa.post(f"{P}/api/admin/departments",
                json={"name": DEPT}, timeout=15)
    did = r.json()["id"]
    for role, user in (("admin", AD), ("head", HD), ("leader", LD)):
        assert sa.put(f"{P}/api/admin/departments/{did}/roles",
                      json={role: user}, timeout=15).status_code == 200
    assert sa.put(f"{P}/api/admin/org/principal",
                  json={"username": PR}, timeout=15).status_code == 200
    assert sa.put(f"{P}/api/admin/org/inspectors",
                  json={"usernames": [INSP]}, timeout=15).status_code == 200
    _state["insp"] = _bs(INSP)
    _state["dept"] = did
    si = _state["insp"]
    r = si.post(f"{SUP}/categories", json={
        "name": f"S15类{uuid.uuid4().hex[:3]}",
        "code": f"DR{uuid.uuid4().hex[:3].upper()}",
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
    assert r.status_code == 201, r.text
    _state["cat"] = r.json()["id"]
    r = si.post(f"{SUP}/tasks", json={
        "category_id": _state["cat"],
        "title": f"S15任务{uuid.uuid4().hex[:4]}",
        "assign_date": "2026-11-18", "dept_ids": [did],
        "issue_leader": IL, "principal": PR,
        "deadline": "2026-12-31"}, timeout=15)
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    _state["tid"] = next(
        t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
        .json()["tasks"] if t["code"] == code)
    return did


def test_leaders_can_add(org):
    """下达领导/主要负责人/牵头领导可追加；文本、角色、时间在详情。"""
    tid = _state["tid"]
    r = _bs(IL).post(f"{SUP}/tasks/{tid}/directives",
                     json={"text": "务必月底出初稿"}, timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    r = _bs(PR).post(f"{SUP}/tasks/{tid}/directives",
                     json={"text": "同步抄送办公室"}, timeout=15)
    assert r.status_code == 200
    r = _bs(LD).post(f"{SUP}/tasks/{tid}/directives",
                     json={"text": "每周报进展"}, timeout=15)
    assert r.status_code == 200
    d = _detail(_state["insp"], tid)
    dirs = d["directives"]
    assert len(dirs) == 3
    assert [x["role"] for x in dirs] == [
        "issue_leader", "principal", "lead_leader"]
    assert dirs[0]["text"] == "务必月底出初稿"
    assert dirs[0]["author"] == IL and dirs[0]["created_at"]


def test_directive_in_inspector_todos(org):
    """未知晓的要求挂专责待办；逐条知晓后消失。"""
    si = _state["insp"]
    todos = si.get(f"{SUP}/todos", timeout=15).json()["todos"]
    mine = [t for t in todos if t["kind"] == "directive"
            and t["task_id"] == _state["tid"]]
    assert len(mine) == 3
    for td in mine:
        r = si.post(
            f"{SUP}/directives/{td['directive_id']}/ack", timeout=15)
        assert r.status_code == 200
    todos = si.get(f"{SUP}/todos", timeout=15).json()["todos"]
    assert not any(t["kind"] == "directive"
                   and t["task_id"] == _state["tid"] for t in todos)
    # 详情仍留历史（知晓不删除）
    d = _detail(si, _state["tid"])
    assert len(d["directives"]) == 3
    assert all(x["acked_at"] for x in d["directives"])


def test_executor_sees_latest(org):
    """执行人视角详情同样带最新要求（填报横幅的数据源）。"""
    se = _bs(EX)
    # 先落实给 EX 执行人身份
    sa = _bs(AD)
    r = sa.post(f"{SUP}/tasks/{_state['tid']}/accept", json={
        "dept_id": _state["dept"], "executor": EX,
        "accept_criteria": "标准", "deadline": "2026-12-31",
        "feedback_freq": "每周"}, timeout=15)
    assert r.status_code == 200, r.text
    d = _detail(se, _state["tid"])
    assert d["directives"][-1]["text"] == "每周报进展"


def test_not_visible_cannot_add(org):
    """无关用户（非角色、不可见）追加 → 403。"""
    r = _bs(OUT).post(
        f"{SUP}/tasks/{_state['tid']}/directives",
        json={"text": "x"}, timeout=15)
    assert r.status_code == 403
    # 部门管理员可见但非领导角色 → 也 403
    r = _bs(AD).post(
        f"{SUP}/tasks/{_state['tid']}/directives",
        json={"text": "x"}, timeout=15)
    assert r.status_code == 403
