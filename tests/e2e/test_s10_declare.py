"""S10 部门自行申报和纳入督办。

逐项验收：
- dept 来源类别：部门管理员可申报本部门任务，直接进落实审批
- 非 dept 来源 / 申报他部门 / 非管理员 / all_depts / 配合部门 一律 403
- 主要负责人落实审批时可指定不纳入督办（默认纳入），任务记 included=false
- 未纳入任务仍可填报/审批，列表 ?included=0 可查，详情有明显标记
"""

import uuid

import pytest
import requests
from playwright.sync_api import sync_playwright

from browser import DshPage
from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, login, stack
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login

P = f"{ORIGIN}/services/supervision"
SUP = f"{P}/api/supervision"
PW = "s10-pass"
INSP = f"s10i{uuid.uuid4().hex[:4]}"
AD, HD, LD, PR, EX, OUT, AD2 = (f"s10{r}{uuid.uuid4().hex[:3]}"
                                for r in ("a", "h", "l", "p", "e", "o", "a2"))
DEPT = f"S10部{uuid.uuid4().hex[:3]}"
DEPT2 = f"S10他部{uuid.uuid4().hex[:3]}"
DEPT3 = f"S10副部{uuid.uuid4().hex[:3]}"
MON = "2026-11-16"

_state = {}


def _bs(u):
    s, _ = login(u, PW)
    assert _browser_login(s).status_code == 200
    return s


def _detail(s, tid):
    r = s.get(f"{SUP}/tasks/{tid}", timeout=15)
    assert r.status_code == 200
    return r.json()


def _declare(u, cat_id, dept_id, title):
    s = _bs(u)
    return s.post(f"{SUP}/tasks", json={
        "category_id": cat_id, "title": title,
        "assign_date": "2026-11-18", "dept_ids": [dept_id],
        "deadline": "2026-12-31"}, timeout=15)


def _accept_and_chain(tid, dept_id, principal_included=None,
                      admin=AD, approvers=(LD, PR)):
    """落实填报 → 逐级批（主要负责人步可指定不纳入；合并步按
    审批人而非 role 识别主要负责人）。"""
    sa = _bs(admin)
    r = sa.post(f"{SUP}/tasks/{tid}/accept", json={
        "dept_id": dept_id, "executor": EX,
        "accept_criteria": "原标准", "deadline": "2026-12-31",
        "feedback_freq": "每周"}, timeout=15)
    assert r.status_code == 200, r.text
    si = _state["insp"]
    for who in (_bs(u) for u in approvers):
        d = _detail(si, tid)
        st = next(s for s in d["steps"]
                  if s["stage"] == "accept" and s["status"] == "active")
        body = {"action": "approve"}
        if principal_included is False and st["approver"] == PR:
            body["included"] = False
        assert who.post(f"{SUP}/steps/{st['id']}",
                        json=body, timeout=15).status_code == 200


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in (INSP, AD, HD, LD, PR, EX, OUT, AD2):
        assert create_via_admin_page(sa, u, PW).status_code == 200
    _browser_login(sa)
    _state["admin"] = sa
    r = sa.post(f"{P}/api/admin/departments",
                json={"name": DEPT}, timeout=15)
    assert r.status_code == 201
    did = r.json()["id"]
    r = sa.post(f"{P}/api/admin/departments",
                json={"name": DEPT2}, timeout=15)
    did2 = r.json()["id"]
    r = sa.post(f"{P}/api/admin/departments",
                json={"name": DEPT3}, timeout=15)
    did3 = r.json()["id"]
    for role, user in (("admin", AD), ("head", HD), ("leader", LD)):
        assert sa.put(f"{P}/api/admin/departments/{did}/roles",
                      json={role: user}, timeout=15).status_code == 200
    assert sa.put(f"{P}/api/admin/departments/{did2}/roles",
                  json={"admin": AD2}, timeout=15).status_code == 200
    assert sa.put(f"{P}/api/admin/org/principal",
                  json={"username": PR}, timeout=15).status_code == 200
    assert sa.put(f"{P}/api/admin/org/inspectors",
                  json={"usernames": [INSP]}, timeout=15).status_code == 200
    # AD 兼管第三部门：申报抽屉才能构造"选了多个责任部门"
    assert sa.put(f"{P}/api/admin/departments/{did3}/roles",
                  json={"admin": AD}, timeout=15).status_code == 200
    _state["insp"] = _bs(INSP)
    _state["dept"] = did
    _state["dept2"] = did2
    _state["dept3"] = did3
    # 允许申报：dept 来源 + 落实链 牵头领导→主要负责人
    si = _state["insp"]
    for name, code, sources in (
            (f"S10可申报{uuid.uuid4().hex[:3]}",
             f"D{uuid.uuid4().hex[:3].upper()}", ["dept"]),
            (f"S10手工{uuid.uuid4().hex[:3]}",
             f"M{uuid.uuid4().hex[:3].upper()}", ["manual"])):
        r = si.post(f"{SUP}/categories", json={
            "name": name, "code": code,
            "config": {
                "columns": ["任务内容", "责任部门", "完成时限",
                            "完成状态"],
                "required": ["任务内容", "责任部门", "完成时限"],
                "sources": sources,
                "accept": {"steps": [
                    {"role": "lead_leader", "kind": "approve"},
                    {"role": "principal", "kind": "approve"}]},
                "report": {"periods": [{
                    "period": "weekly", "gen_day": 1, "due_day": 5,
                    "steps": [{"role": "dept_head",
                               "kind": "approve"}]}]},
                "completion": {"steps": [], "score": False},
                "change": {"steps": []},
            }}, timeout=15)
        assert r.status_code == 201, f"{name}: {r.status_code} {r.text}"
        if "dept" in sources:
            _state["cat_dec"] = r.json()["id"]
        else:
            _state["cat_man"] = r.json()["id"]
    return did


def test_dept_admin_declares(org):
    """部门管理员经 dept 来源申报本部门任务 → 直接进落实审批。"""
    r = _declare(AD, _state["cat_dec"], _state["dept"], "S10 申报任务")
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    code = r.json()["code"]
    si = _state["insp"]
    tid = next(t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
               .json()["tasks"] if t["code"] == code)
    _state["tid"] = tid
    d = _detail(si, tid)
    assert d["self_declared"] is True
    assert d["included"] is True  # 默认纳入
    assert d["stage"] == "accept_fill"  # 直接落实生效环节


def test_declare_denied_paths(org):
    """非 dept 来源/他部门/非管理员/各部门/配合部门一律拒。"""
    # 手工来源类别不接受申报
    assert _declare(AD, _state["cat_man"], _state["dept"],
                    "S10 错源").status_code == 403
    # 申报他部门
    assert _bs(AD).post(f"{SUP}/tasks", json={
        "category_id": _state["cat_dec"], "title": "S10 越权",
        "dept_ids": [_state["dept2"]], "deadline": "2026-12-31"},
        timeout=15).status_code == 403
    # 非部门管理员（他部管理员 AD2 对本部无效）
    assert _bs(AD2).post(f"{SUP}/tasks", json={
        "category_id": _state["cat_dec"], "title": "S10 非管理员",
        "dept_ids": [_state["dept"]], "deadline": "2026-12-31"},
        timeout=15).status_code == 403
    # 局外人
    assert _declare(OUT, _state["cat_dec"], _state["dept"],
                    "S10 局外").status_code == 403
    # all_depts / 配合部门申报被拒
    assert _bs(AD).post(f"{SUP}/tasks", json={
        "category_id": _state["cat_dec"], "title": "S10 各部门",
        "all_depts": True, "deadline": "2026-12-31"},
        timeout=15).status_code == 403
    assert _bs(AD).post(f"{SUP}/tasks", json={
        "category_id": _state["cat_dec"], "title": "S10 带配合",
        "dept_ids": [_state["dept"]],
        "assist_dept_ids": [_state["dept2"]],
        "deadline": "2026-12-31"}, timeout=15).status_code == 403
    # 督办专责手工建单不受申报规则约束
    assert _state["insp"].post(f"{SUP}/tasks", json={
        "category_id": _state["cat_man"], "title": "S10 专责单",
        "dept_ids": [_state["dept"]], "deadline": "2026-12-31"},
        timeout=15).status_code == 200


def test_principal_excludes_from_sup(org):
    """主要负责人落实审批时指定不纳入：included=false，仍可填报。"""
    tid = _state["tid"]
    _accept_and_chain(tid, _state["dept"], principal_included=False)
    si = _state["insp"]
    d = _detail(si, tid)
    assert d["included"] is False
    assert d["stage"] == "active"
    # ?included=0 能查到
    ids = [t["id"] for t in si.get(
        f"{SUP}/tasks?included=0", timeout=15).json()["tasks"]]
    assert tid in ids
    # 仍可填报：跑周期出填报、执行人提交
    assert _state["admin"].post(
        f"{SUP}/_cycle", json={"date": MON}, timeout=15
    ).status_code == 200
    reps = [x for x in si.get(f"{SUP}/reports?task_id={tid}",
                              timeout=15).json()["reports"]
            if x["status"] == "open"]
    assert reps, "未纳入任务未生成填报"
    r = _bs(EX).post(f"{SUP}/reports/{reps[0]['id']}/submit", json={
        "report_status": "推进中", "progress_note": "照常填报"},
        timeout=15)
    assert r.status_code == 200, r.text


def test_default_included(org):
    """不指定 included：默认纳入，?included=0 查不到。"""
    r = _declare(AD, _state["cat_dec"], _state["dept"], "S10 默认纳入")
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    si = _state["insp"]
    tid = next(t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
               .json()["tasks"] if t["code"] == code)
    _accept_and_chain(tid, _state["dept"], principal_included=True)
    assert _detail(si, tid)["included"] is True
    ids = [t["id"] for t in si.get(
        f"{SUP}/tasks?included=0", timeout=15).json()["tasks"]]
    assert tid not in ids


def test_declare_roles_locked(org):
    """申报人带的 principal/issue_leader/部门角色 body 值一律
    被忽略，按部门/组织带出。"""
    r = _bs(AD).post(f"{SUP}/tasks", json={
        "category_id": _state["cat_dec"], "title": "S10 角色锁",
        "assign_date": "2026-11-18", "dept_ids": [_state["dept"]],
        "deadline": "2026-12-31",
        "principal": AD, "issue_leader": OUT,
        "lead_leader": OUT, "dept_admin": OUT,
        "dept_head": OUT}, timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    code = r.json()["code"]
    si = _state["insp"]
    tid = next(t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
               .json()["tasks"] if t["code"] == code)
    d = _detail(si, tid)
    assert d["principal"] == PR
    assert d["issue_leader"] in ("", None)
    assert d["lead_leader"] == LD
    assert d["dept_admin"] == AD
    assert d["dept_head"] == HD


def test_non_declared_principal_exclude(org):
    """非申报任务的主要负责人落实审批时也能设 included=false。"""
    si = _state["insp"]
    r = si.post(f"{SUP}/tasks", json={
        "category_id": _state["cat_man"],
        "title": "S10 手工不纳入",
        "dept_ids": [_state["dept"]],
        "deadline": "2026-12-31"}, timeout=15)
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    tid = next(t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
               .json()["tasks"] if t["code"] == code)
    _accept_and_chain(tid, _state["dept"], principal_included=False)
    d = _detail(si, tid)
    assert d["self_declared"] is not True
    assert d["included"] is False


def test_merged_step_included(org):
    """牵头领导==主要负责人时两步合并，合并步（role 是
    lead_leader、approver 是 principal）仍可设不纳入。"""
    sa = _state["admin"]
    assert sa.put(f"{P}/api/admin/departments/{_state['dept2']}/roles",
                  json={"leader": PR}, timeout=15).status_code == 200
    r = _bs(AD2).post(f"{SUP}/tasks", json={
        "category_id": _state["cat_dec"], "title": "S10 合并步不纳入",
        "dept_ids": [_state["dept2"]],
        "deadline": "2026-12-31"}, timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    code = r.json()["code"]
    si = _state["insp"]
    tid = next(t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
               .json()["tasks"] if t["code"] == code)
    _accept_and_chain(tid, _state["dept2"],
                      principal_included=False,
                      admin=AD2, approvers=(PR,))
    d = _detail(si, tid)
    assert d["included"] is False
    assert d["stage"] == "active"


def test_declare_drawer_browser(org):
    """浏览器级：部门管理员看到"部门申报"抽屉（无角色输入）、
    未纳入任务带红标、取消唯一部门勾选提交时报校验提示。"""
    pw = sync_playwright().start()
    dsh = DshPage(pw)
    try:
        dsh.login(AD, PW)
        dsh.page.goto(f"{ORIGIN}/services/platform/oauth_login",
                      wait_until="domcontentloaded")
        dsh.open_dsh(AD)
        dsh.open_supervision_panel(AD)
        page = dsh.page
        page.wait_for_selector("[data-testid='sup-panel']",
                               timeout=30_000)
        # 未纳入徽标（test_principal_excludes_from_sup 的 tid）
        page.wait_for_selector(
            f"[data-testid='sup-notinc-{_state['tid']}']",
            timeout=15_000)
        # 申报抽屉：标题是"部门申报"，无下达领导/主要负责人输入
        page.locator("[data-testid='sup-create']").click()
        page.wait_for_selector("[data-testid='sup-drawer']",
                               timeout=15_000)
        drawer = page.locator("[data-testid='sup-drawer']")
        assert "部门申报" in drawer.inner_text()
        assert "下达领导" not in drawer.inner_text()
        assert "主要负责人" not in drawer.inner_text()
        # 勾选第二个管理部门 → 提交报"须且只能选一个责任部门"
        page.locator(
            f"[data-testid='sup-resp-{_state['dept3']}']"
        ).click()
        page.locator("[data-testid='sup-drawer'] >> "
                     "button:has-text('提交')").first.click()
        page.wait_for_selector(
            "[data-testid='sup-drawer'] >> "
            "text=须且只能选一个责任部门",
            timeout=15_000)
    finally:
        dsh.close()
        pw.stop()
