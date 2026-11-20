"""S12 纪要/报告/批示件识别生成任务。

逐项验收：
- upload 来源类别上传 Word/PDF → 平台用文档模块（MarkItDown）
  转文本存 normalized，kind=doc
- 扫描件（转不出文字）→ 422 明确提示
- 非 upload 来源类别拒收文档；非专责 403
- 智能体经实例会话读文本、交候选表；确认才建任务——复用
  S11 的暂存/候选/确认机制和页面
"""

import subprocess
import uuid

import pytest
import requests

from test_a1_stack import (
    ADMIN, ADMIN_PW, ORIGIN, login, stack, wait_spawned,
)
from test_a4_admin import create_via_admin_page
from test_p1_platform import _browser_login

P = f"{ORIGIN}/services/supervision"
SUP = f"{P}/api/supervision"
PLUGIN_API = "api/dsh-web-supervision"
PW = "s12-pass"
INSP = f"s12i{uuid.uuid4().hex[:4]}"
AD, HD, LD, PR, OUT = (f"s12{r}{uuid.uuid4().hex[:3]}"
                       for r in ("a", "h", "l", "p", "o"))
DEPT = f"S12部{uuid.uuid4().hex[:3]}"
DEPT2 = f"S12配{uuid.uuid4().hex[:3]}"
DOCX = (__file__.rsplit("/", 1)[0] + "/ledgers/sample_minutes_纪要.docx")
BLANK_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]>>endobj\n"
    b"xref\n0 4\ntrailer<</Size 4/Root 1 0 R>>\n%%EOF")

_state = {}


def _bs(u):
    s, _ = login(u, PW)
    assert _browser_login(s).status_code == 200
    return s


def _upload(s, cat_id, fname, data, ctype):
    return s.post(
        f"{SUP}/imports",
        files={"file": (fname, data, ctype)},
        data={"category_id": str(cat_id)}, timeout=30)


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
        assert sa.put(f"{P}/api/admin/departments/{did2}/roles",
                      json={role: user}, timeout=15).status_code == 200
    _state["dept2"] = did2
    assert sa.put(f"{P}/api/admin/org/principal",
                  json={"username": PR}, timeout=15).status_code == 200
    assert sa.put(f"{P}/api/admin/org/inspectors",
                  json={"usernames": [INSP]}, timeout=15).status_code == 200
    _state["insp"] = _bs(INSP)
    _state["dept"] = did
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
            ("cat_up", "UD", ["upload"]),
            ("cat_sheet", "US", ["sheet"])):
        cfg = dict(base_cfg, sources=sources)
        if key == "cat_up":
            cfg["levels"] = [{"name": "板块"}]
        r = si.post(f"{SUP}/categories", json={
            "name": f"S12{code}{uuid.uuid4().hex[:3]}",
            "code": f"{code}{uuid.uuid4().hex[:3].upper()}",
            "config": cfg}, timeout=15)
        assert r.status_code == 201, r.text
        _state[key] = r.json()["id"]
    return did


def test_docx_upload_extracts_text(org):
    """docx 纪要上传 → kind=doc + MarkItDown 文本。"""
    with open(DOCX, "rb") as f:
        r = _upload(_state["insp"], _state["cat_up"],
                    "minutes.docx", f.read(),
                    "application/vnd.openxmlformats-officedocument"
                    ".wordprocessingml.document")
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    b = r.json()
    assert b["kind"] == "doc"
    assert "议定事项" in b["text"]
    assert "信息化建设方案" in b["text"]
    _state["iid"] = b["id"]


def test_scanned_pdf_clear_error(org):
    """转不出文字的 PDF（扫描件形态）→ 422 明确提示。"""
    r = _upload(_state["insp"], _state["cat_up"],
                "scan.pdf", BLANK_PDF, "application/pdf")
    assert r.status_code == 422
    assert "extractable text" in r.json()["error"]


def test_doc_on_sheet_category_rejected(org):
    """sheet-only 类别拒收文档（来源门控）。"""
    r = _upload(_state["insp"], _state["cat_sheet"],
                "m.docx", b"PK\x03\x04fake", "application/octet-stream")
    assert r.status_code == 403
    so = _bs(OUT)
    with open(DOCX, "rb") as f:
        r = _upload(so, _state["cat_up"], "m.docx", f.read(),
                    "application/octet-stream")
    assert r.status_code == 403  # 非专责


def test_agent_proposes_and_confirm(org):
    """智能体读纪要文本、交候选（含交办时间）；专责确认建任务。"""
    iid = _state["iid"]
    s, _ = login(INSP, PW)
    wait_spawned(s, INSP)
    base = f"{ORIGIN}/user/{INSP}/{PLUGIN_API}"
    detail = None
    for _ in range(60):
        r = s.get(f"{base}/import?id={iid}", timeout=15)
        if r.status_code == 200:
            detail = r.json()
            break
        import time as _t
        _t.sleep(1)
    assert detail is not None
    assert detail["kind"] == "doc"
    assert "议定事项" in detail["normalized"]["text"]
    # 智能体给出候选：条目 + 交办时间 + 建议部门
    title = f"完成信息化建设方案编制{uuid.uuid4().hex[:4]}"
    r = s.post(f"{base}/import?id={iid}", json={
        "candidates": [{
            "title": title, "dept_names": [DEPT],
            "assist_names": [DEPT2],
            "assign_date": "2026-11-18", "deadline": "2026-11-30",
            "classify": ["板块A"],
            "status": "推进中"}]}, timeout=15)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    si = _state["insp"]
    r = si.post(f"{SUP}/imports/{iid}/confirm", timeout=20)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    tasks = si.get(f"{SUP}/tasks", timeout=15).json()["tasks"]
    t = next((x for x in tasks if x["title"] == title), None)
    assert t is not None
    assert t["assign_date"] == "2026-11-18"
    assert t["deadline"] == "2026-11-30"
    assert t["classify"] == ["板块A"]
    # 配合部门落成 assist 线
    d = si.get(f"{SUP}/tasks/{t['id']}", timeout=15).json()
    kinds = {(l["dept_id"], l["kind"]) for l in d["dept_lines"]}
    assert (_state["dept2"], "assist") in kinds, d["dept_lines"]


def test_unsupported_doc_ext_rejected(org):
    """.doc/.pptx 名义收了也只能 400——不接受，给清楚提示。"""
    for fname in ("m.doc", "m.pptx"):
        r = _upload(_state["insp"], _state["cat_up"], fname,
                    b"PK\x03\x04fake", "application/octet-stream")
        assert r.status_code == 400, (fname, r.status_code)
        assert "unsupported" in r.json()["error"], r.text


def test_skill_installed_in_instance(org):
    """sup-doc-import 技能随实例启动同步进 $DSH_HOME/skills，
    智能体技能根可见。"""
    s, _ = login(INSP, PW)
    wait_spawned(s, INSP)
    out = subprocess.run(
        ["docker", "exec", f"dsh-web-{INSP}",
         "test", "-f",
         "/home/dsh/.dsh/skills/sup-doc-import/SKILL.md"],
        capture_output=True)
    assert out.returncode == 0, (
        f"技能未装进实例: {out.stderr.decode()[:300]}")
