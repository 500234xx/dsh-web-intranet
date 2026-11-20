"""S6 自定义字段与分类层级。

逐项验收：
- 类别可配 0-3 级分类层级（含"按责任部门"级自动带出）
- 六种自定义字段类型：文本/数字/日期/单选/人员/部门
- 类型校验：未知 key、类型不符、必填缺失、单选越项、未知人员 → 400
- 任务表按层级分组渲染、分组可折叠、可按层级值筛选（真浏览器）
- ~100 任务 × 3 级分组的渲染性能（真浏览器计时）
"""

import time
import uuid

import pytest
import requests

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, login, stack
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login
from browser import DshPage

P = f"{ORIGIN}/services/supervision"
SUP = f"{P}/api/supervision"
PW = "s6-pass"
INSPECTOR = f"s6i{uuid.uuid4().hex[:4]}"
DADMIN = f"s6a{uuid.uuid4().hex[:4]}"
DHEAD = f"s6h{uuid.uuid4().hex[:4]}"
DEPT = f"S6测试部{uuid.uuid4().hex[:4]}"
CAT_NAME = f"S6层级类{uuid.uuid4().hex[:4]}"
CODE = f"F{uuid.uuid4().hex[:4].upper()}"
BIG_CAT = f"S6压测类{uuid.uuid4().hex[:4]}"
BIG_CODE = f"B{uuid.uuid4().hex[:4].upper()}"
BIG_N = 100

_state = {}


def _bsession(u):
    s, _ = login(u, PW)
    assert _browser_login(s).status_code == 200
    return s


def _cfg(**kw):
    cfg = {
        "columns": ["交办时间", "任务内容", "责任部门", "完成时限",
                    "完成状态"],
        "required": ["任务内容", "责任部门", "完成时限", "交办时间"],
        "sources": ["manual"],
        "classify": [],
        "levels": [
            {"name": "片区"},
            {"name": "楼栋"},
            {"name": "部门", "field": "dept"},
        ],
        "custom_fields": [
            {"key": "txt", "label": "文本项", "type": "text"},
            {"key": "num", "label": "数字项", "type": "number"},
            {"key": "dt", "label": "日期项", "type": "date"},
            {"key": "sel", "label": "单选项", "type": "select",
             "options": ["甲", "乙"]},
            {"key": "who", "label": "人员项", "type": "user",
             "required": True},
            {"key": "dp", "label": "部门项", "type": "dept"},
        ],
        "accept": {"steps": []},
        "report": {"periods": [{
            "period": "weekly", "gen_day": 1, "due_day": 5,
            "steps": []}]},
        "completion": {"steps": [], "score": False},
        "change": {"steps": []},
    }
    cfg.update(kw)
    return cfg


def _task(cat_id, dept_id, **kw):
    body = {
        "category_id": cat_id, "title": "S6 任务",
        "assign_date": "2026-11-18", "dept_id": dept_id,
        "deadline": "2026-12-31",
        "classify": ["北区", "1栋"],
        "extra": {"who": DADMIN},
    }
    body.update(kw)
    return body


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in (INSPECTOR, DADMIN, DHEAD):
        r = create_via_admin_page(sa, u, PW)
        assert r.status_code == 200, f"建号 {u}: {r.status_code}"
    _browser_login(sa)
    r = sa.post(f"{P}/api/admin/departments",
                json={"name": DEPT}, timeout=15)
    assert r.status_code == 201
    did = r.json()["id"]
    for role, user in (("admin", DADMIN), ("head", DHEAD)):
        assert sa.put(f"{P}/api/admin/departments/{did}/roles",
                      json={role: user},
                      timeout=15).status_code == 200
    assert sa.put(f"{P}/api/admin/org/inspectors",
                  json={"usernames": [INSPECTOR]},
                  timeout=15).status_code == 200
    _state["inspector"] = _bsession(INSPECTOR)
    return did


def test_category_levels_and_fields(org):
    """建带 3 级层级 + 六型自定义字段的类别，配置回读一致。"""
    si = _state["inspector"]
    r = si.post(f"{SUP}/categories",
                json={"name": CAT_NAME, "code": CODE,
                      "config": _cfg()}, timeout=15)
    assert r.status_code == 201, f"{r.status_code} {r.text}"
    _state["cat_id"] = r.json()["id"]
    cat = next(c for c in si.get(f"{SUP}/categories", timeout=15)
               .json()["categories"] if c["name"] == CAT_NAME)
    assert len(cat["config"]["levels"]) == 3
    assert cat["config"]["levels"][2]["field"] == "dept"
    types = {f["type"] for f in cat["config"]["custom_fields"]}
    assert types == {"text", "number", "date", "select", "user", "dept"}


def test_config_validation(org):
    """层级 >3、字段类型非法、key 重复 → 400。"""
    si = _state["inspector"]
    four = _cfg(levels=[{"name": str(i)} for i in range(4)])
    assert si.post(f"{SUP}/categories",
                   json={"name": "四层级", "code": "L4",
                         "config": four}, timeout=15).status_code == 400
    bad_t = _cfg(custom_fields=[{"key": "x", "label": "x",
                                 "type": "richtext"}])
    assert si.post(f"{SUP}/categories",
                   json={"name": "坏型", "code": "BT",
                         "config": bad_t}, timeout=15).status_code == 400
    dup = _cfg(custom_fields=[{"key": "x", "label": "a", "type": "text"},
                              {"key": "x", "label": "b", "type": "text"}])
    assert si.post(f"{SUP}/categories",
                   json={"name": "重键", "code": "DK",
                         "config": dup}, timeout=15).status_code == 400
    no_opts = _cfg(custom_fields=[{"key": "s", "label": "s",
                                   "type": "select"}])
    assert si.post(f"{SUP}/categories",
                   json={"name": "无选项", "code": "NO",
                         "config": no_opts}, timeout=15).status_code == 400


def test_task_classify_and_extra(org):
    """建任务带 classify/extra；dept 级自动带出责任部门名；回读一致。"""
    si = _state["inspector"]
    r = si.post(f"{SUP}/tasks",
                json=_task(_state["cat_id"], org,
                           extra={"who": DADMIN, "txt": "备注文本",
                                  "num": 42, "dt": "2026-11-30",
                                  "sel": "甲", "dp": DEPT}),
                timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    code = r.json()["code"]
    tid = next(t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
               .json()["tasks"] if t["code"] == code)
    _state["tid"] = tid
    d = si.get(f"{SUP}/tasks/{tid}", timeout=15).json()
    assert d["classify"] == ["北区", "1栋", DEPT]
    assert d["extra"]["num"] == 42 and d["extra"]["sel"] == "甲"
    assert d["extra"]["who"] == DADMIN and d["extra"]["dp"] == DEPT


def test_task_validation(org):
    """extra 类型不符/必填缺/未知字段/未知人员、classify 超长 → 400。"""
    si = _state["inspector"]
    cid, did = _state["cat_id"], org
    base = _task(cid, did)
    # 必填人员字段缺
    r = si.post(f"{SUP}/tasks",
                json={**base, "extra": {}}, timeout=15)
    assert r.status_code == 400, r.text
    # 未知字段
    assert si.post(f"{SUP}/tasks",
                   json={**base, "extra": {"who": DADMIN, "nope": 1}},
                   timeout=15).status_code == 400
    # 数字给非数字
    assert si.post(f"{SUP}/tasks",
                   json={**base, "extra": {"who": DADMIN,
                                           "num": "abc"}},
                   timeout=15).status_code == 400
    # 单选越项
    assert si.post(f"{SUP}/tasks",
                   json={**base, "extra": {"who": DADMIN,
                                           "sel": "丙"}},
                   timeout=15).status_code == 400
    # 未知人员
    assert si.post(f"{SUP}/tasks",
                   json={**base, "extra": {"who": "ghost-nobody"}},
                   timeout=15).status_code == 400
    # 未知部门名
    assert si.post(f"{SUP}/tasks",
                   json={**base, "extra": {"who": DADMIN,
                                           "dp": "不存在的部门"}},
                   timeout=15).status_code == 400
    # classify 超过层级数
    assert si.post(f"{SUP}/tasks",
                   json={**base, "classify": ["a", "b", "c", "d"]},
                   timeout=15).status_code == 400


def _mk_big_cat(si):
    cfg = _cfg(custom_fields=[])
    r = si.post(f"{SUP}/categories",
                json={"name": BIG_CAT, "code": BIG_CODE,
                      "config": cfg}, timeout=15)
    assert r.status_code == 201, f"{r.status_code} {r.text}"
    return r.json()["id"]


def test_ui_grouping_and_perf(org):
    """真浏览器：100 任务 × 3 级分组渲染、折叠、层级筛选。"""
    si = _state["inspector"]
    cat_id = _mk_big_cat(si)
    for i in range(BIG_N):
        r = si.post(
            f"{SUP}/tasks",
            json=_task(cat_id, org,
                       title=f"压测{i:03d}",
                       classify=[f"片区{i % 4}", f"栋{i % 5}"],
                       extra={}),
            timeout=15)
        assert r.status_code == 200, f"{i}: {r.status_code} {r.text}"
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as p:
        dsh = DshPage(p)
        try:
            dsh.login(INSPECTOR, PW)
            t0 = time.time()
            dsh.open_dsh(INSPECTOR)
            page = dsh.page
            dsh.open_supervision_panel(INSPECTOR)
            page.wait_for_selector(
                f"[data-testid='sup-cat-{cat_id}']", timeout=60_000)
            block = page.locator(f"[data-testid='sup-cat-{cat_id}']")
            # 100 行 × 3 级分组的首屏渲染预算（重 SPA + 容器负载）
            block.locator("[data-testid^='sup-task-']").first.wait_for(
                timeout=30_000)
            elapsed = time.time() - t0
            assert elapsed < 60, f"首渲染 {elapsed:.0f}s"
            groups = block.locator("[data-testid^='sup-group-']")
            assert groups.count() >= 8, groups.count()
            # 折叠首组：任务行数下降
            n_rows = block.locator("[data-testid^='sup-task-']").count()
            groups.first.click()
            page.wait_for_timeout(400)
            n_after = block.locator("[data-testid^='sup-task-']").count()
            assert n_after < n_rows, (n_rows, n_after)
            # 层级筛选：选片区0 → 只剩该片区任务（25 行）
            groups.first.click()  # 展开回，排除折叠干扰
            page.wait_for_timeout(300)
            block.locator("[data-testid='sup-filter-lv0']").select_option(
                "片区0")
            page.wait_for_timeout(400)
            n_flt = block.locator("[data-testid^='sup-task-']").count()
            assert 0 < n_flt <= BIG_N // 4, n_flt
            # 部门级分组标题含部门名
            assert block.locator(
                f"[data-testid^='sup-group-']:has-text('{DEPT}')"
            ).count() >= 1
        finally:
            dsh.close()
