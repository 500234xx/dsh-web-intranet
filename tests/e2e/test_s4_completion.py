"""S4 完成销项：填报"已完成"过审 → 销项审批 + 评分 + 查阅。

逐项验收：
- 填报"已完成"并通过周期审批 → 进销项环节（配置：下达领导审批、
  主要负责人查阅）
- 配置评分时审批人必须选档（优秀/良好/合格/未完成）；不评分则
  不需要
- 通过 → 任务归档不再生成填报期，仍可查看
- "未完成" → 回推进中，下周期继续填报
- 查阅步进对方"待阅"不卡流程，阅后消失
- 评分/审批只认 browser 会话
"""

import subprocess
import uuid

import pytest
import requests

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, login, stack, wait_spawned
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login

P = f"{ORIGIN}/services/supervision"
SUP = f"{P}/api/supervision"
PLUGIN_API = "api/dsh-web-supervision"
PW = "s4-pass"
INSPECTOR = f"s4i{uuid.uuid4().hex[:4]}"
DADMIN = f"s4a{uuid.uuid4().hex[:4]}"
DHEAD = f"s4h{uuid.uuid4().hex[:4]}"
LEADER = f"s4l{uuid.uuid4().hex[:4]}"
ISSUER = f"s4u{uuid.uuid4().hex[:4]}"
PRINCIPAL = f"s4p{uuid.uuid4().hex[:4]}"
EXEC = f"s4e{uuid.uuid4().hex[:4]}"
DEPT = f"S4测试部{uuid.uuid4().hex[:4]}"
MON, MON2 = "2026-11-16", "2026-11-23"

_state = {}


def _psql(sql):
    """直接改库：测试-only 配置调整（无管理端点时用）。"""
    subprocess.run(
        [
            "docker", "exec", "dsh-web-platform-db-1",
            "psql", "-U", "platform", "-d", "platform", "-c", sql,
        ],
        check=True, capture_output=True, text=True,
    )


def _bsession(username):
    s, _ = login(username, PW)
    assert _browser_login(s).status_code == 200
    return s


def _cycle(date):
    r = _state["admin"].post(f"{SUP}/_cycle",
                             json={"date": date}, timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    return r.json()


def _detail(s, tid):
    r = s.get(f"{SUP}/tasks/{tid}", timeout=15)
    assert r.status_code == 200
    return r.json()


def _todos(s):
    return s.get(f"{SUP}/todos", timeout=15).json()["todos"]


def _steps(s, tid, stage=None):
    d = _detail(s, tid)
    return [x for x in d["steps"] if stage is None or x["stage"] == stage]


def _activate(dept_id, title):
    """建任务 → 落实 → 两级审批 → 生效。"""
    si = _state["inspector"]
    r = si.post(f"{SUP}/tasks", json={
        "category_id": _state["cat_id"], "assign_date": "2026-11-12",
        "title": title, "dept_id": dept_id,
        "issue_leader": ISSUER, "deadline": "2026-12-31",
    }, timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    code = r.json()["code"]
    sd = _bsession(DADMIN)
    tid = next(
        t["id"] for t in sd.get(f"{SUP}/tasks", timeout=15)
        .json()["tasks"] if t["code"] == code)
    assert sd.post(f"{SUP}/tasks/{tid}/accept", json={
        "executor": EXEC, "accept_criteria": "标准",
        "deadline": "2026-12-31", "feedback_freq": "每周五",
    }, timeout=15).status_code == 200
    steps = _steps(sd, tid, "accept")
    assert _bsession(LEADER).post(
        f"{SUP}/steps/{steps[0]['id']}",
        json={"action": "approve"}, timeout=15).status_code == 200
    assert _bsession(ISSUER).post(
        f"{SUP}/steps/{steps[1]['id']}",
        json={"action": "approve"}, timeout=15).status_code == 200
    assert _detail(sd, tid)["stage"] == "active"
    return tid


def _report_done(tid, report_status="已完成"):
    """本期填报提交 + 周期审批链批完，返回 report_id。"""
    _cycle(MON)
    rep = _detail(_state["inspector"], tid)["current_report"]
    assert rep["period_start"] == MON and rep["status"] == "open"
    se = _bsession(EXEC)
    r = se.post(f"{SUP}/reports/{rep['id']}/submit", json={
        "report_status": report_status, "progress_note": "全部完成",
        "progress_pct": 100,
    }, timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    steps = _steps(se, tid, "report")
    cur = [s for s in steps if s["report_id"] == rep["id"]]
    assert _bsession(DHEAD).post(
        f"{SUP}/steps/{cur[0]['id']}",
        json={"action": "approve"}, timeout=15).status_code == 200
    assert _bsession(LEADER).post(
        f"{SUP}/steps/{cur[1]['id']}",
        json={"action": "approve"}, timeout=15).status_code == 200
    return rep["id"]


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in (INSPECTOR, DADMIN, DHEAD, LEADER, ISSUER,
              PRINCIPAL, EXEC):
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
    assert sa.put(f"{P}/api/admin/org/principal",
                  json={"username": PRINCIPAL},
                  timeout=15).status_code == 200
    assert sa.put(f"{P}/api/admin/org/inspectors",
                  json={"usernames": [INSPECTOR]},
                  timeout=15).status_code == 200
    _state["inspector"] = _bsession(INSPECTOR)
    cats = _state["inspector"].get(
        f"{SUP}/categories", timeout=15).json()["categories"]
    cat = next(c for c in cats if c["name"] == "周月会部署任务")
    _state["cat_id"] = cat["id"]
    # 上一轮的注入可能还在：先把销项链拨回 spec 形态再断言
    _psql(
        "UPDATE sup_categories SET config = jsonb_set(config::jsonb,"
        " '{completion,steps}',"
        " '[{\"role\": \"issue_leader\", \"kind\": \"approve\"}]'"
        "::jsonb)::text WHERE code = 'ZYH'"
    )
    cat = next(c for c in _state["inspector"].get(
        f"{SUP}/categories", timeout=15).json()["categories"]
        if c["name"] == "周月会部署任务")
    # 销项配置：下达领导审批 + 评分（按 spec 预置表）
    assert cat["config"]["completion"]["score"] is True
    steps_cfg = cat["config"]["completion"]["steps"]
    assert {"role": "issue_leader", "kind": "approve"} in steps_cfg
    assert not any(x.get("kind") == "read" for x in steps_cfg)
    # 查阅步流程覆盖：预置表不带 read，测试临时加"主要负责人查阅"
    _psql(
        "UPDATE sup_categories SET config = jsonb_set(config::jsonb,"
        " '{completion,steps}', (config::jsonb->'completion'->'steps')"
        " || '[{\"role\": \"principal\", \"kind\": \"read\"}]'"
        "::jsonb)::text WHERE code = 'ZYH'"
    )
    yield did
    # 恢复 spec 形态，不污染共享库
    _psql(
        "UPDATE sup_categories SET config = jsonb_set(config::jsonb,"
        " '{completion,steps}',"
        " '[{\"role\": \"issue_leader\", \"kind\": \"approve\"}]'"
        "::jsonb)::text WHERE code = 'ZYH'"
    )


def test_completion_spawns_after_report_done(org):
    """填报"已完成"过审 → 生成销项步骤（审批+查阅）。"""
    tid = _activate(org, "周例会部署：S4 销项任务")
    rid = _report_done(tid)
    steps = _steps(_state["inspector"], tid, "completion")
    assert len(steps) == 2, steps
    approve = next(s for s in steps if s["kind"] == "approve")
    read = next(s for s in steps if s["kind"] == "read")
    assert approve["approver"] == ISSUER and approve["status"] == "active"
    assert read["approver"] == PRINCIPAL and read["status"] == "active"
    assert read["report_id"] == rid
    _state["tid"] = tid
    _state["approve_step"] = approve["id"]
    _state["read_step"] = read["id"]
    # 查阅进主要负责人的待阅，不进待办
    todos = _todos(_bsession(PRINCIPAL))
    assert any(t["kind"] == "read" and t["step_id"] == read["id"]
               for t in todos), todos


def test_score_required_on_approve(org):
    """销项审批必须给评分档。"""
    su = _bsession(ISSUER)
    r = su.post(f"{SUP}/steps/{_state['approve_step']}",
                json={"action": "approve"}, timeout=15)
    assert r.status_code == 400
    r = su.post(f"{SUP}/steps/{_state['approve_step']}",
                json={"action": "approve", "score": "还行"},
                timeout=15)
    assert r.status_code == 400


def test_read_step_doesnt_block(org):
    """查阅步不卡流程：审批先批完任务照常归档；阅后待阅消失。"""
    tid = _state["tid"]
    # 先归档（查阅步还没阅——证明不卡流程）
    su = _bsession(ISSUER)
    r = su.post(f"{SUP}/steps/{_state['approve_step']}",
                json={"action": "approve", "score": "优秀"},
                timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    d = _detail(su, tid)
    assert d["stage"] == "archived" and d["status"] == "已完成"
    assert d["score"] == "优秀"
    # 主要负责人仍可阅
    sp = _bsession(PRINCIPAL)
    r = sp.post(f"{SUP}/steps/{_state['read_step']}",
                json={"action": "read"}, timeout=15)
    assert r.status_code == 200
    assert not any(t["step_id"] == _state["read_step"]
                   for t in _todos(sp))
    # 查阅步不能 approve/reject
    sp2_step = _state["read_step"]
    r = sp.post(f"{SUP}/steps/{sp2_step}",
                json={"action": "approve"}, timeout=15)
    assert r.status_code in (400, 409)


def test_archived_task_no_new_report(org):
    """归档任务不再生成填报期，但仍可查看。"""
    tid = _state["tid"]
    before = _detail(_state["inspector"], tid)
    _cycle(MON2)
    after = _detail(_state["inspector"], tid)
    reps = _state["inspector"].get(
        f"{SUP}/reports?task_id={tid}", timeout=15).json()["reports"]
    assert len(reps) == 1, reps  # 只有 11-16 那一期
    assert after["stage"] == "archived"


def test_unfinished_back_to_active(org):
    """评"未完成" → 任务回推进中，下周期继续生成填报。"""
    tid = _activate(org, "周例会部署：S4 未完成")
    _report_done(tid)
    steps = _steps(_state["inspector"], tid, "completion")
    approve = next(s for s in steps if s["kind"] == "approve")
    su = _bsession(ISSUER)
    r = su.post(f"{SUP}/steps/{approve['id']}",
                json={"action": "approve", "score": "未完成"},
                timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    d = _detail(su, tid)
    assert d["stage"] == "active" and d["status"] == "推进中"
    assert d["score"] == "未完成"
    # 下周期照常生成填报
    _cycle(MON2)
    rep = _detail(su, tid)["current_report"]
    assert rep["period_start"] == MON2 and rep["status"] == "open"


def test_write_requires_browser(org):
    """评分/审批经实例身份发起 → 平台 403。"""
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    r = s.post(
        f"{ORIGIN}/user/{ADMIN}/{PLUGIN_API}/step?id=1",
        json={"action": "approve", "score": "优秀"}, timeout=15)
    assert r.status_code == 403
    r = requests.get(f"{SUP}/reports", timeout=15,
                     allow_redirects=False)
    assert r.status_code in (302, 401, 403)
