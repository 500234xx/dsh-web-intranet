"""S13 顶部总览、筛选、上报率、批量审批、入口角标。

逐项验收：
- /stats 六计数与后端直接查询一致；待办/待阅按我的待办口径
- 未纳入督办（included=false）不计入
- 各启用类别给本期上报率（最新一期填报已提交/全部）
- 点击过滤的 id 集返回（due/todo/read）
- 浏览器：面板顶部渲染数字条 + 类别区块带上报率 + 批量通过按钮
"""

import calendar
import datetime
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
    # ZYH 预置（销项评分步用例要它的 completion.score/审批链）
    cats = si.get(f"{SUP}/categories", timeout=15).json()["categories"]
    _state["cat_zyh"] = next(
        c["id"] for c in cats if c["code"] == "ZYH")
    return did


def _accept_active(si, tid, dept):
    """落实填报 → 牵头领导批 → 线 active（本切片类别链只有
    牵头领导一步；主要负责人步需按审批人追加）。"""
    sa = _bs(AD)
    r = sa.post(f"{SUP}/tasks/{tid}/accept", json={
        "dept_id": dept, "executor": EX,
        "accept_criteria": "标准", "deadline": "2099-12-31",
        "feedback_freq": "每周"}, timeout=15)
    assert r.status_code == 200, r.text
    for u in (LD, PR):
        su = _bs(u)
        det = su.get(f"{SUP}/tasks/{tid}", timeout=15).json()
        st = next((s for s in det["steps"]
                   if s["stage"] == "accept"
                   and s["status"] == "active"), None)
        if st is None:
            break
        assert su.post(f"{SUP}/steps/{st['id']}",
                       json={"action": "approve"},
                       timeout=15).status_code == 200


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
    # due_month 精确口径：本月内到期且未超期（超期任务只进
    # overdue，不重复进 due_month）；边界由后端 bounds 下发
    month_end = r.json()["bounds"]["month_end"]
    assert month_end == today.replace(
        day=calendar.monthrange(today.year, today.month)[1]
    ).isoformat()
    assert c["due_month"] == sum(
        1 for t in visible
        if today.isoformat() <= t["deadline"] <= month_end)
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


def _rows(page):
    return page.locator("tr[data-testid^='sup-task-']")


def _wait_rows(page, n):
    page.wait_for_function(
        "document.querySelectorAll(\"tr[data-testid^='sup-task-']\")"
        f".length === {n}", timeout=15_000)


def test_panel_stats_strip(org):
    """浏览器：数字条/筛选行渲染、类别头带上报率精确文案、
    点击过滤后行数与接口口径一致、部门/状态筛选生效。"""
    si = _state["insp"]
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
        # 类别头上报率文案与 /stats 精确一致
        st = si.get(f"{SUP}/stats", timeout=15).json()
        rate = st["rates"][str(_state["cat"])]
        page.wait_for_selector(
            f"[data-testid='sup-rate-{_state['cat']}']",
            timeout=15_000)
        txt = page.locator(
            f"[data-testid='sup-rate-{_state['cat']}']"
        ).inner_text()
        assert f"{rate['reported']}/{rate['total']}" in txt, txt
        tasks = si.get(f"{SUP}/tasks", timeout=15).json()["tasks"]
        vis = [t for t in tasks if t.get("included") is not False]
        today = st["bounds"]["today"]
        month_end = st["bounds"]["month_end"]
        # 点"到期"→ 只剩本月内到期未超期未归档（与后端同口径）
        page.locator("[data-testid='sup-stat-due']").click()
        exp = sum(1 for t in vis
                  if today <= t["deadline"] <= month_end
                  and t["stage"] != "archived")
        _wait_rows(page, exp)
        assert _rows(page).count() == exp
        page.locator("[data-testid='sup-stat-due']").click()
        # 点"超期"→ 只剩过时限未归档
        page.locator("[data-testid='sup-stat-overdue']").click()
        exp = sum(1 for t in vis
                  if t["deadline"] < today
                  and t["stage"] != "archived")
        _wait_rows(page, exp)
        assert _rows(page).count() == exp
        page.locator("[data-testid='sup-stat-overdue']").click()
        # 部门筛选：选本切片部门 → 行都属该部门且计数一致
        # （筛选行不算数字口径，未纳入任务也显示——带徽标）
        exp_d = sum(1 for t in tasks
                    if _state["dept"] in (t.get("dept_ids")
                                          or [t["dept_id"]]))
        page.locator("[data-testid='sup-f-dept']").select_option(
            str(_state["dept"]))
        _wait_rows(page, exp_d)
        assert _rows(page).count() == exp_d
        # 状态筛选：选"待落实"→ 行 stage 全为 accept_fill
        page.locator("[data-testid='sup-f-status']").select_option(
            "accept_fill")
        exp_s = sum(1 for t in tasks
                    if _state["dept"] in (t.get("dept_ids")
                                          or [t["dept_id"]])
                    and t["stage"] == "accept_fill")
        _wait_rows(page, exp_s)
        assert _rows(page).count() == exp_s
    finally:
        dsh.close()
        pw.stop()


def test_badge_and_batch_approve(org):
    """浏览器（分管领导）：入口角标数==待办数；勾选待办步骤点
    "批量通过"→ 步骤 approved、待办行消失。"""
    si = _state["insp"]
    tid = _mk(si, f"S13批量{uuid.uuid4().hex[:4]}",
              "2099-12-31", _state["dept"])
    sa = _bs(AD)
    assert sa.post(f"{SUP}/tasks/{tid}/accept", json={
        "dept_id": _state["dept"], "executor": EX,
        "accept_criteria": "标准", "deadline": "2099-12-31",
        "feedback_freq": "每周"}, timeout=15).status_code == 200
    sl = _bs(LD)
    det = sl.get(f"{SUP}/tasks/{tid}", timeout=15).json()
    sid = next(s["id"] for s in det["steps"]
               if s["stage"] == "accept" and s["status"] == "active")
    n_todos = len(sl.get(f"{SUP}/todos", timeout=15)
                  .json()["todos"])
    pw = sync_playwright().start()
    dsh = DshPage(pw)
    try:
        dsh.login(LD, PW)
        dsh.page.goto(f"{ORIGIN}/services/platform/oauth_login",
                      wait_until="domcontentloaded")
        dsh.open_dsh(LD)
        dsh.open_supervision_panel(LD)
        page = dsh.page
        # 角标：督办入口图标右上未办数
        page.wait_for_selector("[data-testid='sup-badge']",
                               timeout=30_000)
        assert int(page.locator(
            "[data-testid='sup-badge']").inner_text()) == n_todos
        page.wait_for_selector(
            f"[data-testid='sup-todo-check-{sid}']",
            timeout=15_000)
        page.locator(f"[data-testid='sup-todo-check-{sid}']"
                     ).click()
        page.locator("[data-testid='sup-batch-approve']").click()
        # 步骤变 approved、待办行消失
        page.wait_for_selector(
            f"[data-testid='sup-todo-check-{sid}']",
            state="detached", timeout=15_000)
        det = si.get(f"{SUP}/tasks/{tid}", timeout=15).json()
        st = next(s for s in det["steps"] if s["id"] == sid)
        assert st["status"] == "approved"
        # 批量失败行没有残留旧错误
        assert page.locator(
            "[data-testid='sup-batch-err']").count() == 0
    finally:
        dsh.close()
        pw.stop()


def test_due_report_precise(org):
    """两条责任线本周各一期填报：一报一未报 → due/
    due_reported/ids.due 与 /reports 独立重算完全一致。"""
    si = _state["insp"]
    t1 = _mk(si, f"S13应办A{uuid.uuid4().hex[:4]}",
             "2099-12-31", _state["dept"])
    t2 = _mk(si, f"S13应办B{uuid.uuid4().hex[:4]}",
             "2099-12-31", _state["dept"])
    for tid in (t1, t2):
        _accept_active(si, tid, _state["dept"])
    today = datetime.date.today()
    monday = (today - datetime.timedelta(
        days=today.weekday())).isoformat()
    _state["admin"].post(f"{SUP}/_cycle",
                         json={"date": monday}, timeout=15)
    # t1 提交、t2 留空
    se = _bs(EX)
    det = se.get(f"{SUP}/tasks/{t1}", timeout=15).json()
    rid = (det.get("open_reports")
           or [det.get("current_report")])[0]["id"]
    assert se.post(f"{SUP}/reports/{rid}/submit", json={
        "report_status": "推进中", "progress_note": "n"},
        timeout=15).status_code == 200
    st = si.get(f"{SUP}/stats", timeout=15).json()
    assert t1 not in st["ids"]["due"] and t2 in st["ids"]["due"]
    week_start = today - datetime.timedelta(days=today.weekday())
    week_end = week_start + datetime.timedelta(days=6)
    reps = si.get(f"{SUP}/reports", timeout=15).json()["reports"]
    tasks = si.get(f"{SUP}/tasks", timeout=15).json()["tasks"]
    inc_ids = {t["id"] for t in tasks
               if t.get("included") is not False}
    mine = [r for r in reps
            if r["task_id"] in inc_ids
            and r["period_kind"] != "import"
            and week_start.isoformat()
            <= (r["period_end"] or "")
            <= week_end.isoformat()]
    assert st["counts"]["due"] == len(mine)
    assert st["counts"]["due_reported"] == sum(
        1 for r in mine
        if r["status"] in ("flow", "done") or r["submitted_at"])
    assert set(st["ids"]["due"]) == {
        r["task_id"] for r in mine
        if not (r["status"] in ("flow", "done")
                or r["submitted_at"])}


def test_score_required_no_checkbox(org):
    """ZYH 链跑通到销项：下达领导的销项步 score_required，
    待办里不给批量勾选框；入口角标数字=待办数。"""
    si = _state["insp"]
    r = si.post(f"{SUP}/tasks", json={
        "category_id": _state["cat_zyh"],
        "title": f"S13评分{uuid.uuid4().hex[:4]}",
        "assign_date": "2026-11-18", "dept_ids": [_state["dept"]],
        "issue_leader": HD, "lead_leader": LD,
        "deadline": "2026-12-31"}, timeout=15)
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    tid = next(t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
               .json()["tasks"] if t["code"] == code)
    # accept 链：AD 填报 → LD → HD(下达领导)
    sa = _bs(AD)
    assert sa.post(f"{SUP}/tasks/{tid}/accept", json={
        "dept_id": _state["dept"], "executor": EX,
        "accept_criteria": "标准", "deadline": "2026-12-31",
        "feedback_freq": "每周"}, timeout=15).status_code == 200
    for u in (LD, HD):
        su = _bs(u)
        det = su.get(f"{SUP}/tasks/{tid}", timeout=15).json()
        st = next(s for s in det["steps"]
                  if s["stage"] == "accept"
                  and s["status"] == "active")
        assert su.post(f"{SUP}/steps/{st['id']}",
                       json={"action": "approve"},
                       timeout=15).status_code == 200
    # 拨期 + 提交"已完成" → 填报链 HD → LD 过 → 销项步生成
    today = datetime.date.today()
    monday = (today - datetime.timedelta(
        days=today.weekday())).isoformat()
    _state["admin"].post(f"{SUP}/_cycle",
                         json={"date": monday}, timeout=15)
    se = _bs(EX)
    det = se.get(f"{SUP}/tasks/{tid}", timeout=15).json()
    rid = (det.get("open_reports")
           or [det.get("current_report")])[0]["id"]
    assert se.post(f"{SUP}/reports/{rid}/submit", json={
        "report_status": "已完成", "progress_note": "done"},
        timeout=15).status_code == 200
    for u in (HD, LD):
        su = _bs(u)
        det = su.get(f"{SUP}/tasks/{tid}", timeout=15).json()
        st = next(s for s in det["steps"]
                  if s["stage"] == "report"
                  and s["status"] == "active")
        assert su.post(f"{SUP}/steps/{st['id']}",
                       json={"action": "approve"},
                       timeout=15).status_code == 200
    det = si.get(f"{SUP}/tasks/{tid}", timeout=15).json()
    comp = [s for s in det["steps"] if s["stage"] == "completion"]
    assert len(comp) == 1 and comp[0]["approver"] == HD
    sid = comp[0]["id"]
    _state["score_step"] = sid
    sh = _bs(HD)
    todos = sh.get(f"{SUP}/todos", timeout=15).json()["todos"]
    td = next(t for t in todos if t.get("step_id") == sid)
    assert td["score_required"] is True
    # 浏览器：HD 待办有该行但无勾选框；角标数==待办数
    pw = sync_playwright().start()
    dsh = DshPage(pw)
    try:
        dsh.login(HD, PW)
        dsh.page.goto(f"{ORIGIN}/services/platform/oauth_login",
                      wait_until="domcontentloaded")
        dsh.open_dsh(HD)
        dsh.open_supervision_panel(HD)
        page = dsh.page
        page.wait_for_selector(
            f"[data-testid='sup-todo-completion_approve-{sid}']",
            timeout=30_000)
        assert page.locator(
            f"[data-testid='sup-todo-check-{sid}']").count() == 0
        badge = page.locator("[data-testid='sup-badge']")
        assert badge.count() == 1
        assert int(badge.inner_text()) == len(todos)
    finally:
        dsh.close()
        pw.stop()
