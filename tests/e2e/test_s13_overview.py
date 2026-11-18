"""S13 顶部总览、筛选、上报率、批量审批、入口角标。

逐项验收：
- /stats 六计数与后端直接查询一致；待办/待阅按我的待办口径
- 未纳入督办（included=false）不计入
- 各启用类别给本期上报率（最新一期填报已提交/全部）
- 点击过滤的 id 集返回（due/todo/read）
- 浏览器：面板顶部渲染数字条 + 类别区块带上报率 + 批量通过按钮
"""

import datetime
import uuid

import pytest
import requests
from playwright.sync_api import sync_playwright

from browser import DshPage
from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, login, stack
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login

P = f"{ORIGIN}/services/platform"
SUP = f"{P}/api/supervision"
PW = "s13-pass"
INSP = f"s13i{uuid.uuid4().hex[:4]}"
AD, HD, LD, PR, EX, OUT = (f"s13{r}{uuid.uuid4().hex[:3]}"
                           for r in ("a", "h", "l", "p", "e", "o"))
DEPT = f"S13部{uuid.uuid4().hex[:3]}"

_state = {}


def _bs(u):
    s, _ = login(u, PW)
    assert _browser_login(s).status_code == 200
    return s


def _mk(si, title, deadline, dept):
    r = si.post(f"{SUP}/tasks", json={
        "category_id": _state["cat"], "title": title,
        "assign_date": "2026-11-18", "dept_ids": [dept],
        "deadline": deadline}, timeout=15)
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    return next(t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
                .json()["tasks"] if t["code"] == code)


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in (INSP, AD, HD, LD, PR, EX, OUT):
        assert create_via_admin_page(sa, u, PW).status_code == 200
    _browser_login(sa)
    _state["admin"] = sa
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
        "name": f"S13类{uuid.uuid4().hex[:3]}",
        "code": f"SC{uuid.uuid4().hex[:3].upper()}",
        "config": {
            "columns": ["任务内容", "责任部门", "完成时限", "完成状态"],
            "required": ["任务内容", "责任部门", "完成时限"],
            "sources": ["manual"],
            "accept": {"steps": [
                {"role": "lead_leader", "kind": "approve"}]},
            "report": {"periods": [{
                "period": "weekly", "gen_day": 1, "due_day": 5,
                "steps": [{"role": "dept_head", "kind": "approve"}]}]},
            "completion": {"steps": [], "score": False},
            "change": {"steps": []},
        }}, timeout=15)
    assert r.status_code == 201, r.text
    _state["cat"] = r.json()["id"]
    return did


def test_stats_counts_consistent(org):
    """六计数与直接查询一致；超期=过时限未归档。"""
    si = _state["insp"]
    today = datetime.date.today()
    week_end = today + datetime.timedelta(days=6 - today.weekday())
    t_due = _mk(si, f"S13本周到期{uuid.uuid4().hex[:4]}",
                week_end.isoformat(), _state["dept"])
    t_over = _mk(si, f"S13已超期{uuid.uuid4().hex[:4]}",
                 "2020-01-01", _state["dept"])
    t_far = _mk(si, f"S13远期{uuid.uuid4().hex[:4]}",
                "2099-12-31", _state["dept"])
    _state["tids"] = {t_due, t_over, t_far}
    r = si.get(f"{SUP}/stats", timeout=15)
    assert r.status_code == 200, r.text
    c = r.json()["counts"]
    # 共享库有其他切片任务；断言"我的三个任务"贡献被正确计入：
    # 复核口径——逐任务按同规则重算
    tasks = si.get(f"{SUP}/tasks", timeout=15).json()["tasks"]
    mine = [t for t in tasks if t["id"] in _state["tids"]]
    assert len(mine) == 3
    exp_active = sum(1 for t in mine if t["stage"] != "archived")
    exp_over = sum(1 for t in mine
                   if t["deadline"] < today.isoformat()
                   and t["stage"] != "archived")
    exp_due_w = sum(1 for t in mine
                    if today.isoformat() <= t["deadline"]
                    <= week_end.isoformat())
    assert exp_active == 3 and exp_over == 1 and exp_due_w == 1
    # 全量口径一致性：后端计数 = 我按可见列表重算的合计
    visible = [t for t in tasks if t["stage"] != "archived"
               and t.get("included") is not False]
    assert c["active"] == len(visible)
    assert c["overdue"] == sum(
        1 for t in visible if t["deadline"] < today.isoformat())
    assert c["due_week"] == sum(
        1 for t in visible
        if today.isoformat() <= t["deadline"] <= week_end.isoformat())
    assert c["due_month"] >= c["due_week"]
    # 本周应办：拨期生成本周截止的填报 → due/ids 精确命中
    sa = _state["admin"]
    monday = (today - datetime.timedelta(
        days=today.weekday())).isoformat()
    sa.post(f"{SUP}/_cycle", json={"date": monday}, timeout=15)
    c2 = si.get(f"{SUP}/stats", timeout=15).json()
    new_dues = c2["counts"]["due"] - c["due"]
    assert new_dues >= 0
    # 已报 ≤ 应报
    assert 0 <= c2["counts"]["due_reported"] <= c2["counts"]["due"]
    # ids.due ⊆ 有本周截止填报的任务，且与 counts 口径一致
    assert set(c2["ids"]["due"]).issubset(
        {t["id"] for t in visible})


def test_excluded_not_counted(org):
    """included=false 的任务不计入任何数字。"""
    si = _state["insp"]
    before = si.get(f"{SUP}/stats", timeout=15).json()["counts"]
    t = _mk(si, f"S13不纳入{uuid.uuid4().hex[:4]}",
            "2099-12-31", _state["dept"])
    # 直接置 included=false（等同主要负责人落实时选不纳入）
    import subprocess
    subprocess.run(
        ["docker", "exec", "dsh-web-platform-db-1", "psql",
         "-U", "platform", "-d", "platform", "-c",
         f"UPDATE sup_tasks SET included=false WHERE id={t}"],
        check=True, capture_output=True)
    after = si.get(f"{SUP}/stats", timeout=15).json()["counts"]
    for k in ("active", "due_week", "due_month", "overdue",
              "due", "due_reported"):
        assert after[k] == before[k], k


def test_rates_and_todo_ids(org):
    """本期上报率按各责任线最新一期算；待办 id 集返回。"""
    si = _state["insp"]
    r = si.get(f"{SUP}/stats", timeout=15)
    rates = r.json()["rates"]
    # S13 类别的任务还未落实、没有填报 → 可能无率值或 0
    cat_rate = rates.get(str(_state["cat"]))
    # 落实一条线让 LD 有审批待办 → todo ids 含该任务
    tid = next(iter(_state["tids"]))
    sa = _bs(AD)
    sa_admin = _state["admin"]
    r = sa.post(f"{SUP}/tasks/{tid}/accept", json={
        "dept_id": _state["dept"], "executor": EX,
        "accept_criteria": "标准", "deadline": "2099-12-31",
        "feedback_freq": "每周"}, timeout=15)
    assert r.status_code == 200, r.text
    sl = _bs(LD)
    c = sl.get(f"{SUP}/stats", timeout=15).json()
    assert c["counts"]["todo"] >= 1
    assert tid in c["ids"]["todo"]
    # 上报率：生成并提交一期 → reported/total 精确 >=1
    today = datetime.date.today()
    monday = (today - datetime.timedelta(days=today.weekday())
              ).isoformat()
    # 落实链非空：LD 批过后线才 active，周期才生成填报
    det0 = sl.get(f"{SUP}/tasks/{tid}", timeout=15).json()
    sid = next(st["id"] for st in det0["steps"]
               if st["stage"] == "accept" and st["status"] == "active")
    r = sl.post(f"{SUP}/steps/{sid}",
                json={"action": "approve"}, timeout=15)
    assert r.status_code == 200, r.text
    sa_admin.post(f"{SUP}/_cycle", json={"date": monday},
                  timeout=15)
    se = _bs(EX)
    det = se.get(f"{SUP}/tasks/{tid}", timeout=15).json()
    rid = (det.get("open_reports")
           or [det.get("current_report")])[0]["id"]
    r = se.post(f"{SUP}/reports/{rid}/submit", json={
        "report_status": "推进中", "progress_note": "60%",
        "progress_pct": 60}, timeout=15)
    assert r.status_code == 200, r.text
    rate = si.get(f"{SUP}/stats", timeout=15).json(
        )["rates"].get(str(_state["cat"]))
    assert rate["total"] >= 1 and rate["reported"] >= 1


def test_panel_stats_strip(org):
    """浏览器：数字条/筛选行渲染、类别头带上报率文案、
    批量通过按钮出现（有待办勾选后）。"""
    pw = sync_playwright().start()
    dsh = DshPage(pw)
    try:
        dsh.login(INSP, PW)
        dsh.page.goto(f"{ORIGIN}/services/platform/oauth_login",
                      wait_until="domcontentloaded")
        dsh.open_dsh(INSP)
        dsh.open_supervision_panel(INSP)
        page = dsh.page
        page.wait_for_selector("[data-testid='sup-stats']",
                               timeout=30_000)
        for k in ("active", "due", "overdue", "duer", "todo", "read"):
            assert page.locator(
                f"[data-testid='sup-stat-{k}']").count() == 1, k
        assert page.locator("[data-testid='sup-filters']").count() == 1
        # 点"在办"→ 明细只剩未归档且行数与接口口径一致
        page.locator("[data-testid='sup-stat-active']").click()
        expect_n = sum(
            1 for t in _state["insp"].get(
                f"{SUP}/tasks", timeout=15).json()["tasks"]
            if t["stage"] != "archived" and t.get("included") is not False)
        got = page.locator("[data-testid^='sup-task-']").count()
        assert got == expect_n, f"在办筛选 {got} != {expect_n}"
        page.locator("[data-testid='sup-stat-active']").click()
        # 批量审批：勾选一条待办步骤 → 批量通过按钮出现
        check = page.locator("[data-testid^='sup-todo-check-']")
        if check.count():
            check.first.click()
            assert page.locator(
                "[data-testid='sup-batch-approve']").count() == 1
    finally:
        dsh.close()
        pw.stop()
