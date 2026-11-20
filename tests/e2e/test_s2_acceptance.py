"""S2 落实生效：待办 → 部门管理员落实 → 逐级审批 → 生效。

逐项验收：
- 任务下发后出现在责任部门部门管理员的待办
- 部门管理员填执行人/完成标准/完成时限/反馈频率并提交
- 按类别配置的审批链逐级流转（周月会：牵头领导 → 下达领导），
  每一步审批人在自己待办里看到
- 退回带意见回到落实人，改后可重新提交（新一轮）
- 相邻两步同一人合并为一步
- 全部通过后任务生效
- 非当前步骤审批人直接调接口 403
- 审批只认 browser 会话：经插件代理（实例身份）的调用被拒
"""

import re
import uuid

import pytest
import requests

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, login, stack, wait_spawned
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login

P = f"{ORIGIN}/services/supervision"
SUP = f"{P}/api/supervision"
PLUGIN_API = "api/dsh-web-supervision"
PW = "s2-pass"
INSPECTOR = f"s2i{uuid.uuid4().hex[:4]}"
DADMIN = f"s2a{uuid.uuid4().hex[:4]}"
LEADER = f"s2l{uuid.uuid4().hex[:4]}"   # 牵头领导（分管领导兼任）
ISSUER = f"s2u{uuid.uuid4().hex[:4]}"   # 下达领导
EXEC = f"s2e{uuid.uuid4().hex[:4]}"
OUTSIDER = f"s2o{uuid.uuid4().hex[:4]}"
DHEAD = f"s2h{uuid.uuid4().hex[:4]}"
DEPT = f"S2测试部{uuid.uuid4().hex[:4]}"
DEPT2 = f"S2二部{uuid.uuid4().hex[:4]}"

_state = {}


def _bsession(username):
    s, _ = login(username, PW)
    assert _browser_login(s).status_code == 200
    return s


def _detail(s, tid):
    r = s.get(f"{SUP}/tasks/{tid}", timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    return r.json()


def _create(s, dept_id, **kw):
    body = {
        "category_id": _state["cat_id"],
        "assign_date": "2026-11-12",
        "title": "周例会部署：S2 测试任务",
        "dept_id": dept_id,
        "issue_leader": ISSUER,
        "deadline": "2026-12-31",
    }
    body.update(kw)
    r = s.post(f"{SUP}/tasks", json=body, timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    return r.json()["code"]


def _accept(s, tid, **kw):
    body = {
        "executor": EXEC,
        "accept_criteria": "联调通过并出验收记录",
        "deadline": "2026-12-31",
        "feedback_freq": "每周五",
    }
    body.update(kw)
    return s.post(f"{SUP}/tasks/{tid}/accept", json=body, timeout=15)


def _act(s, step_id, action, comment=""):
    return s.post(
        f"{SUP}/steps/{step_id}",
        json={"action": action, "comment": comment}, timeout=15)


def _todo_kinds(s):
    r = s.get(f"{SUP}/todos", timeout=15)
    assert r.status_code == 200
    return {(t["task_id"], t["kind"]): t for t in r.json()["todos"]}


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in (INSPECTOR, DADMIN, LEADER, ISSUER, EXEC, OUTSIDER, DHEAD):
        r = create_via_admin_page(sa, u, PW)
        assert r.status_code == 200, f"建号 {u}: {r.status_code}"
    _browser_login(sa)
    r = sa.post(f"{P}/api/admin/departments",
                json={"name": DEPT}, timeout=15)
    assert r.status_code == 201
    did = r.json()["id"]
    # admin/leader 登记；head 故意留空给"同人合并"用例
    for role, user in (("admin", DADMIN), ("leader", LEADER)):
        r = sa.put(f"{P}/api/admin/departments/{did}/roles",
                   json={role: user}, timeout=15)
        assert r.status_code == 200, f"{role}: {r.status_code} {r.text}"
    # 二部：admin 与 head 不同人，验"负责人不算可落实"口径
    r = sa.post(f"{P}/api/admin/departments",
                json={"name": DEPT2}, timeout=15)
    assert r.status_code == 201
    did2 = r.json()["id"]
    for role, user in (("admin", DADMIN), ("head", DHEAD)):
        assert sa.put(f"{P}/api/admin/departments/{did2}/roles",
                      json={role: user},
                      timeout=15).status_code == 200
    _state["dept2"] = did2
    r = sa.put(f"{P}/api/admin/org/inspectors",
               json={"usernames": [INSPECTOR]}, timeout=15)
    assert r.status_code == 200
    si = _bsession(INSPECTOR)
    cats = si.get(f"{SUP}/categories", timeout=15).json()["categories"]
    _state["cat_id"] = next(
        c["id"] for c in cats if c["name"] == "周月会部署任务")
    _state["inspector"] = si
    return did


def test_todo_shows_pending_accept(org):
    """下发后任务出现在责任部门部门管理员的待办里。"""
    si = _state["inspector"]
    code = _create(si, org)
    sd = _bsession(DADMIN)
    todos = _todo_kinds(sd)
    # 找到刚建的这条
    tasks = sd.get(f"{SUP}/tasks", timeout=15).json()["tasks"]
    tid = next(t["id"] for t in tasks if t["code"] == code)
    assert (tid, "accept_fill") in todos
    _state["t1"] = tid


def test_accept_starts_approval_chain(org):
    """落实提交 → 审批链生成，第一步审批人待办可见。"""
    tid = _state["t1"]
    sd = _bsession(DADMIN)
    r = _accept(sd, tid)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    d = _detail(sd, tid)
    assert d["stage"] == "accept_flow"
    assert d["executor"] == EXEC
    assert d["accept_criteria"] == "联调通过并出验收记录"
    assert d["feedback_freq"] == "每周五"
    steps = d["steps"]
    assert [s["role"] for s in steps] == ["lead_leader", "issue_leader"]
    assert steps[0]["approver"] == LEADER and steps[0]["status"] == "active"
    assert steps[1]["approver"] == ISSUER and steps[1]["status"] == "pending"
    # 第一步审批人待办里出现
    sl = _bsession(LEADER)
    assert (tid, "accept_approve") in _todo_kinds(sl)
    _state["s1"], _state["s2"] = steps[0]["id"], steps[1]["id"]


def test_wrong_approver_rejected(org):
    """不是当前步骤审批人 → 403。"""
    tid = _state["t1"]
    so = _bsession(OUTSIDER)
    assert _act(so, _state["s1"], "approve").status_code == 403
    # 第二步还没到，第二步审批人也不能先批
    su = _bsession(ISSUER)
    r = _act(su, _state["s2"], "approve")
    assert r.status_code in (403, 409)


def test_approve_chain_to_active(org):
    """逐级通过后任务生效，相关人员可见。"""
    tid = _state["t1"]
    sl = _bsession(LEADER)
    assert _act(sl, _state["s1"], "approve", "同意落实").status_code == 200
    # 第二步 now active，下达领导待办可见
    su = _bsession(ISSUER)
    assert (tid, "accept_approve") in _todo_kinds(su)
    assert _act(su, _state["s2"], "approve").status_code == 200
    d = _detail(sl, tid)
    assert d["stage"] == "active", d["stage"]
    # 执行人也能看到生效任务
    se = _bsession(EXEC)
    ids = {t["id"] for t in se.get(f"{SUP}/tasks", timeout=15)
           .json()["tasks"]}
    assert tid in ids


def test_reject_and_resubmit(org):
    """退回带意见 → 回到落实人 → 修改重提交（新一轮）→ 批完生效。"""
    si = _state["inspector"]
    code = _create(si, org, title="周例会部署：退回重提")
    sd = _bsession(DADMIN)
    tid = next(
        t["id"] for t in sd.get(f"{SUP}/tasks", timeout=15).json()["tasks"]
        if t["code"] == code)
    r = _accept(sd, tid)
    assert r.status_code == 200
    steps = _detail(sd, tid)["steps"]
    sl = _bsession(LEADER)
    # 退回必须带意见
    assert _act(sl, steps[0]["id"], "reject").status_code == 400
    assert _act(sl, steps[0]["id"], "reject",
                "时限不合理").status_code == 200
    d = _detail(sd, tid)
    assert d["stage"] == "accept_fill"
    assert (tid, "accept_fill") in _todo_kinds(sd)
    # 重新提交 → 新一轮（round=2），重新走链
    assert _accept(sd, tid, deadline="2027-01-15").status_code == 200
    d = _detail(sd, tid)
    assert d["stage"] == "accept_flow"
    rounds = {s["round"] for s in d["steps"]}
    assert rounds == {1, 2}
    cur = [s for s in d["steps"] if s["round"] == 2]
    assert _act(sl, cur[0]["id"], "approve").status_code == 200
    su = _bsession(ISSUER)
    assert _act(su, cur[1]["id"], "approve").status_code == 200
    assert _detail(sd, tid)["stage"] == "active"


def test_adjacent_same_person_merged(org):
    """牵头领导 = 下达领导时两步合并成一步，批一次生效。"""
    si = _state["inspector"]
    code = _create(si, org, title="同人合并任务",
                   issue_leader=LEADER)
    sd = _bsession(DADMIN)
    tid = next(
        t["id"] for t in sd.get(f"{SUP}/tasks", timeout=15).json()["tasks"]
        if t["code"] == code)
    assert _accept(sd, tid).status_code == 200
    steps = _detail(sd, tid)["steps"]
    assert len(steps) == 1, steps
    assert steps[0]["approver"] == LEADER
    sl = _bsession(LEADER)
    assert _act(sl, steps[0]["id"], "approve").status_code == 200
    assert _detail(sd, tid)["stage"] == "active"


def test_instance_source_rejected(org):
    """写操作只认 browser：经插件代理（实例身份）的调用被平台拒。"""
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    # 经插件代理 POST 建任务 → 平台看到实例身份 → 403
    r = s.post(
        f"{ORIGIN}/user/{ADMIN}/{PLUGIN_API}/tasks",
        json={
            "category_id": _state["cat_id"], "assign_date": "2026-11-12",
            "title": "x", "dept_id": org, "deadline": "2026-12-31",
        },
        timeout=15)
    assert r.status_code == 403, f"{r.status_code} {r.text}"
    # 经插件代理审批 → 同样 403（平台拒实例身份的写操作）
    r = s.post(
        f"{ORIGIN}/user/{ADMIN}/{PLUGIN_API}/step?id=1",
        json={"action": "approve"}, timeout=15)
    assert r.status_code == 403, f"{r.status_code} {r.text}"


def test_unauthenticated_redirected(org):
    """未登录打督办接口：302 去登录或 401，不放行。"""
    r = requests.get(f"{SUP}/todos", timeout=15, allow_redirects=False)
    assert r.status_code in (302, 401, 403)


def test_dept_head_no_fill_todo(org):
    """部门负责人不是部门管理员：看得到本部门任务，但待办里
    没有"待落实"（原来会看到、点了必 403）。"""
    si = _state["inspector"]
    code = _create(si, _state["dept2"])
    sd = _bsession(DHEAD)
    tasks = sd.get(f"{SUP}/tasks", timeout=15).json()["tasks"]
    tid = next(t["id"] for t in tasks if t["code"] == code)
    assert tid, "负责人应能看到本部门任务"
    todos = _todo_kinds(sd)
    assert (tid, "accept_fill") not in todos
    # 部门管理员照常收到
    sa = _bsession(DADMIN)
    assert (tid, "accept_fill") in _todo_kinds(sa)


def test_unauthenticated_gets_login_url(org):
    """未建平台会话打督办接口：401 带 login_url（前端登录引导）。"""
    s, _ = login(OUTSIDER, PW)
    r = s.get(f"{SUP}/categories", timeout=15)
    assert r.status_code == 401
    assert r.json().get("login_url"), r.text
