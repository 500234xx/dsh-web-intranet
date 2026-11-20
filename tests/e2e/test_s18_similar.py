"""S18 相似任务关联。

逐项验收：
- 新任务入库时平台后端调模型比对在办任务 → 候选+理由
  进专责的 similar_candidates
- 专责确认才绑定；不确认不绑定；可手工绑定/解除
- 执行人填报时详情带被绑任务的最新进展（"引用"的数据源）
- 模型失败任务照常入库
"""

import uuid

import pytest
import requests

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, login, stack
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login

P = f"{ORIGIN}/services/supervision"
SUP = f"{P}/api/supervision"
PW = "s18-pass"
INSP = f"s18i{uuid.uuid4().hex[:4]}"
AD, HD, EX = (
    f"s18{r}{uuid.uuid4().hex[:3]}" for r in ("a", "h", "e"))
DEPT = f"S18部{uuid.uuid4().hex[:3]}"

_state = {}


def _bs(u):
    s, _ = login(u, PW)
    assert _browser_login(s).status_code == 200
    return s


def _mk(si, title, **kw):
    r = si.post(f"{SUP}/tasks", json={
        "category_id": _state["cat"], "title": title,
        "assign_date": "2026-11-18", "dept_ids": [_state["dept"]],
        "deadline": "2026-12-31", **kw}, timeout=15)
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    return next(
        t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
        .json()["tasks"] if t["code"] == code)


def _d(s, tid):
    return s.get(f"{SUP}/tasks/{tid}", timeout=15).json()


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in (INSP, AD, HD, EX):
        assert create_via_admin_page(sa, u, PW).status_code == 200
    _browser_login(sa)
    r = sa.post(f"{P}/api/admin/departments",
                json={"name": DEPT}, timeout=15)
    did = r.json()["id"]
    for role, user in (("admin", AD), ("head", HD)):
        assert sa.put(f"{P}/api/admin/departments/{did}/roles",
                      json={role: user}, timeout=15).status_code == 200
    assert sa.put(f"{P}/api/admin/org/inspectors",
                  json={"usernames": [INSP]}, timeout=15).status_code == 200
    _state["dept"] = did
    _state["admin"] = sa
    si = _bs(INSP)
    _state["insp"] = si
    r = si.post(f"{SUP}/categories", json={
        "name": f"S18类{uuid.uuid4().hex[:3]}",
        "code": f"SM{uuid.uuid4().hex[:3].upper()}",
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
    # 已有任务（候选）；新任务标题带 SIMILAR → 假模型回首个候选
    _state["old"] = _mk(si, f"S18旧任务{uuid.uuid4().hex[:4]}")
    _state["tid"] = _mk(si, f"SIMILAR新任务{uuid.uuid4().hex[:4]}")
    return did


def test_candidate_suggested(org):
    """入库即有候选：专责详情 similar_candidates 带对方 id+理由。"""
    si = _state["insp"]
    d = _d(si, _state["tid"])
    cands = d.get("similar_candidates") or []
    hit = next((c for c in cands if c["other_id"] == _state["old"]),
               None)
    assert hit, f"无候选: {cands}"
    assert hit["reason"]
    assert hit["status"] == "pending"
    # 未确认时不算绑定
    assert not [l for l in d["links"]
                if l["task_id"] == _state["old"]]
    # 候选只对专责——普通可见用户详情不带
    d = _d(_bs(AD), _state["tid"])
    assert "similar_candidates" not in d


def test_confirm_binds(org):
    """确认后绑定：links 双向出现；dismiss 的候选不再来。"""
    si = _state["insp"]
    tid, oid = _state["tid"], _state["old"]
    r = si.post(f"{SUP}/tasks/{tid}/similar/{oid}",
                json={"action": "confirm"}, timeout=15)
    assert r.status_code == 200, r.text
    for a, b in ((tid, oid), (oid, tid)):
        d = _d(si, a)
        assert any(l["task_id"] == b for l in d["links"]), (
            a, d["links"])
    # 另一个候选 dismiss 后从 pending 消失
    tid2 = _mk(si, f"SIMILAR二号{uuid.uuid4().hex[:4]}")
    d = _d(si, tid2)
    c = next((x for x in d["similar_candidates"]
              if x["other_id"] == _state["old"]), None)
    if c:
        r = si.post(f"{SUP}/tasks/{tid2}/similar/{c['other_id']}",
                    json={"action": "dismiss"}, timeout=15)
        assert r.status_code == 200
        d = _d(si, tid2)
        assert not any(x["other_id"] == c["other_id"]
                       for x in d["similar_candidates"])
        assert not any(l["task_id"] == c["other_id"]
                       for l in d["links"])


def test_manual_link_and_unlink(org):
    """手工绑定 + 解除。"""
    si = _state["insp"]
    a = _mk(si, f"手绑A{uuid.uuid4().hex[:4]}")
    b = _mk(si, f"手绑B{uuid.uuid4().hex[:4]}")
    r = si.post(f"{SUP}/tasks/{a}/links",
                json={"other_id": b}, timeout=15)
    assert r.status_code == 200, r.text
    assert any(l["task_id"] == b
               for l in _d(si, a)["links"])
    r = si.delete(f"{SUP}/tasks/{a}/links/{b}", timeout=15)
    assert r.status_code == 200
    assert not _d(si, a)["links"]


def test_executor_sees_linked_progress(org):
    """执行人填报时的详情带被绑任务最新进展（引用源）。"""
    si = _state["insp"]
    tid, oid = _state["tid"], _state["old"]
    # 被绑任务：落实 + 拨期 + 提交一期进展
    did = _state["dept"]
    for t in (tid, oid):
        r = _bs(AD).post(f"{SUP}/tasks/{t}/accept", json={
            "dept_id": did, "executor": EX,
            "accept_criteria": "x", "deadline": "2026-12-31",
            "feedback_freq": "每周"}, timeout=15)
        assert r.status_code == 200, r.text
    _state["admin"].post(f"{SUP}/_cycle",
                         json={"date": "2026-11-23"}, timeout=15)
    se = _bs(EX)
    d = _d(se, oid)
    rid = d["open_reports"][0]["id"]
    r = se.post(f"{SUP}/reports/{rid}/submit", json={
        "report_status": "推进中",
        "progress_note": "旧任务本周进展：完成评审",
        "progress_pct": 55}, timeout=15)
    assert r.status_code == 200
    d = se.get(f"{SUP}/tasks/{tid}", timeout=15).json()
    link = next(l for l in d["links"] if l["task_id"] == oid)
    assert link["latest"]["progress_note"] == "旧任务本周进展：完成评审"
    assert link["latest"]["progress_pct"] == 55


def test_reverse_link_dedup(org):
    """反向手工绑定不产生第二行——(a,b) 与 (b,a) 是同一条。"""
    si = _state["insp"]
    a = _mk(si, f"反绑A{uuid.uuid4().hex[:4]}")
    b = _mk(si, f"反绑B{uuid.uuid4().hex[:4]}")
    r = si.post(f"{SUP}/tasks/{a}/links",
                json={"other_id": b}, timeout=15)
    assert r.status_code == 200, r.text
    r = si.post(f"{SUP}/tasks/{b}/links",
                json={"other_id": a}, timeout=15)
    assert r.status_code == 200, r.text
    links = _d(si, a)["links"]
    assert len(links) == 1 and links[0]["task_id"] == b, links
    links = _d(si, b)["links"]
    assert len(links) == 1 and links[0]["task_id"] == a, links
    si.delete(f"{SUP}/tasks/{a}/links/{b}", timeout=15)


def test_link_by_code(org):
    """手工绑定可按任务编号指定对方；links/candidates 带编号。"""
    si = _state["insp"]
    a = _mk(si, f"码绑A{uuid.uuid4().hex[:4]}")
    b = _mk(si, f"码绑B{uuid.uuid4().hex[:4]}")
    code_b = next(
        t["code"] for t in si.get(f"{SUP}/tasks", timeout=15)
        .json()["tasks"] if t["id"] == b)
    r = si.post(f"{SUP}/tasks/{a}/links",
                json={"other_code": code_b}, timeout=15)
    assert r.status_code == 200, r.text
    link = next(l for l in _d(si, a)["links"]
                if l["task_id"] == b)
    assert link["code"] == code_b
    # 不存在的编号 404
    r = si.post(f"{SUP}/tasks/{a}/links",
                json={"other_code": "ZZZ-2099-9999"}, timeout=15)
    assert r.status_code == 404
    si.delete(f"{SUP}/tasks/{a}/links/{b}", timeout=15)


def test_candidate_has_task_code(org):
    """模型候选投影带对方任务编号（可辨认，不是内部 id）。"""
    si = _state["insp"]
    tid = _mk(si, f"SIMILAR带码{uuid.uuid4().hex[:4]}")
    d = _d(si, tid)
    hit = next((c for c in d["similar_candidates"]
                if c.get("other_code")), None)
    assert hit, f"候选没带任务编号: {d['similar_candidates']}"


def test_import_confirm_triggers_similar(org):
    """台账确认入库的任务同样过模型相似比对。"""
    import io

    from openpyxl import Workbook

    si = _state["insp"]
    # sheet 来源类别
    r = si.post(f"{SUP}/categories", json={
        "name": f"S18导{uuid.uuid4().hex[:3]}",
        "code": f"SI{uuid.uuid4().hex[:3].upper()}",
        "config": {
            "columns": ["任务内容", "责任部门", "完成时限", "完成状态"],
            "required": ["任务内容", "责任部门", "完成时限"],
            "sources": ["sheet"],
            "accept": {"steps": []},
            "report": {"periods": [{
                "period": "weekly", "gen_day": 1, "due_day": 5,
                "steps": []}]},
            "completion": {"steps": [], "score": False},
            "change": {"steps": []},
        }}, timeout=15)
    assert r.status_code == 201, r.text
    cat = r.json()["id"]
    wb = Workbook()
    ws = wb.active
    ws.append(["任务内容", "责任部门", "完成时限"])
    ws.append(["占位行", DEPT, "2030-01-31"])
    buf = io.BytesIO()
    wb.save(buf)
    r = si.post(f"{SUP}/imports",
                files={"file": ("l.xlsx", buf.getvalue(),
                                "application/vnd.openxmlformats-"
                                "officedocument.spreadsheetml.sheet")},
                data={"category_id": str(cat)}, timeout=20)
    assert r.status_code == 200, r.text
    iid = r.json()["id"]
    r = si.post(f"{SUP}/imports/{iid}", json={
        "candidates": [{
            "title": f"SIMILAR导入{uuid.uuid4().hex[:4]}",
            "dept_names": [DEPT], "deadline": "2030-01-31"}],
    }, timeout=15)
    assert r.status_code == 200, r.text
    r = si.post(f"{SUP}/imports/{iid}/confirm", timeout=20)
    assert r.status_code == 200, r.text
    tid = r.json()["created"][0]["id"]
    d = _d(si, tid)
    assert d["similar_candidates"], (
        f"导入任务没触发相似比对: {d.get('similar_candidates')}")
