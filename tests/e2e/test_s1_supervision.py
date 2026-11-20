"""S1 督办：类别配置、手工建任务、按身份可见。

逐项验收：
- 侧边栏有"督办"入口（入口图含 dsh-web-supervision client 模块）
- 类别"周月会部署任务"是数据库里的一份配置，不是代码分支
- 督办专责能建任务（编号/流水号自动生成，部门三角色自动带出）；
  非专责建单/取部门名单被拒——接口层拒绝，不靠界面隐藏
- 可见范围：专责全见；部门管理员/负责人看本部门；执行人看自己；
  任务上写着的领导（牵头/下达/主要负责人）能看；无关用户看不到
- 插件代理路由登录态：未登录 401（共享通道 admission）
"""

import json
import re
import uuid

import pytest
import requests

from playwright.sync_api import sync_playwright

from browser import DshPage
from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, docker, login, stack, wait_spawned
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login

P = f"{ORIGIN}/services/platform"
SUP = f"{P}/api/supervision"
PLUGIN_API = "api/dsh-web-supervision"
PW = "s1-pass"
INSPECTOR = f"s1i{uuid.uuid4().hex[:4]}"   # 督办专责
DADMIN = f"s1a{uuid.uuid4().hex[:4]}"     # 部门管理员
DHEAD = f"s1h{uuid.uuid4().hex[:4]}"      # 部门负责人
LEADER = f"s1l{uuid.uuid4().hex[:4]}"     # 分管领导/牵头领导
PRINCIPAL = f"s1p{uuid.uuid4().hex[:4]}"  # 主要负责人
EXECUTOR = f"s1e{uuid.uuid4().hex[:4]}"   # 执行人
OUTSIDER = f"s1o{uuid.uuid4().hex[:4]}"   # 无关用户
ISSUER = f"s1u{uuid.uuid4().hex[:4]}"     # 下达领导
DEPT = f"督办测试部{uuid.uuid4().hex[:4]}"
USERS = (INSPECTOR, DADMIN, DHEAD, LEADER, PRINCIPAL, EXECUTOR, OUTSIDER, ISSUER)

_state = {}


def _bsession(username):
    """登录 + 平台 OAuth，拿到 browser 来源的平台会话。"""
    s, _ = login(username, PW)
    assert _browser_login(s).status_code == 200
    return s


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    """建全部测试用户、一个部门、登记角色和督办专责。"""
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in USERS:
        r = create_via_admin_page(sa, u, PW)
        assert r.status_code == 200, f"建号 {u}: {r.status_code}"
    _browser_login(sa)
    r = sa.post(f"{P}/api/admin/departments",
                json={"name": DEPT}, timeout=15)
    assert r.status_code == 201
    did = r.json()["id"]
    for role, user in (("admin", DADMIN), ("head", DHEAD), ("leader", LEADER)):
        r = sa.put(f"{P}/api/admin/departments/{did}/roles",
                   json={role: user}, timeout=15)
        assert r.status_code == 200, f"{role} -> {r.status_code} {r.text}"
    r = sa.put(f"{P}/api/admin/org/principal",
               json={"username": PRINCIPAL}, timeout=15)
    assert r.status_code == 200
    r = sa.put(f"{P}/api/admin/org/inspectors",
               json={"usernames": [INSPECTOR]}, timeout=15)
    assert r.status_code == 200
    _state["dept_id"] = did
    return did


def test_sidebar_entry_in_boot_graph(org):
    """入口图含督办 client 模块，模块文件可经 web 通道取回。"""
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    deadline = None
    import time
    html = ""
    deadline = time.time() + 120
    while time.time() < deadline:
        r = s.get(f"{ORIGIN}/user/{ADMIN}/", timeout=15)
        if r.status_code == 200 and "__DSH_BOOT__" in r.text:
            html = r.text
            break
        time.sleep(3)
    assert "dsh-web-supervision" in html, "入口图没有督办插件"
    m = re.search(
        r'"url":"([^"]*dsh-web-supervision/client\.js[^"]*)"', html)
    assert m, "入口图缺督办 client.js"
    url = m.group(1)
    if not url.startswith("http"):
        url = f"{ORIGIN}/user/{ADMIN}/" + url.lstrip("/")
    r = s.get(url, timeout=15)
    assert r.status_code == 200
    assert "sidebar.panellist" in r.text
    # 打包产物必须含工厂包装，不是裸 bundle
    assert "__ModuleLoader__.load" in r.text


def test_plugin_route_requires_login(org):
    """未登录直接打插件代理路由 → 共享通道 401。"""
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    # 未登录：hub 先拦（302 去登录页或直接 401），不是 200
    r = requests.get(
        f"{ORIGIN}/user/{ADMIN}/{PLUGIN_API}/me", timeout=15,
        allow_redirects=False)
    assert r.status_code in (302, 401, 403), r.status_code
    r = s.get(f"{ORIGIN}/user/{ADMIN}/{PLUGIN_API}/me", timeout=15)
    assert r.status_code == 200
    body = r.json()
    assert body["username"] == ADMIN


def test_category_from_db(org):
    """类别是库里的配置行，含字段/流程配置。"""
    s = _bsession(INSPECTOR)
    r = s.get(f"{SUP}/categories", timeout=15)
    assert r.status_code == 200
    cats = r.json()["categories"]
    cat = next(c for c in cats if c["name"] == "周月会部署任务")
    assert cat["enabled"] is True
    assert cat["config"]["completion"]["score"] is True
    _state["cat_id"] = cat["id"]


def test_depts_autofill_source(org):
    """专责可取部门名单（含三角色）；非专责被拒。"""
    s = _bsession(INSPECTOR)
    r = s.get(f"{SUP}/depts", timeout=15)
    assert r.status_code == 200
    dept = next(d for d in r.json()["departments"] if d["id"] == org)
    assert dept["roles"] == {
        "admin": DADMIN, "head": DHEAD, "leader": LEADER,
    }
    assert r.json()["principal"] == PRINCIPAL
    so = _bsession(OUTSIDER)
    assert so.get(f"{SUP}/depts", timeout=15).status_code == 403


def test_create_task_autofill_and_numbering(org):
    """专责建任务：编号/流水号自动生成，部门角色自动带出。"""
    s = _bsession(INSPECTOR)
    cat_id = _state["cat_id"]
    body = {
        "category_id": cat_id,
        "assign_date": "2026-11-10",
        "title": "月度例会部署：完成内网门户联调",
        "dept_id": org,
        "issue_leader": ISSUER,
        "executor": EXECUTOR,
        "deadline": "2026-12-31",
        "remark": "首条督办任务",
    }
    r = s.post(f"{SUP}/tasks", json=body, timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    code, seq = r.json()["code"], r.json()["seq"]
    assert re.match(r"^ZYH-\d{4}-\d{4}$", code), code
    assert seq >= 1
    r = s.get(f"{SUP}/tasks", timeout=15)
    task = next(t for t in r.json()["tasks"] if t["code"] == code)
    # 自动带出的三角色（未在请求里指定）+ 主要负责人
    assert task["dept_admin"] == DADMIN
    assert task["dept_head"] == DHEAD
    assert task["lead_leader"] == LEADER   # 分管领导带出
    assert task["principal"] == PRINCIPAL
    assert task["issue_leader"] == ISSUER
    assert task["executor"] == EXECUTOR
    assert task["status"] == "推进中"
    _state["task_id"] = task["id"]
    # 第二条流水号 +1
    r = s.post(f"{SUP}/tasks",
               json={**body, "title": "周例会部署：补齐测试环境文档"},
               timeout=15)
    assert r.json()["seq"] == seq + 1  # 共享库可重跑：相对断言


def test_non_inspector_rejected(org):
    """非督办专责直接调接口建任务被拒。"""
    s = _bsession(OUTSIDER)
    r = s.post(f"{SUP}/tasks", json={
        "category_id": _state["cat_id"], "assign_date": "2026-11-10",
        "title": "x", "dept_id": org, "deadline": "2026-12-31",
    }, timeout=15)
    assert r.status_code == 403


def test_visibility_matrix(org):
    """每种身份的可见范围：专责全见、本部门角色可见、任务上的人
    可见、无关用户看不到。"""
    tid = _state["task_id"]

    def codes(username):
        s = _bsession(username)
        r = s.get(f"{SUP}/tasks", timeout=15)
        assert r.status_code == 200
        return {t["id"] for t in r.json()["tasks"]}, s

    ids, _ = codes(INSPECTOR)
    assert tid in ids, "专责应全见"
    ids, _ = codes(DADMIN)
    assert tid in ids, "部门管理员应见本部门任务"
    ids, _ = codes(DHEAD)
    assert tid in ids, "部门负责人应见本部门任务"
    ids, _ = codes(LEADER)
    assert tid in ids, "牵头领导应见写着自己的任务"
    ids, _ = codes(ISSUER)
    assert tid in ids, "下达领导应见写着自己的任务"
    ids, _ = codes(PRINCIPAL)
    assert tid in ids, "主要负责人应见写着自己的任务"
    ids, _ = codes(EXECUTOR)
    assert tid in ids, "执行人应见自己的任务"
    ids, so = codes(OUTSIDER)
    assert tid not in ids, "无关用户不该看到"
    # 详情接口同样遵守可见范围
    assert so.get(f"{SUP}/tasks/{tid}", timeout=15).status_code == 404


def test_plugin_proxy_write_and_detail(org):
    """插件代理通道：写一律 403（实例身份不是浏览器会话——
    智能体通道只读的边界）；读正常返回。"""
    s = _bsession(INSPECTOR)
    wait_spawned(s, INSPECTOR)
    base = f"{ORIGIN}/user/{INSPECTOR}/{PLUGIN_API}"
    r = s.post(f"{base}/tasks", json={
        "category_id": _state["cat_id"], "assign_date": "2026-11-11",
        "title": "经插件代理建的任务", "dept_id": org,
        "issue_leader": ISSUER, "executor": EXECUTOR,
        "deadline": "2026-12-31",
    }, timeout=15)
    assert r.status_code == 403, f"{r.status_code} {r.text}"
    # 代理读：任务列表/详情照常（只读通道）
    tasks = s.get(f"{base}/tasks", timeout=15).json()["tasks"]
    tid = _state["task_id"]
    assert any(t["id"] == tid for t in tasks)
    r = s.get(f"{base}/task", params={"id": tid}, timeout=15)
    assert r.status_code == 200
    assert r.json()["code"]
    assert r.json()["dept_id"] == org


def test_panel_browser(org):
    """浏览器级验收：侧栏入口 → 面板渲染（部门名列是名不是
    数字 ID）→ 类别区块折叠 → 点行原地展开 → 侧边面板建单。"""
    tid = _state["task_id"]
    pw = sync_playwright().start()
    dsh = DshPage(pw)
    try:
        dsh.login(INSPECTOR, PW)
        # 先建平台会话（面板数据接口要 OAuth；S2 才有登录引导）
        dsh.page.goto(
            f"{ORIGIN}/services/platform/oauth_login",
            wait_until="domcontentloaded")
        dsh.open_dsh(INSPECTOR)
        dsh.open_supervision_panel(INSPECTOR)
        page = dsh.page
        # 部门名列显示部门名（/org 代理），不是数字 ID
        row = page.locator(f"[data-testid='sup-task-{tid}']")
        assert row.locator(f"text={DEPT}").count() > 0, \
            f"行里没有部门名: {row.inner_text()}"
        # 点行原地展开详情
        row.click()
        page.wait_for_selector(f"text=编号", timeout=15_000)
        row.click()
        # 类别区块折叠/展开（中途会话失效会回登录引导，
        # 补一趟 OAuth 往返再进来）
        cat_sel = f"[data-testid='sup-cat-{_state['cat_id']}']"
        if page.locator("[data-testid='sup-login']").count():
            page.locator("[data-testid='sup-login']").click()
            page.wait_for_url(lambda u: "/user/" in u, timeout=60_000)
            dsh.open_dsh(INSPECTOR)
            dsh.open_supervision_panel(INSPECTOR)
        page.wait_for_selector(cat_sel, timeout=30_000)
        cat = page.locator(cat_sel)
        cat.locator("div").first.click()
        assert row.count() == 0, "折叠后任务行还在"
        cat.locator("div").first.click()
        page.wait_for_selector(
            f"[data-testid='sup-task-{tid}']", timeout=15_000)
        # 侧边面板建单
        page.locator("[data-testid='sup-create']").click()
        page.wait_for_selector("[data-testid='sup-drawer']",
                               timeout=15_000)
        # 部门下拉列的是部门名（org 代理取数）
        # 部门控件列出部门名（org 代理取数；后续切片改为多选
        # 复选框，这里只断言抽屉里出现部门名）
        page.wait_for_selector(
            f"[data-testid='sup-drawer'] >> text={DEPT}",
            timeout=15_000)
        # 真填表提交——建单走浏览器会话（/services/platform），
        # 与"代理写 403"互不矛盾：代理是实例身份通道
        drawer = page.locator("[data-testid='sup-drawer']")
        ui_title = f"UI建单{uuid.uuid4().hex[:6]}"
        drawer.locator("input[type='date']").nth(0).fill("2026-11-18")
        drawer.locator("textarea").fill(ui_title)
        drawer.locator("select").nth(1).select_option(label=DEPT)
        drawer.locator("input[type='date']").nth(1).fill("2026-12-31")
        drawer.locator("button", has_text="提交").click()
        page.wait_for_selector(
            "[data-testid='sup-drawer']", state="detached",
            timeout=15_000)
        # 落库校验：新任务标题出现在列表接口里
        s2 = _bsession(INSPECTOR)
        tasks = s2.get(f"{SUP}/tasks", timeout=15).json()["tasks"]
        assert any(t["title"] == ui_title for t in tasks), \
            "UI 提交的任务没进列表"
    finally:
        dsh.close()
        pw.stop()
