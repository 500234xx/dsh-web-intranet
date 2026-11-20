"""S17 填报质量检测和考核。

逐项验收：
- 提交填报后平台后端调模型质检（假模型按材料判定）；
  结果含 有无问题/类别/诊断意见
- 有问题的填报进专责"需要关注"；执行人/审批人详情
  不带 checks
- 检测失败（下游 500）提交照常成功
- 专责可发起考核（说明+佐证文件）；预置空链录入即归档；
  配了审批链的走步骤审批
"""

import uuid

import pytest
import requests

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, login, stack
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login

P = f"{ORIGIN}/services/supervision"
SUP = f"{P}/api/supervision"
PW = "s17-pass"
INSP = f"s17i{uuid.uuid4().hex[:4]}"
AD, HD, LD, EX = (
    f"s17{r}{uuid.uuid4().hex[:3]}" for r in ("a", "h", "l", "e"))
DEPT = f"S17部{uuid.uuid4().hex[:3]}"

_state = {}


def _bs(u):
    s, _ = login(u, PW)
    assert _browser_login(s).status_code == 200
    return s


def _cat(si, suffix, assess_steps=None):
    r = si.post(f"{SUP}/categories", json={
        "name": f"S17类{suffix}{uuid.uuid4().hex[:3]}",
        "code": f"Q{suffix}{uuid.uuid4().hex[:3].upper()}",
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
            **({"assess": {"steps": assess_steps}}
               if assess_steps is not None else {}),
        }}, timeout=15)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _task(si, cat, did, tag):
    r = si.post(f"{SUP}/tasks", json={
        "category_id": cat,
        "title": f"S17{tag}{uuid.uuid4().hex[:4]}",
        "assign_date": "2026-11-18", "dept_ids": [did],
        "lead_leader": LD, "deadline": "2026-12-31"}, timeout=15)
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    tid = next(
        t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
        .json()["tasks"] if t["code"] == code)
    r = _bs(AD).post(f"{SUP}/tasks/{tid}/accept", json={
        "dept_id": did, "executor": EX,
        "accept_criteria": "x", "deadline": "2026-12-31",
        "feedback_freq": "每周"}, timeout=15)
    assert r.status_code == 200, r.text
    return tid


def _report_id(se, tid):
    d = se.get(f"{SUP}/tasks/{tid}", timeout=15).json()
    return d["open_reports"][0]["id"]


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in (INSP, AD, HD, LD, EX):
        assert create_via_admin_page(sa, u, PW).status_code == 200
    _browser_login(sa)
    r = sa.post(f"{P}/api/admin/departments",
                json={"name": DEPT}, timeout=15)
    did = r.json()["id"]
    for role, user in (("admin", AD), ("head", HD), ("leader", LD)):
        assert sa.put(f"{P}/api/admin/departments/{did}/roles",
                      json={role: user}, timeout=15).status_code == 200
    assert sa.put(f"{P}/api/admin/org/inspectors",
                  json={"usernames": [INSP]}, timeout=15).status_code == 200
    _state["dept"] = did
    _state["admin"] = sa
    si = _bs(INSP)
    _state["insp"] = si
    _state["cat"] = _cat(si, "A")
    _state["cat2"] = _cat(si, "B", assess_steps=[
        {"role": "lead_leader", "kind": "approve"}])
    _state["tid"] = _task(si, _state["cat"], did, "任务")
    # 拨周一生成填报
    r = sa.post(f"{SUP}/_cycle", json={"date": "2026-11-23"},
                timeout=15)
    assert r.status_code == 200
    return did


def test_bad_report_flagged(org):
    """空话填报：假模型判有问题 → 检查记录 + 专责需要关注。"""
    se = _bs(EX)
    rid = _report_id(se, _state["tid"])
    r = se.post(f"{SUP}/reports/{rid}/submit", json={
        "report_status": "推进中",
        "progress_note": "BADREPORT 持续推进各项工作落实",
        "progress_pct": 50}, timeout=30)
    assert r.status_code == 200, r.text
    si = _state["insp"]
    d = si.get(f"{SUP}/tasks/{_state['tid']}", timeout=15).json()
    checks = d.get("checks") or []
    assert len(checks) == 1
    assert checks[0]["has_issue"] is True
    assert checks[0]["category"] == "空话套话"
    assert checks[0]["opinion"]
    items = si.get(f"{SUP}/attention", timeout=15).json()["items"]
    assert any(i["report_id"] == rid and "S17任务" in i["title"]
               for i in items), items


def test_checks_hidden_from_executor(org):
    """执行人/审批人详情不带 checks；提交不被拦截。"""
    se = _bs(EX)
    d = se.get(f"{SUP}/tasks/{_state['tid']}", timeout=15).json()
    assert "checks" not in d
    d = _bs(AD).get(f"{SUP}/tasks/{_state['tid']}", timeout=15).json()
    assert "checks" not in d


def test_check_failure_tolerated(org):
    """下游模型 500 时提交照常成功，且不留检查记录。"""
    tid = _task(_state["insp"], _state["cat"], _state["dept"], "故障")
    _state["admin"].post(f"{SUP}/_cycle",
                         json={"date": "2026-11-23"}, timeout=15)
    se = _bs(EX)
    rid = _report_id(se, tid)
    r = se.post(f"{SUP}/reports/{rid}/submit", json={
        "report_status": "推进中",
        "progress_note": "CHECKFAIL 触发下游故障",
        "progress_pct": 10}, timeout=30)
    assert r.status_code == 200, r.text
    d = _state["insp"].get(f"{SUP}/tasks/{tid}", timeout=15).json()
    assert not (d.get("checks") or [])


def test_good_report_not_flagged(org):
    """正常填报：假模型判无问题 → 不进需要关注。"""
    tid = _task(_state["insp"], _state["cat"], _state["dept"], "正常")
    _state["admin"].post(f"{SUP}/_cycle",
                         json={"date": "2026-11-23"}, timeout=15)
    se = _bs(EX)
    rid = _report_id(se, tid)
    r = se.post(f"{SUP}/reports/{rid}/submit", json={
        "report_status": "推进中",
        "progress_note": "完成 3 项：A/B/C 均已交付",
        "progress_pct": 60}, timeout=30)
    assert r.status_code == 200
    d = _state["insp"].get(f"{SUP}/tasks/{tid}", timeout=15).json()
    checks = d.get("checks") or []
    assert len(checks) == 1 and checks[0]["has_issue"] is False
    items = _state["insp"].get(f"{SUP}/attention", timeout=15)\
        .json()["items"]
    assert not any(i["report_id"] == rid for i in items)


def test_assess_direct_archive(org):
    """预置空链：专责发起考核录入即归档；非专责 403。"""
    tid = _state["tid"]
    r = _bs(AD).post(f"{SUP}/tasks/{tid}/assess",
                     json={"note": "不该成"}, timeout=15)
    assert r.status_code == 403
    r = _state["insp"].post(f"{SUP}/tasks/{tid}/assess", json={
        "note": "三季度考核：进展属实",
        "file_name": "evidence.txt",
        "file_data": "aGVsbG8="}, timeout=15)
    assert r.status_code == 200, r.text
    d = _state["insp"].get(f"{SUP}/tasks/{tid}", timeout=15).json()
    asm = d["assessments"][-1]
    assert asm["status"] == "archived"
    assert asm["file_name"] == "evidence.txt"
    assert asm["note"] == "三季度考核：进展属实"


def test_assess_with_approval(org):
    """配了 assess.steps：考核先进 flow，审批人批过归档。"""
    tid = _task(_state["insp"], _state["cat2"], _state["dept"], "考核")
    r = _state["insp"].post(f"{SUP}/tasks/{tid}/assess",
                            json={"note": "需审批的考核"}, timeout=15)
    assert r.status_code == 200, r.text
    d = _state["insp"].get(f"{SUP}/tasks/{tid}", timeout=15).json()
    asm = d["assessments"][-1]
    assert asm["status"] == "flow"
    # 审批人（lead_leader=LD）的待办里有这条 assess 步
    sl = _bs(LD)
    todos = sl.get(f"{SUP}/todos", timeout=15).json()["todos"]
    step = next(t for t in todos
                if t.get("task_id") == tid
                and t.get("stage") == "assess")
    r = sl.post(f"{SUP}/steps/{step['step_id']}", json={
        "action": "approve", "comment": "同意"}, timeout=15)
    assert r.status_code == 200, r.text
    d = _state["insp"].get(f"{SUP}/tasks/{tid}", timeout=15).json()
    assert d["assessments"][-1]["status"] == "archived"


def test_assess_no_orphan_on_bad_config(org):
    """考核审批链角色不可解析 → 400 且不留任何考核行
    （校验必须先于 INSERT）。"""
    si = _state["insp"]
    # issue_leader 未指派 → assess 步解析 missing
    cat3 = _cat(si, "C", assess_steps=[{"role": "issue_leader"}])
    tid = _task(si, cat3, _state["dept"], "孤儿")
    r = si.post(f"{SUP}/tasks/{tid}/assess",
                json={"note": "角色解析不了"}, timeout=15)
    assert r.status_code == 400, r.text
    d = si.get(f"{SUP}/tasks/{tid}", timeout=15).json()
    assert not d["assessments"], (
        f"400 后残留考核行: {d['assessments']}")


def test_assess_file_download(org):
    """佐证文件可下载回原文；任务外人员 404。"""
    si = _state["insp"]
    tid = _state["tid"]
    r = si.post(f"{SUP}/tasks/{tid}/assess", json={
        "note": "带佐证的考核",
        "file_name": "evidence.bin",
        "file_data": "AAECAwQ="}, timeout=15)
    assert r.status_code == 200, r.text
    aid = r.json()["assessment_id"]
    # 执行人（任务可见）能下载到原文
    r = _bs(EX).get(f"{SUP}/assessments/{aid}/file", timeout=15)
    assert r.status_code == 200, r.text
    assert r.content == b"\x00\x01\x02\x03\x04"
    # 无关用户：404
    sa = _state["admin"]
    out = f"s17o{uuid.uuid4().hex[:3]}"
    assert create_via_admin_page(sa, out, PW).status_code == 200
    r = _bs(out).get(f"{SUP}/assessments/{aid}/file", timeout=15)
    assert r.status_code == 404


def test_assess_steps_validated(org):
    """类别配置 assess 段同样过 steps 校验——坏角色 400。"""
    r = _state["insp"].post(f"{SUP}/categories", json={
        "name": f"S17坏{uuid.uuid4().hex[:3]}",
        "code": f"BX{uuid.uuid4().hex[:3].upper()}",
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
            "assess": {"steps": [{"role": "bogus_role"}]},
        }}, timeout=15)
    assert r.status_code == 400, r.text
