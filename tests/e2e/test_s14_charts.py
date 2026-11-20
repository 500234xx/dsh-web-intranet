"""S14 图表区：部门承办/办结率、类别占比、趋势、到期日历。

逐项验收：
- /charts 按可见范围统计，included=false 不计
- departments/categories/trend(12周)/due_days(本月) 结构与计数
- 面板底部图表区默认折叠，展开后 canvas 渲染、日历点日出任务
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

P = f"{ORIGIN}/services/supervision"
SUP = f"{P}/api/supervision"
PW = "s14-pass"
INSP = f"s14i{uuid.uuid4().hex[:4]}"
AD, HD, LD, PR, OUT = (f"s14{r}{uuid.uuid4().hex[:3]}"
                       for r in ("a", "h", "l", "p", "o"))
DEPT = f"S14部{uuid.uuid4().hex[:3]}"

_state = {}


def _bs(u):
    s, _ = login(u, PW)
    assert _browser_login(s).status_code == 200
    return s


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in (INSP, AD, HD, LD, PR, OUT):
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
        "name": f"S14类{uuid.uuid4().hex[:3]}",
        "code": f"TC{uuid.uuid4().hex[:3].upper()}",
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
    # 申报类（included=false 真实路径用）：主要负责人一步批
    r = si.post(f"{SUP}/categories", json={
        "name": f"S14申报{uuid.uuid4().hex[:3]}",
        "code": f"TD{uuid.uuid4().hex[:3].upper()}",
        "config": {
            "columns": ["任务内容", "责任部门", "完成时限", "完成状态"],
            "required": ["任务内容", "责任部门", "完成时限"],
            "sources": ["dept"],
            "accept": {"steps": [
                {"role": "principal", "kind": "approve"}]},
            "report": {"periods": [{
                "period": "weekly", "gen_day": 1, "due_day": 5,
                "steps": []}]},
            "completion": {"steps": [], "score": False},
            "change": {"steps": []},
        }}, timeout=15)
    assert r.status_code == 201, r.text
    _state["cat_dec"] = r.json()["id"]
    return did


def test_charts_api(org):
    """图表口径：部门计数、类别计数、12 周趋势、本月到期天。"""
    si = _state["insp"]
    today = datetime.date.today()
    in_month = today.replace(day=min(20,
                                     (today.replace(day=28) +
                                      datetime.timedelta(days=4)
                                      - datetime.timedelta(days=1)).day))
    r = si.post(f"{SUP}/tasks", json={
        "category_id": _state["cat"],
        "title": f"S14图{uuid.uuid4().hex[:4]}",
        "assign_date": "2026-11-18", "dept_ids": [_state["dept"]],
        "deadline": in_month.isoformat()}, timeout=15)
    assert r.status_code == 200, r.text
    _state["deadline"] = in_month.isoformat()
    b = si.get(f"{SUP}/charts", timeout=15).json()
    dep = next((d for d in b["departments"]
                if d["dept_id"] == _state["dept"]), None)
    assert dep and dep["name"] == DEPT and dep["total"] >= 1
    cat = next((c for c in b["categories"]
                if c["category_id"] == _state["cat"]), None)
    assert cat and cat["total"] >= 1
    assert len(b["trend"]) == 12
    days = {d["date"] for d in b["due_days"]}
    assert _state["deadline"] in days
    # 趋势精确值：deadline 落的那一周 due 至少 +1
    today = datetime.date.today()
    monday = today - datetime.timedelta(days=today.weekday())
    dl = datetime.date.fromisoformat(_state["deadline"])
    wk = (dl - monday).days // 7  # 相对本周的偏移
    idx = 11 + wk  # trend[11] 是本周
    if 0 <= idx <= 11:
        assert b["trend"][idx]["due"] >= 1


def test_done_requires_archived(org):
    """按时办结只认归档：提交"已完成"直归档（空销项链）→
    deadline 所在周 done>=1；未归档任务不计。"""
    si = _state["insp"]
    today = datetime.date.today()
    r = si.post(f"{SUP}/tasks", json={
        "category_id": _state["cat"],
        "title": f"S14办结{uuid.uuid4().hex[:4]}",
        "assign_date": "2026-11-18", "dept_ids": [_state["dept"]],
        "deadline": today.isoformat()}, timeout=15)
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    tid = next(t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
               .json()["tasks"] if t["code"] == code)
    # 空落实链：填报即生效（无审批步 → 直接 active）
    sa = _bs(AD)
    assert sa.post(f"{SUP}/tasks/{tid}/accept", json={
        "dept_id": _state["dept"], "executor": AD,
        "accept_criteria": "标准", "deadline": today.isoformat(),
        "feedback_freq": "每周"}, timeout=15).status_code == 200
    # 拨本周一生成填报，执行人报"已完成"（空填报链+空销项链
    # → 直接归档）
    monday = (today - datetime.timedelta(
        days=today.weekday())).isoformat()
    _state["admin"].post(f"{SUP}/_cycle",
                         json={"date": monday}, timeout=15)
    det = _bs(AD).get(f"{SUP}/tasks/{tid}", timeout=15).json()
    rid = (det.get("open_reports")
           or [det.get("current_report")])[0]["id"]
    sa2 = _bs(AD)
    r = sa2.post(f"{SUP}/reports/{rid}/submit", json={
        "report_status": "已完成", "progress_note": "done"},
        timeout=15)
    assert r.status_code == 200, r.text
    det = si.get(f"{SUP}/tasks/{tid}", timeout=15).json()
    assert det["stage"] == "archived"
    b = si.get(f"{SUP}/charts", timeout=15).json()
    idx = 11  # 本周
    assert b["trend"][idx]["due"] >= 1
    assert b["trend"][idx]["done"] >= 1
    dep = next(d for d in b["departments"]
               if d["dept_id"] == _state["dept"])
    assert dep["done"] >= 1


def test_excluded_not_in_charts(org):
    """included=false 任务不进任何图表口径。"""
    si = _state["insp"]
    # 申报任务 → 主要负责人批 included=false
    r = _bs(AD).post(f"{SUP}/tasks", json={
        "category_id": _state["cat_dec"],
        "title": f"S14不纳入{uuid.uuid4().hex[:4]}",
        "dept_ids": [_state["dept"]],
        "deadline": "2026-12-31"}, timeout=15)
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    tid = next(t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
               .json()["tasks"] if t["code"] == code)
    sa = _bs(AD)
    assert sa.post(f"{SUP}/tasks/{tid}/accept", json={
        "dept_id": _state["dept"], "executor": AD,
        "accept_criteria": "标准", "deadline": "2026-12-31",
        "feedback_freq": "每周"}, timeout=15).status_code == 200
    sp = _bs(PR)
    det = sp.get(f"{SUP}/tasks/{tid}", timeout=15).json()
    sid = next(s["id"] for s in det["steps"]
               if s["stage"] == "accept" and s["status"] == "active")
    assert sp.post(f"{SUP}/steps/{sid}", json={
        "action": "approve", "included": False},
        timeout=15).status_code == 200
    b = si.get(f"{SUP}/charts", timeout=15).json()
    ids = {i for d in b["due_days"] for i in d["task_ids"]}
    assert tid not in ids
    dep = next(d for d in b["departments"]
               if d["dept_id"] == _state["dept"])
    mine = [t for t in si.get(f"{SUP}/tasks", timeout=15)
            .json()["tasks"]
            if _state["dept"] in (t.get("dept_ids")
                                  or [t["dept_id"]])
            and t.get("included") is not False]
    assert dep["total"] == len(mine)


def test_charts_scope(org):
    """非本部门普通用户：图表只统计可见任务（看不到 S14 部）。"""
    so = _bs(OUT)
    b = so.get(f"{SUP}/charts", timeout=15).json()
    assert all(d["dept_id"] != _state["dept"]
               for d in b["departments"])


def test_panel_charts_section(org):
    """浏览器：图表区默认折叠；展开渲染 4 个图形 + 日历点日出任务。"""
    pw = sync_playwright().start()
    dsh = DshPage(pw)
    try:
        dsh.login(INSP, PW)
        dsh.page.goto(f"{ORIGIN}/services/platform/oauth_login",
                      wait_until="domcontentloaded")
        dsh.open_dsh(INSP)
        dsh.open_supervision_panel(INSP)
        page = dsh.page
        box = page.locator("[data-testid='sup-charts']")
        page.wait_for_selector("[data-testid='sup-charts']",
                               timeout=30_000)
        # 默认折叠：还没有 canvas
        assert box.locator("canvas").count() == 0
        box.locator("div").first.click()
        for sel in ("sup-chart-dept", "sup-chart-cat",
                    "sup-chart-trend", "sup-chart-cal"):
            page.wait_for_selector(f"[data-testid='{sel}']",
                                   timeout=30_000)
        assert box.locator("canvas").count() >= 3
        # 到期日历：点有任务的那一天 → 出任务清单（硬断言，
        # cell 不存在即失败）
        day_n = int(_state["deadline"][8:10])
        cell = page.locator(f"[data-testid='sup-cal-{day_n}']")
        assert cell.count() >= 1
        cell.first.click()
        page.wait_for_selector("[data-testid='sup-cal-list']",
                               timeout=15_000)
    finally:
        dsh.close()
        pw.stop()
