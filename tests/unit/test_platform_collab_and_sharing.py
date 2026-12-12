"""平台级 Univer 多人实时协同文档（Plan B1）与资料库原地「共享协同」全量单测（ADR 0010）。"""

from __future__ import annotations

import base64
import hashlib
import importlib
import io
from pathlib import Path

from docx import Document as DocxDocument
from fastapi.testclient import TestClient
import openpyxl
import pytest
from sqlalchemy import text
from starlette.websockets import WebSocketDisconnect


def _make_sample_docx() -> bytes:
    doc = DocxDocument()
    doc.add_heading("2026年12月重点工作月报", level=1)
    doc.add_paragraph("总体进展顺利，各项节点按期推进。")
    tbl = doc.add_table(rows=3, cols=3)
    tbl.cell(0, 0).text = "序号"
    tbl.cell(0, 1).text = "任务名称"
    tbl.cell(0, 2).text = "本月进展"
    tbl.cell(1, 0).text = "1"
    tbl.cell(1, 1).text = "核心平台升级"
    tbl.cell(1, 2).text = "完成方案设计"
    tbl.cell(2, 0).text = "2"
    tbl.cell(2, 1).text = "安全合规核查"
    tbl.cell(2, 2).text = "待填报"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_sample_xlsx() -> bytes:
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "汇总"
    ws1["A1"] = "部门"
    ws1["B1"] = "完成数"
    ws1["A2"] = "研发组"
    ws1["B2"] = 12
    ws1["A3"] = "安监部"
    ws1["B3"] = 8
    ws1["A4"] = "合计"
    ws1["B4"] = "=SUM(B2:B3)"
    ws2 = wb.create_sheet("明细")
    ws2["A1"] = "编号"
    ws2["A2"] = "T-001"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture()
def collab_env(tmp_path, monkeypatch):
    db_file = tmp_path / "collab.db"
    collab_dir = tmp_path / "collab_data"
    shared_dir = tmp_path / "shared_lib"
    user_root = tmp_path / "users"
    for u in ("alice", "bob", "charlie", "david", "outsider"):
        (user_root / u / "workspace").mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("DSH_COLLAB_DATA_DIR", str(collab_dir))
    monkeypatch.setenv("DSH_SHARED_LIBRARY_DIR", str(shared_dir))
    monkeypatch.setenv("DSH_USER_DATA_ROOT", str(user_root))
    monkeypatch.setenv("DSH_UNIVER_COLLAB_URL", "http://127.0.0.1:19999")  # 离线单测不依赖远端服务
    monkeypatch.setenv("DSH_DEFAULT_ACCESS_MODE", "all")
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_ISC_BASE", "http://mock-isc:9100")
    monkeypatch.setenv("DSH_ISC_PUBLIC_BASE", "http://127.0.0.1:9100")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://127.0.0.1:18081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "hub-tok")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://dsh.test.local")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "platform-master-tok-001")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "platform-signing-secret-32bytes!!")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-litellm-test")

    import app.main as main_mod

    importlib.reload(main_mod)
    with main_mod.engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS isc_users (user_id TEXT PRIMARY KEY,"
                " login_name TEXT, real_name TEXT, user_status TEXT,"
                " bizorg_id TEXT, position_name TEXT,"
                " position_code TEXT DEFAULT '', duty TEXT DEFAULT '',"
                " employ_no TEXT DEFAULT '', base_org_id TEXT DEFAULT '',"
                " email TEXT DEFAULT '', mobile TEXT DEFAULT '', job TEXT DEFAULT '',"
                " is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS isc_bizorgs (bizorg_id TEXT PRIMARY KEY,"
                " bizorg_name TEXT, parent_bizorg_id TEXT, bizorg_type TEXT,"
                " bizorg_code TEXT DEFAULT '', short_name TEXT DEFAULT '',"
                " bizorg_catlog TEXT DEFAULT '', sort_no TEXT DEFAULT '',"
                " base_org_code TEXT DEFAULT '', bizorg_desc TEXT DEFAULT '',"
                " is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS isc_user_orgs (user_id TEXT, bizorg_id TEXT,"
                " is_primary INTEGER DEFAULT 0, update_date TEXT DEFAULT '',"
                " PRIMARY KEY (user_id, bizorg_id))"
            )
        )

    from app.foundation import IscSyncStore

    isc = IscSyncStore(main_mod.engine)
    isc.apply(
        "syncBizOrganization",
        [
            {"BIZORG_ID": "org_co", "BIZORG_NAME": "测试分公司", "BIZORG_CATLOG": "1", "PARENT_BIZORG_ID": ""},
            {"BIZORG_ID": "org_dev", "BIZORG_NAME": "研发部", "BIZORG_CATLOG": "2", "PARENT_BIZORG_ID": "org_co"},
            {"BIZORG_ID": "org_sec", "BIZORG_NAME": "安监部", "BIZORG_CATLOG": "2", "PARENT_BIZORG_ID": "org_co"},
        ],
    )
    isc.apply(
        "syncUser",
        [
            {"USER_ID": "u1", "LOGIN_NAME": "alice", "REAL_NAME": "张爱丽", "USER_STATUS": "1", "BIZORG_ID": "org_dev"},
            {"USER_ID": "u2", "LOGIN_NAME": "bob", "REAL_NAME": "李伯文", "USER_STATUS": "1", "BIZORG_ID": "org_dev"},
            {"USER_ID": "u3", "LOGIN_NAME": "charlie", "REAL_NAME": "王查理", "USER_STATUS": "1", "BIZORG_ID": "org_sec"},
            {"USER_ID": "u4", "LOGIN_NAME": "david", "REAL_NAME": "赵大伟", "USER_STATUS": "1", "BIZORG_ID": "org_sec"},
            {"USER_ID": "u5", "LOGIN_NAME": "outsider", "REAL_NAME": "外部人员", "USER_STATUS": "1", "BIZORG_ID": "org_co"},
        ],
    )

    # 初始化测试表并注册一个业务场景服务令牌（模拟独立业务应用）
    main_mod.service_store.ensure()
    main_mod.audit_store.ensure()
    main_mod.library_store.ensure()
    main_mod.collab_store.ensure()
    main_mod.share_store.ensure()
    main_mod.automation_key_store.ensure()
    main_mod._seed_internal_roles()
    svc_tok = main_mod.service_store.register("admin", "biz-app-a", "http://biz-app-a:8000", title="业务应用A")["token"]

    def _cookie_for(username: str) -> dict[str, str]:
        return {"Cookie": f"{main_mod.SESSION_COOKIE}={main_mod.signer.dumps({'u': username})}"}

    client = TestClient(main_mod.app)
    return {
        "mod": main_mod,
        "client": client,
        "svc_tok": svc_tok,
        "master_tok": "platform-master-tok-001",
        "cookie_for": _cookie_for,
        "user_root": user_root,
    }


def test_collab_codec_docx_and_xlsx_lossless_roundtrip():
    from app.collab_codec import (
        bytes_to_collab_state,
        collab_state_to_bytes,
        docx_bytes_to_state,
        xlsx_bytes_to_state,
    )

    raw_docx = _make_sample_docx()
    state = bytes_to_collab_state(raw_docx, "docx", "月报.docx")
    assert state["kind"] == "docx"
    assert state["blocks"][0]["type"] == "heading"
    assert state["blocks"][0]["text"] == "2026年12月重点工作月报"
    tbl_blocks = [b for b in state["blocks"] if b["type"] == "table"]
    assert len(tbl_blocks) == 1
    assert tbl_blocks[0]["rows"][2][2] == "待填报"

    # 模拟多人修改表格单元格后导出回 .docx
    tbl_blocks[0]["rows"][2][2] = "已完成核查并归档"
    exported = collab_state_to_bytes(state, "docx")
    re_parsed = docx_bytes_to_state(exported, "月报.docx")
    re_tbl = [b for b in re_parsed["blocks"] if b["type"] == "table"][0]
    assert re_tbl["rows"][1][1] == "核心平台升级"
    assert re_tbl["rows"][2][2] == "已完成核查并归档"

    # .xlsx 多工作表 + 公式往返
    raw_xlsx = _make_sample_xlsx()
    x_state = bytes_to_collab_state(raw_xlsx, "xlsx", "统计.xlsx")
    assert len(x_state["sheets"]) == 2
    assert x_state["sheets"][0]["rows"][3][1] == "=SUM(B2:B3)"
    x_state["sheets"][0]["rows"][2][1] = 15
    x_out = collab_state_to_bytes(x_state, "xlsx")
    re_x = xlsx_bytes_to_state(x_out, "统计.xlsx")
    assert re_x["sheets"][0]["rows"][2][1] == 15
    assert re_x["sheets"][0]["rows"][3][1] == "=SUM(B2:B3)"
    assert re_x["sheets"][1]["name"] == "明细"

    # 损坏文件必须 Fail-Loud
    with pytest.raises(ValueError):
        bytes_to_collab_state(b"not-a-valid-zip-docx", "docx", "bad.docx")


def test_open_collab_app_isolated_acl_lock_export_rollback_and_save_to_library(collab_env):
    tc: TestClient = collab_env["client"]
    svc_h = {"Authorization": f"Bearer {collab_env['svc_tok']}"}
    cookie_for = collab_env["cookie_for"]

    # 1. 上层独立业务应用创建 app_isolated 协同房（按人 + 按部门展开）
    raw_docx = _make_sample_docx()
    create_resp = tc.post(
        "/services/platform/api/open/v1/collab/docs",
        headers=svc_h,
        json={
            "title": "研发部-2026-12月报.docx",
            "doc_type": "docx",
            "source_app": "biz-app-a",
            "source_ref": "report-2026-12-dev",
            "visibility_scope": "app_isolated",
            "content_b64": base64.b64encode(raw_docx).decode("ascii"),
            "acl": [
                {"username": "alice", "role": "editor"},
                {"username": "bob", "role": "viewer"},
            ],
            "dept_ids": ["org_sec"],
            "dept_role": "editor",
        },
    )
    assert create_resp.status_code == 200, create_resp.text
    created = create_resp.json()
    cid = created["collab_id"]
    assert created["visibility_scope"] == "app_isolated"
    acl_map = {a["username"]: a["role"] for a in created["acl"]}
    assert acl_map["alice"] == "editor"
    assert acl_map["bob"] == "viewer"
    assert acl_map["charlie"] == "editor"  # 从 org_sec 展开
    assert acl_map["david"] == "editor"  # 从 org_sec 展开
    assert "outsider" not in acl_map

    # 2. 关键隔离断言：app_isolated 协同房绝不出现在任何人的个人资料库共享列表中
    for u in ("alice", "bob", "charlie"):
        r_sh = tc.get("/services/platform/api/library/shares", headers=cookie_for(u))
        assert r_sh.status_code == 200
        body_sh = r_sh.json()
        assert body_sh["owned"] == []
        assert body_sh["shared_with_me"] == []

    # 3. 越权拦截：outsider 访问元信息、导出、浏览器 view 与 WS 一律 403
    assert tc.get(f"/services/platform/api/open/v1/collab/docs/{cid}", headers=cookie_for("outsider")).status_code == 403
    assert tc.get(f"/services/platform/api/open/v1/collab/docs/{cid}/export", headers=cookie_for("outsider")).status_code == 403
    assert tc.get(f"/services/platform/collab/view/{cid}", headers=cookie_for("outsider")).status_code == 403
    with pytest.raises(WebSocketDisconnect):
        with tc.websocket_connect(f"/services/platform/collab/ws/{cid}", headers=cookie_for("outsider")):
            pass

    # 4. 只读成员 bob 不可写入，可读取导出
    assert tc.get(f"/services/platform/api/open/v1/collab/docs/{cid}", headers=cookie_for("bob")).json()["caller_role"] == "viewer"
    r_bob_write = tc.post(
        f"/services/platform/api/open/v1/collab/docs/{cid}/state",
        headers=cookie_for("bob"),
        json={"state": {"kind": "docx", "title": "x", "blocks": []}},
    )
    assert r_bob_write.status_code == 403

    # 5. 编辑者 alice 打快照 -> 修改表格 -> 导出校验 X-Collab-Rev & X-Collab-Sha256 -> 回滚
    r_snap1 = tc.post(
        f"/services/platform/api/open/v1/collab/docs/{cid}/snapshots",
        headers=cookie_for("alice"),
        json={"label": "初稿基线"},
    )
    assert r_snap1.status_code == 200
    snap1_id = r_snap1.json()["snapshot"]["snapshot_id"]

    edited_state = collab_env["mod"].collab_store.get_doc(cid, include_state=True)["state"]
    edited_state["blocks"][2]["rows"][2][2] = "已完成全部合规复核"
    r_edit = tc.post(
        f"/services/platform/api/open/v1/collab/docs/{cid}/state",
        headers=cookie_for("alice"),
        json={"state": edited_state},
    )
    assert r_edit.status_code == 200
    assert r_edit.json()["rev"] == 2

    r_exp = tc.get(f"/services/platform/api/open/v1/collab/docs/{cid}/export", headers=svc_h)
    assert r_exp.status_code == 200
    assert r_exp.headers["X-Collab-Rev"] == "2"
    assert r_exp.headers["X-Collab-Sha256"] == hashlib.sha256(r_exp.content).hexdigest()
    exported_doc = DocxDocument(io.BytesIO(r_exp.content))
    assert exported_doc.tables[0].cell(2, 2).text == "已完成全部合规复核"

    # 一键另存到 alice 的个人资料库并写入检索索引
    r_save = tc.post(
        f"/services/platform/api/open/v1/collab/docs/{cid}/save-to-library",
        headers=cookie_for("alice"),
        json={"folder_path": "个人上传与笔记", "filename": "12月报留底.docx"},
    )
    assert r_save.status_code == 200, r_save.text
    saved_info = r_save.json()
    assert saved_info["rel_path"] == "个人上传与笔记/12月报留底.docx"
    saved_disk = Path(collab_env["user_root"]) / "alice" / "workspace" / "个人上传与笔记" / "12月报留底.docx"
    assert saved_disk.is_file()
    r_search = tc.get(
        "/services/platform/api/library/personal/search",
        params={"q": "已完成全部合规复核"},
        headers=cookie_for("alice"),
    )
    assert r_search.status_code == 200
    assert any("12月报留底.docx" in it["rel_path"] for it in r_search.json()["items"])

    # 回滚到 snap1_id：rev 推进至 3，表格内容还原为「待填报」
    r_rb = tc.post(
        f"/services/platform/api/open/v1/collab/docs/{cid}/rollback",
        headers=cookie_for("alice"),
        json={"snapshot_id": snap1_id},
    )
    assert r_rb.status_code == 200
    assert r_rb.json()["rev"] == 3
    r_exp2 = tc.get(f"/services/platform/api/open/v1/collab/docs/{cid}/export", headers=svc_h)
    assert DocxDocument(io.BytesIO(r_exp2.content)).tables[0].cell(2, 2).text == "待填报"

    # 6. 业务应用锁定房间（locked=true）：全员即时切只读，编辑者写入与回滚均返回 403
    r_lock = tc.put(
        f"/services/platform/api/open/v1/collab/docs/{cid}/acl",
        headers=svc_h,
        json={"locked": True},
    )
    assert r_lock.status_code == 200
    assert r_lock.json()["locked"] is True
    assert tc.get(f"/services/platform/api/open/v1/collab/docs/{cid}", headers=cookie_for("alice")).json()["caller_role"] == "viewer"
    assert tc.post(
        f"/services/platform/api/open/v1/collab/docs/{cid}/state",
        headers=cookie_for("alice"),
        json={"state": edited_state},
    ).status_code == 403
    assert tc.post(
        f"/services/platform/api/open/v1/collab/docs/{cid}/rollback",
        headers=cookie_for("alice"),
        json={"snapshot_id": snap1_id},
    ).status_code == 403


def test_library_in_place_sharing_folder_upload_collab_and_immediate_revoke(collab_env):
    tc: TestClient = collab_env["client"]
    cookie_for = collab_env["cookie_for"]

    # 1. alice 发起共享文件夹，授权 bob=editor，按部门 org_sec 展开 charlie/david=viewer
    r_create = tc.post(
        "/services/platform/api/library/shares",
        headers=cookie_for("alice"),
        json={
            "kind": "folder",
            "source_rel_path": "专题资料",
            "title": "专题资料",
            "acl": [{"username": "bob", "role": "editor"}],
            "dept_ids": ["org_sec"],
            "dept_role": "viewer",
        },
    )
    assert r_create.status_code == 200, r_create.text
    share_id = r_create.json()["share"]["share_id"]

    # 列表校验：alice 在「我共享的」可见，bob/charlie 在「与我共享」可见，outsider 不可见
    assert len(tc.get("/services/platform/api/library/shares", headers=cookie_for("alice")).json()["owned"]) == 1
    assert len(tc.get("/services/platform/api/library/shares", headers=cookie_for("bob")).json()["shared_with_me"]) == 1
    assert len(tc.get("/services/platform/api/library/shares", headers=cookie_for("charlie")).json()["shared_with_me"]) == 1
    assert len(tc.get("/services/platform/api/library/shares", headers=cookie_for("outsider")).json()["shared_with_me"]) == 0

    # 2. editor bob 上传非办公文件（.md）并新建多人协同文档（.docx）
    r_up_md = tc.post(
        f"/services/platform/api/library/shares/{share_id}/files",
        headers=cookie_for("bob"),
        files={"file": ("会议纪要.md", b"# \xe4\xbc\x9a\xe8\xae\xae\xe7\xba\xaa\xe8\xa6\x81\n\xe5\x85\xb1\xe5\x90\x8c\xe6\xb2\x89\xe6\xb7\x80", "text/markdown")},
    )
    assert r_up_md.status_code == 200, r_up_md.text
    md_file_id = r_up_md.json()["file"]["file_id"]

    r_new_docx = tc.post(
        f"/services/platform/api/library/shares/{share_id}/files",
        headers=cookie_for("bob"),
        json={"mode": "create_blank", "doc_type": "docx", "title": "班组协同方案"},
    )
    assert r_new_docx.status_code == 200, r_new_docx.text
    docx_file = r_new_docx.json()["file"]
    docx_cid = docx_file["collab_id"]
    assert docx_cid

    # bob 协同编辑该 .docx
    r_bob_edit = tc.post(
        f"/services/platform/api/open/v1/collab/docs/{docx_cid}/state",
        headers=cookie_for("bob"),
        json={
            "state": {
                "kind": "docx",
                "title": "班组协同方案.docx",
                "blocks": [{"id": "b1", "type": "paragraph", "text": "Bob 已补充协同内容"}],
            }
        },
    )
    assert r_bob_edit.status_code == 200

    # 3. viewer charlie 可列出和下载，不可上传/删除（403）
    assert tc.get(f"/services/platform/api/library/shares/{share_id}/files", headers=cookie_for("charlie")).status_code == 200
    assert tc.get(f"/services/platform/api/library/shares/{share_id}/files/{md_file_id}/download", headers=cookie_for("charlie")).status_code == 200
    assert tc.post(
        f"/services/platform/api/library/shares/{share_id}/files",
        headers=cookie_for("charlie"),
        json={"mode": "create_blank", "doc_type": "docx", "title": "越权新建"},
    ).status_code == 403

    # 4. alice 移除 bob 的共享权限 -> bob 立即 403，alice 与已产生编辑完好保留
    r_upd = tc.put(
        f"/services/platform/api/library/shares/{share_id}/acl",
        headers=cookie_for("alice"),
        json={"acl": [{"username": "charlie", "role": "viewer"}]},
    )
    assert r_upd.status_code == 200
    assert "bob" in r_upd.json()["removed_users"]

    # bob 立即全面失权（403）
    assert tc.get(f"/services/platform/api/library/shares/{share_id}/files", headers=cookie_for("bob")).status_code == 403
    assert tc.get(f"/services/platform/api/library/shares/{share_id}/files/{md_file_id}/download", headers=cookie_for("bob")).status_code == 403
    assert tc.get(f"/services/platform/api/open/v1/collab/docs/{docx_cid}", headers=cookie_for("bob")).status_code == 403

    # alice 仍完整保留 bob 上传的文件与协同编辑内容
    r_alice_files = tc.get(f"/services/platform/api/library/shares/{share_id}/files", headers=cookie_for("alice"))
    assert r_alice_files.status_code == 200
    assert len(r_alice_files.json()["files"]) == 2
    r_alice_exp = tc.get(f"/services/platform/api/open/v1/collab/docs/{docx_cid}/export", headers=cookie_for("alice"))
    assert r_alice_exp.status_code == 200
    assert "Bob 已补充协同内容" in "\n".join(p.text for p in DocxDocument(io.BytesIO(r_alice_exp.content)).paragraphs)

    # 5. alice 彻底收回共享 -> charlie 也立即 403，alice 仍可导出留存
    r_rev = tc.delete(f"/services/platform/api/library/shares/{share_id}", headers=cookie_for("alice"))
    assert r_rev.status_code == 200
    assert tc.get(f"/services/platform/api/library/shares/{share_id}/files", headers=cookie_for("charlie")).status_code == 403
    assert tc.get(f"/services/platform/api/open/v1/collab/docs/{docx_cid}", headers=cookie_for("charlie")).status_code == 403
    assert tc.get(f"/services/platform/api/open/v1/collab/docs/{docx_cid}/export", headers=cookie_for("alice")).status_code == 200
