"""DSH Platform 2.0 核心架构契约全覆盖单测（不依赖外部 Docker，纯内存 SQLite + FastAPI TestClient）。"""

from __future__ import annotations

import base64
import io
import json
import tarfile
import zipfile

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from app.catalog import CatalogStore, register_catalog_routes
from app.foundation import AuditLog, IscSyncStore, RoleStore, ServiceStore
from app.foundation_http import register_foundation
from app.help_kb import register_help_routes
from app.library import (
    LIBRARY_MCP_TOOLS,
    LibraryStore,
    extract_structured_markdown,
    handle_library_mcp_call,
    register_library_routes,
)
from app.security import (
    BrowserFrameStore,
    EgressWhitelistStore,
    register_security_routes,
)


def _make_tgz(manifest: dict, extra: list[tuple[str, bytes]] | None = None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        raw_m = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
        ti = tarfile.TarInfo("package/package.json")
        ti.size = len(raw_m)
        tf.addfile(ti, io.BytesIO(raw_m))
        for arcname, content in extra or []:
            ei = tarfile.TarInfo(arcname)
            ei.size = len(content)
            tf.addfile(ei, io.BytesIO(content))
    return buf.getvalue()


@pytest.fixture()
def v2_env(monkeypatch):
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_ISC_BASE", "http://mock-isc:9100")
    monkeypatch.setenv("DSH_ISC_PUBLIC_BASE", "http://127.0.0.1:9100")
    monkeypatch.setenv("MARKET_BOT_PASSWORD", "test-market-bot-secret")

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as c:
        c.execute(
            text(
                "CREATE TABLE isc_users (user_id TEXT PRIMARY KEY,"
                " login_name TEXT, real_name TEXT, user_status TEXT,"
                " bizorg_id TEXT, position_name TEXT,"
                " position_code TEXT DEFAULT '', duty TEXT DEFAULT '',"
                " employ_no TEXT DEFAULT '', base_org_id TEXT DEFAULT '',"
                " email TEXT DEFAULT '', mobile TEXT DEFAULT '', job TEXT DEFAULT '',"
                " is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"
            )
        )
        c.execute(
            text(
                "CREATE TABLE isc_bizorgs (bizorg_id TEXT PRIMARY KEY,"
                " bizorg_name TEXT, parent_bizorg_id TEXT, bizorg_type TEXT,"
                " bizorg_code TEXT DEFAULT '', short_name TEXT DEFAULT '',"
                " bizorg_catlog TEXT DEFAULT '', sort_no TEXT DEFAULT '',"
                " base_org_code TEXT DEFAULT '', bizorg_desc TEXT DEFAULT '',"
                " is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"
            )
        )
        c.execute(
            text(
                "CREATE TABLE isc_user_orgs (user_id TEXT, bizorg_id TEXT,"
                " is_primary INTEGER DEFAULT 0, update_date TEXT DEFAULT '',"
                " PRIMARY KEY (user_id, bizorg_id))"
            )
        )

    # 灌入真实 4 级 ISC 组织树：省公司(c1) -> 市供电公司(c1_city) -> 信通部(d_xt) -> 运检班(t_yj)，以及另一部门 营销部(d_yx)
    isc = IscSyncStore(engine)
    isc.apply(
        "syncBizOrganization",
        [
            {"BIZORG_ID": "c1", "BIZORG_CODE": "SG01", "BIZORG_NAME": "省电力公司", "BIZORG_CATLOG": "1", "PARENT_BIZORG_ID": ""},
            {"BIZORG_ID": "c1_city", "BIZORG_NAME": "市供电分公司", "BIZORG_CATLOG": "2", "PARENT_BIZORG_ID": "c1"},
            {"BIZORG_ID": "d_xt", "BIZORG_NAME": "信通部", "BIZORG_CATLOG": "2", "PARENT_BIZORG_ID": "c1_city"},
            {"BIZORG_ID": "t_yj", "BIZORG_NAME": "智能运检班", "BIZORG_CATLOG": "2", "PARENT_BIZORG_ID": "d_xt"},
            {"BIZORG_ID": "d_yx", "BIZORG_NAME": "营销部", "BIZORG_CATLOG": "2", "PARENT_BIZORG_ID": "c1_city"},
        ],
    )
    isc.apply(
        "syncUser",
        [
            {"USER_ID": "u_admin", "LOGIN_NAME": "admin", "REAL_NAME": "系统管理员", "USER_STATUS": "1", "BIZORG_ID": "d_xt"},
            {"USER_ID": "u_alice", "LOGIN_NAME": "alice", "REAL_NAME": "张工(运检班)", "USER_STATUS": "1", "BIZORG_ID": "t_yj"},
            {"USER_ID": "u_bob", "LOGIN_NAME": "bob", "REAL_NAME": "李工(营销部)", "USER_STATUS": "1", "BIZORG_ID": "d_yx"},
        ],
    )

    audit = AuditLog(engine)
    audit.ensure()
    RoleStore(engine).ensure()
    services = ServiceStore(engine)
    services.ensure()
    egress = EgressWhitelistStore(engine)
    egress.ensure()
    frames = BrowserFrameStore(engine)
    frames.ensure()
    catalog = CatalogStore(engine)
    catalog.ensure()
    catalog.seed_builtins()
    library = LibraryStore(engine)
    library.ensure()

    def identify(request: Request):
        u = request.headers.get("x-test-user", "")
        src = request.headers.get("x-test-source", "browser")
        return (u, src) if u else (None, None)

    def roles_of(username: str):
        return {"platform-admin"} if username == "admin" else set()

    app = FastAPI()
    register_foundation(app, "", engine, identify, roles_of, "svc-secret")
    register_catalog_routes(
        app,
        "",
        catalog=catalog,
        egress=egress,
        services=services,
        audit=audit,
        identify=identify,
        roles_of=roles_of,
        service_token="svc-secret",
    )
    register_library_routes(
        app,
        "",
        library=library,
        audit=audit,
        identify=identify,
    )
    register_security_routes(
        app,
        "",
        egress=egress,
        frames=frames,
        audit=audit,
        identify=identify,
        roles_of=roles_of,
        service_token="svc-secret",
    )
    register_help_routes(app, "")

    return {
        "client": TestClient(app),
        "engine": engine,
        "catalog": catalog,
        "library": library,
        "egress": egress,
        "frames": frames,
        "audit": audit,
    }


def test_isc_four_level_subtree_acl_and_business_app_upgrade(v2_env, monkeypatch):
    """验证跨仓业务应用 .tgz 发布/多版本升级与 ISC 4 级组织子树向下继承 ACL。"""
    client = v2_env["client"]
    adm_h = {"x-test-user": "admin", "x-test-source": "browser"}

    # Mock Verdaccio HTTP 交互以验证 v0.1.0 -> v0.2.0 多版本合并升级
    registry_docs: dict[str, dict] = {}

    class FakeResp:
        def __init__(self, status_code: int, body: dict | None = None):
            self.status_code = status_code
            self._body = body or {}
            self.text = json.dumps(self._body)

        def json(self):
            return self._body

    def fake_put(url, json=None, timeout=30):
        pkg = json["name"]
        if pkg in registry_docs and "_rev" not in json:
            return FakeResp(409, {"error": "conflict"})
        registry_docs[pkg] = {**json, "_rev": "2-rev"}
        return FakeResp(201, {"ok": True})

    def fake_get(url, timeout=10):
        for pkg, doc in registry_docs.items():
            if url.endswith("/" + pkg):
                return FakeResp(200, doc)
        return FakeResp(404)

    import httpx

    monkeypatch.setattr(httpx, "put", fake_put)
    monkeypatch.setattr(httpx, "get", fake_get)

    # 0. 验证历史兼容路由 /api/toolbox/* 与 /api/admin/toolbox 已彻底清零（返回 404/405）
    assert client.post("/api/toolbox/install", json={"name": "preset-doc-writer"}, headers=adm_h).status_code == 404
    assert client.post("/api/toolbox/uninstall", json={"name": "preset-doc-writer"}, headers=adm_h).status_code == 404
    assert client.get("/api/admin/toolbox", headers=adm_h).status_code == 404

    # 1. 上传督办业务应用 v0.1.0（走跨仓标准契约 POST /api/admin/catalog）
    sup_v1 = _make_tgz(
        {
            "name": "dsh-web-supervision",
            "version": "0.1.0",
            "description": "重点督办工作台",
            "dsh": {"kind": "plugin", "appKind": "business-app", "title": "督办工作台"},
        }
    )
    r1 = client.post("/api/admin/catalog", content=sup_v1, headers=adm_h)
    assert r1.status_code == 200, r1.text
    assert r1.json()["category"] == "app"
    assert r1.json()["item"]["default_enabled"] is True

    # 2. 管理员将督办工作台按人授权给员工 alice（以用户为中心极简 ACL）
    r_acl = client.patch(
        "/api/admin/catalog/dsh-web-supervision",
        json={"visibility_mode": "assigned", "usernames": ["alice"], "default_enabled": True},
        headers=adm_h,
    )
    assert r_acl.status_code == 200

    # 3. 平滑发布升级 v0.2.0：验证 Verdaccio 合并两个版本且保留管理员配好的按人授权 ACL
    sup_v2 = _make_tgz(
        {
            "name": "dsh-web-supervision",
            "version": "0.2.0",
            "description": "重点督办工作台 v2",
            "dsh": {"kind": "plugin", "appKind": "business-app", "title": "督办工作台"},
        }
    )
    r2 = client.post("/api/admin/catalog", content=sup_v2, headers=adm_h)
    assert r2.status_code == 200, r2.text
    assert set(registry_docs["dsh-web-supervision"]["versions"].keys()) == {"0.1.0", "0.2.0"}
    assert r2.json()["item"]["usernames"] == ["alice"]

    # 4. 第 4 级子班组「智能运检班(t_yj)」的 alice 实例启动拉取 /api/instance/market：
    #    因 t_yj 隶属 d_xt 子树，无需手工安装即自动挂载 v0.2.0 业务应用；而营销部 bob 不可见！
    alice_mkt = client.get(
        "/api/instance/market",
        headers={"x-test-user": "alice", "x-test-source": "instance"},
    ).json()["items"]
    bob_mkt = client.get(
        "/api/instance/market",
        headers={"x-test-user": "bob", "x-test-source": "instance"},
    ).json()["items"]
    alice_sup = next((x for x in alice_mkt if x["item"] == "dsh-web-supervision"), None)
    assert alice_sup and alice_sup["spec"]["version"] == "0.2.0"
    assert len(alice_sup["spec"].get("tarballSha256") or "") == 64
    assert all(x["item"] != "dsh-web-supervision" for x in bob_mkt)


def test_workshop_egress_guard_publish_review_and_ban(v2_env, monkeypatch):
    """验证个人工坊：ZIP 技能解析、未加白远程 MCP 拦截、0秒数字员工申请上架审批闭环与一键封禁。"""
    import httpx

    reg_store: dict[str, dict] = {}

    class FakeRegResp:
        def __init__(self, status_code: int, payload: dict | None = None):
            self.status_code = status_code
            self._payload = payload or {}
            self.text = json.dumps(self._payload)

        def json(self):
            return self._payload

    monkeypatch.setattr(httpx, "get", lambda url, **kw: FakeRegResp(200, reg_store[url]) if url in reg_store else FakeRegResp(404))
    monkeypatch.setattr(httpx, "put", lambda url, json=None, **kw: (reg_store.__setitem__(url, json or {}), FakeRegResp(201, {"ok": True}))[1])

    client = v2_env["client"]
    alice_h = {"x-test-user": "alice", "x-test-source": "browser"}
    adm_h = {"x-test-user": "admin", "x-test-source": "browser"}

    # 1. 未加入出站白名单的远程 MCP 立即 403 拦截（Fail-Loud）
    r_bad_mcp = client.post(
        "/api/workshop/mcps",
        json={"slug": "ext-api", "title": "未授权系统", "url": "http://10.88.99.10:8080/mcp"},
        headers=alice_h,
    )
    assert r_bad_mcp.status_code == 403
    assert "白名单" in r_bad_mcp.json()["error"]

    # 非法多重通配符 *.*.example.com 返回 400 拒绝，标准子域通配 *.sgcc.local 按 ADR 0005 正常支持
    r_bad_wc = client.post(
        "/api/admin/egress-whitelist",
        json={"target": "*.*.sgcc.local", "port": 8443, "description": "非法通配符测试"},
        headers=adm_h,
    )
    assert r_bad_wc.status_code == 400
    assert "通配符" in r_bad_wc.json()["error"]

    r_wc = client.post(
        "/api/admin/egress-whitelist",
        json={"target": "*.sgcc.local", "port": 8443, "description": "内网子域通配放行"},
        headers=adm_h,
    )
    assert r_wc.status_code == 200

    # 管理员在 /ops 添加 10.88.99.0/24:8080 白名单后，alice 注册成功
    r_wl = client.post(
        "/api/admin/egress-whitelist",
        json={"target": "10.88.99.0/24", "port": 8080, "description": "内网设备台账接口"},
        headers=adm_h,
    )
    assert r_wl.status_code == 200
    r_ok_mcp = client.post(
        "/api/workshop/mcps",
        json={"slug": "ext-api", "title": "设备台账 MCP", "url": "http://10.88.99.10:8080/mcp"},
        headers=alice_h,
    )
    assert r_ok_mcp.status_code == 200

    # 2. 上传 ZIP 格式个人技能包
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("my-skill/SKILL.md", "---\nname: grid-check\n---\n# 巡检规范技能\n严格核对设备编号。")
        zf.writestr("my-skill/rules.txt", "规则明细")
    r_sk = client.post(
        "/api/workshop/skills",
        json={
            "slug": "grid-check",
            "title": "设备巡检核对技能",
            "archive_b64": base64.b64encode(zbuf.getvalue()).decode("ascii"),
            "filename": "grid-check.zip",
        },
        headers=alice_h,
    )
    assert r_sk.status_code == 200

    # 3. alice 组装个人数字员工（同时绑定多选 Skills 与 MCPs），支持原位编辑更新，并提交「本部门共享」审核申请
    r_pr = client.post(
        "/api/workshop/presets",
        json={
            "slug": "yj-helper",
            "title": "运检班缺陷分析员",
            "description": "辅助整理运检班周度缺陷台账",
            "systemPrompt": "你是运检班缺陷分析专员，严格依据规程输出缺陷分类表。",
            "skills": ["my-grid-check"],
            "mcps": ["platform", "custom-ext-api"],
            "playwright": False,
        },
        headers=alice_h,
    )
    assert r_pr.status_code == 200
    ws_id = r_pr.json()["item"]["id"]
    assert r_pr.json()["item"]["spec"]["skills"] == ["my-grid-check"]
    assert r_pr.json()["item"]["spec"]["mcps"] == ["platform", "custom-ext-api"]

    # 原位编辑更新同一个 (owner, category, slug) 不产生重复行
    r_pr_edit = client.post(
        "/api/workshop/presets",
        json={
            "slug": "yj-helper",
            "title": "运检班缺陷分析员（升级版）",
            "description": "升级绑定公文技能",
            "systemPrompt": "你是升级版运检班缺陷分析专员。",
            "skills": ["my-grid-check", "office-docx"],
            "mcps": ["platform", "custom-ext-api"],
            "playwright": True,
        },
        headers=alice_h,
    )
    assert r_pr_edit.status_code == 200
    assert r_pr_edit.json()["item"]["id"] == ws_id
    assert r_pr_edit.json()["item"]["spec"]["skills"] == ["my-grid-check", "office-docx"]
    assert r_pr_edit.json()["item"]["spec"]["playwright"] is True

    r_sub = client.post(
        "/api/workshop/publish-requests",
        json={"workshop_item_id": ws_id, "target_scope": "assigned", "note": "运检班内部试用成熟"},
        headers=alice_h,
    )
    assert r_sub.status_code == 200
    req_id = r_sub.json()["request"]["id"]

    # 4. 管理员审批通过：按用户级 assigned 授权范围上架至能力目录（默认赋予提交人 alice）
    r_app = client.post(f"/api/admin/publish-requests/{req_id}/approve", json={}, headers=adm_h)
    assert r_app.status_code == 200, r_app.text
    pub_pkg = r_app.json()["catalog_item"]["item"]
    assert pub_pkg == "@workshop/preset-alice-yj-helper"
    assert r_app.json()["catalog_item"]["visibility_mode"] == "assigned"
    assert r_app.json()["catalog_item"]["usernames"] == ["alice"]

    # 5. 管理员巡检一键封禁后，alice 无法再更新被封禁工坊条目
    r_ban = client.post(
        f"/api/admin/workshop-items/{ws_id}/ban",
        json={"reason": "提示词需补充脱敏条款"},
        headers=adm_h,
    )
    assert r_ban.status_code == 200
    assert r_ban.json()["item"]["status"] == "banned"
    r_re = client.post(
        "/api/workshop/presets",
        json={"slug": "yj-helper", "title": "运检班缺陷分析员", "systemPrompt": "尝试绕过封禁"},
        headers=alice_h,
    )
    assert r_re.status_code == 403


def test_personal_library_sync_search_prune_and_mcp_strict_isolation(v2_env):
    """验证纯个人资料库检索索引：幂等同步、prune_missing 清理、Base64 去噪、MCP 检索/全文读取与严格按人隔离。"""
    client = v2_env["client"]
    library = v2_env["library"]
    audit = v2_env["audit"]
    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    alice_inst = {"x-test-user": "alice", "x-test-source": "instance"}
    bob_brw = {"x-test-user": "bob", "x-test-source": "browser"}
    adm_brw = {"x-test-user": "admin", "x-test-source": "browser"}

    # 旧版共享空间与模板接口已彻底清零
    assert client.get("/api/library/spaces", headers=alice_brw).status_code == 404
    assert client.post("/api/library/ai-polish", json={}, headers=alice_brw).status_code == 404
    assert {t["name"] for t in LIBRARY_MCP_TOOLS} == {
        "library_browse_index",
        "library_hybrid_search",
        "library_read_section",
    }

    # 非法路径穿越 rel_path 严格返回 400
    assert (
        client.post(
            "/api/library/personal/sync",
            headers=alice_inst,
            json={"items": [{"rel_path": "../escape.md", "title": "escape.md", "content_text": "bad"}]},
        ).status_code
        == 400
    )

    # 1. alice 批量同步多级目录文档（含 Base64 噪音自动剥离）
    noisy_body = "# 迎峰度冬通信保障方案\n\n光缆双路由巡检要求：核心站点每日双巡。\n![img](data:image/png;base64," + "A" * 500 + ")\n尾部结论"
    r_sync = client.post(
        "/api/library/personal/sync",
        headers=alice_inst,
        json={
            "items": [
                {
                    "rel_path": "公文拟稿专员/2026-11/迎峰度冬通信保障方案.md",
                    "title": "迎峰度冬通信保障方案.md",
                    "ext": ".md",
                    "size_bytes": 1024,
                    "updated_at": "2026-11-30T10:00:00Z",
                    "content_text": noisy_body,
                },
                {
                    "rel_path": "个人上传与笔记/待删除旧草稿.txt",
                    "title": "待删除旧草稿.txt",
                    "ext": ".txt",
                    "size_bytes": 64,
                    "updated_at": "2026-11-29T09:00:00Z",
                    "content_text": "OLD_DRAFT_TOKEN_771",
                },
            ],
            "prune_missing": False,
        },
    )
    assert r_sync.status_code == 200, r_sync.text
    assert r_sync.json()["ok"] is True and r_sync.json()["synced"] == 2

    # 2. HTTP 检索与跨用户硬隔离（bob 与管理员 admin 均搜不到 alice 个人空间文档）
    s_alice = client.get("/api/library/personal/search?q=双路由", headers=alice_brw)
    assert s_alice.status_code == 200
    items = s_alice.json()["items"]
    assert len(items) == 1
    assert items[0]["rel_path"] == "公文拟稿专员/2026-11/迎峰度冬通信保障方案.md"
    assert "双路由" in items[0]["snippet"]
    assert "AAAA" not in items[0]["snippet"]
    doc_id = items[0]["doc_id"]

    assert client.get("/api/library/personal/search?q=双路由", headers=bob_brw).json()["items"] == []
    assert client.get("/api/library/personal/search?q=双路由", headers=adm_brw).json()["items"] == []

    # 3. MCP 工具校验：library_hybrid_search 与按 doc_id + section_id 调用 library_read_section，且禁跨人读取
    alice_search = handle_library_mcp_call(
        library, audit, "alice", "library_hybrid_search", {"query": "双路由"}
    )
    assert alice_search["isError"] is False
    hits = json.loads(alice_search["content"][0]["text"])["hits"]
    assert len(hits) >= 1
    assert hits[0]["rel_path"] == "公文拟稿专员/2026-11/迎峰度冬通信保障方案.md"
    assert "双路由" in hits[0]["snippet"]
    sec_id = hits[0]["section_id"]
    assert sec_id

    bob_search = handle_library_mcp_call(library, audit, "bob", "library_hybrid_search", {"query": "双路由"})
    assert json.loads(bob_search["content"][0]["text"])["hits"] == []

    read_sec = handle_library_mcp_call(library, audit, "alice", "library_read_section", {"doc_id": doc_id, "section_id": sec_id})
    assert read_sec["isError"] is False
    assert "尾部结论" in json.loads(read_sec["content"][0]["text"])["section_content"]

    browse_res = handle_library_mcp_call(
        library,
        audit,
        "alice",
        "library_browse_index",
        {"path_prefix": "公文拟稿专员/2026-11"},
    )
    assert browse_res["isError"] is False
    assert any(d["doc_id"] == doc_id for d in json.loads(browse_res["content"][0]["text"])["documents"])

    # bob 或管理员 admin 尝试读取 alice 的 doc_id 必须返回 isError=True
    assert handle_library_mcp_call(library, audit, "bob", "library_read_section", {"doc_id": doc_id, "section_id": sec_id})["isError"] is True
    assert handle_library_mcp_call(library, audit, "admin", "library_read_section", {"doc_id": doc_id, "section_id": sec_id})["isError"] is True

    # 4. prune_missing=True 自动清退工作空间已删除的旧草稿
    r_prune = client.post(
        "/api/library/personal/sync",
        headers=alice_brw,
        json={
            "items": [
                {
                    "rel_path": "公文拟稿专员/2026-11/迎峰度冬通信保障方案.md",
                    "title": "迎峰度冬通信保障方案.md",
                    "ext": ".md",
                    "size_bytes": 1024,
                    "content_text": "# 迎峰度冬通信保障方案\n\n更新为每 6 小时双路由巡检。",
                }
            ],
            "prune_missing": True,
        },
    )
    assert r_prune.status_code == 200 and r_prune.json()["pruned"] == 1
    assert client.get("/api/library/personal/search?q=OLD_DRAFT_TOKEN_771", headers=alice_brw).json()["items"] == []
    assert "每 6 小时" in client.get("/api/library/personal/search?q=双路由", headers=alice_brw).json()["items"][0]["snippet"]


def test_browser_frame_audit_and_trajectory_sessions(v2_env):
    """验证受控浏览器红框关键帧截图留痕与静态合规审计会话筛选回放（已清零 VaultStore）。"""
    client = v2_env["client"]
    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    alice_inst = {"x-test-user": "alice", "x-test-source": "instance"}
    adm_h = {"x-test-user": "admin", "x-test-source": "browser"}

    assert client.get("/api/me/vault/isc", headers=alice_brw).status_code == 404
    assert client.post("/api/instance/vault/autofill", json={}, headers=alice_inst).status_code == 404

    tiny_png_b64 = (
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    r_fr = client.post(
        "/api/audit/browser-frame",
        json={
            "session_id": "sess-pw-1",
            "step": 1,
            "action_type": "browser_click",
            "target_url": "http://10.88.99.10:8080/report",
            "target_selector": "导出月报按钮",
            "step_summary": "点击导出月报按钮",
            "bbox": {"x": 120, "y": 80, "w": 96, "h": 32},
            "image_b64": tiny_png_b64,
        },
        headers=alice_inst,
    )
    assert r_fr.status_code == 200
    fid = r_fr.json()["frame_id"]

    adm_frames = client.get("/api/admin/audit/sessions/sess-pw-1/frames", headers=adm_h).json()["frames"]
    assert len(adm_frames) == 1
    assert adm_frames[0]["step_summary"] == "点击导出月报按钮"

    png_resp = client.get(f"/api/admin/audit/frames/{fid}.png", headers=adm_h)
    assert png_resp.status_code == 200
    assert png_resp.headers["content-type"] == "image/png"

    audit = v2_env["audit"]
    audit.record("alice", "user_input", "门户导出月报", {"user_text": "门户导出月报"}, session_id="sess-pw-1", preset_id="portal-inspector", turn=1)
    audit.record("alice", "library_search", "通信保障", {"hits": 1}, session_id="sess-lib-1", preset_id="kb-advisor", turn=1)

    pw_sessions = client.get("/api/admin/audit/sessions?tool_filter=playwright", headers=adm_h).json()["sessions"]
    assert [s["session_id"] for s in pw_sessions] == ["sess-pw-1"]
    assert pw_sessions[0]["frame_count"] == 1

    lib_sessions = client.get("/api/admin/audit/sessions?tool_filter=library", headers=adm_h).json()["sessions"]
    assert [s["session_id"] for s in lib_sessions] == ["sess-lib-1"]

    csv_resp = client.get("/api/admin/audit/export.csv?org_id=d_xt", headers=adm_h)
    assert csv_resp.status_code == 200
    assert "alice" in csv_resp.text


def test_main_mcp_jsonrpc_and_ops_model_endpoints(tmp_path, monkeypatch):
    """直接对 app.main:app 验证 /services/platform/mcp JSON-RPC 调用与唯一模型网关管理接口（ops_model_test / ops_set_tier / ops_swap_backup）。"""
    import importlib

    db_file = tmp_path / "main_v2_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "http://127.0.0.1:8000")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-tok-main")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "main-secret-key-for-unit-tests-32b!")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-litellm-master")
    monkeypatch.setenv(
        "LLM_MODELS",
        json.dumps(
            [
                {"id": "doubao-seed-2-0-lite", "name": "豆包主力池", "upstream": "doubao-seed-2-0-lite-260215", "contextWindow": 128000},
                {"id": "qwen-plus-bak", "name": "千问热备池", "upstream": "qwen-plus", "contextWindow": 128000},
            ]
        ),
    )
    monkeypatch.setenv(
        "DSH_MODEL_TIERS",
        json.dumps([{"id": "dsh-default", "name": "深度思考", "default": "doubao-seed-2-0-lite", "contextWindow": 128000}]),
    )

    import app.main as main_mod

    importlib.reload(main_mod)
    with main_mod.engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS seen_users (username TEXT PRIMARY KEY, source TEXT, last_seen TEXT)"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS isc_bizorgs (bizorg_id TEXT PRIMARY KEY, bizorg_name TEXT, parent_id TEXT, bizorg_catlog TEXT DEFAULT '2', sort_no INTEGER DEFAULT 0, is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS isc_users (user_id TEXT PRIMARY KEY, username TEXT, real_name TEXT, user_status TEXT DEFAULT '1', base_org_id TEXT DEFAULT '', position_name TEXT DEFAULT '', duty TEXT DEFAULT '', employ_no TEXT DEFAULT '', email TEXT DEFAULT '', is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS isc_user_orgs (user_id TEXT, bizorg_id TEXT, is_primary INTEGER DEFAULT 0, update_date TEXT DEFAULT '', PRIMARY KEY (user_id, bizorg_id))"))

    main_mod._seed_internal_roles()
    from app.foundation import RoleStore

    rs = RoleStore(main_mod.engine)
    rs.ensure()
    rs.seed(["dengjl4430"])

    monkeypatch.setattr(main_mod, "_user_for_token", lambda tok: "alice" if tok == "inst-alice-tok" else None)
    monkeypatch.setattr(main_mod, "_is_admin", lambda u: u == "dengjl4430")
    monkeypatch.setattr(main_mod, "_check_enabled", lambda u: None)

    admin_cookie = main_mod.signer.dumps({"u": "dengjl4430"})

    chat_calls = []
    litellm_deployments = []

    class DummyResp:
        def __init__(self, status_code: int, body: dict | str):
            self.status_code = status_code
            self._body = body
            self.text = json.dumps(body, ensure_ascii=False) if isinstance(body, dict) else str(body)

        def json(self):
            return self._body if isinstance(self._body, dict) else json.loads(self.text)

    def fake_request(method, url, headers=None, json=None, timeout=15):
        if url.endswith("/model/info"):
            return DummyResp(200, {"data": litellm_deployments})
        if url.endswith("/model/new"):
            litellm_deployments.append({"model_name": json["model_name"], "model_info": {"id": "m-1"}})
            return DummyResp(200, {"status": "success"})
        if url.endswith("/model/delete"):
            return DummyResp(200, {"status": "deleted"})
        return DummyResp(200, {})

    reject_reasoning_once = {"flag": False}

    def fake_post(url, headers=None, json=None, timeout=30):
        chat_calls.append(json)
        if reject_reasoning_once["flag"] and "reasoning_effort" in (json or {}):
            return DummyResp(400, {"error": "Unsupported param: reasoning_effort"})
        return DummyResp(200, {"choices": [{"message": {"content": "ok"}}]})

    async def fake_async_post(self, url, headers=None, json=None, timeout=None):
        return fake_post(url, headers=headers, json=json, timeout=timeout or 30)

    import httpx

    monkeypatch.setattr(httpx, "request", fake_request)
    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr(httpx.AsyncClient, "post", fake_async_post)

    tc = TestClient(main_mod.app)
    inst_headers = {"Authorization": "token inst-alice-tok"}

    # 先同步本人文档到个人资料库，验证 /services/platform/mcp JSON-RPC 仅暴露 whoami + 2 个个人资料库工具
    sync_r = tc.post(
        "/services/platform/api/library/personal/sync",
        headers=inst_headers,
        json={
            "items": [
                {
                    "rel_path": "公文拟稿专员/公文行文要点.md",
                    "title": "公文行文要点.md",
                    "ext": ".md",
                    "size_bytes": 256,
                    "content_text": "# 公文版式规范\n严格遵循 GB/T 9704 行文标准。",
                }
            ]
        },
    )
    assert sync_r.status_code == 200

    tools_r = tc.post(
        "/services/platform/mcp",
        headers=inst_headers,
        json={"jsonrpc": "2.0", "id": 0, "method": "tools/list", "params": {}},
    )
    assert {t["name"] for t in tools_r.json()["result"]["tools"]} == {
        "whoami",
        "library_browse_index",
        "library_hybrid_search",
        "library_read_section",
    }
    # 已退役的 library_list_templates / library_search_chunks / library_read_document 必须返回 JSON-RPC -32601
    for retired_name in ("library_list_templates", "library_search_chunks", "library_read_document"):
        old_tpl_r = tc.post(
            "/services/platform/mcp",
            headers=inst_headers,
            json={"jsonrpc": "2.0", "id": 99, "method": "tools/call", "params": {"name": retired_name, "arguments": {}}},
        )
        assert old_tpl_r.json()["error"]["code"] == -32601

    search_mcp_r = tc.post(
        "/services/platform/mcp",
        headers=inst_headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "library_hybrid_search", "arguments": {"query": "行文"}},
        },
    )
    assert search_mcp_r.status_code == 200, search_mcp_r.text
    search_res_obj = search_mcp_r.json()["result"]
    assert search_res_obj["isError"] is False, search_res_obj
    assert "GB/T 9704" in search_res_obj["content"][0]["text"]
    first_hit = json.loads(search_res_obj["content"][0]["text"])["hits"][0]

    for idx, (tool_name, tool_args, expected_kw) in enumerate(
        [
            ("whoami", {}, "alice"),
            ("library_browse_index", {"path_prefix": "公文拟稿专员"}, "公文行文要点.md"),
            ("library_read_section", {"doc_id": first_hit["doc_id"], "section_id": first_hit["section_id"]}, "公文版式规范"),
        ],
        start=2,
    ):
        mcp_r = tc.post(
            "/services/platform/mcp",
            headers=inst_headers,
            json={
                "jsonrpc": "2.0",
                "id": idx,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": tool_args},
            },
        )
        assert mcp_r.status_code == 200, mcp_r.text
        res_obj = mcp_r.json()["result"]
        assert res_obj["isError"] is False, res_obj
        assert expected_kw in res_obj["content"][0]["text"]

    # 2. 验证唯一模型网关 ops_set_tier -> ops_model_test（默认携带 reasoning_effort=minimal + 400 自动回退） -> ops_swap_backup
    tc.cookies.set("dsh-platform-session", admin_cookie)
    r_set = tc.post(
        "/services/platform/api/admin/model-tiers",
        json={"mapping": {"dsh-default": "doubao-seed-2-0-lite"}, "backup_pool": "qwen-plus-bak"},
    )
    assert r_set.status_code == 200, r_set.text
    assert r_set.json()["backup_pool"] == "qwen-plus-bak"

    r_probe = tc.get("/services/platform/api/admin/model-test/dsh-default")
    assert r_probe.status_code == 200
    assert r_probe.json()["ok"] is True
    assert chat_calls[-1]["reasoning_effort"] == "medium"

    # 若上游模型不支持 reasoning_effort 返回 400，自动去掉该参数重试成功
    reject_reasoning_once["flag"] = True
    r_probe_fallback = tc.get("/services/platform/api/admin/model-test/dsh-default")
    assert r_probe_fallback.status_code == 200
    assert r_probe_fallback.json()["ok"] is True
    assert "reasoning_effort" not in chat_calls[-1]

    r_swap = tc.post("/services/platform/api/admin/model-swap", json={})
    assert r_swap.status_code == 200, r_swap.text
    assert r_swap.json()["primary_pool"] == "qwen-plus-bak"
    assert r_swap.json()["backup_pool"] == "doubao-seed-2-0-lite"

    # 3. 验证上游模型列表探测（/v1/models、无 /v1 自动补全 + 404 回退 /models、401 报错、HTML 报错且不泄密钥）
    discover_calls: list[tuple[str, dict]] = []

    class FakeDiscoverResp:
        def __init__(self, status_code: int, body=None, text_body: str = ""):
            self.status_code = status_code
            self._body = body
            self.text = text_body

        def json(self):
            if self._body is None:
                raise ValueError("not json")
            return self._body

    class FakeDiscoverClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, headers=None):
            discover_calls.append((url, dict(headers or {})))
            if url == "http://10.185.66.98:11434/v1/models":
                return FakeDiscoverResp(
                    200,
                    {"data": [{"id": "minimax27"}, {"id": "Qwen3.8-Flash-Next"}, {"id": "minimax27"}]},
                )
            if url == "http://10.185.66.99:8014/custom/v1/models":
                return FakeDiscoverResp(404, {"error": "not found"})
            if url == "http://10.185.66.99:8014/custom/models":
                return FakeDiscoverResp(200, {"models": [{"name": "Qwen3.8-Flash-Next"}]})
            if url == "http://10.185.66.100:8014/api/v1/models":
                return FakeDiscoverResp(401, {"error": "unauthorized"})
            if url == "http://10.185.66.101:8014/v1/models":
                return FakeDiscoverResp(200, None, "<html>login</html>")
            return FakeDiscoverResp(500, {"error": "unexpected"})

    monkeypatch.setattr(main_mod.httpx, "AsyncClient", FakeDiscoverClient)

    r_disc1 = tc.post(
        "/services/platform/api/admin/model-pool/discover",
        json={"base_url": "http://10.185.66.98:11434", "api_key": "sk-intranet-secret-test"},
    )
    assert r_disc1.status_code == 200, r_disc1.text
    d1 = r_disc1.json()
    assert d1["ok"] is True
    assert d1["endpoint"] == "http://10.185.66.98:11434/v1/models"
    assert d1["normalized_base_url"] == "http://10.185.66.98:11434/v1"
    assert d1["models"] == ["minimax27", "Qwen3.8-Flash-Next"]
    assert "sk-intranet-secret-test" not in r_disc1.text
    assert discover_calls[-1][1].get("Authorization") == "Bearer sk-intranet-secret-test"

    r_disc2 = tc.post(
        "/services/platform/api/admin/model-pool/discover",
        json={"base_url": "http://10.185.66.99:8014/custom"},
    )
    assert r_disc2.status_code == 200, r_disc2.text
    assert r_disc2.json()["endpoint"] == "http://10.185.66.99:8014/custom/models"
    assert r_disc2.json()["normalized_base_url"] == "http://10.185.66.99:8014/custom"
    assert r_disc2.json()["models"] == ["Qwen3.8-Flash-Next"]

    r_disc_401 = tc.post(
        "/services/platform/api/admin/model-pool/discover",
        json={"base_url": "http://10.185.66.100:8014/api/v1", "api_key": "sk-bad-key-xyz"},
    )
    assert r_disc_401.status_code == 400
    assert "sk-bad-key-xyz" not in r_disc_401.text

    r_disc_html = tc.post(
        "/services/platform/api/admin/model-pool/discover",
        json={"base_url": "http://10.185.66.101:8014/v1"},
    )
    assert r_disc_html.status_code == 502


def test_plugins_manifest_seed_purge_and_market_index_filtering(tmp_path, monkeypatch):
    """验证 plugins-manifest.json 唯一事实源加载、3 款默认开启办公插件注册、退役能力自动清退与 toolkit_mcp 清零。"""
    import importlib
    from pathlib import Path
    from app.market_index import build_market_index, load_plugins_manifest, retired_builtin_ids

    db_file = tmp_path / "manifest_seed_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "http://127.0.0.1:8000")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-tok-tk")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "tk-secret-key-for-unit-tests-32b!")

    import app.main as main_mod

    importlib.reload(main_mod)
    with main_mod.engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS seen_users (username TEXT PRIMARY KEY, source TEXT, last_seen TEXT)"))
    main_mod.catalog_store.ensure()

    # 模拟旧库中残留已退役插件/MCP/向导与用户启用偏好
    with main_mod.engine.begin() as conn:
        for legacy_id, cat in (
            ("dsh-office-tools", "plugin"),
            ("mcp-office-toolkit", "mcp"),
            ("preset-platform-guide", "preset"),
            ("skill-sgcc-gongwen", "skill"),
        ):
            conn.execute(
                text(
                    "INSERT INTO catalog_items (item, category, kind, title, version, default_enabled, source)"
                    " VALUES (:it, :cat, :cat, :it, '1.0.0', 1, 'builtin')"
                ),
                {"it": legacy_id, "cat": cat},
            )
            conn.execute(
                text("INSERT INTO user_enables (username, item, state) VALUES ('alice', :it, 'enabled')"),
                {"it": legacy_id},
            )

    main_mod._seed_internal_roles()
    all_items = {r["item"]: r for r in main_mod.catalog_store.list_all()}
    manifest = load_plugins_manifest()
    retired = retired_builtin_ids()

    # 退役项已从 catalog_items 与 user_enables 彻底清除
    for r_id in retired:
        assert r_id not in all_items
    with main_mod.engine.connect() as conn:
        rem_enables = [r.item for r in conn.execute(text("SELECT item FROM user_enables")).all()]
    assert not (set(rem_enables) & retired)

    # 1 位全能默认主助手（通用助手）+ 1 位按需开启「扩展开发助手」+ 9 项内置通用技能 + 4 款官方本地 MCP 连接器 + plugins-manifest.json 全部 15 款纯离线插件准确播种
    presets = [r for r in all_items.values() if r["category"] == "preset"]
    skills = [r for r in all_items.values() if r["category"] == "skill"]
    mcps = [r for r in all_items.values() if r["category"] == "mcp"]
    plugins = [r for r in all_items.values() if r["category"] == "plugin"]
    assert len(presets) == 2
    assert any(p["item"] == "preset-standard" and p["default_enabled"] is True for p in presets)
    assert any(p["item"] == "preset-cordis" and p["default_enabled"] is False for p in presets)
    for ret_p in ("preset-writing", "preset-slides", "preset-data"):
        assert ret_p not in all_items
        assert ret_p in retired
    assert {s["item"] for s in skills} == {
        "skill-platform-help",
        "skill-excel-processor",
        "skill-pdf-toolkit",
        "skill-sgcc-word",
        "skill-chart-report",
        "skill-multimodal-studio",
        "skill-dsh-intranet-spec",
    }
    assert "skill-sgcc-writing" not in all_items and "skill-sgcc-writing" in retired
    assert "skill-excel-reconcile" not in all_items and "skill-excel-reconcile" in retired
    assert "sgcc-intranet-mail" not in all_items and "sgcc-intranet-mail" in retired
    assert "mcp-sqlite" not in all_items and "mcp-sqlite" in retired
    assert "mcp-time" not in all_items and "mcp-time" in retired
    assert all(s["default_enabled"] is True for s in skills if s["item"] != "skill-dsh-intranet-spec")
    assert len(all_items["skill-excel-processor"]["spec"]["files"]) >= 1
    assert len(all_items["skill-sgcc-word"]["spec"]["files"]) == 13
    assert {m["item"] for m in mcps} == {"browser"}
    assert "mcp-pdf" not in all_items and "mcp-pdf" in retired
    assert "mcp-fetch" not in all_items and "mcp-fetch" in retired
    assert "dsh-kill-ai-slop" not in all_items and "dsh-kill-ai-slop" in retired
    assert all(m["default_enabled"] is True for m in mcps)
    assert len(plugins) == len(manifest["plugins"]) == 18

    # 3 条重庆内网核心出站白名单由 _seed_internal_roles() 幂等预设且支持管理员停用不被重启覆盖
    seeded_egress = {r["target"]: r for r in main_mod.egress_store.list_rules()}
    for host in ("cas.cq.sgcc.com.cn", "portalnew.cq.sgcc.com.cn", "mailgw.sgcc.com.cn"):
        assert host in seeded_egress
        assert seeded_egress[host]["rule_type"] == "allow"
        assert seeded_egress[host]["enabled"] is True
    main_mod.egress_store.set_enabled(seeded_egress["mailgw.sgcc.com.cn"]["id"], False)
    main_mod.egress_store.seed_defaults()
    assert next(r for r in main_mod.egress_store.list_rules() if r["target"] == "mailgw.sgcc.com.cn")["enabled"] is False
    main_mod.egress_store.set_enabled(seeded_egress["mailgw.sgcc.com.cn"]["id"], True)

    for must_on, ver in (
        ("@deepseek-ai/dsh-experimental-session-titles-bundle", "0.3.0-rc.4"),
        ("@deepseek-ai/dsh-session-auto-resume", "0.3.0-rc.4"),
        ("dsh-compaction-weave", "0.8.24"),
        ("dsh-univer-office", "0.6.2"),
        ("dsh-tool-search", "0.1.19"),
        ("dsh-md-plus", "0.6.2"),
        ("dsh-genui", "0.3.6"),
        ("@showin2333/dsh-plugin-share-image", "1.1.3"),
        ("dsh-prime-memory", "0.36.0"),
        ("dsh-sgcc-sso-auth", "2.2.0"),
        ("dsh-ppt", "1.3.2"),
        ("dsh-message-rewind", "1.7.8"),
        ("dsh-language-guard", "0.4.1"),
    ):
        assert all_items[must_on]["default_enabled"] is True
        assert all_items[must_on]["version"] == ver
    for opt_market, ver in (
        ("@deepseek-ai/dsh-experimental-session-search", "0.3.0-rc.4"),
        ("@deepseek-ai/dsh-timeline", "0.3.0-rc.4"),
        ("@jeffreylong/dsh-mindmap", "0.2.1"),
        ("dsh-xmind-excel", "1.0.6"),
    ):
        assert all_items[opt_market]["default_enabled"] is False
        assert all_items[opt_market]["version"] == ver

    # build_market_index 自动过滤 Verdaccio 中可能残留的 retired_builtin_ids 包，保留 dsh-univer-office 与 dsh-md-plus
    idx_out = build_market_index(
        [
            {"name": "dsh-office-tools", "versions": {"1.0.8": {"dsh": {"kind": "plugin", "title": "旧包"}}}},
            {"name": "dsh-office-kit", "versions": {"0.4.8": {"dsh": {"kind": "plugin", "title": "已退役套件"}}}},
            {"name": "dsh-deepread", "versions": {"1.0.1": {"dsh": {"kind": "plugin", "title": "已退役精读"}}}},
            {"name": "dsh-univer-office", "versions": {"0.6.2": {"dsh": {"kind": "plugin", "title": "Univer"}}}},
            {"name": "dsh-md-plus", "versions": {"0.6.2": {"dsh": {"kind": "plugin", "title": "排版增强"}}}},
        ],
        "http://verdaccio:4873",
    )
    assert [p["name"] for p in idx_out["plugins"]] == ["dsh-md-plus", "dsh-univer-office"]

    # toolkit_mcp.py 文件已物理删除且旧端点返回 404
    repo_root = Path(__file__).resolve().parents[2]
    assert not (repo_root / "deploy/platform/app/toolkit_mcp.py").exists()
    tc = TestClient(main_mod.app)
    assert tc.post("/services/platform/mcp-toolkit", json={}).status_code == 404
    assert tc.post("/services/platform/mcp-enterprise-utils", json={}).status_code == 404


def test_keep_alive_daemon_browser_activity_throttle_and_hub_config(tmp_path, monkeypatch):
    """验证单用户常驻保活 CRUD/守护协程自动续期拉起/免回收保护、浏览器 120s 节流续期与 Hub 28800s/远程节点契约。"""
    import importlib
    from pathlib import Path
    import types

    db_file = tmp_path / "keep_alive_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "http://127.0.0.1:8000")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-tok-ka")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "ka-secret-key-for-unit-tests-32b!")
    monkeypatch.setenv("DSH_PLATFORM_ADMINS", "admin")

    import app.main as main_mod

    importlib.reload(main_mod)
    with main_mod.engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS seen_users (username TEXT PRIMARY KEY, source TEXT, last_seen TEXT)"))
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
    IscSyncStore(main_mod.engine).apply(
        "syncUser",
        [
            {"USER_ID": "u_adm", "LOGIN_NAME": "admin", "REAL_NAME": "管理员", "USER_STATUS": "1", "BIZORG_ID": "d1"},
            {"USER_ID": "u_ali", "LOGIN_NAME": "alice", "REAL_NAME": "张敏", "USER_STATUS": "1", "BIZORG_ID": "d1"},
            {"USER_ID": "u_bob", "LOGIN_NAME": "bob", "REAL_NAME": "李强", "USER_STATUS": "1", "BIZORG_ID": "d1"},
        ],
    )
    main_mod._seed_internal_roles()

    hub_state = {
        "alice": {"name": "alice", "last_activity": "2020-01-01T00:00:00Z", "servers": {}},
        "bob": {"name": "bob", "last_activity": "2020-01-01T00:00:00Z", "servers": {"": {"ready": True}}},
    }
    hub_posts: list[str] = []
    hub_deletes: list[str] = []
    activity_touches: list[str] = []

    monkeypatch.setattr(main_mod, "_users_directory", lambda: {"admin": True, "alice": True, "bob": True})
    monkeypatch.setattr(main_mod, "_hub_user", lambda u: hub_state.get(u))
    monkeypatch.setattr(
        main_mod,
        "_hub_get",
        lambda path: types.SimpleNamespace(
            status_code=200,
            json=lambda: list(hub_state.values()) if path == "/users" else {},
        ),
    )
    monkeypatch.setattr(
        main_mod,
        "_hub_post",
        lambda path, *a, **k: (hub_posts.append(path), types.SimpleNamespace(status_code=202, text=""))[1],
    )
    monkeypatch.setattr(
        main_mod,
        "_hub_delete",
        lambda path: (hub_deletes.append(path), types.SimpleNamespace(status_code=204, text=""))[1],
    )
    monkeypatch.setattr(main_mod, "_post_hub_user_activity", lambda u: (activity_touches.append(u), True)[1])

    tc = TestClient(main_mod.app)
    adm_h = {"Cookie": f"dsh-platform-session={main_mod.signer.dumps({'u': 'admin'})}"}
    alice_h = {"Cookie": f"dsh-platform-session={main_mod.signer.dumps({'u': 'alice'})}"}

    # 1. 默认空闲回收时长已提升为 1440 分钟（86400 秒 / 24 小时），且 /api/admin/health 已移除 onlyoffice 探针
    q_resp = tc.get("/services/platform/api/admin/runtime-quotas", headers=adm_h).json()
    assert q_resp["defaults"]["idle_timeout_minutes"] == 1440
    health_names = {s["name"] for s in tc.get("/services/platform/api/admin/health", headers=adm_h).json()["services"]}
    assert "onlyoffice" not in health_names

    # 2. 开启 alice 常驻保活 -> 写 instance_keep_alive_update 审计 -> /api/admin/users 返回 keep_alive=True -> _keep_alive_tick 自动拉起未运行实例
    r_ka_put = tc.put(
        "/services/platform/api/admin/instances/alice/keep-alive",
        headers=adm_h,
        json={"keep_alive": True},
    )
    assert r_ka_put.status_code == 200
    assert r_ka_put.json()["keep_alive"] is True
    assert "alice" in tc.get("/services/platform/api/admin/instances/keep-alive", headers=adm_h).json()["usernames"]
    assert "alice" in tc.get(
        "/services/platform/api/internal/keep-alive",
        headers={"Authorization": "token svc-tok-ka"},
    ).json()["usernames"]

    users_map = {u["username"]: u for u in tc.get("/services/platform/api/admin/users", headers=adm_h).json()["users"]}
    assert users_map["alice"]["keep_alive"] is True
    assert users_map["bob"]["keep_alive"] is False

    aud_ka = tc.get("/services/platform/api/admin/audit?action=instance_keep_alive_update&limit=5", headers=adm_h).json()["events"]
    assert any(ev["target"] == "alice" and ev["detail"].get("keep_alive") is True for ev in aud_ka)

    # _keep_alive_tick 对未运行的 alice 自动调用 /users/alice/server 拉起，且运行后免受 ops_recycle 闲置回收
    hub_posts.clear()
    tick_res = main_mod._keep_alive_tick()
    assert any(x["username"] == "alice" and x["spawned"] is True for x in tick_res)
    assert "/users/alice/server" in hub_posts

    hub_state["alice"]["servers"] = {"": {"ready": True}}
    rec_res = tc.post("/services/platform/api/admin/recycle", headers=adm_h).json()
    assert "bob" in rec_res["stopped"]
    assert "alice" not in rec_res["stopped"]

    # 3. 浏览器访问平台 API 时按每用户 120s 节流异步通知 Hub 刷新活跃状态
    main_mod._LAST_HUB_ACTIVITY_TOUCH.clear()
    activity_touches.clear()
    assert tc.get("/services/platform/api/catalog", headers=alice_h).status_code == 200
    assert tc.get("/services/platform/api/catalog", headers=alice_h).status_code == 200
    main_mod._ACTIVITY_EXECUTOR.shutdown(wait=True)
    from concurrent.futures import ThreadPoolExecutor

    main_mod._ACTIVITY_EXECUTOR = ThreadPoolExecutor(max_workers=2)
    assert activity_touches.count("alice") == 1

    # 4. 校验 deploy/hub/jupyterhub_config.py 静态与边界契约（86400s 默认、>=60 下限、DSH_DOCKER_HOST、零 onlyoffice/VAULT）
    repo_root = Path(__file__).resolve().parents[2]
    jhub_src = (repo_root / "deploy/hub/jupyterhub_config.py").read_text(encoding="utf-8")
    assert 'os.environ.get("DSH_IDLE_TIMEOUT", "86400")' in jhub_src
    assert "IDLE_TIMEOUT < 60" in jhub_src
    assert "DSH_DOCKER_HOST" in jhub_src
    assert "onlyoffice" not in jhub_src
    assert "DSH_VAULT_GATE_KEY" not in jhub_src
    assert not (repo_root / "deploy/onlyoffice").exists()


def test_disabled_user_audit_retention_and_oauth_callback_block(v2_env, tmp_path, monkeypatch):
    """验证停用员工历史审计按部门子树仍可追溯，同时 ACL 排除停用账号且 oauth_callback 拦截已停用员工登录。"""
    from app.catalog import org_subtree_usernames

    client: TestClient = v2_env["client"]
    engine = v2_env["engine"]
    audit = v2_env["audit"]
    isc = IscSyncStore(engine)
    adm_h = {"x-test-user": "admin"}

    # 先录入在职员工 charlie 及其审计轨迹，再将其在 ISC 中停用 (USER_STATUS="0")
    isc.apply(
        "syncUser",
        [{"USER_ID": "u_charlie", "LOGIN_NAME": "charlie", "REAL_NAME": "赵工(运检班)", "USER_STATUS": "1", "BIZORG_ID": "t_yj"}],
    )
    audit.record(
        "charlie",
        "user_input",
        "离岗前历史操作留痕",
        {"user_text": "离岗前历史操作留痕"},
        session_id="sess-charlie-hist",
        preset_id="standard",
        turn=1,
    )
    isc.apply(
        "syncUser",
        [{"USER_ID": "u_charlie", "LOGIN_NAME": "charlie", "REAL_NAME": "赵工(运检班)", "USER_STATUS": "0", "BIZORG_ID": "t_yj"}],
    )

    active_names = org_subtree_usernames(engine, "d_xt", include_disabled=False)
    all_hist_names = org_subtree_usernames(engine, "d_xt", include_disabled=True)
    assert "charlie" not in active_names
    assert "charlie" in all_hist_names

    # 按信通部 (d_xt) 子树筛查审计会话与原子事件，必须保留已停用员工 charlie 的历史记录
    sess_rows = client.get("/api/admin/audit/sessions?org_id=d_xt", headers=adm_h).json()["sessions"]
    assert any(s["session_id"] == "sess-charlie-hist" and s["actor"] == "charlie" for s in sess_rows)
    ev_rows = client.get("/api/admin/audit?org_id=d_xt&category=default", headers=adm_h).json()["events"]
    assert any(e["actor"] == "charlie" for e in ev_rows)

    # 验证 app.main:oauth_callback 拒绝已停用账号建立平台会话
    import importlib
    import httpx

    db_file = tmp_path / "oauth_disabled_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "http://127.0.0.1:8000")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-tok-oauth")
    monkeypatch.setenv("DSH_IDP", "local")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "oauth-secret-key-for-unit-tests-32b!")

    import app.main as main_mod

    importlib.reload(main_mod)

    class DummyTokenResp:
        status_code = 200

        def json(self):
            return {"access_token": "tok-disabled-charlie"}

    monkeypatch.setattr(httpx, "post", lambda *a, **kw: DummyTokenResp())
    monkeypatch.setattr(main_mod, "_user_for_token", lambda tok: "charlie")
    monkeypatch.setattr(main_mod, "_users_directory", lambda: {"charlie": False})

    tc = TestClient(main_mod.app)
    # 缺失 OAUTH_STATE_COOKIE 直接访问 oauth_callback 必须返回 400 而非 500 TypeError
    cb_missing_cookie = tc.get("/services/platform/oauth_callback?code=c1&state=st-123", follow_redirects=False)
    assert cb_missing_cookie.status_code == 400
    assert cb_missing_cookie.json()["error"] == "bad oauth state"

    state_cookie = main_mod.signer.dumps({"s": "st-123", "next": "/"})
    tc.cookies.set(main_mod.OAUTH_STATE_COOKIE, state_cookie)
    cb_resp = tc.get("/services/platform/oauth_callback?code=c1&state=st-123", follow_redirects=False)
    assert cb_resp.status_code == 403
    assert cb_resp.json()["error"] == "account disabled"
    assert main_mod.SESSION_COOKIE not in cb_resp.cookies


def test_phase1_security_hardening_contracts(v2_env, monkeypatch):
    """验证 Phase-1 安全加固契约：
    1) /plugin-index.json 未登录返回 401，浏览器/服务令牌认证返回 200；
    2) 管理端点（含 /api/admin/roles、/api/admin/audit*、/api/admin/catalog、/api/admin/egress-whitelist）严禁管理员实例令牌（source=instance）调用；
    3) 资料库 /raw 下载强制携带 nosniff + CSP，且 .html/.svg 即使带 ?inline=1 也强制转为 attachment 下载；
    4) 工坊远程 MCP headers 在浏览器通道与 /ops 巡检脱敏为 ******、回写保留原密钥、实例履约通道下发真实值、打包发布剥离明文密钥；
    5) 审核流去重、无组织归属申请 400 拦截、Verdaccio 不可达严格 502 Fail-Loud、封禁同步下架已发布能力；
    6) 团队空间协作者管理仅限创建者或平台管理员，且部门空间自动前缀公司简称。
    """
    client: TestClient = v2_env["client"]
    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    alice_inst = {"x-test-user": "alice", "x-test-source": "instance"}
    bob_brw = {"x-test-user": "bob", "x-test-source": "browser"}
    adm_brw = {"x-test-user": "admin", "x-test-source": "browser"}
    adm_inst = {"x-test-user": "admin", "x-test-source": "instance"}

    # 1. /plugin-index.json 未认证必须 401，浏览器/服务令牌认证 200
    assert client.get("/plugin-index.json").status_code == 401
    assert client.get("/plugin-index.json", headers={"Authorization": "token wrong-tok"}).status_code == 401
    assert client.get("/plugin-index.json", headers=alice_brw).status_code == 200
    assert client.get("/plugin-index.json", headers={"Authorization": "token svc-secret"}).status_code == 200

    # 2. 管理员的实例令牌（source=instance）严禁调用任何 /api/admin/* 治理接口
    for adm_path in (
        "/api/admin/roles",
        "/api/admin/services",
        "/api/admin/audit",
        "/api/admin/audit/sessions",
        "/api/admin/catalog",
        "/api/admin/egress-whitelist",
    ):
        assert client.get(adm_path, headers=adm_inst).status_code == 403, f"instance token must be blocked on {adm_path}"
    assert client.get("/api/admin/roles", headers=adm_brw).status_code == 200

    # 3. 工坊远程 MCP headers 掩码、保留原密钥、实例通道真实值与发布剥离密钥
    client.post(
        "/api/admin/egress-whitelist",
        json={"target": "10.66.77.88", "port": 9000, "protocol": "any", "description": "MCP 鉴权测试"},
        headers=adm_brw,
    )
    rules = client.get("/api/admin/egress-whitelist", headers=adm_brw).json()["rules"]
    assert any(r["host"] == "10.66.77.88" and r["protocol"] == "all" for r in rules)

    r_mcp = client.post(
        "/api/workshop/mcps",
        json={
            "slug": "sec-mcp",
            "title": "加密头测试 MCP",
            "url": "http://10.66.77.88:9000/mcp",
            "headers": {"Authorization": "Bearer RealSecretToken#999"},
        },
        headers=alice_brw,
    )
    assert r_mcp.status_code == 200
    mcp_ws_id = r_mcp.json()["item"]["id"]
    assert r_mcp.json()["item"]["spec"]["headers"]["Authorization"] == "******"

    # 浏览器端与管理员巡检端均只见掩码 ******
    brw_ws = client.get("/api/workshop/items", headers=alice_brw).json()["items"]
    assert next(x for x in brw_ws if x["id"] == mcp_ws_id)["spec"]["headers"]["Authorization"] == "******"
    adm_ws = client.get("/api/admin/workshop-items", headers=adm_brw).json()["items"]
    assert next(x for x in adm_ws if x["id"] == mcp_ws_id)["spec"]["headers"]["Authorization"] == "******"

    # 前端编辑保存时回传 ****** 自动保留原真实密钥
    r_mcp_upd = client.post(
        "/api/workshop/mcps",
        json={
            "slug": "sec-mcp",
            "title": "加密头测试 MCP（改名）",
            "url": "http://10.66.77.88:9000/mcp",
            "headers": {"Authorization": "******"},
        },
        headers=alice_brw,
    )
    assert r_mcp_upd.status_code == 200
    inst_ws = client.get("/api/workshop/items", headers=alice_inst).json()["items"]
    assert next(x for x in inst_ws if x["id"] == mcp_ws_id)["spec"]["headers"]["Authorization"] == "Bearer RealSecretToken#999"

    # 5. 同一工坊项重复提交上架审核自动合并单号；旧组织树范围 dept/company/orgs 严格 400；封禁同步下架
    assert (
        client.post(
            "/api/workshop/publish-requests",
            json={"workshop_item_id": mcp_ws_id, "target_scope": "dept"},
            headers=alice_brw,
        ).status_code
        == 400
    )
    p1 = client.post("/api/workshop/publish-requests", json={"workshop_item_id": mcp_ws_id, "target_scope": "assigned"}, headers=alice_brw)
    p2 = client.post("/api/workshop/publish-requests", json={"workshop_item_id": mcp_ws_id, "target_scope": "public", "note": "更新范围"}, headers=alice_brw)
    assert p1.status_code == 200 and p2.status_code == 200
    assert p1.json()["request"]["id"] == p2.json()["request"]["id"]
    req_id = p2.json()["request"]["id"]

    # V3 收敛后工坊能力（skill/mcp/preset）直接结构化落库不再推假 .tgz 进 Verdaccio，审批响应对浏览器会话严格掩码密钥头
    r_ok_pub = client.post(f"/api/admin/publish-requests/{req_id}/approve", json={}, headers=adm_brw)
    assert r_ok_pub.status_code == 200, r_ok_pub.text
    assert r_ok_pub.json()["catalog_item"]["visibility_mode"] == "public"
    cat_pkg = r_ok_pub.json()["catalog_item"]["item"]
    assert "RealSecretToken#999" not in json.dumps(r_ok_pub.json())
    assert r_ok_pub.json()["catalog_item"]["spec"]["mcp"]["headers"]["Authorization"] == "******"

    # 封禁源工坊项后，已上架到共享目录的条目同步移除
    assert v2_env["catalog"].get_item(cat_pkg) is not None
    client.post(f"/api/admin/workshop-items/{mcp_ws_id}/ban", json={"reason": "合规下线"}, headers=adm_brw)
    assert v2_env["catalog"].get_item(cat_pkg) is None

    # 申请指定人员（assigned）上架时，审核通过默认先授权给申请人本人（绝不回退为 public 全员公开）
    orphan_h = {"x-test-user": "orphan_u", "x-test-source": "browser"}
    r_orphan_sk = client.post(
        "/api/workshop/skills",
        json={"slug": "orphan-sk", "title": "无组织技能", "skill_md": "# test"},
        headers=orphan_h,
    )
    orphan_req = client.post(
        "/api/workshop/publish-requests",
        json={"workshop_item_id": r_orphan_sk.json()["item"]["id"], "target_scope": "assigned"},
        headers=orphan_h,
    ).json()["request"]["id"]
    r_orphan_app = client.post(f"/api/admin/publish-requests/{orphan_req}/approve", json={}, headers=adm_brw)
    assert r_orphan_app.status_code == 200
    assert r_orphan_app.json()["catalog_item"]["visibility_mode"] == "assigned"
    assert r_orphan_app.json()["catalog_item"]["usernames"] == ["orphan_u"]


def test_phase2_catalog_workshop_and_html_extract_contracts(v2_env, monkeypatch):
    """验证能力目录、工坊自动标识与密钥头留空保持，以及 HTML 纯文本结构化提取去脚本。"""
    import httpx

    client = v2_env["client"]
    catalog = v2_env["catalog"]

    adm_h = {"x-test-user": "admin", "x-test-source": "browser"}
    ext_h = {"x-test-user": "chengxiao", "x-test-source": "browser"}

    # HTML 结构化提取剥离 <script> 标签保留纯文本供个人资料库索引
    html_raw = "<html><head><script>alert(1)</script></head><body><h1>季度巡检简报</h1><p>核心路由器运行平稳无告警。</p></body></html>".encode("utf-8")
    extracted = extract_structured_markdown(".html", html_raw)
    assert "<script>" not in extracted and "alert(1)" not in extracted
    assert "核心路由器运行平稳无告警" in extracted

    # 虚构业务数字员工已退役，底座仅保留按需开启的 preset-cordis（零特定单位硬编码）
    for retired_emp in ("preset-table-reconciler", "preset-contract-auditor", "preset-web-researcher", "preset-doc-publisher"):
        assert catalog.get_item(retired_emp) is None
    cordis_row = catalog.get_item("preset-cordis")
    assert cordis_row is not None
    assert cordis_row["default_enabled"] is False
    assert "国网信通" not in cordis_row["description"]

    # 新上传业务应用默认 visibility_mode="orgs", org_ids=[]（未经管理员显式授权前任何员工不可见）
    monkeypatch.setattr(httpx, "get", lambda *a, **k: type("R", (), {"status_code": 404, "json": lambda self: {}})())
    monkeypatch.setattr(httpx, "put", lambda *a, **k: type("R", (), {"status_code": 201, "json": lambda self: {"ok": True}, "text": "{}"})())
    new_app_tgz = _make_tgz(
        {
            "name": "dsh-web-knowledge",
            "version": "0.1.0",
            "description": "制度知识问答应用",
            "dsh": {"kind": "plugin", "appKind": "business-app", "title": "知识门户"},
        }
    )
    r_new_app = client.post("/api/admin/catalog", content=new_app_tgz, headers=adm_h)
    assert r_new_app.status_code == 200, r_new_app.text
    assert r_new_app.json()["item"]["visibility_mode"] == "assigned"
    assert r_new_app.json()["item"]["usernames"] == []
    alice_inst_items = client.get(
        "/api/instance/market",
        headers={"x-test-user": "alice", "x-test-source": "instance"},
    ).json()["items"]
    assert all(x["item"] != "dsh-web-knowledge" for x in alice_inst_items)

    # 工坊省去 slug 时后端自动生成合法 slug，且连接器密钥头留空不覆盖原密文
    client.post(
        "/api/admin/egress-whitelist",
        json={"target": "10.77.0.0/16", "port": 9000, "description": "工坊自动标识测试"},
        headers=adm_h,
    )
    r_auto_emp = client.post(
        "/api/workshop/presets",
        json={"title": "班组日报整理员", "systemPrompt": "按条整理每日巡检简报。"},
        headers=ext_h,
    )
    assert r_auto_emp.status_code == 200, r_auto_emp.text
    assert r_auto_emp.json()["item"]["slug"].startswith("emp-")

    r_auto_mcp = client.post(
        "/api/workshop/mcps",
        json={
            "title": "台账连接器",
            "url": "http://10.77.1.5:9000/mcp",
            "headers": {"Authorization": "Bearer TopSecretValue123"},
        },
        headers=ext_h,
    )
    assert r_auto_mcp.status_code == 200, r_auto_mcp.text
    mcp_item = r_auto_mcp.json()["item"]
    assert mcp_item["spec"]["headers"]["Authorization"] == "******"

    r_edit_mcp = client.post(
        "/api/workshop/mcps",
        json={
            "id": mcp_item["id"],
            "title": "台账连接器（更新说明）",
            "description": "保留原密钥",
            "url": "http://10.77.1.5:9000/mcp",
            "headers": {"Authorization": ""},
        },
        headers=ext_h,
    )
    assert r_edit_mcp.status_code == 200, r_edit_mcp.text
    raw_stored = catalog.get_workshop_item(mcp_item["id"])
    assert raw_stored["spec"]["headers"]["Authorization"] == "Bearer TopSecretValue123"


def test_phase2_ops_ui_quotas_and_token_hygiene(tmp_path, monkeypatch):
    """验证模块化 /ops 静态资源门禁、实例空闲回收 >=60s 校验与容器启动脚本 JUPYTERHUB_API_TOKEN 剥离。"""
    import importlib
    from pathlib import Path

    db_file = tmp_path / "phase2_ops_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "http://127.0.0.1:8000")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-tok-p2")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "p2-secret-key-for-unit-tests-32b!")
    monkeypatch.setenv("DSH_PLATFORM_ADMINS", "admin")

    import app.main as main_mod

    importlib.reload(main_mod)
    with main_mod.engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS seen_users (username TEXT PRIMARY KEY, source TEXT, last_seen TEXT)"))
    main_mod._seed_internal_roles()
    monkeypatch.setattr(main_mod, "_check_enabled", lambda u: None)

    admin_cookie = main_mod.signer.dumps({"u": "admin"})
    alice_cookie = main_mod.signer.dumps({"u": "alice"})

    tc = TestClient(main_mod.app)

    # 1. qingheng.css 允许未登录等待页加载，但 /ops-assets/core.js 仅限管理员浏览器会话读取
    r_css = tc.get("/services/platform/ops-assets/qingheng.css")
    assert r_css.status_code == 200
    assert "--q-brand" in r_css.text

    assert tc.get("/services/platform/ops-assets/core.js").status_code == 401
    tc.cookies.set("dsh-platform-session", alice_cookie)
    assert tc.get("/services/platform/ops-assets/core.js").status_code == 403

    tc.cookies.set("dsh-platform-session", admin_cookie)
    r_ops = tc.get("/services/platform/ops")
    assert r_ops.status_code == 200
    assert "no-store" in (r_ops.headers.get("cache-control") or "")
    assert "ops-assets/core.js" in r_ops.text
    assert tc.get("/services/platform/ops-assets/core.js").status_code == 200
    assert tc.get("/services/platform/ops-assets/panels/models.js").status_code == 200
    assert tc.get("/services/platform/ops-assets/../main.py").status_code == 404

    # 2. 空闲回收时长低于 60 秒必须返回 400 中文人话提示（error 字段保持字符串向后兼容）
    r_bad_q = tc.post(
        "/services/platform/api/admin/runtime-quotas",
        json={"idle_timeout_seconds": 45},
    )
    assert r_bad_q.status_code == 400
    assert isinstance(r_bad_q.json()["error"], str)
    assert "60 秒" in r_bad_q.json()["error"]

    r_ok_q = tc.post(
        "/services/platform/api/admin/runtime-quotas",
        json={"idle_timeout_seconds": 600},
    )
    assert r_ok_q.status_code == 200
    assert r_ok_q.json()["quotas"]["idle_timeout_minutes"] == 10

    # 3. 核验 start.sh 与宿主单点令牌模块 host-token.mjs 卫生：dsh web 以 env -u JUPYTERHUB_API_TOKEN 启动
    repo_root = Path(__file__).resolve().parents[2]
    start_sh = (repo_root / "deploy/instance/start.sh").read_text(encoding="utf-8")
    assert "env -u JUPYTERHUB_API_TOKEN dsh web" in start_sh
    assert "chmod 0600 \"$_HOST_HUB_TOK_FILE\"" in start_sh
    assert "python3 /opt/dsh-web/run-standaloneproxy.py" in start_sh
    assert "DSH_CORE_OUT" in start_sh

    host_tok_src = (repo_root / "deploy/instance/host-token.mjs").read_text(encoding="utf-8")
    assert "dsh.hostHubToken" in host_tok_src
    assert "unlinkSync" in host_tok_src

    for rel in (
        "deploy/instance/dsh-web-activity.mjs",
        "deploy/instance/dsh-web-mcp.mjs",
        "deploy/instance/audit-watch.mjs",
        "deploy/instance/plugins/dsh-web-market/host.js",
        "deploy/instance/plugins/dsh-web-sample/host.js",
    ):
        p = repo_root / rel
        if p.exists():
            src = p.read_text(encoding="utf-8")
            assert "host-token.mjs" in src, f"missing host-token.mjs import in {rel}"
            assert "readHostHubToken" in src, f"missing readHostHubToken call in {rel}"


def test_contract_audit_regressions(v2_env):
    """回归验证全量契约审计修复项：
    1) /api/admin/audit 与 /api/admin/audit/sessions 支持 ?action= 精确筛选；
    2) 工坊 .zip 技能上传后再编辑 skill_md 时，保留原压缩包内的附属脚本文件；
    3) 前端已彻底移除 VaultSection.jsx，AccountSection.jsx 读取 me.is_admin。
    """
    import base64
    import io
    import zipfile
    from pathlib import Path

    client: TestClient = v2_env["client"]
    audit = v2_env["audit"]
    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    adm_brw = {"x-test-user": "admin", "x-test-source": "browser"}

    # 1. 行为审计 ?action= 过滤
    audit.record("alice", "user_input", "sess-act-1", {"user_text": "帮我查台账"}, session_id="sess-act-1")
    audit.record("alice", "command", "ls -la", {"command": "ls -la"}, session_id="sess-act-2")

    evs_cmd = client.get("/api/admin/audit?action=command", headers=adm_brw).json()["events"]
    assert len(evs_cmd) >= 1
    assert all(e["action"] == "command" for e in evs_cmd)

    sess_cmd = client.get("/api/admin/audit/sessions?action=command", headers=adm_brw).json()["sessions"]
    sess_ids = {s["session_id"] for s in sess_cmd}
    assert "sess-act-2" in sess_ids
    assert "sess-act-1" not in sess_ids

    # 2. 工坊 .zip 技能二次编辑正文不丢失附属脚本文件
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("SKILL.md", "---\nname: zip-demo\ndescription: demo\n---\n# 初始版本")
        zf.writestr("scripts/helper.py", "print('ok')\n")
    b64 = base64.b64encode(zbuf.getvalue()).decode("ascii")

    r_up = client.post(
        "/api/workshop/skills",
        headers=alice_brw,
        json={"title": "压缩技能包", "archive_b64": b64, "filename": "zip-demo.zip"},
    )
    assert r_up.status_code == 200
    saved1 = r_up.json()["item"]
    assert len(saved1["spec"]["files"]) == 1

    r_edit = client.post(
        "/api/workshop/skills",
        headers=alice_brw,
        json={
            "id": saved1["id"],
            "slug": saved1["slug"],
            "title": "压缩技能包",
            "skill_md": "---\nname: zip-demo\ndescription: demo\n---\n# 二次编辑版本",
        },
    )
    assert r_edit.status_code == 200
    saved2 = r_edit.json()["item"]
    assert "二次编辑版本" in saved2["spec"]["skill_md"]
    assert len(saved2["spec"]["files"]) == 1
    assert saved2["spec"]["files"][0]["path"] == "scripts/helper.py"

    # 3. 静态核对前端已移除 VaultSection.jsx，AccountSection.jsx 读取 me.is_admin
    repo_root = Path(__file__).resolve().parents[2]
    assert not (repo_root / "deploy/instance/plugins/dsh-web-nav/src/VaultSection.jsx").exists()
    acct_jsx = (repo_root / "deploy/instance/plugins/dsh-web-nav/src/AccountSection.jsx").read_text(encoding="utf-8")
    assert "me.is_admin" in acct_jsx


def test_adr_0005_dual_egress_and_visual_ops(v2_env):
    """验证联网访问控制双模切换与管理后台网页可视化新建官方数字员工/技能。"""
    client: TestClient = v2_env["client"]
    egress = v2_env["egress"]
    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    adm_brw = {"x-test-user": "admin", "x-test-source": "browser"}

    # 1. 默认 open 模式：百度直接允许，云元数据 169.254.169.254 永远阻断，黑名单规则实时拦截
    assert egress.get_mode() == "open"
    ok_bd, _ = egress.is_url_allowed("https://www.baidu.com/s?wd=google")
    assert ok_bd is True
    ok_meta, _ = egress.is_url_allowed("http://169.254.169.254/latest/meta-data/")
    assert ok_meta is False

    r_deny = client.post(
        "/api/admin/egress-whitelist",
        headers=adm_brw,
        json={"target": "bad.example.com", "rule_type": "deny", "description": "测试黑名单"},
    )
    assert r_deny.status_code == 200
    ok_denied, _ = egress.is_url_allowed("https://sub.bad.example.com/path")
    assert ok_denied is False

    # 切换为严格白名单模式后，未登记域名拦截，登记根域 baidu.com 后自动放行 www.baidu.com
    r_mode = client.put("/api/admin/egress-mode", headers=adm_brw, json={"mode": "whitelist"})
    assert r_mode.status_code == 200
    assert egress.get_mode() == "whitelist"
    assert egress.is_url_allowed("https://www.baidu.com")[0] is False
    # 核心内网底座服务自动放行，但已退役的 OnlyOffice 已从核心白名单与空间汇总接口中彻底移除
    assert egress.is_url_allowed("http://platform:8000/healthz")[0] is True
    assert egress.is_url_allowed("http://onlyoffice:80/healthcheck")[0] is False
    client.post(
        "/api/admin/egress-whitelist",
        headers=adm_brw,
        json={"target": "baidu.com", "rule_type": "allow", "description": "百度搜索"},
    )
    assert egress.is_url_allowed("https://www.baidu.com/s?wd=test")[0] is True
    client.put("/api/admin/egress-mode", headers=adm_brw, json={"mode": "open"})

    assert client.get("/api/admin/library/spaces-summary", headers=adm_brw).status_code == 404

    # 3. 管理员可视化新建官方数字员工
    r_vis = client.post(
        "/api/admin/catalog/visual",
        headers=adm_brw,
        json={
            "category": "preset",
            "title": "安全通报核查专员",
            "avatarChar": "安",
            "roleTitle": "安全监察 · 隐患汇总",
            "description": "汇总各部门安全检查隐患并生成整改通知",
            "systemPrompt": "你是安全通报核查专员，按标准列出问题、责任部门与整改期限。",
            "skills": ["office-docx"],
            "visibility_mode": "public",
            "default_enabled": True,
        },
    )
    assert r_vis.status_code == 200
    assert r_vis.json()["item"]["category"] == "preset"

    # 4. 在线多文件脚本技能保存（/api/workshop/skills inline files）与管理后台 .zip 复合技能包上传
    import base64 as _b64
    import io as _io
    import zipfile as _zf

    inline_py = _b64.b64encode(b"print('hello sandbox')\n").decode("ascii")
    r_inline_sk = client.post(
        "/api/workshop/skills",
        headers=alice_brw,
        json={
            "title": "在线编写脚本技能",
            "description": "自带 Python 数据核查脚本",
            "skill_md": "# 步骤\n1. 执行 scripts/check.py",
            "files": [{"path": "scripts/check.py", "content_b64": inline_py}],
        },
    )
    assert r_inline_sk.status_code == 200
    assert r_inline_sk.json()["item"]["spec"]["files"] == [
        {"path": "scripts/check.py", "content_b64": inline_py}
    ]

    adm_zbuf = _io.BytesIO()
    with _zf.ZipFile(adm_zbuf, "w") as az:
        az.writestr("SKILL.md", "---\nname: adm-zip-sk\ndescription: 官方脚本技能\n---\n# 官方巡检步骤")
        az.writestr("scripts/inspect_portal.py", "print('portal ok')\n")
    adm_zb64 = _b64.b64encode(adm_zbuf.getvalue()).decode("ascii")
    r_adm_sk = client.post(
        "/api/admin/catalog/visual",
        headers=adm_brw,
        json={
            "category": "skill",
            "title": "门户网页自动巡检技能",
            "description": "官方复合脚本技能包",
            "archive_b64": adm_zb64,
            "filename": "portal-inspector.zip",
            "visibility_mode": "public",
            "default_enabled": True,
        },
    )
    assert r_adm_sk.status_code == 200, r_adm_sk.text
    adm_saved_sk = r_adm_sk.json()["item"]
    assert adm_saved_sk["category"] == "skill"
    assert len(adm_saved_sk["spec"]["files"]) == 1
    assert adm_saved_sk["spec"]["files"][0]["path"] == "scripts/inspect_portal.py"


def test_fullstack_all_in_one_tgz_deploy_gateway_acl_and_cleanup(v2_env, monkeypatch):
    """验证单个 .tgz 全栈独立业务系统一键上线闭环：
    1) 自动剥离 package/service/* 后端源码（Verdaccio 前端包不含后端代码）；
    2) 自动调用 guardian /apps/deploy、签发平台服务令牌、探活 /healthz 并写入 managedService；
    3) /apps/<service_name>/* 动态网关自动验签、拦截实例写操作(403)、拦截未授权部门(403)、防伪造 X-DSH-User 头并转发；
    4) DELETE /api/admin/catalog/{item} 自动吊销服务注册并调用 guardian /apps/remove 回收容器。
    """
    import base64
    import io
    import tarfile
    import httpx

    client: TestClient = v2_env["client"]
    adm_brw = {"x-test-user": "admin", "x-test-source": "browser"}
    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    alice_inst = {"x-test-user": "alice", "x-test-source": "instance"}
    ext_brw = {"x-test-user": "chengxiao", "x-test-source": "browser"}

    tgz_buf = io.BytesIO()
    with tarfile.open(fileobj=tgz_buf, mode="w:gz") as tf:
        pkg_b = json.dumps({
            "name": "dsh-web-equip-ledger",
            "version": "1.0.0",
            "dsh": {
                "kind": "plugin",
                "appKind": "business-app",
                "title": "设备借用",
                "backend": {"serviceName": "equip-ledger", "port": 8000},
            },
        }).encode("utf-8")
        for arc, raw in [
            ("package/package.json", pkg_b),
            ("package/lib/client.js", b"window.__ModuleLoader__ = 1;"),
            ("package/service/app.py", b"from fastapi import FastAPI\napp = FastAPI()\n"),
        ]:
            ti = tarfile.TarInfo(arc)
            ti.size = len(raw)
            tf.addfile(ti, io.BytesIO(raw))

    guardian_calls: list[tuple[str, dict]] = []
    verdaccio_payloads: list[dict] = []
    forwarded_reqs: list[dict] = []

    class FakeResp:
        def __init__(self, status_code: int, data=None, content: bytes | None = None):
            self.status_code = status_code
            self._data = data if data is not None else {}
            self.content = content if content is not None else json.dumps(self._data).encode("utf-8")
            self.text = self.content.decode("utf-8", errors="replace")
            self.headers = {"content-type": "application/json"}

        def json(self):
            return self._data

    class FakeAsyncClient:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None, **kw):
            if "/apps/deploy" in url or "/apps/remove" in url:
                guardian_calls.append((url, json or {}))
                return FakeResp(200, {"ok": True})
            return FakeResp(200, {"key": "sk-vkey-equip"})

        async def get(self, url, **kw):
            if url.endswith("/healthz"):
                return FakeResp(200, {"ok": True})
            return FakeResp(200, {})

        async def request(self, method, url, headers=None, content=b"", **kw):
            forwarded_reqs.append({"method": method, "url": url, "headers": dict(headers or {})})
            return FakeResp(200, {"echo_user": (headers or {}).get("X-DSH-User"), "method": method})

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(httpx, "get", lambda url, **kw: FakeResp(404))
    monkeypatch.setattr(httpx, "put", lambda url, json=None, **kw: (verdaccio_payloads.append(json or {}), FakeResp(201, {"ok": True}))[1])

    r_pub = client.post("/api/admin/catalog", content=tgz_buf.getvalue(), headers=adm_brw)
    assert r_pub.status_code == 200, r_pub.text
    pub_item = r_pub.json()["item"]
    assert pub_item["spec"]["managedService"] == "equip-ledger"
    svc_names = {s["name"] for s in client.get("/api/admin/services", headers=adm_brw).json()["services"]}
    assert "equip-ledger" in svc_names
    assert any("/apps/deploy" in u and b["service_name"] == "equip-ledger" for u, b in guardian_calls)

    # 验证推入 Verdaccio 的前端 tarball 已彻底剥离 package/service/app.py
    att_b64 = next(iter(verdaccio_payloads[-1]["_attachments"].values()))["data"]
    with tarfile.open(fileobj=io.BytesIO(base64.b64decode(att_b64)), mode="r:gz") as fe_tf:
        fe_names = fe_tf.getnames()
    assert "package/lib/client.js" in fe_names
    assert all(not n.startswith("package/service") for n in fe_names)

    # 默认 org_ids=[] 未授权时任何员工访问网关均返回 403；授权 alice 所在部门 d_xt 后仅 alice 可访问，外单位 chengxiao 仍 403
    assert client.get("/apps/equip-ledger/api/records").status_code == 401
    assert client.get("/apps/equip-ledger/api/records", headers=alice_brw).status_code == 403

    client.patch(
        "/api/admin/catalog/dsh-web-equip-ledger",
        headers=adm_brw,
        json={"visibility_mode": "assigned", "usernames": ["alice"]},
    )
    assert client.get("/apps/equip-ledger/api/records", headers=ext_brw).status_code == 403
    # 实例通道禁止写操作
    assert client.post("/apps/equip-ledger/api/records", headers=alice_inst, json={"x": 1}).status_code == 403

    # 伪造 X-DSH-User: admin 请求头必须被网关剥离并重写为真实登录用户 alice
    r_gw = client.post(
        "/apps/equip-ledger/api/records",
        headers={**alice_brw, "X-DSH-User": "admin"},
        json={"device_name": "红外测温仪"},
    )
    assert r_gw.status_code == 200
    assert r_gw.json()["echo_user"] == "alice"

    # 下架应用自动吊销服务注册并通知 guardian 清理容器
    r_del = client.delete("/api/admin/catalog/dsh-web-equip-ledger", headers=adm_brw)
    assert r_del.status_code == 200
    svc_names_after = {s["name"] for s in client.get("/api/admin/services", headers=adm_brw).json()["services"]}
    assert "equip-ledger" not in svc_names_after
    assert any("/apps/remove" in u and b["service_name"] == "equip-ledger" for u, b in guardian_calls)


def test_builtin_presets_hygiene_and_tgz_ops_hardening(v2_env, monkeypatch):
    """验证内置数字员工零底层路径泄漏、proxy_managed_app 未上架服务默认拒绝、一体包越界拦截与 /ops 前端防重契约。"""
    import io
    from pathlib import Path
    import sys
    import tarfile
    import httpx
    from app.catalog import BUILTIN_DIGITAL_EMPLOYEES, split_tgz_frontend_and_service

    # 1. 内置 1 位全能默认主助手与 1 位按需「扩展开发助手」严禁出现 /home/dsh 等底层容器路径或已退役能力引用
    assert len(BUILTIN_DIGITAL_EMPLOYEES) == 2
    valid_mcp_ids = {"platform", "browser", "mcp-pdf", "mcp-fetch"}
    valid_skill_ids = {
        "skill-platform-help",
        "skill-excel-processor",
        "skill-pdf-toolkit",
        "skill-sgcc-word",
        "skill-chart-report",
        "skill-multimodal-studio",
        "skill-dsh-intranet-spec",
    }
    for emp in BUILTIN_DIGITAL_EMPLOYEES:
        sp = emp["spec"]
        if not sp.get("nativePreset"):
            assert "platform" in (sp.get("mcps") or [])
        assert set(sp.get("mcps") or []) <= valid_mcp_ids
        assert set(sp.get("skills") or []) <= valid_skill_ids
        combined = "\n".join([
            emp.get("title", ""),
            emp.get("description", ""),
            sp.get("welcomePrompt", ""),
            sp.get("systemPrompt", ""),
            *sp.get("starterPrompts", []),
        ])
        assert "/home/dsh" not in combined, f"container path leaked in {emp['item']}"
        assert "System Prompt" not in combined
        assert "OnlyOffice" not in combined
        assert "凭据保险箱" not in combined
        assert "library_list_templates" not in combined

    # 2. split_tgz_frontend_and_service 拦截路径穿越、符号链接与非法端口
    bad_port_tgz = _make_tgz(
        {
            "name": "dsh-web-bad-port",
            "version": "1.0.0",
            "dsh": {"kind": "plugin", "appKind": "business-app", "backend": {"port": "not-a-port"}},
        },
        extra=[("package/service/app.py", b"x=1\n")],
    )
    with pytest.raises(ValueError, match="端口"):
        split_tgz_frontend_and_service(bad_port_tgz, "dsh-web-bad-port", {"backend": {"port": "not-a-port"}})

    sym_buf = io.BytesIO()
    with tarfile.open(fileobj=sym_buf, mode="w:gz") as tf:
        si = tarfile.TarInfo("package/service/evil_link")
        si.type = tarfile.SYMTYPE
        si.linkname = "/etc/passwd"
        tf.addfile(si)
    with pytest.raises(ValueError, match="符号链接"):
        split_tgz_frontend_and_service(sym_buf.getvalue(), "dsh-web-sym", {})

    # 3. guardian._deploy_app 端口容错与非法路径 400 校验
    import types

    repo_root = Path(__file__).resolve().parents[2]
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "hub-tok")
    monkeypatch.setitem(sys.modules, "docker", types.SimpleNamespace(from_env=lambda: None))
    sys.path.insert(0, str(repo_root / "deploy/hub"))
    try:
        import guardian as guardian_mod

        dummy_handler = guardian_mod.Handler.__new__(guardian_mod.Handler)
        code_port, obj_port = dummy_handler._deploy_app({"service_name": "demo-svc", "port": "bad"})
        assert code_port == 400 and "port" in obj_port["error"]

        evil_tar_b64 = base64.b64encode(sym_buf.getvalue()).decode("ascii")
        code_sym, obj_sym = dummy_handler._deploy_app(
            {"service_name": "demo-svc", "port": 8000, "service_tar_b64": evil_tar_b64}
        )
        assert code_sym == 400 and "非法" in obj_sym["error"]
    finally:
        sys.path.pop(0)

    # 4. proxy_managed_app 对仅在 platform_services 登记但未在 catalog(category='app') 上架的服务执行默认拒绝（404）
    client: TestClient = v2_env["client"]
    adm_brw = {"x-test-user": "admin", "x-test-source": "browser"}
    alice_brw = {"x-test-user": "alice", "x-test-source": "browser"}
    r_svc = client.post(
        "/api/admin/services",
        headers=adm_brw,
        json={"name": "internal-only-svc", "url": "http://internal-only:8100"},
    )
    assert r_svc.status_code == 200
    assert client.get("/apps/internal-only-svc/api/ping", headers=alice_brw).status_code == 404

    # 5. /ops 前端四大模块收敛契约静态核验 + 一句话智能生成配置 reasoning_effort=minimal / 400 回退 / ReadTimeout 类名兜底单测
    ops_dir = repo_root / "deploy/platform/app/ops_ui"
    assert not (ops_dir / "panels/knowledge.js").exists()
    index_html = (ops_dir / "index.html").read_text(encoding="utf-8")
    core_js = (ops_dir / "core.js").read_text(encoding="utf-8")
    sec_js = (ops_dir / "panels/security.js").read_text(encoding="utf-8")
    users_js = (ops_dir / "panels/users.js").read_text(encoding="utf-8")
    cat_js = (ops_dir / "panels/catalog.js").read_text(encoding="utf-8")
    assert 'data-panel="knowledge"' not in index_html
    assert "知识与模板治理" not in index_html
    assert "knowledge.js" not in core_js
    assert "automation_trigger" in core_js
    assert "instance_keep_alive_update" in core_js
    assert "onlyoffice_" not in core_js
    assert "vault_" not in core_js
    assert "q-scrim--modal" in core_js
    assert "switchSeq" in core_js
    assert "networkError: true" in core_js
    assert "stillExists" in cat_js
    assert "api('/admin/egress-mode')" not in sec_js
    assert "method: 'PUT'" in sec_js
    assert "/idp/directory" not in users_js
    assert "data-toggle-keep-alive" in users_js
    assert "/keep-alive" in users_js
    assert "常驻保活" in users_js

    draft_payloads: list[dict] = []
    draft_mode = {"state": "reject_once"}

    class FakeDraftClient:
        def __init__(self, *a, **kw):
            self.timeout = kw.get("timeout")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None, **kw):
            draft_payloads.append(dict(json or {}))
            if draft_mode["state"] == "timeout":
                raise httpx.ReadTimeout("")
            if draft_mode["state"] == "reject_once" and "reasoning_effort" in (json or {}):
                return type("R", (), {"status_code": 400, "text": "Unsupported parameter: reasoning_effort", "json": lambda self: {}})()
            content_json = '{"title":"设备台账核查员","avatarChar":"核","roleTitle":"运维管理 · 台账核验","description":"核查每日设备借还台账","systemPrompt":"1. 核对借还记录；2. 严禁编造数据。","skills":["office-xlsx"],"playwright":false,"starterPrompts":["核对本周台账"]}'
            return type(
                "R",
                (),
                {
                    "status_code": 200,
                    "text": content_json,
                    "json": lambda self: {"choices": [{"message": {"content": content_json}}]},
                },
            )()

    monkeypatch.setattr(httpx, "AsyncClient", FakeDraftClient)
    r_draft = client.post("/api/workshop/ai-draft", headers=alice_brw, json={"idea": "每周核对设备借还台账"})
    assert r_draft.status_code == 200, r_draft.text
    assert draft_payloads[0].get("reasoning_effort") == "minimal"
    assert draft_payloads[0].get("max_tokens") == 2400
    assert "reasoning_effort" not in draft_payloads[1]
    assert r_draft.json()["draft"]["title"] == "设备台账核查员"

    draft_mode["state"] = "timeout"
    r_draft_to = client.post("/api/workshop/ai-draft", headers=alice_brw, json={"idea": "测试空异常消息超时"})
    assert r_draft_to.status_code == 502
    assert "ReadTimeout" in r_draft_to.json()["error"]


def test_ops_model_pool_clone_probe_and_three_tiers(tmp_path, monkeypatch):
    """验证模型路由池 3 档内置补齐、clone_from_id 密钥/自定义头继承、/models 剥离及 probe /v1 自愈回写。"""
    import importlib
    import httpx

    db_file = tmp_path / "model_pool_clone_probe.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "http://127.0.0.1:8000")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-tok-mp")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "mp-secret-key-for-unit-tests-32b!")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-litellm-master")
    # 配置极速与思考 2 档位，_tier_defs() 仅保留 2 个内置档（已退役单独 dsh-vl 档位）
    monkeypatch.setenv(
        "DSH_MODEL_TIERS",
        json.dumps(
            [
                {"id": "dsh-fast", "name": "极速对话", "contextWindow": 65536},
                {"id": "dsh-default", "name": "深度思考", "contextWindow": 131072},
            ]
        ),
    )

    import app.main as main_mod

    importlib.reload(main_mod)
    assert [t["id"] for t in main_mod._tier_defs()] == ["dsh-fast", "dsh-default", "dsh-memory"]
    assert main_mod._normalize_model_api_base("http://10.0.0.18:8000/v1/models") == "http://10.0.0.18:8000/v1"
    assert main_mod._normalize_model_api_base("http://10.0.0.18:8000/v1/chat/completions") == "http://10.0.0.18:8000/v1"

    main_mod._seed_internal_roles()
    rs = RoleStore(main_mod.engine)
    rs.ensure()
    rs.seed(["admin_mp"])
    monkeypatch.setattr(main_mod, "_is_admin", lambda u: u == "admin_mp")
    monkeypatch.setattr(main_mod, "_check_enabled", lambda u: None)

    def fake_litellm_req(method, url, headers=None, json=None, timeout=15):
        body = {"data": []} if url.endswith("/model/info") else {"status": "ok"}
        return type("R", (), {"status_code": 200, "text": "{}", "json": lambda self, b=body: b})()

    probe_hits: list[tuple[str, dict]] = []

    class FakeProbeAsyncClient:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None, **kw):
            probe_hits.append((url, dict(headers or {})))
            if url == "http://10.0.0.18:8000/chat/completions":
                return type("R", (), {"status_code": 404, "text": "not found", "json": lambda self: {"error": "404"}})()
            if url == "http://10.0.0.18:8000/v1/chat/completions":
                payload = {"choices": [{"message": {"content": "ok"}}]}
                return type("R", (), {"status_code": 200, "text": "{}", "json": lambda self, p=payload: p})()
            return type("R", (), {"status_code": 500, "text": "err", "json": lambda self: {"error": "err"}})()

    monkeypatch.setattr(httpx, "request", fake_litellm_req)
    monkeypatch.setattr(httpx, "AsyncClient", FakeProbeAsyncClient)

    admin_cookie = main_mod.signer.dumps({"u": "admin_mp"})
    tc = TestClient(main_mod.app, cookies={"dsh-platform-session": admin_cookie})

    # 1. 新建父节点（无 /v1 后缀，带 API Key 与自定义鉴权头）
    r_add_parent = tc.post(
        "/services/platform/api/admin/model-pool",
        json={
            "name": "主算力节点-A",
            "upstream": "qwen3-32b",
            "base_url": "http://10.0.0.18:8000",
            "api_key": "sk-parent-secret-9988",
            "headers": {"X-Gateway-Auth": "gw-secret-token-123"},
            "tiers": ["dsh-default"],
        },
    )
    assert r_add_parent.status_code == 200, r_add_parent.text
    parent_node = r_add_parent.json()["model"]

    # 2. 同地址加模型（clone_from_id + 空 api_key + 掩码 ****** 自定义头）：必须继承父节点真实凭据
    r_add_clone = tc.post(
        "/services/platform/api/admin/model-pool",
        json={
            "clone_from_id": parent_node["id"],
            "name": "同地址模型-VL",
            "upstream": "qwen2.5-vl-72b",
            "base_url": "http://10.0.0.18:8000",
            "api_key": "",
            "headers": {"X-Gateway-Auth": "******"},
            "tiers": ["dsh-fast"],
        },
    )
    assert r_add_clone.status_code == 200, r_add_clone.text
    cloned_id = r_add_clone.json()["model"]["id"]
    raw_pool = main_mod._pool()
    cloned_raw = raw_pool[cloned_id]
    assert cloned_raw["api_key"] == "sk-parent-secret-9988"
    assert cloned_raw["headers"]["X-Gateway-Auth"] == "gw-secret-token-123"

    # 3. 对无 /v1 后缀的保存节点执行 [测速]：404 自动回退 /v1/chat/completions 成功后回写持久化 base_url
    r_probe = tc.post(f"/services/platform/api/admin/model-pool/{cloned_id}/probe", json={})
    assert r_probe.status_code == 200, r_probe.text
    pdata = r_probe.json()
    assert pdata["ok"] is True
    assert pdata["resolved_base_url"] == "http://10.0.0.18:8000/v1"
    assert probe_hits[-1][1].get("Authorization") == "Bearer sk-parent-secret-9988"
    assert probe_hits[-1][1].get("X-Gateway-Auth") == "gw-secret-token-123"

    refreshed_pool = main_mod._pool()
    cloned_after = refreshed_pool[cloned_id]
    assert cloned_after["endpoint_url"] == "http://10.0.0.18:8000/v1"


def test_ops_manual_user_idp_modes_and_zero_password_retention(tmp_path, monkeypatch):
    """验证 mock-isc 预置 zhengyuanbing 与 EXTENDS 单位部门透传、idp_info 三态识别及一步建号设密零口令落库。"""
    import importlib
    import importlib.util
    from pathlib import Path
    import httpx
    from app.foundation import parse_raw_json_col
    from app.isc_soap import parse_soap_request

    assert parse_raw_json_col({"COMPANY_NAME": "重庆公司", "DEPT_NAME": "数字化部"}) == {
        "COMPANY_NAME": "重庆公司",
        "DEPT_NAME": "数字化部",
    }
    assert parse_raw_json_col('{"COMPANY_NAME":"重庆公司"}') == {"COMPANY_NAME": "重庆公司"}
    assert parse_raw_json_col(None) == {}

    repo_root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("mock_isc_zheng_unit", repo_root / "deploy/mock-isc/app.py")
    assert spec and spec.loader
    mock_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mock_mod)
    zyb = next((u for u in mock_mod.SEED["users"] if u["LOGIN_NAME"] == "zhengyuanbing"), None)
    assert zyb is not None
    assert zyb["REAL_NAME"] == "郑元兵"
    assert zyb["COMPANY_NAME"] == "重庆公司"
    assert zyb["DEPT_NAME"] == "数字化部"
    soap_xml = mock_mod._build_soap_envelope(
        "syncUser",
        [{k: v for k, v in zyb.items() if k != "password"} | {"UPDATE_DATE": "2026-12-07 10:00:00", "IS_DELETED": "0"}],
    )
    op_name, parsed_recs = parse_soap_request(soap_xml)
    assert op_name == "syncUser"
    assert parsed_recs[0]["COMPANY_NAME"] == "重庆公司"
    assert parsed_recs[0]["DEPT_NAME"] == "数字化部"

    db_file = tmp_path / "manual_user_idp_modes.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "http://127.0.0.1:8000")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-tok-idp")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "idp-secret-key-for-unit-tests-32b!")
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_ISC_BASE", "https://isc.cq.sgcc.com.cn/isc_sso")
    monkeypatch.delenv("DSH_MOCK_ISC_ADMIN_KEY", raising=False)
    monkeypatch.delenv("DSH_MOCK_ISC_URL", raising=False)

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
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS seen_users (username TEXT PRIMARY KEY,"
                " source TEXT, last_seen TEXT)"
            )
        )
    main_mod._seed_internal_roles()
    rs = RoleStore(main_mod.engine)
    rs.ensure()
    rs.seed(["admin_idp"])
    monkeypatch.setattr(main_mod, "_is_admin", lambda u: u == "admin_idp")
    monkeypatch.setattr(main_mod, "_check_enabled", lambda u: None)

    forwarded_posts: list[tuple[str, dict, dict]] = []

    def fake_sync_post(url, headers=None, data=None, json=None, timeout=6.0):
        forwarded_posts.append((url, dict(headers or {}), dict(data or json or {})))
        return type("R", (), {"status_code": 200, "text": '{"ok":true}', "json": lambda self: {"ok": True}})()

    def fake_sync_get(url, headers=None, timeout=6.0):
        return type("R", (), {"status_code": 200, "text": "[]", "json": lambda self: []})()

    monkeypatch.setattr(httpx, "post", fake_sync_post)
    monkeypatch.setattr(httpx, "get", fake_sync_get)

    admin_cookie = main_mod.signer.dumps({"u": "admin_idp"})
    tc = TestClient(main_mod.app, cookies={"dsh-platform-session": admin_cookie})

    # 1. 真实国网 ISC 模式识别
    r_perm_isc = tc.get("/services/platform/api/admin/users/permissions")
    assert r_perm_isc.status_code == 200
    assert r_perm_isc.json()["idp_info"]["mode"] == "isc"

    # 2. 切换为模拟 ISC 模式：验证一步建号设密 + 开通准入 + 单位/部门保留 + 平台数据库零口令落盘
    monkeypatch.setenv("DSH_MOCK_ISC_URL", "http://mock-isc.internal:9100")
    monkeypatch.setenv("DSH_MOCK_ISC_ADMIN_KEY", "mock-adm-key-77")
    r_perm_mock = tc.get("/services/platform/api/admin/users/permissions")
    assert r_perm_mock.status_code == 200
    assert r_perm_mock.json()["idp_info"]["mode"] == "mock_isc"

    # 预置 o1 = 信息通信分公司，验证手动/Excel 的 COMPANY_NAME + DEPT_NAME 优先覆盖 BIZORG_ID='o1'
    IscSyncStore(main_mod.engine).apply(
        "syncBizOrganization",
        [
            {
                "BIZORG_ID": "o1",
                "BIZORG_NAME": "信息通信分公司",
                "SHORT_NAME": "信通公司",
                "BIZORG_CATLOG": "1",
                "UPDATE_DATE": "2026-12-07 09:00:00",
                "IS_DELETED": "0",
            }
        ],
    )
    main_mod.catalog_store.upsert_item(
        "admin_idp",
        item="dsh-test-restricted-app",
        category="app",
        kind="plugin",
        title="受限测试应用",
        visibility_mode="assigned",
    )

    secret_pwd = "MyTestPwd#2026!"
    r_manual = tc.post(
        "/services/platform/api/admin/idp/manual-user",
        json={
            "login_name": "zhengyuanbing",
            "real_name": "郑元兵",
            "bizorg_id": "o1",
            "company_name": "重庆公司",
            "dept_name": "数字化部",
            "position_name": "主任",
            "password": secret_pwd,
            "allowed": True,
            "granted_items": ["dsh-test-restricted-app"],
        },
    )
    assert r_manual.status_code == 200, r_manual.text
    assert r_manual.json()["idp_mode"] == "mock_isc"
    assert r_manual.json()["password_synced"] is True

    mock_hit = next((x for x in forwarded_posts if x[0] == "http://mock-isc.internal:9100/admin/user/save"), None)
    assert mock_hit is not None
    assert mock_hit[1]["Authorization"] == "Bearer mock-adm-key-77"
    assert mock_hit[2]["login_name"] == "zhengyuanbing"
    assert mock_hit[2]["password"] == secret_pwd
    assert mock_hit[2]["company_name"] == "重庆公司"
    assert mock_hit[2]["dept_name"] == "数字化部"
    # 平台与模拟 ISC 共用同一 USER_ID，防止同一登录名在 isc_users 落两条记录
    assert mock_hit[2]["user_id"] == r_manual.json()["user_id"]
    # 核验平台用户列表中单位、部门、一步受限授权与准入状态完整生效，且不被 o1 覆盖
    r_after = tc.get("/services/platform/api/admin/users/permissions")
    u_row = next(u for u in r_after.json()["users"] if u["username"] == "zhengyuanbing")
    assert u_row["real_name"] == "郑元兵"
    assert u_row["unit_name"] == "重庆公司"
    assert u_row["dept_name"] == "数字化部"
    assert u_row["dept"] == "重庆公司/数字化部"
    assert u_row["position"] == "主任"
    assert u_row["allowed"] is True
    assert "dsh-test-restricted-app" in u_row["granted_items"]

    # 验证审计多词全维搜索（q 同时匹配成员单位/部门与事件内容）
    main_mod.audit_store.record("zhengyuanbing", "login", "hub", {"ip": "10.0.0.1"})
    r_aud_q = tc.get("/services/platform/api/admin/audit?q=重庆 数字化部 login")
    assert r_aud_q.status_code == 200
    assert any(ev["actor"] == "zhengyuanbing" and ev["action"] == "login" for ev in r_aud_q.json()["events"])

    # 红线断言：platform-db 的 isc_users 与 action_log 绝不出现任何明文或密文口令
    with main_mod.engine.connect() as conn:
        db_dump = "\n".join(
            str(dict(r._mapping))
            for tbl in ("isc_users", "action_log")
            for r in conn.execute(text(f"SELECT * FROM {tbl}"))
        )
    assert secret_pwd not in db_dump
    assert '"password":' not in db_dump.lower()

    # 3. 本地认证模式识别
    monkeypatch.setenv("DSH_IDP", "local")
    r_perm_local = tc.get("/services/platform/api/admin/users/permissions")
    assert r_perm_local.status_code == 200
    assert r_perm_local.json()["idp_info"]["mode"] == "local"








