"""S16 智能体查任务和起草进展。

逐项验收：
- /mcp 工具清单只有读类督办工具 + 草稿写——没有 submit/
  approve/score 类责任动作工具
- sup_tasks / sup_task_detail / sup_todos 按实例令牌身份
  返回本人可见范围
- sup_report_draft 只有该部门线执行人能写；草稿进 detail
  回读出来，且不是提交（填报仍 open）
- REST 草稿端点同样校验执行人；从实例凭证直接打平台的
  提交/审批端点仍然 403
"""

import json
import uuid

import pytest
import requests
from playwright.sync_api import sync_playwright

from browser import DshPage
from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, docker, login, stack
from test_a2_llm import _dsh_headless, instance_env, wait_spawned
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login

P = f"{ORIGIN}/services/supervision"
SUP = f"{P}/api/supervision"
MCP = f"{ORIGIN}/services/supervision/mcp"
PW = "s16-pass"
INSP = f"s16i{uuid.uuid4().hex[:4]}"
AD, HD, LD, EX, OUT = (
    f"s16{r}{uuid.uuid4().hex[:3]}" for r in ("a", "h", "l", "e", "o"))
EXB = f"s16b{uuid.uuid4().hex[:3]}"
DEPT = f"S16部{uuid.uuid4().hex[:3]}"

_state = {}


def _bs(u):
    s, _ = login(u, PW)
    assert _browser_login(s).status_code == 200
    return s


def _mcp(user, method, params=None, mid=1):
    """用用户实例的 JUPYTERHUB_API_TOKEN 直打平台 /mcp。"""
    wait_spawned(_bs(user), user)
    token = instance_env(user, "JUPYTERHUB_API_TOKEN")
    assert token, f"{user} 实例没拿到 JUPYTERHUB_API_TOKEN"
    r = requests.post(
        MCP, timeout=20,
        headers={"authorization": f"token {token}"},
        json={"jsonrpc": "2.0", "id": mid, "method": method,
              "params": params or {}})
    assert r.status_code == 200, f"{r.status_code} {r.text[:300]}"
    return r.json()


def _mcp_text(user, tool, args=None):
    r = _mcp(user, "tools/call", {"name": tool, "arguments": args or {}})
    if "error" in r:
        return None, r["error"]
    return json.loads(
        r["result"]["content"][0]["text"]), None


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in (INSP, AD, HD, LD, EX, OUT):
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
    r = si.post(f"{SUP}/categories", json={
        "name": f"S16类{uuid.uuid4().hex[:8]}",
        "code": f"AG{uuid.uuid4().hex[:8].upper()}",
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
    # 本部门任务（EX 执行）+ 另一部门任务（EX 不可见）
    for i in range(2):
        r = si.post(f"{SUP}/tasks", json={
            "category_id": _state["cat"],
            "title": f"S16任务{i}{uuid.uuid4().hex[:4]}",
            "assign_date": "2026-11-18", "dept_ids": [did],
            "deadline": "2026-12-31"}, timeout=15)
        assert r.status_code == 200, r.text
        code = r.json()["code"]
        tid = next(
            t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
            .json()["tasks"] if t["code"] == code)
        if i == 0:
            _state["tid"] = tid
    # 落实第一条：EX 执行人（产生 open 填报）
    r = _bs(AD).post(
        f"{SUP}/tasks/{_state['tid']}/accept", json={
            "dept_id": did, "executor": EX,
            "accept_criteria": "标准", "deadline": "2026-12-31",
            "feedback_freq": "每周"}, timeout=15)
    assert r.status_code == 200, r.text
    # 拨到周一生成期：weekly gen_day=1 在 assign_date 之后的首个
    # 生成日出 open 填报
    r = sa.post(f"{SUP}/_cycle", json={"date": "2026-11-23"},
                timeout=15)
    assert r.status_code == 200, f"cycle: {r.status_code} {r.text}"
    return did


def test_tool_list_has_no_duty_actions(org):
    """工具清单：读类 + 草稿；无提交/审批/评分工具。"""
    r = _mcp(INSP, "tools/list")
    names = [t["name"] for t in r["result"]["tools"]]
    for want in ("whoami", "sup_tasks", "sup_task_detail",
                 "sup_todos", "sup_report_draft"):
        assert want in names, f"缺工具 {want}: {names}"
    bad = [n for n in names if any(
        k in n for k in ("submit", "approve", "score", "accept"))]
    assert not bad, f"责任动作工具泄漏: {bad}"


def test_tasks_scoped_to_self(org):
    """sup_tasks 只回可见任务：EX 看到自己部门的，外人啥都没有。"""
    tasks, err = _mcp_text(EX, "sup_tasks")
    assert err is None
    titles = [t["title"] for t in tasks["tasks"]]
    assert any("S16任务0" in t for t in titles)
    # OUT 不属于任何线 → 只可能看到 0 条
    tasks2, err = _mcp_text(OUT, "sup_tasks")
    assert err is None
    assert not any("S16任务" in t["title"] for t in tasks2["tasks"])


def test_task_detail_and_todos(org):
    """详情带历次填报；待办里有待填报（EX 是执行人）。"""
    tid = _state["tid"]
    d, err = _mcp_text(EX, "sup_task_detail", {"task_id": tid})
    assert err is None, err
    assert d["id"] == tid and d["reports"], "详情没带填报"
    rep = next(r for r in d["reports"] if r["status"] == "open")
    _state["rid"] = rep["id"]
    todos, err = _mcp_text(EX, "sup_todos")
    assert err is None
    assert any(t["kind"] == "report_fill"
               and t["task_id"] == tid for t in todos)
    # 不可见任务 → 报错而非空数据
    d2, err2 = _mcp_text(OUT, "sup_task_detail", {"task_id": tid})
    assert d2 is None and err2 is not None


def test_draft_write_and_clear(org):
    """执行人写草稿 → 详情回读得到 → 提交后草稿清空；
    非执行人写草稿被拒。"""
    rid = _state["rid"]
    ok, err = _mcp_text(OUT, "sup_report_draft", {
        "report_id": rid, "progress_note": "不该写入"})
    assert ok is None and err is not None
    ok, err = _mcp_text(EX, "sup_report_draft", {
        "report_id": rid, "report_status": "推进中",
        "progress_note": "智能体起草：本周完成调研",
        "progress_pct": 30})
    assert err is None and ok == {"ok": True}
    # 执行人页面详情（browser）回读草稿
    se = _bs(EX)
    d = se.get(f"{SUP}/tasks/{_state['tid']}", timeout=15).json()
    rep = next(r for r in d["open_reports"] if r["id"] == rid)
    draft = json.loads(rep["draft"])
    assert draft["progress_note"] == "智能体起草：本周完成调研"
    assert rep["status"] == "open", "草稿被当成提交了"
    # 提交仍是执行人页面动作；提交后草稿清空
    r = se.post(f"{SUP}/reports/{rid}/submit", json={
        "report_status": "推进中",
        "progress_note": "人工确认后的进展",
        "progress_pct": 40}, timeout=15)
    assert r.status_code == 200, r.text
    d = se.get(f"{SUP}/tasks/{_state['tid']}", timeout=15).json()
    rep = d["current_report"]
    assert rep["id"] == rid
    assert rep["draft"] is None
    assert rep["progress_note"] == "人工确认后的进展"


def test_instance_token_cannot_submit(org):
    """从实例拿得到的最强凭证（JUPYTERHUB_API_TOKEN）直接打平台
    提交/审批：403——智能体通道没有责任动作入口。"""
    wait_spawned(_bs(EX), EX)
    token = instance_env(EX, "JUPYTERHUB_API_TOKEN")
    # 需要一条 open 填报 + active 审批步的现场：再起一任务
    # （fixture 类别 accept.steps 为空不产生审批步，此处专用
    # 带部门负责人审批步的类别）
    si = _state["insp"]
    r = si.post(f"{SUP}/categories", json={
        "name": f"S16审{uuid.uuid4().hex[:8]}",
        "code": f"AA{uuid.uuid4().hex[:8].upper()}",
        "config": {
            "columns": ["任务内容", "责任部门", "完成时限", "完成状态"],
            "required": ["任务内容", "责任部门", "完成时限"],
            "sources": ["manual"],
            "accept": {"steps": [{"role": "dept_head"}]},
            "report": {"periods": [{
                "period": "weekly", "gen_day": 1, "due_day": 5,
                "steps": []}]},
            "completion": {"steps": [], "score": False},
            "change": {"steps": []},
        }}, timeout=15)
    assert r.status_code == 201, r.text
    cat2 = r.json()["id"]
    r = si.post(f"{SUP}/tasks", json={
        "category_id": cat2,
        "title": f"S16禁写{uuid.uuid4().hex[:4]}",
        "assign_date": "2026-11-18", "dept_ids": [_state["dept"]],
        "deadline": "2026-12-31"}, timeout=15)
    assert r.status_code == 200
    code = r.json()["code"]
    tid = next(
        t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
        .json()["tasks"] if t["code"] == code)
    r = _bs(AD).post(f"{SUP}/tasks/{tid}/accept", json={
        "dept_id": _state["dept"], "executor": EX,
        "accept_criteria": "x", "deadline": "2026-12-31",
        "feedback_freq": "每周"}, timeout=15)
    assert r.status_code == 200
    d = _bs(EX).get(f"{SUP}/tasks/{tid}", timeout=15).json()
    # 审批/评分共用的步骤端点（本任务有 active 落实步）
    sid = next(s["id"] for s in d["steps"]
               if s["stage"] == "accept" and s["status"] == "active")
    h = {"authorization": f"token {token}"}
    for path in (
        f"{SUP}/tasks/{tid}/accept",
        f"{SUP}/steps/{sid}",
    ):
        r = requests.post(path, headers=h, json={}, timeout=15)
        assert r.status_code == 403, (
            f"{path} 实例凭证未被拒: {r.status_code}")
    # 负责人批过落实步 → 线 active → 拨期出填报，再验提交端点
    r = _bs(HD).post(f"{SUP}/steps/{sid}",
                     json={"action": "approve"}, timeout=15)
    assert r.status_code == 200, r.text
    r = _state["admin"].post(
        f"{SUP}/_cycle", json={"date": "2026-11-23"}, timeout=15)
    assert r.status_code == 200, r.text
    d = _bs(EX).get(f"{SUP}/tasks/{tid}", timeout=15).json()
    rid = d["open_reports"][0]["id"]
    r = requests.post(f"{SUP}/reports/{rid}/submit",
                      headers=h, json={}, timeout=15)
    assert r.status_code == 403, (
        f"submit 实例凭证未被拒: {r.status_code}")


def test_mock_llm_drives_sup_tool(org):
    """假模型服务触发平台工具调用：headless 会话让智能体调
    sup_tasks，工具结果回声进回复（证明工具链真实可用，
    不仅是 API 可达）。"""
    wait_spawned(_bs(EX), EX)
    r = _dsh_headless(EX, "MCP:sup_tasks")
    assert r.returncode == 0, (
        f"headless 失败:\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")
    assert "S16任务0" in r.stdout, (
        f"工具结果没带本人可见任务: {r.stdout[-800:]}")


def test_draft_prefill_browser(org):
    """sup_report_draft 写草稿 → 非执行人详情拿不到草稿；
    执行人回面板打开填报表单预填草稿，并真点"让智能体
    起草"验证新会话输入框带起草提示词。"""
    si = _state["insp"]
    # 专用执行人：前序用例给 EX 留过 headless DSH 会话，
    # 侧栏在带 headless 会话时再导航开新会话会渲染崩溃
    # （上游 DSH 问题），本条用全新用户规避。
    assert create_via_admin_page(
        _state["admin"], EXB, PW).status_code == 200
    r = si.post(f"{SUP}/tasks", json={
        "category_id": _state["cat"],
        "title": f"S16起草{uuid.uuid4().hex[:4]}",
        "assign_date": "2026-11-18", "dept_ids": [_state["dept"]],
        "deadline": "2026-12-31"}, timeout=15)
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    tid = next(
        t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
        .json()["tasks"] if t["code"] == code)
    assert _bs(AD).post(f"{SUP}/tasks/{tid}/accept", json={
        "dept_id": _state["dept"], "executor": EXB,
        "accept_criteria": "x", "deadline": "2026-12-31",
        "feedback_freq": "每周"}, timeout=15).status_code == 200
    _state["admin"].post(
        f"{SUP}/_cycle", json={"date": "2026-11-23"}, timeout=15)
    d = _bs(EXB).get(f"{SUP}/tasks/{tid}", timeout=15).json()
    rid = d["open_reports"][0]["id"]
    # MCP 直调写草稿（LLM→工具链路已由
    # test_mock_llm_drives_sup_tool 覆盖）
    ok, err = _mcp_text(EXB, "sup_report_draft", {
        "report_id": rid, "progress_note": "假模型起草内容",
        "progress_pct": 66})
    assert err is None and ok.get("ok") is True, err
    # 草稿只给执行人：专责详情看不到，执行人看得到
    d2 = si.get(f"{SUP}/tasks/{tid}", timeout=15).json()
    rep = next(x for x in d2["open_reports"] if x["id"] == rid)
    assert rep["draft"] is None, "非执行人详情带出了草稿"
    rep2 = next(x for x in _bs(EXB).get(
        f"{SUP}/tasks/{tid}", timeout=15)
        .json()["open_reports"] if x["id"] == rid)
    assert json.loads(rep2["draft"])["progress_pct"] == 66
    # MCP 通道同口径：reports[].draft 也收口——专责拿不到，
    # 执行人本人能拿到
    d3, err = _mcp_text(INSP, "sup_task_detail", {"task_id": tid})
    assert err is None
    mrep = next(r for r in d3.get("reports", []) if r["id"] == rid)
    assert mrep.get("draft") is None, "MCP 非执行人详情带出了草稿"
    d4, err = _mcp_text(EXB, "sup_task_detail", {"task_id": tid})
    assert err is None
    mrep2 = next(r for r in d4.get("reports", []) if r["id"] == rid)
    assert json.loads(mrep2["draft"])["progress_pct"] == 66
    # 浏览器打开填报表单 → 字段预填草稿
    pw = sync_playwright().start()
    dsh = DshPage(pw)
    try:
        dsh.login(EXB, PW)
        dsh.page.goto(f"{ORIGIN}/services/platform/oauth_login",
                      wait_until="domcontentloaded")
        dsh.open_dsh(EXB)
        dsh.open_supervision_panel(EXB)
        page = dsh.page
        page.wait_for_selector("[data-testid='sup-panel']",
                               timeout=30_000)
        page.locator(f"tr[data-testid='sup-task-{tid}']"
                     ).first.click()
        page.wait_for_selector("[data-testid='sup-report-form']",
                               timeout=30_000)
        assert page.locator(
            "[data-testid='sup-progress-note']"
        ).input_value() == "假模型起草内容"
        assert page.locator(
            "[data-testid='sup-report-draft-by-agent']"
        ).count() == 1
        # 点按钮 → 自动建默认工作区并在其中开新会话，
        # 会话输入框（Lexical contenteditable）预填起草提示词
        page.locator(
            "[data-testid='sup-report-draft-by-agent']").click()
        box = page.locator(
            "[role='textbox'], [contenteditable='true']").filter(
            has_text="请帮我起草督办任务")
        box.first.wait_for(state="visible", timeout=20_000)
        assert box.first.text_content().startswith(
            "请帮我起草督办任务")
    finally:
        dsh.close()
        pw.stop()
