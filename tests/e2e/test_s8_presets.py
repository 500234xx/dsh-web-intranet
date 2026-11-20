"""S8 出厂预置六个类别。

逐项验收：
- 初装后六个类别都在：周月会部署任务/年度目标任务/"1388"/"235"落地
  举措/月度目标任务/领导指示批示任务
- 各类别来源、落实/填报/销项/变更审批链与 spec ③ 表一致
- 分类层级与特有字段一致；月度目标按部门分组 + "思考与提升"字段
- "1388"/"235"是独立类别，可单独停用
- 重复种子不重复、不覆盖专责改过的配置
- 每个预置类别各走通一条任务全程（落实→填报审批→销项归档）
"""

import uuid

import pytest
import requests

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, login, stack
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login

P = f"{ORIGIN}/services/supervision"
SUP = f"{P}/api/supervision"
PW = "s8-pass"
INSP = f"s8i{uuid.uuid4().hex[:4]}"
DA, DH, DL, EX = (f"s8a{uuid.uuid4().hex[:3]}",
                  f"s8h{uuid.uuid4().hex[:3]}",
                  f"s8l{uuid.uuid4().hex[:3]}",
                  f"s8e{uuid.uuid4().hex[:3]}")
IL, PRI = f"s8v{uuid.uuid4().hex[:3]}", f"s8p{uuid.uuid4().hex[:3]}"
DEPT = f"S8测试部{uuid.uuid4().hex[:3]}"

MON = "2026-11-23"      # 周一：weekly 生成日
MONTH_D = "2026-11-25"  # monthly gen_day=25
QUARTER_D = "2026-12-25"  # 季末月 25 号：quarterly 生成日

_state = {}
_sessions = {}


def _bs(u):
    if u not in _sessions:
        s, _ = login(u, PW)
        assert _browser_login(s).status_code == 200
        _sessions[u] = s
    return _sessions[u]


def _detail(s, tid):
    r = s.get(f"{SUP}/tasks/{tid}", timeout=15)
    assert r.status_code == 200
    return r.json()


def _cats(s):
    return s.get(f"{SUP}/categories", timeout=15).json()["categories"]


def _roles(steps):
    return [(s["role"], s.get("kind", "approve")) for s in steps]


# 各类别 spec 期望值：(code, sources, accept链, report[(period,链)],
# completion(链,score), change链, levels, custom_fields)
EXPECT = {
    "周月会部署任务": (
        "ZYH", {"upload", "manual"},
        [("lead_leader", "approve"), ("issue_leader", "approve")],
        [("weekly", [("dept_head", "approve"),
                     ("lead_leader", "approve")])],
        # ZYH 行是 0003/0006/0007 迁移产物（唯一事实源，
        # PRESET 不再重复定义）
        ([("issue_leader", "approve")], True),
        [("dept_head", "approve"), ("lead_leader", "approve"),
         ("issue_leader", "approve")],
        ["交办时间", "任务内容", "牵头领导", "责任部门",
         "完成时限", "完成情况", "完成状态", "备注"],
        [], [],
    ),
    "年度目标任务": (
        "NDMB", {"upload", "sheet"},
        [("lead_leader", "approve"), ("principal", "approve")],
        [("monthly", [("dept_head", "approve"),
                      ("lead_leader", "read")]),
         ("quarterly", [("dept_head", "approve"),
                        ("lead_leader", "approve")])],
        ([("principal", "approve")], True),
        [("dept_head", "approve"), ("lead_leader", "approve"),
         ("principal", "approve")],
        None,  # 列含"配合部门"，单独断言
        ["任务名称", "分项指标", "工作要求"], [],
    ),
    '"1388"落地举措': (
        "A1388", {"sheet", "manual"},
        [("lead_leader", "approve"), ("principal", "approve")],
        [("quarterly", [("dept_head", "approve"),
                        ("lead_leader", "approve")])],
        ([("principal", "approve")], True),
        [("dept_head", "approve"), ("lead_leader", "approve"),
         ("principal", "approve")],
        ["任务内容", "责任部门", "完成时限", "完成情况", "完成状态"],
        ["板块", "工作要求", "子项"], [],
    ),
    '"235"落地举措': (
        "A235", {"sheet", "manual"},
        [("lead_leader", "approve"), ("principal", "approve")],
        [("quarterly", [("dept_head", "approve"),
                        ("lead_leader", "approve")])],
        ([("principal", "approve")], True),
        [("dept_head", "approve"), ("lead_leader", "approve"),
         ("principal", "approve")],
        ["任务内容", "责任部门", "完成时限", "完成情况", "完成状态"],
        ["板块", "工作要求", "子项"], [],
    ),
    "月度目标任务": (
        "YDMB", {"upload", "dept"},
        [("lead_leader", "approve"), ("principal", "approve")],
        [("monthly", [("dept_head", "approve"),
                      ("lead_leader", "approve")])],
        ([("lead_leader", "approve")], False),
        [("dept_head", "approve"), ("lead_leader", "approve")],
        ["任务内容", "完成标准", "责任部门", "完成时限",
         "完成情况", "完成状态"],
        [{"name": "部门", "field": "dept"}], ["思考与提升"],
    ),
    "领导指示批示任务": (
        "LDZS", {"upload", "manual"},
        [],
        [("weekly", [("dept_head", "approve"),
                     ("lead_leader", "read")])],
        ([("dept_head", "approve"), ("lead_leader", "read")], False),
        [("dept_head", "approve"), ("lead_leader", "approve")],
        ["交办时间", "任务内容", "牵头领导", "责任部门",
         "完成时限", "完成情况", "完成状态", "备注"],
        [], [],
    ),
}


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in (INSP, DA, DH, DL, EX, IL, PRI):
        r = create_via_admin_page(sa, u, PW)
        assert r.status_code == 200, f"建号 {u}: {r.status_code}"
    _browser_login(sa)
    _state["admin"] = sa
    r = sa.post(f"{P}/api/admin/departments",
                json={"name": DEPT}, timeout=15)
    assert r.status_code == 201
    did = r.json()["id"]
    for role, user in (("admin", DA), ("head", DH), ("leader", DL)):
        assert sa.put(f"{P}/api/admin/departments/{did}/roles",
                      json={role: user}, timeout=15).status_code == 200
    assert sa.put(f"{P}/api/admin/org/inspectors",
                  json={"usernames": [INSP]},
                  timeout=15).status_code == 200
    assert sa.put(f"{P}/api/admin/org/principal",
                  json={"username": PRI},
                  timeout=15).status_code == 200
    _state["insp"] = _bs(INSP)
    return did


def test_six_presets_configured(org):
    """六个类别按 spec 表配置：来源/各环节链/层级/特有字段。"""
    si = _state["insp"]
    cats = {c["name"]: c for c in _cats(si) if c["enabled"]}
    for name, (code, sources, acc, reps, comp, change,
               cols, levels, cfs) in EXPECT.items():
        assert name in cats, f"缺类别 {name}"
        c = cats[name]
        _state.setdefault("cat_ids", {})[name] = c["id"]
        cfg = c["config"]
        assert c["code"] == code, name
        assert set(cfg["sources"]) == sources, name
        assert _roles(cfg["accept"]["steps"]) == acc, name
        got = [(p["period"], _roles(p["steps"]))
               for p in cfg["report"]["periods"]]
        assert sorted(got) == sorted(reps), name
        assert _roles(cfg["completion"]["steps"]) == comp[0], name
        assert cfg["completion"]["score"] is comp[1], name
        assert _roles(cfg["change"]["steps"]) == change, name
        if cols is not None:
            assert cfg["columns"] == cols, name
        lv = [(x["name"], x.get("field")) for x in cfg["levels"]]
        exp_lv = [(x, None) if isinstance(x, str)
                  else (x["name"], x["field"]) for x in levels]
        assert lv == exp_lv, name
        assert [f["label"] for f in cfg["custom_fields"]] == cfs, name
    nd = cats["年度目标任务"]["config"]
    assert "配合部门" in nd["columns"]


def test_seed_idempotent(org):
    """重跑种子：零新增、不覆盖专责改过的配置。"""
    sa, si = _state["admin"], _state["insp"]
    cats = _cats(si)
    zyh = next(c for c in cats if c["code"] == "ZYH")
    orig_cfg = zyh["config"]
    # 专责改过配置（加备注必填）——种子不得覆盖
    cfg = dict(orig_cfg)
    cfg["required"] = [*cfg["required"], "备注"]
    r = si.patch(f"{SUP}/categories/{zyh['id']}",
                 json={"config": cfg}, timeout=15)
    assert r.status_code == 200, r.text
    n0 = len(cats)
    r = sa.post(f"{SUP}/_seed", json={}, timeout=15)
    assert r.status_code == 200
    assert r.json()["created"] == 0
    cats2 = _cats(si)
    assert len(cats2) == n0
    zyh2 = next(c for c in cats2 if c["code"] == "ZYH")
    assert "备注" in zyh2["config"]["required"]
    # 还原：别的测试文件共用 ZYH 种子类别建单
    r = si.patch(f"{SUP}/categories/{zyh['id']}",
                 json={"config": orig_cfg}, timeout=15)
    assert r.status_code == 200, r.text


def test_disable_235_only(org):
    '"235"单独停用：不再建单、历史类别仍在列；不影响"1388"。'
    si = _state["insp"]
    c235 = _state["cat_ids"]['"235"落地举措']
    r = si.patch(f"{SUP}/categories/{c235}",
                 json={"enabled": False}, timeout=15)
    assert r.status_code == 200
    r = si.post(f"{SUP}/tasks", json={
        "category_id": c235, "title": "x",
        "dept_ids": [org], "assign_date": "2026-11-18",
        "deadline": "2026-12-31"}, timeout=15)
    assert r.status_code == 400
    c88 = _state["cat_ids"]['"1388"落地举措']
    r = si.post(f"{SUP}/tasks", json={
        "category_id": c88, "title": "1388仍可建",
        "dept_ids": [org], "assign_date": "2026-11-18",
        "deadline": "2026-12-31"}, timeout=15)
    assert r.status_code == 200, r.text
    assert si.patch(f"{SUP}/categories/{c235}",
                    json={"enabled": True}, timeout=15).status_code == 200


def _enable_manual(si, cat_id):
    """预置类别可改：给缺 manual 来源的类别临时开手工建单
    （dept/upload 通道属 S10/S11 票）。改动记入 _state，由
    _restore_manual 还原——不污染共享库。"""
    cat = next(c for c in _cats(si) if c["id"] == cat_id)
    cfg = dict(cat["config"])
    if "manual" not in cfg["sources"]:
        _state.setdefault("manual_restore", {})[cat_id] =             cfg["sources"]
        cfg["sources"] = [*cfg["sources"], "manual"]
        r = si.patch(f"{SUP}/categories/{cat_id}",
                     json={"config": cfg}, timeout=15)
        assert r.status_code == 200, r.text


def _restore_manual(si):
    for cat_id, sources in _state.get("manual_restore", {}).items():
        cat = next(c for c in _cats(si) if c["id"] == cat_id)
        cfg = dict(cat["config"])
        cfg["sources"] = sources
        si.patch(f"{SUP}/categories/{cat_id}",
                 json={"config": cfg}, timeout=15)
    _state.pop("manual_restore", None)


def _create(si, cat_id, dept_id, **kw):
    body = {
        "category_id": cat_id, "title": "S8全程任务",
        "dept_ids": [dept_id], "assign_date": "2026-11-18",
        "issue_leader": IL, "deadline": "2026-12-31",
        "remark": "S8 备注",  # 幂等用例会把"备注"加成必填
    }
    body.update(kw)
    r = si.post(f"{SUP}/tasks", json=body, timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    code = r.json()["code"]
    return next(t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
                .json()["tasks"] if t["code"] == code)


def _approve_chain(si, tid, stage, dept_id=None, report_id=None):
    """按 active 顺序批掉某环节全部 approve 步。"""
    while True:
        d = _detail(si, tid)
        st = next(
            (s for s in d["steps"]
             if s["stage"] == stage and s["status"] == "active"
             and s["kind"] == "approve"
             and (dept_id is None or s["dept_id"] == dept_id)
             and (report_id is None or s["report_id"] == report_id)),
            None)
        if st is None:
            return
        r = _bs(st["approver"]).post(
            f"{SUP}/steps/{st['id']}",
            json={"action": "approve"}, timeout=15)
        assert r.status_code == 200, f"{st['approver']}: {r.text}"


def _walk(si, cat_name, dept_id, gen_date, score=None, **kw):
    """建→落实（过链）→到点生成→填报"已完成"过链→销项过链→归档。"""
    cat_id = _state["cat_ids"][cat_name]
    _enable_manual(si, cat_id)
    tid = _create(si, cat_id, dept_id, **kw)
    sa = _bs(DA)
    r = sa.post(f"{SUP}/tasks/{tid}/accept", json={
        "dept_id": dept_id, "executor": EX,
        "accept_criteria": "验收标准", "deadline": "2026-12-31",
        "feedback_freq": "每周"}, timeout=15)
    assert r.status_code == 200, f"{cat_name} accept: {r.text}"
    _approve_chain(si, tid, "accept")
    d = _detail(si, tid)
    assert d["stage"] == "active", f"{cat_name}: {d['stage']}"
    sa_admin = _state["admin"]
    r = sa_admin.post(f"{SUP}/_cycle", json={"date": gen_date},
                      timeout=15)
    assert r.status_code == 200
    reps = [x for x in si.get(f"{SUP}/reports?task_id={tid}",
                              timeout=15).json()["reports"]
            if x["status"] == "open"]
    assert reps, f"{cat_name}: 未生成填报"
    rep = reps[0]
    r = _bs(EX).post(f"{SUP}/reports/{rep['id']}/submit", json={
        "report_status": "已完成", "progress_note": "完成"}, timeout=15)
    assert r.status_code == 200, f"{cat_name} submit: {r.text}"
    _approve_chain(si, tid, "report", report_id=rep["id"])
    # 销项：可能带评分
    while True:
        d = _detail(si, tid)
        st = next((s for s in d["steps"]
                   if s["stage"] == "completion"
                   and s["status"] == "active"
                   and s["kind"] == "approve"), None)
        if st is None:
            break
        body = {"action": "approve"}
        if score:
            body["score"] = score
        r = _bs(st["approver"]).post(f"{SUP}/steps/{st['id']}",
                                    json=body, timeout=15)
        assert r.status_code == 200, f"{cat_name}: {r.text}"
    d = _detail(si, tid)
    assert d["stage"] == "archived", f"{cat_name}: {d['stage']}"
    return tid


def test_walkthrough_all_presets(org):
    """六个预置类别各走通一条任务的全程。"""
    si = _state["insp"]
    # 类别断言跑过才有 cat_ids；本用例独立可跑时补上
    if "cat_ids" not in _state:
        test_six_presets_configured(org)
        # 还原被幂等用例依赖的状态：直接重建映射即可
    try:
        _walk(si, "周月会部署任务", org, MON, score="良好")
        _walk(si, "年度目标任务", org, MONTH_D, score="优秀",
              classify=["年度重点", "指标一", "要求一"],
              assist_dept_ids=[])
        _walk(si, '"1388"落地举措', org, QUARTER_D, score="合格",
              classify=["板块一", "要求一", "子项一"])
        _walk(si, '"235"落地举措', org, QUARTER_D, score="合格",
              classify=["板块二", "要求二", "子项二"])
        _walk(si, "月度目标任务", org, MONTH_D,
              extra={"reflect": "本月思考"})
        _walk(si, "领导指示批示任务", org, MON)
    finally:
        _restore_manual(si)
