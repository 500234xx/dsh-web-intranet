"""S19 月报生成、修改、提交。

逐项验收：
- 专责发起某月一期（可指定模板）→ 每部门一份；全部章节都
  可编辑（不只首章）；附表按部门线生成——责任线取该线当月
  最新填报，配合线取该线的配合进展 notes
- 首章开头统计句平台直算（月度会布置=当月交办责任线；
  年度重点=年度类类别），保存/草稿都不能覆盖
- 编辑锁只放一人；他人拿到"某某正在编辑"
- 智能体经 MCP sup_mreport_draft 写 sections（实例身份）；
  外人被拒
- 负责人确认提交；专责退回置"已退回"；部门管理员不能替
  提交
- 专责看各部门状态列表
- 本月工作计划条目转下月 dept 申报候选——部门填写人可用
- 模板维护：建/改/停用/删（被引用模板停用语义）
"""

import json
import uuid

import pytest
import requests

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, docker, login, stack
from test_a2_llm import instance_env, wait_spawned
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login

P = f"{ORIGIN}/services/supervision"
SUP = f"{P}/api/supervision"
MCP = f"{ORIGIN}/services/supervision/mcp"
PW = "s19-pass"
INSP = f"s19i{uuid.uuid4().hex[:4]}"
AD, HD, EX, OTHER = (
    f"s19{r}{uuid.uuid4().hex[:3]}" for r in ("a", "h", "e", "o"))
AD2 = f"s19a2{uuid.uuid4().hex[:3]}"
DEPT = f"S19部{uuid.uuid4().hex[:3]}"
DEPT2 = f"S19乙{uuid.uuid4().hex[:3]}"

_state = {}


def _bs(u):
    s, _ = login(u, PW)
    assert _browser_login(s).status_code == 200
    return s


def _mcp_text(user, tool, args=None):
    """用用户实例的 JUPYTERHUB_API_TOKEN 直打平台 /mcp 调工具。"""
    wait_spawned(_bs(user), user)
    token = instance_env(user, "JUPYTERHUB_API_TOKEN")
    assert token, f"{user} 实例没拿到 JUPYTERHUB_API_TOKEN"
    r = requests.post(
        MCP, timeout=20,
        headers={"authorization": f"token {token}"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
              "params": {"name": tool, "arguments": args or {}}})
    assert r.status_code == 200, f"{r.status_code} {r.text[:300]}"
    b = r.json()
    if "error" in b:
        return None, b["error"]
    return json.loads(b["result"]["content"][0]["text"]), None


def _cat(si, sources=("manual",), name=None, code=None):
    r = si.post(f"{SUP}/categories", json={
        "name": name or f"S19类{uuid.uuid4().hex[:3]}",
        "code": code or f"MR{uuid.uuid4().hex[:3].upper()}",
        "config": {
            "columns": ["任务内容", "责任部门", "完成时限", "完成状态"],
            "required": ["任务内容", "责任部门", "完成时限"],
            "sources": list(sources),
            "accept": {"steps": []},
            "report": {"periods": [{
                "period": "weekly", "gen_day": 1, "due_day": 5,
                "steps": []}]},
            "completion": {"steps": [], "score": False},
            "change": {"steps": []},
        }}, timeout=15)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _task(si, cat, dept_ids, title, assign="2026-11-05",
          assist=None, deadline="2026-12-31"):
    r = si.post(f"{SUP}/tasks", json={
        "category_id": cat, "title": title,
        "assign_date": assign, "dept_ids": dept_ids,
        "assist_dept_ids": assist or [],
        "lead_leader": HD, "deadline": deadline}, timeout=15)
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    return next(
        t["id"] for t in si.get(f"{SUP}/tasks", timeout=15)
        .json()["tasks"] if t["code"] == code)


@pytest.fixture(scope="module")
def org(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    for u in (INSP, AD, AD2, HD, EX, OTHER):
        assert create_via_admin_page(sa, u, PW).status_code == 200
    _browser_login(sa)
    for dn, pairs in ((DEPT, (("admin", AD), ("head", HD))),
                      (DEPT2, (("admin", AD2),))):
        r = sa.post(f"{P}/api/admin/departments",
                    json={"name": dn}, timeout=15)
        did = r.json()["id"]
        for role, user in pairs:
            assert sa.put(f"{P}/api/admin/departments/{did}/roles",
                          json={role: user},
                          timeout=15).status_code == 200
        _state["dept" if dn == DEPT else "dept2"] = did
    assert sa.put(f"{P}/api/admin/org/inspectors",
                  json={"usernames": [INSP]}, timeout=15).status_code == 200
    _state["admin"] = sa
    si = _bs(INSP)
    _state["insp"] = si
    _state["cat"] = _cat(si)
    _state["catd"] = _cat(si, ("dept",))
    # 年度类类别：出厂 code NDMB（名含"年度"）
    _state["caty"] = _cat(
        si, name=f"S19年度目标任务{uuid.uuid4().hex[:3]}",
        code=f"NDMB{uuid.uuid4().hex[:3].upper()}")
    dept, dept2 = _state["dept"], _state["dept2"]
    # DEPT 一条责任线任务 + 当月进展（附表自动填的数据源）
    tid = _task(si, _state["cat"], [dept],
                f"S19任务{uuid.uuid4().hex[:4]}")
    _state["tid"] = tid
    r = _bs(AD).post(f"{SUP}/tasks/{tid}/accept", json={
        "dept_id": dept, "executor": EX,
        "accept_criteria": "x", "deadline": "2026-12-31",
        "feedback_freq": "每周"}, timeout=15)
    assert r.status_code == 200, r.text
    sa.post(f"{SUP}/_cycle", json={"date": "2026-11-23"},
            timeout=15)
    se = _bs(EX)
    d = se.get(f"{SUP}/tasks/{tid}", timeout=15).json()
    rid = d["open_reports"][0]["id"]
    r = se.post(f"{SUP}/reports/{rid}/submit", json={
        "report_status": "推进中",
        "progress_note": "11月完成需求评审",
        "progress_pct": 60}, timeout=15)
    assert r.status_code == 200
    # 配合线数据源：DEPT2 责任、DEPT 配合；DEPT 在自己线上记
    # 配合进展（应进 DEPT 的附表，责任部门列显示 DEPT2）
    tid2 = _task(si, _state["cat"], [dept2],
                 f"S19配合{uuid.uuid4().hex[:4]}", assist=[dept])
    _state["tid2"] = tid2
    r = _bs(AD).post(f"{SUP}/tasks/{tid2}/notes", json={
        "dept_id": dept, "note": "配合材料已提供"}, timeout=15)
    assert r.status_code == 200, r.text
    return did


def test_issue_generates_per_dept(org):
    """发起一期 → 每部门一份、全部章节可编辑；DEPT 附表带
    责任线当月进展 + 配合线 notes（责任部门列是 DEPT2）。"""
    si = _state["insp"]
    # 期次全局唯一：从 2030-01 起顺找空月（共享库多轮跑）
    month = None
    for i in range(240):
        cand = f"{2030 + i // 12}-{i % 12 + 1:02d}"
        r = si.post(f"{SUP}/mreport/issues",
                    json={"month": cand}, timeout=30)
        if r.status_code == 200:
            month = cand
            break
        assert r.status_code == 409, r.text
    assert month, "no free month"
    _state["month"] = month
    items = si.get(f"{SUP}/mreports?month={month}",
                   timeout=15).json()["items"]
    depts = {i["dept_name"] for i in items}
    assert DEPT in depts and DEPT2 in depts
    mine = next(i for i in items if i["dept_name"] == DEPT)
    _state["rid"] = mine["id"]
    assert mine["status"] == "draft"
    d = si.get(f"{SUP}/mreports/{mine['id']}", timeout=15).json()
    # 全部章节种子——不只首章
    assert set(d["sections"]) == {
        "上月工作开展情况", "本月工作计划", "工作提醒",
        "存在问题及建议"}
    assert d["section_order"][0] == "上月工作开展情况"
    # 附表按部门线生成
    tb = d["tables"][0]
    assert "年度重点工作开展情况表" == tb["name"]
    resp_row = next(
        r for r in tb["rows"] if "S19任务" in r["任务内容"])
    assert resp_row["工作进展"] == "11月完成需求评审"
    assert resp_row["责任部门"] == DEPT
    assist_row = next(
        r for r in tb["rows"] if "S19配合" in r["任务内容"])
    assert assist_row["工作进展"] == "配合材料已提供"
    assert assist_row["责任部门"] == DEPT2
    # 统计句在首章开头、平台直算字段一并下发
    sec = d["sections"]["上月工作开展情况"]
    assert "上月月度会布置" in sec and "正常推进" in sec
    assert d["stats"].startswith("上月月度会布置")


def test_stats_sentence_numbers(org):
    """统计句数字真实：当月交办任务计入"月度会布置"，
    年度类（NDMB）任务计入"年度重点工作"。"""
    si = _state["insp"]
    month = _state["month"]
    # 期次生成后再落一条当月交办的年度类任务 → 详情实时直算
    y, m = (int(x) for x in month.split("-"))
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    _task(si, _state["caty"], [_state["dept"]],
          f"S19年度{uuid.uuid4().hex[:4]}", assign=f"{month}-05",
          deadline=f"{ny:04d}-{nm:02d}-15")
    d = si.get(f"{SUP}/mreports/{_state['rid']}",
               timeout=15).json()
    assert d["stats"] == (
        "上月月度会布置1项、正常推进1项；"
        "承担年度重点工作1项、正常推进1项、滞后0项。")


def test_edit_lock_exclusive(org):
    """同一时间只一人编辑：AD 拿锁后 AD2/OTHER 编辑被拒；
    保存时统计句不被覆盖。"""
    rid = _state["rid"]
    sa = _bs(AD)
    r = sa.post(f"{SUP}/mreports/{rid}/lock", timeout=15)
    assert r.status_code == 200
    # 别的部门管理员拿不到 DEPT 的锁
    r = _bs(AD2).post(f"{SUP}/mreports/{rid}/lock", timeout=15)
    assert r.status_code == 403
    # 无关用户也被拒
    r = _bs(OTHER).post(f"{SUP}/mreports/{rid}/lock", timeout=15)
    assert r.status_code == 403
    # 同一人重入没问题；保存正文+附表——首章只写正文，
    # 统计句由平台重拼
    r = sa.post(f"{SUP}/mreports/{rid}/lock", timeout=15)
    assert r.status_code == 200
    d = sa.get(f"{SUP}/mreports/{rid}", timeout=15).json()
    secs = d["sections"]
    secs["上月工作开展情况"] = "手工写的开展情况正文"
    secs["本月工作计划"] = "下月完成联调\\n推进验收"
    tbs = d["tables"]
    tbs[0]["rows"][0]["工作进展"] = "11月底补充：联调环境已通"
    r = sa.put(f"{SUP}/mreports/{rid}", json={
        "sections": secs, "tables": tbs}, timeout=15)
    assert r.status_code == 200, r.text
    d = sa.get(f"{SUP}/mreports/{rid}", timeout=15).json()
    first = d["sections"]["上月工作开展情况"]
    assert first.startswith(d["stats"])
    assert "手工写的开展情况正文" in first
    assert d["sections"]["本月工作计划"].startswith("下月完成联调")
    assert "联调环境已通" in d["tables"][0]["rows"][0]["工作进展"]


def test_draft_by_agent(org):
    """部门角色的智能体经 MCP sup_mreport_draft 写 sections；
    外人被拒；统计句不被草稿覆盖。"""
    rid = _state["rid"]
    ok, err = _mcp_text(OTHER, "sup_mreport_draft", {
        "mreport_id": rid, "sections": {"工作提醒": "x"}})
    assert ok is None and err["code"] == -32003
    ok, err = _mcp_text(HD, "sup_mreport_draft", {
        "mreport_id": rid,
        "sections": {
            "上月工作开展情况": "草稿想顶掉统计句的正文",
            "存在问题及建议": "智能体起草的问题"}})
    assert err is None and ok["ok"]
    d = _bs(AD).get(f"{SUP}/mreports/{rid}", timeout=15).json()
    first = d["sections"]["上月工作开展情况"]
    assert first.startswith(d["stats"])
    assert "草稿想顶掉统计句的正文" in first
    assert d["sections"]["存在问题及建议"] == "智能体起草的问题"
    # 草稿不提交——状态仍 draft
    assert d["status"] == "draft"


def test_head_submit_inspector_reject(org):
    """负责人确认提交；专责退回置"已退回"；部门管理员不能
    替提交。"""
    rid = _state["rid"]
    # AD（管理员）不是负责人 → 403
    r = _bs(AD).post(f"{SUP}/mreports/{rid}/submit",
                     json={}, timeout=15)
    assert r.status_code == 403
    r = _bs(HD).post(f"{SUP}/mreports/{rid}/submit",
                     json={}, timeout=15)
    assert r.status_code == 200, r.text
    items = _state["insp"].get(
        f"{SUP}/mreports?month={_state['month']}",
        timeout=15).json()["items"]
    mine = next(i for i in items if i["id"] == rid)
    assert mine["status"] == "submitted"
    # 专责退回 → 已退回（不再回到 draft）
    r = _state["insp"].post(f"{SUP}/mreports/{rid}/submit",
                            json={"action": "reject"}, timeout=15)
    assert r.status_code == 200
    d = _state["insp"].get(f"{SUP}/mreports/{rid}", timeout=15).json()
    assert d["status"] == "rejected"
    assert d["editor"] is None


def test_plan_to_task_candidates(org):
    """"本月工作计划"逐行转下月 dept 申报候选——部门填写人
    （管理员）就能转；无关用户 403。"""
    rid = _state["rid"]
    r = _bs(OTHER).post(f"{SUP}/mreports/{rid}/plan-tasks",
                        json={"items": ["x"]}, timeout=15)
    assert r.status_code == 403
    r = _bs(AD).post(
        f"{SUP}/mreports/{rid}/plan-tasks",
        json={"items": ["下月完成联调", "推进验收"]},
        timeout=15)
    assert r.status_code == 200, r.text
    codes = r.json()["codes"]
    assert len(codes) == 2
    tasks = _state["insp"].get(
        f"{SUP}/tasks", timeout=15).json()["tasks"]
    mine = [t for t in tasks if t["code"] in codes]
    assert len(mine) == 2
    assert all(t["self_declared"] for t in mine)
    y, m = (int(x) for x in _state["month"].split("-"))
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    expect = f"{ny:04d}-{nm:02d}-01"
    assert all(t["assign_date"] == expect for t in mine)


def test_template_crud_and_issue_pick(org):
    """模板维护：建/改/停启用/删；发起期次可指定模板并按其
    章节+附表种子。"""
    si = _state["insp"]
    cfg = {
        "sections": ["本月情况", "下月计划"],
        "tables": [{"name": "附表A",
                    "columns": ["任务内容", "责任部门"]}]}
    r = si.post(f"{SUP}/mreport/templates",
                json={"name": f"S19模板{uuid.uuid4().hex[:3]}",
                      "config": cfg}, timeout=15)
    assert r.status_code == 200, r.text
    tid = r.json()["id"]
    # 改名
    nname = f"S19改{uuid.uuid4().hex[:3]}"
    r = si.put(f"{SUP}/mreport/templates/{tid}",
               json={"name": nname}, timeout=15)
    assert r.status_code == 200
    # 停用
    r = si.put(f"{SUP}/mreport/templates/{tid}",
               json={"enabled": False}, timeout=15)
    assert r.status_code == 200
    tpls = {t["id"]: t for t in si.get(
        f"{SUP}/mreport/templates", timeout=15).json()["templates"]}
    assert tpls[tid]["name"] == nname and not tpls[tid]["enabled"]
    # 启用回来再发起期次（按此模板种子）
    r = si.put(f"{SUP}/mreport/templates/{tid}",
               json={"enabled": True}, timeout=15)
    assert r.status_code == 200
    month = None
    for i in range(240):
        cand = f"{2070 + i // 12}-{i % 12 + 1:02d}"
        r = si.post(f"{SUP}/mreport/issues", json={
            "month": cand, "template_id": tid}, timeout=30)
        if r.status_code == 200:
            month = cand
            break
        assert r.status_code == 409, r.text
    assert month, "no free month"
    items = si.get(f"{SUP}/mreports?month={month}",
                   timeout=15).json()["items"]
    mine = next(i for i in items if i["dept_name"] == DEPT)
    d = si.get(f"{SUP}/mreports/{mine['id']}", timeout=15).json()
    assert set(d["sections"]) == {"本月情况", "下月计划"}
    assert d["tables"][0]["name"] == "附表A"
    assert d["tables"][0]["columns"] == ["任务内容", "责任部门"]
    # 被期次引用的模板：删→停用而不是物理删
    r = si.delete(f"{SUP}/mreport/templates/{tid}", timeout=15)
    assert r.status_code == 200
    assert r.json().get("disabled") is True
    tpls = {t["id"]: t for t in si.get(
        f"{SUP}/mreport/templates", timeout=15).json()["templates"]}
    assert tid in tpls and not tpls[tid]["enabled"]
    # 未被引用的模板：物理删除
    r = si.post(f"{SUP}/mreport/templates", json={
        "name": f"S19临时{uuid.uuid4().hex[:3]}",
        "config": {"sections": ["一段"], "tables": []}}, timeout=15)
    tmp = r.json()["id"]
    r = si.delete(f"{SUP}/mreport/templates/{tmp}", timeout=15)
    assert r.json() == {"ok": True}
    ids = [t["id"] for t in si.get(
        f"{SUP}/mreport/templates", timeout=15).json()["templates"]]
    assert tmp not in ids
