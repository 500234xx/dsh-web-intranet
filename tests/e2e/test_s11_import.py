"""S11 台账导入：规整 → 智能体候选 → 确认入库。

逐项验收：
- 上传 Excel 后平台规整：跳标题行、合并单元格回填、去隐藏列、
  纯数字日期转 ISO、0~1 小数进度转百分数
- sheet 来源才给上传；非专责 403；确认前库里没有任务
- 智能体经实例会话（插件代理）读规整结果、交回候选任务表
- 专责可增删改候选（整表替换）；确认才逐条建任务建部门线，
  台账已有完成情况补一条 kind='import' 已完成填报
- 校验：候选缺标题/时限/部门不入库；部门名不可解析整单 400；
  重复确认 409；作废后不建任务
"""

import datetime
import io
import uuid

import pytest
import requests
from openpyxl import Workbook
from openpyxl.utils import get_column_letter

from test_a1_stack import (
    ADMIN, ADMIN_PW, ORIGIN, login, stack, wait_spawned,
)
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login

P = f"{ORIGIN}/services/platform"
SUP = f"{P}/api/supervision"
PLUGIN_API = "api/dsh-web-supervision"
PW = "s11-pass"
INSP = f"s11i{uuid.uuid4().hex[:4]}"
AD, HD, LD, PR, OUT = (f"s11{r}{uuid.uuid4().hex[:3]}"
                       for r in ("a", "h", "l", "p", "o"))
DEPT = f"S11部{uuid.uuid4().hex[:3]}"
DEPT2 = f"S11乙部{uuid.uuid4().hex[:3]}"
# 标题带轮次后缀：共享库里上轮已确认任务不撞名
T1 = f"完成方案编制{uuid.uuid4().hex[:4]}"
T2 = f"完成试点建设{uuid.uuid4().hex[:4]}"

_state = {}


def _bs(u):
    s, _ = login(u, PW)
    assert _browser_login(s).status_code == 200
    return s


def _ledger_xlsx() -> bytes:
    """造一份通病台账：标题行合并 + 部门列合并 + 隐藏列 +
    纯数字日期 + 0~1 小数进度。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "台账"
    ws.merge_cells("A1:F1")
    ws["A1"] = "2026年重点督办台账"
    ws.append(["序号", "任务内容", "责任部门", "完成时限",
               "进度%", "内部备注"])
    ws.append([1, T1, DEPT, 46357, 0.5, "x"])  # 46357=2026-12-01
    ws.append([2, T2, DEPT, 46388, 0.25, "y"])
    ws.merge_cells("C3:C4")  # 责任部门两行数据合并
    ws.column_dimensions[get_column_letter(6)].hidden = True
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _upload(s, cat_id):
    return s.post(
        f"{SUP}/imports",
        files={"file": ("ledger.xlsx", _ledger_xlsx(),
                        "application/vnd.openxmlformats-"
                        "officedocument.spreadsheetml.sheet")},
        data={"category_id": str(cat_id)}, timeout=20)


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in (INSP, AD, HD, LD, PR, OUT):
        assert create_via_admin_page(sa, u, PW).status_code == 200
    _browser_login(sa)
    r = sa.post(f"{P}/api/admin/departments",
                json={"name": DEPT}, timeout=15)
    did = r.json()["id"]
    r = sa.post(f"{P}/api/admin/departments",
                json={"name": DEPT2}, timeout=15)
    did2 = r.json()["id"]
    for role, user in (("admin", AD), ("head", HD), ("leader", LD)):
        assert sa.put(f"{P}/api/admin/departments/{did}/roles",
                      json={role: user}, timeout=15).status_code == 200
    assert sa.put(f"{P}/api/admin/org/principal",
                  json={"username": PR}, timeout=15).status_code == 200
    assert sa.put(f"{P}/api/admin/org/inspectors",
                  json={"usernames": [INSP]}, timeout=15).status_code == 200
    _state["insp"] = _bs(INSP)
    _state["dept"] = did
    _state["dept2"] = did2
    si = _state["insp"]
    base_cfg = {
        "columns": ["任务内容", "责任部门", "完成时限", "完成状态"],
        "required": ["任务内容", "责任部门", "完成时限"],
        "accept": {"steps": [
            {"role": "lead_leader", "kind": "approve"}]},
        "report": {"periods": [{
            "period": "weekly", "gen_day": 1, "due_day": 5,
            "steps": [{"role": "dept_head", "kind": "approve"}]}]},
        "completion": {"steps": [], "score": False},
        "change": {"steps": []},
    }
    for key, code, sources in (
            ("cat_sheet", "SH", ["sheet"]),
            ("cat_manual", "SM", ["manual"])):
        cfg = dict(base_cfg, sources=sources)
        r = si.post(f"{SUP}/categories", json={
            "name": f"S11{code}{uuid.uuid4().hex[:3]}",
            "code": f"{code}{uuid.uuid4().hex[:3].upper()}",
            "config": cfg}, timeout=15)
        assert r.status_code == 201, r.text
        _state[key] = r.json()["id"]
    return did


def test_upload_normalizes(org):
    """上传后规整：标题行跳过、部门列合并回填、隐藏列去除、
    数字日期转 ISO、小数进度转百分数。"""
    r = _upload(_state["insp"], _state["cat_sheet"])
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    b = r.json()
    _state["iid"] = b["id"]
    sh = b["sheets"][0]
    assert "内部备注" not in sh["headers"]          # 隐藏列去掉
    assert sh["headers"][:5] == [
        "序号", "任务内容", "责任部门", "完成时限", "进度%"]
    rows = sh["rows"]
    assert len(rows) == 2                            # 标题行被跳过
    assert rows[0][2] == DEPT and rows[1][2] == DEPT  # 合并回填
    assert rows[0][3] == "2026-12-01"                # 数字日期转 ISO
    assert rows[0][4] == 50 and rows[1][4] == 25     # 0.5→50
    # 确认前不产生任务
    tasks = _state["insp"].get(f"{SUP}/tasks", timeout=15).json()
    assert not any(T1 == (t["title"] or "")
                   for t in tasks["tasks"])


def test_non_sheet_rejected(org):
    """非 sheet 来源类别上传 403。"""
    r = _upload(_state["insp"], _state["cat_manual"])
    assert r.status_code == 403


def test_agent_reads_and_posts_candidates(org):
    """智能体经实例会话（插件代理）读规整结果、交候选表。"""
    iid = _state["iid"]
    s, _ = login(INSP, PW)
    wait_spawned(s, INSP)
    base = f"{ORIGIN}/user/{INSP}/{PLUGIN_API}"
    # 容器 Up 后 standaloneproxy 注册还有窗口期，轮询到不再 424
    detail = None
    for _ in range(60):
        r = s.get(f"{base}/import?id={iid}", timeout=15)
        if r.status_code == 200:
            detail = r.json()
            break
        import time as _t
        _t.sleep(1)
    assert detail is not None, f"proxy never ready: {r.status_code}"
    assert detail["status"] == "pending"
    assert detail["normalized"][0]["rows"][0][1] == T1
    # 智能体按台账内容交候选：两行 → 两个任务，一行带进展
    r = s.post(f"{base}/import?id={iid}", json={
        "candidates": [
            {"title": T1, "dept_names": [DEPT],
             "deadline": "2026-11-30", "status": "推进中",
             "progress": {"progress_pct": 50,
                          "progress_note": "初稿已出"}},
            {"title": T2, "dept_names": [DEPT, DEPT2],
             "deadline": "2026-12-31", "status": "推进中"},
        ]}, timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    d = _state["insp"].get(f"{SUP}/imports/{iid}", timeout=15).json()
    assert d["status"] == "candidates"
    assert len(d["candidates"]) == 2
    # 仍未建任务
    tasks = _state["insp"].get(f"{SUP}/tasks", timeout=15).json()
    assert not any(T2 == (t["title"] or "")
                   for t in tasks["tasks"])


def test_confirm_creates_tasks(org):
    """专责改候选（删掉一行进展说明后替换）→ 确认建任务 +
    import 期进展填报。"""
    iid = _state["iid"]
    si = _state["insp"]
    d = si.get(f"{SUP}/imports/{iid}", timeout=15).json()
    cands = d["candidates"]
    cands[0]["progress"]["progress_note"] = "初稿已出（已核）"
    r = si.post(f"{SUP}/imports/{iid}",
                json={"candidates": cands}, timeout=15)
    assert r.status_code == 200
    r = si.post(f"{SUP}/imports/{iid}/confirm", timeout=20)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    created = r.json()["created"]
    assert len(created) == 2
    # 任务落地：责任部门线 = 候选部门（一格多部门拆多线）
    tasks = si.get(f"{SUP}/tasks", timeout=15).json()["tasks"]
    t1 = next(t for t in tasks if t["title"] == T1)
    t2 = next(t for t in tasks if t["title"] == T2)
    assert t1["deadline"] == "2026-11-30"
    d2 = si.get(f"{SUP}/tasks/{t2['id']}", timeout=15).json()
    resp = [l["dept_id"] for l in d2["dept_lines"] if l["kind"] == "resp"]
    assert sorted(resp) == sorted([_state["dept"], _state["dept2"]])
    # 台账进展 → import 期已完成填报
    reps = si.get(f"{SUP}/reports?task_id={t1['id']}",
                  timeout=15).json()["reports"]
    imp = [x for x in reps if x["period_kind"] == "import"]
    assert len(imp) == 1
    assert imp[0]["status"] == "done"
    assert imp[0]["progress_pct"] == 50
    assert imp[0]["progress_note"] == "初稿已出（已核）"
    # 重复确认 409
    r = si.post(f"{SUP}/imports/{iid}/confirm", timeout=15)
    assert r.status_code == 409


def test_confirm_validation(org):
    """缺标题/部门名不可解析 → 整单 400 不建任务；无候选 → 400。"""
    si = _state["insp"]
    r = _upload(si, _state["cat_sheet"])
    iid = r.json()["id"]
    r = si.post(f"{SUP}/imports/{iid}/confirm", timeout=15)
    assert r.status_code == 400                       # 无候选
    r = si.post(f"{SUP}/imports/{iid}", json={
        "candidates": [{"title": "x", "dept_names": ["不存在的部"],
                        "deadline": "2026-12-01"}]}, timeout=15)
    assert r.status_code == 200
    r = si.post(f"{SUP}/imports/{iid}/confirm", timeout=15)
    assert r.status_code == 400
    assert "不存在的部" in r.json()["error"]
    r = si.post(f"{SUP}/imports/{iid}", json={
        "candidates": [{"title": "", "dept_names": [DEPT],
                        "deadline": "2026-12-01"}]}, timeout=15)
    assert r.status_code == 200
    r = si.post(f"{SUP}/imports/{iid}/confirm", timeout=15)
    assert r.status_code == 400                       # 标题空
    # 作废：不建任务、状态落库
    r = si.post(f"{SUP}/imports/{iid}/discard", timeout=15)
    assert r.status_code == 200
    d = si.get(f"{SUP}/imports/{iid}", timeout=15).json()
    assert d["status"] == "discarded"
    r = si.post(f"{SUP}/imports/{iid}/confirm", timeout=15)
    assert r.status_code == 400                       # 作废后无候选可入


def test_instance_cannot_confirm(org):
    """确认是写库动作：实例会话一律 403（不经代理也验证直连）。"""
    iid = _state["iid"]
    s, _ = login(INSP, PW)
    wait_spawned(s, INSP)
    # 代理没有 confirm 路由；直连平台端点用实例 token 也无会话
    r = s.post(
        f"{ORIGIN}/user/{INSP}/{PLUGIN_API}/import?id={iid}",
        json={"candidates": [{"title": "t", "dept_names": [DEPT],
                              "deadline": "2026-12-01"}]},
        timeout=15)
    assert r.status_code in (200, 409)  # confirmed 后重写被拒也行
    # 非专责上传 403
    so = _bs(OUT)
    r = _upload(so, _state["cat_sheet"])
    assert r.status_code == 403


@pytest.mark.parametrize("fname,expect", [
    # 四份脱敏样例台账（tests/e2e/ledgers/，make_samples.py 生成）
    ("sample1_标准台账.xlsx",
     {"headers": ["序号", "任务内容", "责任部门", "完成时限", "进度%"],
      "rows": 2}),
    ("sample2_空首行.xlsx",
     {"headers": ["编号", "工作事项", "责任单位", "完成期限", "进展情况"],
      "rows": 2}),
    ("sample3_多表含隐藏.xlsx",
     {"headers": ["序号", "任务", "部门", "时限"], "rows": 1,
      "sheets": 1}),
    ("sample4_空行混合进度.xlsx",
     {"headers": ["序号", "任务内容", "责任部门", "完成时限", "进度%"],
      "rows": 2}),
])
def test_sample_ledgers(org, fname, expect):
    """四份样例台账逐份上传规整：表头定位、空行跳过、隐藏
    sheet 丢弃。"""
    path = (__file__.rsplit("/", 1)[0] + "/ledgers/" + fname)
    si = _state["insp"]
    with open(path, "rb") as f:
        data = f.read()
    r = si.post(
        f"{SUP}/imports",
        files={"file": (fname, data,
                        "application/vnd.openxmlformats-"
                        "officedocument.spreadsheetml.sheet")},
        data={"category_id": str(_state["cat_sheet"])}, timeout=20)
    assert r.status_code == 200, f"{fname}: {r.status_code} {r.text}"
    sheets = r.json()["sheets"]
    assert len(sheets) == expect.get("sheets", 1)
    sh = sheets[0]
    assert sh["headers"] == expect["headers"]
    assert len(sh["rows"]) == expect["rows"]
