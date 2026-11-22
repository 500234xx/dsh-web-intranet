"""S3 周期填报：平台按周期生成填报待办、原地填报、逐级审批、逾期标记。

逐项验收：
- 到生成日（类别配置，默认周一）平台为生效任务生成本期填报；
  周期由平台跑，重启/重跑不重复（(task_id, period_start) 唯一）
- 执行人待办里出现本期填报；原地提交完成状态/完成情况/形象进度
- 状态选"延期"必须填延期情况
- 提交后按配置逐级审批（周月会：部门负责人 → 牵头领导）；
  退回带意见、可重提交
- 截止未提交标"未按时反馈"，督办专责可查
- 提交/审批只认 browser 会话；未登录拦
- 测试经 _cycle 钩子拨动时间（平台管理员专属）
"""

import uuid

import pytest
import requests

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, login, stack
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login

P = f"{ORIGIN}/services/supervision"
SUP = f"{P}/api/supervision"
PW = "s3-pass"
INSPECTOR = f"s3i{uuid.uuid4().hex[:4]}"
DADMIN = f"s3a{uuid.uuid4().hex[:4]}"
DHEAD = f"s3h{uuid.uuid4().hex[:4]}"
LEADER = f"s3l{uuid.uuid4().hex[:4]}"
ISSUER = f"s3u{uuid.uuid4().hex[:4]}"
EXEC = f"s3e{uuid.uuid4().hex[:4]}"
OUTSIDER = f"s3o{uuid.uuid4().hex[:4]}"
DEPT = f"S3测试部{uuid.uuid4().hex[:4]}"
# 周期锚定「下一个周一」：提交时间戳是真实墙钟（周期钩子只拨
# 服务端的今天），真实今天必须落在被拨周期内，否则按时提交也
# 会被判迟交——硬编码日期只在写测试那周成立。
import datetime as _dt


def _next_monday() -> str:
    today = _dt.date.today()
    days_ahead = 7 - today.weekday()  # 周一=0；今天周一 → 下周一
    return (today + _dt.timedelta(days=days_ahead)).isoformat()


def _d(base: str, offset: int) -> str:
    return (_dt.date.fromisoformat(base)
            + _dt.timedelta(days=offset)).isoformat()


MON = _next_monday()
FRI, SAT, MON2 = _d(MON, 4), _d(MON, 5), _d(MON, 7)

_state = {}


def _bsession(username):
    s, _ = login(username, PW)
    assert _browser_login(s).status_code == 200
    return s


def _cycle(s, date):
    r = s.post(f"{SUP}/_cycle", json={"date": date}, timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    return r.json()


def _detail(s, tid):
    r = s.get(f"{SUP}/tasks/{tid}", timeout=15)
    assert r.status_code == 200
    return r.json()


def _activate(sinsp, sdadmin, sleader, sissuer, dept_id, title):
    """建任务 → 落实 → 两级审批 → 生效，返回 task_id。"""
    r = sinsp.post(f"{SUP}/tasks", json={
        "category_id": _state["cat_id"],
        "assign_date": "2026-11-12", "title": title,
        "dept_id": dept_id, "issue_leader": ISSUER,
        "deadline": "2026-12-31",
    }, timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    code = r.json()["code"]
    tid = next(
        t["id"] for t in sdadmin.get(f"{SUP}/tasks", timeout=15)
        .json()["tasks"] if t["code"] == code)
    r = sdadmin.post(f"{SUP}/tasks/{tid}/accept", json={
        "executor": EXEC, "accept_criteria": "标准",
        "deadline": "2026-12-31", "feedback_freq": "每周五",
    }, timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    for s, sid in (
        (sleader, _detail(sdadmin, tid)["steps"][0]["id"]),
        (sissuer, _detail(sdadmin, tid)["steps"][1]["id"]),
    ):
        r = s.post(f"{SUP}/steps/{sid}",
                   json={"action": "approve"}, timeout=15)
        assert r.status_code == 200, f"{r.status_code} {r.text}"
    assert _detail(sdadmin, tid)["stage"] == "active"
    return tid


def _submit(se, rid, **kw):
    body = {
        "report_status": "推进中", "progress_note": "已完成 60%",
        "progress_pct": 60,
    }
    body.update(kw)
    return se.post(f"{SUP}/reports/{rid}/submit",
                   json=body, timeout=15)


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in (INSPECTOR, DADMIN, DHEAD, LEADER, ISSUER, EXEC, OUTSIDER):
        r = create_via_admin_page(sa, u, PW)
        assert r.status_code == 200, f"建号 {u}: {r.status_code}"
    _browser_login(sa)
    _state["admin"] = sa
    r = sa.post(f"{P}/api/admin/departments",
                json={"name": DEPT}, timeout=15)
    assert r.status_code == 201
    did = r.json()["id"]
    for role, user in (("admin", DADMIN), ("head", DHEAD),
                       ("leader", LEADER)):
        r = sa.put(f"{P}/api/admin/departments/{did}/roles",
                   json={role: user}, timeout=15)
        assert r.status_code == 200, f"{role}: {r.status_code}"
    r = sa.put(f"{P}/api/admin/org/inspectors",
               json={"usernames": [INSPECTOR]}, timeout=15)
    assert r.status_code == 200
    _state["inspector"] = _bsession(INSPECTOR)
    cats = _state["inspector"].get(
        f"{SUP}/categories", timeout=15).json()["categories"]
    _state["cat_id"] = next(
        c["id"] for c in cats if c["name"] == "周月会部署任务")
    # 任务走完整落实链到生效
    tid = _activate(_state["inspector"], _bsession(DADMIN),
                    _bsession(LEADER), _bsession(ISSUER), did,
                    "周例会部署：S3 填报任务")
    _state["task_id"] = tid
    return did


def test_cycle_generates_report(org):
    """生成日跑周期 → 生效任务得本期填报；重跑幂等不重复。"""
    r = _cycle(_state["admin"], MON)
    assert r["generated"] >= 1
    # 同一天再跑：唯一约束挡住，不重复生成
    r = _cycle(_state["admin"], MON)
    assert r["generated"] == 0
    d = _detail(_state["inspector"], _state["task_id"])
    rep = d["current_report"]
    assert rep["period_start"] == MON and rep["period_end"] == FRI
    assert rep["status"] == "open" and rep["held_by"] == EXEC
    _state["report_id"] = rep["id"]
    # 执行人待办里出现
    se = _bsession(EXEC)
    todos = se.get(f"{SUP}/todos", timeout=15).json()["todos"]
    assert any(
        t["kind"] == "report_fill" and t["report_id"] == rep["id"]
        for t in todos), todos


def test_delay_requires_note(org):
    """完成状态选"延期"必须填延期情况。"""
    se = _bsession(EXEC)
    r = _submit(se, _state["report_id"], report_status="延期")
    assert r.status_code == 400


def test_submit_starts_report_chain(org):
    """提交 → 按配置开审批链（部门负责人 → 牵头领导）。"""
    se = _bsession(EXEC)
    r = _submit(se, _state["report_id"])
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    assert r.json()["status"] == "flow"
    d = _detail(se, _state["task_id"])
    rep = d["current_report"]
    assert rep["status"] == "flow" and rep["held_by"] == DHEAD
    steps = [s for s in d["steps"] if s["stage"] == "report"]
    assert [s["role"] for s in steps] == ["dept_head", "lead_leader"]
    assert steps[0]["approver"] == DHEAD
    assert steps[0]["status"] == "active"
    _state["rstep1"], _state["rstep2"] = steps[0]["id"], steps[1]["id"]
    # 无关用户不能批
    so = _bsession(OUTSIDER)
    assert so.post(f"{SUP}/steps/{steps[0]['id']}",
                   json={"action": "approve"}, timeout=15).status_code == 403
    # 部门负责人待办里出现
    sh = _bsession(DHEAD)
    todos = sh.get(f"{SUP}/todos", timeout=15).json()["todos"]
    assert any(
        t["kind"] == "report_approve" and t["step_id"] == steps[0]["id"]
        for t in todos)


def test_approve_report_done(org):
    """逐级批完，填报 done，任务不再"在办"。"""
    sh = _bsession(DHEAD)
    r = sh.post(f"{SUP}/steps/{_state['rstep1']}",
                json={"action": "approve"}, timeout=15)
    assert r.status_code == 200
    sl = _bsession(LEADER)
    assert sl.post(f"{SUP}/steps/{_state['rstep2']}",
                   json={"action": "approve"},
                   timeout=15).status_code == 200
    rep = _detail(sl, _state["task_id"])["current_report"]
    assert rep["status"] == "done" and rep["held_by"] is None


def test_reject_and_resubmit(org):
    """退回带意见 → 执行人重提交（新一轮）→ 批完 done。"""
    _cycle(_state["admin"], MON2)
    tid = _state["task_id"]
    rep = _detail(_state["inspector"], tid)["current_report"]
    assert rep["period_start"] == MON2 and rep["status"] == "open"
    se = _bsession(EXEC)
    assert _submit(se, rep["id"]).status_code == 200
    sh = _bsession(DHEAD)
    steps = [s for s in _detail(sh, tid)["steps"]
             if s["stage"] == "report" and s["report_id"] == rep["id"]]
    # 退回必须带意见
    assert sh.post(f"{SUP}/steps/{steps[0]['id']}",
                   json={"action": "reject"},
                   timeout=15).status_code == 400
    assert sh.post(f"{SUP}/steps/{steps[0]['id']}",
                   json={"action": "reject", "comment": "进度写清楚"},
                   timeout=15).status_code == 200
    rep = _detail(sh, tid)["current_report"]
    assert rep["status"] == "open" and rep["held_by"] == EXEC
    # 重提交 → 新一轮
    assert _submit(se, rep["id"],
                   progress_note="已完成 70%，明细见附件").status_code == 200
    d = _detail(sh, tid)
    steps = [s for s in d["steps"]
             if s["stage"] == "report" and s["report_id"] == rep["id"]]
    assert {s["round"] for s in steps} == {1, 2}
    cur = [s for s in steps if s["round"] == 2]
    assert sh.post(f"{SUP}/steps/{cur[0]['id']}",
                   json={"action": "approve"},
                   timeout=15).status_code == 200
    sl = _bsession(LEADER)
    assert sl.post(f"{SUP}/steps/{cur[1]['id']}",
                   json={"action": "approve"},
                   timeout=15).status_code == 200
    assert _detail(sh, tid)["current_report"]["status"] == "done"


def test_late_marked_and_visible(org):
    """过了截止日还没提交 → late；督办专责能查到。"""
    # 再造一条生效任务，它这期不提交
    tid2 = _activate(_state["inspector"], _bsession(DADMIN),
                     _bsession(LEADER), _bsession(ISSUER), org,
                     "周例会部署：S3 逾期任务")
    # 拨回 11-16 给任务2补生成本期（任务1那期唯一约束不重复）
    _cycle(_state["admin"], MON)
    rep = _detail(_state["inspector"], tid2)["current_report"]
    assert rep["period_start"] == MON and rep["status"] == "open"
    # 拨到 11-21（周六，过了截止）：open 的标 late
    r = _cycle(_state["admin"], SAT)
    assert r["marked_late"] >= 1
    rep = _detail(_state["inspector"], tid2)["current_report"]
    assert rep["late"] is True
    # 专责按 late 过滤可见
    si = _state["inspector"]
    r = si.get(f"{SUP}/reports?late=1", timeout=15)
    assert r.status_code == 200
    assert any(
        rp["task_id"] == tid2 and rp["period_start"] == MON
        for rp in r.json()["reports"]), r.json()


def test_unauthenticated_blocked(org):
    """未登录打填报接口 → 拦。"""
    r = requests.get(f"{SUP}/reports", timeout=15, allow_redirects=False)
    assert r.status_code in (302, 401, 403)
    r = requests.post(f"{SUP}/reports/1/submit", json={},
                      timeout=15, allow_redirects=False)
    assert r.status_code in (302, 401, 403)
    # 周期钩子非管理员（普通用户）→ 403
    se = _bsession(EXEC)
    assert se.post(f"{SUP}/_cycle", json={"date": MON},
                   timeout=15).status_code == 403

WED, NEXT_SAT = _d(MON, 2), _d(MON, 12)


def test_catchup_missed_gen_day(org):
    """错过生成日（重启/停机）也会补：拨到周三跑周期，本周
    （周一生成日）这期照样生成，period_start 是周一。"""
    tid = _activate(_state["inspector"], _bsession(DADMIN),
                    _bsession(LEADER), _bsession(ISSUER), org,
                    "周例会部署：S3 补生成任务")
    r = _cycle(_state["admin"], WED)   # 周三，过了周一生成日
    assert r["generated"] >= 1
    rep = _detail(_state["inspector"], tid)["current_report"]
    assert rep["period_start"] == MON and rep["period_end"] == FRI
    assert rep["status"] == "open"


def test_old_period_still_fillable(org):
    """被退回的旧一期与新一期并存：详情 open_reports 两期都在，
    旧期还能补提交；审批步骤按期次隔离不串。"""
    si = _state["inspector"]
    tid = _activate(si, _bsession(DADMIN), _bsession(LEADER),
                    _bsession(ISSUER), org, "周例会部署：S3 多期任务")
    _cycle(_state["admin"], MON)
    se = _bsession(EXEC)
    d = _detail(si, tid)
    old_rep = d["current_report"]
    assert _submit(se, old_rep["id"]).status_code == 200
    sh = _bsession(DHEAD)
    st = next(s for s in _detail(sh, tid)["steps"]
              if s["stage"] == "report" and s["status"] == "active")
    assert sh.post(f"{SUP}/steps/{st['id']}", json={
        "action": "reject", "comment": "补材料"}, timeout=15
    ).status_code == 200
    # 下一周生成新期：旧 open 与新 open 并存
    _cycle(_state["admin"], MON2)
    d = _detail(si, tid)
    open_ids = {r["id"] for r in d["open_reports"]}
    assert len(d["open_reports"]) == 2, d["open_reports"]
    assert old_rep["id"] in open_ids
    # 旧期还能提交（新一轮步骤挂旧期 report_id）
    assert _submit(se, old_rep["id"]).status_code == 200
    d = _detail(si, tid)
    new_rep = next(r for r in d["open_reports"]
                   if r["id"] != old_rep["id"])
    old_steps = [s for s in d["steps"]
                 if s["stage"] == "report"
                 and s["report_id"] == old_rep["id"]
                 and s["status"] == "active"]
    assert old_steps and all(
        s["report_id"] == old_rep["id"] for s in old_steps)
    assert new_rep["status"] == "open"


def test_ontime_submit_reject_not_late(org):
    """按时提交后被退回：周期把填报置回 open，但它不该被标
    late（提交过的不算未按时反馈）。"""
    si = _state["inspector"]
    tid = _activate(si, _bsession(DADMIN), _bsession(LEADER),
                    _bsession(ISSUER), org, "周例会部署：S3 误标任务")
    _cycle(_state["admin"], MON)
    se = _bsession(EXEC)
    rep = _detail(si, tid)["current_report"]
    assert _submit(se, rep["id"]).status_code == 200  # 截止前提交
    sh = _bsession(DHEAD)
    st = next(s for s in _detail(sh, tid)["steps"]
              if s["stage"] == "report" and s["status"] == "active")
    assert sh.post(f"{SUP}/steps/{st['id']}", json={
        "action": "reject", "comment": "重写"}, timeout=15
    ).status_code == 200
    # 拨过截止日跑周期：这条提交过的填报不得标 late
    _cycle(_state["admin"], NEXT_SAT)
    rep = next(r for r in _detail(si, tid)["open_reports"]
               if r["id"] == rep["id"])
    assert rep["late"] is False, "按时提交被退回误标 late"


def test_progress_pct_must_be_number(org):
    """形象进度非数字 → 400，不是 500 入库。"""
    si = _state["inspector"]
    tid = _activate(si, _bsession(DADMIN), _bsession(LEADER),
                    _bsession(ISSUER), org, "周例会部署：S3 进度校验")
    _cycle(_state["admin"], "2026-11-30")   # 新的一周生成新期
    se = _bsession(EXEC)
    rep = _detail(si, tid)["current_report"]
    r = _submit(se, rep["id"], progress_pct="abc")
    assert r.status_code == 400, f"{r.status_code} {r.text}"
    # 合法数字仍收
    assert _submit(se, rep["id"], progress_pct=55).status_code == 200
