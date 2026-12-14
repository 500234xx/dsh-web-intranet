"""资料库三层树状索引（L0/L1/L2）、夜间分治摘要、sgcc-bdc v1.7.3 知识底座适配层与升级版 MCP 检索单测。"""

from __future__ import annotations

import importlib
import json

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import text


class _MockKbHttpTransport:
    """拦截 httpx.Client 请求，精确记录并校验发往 sgcc-bdc v1.7.3 的每一笔报文。"""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.fail_next = False
        self.kb_chunks_to_return: list[dict] = []
        self.public_chunks_to_return: list[dict] = []
        self.rag_chunks_to_return: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = None
        if request.content:
            body = json.loads(request.content.decode("utf-8"))
        auth_hdr = request.headers.get("authorization", "")
        self.calls.append(
            {
                "method": request.method,
                "path": request.url.path,
                "params": dict(request.url.params),
                "auth": auth_hdr,
                "body": body,
            }
        )
        if self.fail_next:
            self.fail_next = False
            return httpx.Response(503, json={"code": 503, "msg": "upstream unavailable"})

        if request.url.path.endswith("/doHttpService"):
            if request.url.params.get("interface_name") == "spacePage":
                if auth_hdr == "Bearer alice-dept-tok-001":
                    return httpx.Response(
                        200,
                        json={
                            "code": 200,
                            "data": [
                                {
                                    "ID": "dept_sp_alice",
                                    "NAME": "运检部专属规程库",
                                    "DOC_NUM": "37",
                                    "KNOWLEDGE_BASE_NUM": "1",
                                    "SPACE_SYNOPSIS": "仅持运检部令牌可见",
                                    "ONLINE_STATUS": 1,
                                }
                            ],
                        },
                    )
                if auth_hdr == "Bearer pub-tok-02":
                    return httpx.Response(
                        200,
                        json={
                            "code": 200,
                            "data": [
                                {
                                    "ID": "pub_sp_safety",
                                    "NAME": "电力安规公共库",
                                    "DOC_NUM": "120",
                                    "KNOWLEDGE_BASE_NUM": "1",
                                    "SPACE_SYNOPSIS": "全员安全规程",
                                    "ONLINE_STATUS": 1,
                                }
                            ],
                        },
                    )
                return httpx.Response(
                    200,
                    json={
                        "code": 200,
                        "data": [
                            {
                                "ID": "pub_sp_rules",
                                "NAME": "国网规章制度库",
                                "DOC_NUM": "501",
                                "KNOWLEDGE_BASE_NUM": "2",
                                "SPACE_SYNOPSIS": "公司现行核心规章制度",
                                "ONLINE_STATUS": 1,
                            },
                            {
                                "ID": "pub_sp_sec",
                                "NAME": "涉密合规专库",
                                "DOC_NUM": "42",
                                "KNOWLEDGE_BASE_NUM": "1",
                                "SPACE_SYNOPSIS": "仅授权人员可见",
                                "ONLINE_STATUS": 1,
                            },
                        ],
                    },
                )
        iface = (body or {}).get("interface_name")
        if iface == "getRagList":
            return httpx.Response(
                200,
                json={
                    "code": 200,
                    "data": [{"ID": "rag_rules_01", "NAME": "制度精准问答策略", "DESCRIPTION": "含重排"}],
                },
            )
        if iface == "batchUpdateChunks":
            return httpx.Response(200, json={"code": 200, "data": True})
        if iface == "chunksBatchDelete":
            return httpx.Response(200, json={"code": 200, "knowledge_base_id": body.get("knowledge_base_id")})
        if iface == "chunksQuery":
            if auth_hdr == "Bearer alice-dept-tok-001":
                return httpx.Response(
                    200,
                    json={
                        "code": 200,
                        "data": {
                            "chunks": [
                                {
                                    "ID": "alice_dept_c1",
                                    "knowledge_space_id": "dept_sp_alice",
                                    "document_id": "dept_doc_9",
                                    "text": "运检部内部电缆接头红外测温周期为每两周一次",
                                    "NAME": "运检红外测温细则.pdf",
                                    "page_num": [5],
                                    "score": 0.95,
                                }
                            ]
                        },
                    },
                )
            if body.get("knowledge_space_id_list") or body.get("knowledge_space_id"):
                return httpx.Response(200, json={"code": 200, "data": {"chunks": self.public_chunks_to_return}})
            return httpx.Response(200, json={"code": 200, "data": {"chunks": self.kb_chunks_to_return}})
        if iface == "ragRecall":
            return httpx.Response(200, json={"code": 200, "chunks": self.rag_chunks_to_return})
        if iface == "EmbeddingChunk":
            docs = (body or {}).get("documents") or []
            return httpx.Response(200, json={"code": 200, "data": [[0.1, 0.2, 0.3] for _ in docs]})
        if iface == "RerankChunk":
            docs = (body or {}).get("documents") or []
            return httpx.Response(
                200,
                json={"code": 200, "data": [{"index": i, "score": 0.9 - i * 0.1} for i in range(len(docs))]},
            )
        return httpx.Response(404, json={"code": 404, "msg": "unknown interface"})


def test_sectionizer_complete_tables_and_hierarchy():
    from app.library_indexer import extract_sections_and_chunks

    md = (
        "# 第一章 总体原则\n"
        "坚持安全第一、预防为主。\n\n"
        "## 1.2 巡检考核表\n"
        "| 指标项 | 目标值 | 责任部门 |\n"
        "| --- | --- | --- |\n"
        "| 光缆可用率 | 99.99% | 运检部 |\n"
        "| 倒换时延 | <4ms | 通信班 |\n\n"
        "## 1.3 应急处置\n"
        "发现异常 15 分钟内上报调度值班室。\n"
    )
    outline, chunks = extract_sections_and_chunks(md, max_chars=260)
    assert len(outline) == 3
    assert outline[0]["section_id"] == "sec_1"
    assert outline[1]["section_path"] == "第一章 总体原则 > 1.2 巡检考核表"
    assert outline[2]["section_path"] == "第一章 总体原则 > 1.3 应急处置"

    # 校验完整表格块不被拦腰拆散，且字符切片可精准还原对应章节
    table_chunks = [c for c in chunks if "光缆可用率" in c["chunk_text"]]
    assert len(table_chunks) == 1
    assert "倒换时延" in table_chunks[0]["chunk_text"]
    sec2 = outline[1]
    sliced = md[sec2["start_char"] : sec2["end_char"]]
    assert "1.2 巡检考核表" in sliced and "通信班" in sliced


def test_sgcc_kb_client_empty_delete_guard_and_protocol(monkeypatch):
    from app.kb_bridge import SgccKbClient

    mock = _MockKbHttpTransport()
    orig_client = httpx.Client

    def _patched_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(mock.handler)
        kwargs.pop("trust_env", None)
        return orig_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", _patched_client)
    cli = SgccKbClient("http://kb.intranet.local:8099", "perm-bearer-tok", knowledge_base_id="sgcc_dsh_kb_01")

    # 1. 安全硬防线：空 document_ids 与空 ids 必须在发包前抛异常，绝不向远端发 HTTP 请求！
    with pytest.raises(ValueError, match="严防清空整个知识库"):
        cli.delete_chunks(document_ids=[], ids=[])
    with pytest.raises(ValueError, match="严防清空整个知识库"):
        cli.delete_chunks()
    assert len(mock.calls) == 0

    # 2. 合法删除携带列表型 document_ids + Bearer Token
    cli.delete_chunks(document_ids=["pdoc-123"])
    assert len(mock.calls) == 1
    assert mock.calls[-1]["auth"] == "Bearer perm-bearer-tok"
    assert mock.calls[-1]["path"] == "/api/sgcc-bdc/service"
    assert mock.calls[-1]["body"]["interface_name"] == "chunksBatchDelete"
    assert mock.calls[-1]["body"]["document_ids"] == ["pdoc-123"]

    # 3. 2.1.5 chunksQuery：强制 bool_return_document_info=False、document_ids 逗号拼接、rerank_flag=True
    mock.kb_chunks_to_return = [
        {
            "ID": "pdoc-123_0",
            "knowledge_base_id": "sgcc_dsh_kb_01",
            "document_id": "pdoc-123",
            "chunk_index": 0,
            "text": "迎峰度冬主干光缆双路由核查",
            "page_num": [3],
            "NAME": "迎峰度冬方案.docx",
            "score": 0.88,
            "section_path": "第二章 > 2.1 巡检",
            "ARG3": "sec_2",
        }
    ]
    hits = cli.chunks_query("双路由", document_ids=["pdoc-123", "pdoc-456"], recall_num=6, rerank_score=0.4)
    q_call = mock.calls[-1]
    assert q_call["body"]["interface_name"] == "chunksQuery"
    assert q_call["body"]["bool_return_document_info"] is False
    assert q_call["body"]["rerank_flag"] is True
    assert q_call["body"]["rerank_score"] == 0.4
    assert q_call["body"]["document_ids"] == "pdoc-123,pdoc-456"
    assert len(hits) == 1 and hits[0]["page_label"] == "第 3 页"

    # 4. 2.3.1 spacePage 必须走 GET /api/sgcc-bdc/doHttpService
    spaces = cli.list_spaces()
    sp_call = mock.calls[-1]
    assert sp_call["method"] == "GET"
    assert sp_call["path"] == "/api/sgcc-bdc/doHttpService"
    assert sp_call["params"]["interface_name"] == "spacePage"
    assert len(spaces) == 2

    # 5. 2.2.7 / 2.2.8 向量与重排转发
    vecs = cli.embedding_chunks("emb_m1", ["测试文本"])
    assert len(vecs) == 1
    ranked = cli.rerank_chunks("rr_m1", "测试", ["文本A", "文本B"])
    assert len(ranked) == 2


@pytest.fixture()
def kb_platform_env(tmp_path, monkeypatch):
    db_file = tmp_path / "kb_tiered.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("DSH_COLLAB_DATA_DIR", str(tmp_path / "collab"))
    monkeypatch.setenv("DSH_SHARED_LIBRARY_DIR", str(tmp_path / "shared"))
    monkeypatch.setenv("DSH_UNIVER_COLLAB_URL", "http://127.0.0.1:19998")
    monkeypatch.setenv("DSH_DEFAULT_ACCESS_MODE", "all")
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_ISC_BASE", "http://mock-isc:9100")
    monkeypatch.setenv("DSH_ISC_PUBLIC_BASE", "http://127.0.0.1:9100")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://127.0.0.1:18081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "hub-tok")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://dsh.test.local")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "pf-master-kb-001")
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

    from app.foundation import IscSyncStore, RoleStore

    IscSyncStore(main_mod.engine).apply(
        "syncUser",
        [
            {"USER_ID": "u_adm", "LOGIN_NAME": "admin", "REAL_NAME": "管理员", "USER_STATUS": "1", "BIZORG_ID": ""},
            {"USER_ID": "u_a", "LOGIN_NAME": "alice", "REAL_NAME": "张爱丽", "USER_STATUS": "1", "BIZORG_ID": ""},
            {"USER_ID": "u_b", "LOGIN_NAME": "bob", "REAL_NAME": "李伯文", "USER_STATUS": "1", "BIZORG_ID": ""},
        ],
    )
    main_mod.service_store.ensure()
    main_mod.audit_store.ensure()
    main_mod.library_store.ensure()
    main_mod.collab_store.ensure()
    main_mod.share_store.ensure()
    main_mod.automation_key_store.ensure()
    main_mod._seed_internal_roles()
    RoleStore(main_mod.engine).grant("admin", "platform-admin")

    def _hdr(username: str) -> dict[str, str]:
        return {"Cookie": f"{main_mod.SESSION_COOKIE}={main_mod.signer.dumps({'u': username})}"}

    return {"mod": main_mod, "client": TestClient(main_mod.app), "hdr": _hdr}


def test_tiered_index_dedupe_long_doc_fail_loud_and_mcp_workflow(kb_platform_env, monkeypatch):
    from app.library import handle_library_mcp_call

    mod = kb_platform_env["mod"]
    tc: TestClient = kb_platform_env["client"]
    hdr = kb_platform_env["hdr"]
    lib = mod.library_store
    audit = mod.audit_store

    # 1. 白天同步两篇文档（含 1 篇超长三章文档 > 6000 字），0 大模型耗时立即可搜并进入 structural_ready
    long_chapter_tail = "重要末尾指标：变电站蓄电池组年度核容放电率不低于 85%。"
    long_doc_body = (
        "# 第一章 运维总体要求\n"
        + ("常规运维巡检规范描述。" * 300)
        + "\n\n# 第二章 通信保障\n"
        + ("通信光缆双路由监控要求。" * 300)
        + "\n\n# 第三章 电源核容\n"
        + long_chapter_tail
    )
    assert len(long_doc_body) > 6000

    res_sync = lib.sync_personal_items(
        "alice",
        [
            {
                "rel_path": "电力运维/变电站运维规程.md",
                "title": "变电站运维规程.md",
                "content_text": long_doc_body,
            }
        ],
    )
    assert res_sync["synced"] == 1
    st_before = lib.get_user_index_status("alice")
    assert len(st_before) == 1
    assert st_before[0]["index_status"] == "structural_ready"

    # 无知识底座时，hybrid_search 自动平滑降级为本地 FTS
    local_res = lib.hybrid_search("alice", "蓄电池组 85%")
    assert local_res["mode"] == "local_fts_fallback"
    assert len(local_res["hits"]) >= 1
    assert "85%" in local_res["hits"][0]["snippet"]
    target_doc_id = local_res["hits"][0]["doc_id"]
    target_sec_id = local_res["hits"][0]["section_id"]

    # 按章精准深读 library_read_section（不倒灌前两章）
    sec_mcp = handle_library_mcp_call(
        lib, audit, "alice", "library_read_section", {"doc_id": target_doc_id, "section_id": target_sec_id}
    )
    assert not sec_mcp["isError"]
    sec_payload = json.loads(sec_mcp["content"][0]["text"])
    assert "85%" in sec_payload["section_content"]
    assert "第一章 运维总体要求" not in sec_payload["section_content"]
    # bob 无权读取 alice 的章节
    assert handle_library_mcp_call(
        lib, audit, "bob", "library_read_section", {"doc_id": target_doc_id, "section_id": target_sec_id}
    )["isError"]

    # 2. Fail-Loud：大模型报错时必须标红 index_status='failed'，严禁写假摘要
    def _failing_llm(prompt: str, tier: str) -> str:
        raise RuntimeError("模型节点 503 过载")

    lib.night_scheduler.set_llm_call_fn(_failing_llm)
    scan_fail = lib.night_scheduler.run_incremental_scan(space_ids=["personal:alice"])
    assert scan_fail["failed"] == 1
    st_fail = lib.get_user_index_status("alice")
    assert st_fail[0]["index_status"] == "failed"
    assert "503" in st_fail[0]["index_error"]
    assert st_fail[0]["has_summary"] is False

    # 3. 恢复正常大模型：验证超长文档分治摘要（不丢第三章）+ 自底向上 L0 导览 + content_hash 去重跳过
    llm_calls: list[str] = []

    def _ok_llm(prompt: str, tier: str) -> str:
        llm_calls.append(prompt)
        if "文件夹「" in prompt:
            return json.dumps(
                {"summary": "本目录沉淀变电站运维与电源核容核心规程。", "keywords": ["变电站", "核容", "运维"]},
                ensure_ascii=False,
            )
        if "概括该章节" in prompt:
            return json.dumps({"brief": "章节核心指标与巡检核容要点"}, ensure_ascii=False)
        return json.dumps(
            {
                "summary": "涵盖变电站运维、双路由通信与蓄电池组 85% 核容放电核心指标。",
                "keywords": ["变电站", "蓄电池", "核容"],
                "section_briefs": {"sec_3": "规定蓄电池组年度核容放电率不低于 85%"},
            },
            ensure_ascii=False,
        )

    lib.night_scheduler.set_llm_call_fn(_ok_llm)
    scan_ok = tc.post(
        "/services/platform/api/library/index/trigger",
        headers=hdr("alice"),
        json={"folder_path": "电力运维", "force": True},
    )
    assert scan_ok.status_code == 200
    assert scan_ok.json()["succeeded"] == 1
    assert scan_ok.json()["folders_updated"] >= 1
    # 确认分治调用覆盖了最后一段（没有粗暴截断）
    assert any("85%" in p for p in llm_calls)

    # 透明索引详情查询接口：返回 L0 目录导览、L1 文档摘要/关键词/章节树与 L2 检索切片，且跨用户严格隔离
    r_idx_detail = tc.get(
        "/services/platform/api/library/index/detail",
        params={"rel_path": "电力运维/变电站运维规程.md"},
        headers=hdr("alice"),
    )
    assert r_idx_detail.status_code == 200, r_idx_detail.text
    det = r_idx_detail.json()
    assert det["ok"] is True and det["synced"] is True
    assert det["index_status"] == "ready"
    assert "85%" in det["summary"]
    assert "蓄电池" in det["keywords"]
    assert det["folder_guide"] and "变电站" in det["folder_guide"]["summary"]
    assert len(det["outline"]) >= 3
    assert det["total_chunks"] >= 3 and len(det["chunks"]) >= 3

    r_bob_detail = tc.get(
        "/services/platform/api/library/index/detail",
        params={"rel_path": "电力运维/变电站运维规程.md"},
        headers=hdr("bob"),
    )
    assert r_bob_detail.status_code == 200
    assert r_bob_detail.json()["synced"] is False and r_bob_detail.json()["summary"] == ""

    # 再次非强制扫描：content_hash 未变，跳过 0 次 LLM 调用！
    calls_before = len(llm_calls)
    scan_skip = lib.night_scheduler.run_incremental_scan(space_ids=["personal:alice"], force=False)
    assert scan_skip["processed"] == 0
    assert len(llm_calls) == calls_before

    # 4. 管理员在 /ops 配置双公共 Token 池 + 个人草稿零外推校验 + 员工个人多 Token 加密隔离 + 开放网关 /api/open/v1/kb/*
    mock_kb = _MockKbHttpTransport()
    orig_client = httpx.Client

    def _patched_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(mock_kb.handler)
        kwargs.pop("trust_env", None)
        return orig_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", _patched_client)

    r_put = tc.put(
        "/services/platform/api/admin/collab-kb/settings",
        headers=hdr("admin"),
        json={
            "kb_enabled": True,
            "kb_mock_enabled": False,
            "kb_base_url": "http://kb.intranet.local:8099",
            "kb_public_tokens": [
                {"id": "pub-1", "name": "公司制度总库", "token": "super-secret-kb-token-999", "enabled": True},
                {"id": "pub-2", "name": "电力安规专牌", "token": "pub-tok-02", "enabled": True},
            ],
            "kb_rerank_score": 0.4,
            "index_night_window": "02:00-05:30",
        },
    )
    assert r_put.status_code == 200, r_put.text
    saved_cfg = r_put.json()["settings"]
    assert saved_cfg["kb_bearer_token"] == "******"
    assert len(saved_cfg["kb_public_tokens"]) == 2
    assert all(t["token"] == "******" and t["has_token"] is True for t in saved_cfg["kb_public_tokens"])

    # 普通员工不可改管理配置（403）
    assert tc.put("/services/platform/api/admin/collab-kb/settings", headers=hdr("alice"), json={}).status_code == 403

    # 连通性测试（支持按 token_id 单测某一条公共令牌）
    r_test = tc.post("/services/platform/api/admin/collab-kb/test", headers=hdr("admin"), json={"token_id": "pub-2"})
    assert r_test.status_code == 200 and r_test.json()["ok"] is True
    assert r_test.json()["space_count"] == 1

    # alice 绑定本人个人专属 Token（运检部专库），校验密文落库、脱敏返回、巡检态 403 与跨人隔离
    assert (
        tc.post(
            "/services/platform/api/library/kb/tokens",
            headers={**hdr("alice"), "X-DSH-Inspect-Readonly": "1"},
            json={"name": "运检部专库", "token": "alice-dept-tok-001"},
        ).status_code
        == 403
    )
    r_utok = tc.post(
        "/services/platform/api/library/kb/tokens",
        headers=hdr("alice"),
        json={"name": "运检部专库", "token": "alice-dept-tok-001"},
    )
    assert r_utok.status_code == 200, r_utok.text
    alice_tok_id = r_utok.json()["token"]["id"]
    assert "alice-dept-tok-001" not in json.dumps(r_utok.json(), ensure_ascii=False)
    with mod.engine.connect() as conn:
        raw_cipher = conn.execute(
            text("SELECT token_cipher FROM user_kb_tokens WHERE id = :id"), {"id": alice_tok_id}
        ).scalar()
    assert raw_cipher and str(raw_cipher).startswith("v1$") and "alice-dept-tok-001" not in str(raw_cipher)

    # bob 查不到也删不掉 alice 的个人 Token
    assert tc.get("/services/platform/api/library/kb/tokens", headers=hdr("bob")).json()["tokens"] == []
    assert tc.delete(f"/services/platform/api/library/kb/tokens/{alice_tok_id}", headers=hdr("bob")).status_code == 404

    # 合并空间视图：alice 看到 3 个公共空间 + 1 个本人专属空间（共 4 个），bob 仅看到 3 个公共空间
    alice_spaces = tc.get("/services/platform/api/library/public-spaces", headers=hdr("alice")).json()["spaces"]
    bob_spaces = tc.get("/services/platform/api/library/public-spaces", headers=hdr("bob")).json()["spaces"]
    assert {s["space_id"] for s in alice_spaces} == {"pub_sp_rules", "pub_sp_sec", "pub_sp_safety", "dept_sp_alice"}
    assert next(s for s in alice_spaces if s["space_id"] == "dept_sp_alice")["source"] == "personal"
    assert {s["space_id"] for s in bob_spaces} == {"pub_sp_rules", "pub_sp_sec", "pub_sp_safety"}

    # 5. 共享资料库与个人草稿同步绝不向外部知识底座发送 batchUpdateChunks！
    calls_before_share = len(mock_kb.calls)
    r_sh = tc.post(
        "/services/platform/api/library/shares",
        headers=hdr("alice"),
        json={"kind": "folder", "source_rel_path": "联调共享", "title": "联调共享", "acl": [{"username": "bob", "role": "editor"}]},
    )
    share_id = r_sh.json()["share"]["share_id"]
    r_up = tc.post(
        f"/services/platform/api/library/shares/{share_id}/files",
        headers=hdr("alice"),
        files={"file": ("通信规范.md", "# 规范\n双电源冗余切换规范要求。".encode("utf-8"), "text/markdown")},
    )
    assert r_up.status_code == 200
    assert not any(
        (c.get("body") or {}).get("interface_name") == "batchUpdateChunks"
        for c in mock_kb.calls[calls_before_share:]
    )

    # 6. 默认混合检索（不传 public_space_ids！）自动按归属 Token 分组并发查询公共 + 本人专属空间
    mock_kb.public_chunks_to_return = [
        {"ID": "pub_0", "document_id": "sgcc_doc_1", "text": "国网公司退库物资审批流程", "NAME": "物资管理办法.pdf", "page_num": [11], "score": 0.92}
    ]
    h_alice = handle_library_mcp_call(
        lib,
        audit,
        "alice",
        "library_hybrid_search",
        {"query": "红外测温 退库物资"},
    )
    assert not h_alice["isError"]
    h_alice_data = json.loads(h_alice["content"][0]["text"])
    assert h_alice_data["mode"] == "sgcc_kb_hybrid"
    assert any("红外测温" in h["snippet"] and "专属知识库（运检部专库）" in h["citation"] for h in h_alice_data["public_hits"])
    assert any("第 11 页" in h["citation"] for h in h_alice_data["public_hits"])

    # bob 即使显式伪造传入 alice 的 dept_sp_alice，也绝不会触发 alice-dept-tok-001 或泄露专属条文
    h_bob = handle_library_mcp_call(
        lib,
        audit,
        "bob",
        "library_hybrid_search",
        {"query": "双电源 退库物资 红外测温", "public_space_ids": ["pub_sp_rules", "dept_sp_alice"]},
    )
    h_bob_data = json.loads(h_bob["content"][0]["text"])
    assert any("双电源冗余切换" in hit["snippet"] for hit in h_bob_data["hits"])
    assert all("红外测温" not in hit["snippet"] for hit in h_bob_data["public_hits"])

    # 7. 开放网关 /api/open/v1/kb/{spaces,search} 与内置演示制度库模式验证
    r_open_sp = tc.get("/services/platform/api/open/v1/kb/spaces", headers=hdr("alice"))
    assert r_open_sp.status_code == 200
    assert any(s["space_id"] == "dept_sp_alice" for s in r_open_sp.json()["spaces"])

    tc.put(
        "/services/platform/api/admin/collab-kb/settings",
        headers=hdr("admin"),
        json={"kb_enabled": False, "kb_mock_enabled": True, "kb_base_url": ""},
    )
    r_demo_srch = tc.post(
        "/services/platform/api/open/v1/kb/search",
        headers=hdr("bob"),
        json={"query": "迎峰度夏 OPGW 光缆倒换时延"},
    )
    assert r_demo_srch.status_code == 200
    assert any("4ms" in h["snippet"] and "第 12 页" in h["citation"] for h in r_demo_srch.json()["hits"])

    # alice 取消共享 -> bob 立即搜不到共享文档
    r_del = tc.delete(f"/services/platform/api/library/shares/{share_id}", headers=hdr("alice"))
    assert r_del.status_code == 200
    assert lib.search_chunks("bob", "双电源冗余切换") == []
