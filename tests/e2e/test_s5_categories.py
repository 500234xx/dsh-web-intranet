"""S5 类别配置：专责自建类别、字段/来源/周期/步骤/评分全配置。

逐项验收：
- 新建类别后出现在类别列表（页面区块随之出现）
- 字段显隐/必填、来源勾选经接口保存并生效（流程必需字段不能关）
- 手工新建受 sources 控制；必填字段在建单时强制
- 各环节步骤（角色+审批/查阅+顺序）按类别配置流转
- 填报周期可多个（这里验 weekly 自定义审批链）
- 修改配置只影响之后开始的环节
- 停用后不能新建、历史可查；非专责接口层被拒
- 新类别全程：建任务 → 落实 → 填报 → 完成归档
"""

import uuid

import pytest
import requests

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, login, stack
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login

P = f"{ORIGIN}/services/supervision"
SUP = f"{P}/api/supervision"
PW = "s5-pass"
INSPECTOR = f"s5i{uuid.uuid4().hex[:4]}"
DADMIN = f"s5a{uuid.uuid4().hex[:4]}"
DHEAD = f"s5h{uuid.uuid4().hex[:4]}"
LEADER = f"s5l{uuid.uuid4().hex[:4]}"
ISSUER = f"s5u{uuid.uuid4().hex[:4]}"
PRINCIPAL = f"s5p{uuid.uuid4().hex[:4]}"
EXEC = f"s5e{uuid.uuid4().hex[:4]}"
OUTSIDER = f"s5o{uuid.uuid4().hex[:4]}"
DEPT = f"S5测试部{uuid.uuid4().hex[:4]}"
CODE = f"T{uuid.uuid4().hex[:4].upper()}"
CAT_NAME = f"S5自定义类别{uuid.uuid4().hex[:4]}"
MON = "2026-11-16"

_state = {}


def _bsession(u):
    s, _ = login(u, PW)
    assert _browser_login(s).status_code == 200
    return s


def _cat_cfg(**kw):
    cfg = {
        "columns": ["交办时间", "任务内容", "牵头领导", "责任部门",
                    "完成时限", "完成情况", "完成状态"],  # 关掉了"备注"
        "required": ["任务内容", "责任部门", "完成时限",
                     "完成状态", "交办时间"],  # 交办时间也必填
        "sources": ["manual"],
        "classify": [],
        "accept": {"steps": [{"role": "dept_head", "kind": "approve"}]},
        "report": {"periods": [{
            "period": "weekly", "gen_day": 1, "due_day": 5,
            "steps": [{"role": "dept_head", "kind": "approve"}],
        }]},
        "completion": {
            "steps": [
                {"role": "lead_leader", "kind": "approve"},
                {"role": "principal", "kind": "read"},
            ],
            "score": True,
        },
        "change": {"steps": []},
    }
    cfg.update(kw)
    return cfg


def _detail(s, tid):
    r = s.get(f"{SUP}/tasks/{tid}", timeout=15)
    assert r.status_code == 200
    return r.json()


def _steps(s, tid, stage):
    return [x for x in _detail(s, tid)["steps"] if x["stage"] == stage]


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in (INSPECTOR, DADMIN, DHEAD, LEADER, ISSUER,
              PRINCIPAL, EXEC, OUTSIDER):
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
        assert sa.put(f"{P}/api/admin/departments/{did}/roles",
                      json={role: user},
                      timeout=15).status_code == 200
    assert sa.put(f"{P}/api/admin/org/principal",
                  json={"username": PRINCIPAL},
                  timeout=15).status_code == 200
    assert sa.put(f"{P}/api/admin/org/inspectors",
                  json={"usernames": [INSPECTOR]},
                  timeout=15).status_code == 200
    _state["inspector"] = _bsession(INSPECTOR)
    return did


def test_create_category(org):
    """专责新建类别：名称+前缀+配置入库，列表随即可见。"""
    si = _state["inspector"]
    r = si.post(f"{SUP}/categories",
                json={"name": CAT_NAME, "code": CODE,
                      "config": _cat_cfg()}, timeout=15)
    assert r.status_code == 201, f"{r.status_code} {r.text}"
    _state["cat_id"] = r.json()["id"]
    cats = si.get(f"{SUP}/categories", timeout=15).json()["categories"]
    cat = next(c for c in cats if c["name"] == CAT_NAME)
    assert cat["enabled"] is True
    assert cat["config"]["completion"]["score"] is True


def test_category_validation_and_acl(org):
    """配置校验 + 权限：非专责 403、重复名 409、关必填字段 400。"""
    si = _state["inspector"]
    so = _bsession(OUTSIDER)
    assert so.post(f"{SUP}/categories",
                   json={"name": "x", "code": "X1"},
                   timeout=15).status_code == 403
    assert si.post(f"{SUP}/categories",
                   json={"name": CAT_NAME, "code": "X2"},
                   timeout=15).status_code == 409
    # 把流程必需字段从 columns 里拿掉 → 400
    bad = _cat_cfg(columns=["任务内容", "责任部门",
                            "完成时限", "完成状态", "备注"])
    bad["columns"] = ["任务内容", "责任部门", "完成时限", "备注"]
    r = si.post(f"{SUP}/categories",
                json={"name": "坏配置", "code": "BAD1", "config": bad},
                timeout=15)
    assert r.status_code == 400


def test_manual_source_and_required(org):
    """sources 无 manual → 建单拒；必填字段（交办时间）缺 → 400。"""
    si = _state["inspector"]
    cid = _state["cat_id"]
    body = {
        "category_id": cid, "title": "S5 任务",
        "dept_id": org, "issue_leader": ISSUER,
        "deadline": "2026-12-31",
    }
    # 缺必填"交办时间"
    r = si.post(f"{SUP}/tasks", json=body, timeout=15)
    assert r.status_code == 400, r.text
    r = si.post(f"{SUP}/tasks",
                json={**body, "assign_date": "2026-11-16"},
                timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    _state["tid"] = None
    code = r.json()["code"]
    assert code.startswith(f"{CODE}-"), code
    sd = _bsession(DADMIN)
    tid = next(t["id"] for t in sd.get(f"{SUP}/tasks", timeout=15)
               .json()["tasks"] if t["code"] == code)
    _state["tid"] = tid
    # 关掉 manual → 再建被拒
    r = si.patch(f"{SUP}/categories/{cid}",
                 json={"config": _cat_cfg(sources=["upload"])},
                 timeout=15)
    assert r.status_code == 200
    r = si.post(f"{SUP}/tasks",
                json={**body, "assign_date": "2026-11-16"},
                timeout=15)
    assert r.status_code == 400
    # 恢复
    assert si.patch(f"{SUP}/categories/{cid}",
                    json={"config": _cat_cfg()},
                    timeout=15).status_code == 200


def test_own_accept_chain(org):
    """落实按本类配置：只有部门负责人一步审批（不是 ZYH 的两步）。"""
    tid = _state["tid"]
    sd = _bsession(DADMIN)
    r = sd.post(f"{SUP}/tasks/{tid}/accept", json={
        "executor": EXEC, "accept_criteria": "标准",
        "deadline": "2026-12-31", "feedback_freq": "每周五",
    }, timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    steps = _steps(sd, tid, "accept")
    assert len(steps) == 1 and steps[0]["approver"] == DHEAD
    assert _bsession(DHEAD).post(
        f"{SUP}/steps/{steps[0]['id']}",
        json={"action": "approve"}, timeout=15).status_code == 200
    assert _detail(sd, tid)["stage"] == "active"


def test_own_report_and_completion(org):
    """填报（dept_head 单步审批）→ 已完成 → 销项
    （lead_leader 审批 + principal 查阅 + 评分）→ 归档。"""
    tid = _state["tid"]
    _state["admin"].post(f"{SUP}/_cycle",
                         json={"date": MON}, timeout=15)
    rep = _detail(_state["inspector"], tid)["current_report"]
    assert rep["status"] == "open"
    se = _bsession(EXEC)
    assert se.post(f"{SUP}/reports/{rep['id']}/submit", json={
        "report_status": "已完成", "progress_note": "完成",
        "progress_pct": 100,
    }, timeout=15).status_code == 200
    steps = [s for s in _steps(se, tid, "report")
             if s["report_id"] == rep["id"]]
    assert len(steps) == 1 and steps[0]["approver"] == DHEAD
    assert _bsession(DHEAD).post(
        f"{SUP}/steps/{steps[0]['id']}",
        json={"action": "approve"}, timeout=15).status_code == 200
    # 销项：lead_leader 审批（评分）+ principal 查阅
    comp = _steps(se, tid, "completion")
    appr = next(s for s in comp if s["kind"] == "approve")
    rd = next(s for s in comp if s["kind"] == "read")
    assert appr["approver"] == LEADER
    assert rd["approver"] == PRINCIPAL
    # 评分必填
    sl = _bsession(LEADER)
    assert sl.post(f"{SUP}/steps/{appr['id']}",
                   json={"action": "approve"},
                   timeout=15).status_code == 400
    assert sl.post(f"{SUP}/steps/{appr['id']}",
                   json={"action": "approve", "score": "良好"},
                   timeout=15).status_code == 200
    d = _detail(sl, tid)
    assert d["stage"] == "archived" and d["score"] == "良好"


def test_config_change_only_affects_new(org):
    """改配置只影响之后开始的环节：改 accept 链后新任务按新链走。"""
    si = _state["inspector"]
    cid = _state["cat_id"]
    cfg = _cat_cfg()
    cfg["accept"] = {"steps": [{"role": "issue_leader",
                              "kind": "approve"}]}
    assert si.patch(f"{SUP}/categories/{cid}",
                    json={"config": cfg}, timeout=15).status_code == 200
    r = si.post(f"{SUP}/tasks", json={
        "category_id": cid, "title": "S5 新配置任务",
        "dept_id": org, "issue_leader": ISSUER,
        "assign_date": "2026-11-17", "deadline": "2026-12-31",
    }, timeout=15)
    assert r.status_code == 200
    code = r.json()["code"]
    sd = _bsession(DADMIN)
    tid = next(t["id"] for t in sd.get(f"{SUP}/tasks", timeout=15)
               .json()["tasks"] if t["code"] == code)
    assert sd.post(f"{SUP}/tasks/{tid}/accept", json={
        "executor": EXEC, "accept_criteria": "标准",
        "deadline": "2026-12-31", "feedback_freq": "每周五",
    }, timeout=15).status_code == 200
    steps = _steps(sd, tid, "accept")
    assert len(steps) == 1 and steps[0]["approver"] == ISSUER
    # 恢复原配置
    assert si.patch(f"{SUP}/categories/{cid}",
                    json={"config": _cat_cfg()},
                    timeout=15).status_code == 200


def test_config_validation_bounds(org):
    """审查#62：畸形/越界配置全部 400 而不是 500。"""
    si = _state["inspector"]

    def _post(cfg, code):
        return si.post(
            f"{SUP}/categories",
            json={"name": f"坏{code}", "code": code, "config": cfg},
            timeout=15,
        ).status_code

    # weekly 的 gen_day 限 1..7；due_day 不早于 gen_day
    bad = _cat_cfg()
    bad["report"] = {"periods": [{
        "period": "weekly", "gen_day": 9, "due_day": 5, "steps": []}]}
    assert _post(bad, "BV1") == 400
    bad["report"]["periods"][0].update({"gen_day": 5, "due_day": 1})
    assert _post(bad, "BV2") == 400
    # 重复 period kind
    bad = _cat_cfg()
    bad["report"]["periods"].append(
        {"period": "weekly", "gen_day": 2, "due_day": 4, "steps": []})
    assert _post(bad, "BV3") == 400
    # 空 periods
    bad = _cat_cfg()
    bad["report"] = {"periods": []}
    assert _post(bad, "BV4") == 400
    # steps 元素非 dict → 400 而不是 500
    bad = _cat_cfg()
    bad["accept"] = {"steps": ["dept_head"]}
    assert _post(bad, "BV5") == 400
    # score 开了却没有审批步
    bad = _cat_cfg()
    bad["completion"] = {"steps": [], "score": True}
    assert _post(bad, "BV6") == 400


def test_inflight_accept_snapshot(org):
    """审查#62：建单快照 accept 链——改配置后在途任务仍走旧链。"""
    si = _state["inspector"]
    cid = _state["cat_id"]
    r = si.post(f"{SUP}/tasks", json={
        "category_id": cid, "title": "S5 快照任务", "dept_id": org,
        "assign_date": "2026-11-17", "deadline": "2026-12-31",
    }, timeout=15)
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    sd = _bsession(DADMIN)
    tid = next(t["id"] for t in sd.get(f"{SUP}/tasks", timeout=15)
               .json()["tasks"] if t["code"] == code)
    cfg = _cat_cfg()
    cfg["accept"] = {"steps": [{"role": "issue_leader",
                              "kind": "approve"}]}
    assert si.patch(f"{SUP}/categories/{cid}",
                    json={"config": cfg}, timeout=15).status_code == 200
    try:
        assert sd.post(f"{SUP}/tasks/{tid}/accept", json={
            "executor": EXEC, "accept_criteria": "标准",
            "deadline": "2026-12-31", "feedback_freq": "每周五",
        }, timeout=15).status_code == 200
        steps = _steps(sd, tid, "accept")
        assert len(steps) == 1 and steps[0]["approver"] == DHEAD
    finally:
        assert si.patch(f"{SUP}/categories/{cid}",
                        json={"config": _cat_cfg()},
                        timeout=15).status_code == 200


def test_multi_period_open_reports(org):
    """审查#62：多周期同时 open——详情带出全部未结填报各自可提交。"""
    si = _state["inspector"]
    cid = _state["cat_id"]
    cfg = _cat_cfg()
    cfg["report"] = {"periods": [
        {"period": "weekly", "gen_day": 1, "due_day": 5,
         "steps": [{"role": "dept_head", "kind": "approve"}]},
        {"period": "monthly", "gen_day": 16, "due_day": 25,
         "steps": [{"role": "dept_head", "kind": "approve"}]},
    ]}
    assert si.patch(f"{SUP}/categories/{cid}",
                    json={"config": cfg}, timeout=15).status_code == 200
    try:
        r = si.post(f"{SUP}/tasks", json={
            "category_id": cid, "title": "S5 多周期任务", "dept_id": org,
            "assign_date": "2026-11-16", "deadline": "2026-12-31",
        }, timeout=15)
        assert r.status_code == 200, r.text
        code = r.json()["code"]
        sd = _bsession(DADMIN)
        tid = next(t["id"] for t in sd.get(f"{SUP}/tasks", timeout=15)
                   .json()["tasks"] if t["code"] == code)
        assert sd.post(f"{SUP}/tasks/{tid}/accept", json={
            "executor": EXEC, "accept_criteria": "标准",
            "deadline": "2026-12-31", "feedback_freq": "每周五",
        }, timeout=15).status_code == 200
        st = _steps(sd, tid, "accept")[0]
        assert _bsession(DHEAD).post(
            f"{SUP}/steps/{st['id']}", json={"action": "approve"},
            timeout=15).status_code == 200
        _state["admin"].post(f"{SUP}/_cycle",
                             json={"date": MON}, timeout=15)
        d = _detail(si, tid)
        kinds = sorted(x["period_kind"] for x in d["open_reports"])
        assert kinds == ["monthly", "weekly"], d["open_reports"]
        se = _bsession(EXEC)
        rep = next(x for x in d["open_reports"]
                   if x["period_kind"] == "monthly")
        assert se.post(f"{SUP}/reports/{rep['id']}/submit", json={
            "report_status": "推进中", "progress_note": "进展",
        }, timeout=15).status_code == 200
        d2 = _detail(si, tid)
        # 月报在审批中、周报仍 open 可填——两期并行互不吞
        assert any(x["period_kind"] == "weekly" and
                   x["status"] == "open" for x in d2["open_reports"])
    finally:
        assert si.patch(f"{SUP}/categories/{cid}",
                        json={"config": _cat_cfg()},
                        timeout=15).status_code == 200


def test_disable_category(org):
    """停用 → 不能新建、历史任务仍可见。"""
    si = _state["inspector"]
    cid = _state["cat_id"]
    assert si.patch(f"{SUP}/categories/{cid}",
                    json={"enabled": False},
                    timeout=15).status_code == 200
    r = si.post(f"{SUP}/tasks", json={
        "category_id": cid, "title": "x", "dept_id": org,
        "assign_date": "2026-11-17", "deadline": "2026-12-31",
    }, timeout=15)
    assert r.status_code == 400
    # 历史任务仍可见
    assert _detail(si, _state["tid"])["id"] == _state["tid"]
    cats = si.get(f"{SUP}/categories", timeout=15).json()["categories"]
    cat = next(c for c in cats if c["id"] == cid)
    assert cat["enabled"] is False


def test_unauthenticated(org):
    r = requests.post(f"{SUP}/categories", json={"name": "x"},
                      timeout=15, allow_redirects=False)
    assert r.status_code in (302, 401, 403)
