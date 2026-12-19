"""十大安全合规边界与 /ops 全局可观测性专项单测套件。"""

from __future__ import annotations

import base64
import importlib
import importlib.util
import io
import json
from pathlib import Path
import stat
import sys
import tarfile
import types
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text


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
def sec_platform(tmp_path, monkeypatch):
    db_file = tmp_path / "sec_compliance.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("DSH_DEFAULT_ACCESS_MODE", "all")
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_ISC_BASE", "http://mock-isc:9100")
    monkeypatch.setenv("DSH_ISC_PUBLIC_BASE", "http://127.0.0.1:9100")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "hub-admin-tok")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://dsh.500234.cn")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-super-secret-token-999")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "platform-signing-secret-32bytes!!")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-litellm-master-secret-888")
    monkeypatch.setenv("DSH_GUARDIAN_URL", "http://hub:8091")
    monkeypatch.setenv("MARKET_BOT_PASSWORD", "test-market-bot-secret")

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

    from app.foundation import IscSyncStore, RoleStore

    isc = IscSyncStore(main_mod.engine)
    isc.apply(
        "syncBizOrganization",
        [
            {"BIZORG_ID": "o0", "BIZORG_NAME": "省电力有限公司", "BIZORG_CATLOG": "1", "PARENT_BIZORG_ID": ""},
            {"BIZORG_ID": "o1", "BIZORG_NAME": "信息通信分公司", "BIZORG_CATLOG": "1", "PARENT_BIZORG_ID": "o0"},
            {"BIZORG_ID": "o4", "BIZORG_NAME": "安全监察部", "BIZORG_CATLOG": "2", "PARENT_BIZORG_ID": "o1"},
            {"BIZORG_ID": "o9", "BIZORG_NAME": "平台研发组", "BIZORG_CATLOG": "2", "PARENT_BIZORG_ID": "o1"},
            {"BIZORG_ID": "o20", "BIZORG_NAME": "星河供电公司", "BIZORG_CATLOG": "1", "PARENT_BIZORG_ID": "o0"},
            {"BIZORG_ID": "o21", "BIZORG_NAME": "综合管理部", "BIZORG_CATLOG": "2", "PARENT_BIZORG_ID": "o20"},
        ],
    )
    isc.apply(
        "syncUser",
        [
            {
                "USER_ID": "u_djl",
                "LOGIN_NAME": "dengjunlin",
                "REAL_NAME": "邓俊林",
                "USER_STATUS": "1",
                "BIZORG_ID": "o9",
                "MOBILE": "13800138001",
                "EMAIL": "djl@test.local",
                "EMPLOY_NO": "E001",
            },
            {
                "USER_ID": "u_wr",
                "LOGIN_NAME": "wangrui",
                "REAL_NAME": "王睿",
                "USER_STATUS": "1",
                "BIZORG_ID": "o4",
                "MOBILE": "13800138002",
                "EMAIL": "wr@test.local",
                "EMPLOY_NO": "E002",
            },
            {
                "USER_ID": "u_cx",
                "LOGIN_NAME": "chengxiao",
                "REAL_NAME": "程潇",
                "USER_STATUS": "1",
                "BIZORG_ID": "o21",
                "MOBILE": "13800138003",
                "EMAIL": "cx@test.local",
                "EMPLOY_NO": "E003",
            },
        ],
    )
    main_mod._seed_internal_roles()
    RoleStore(main_mod.engine).grant("dengjunlin", "platform-admin")

    token_map = {
        "tok-inst-wangrui": "wangrui",
        "tok-inst-dengjunlin": "dengjunlin",
        "tok-inst-chengxiao": "chengxiao",
    }
    monkeypatch.setattr(main_mod, "_user_for_token", lambda tok: token_map.get(tok))
    monkeypatch.setattr(main_mod, "_hub_get", lambda path: types.SimpleNamespace(status_code=200, json=lambda: []))

    return {
        "main": main_mod,
        "client": TestClient(main_mod.app, raise_server_exceptions=True),
        "cookies": {
            "dengjunlin": main_mod.signer.dumps({"u": "dengjunlin"}),
            "wangrui": main_mod.signer.dumps({"u": "wangrui"}),
            "chengxiao": main_mod.signer.dumps({"u": "chengxiao"}),
        },
    }


def _brw_cookie(cookie_val: str) -> dict[str, str]:
    return {"Cookie": f"dsh-platform-session={cookie_val}"}


def test_1_unauthenticated_and_2_employee_privilege_escalation(sec_platform):
    """边界 1 & 2：未认证请求 100% 返回 401/302；普通员工访问任意 /api/admin/* 100% 返回 403。"""
    tc: TestClient = sec_platform["client"]
    wr_h = _brw_cookie(sec_platform["cookies"]["wangrui"])
    cx_h = _brw_cookie(sec_platform["cookies"]["chengxiao"])

    # 1. 未认证拦截
    assert tc.get("/services/platform/ops", follow_redirects=False).status_code in (302, 307, 401)
    for method, path in [
        ("GET", "/services/platform/api/whoami"),
        ("GET", "/services/platform/api/foundation/me"),
        ("GET", "/services/platform/api/catalog"),
        ("GET", "/services/platform/api/workshop/items"),
        ("GET", "/services/platform/api/library/personal/search?q=test"),
        ("POST", "/services/platform/api/library/personal/sync"),
        ("GET", "/services/platform/api/admin/overview"),
        ("GET", "/services/platform/api/admin/users"),
        ("GET", "/services/platform/api/admin/instances/keep-alive"),
        ("POST", "/services/platform/api/automation/trigger"),
        ("GET", "/services/platform/api/admin/catalog"),
        ("GET", "/services/platform/api/admin/audit"),
        ("GET", "/services/platform/api/admin/audit/frames/1.png"),
        ("GET", "/services/platform/api/admin/apps/demo/logs"),
        ("GET", "/services/platform/apps/equip-ledger/api/items"),
    ]:
        r = tc.request(method, path, follow_redirects=False)
        assert r.status_code in (401, 302, 307), f"unauth {method} {path} got {r.status_code}"

    # 2. 普通员工（wangrui / chengxiao）越权拦截：全部管理端接口（含帧回放、容器日志、账号启停、配额、模型、联网、一体包）必须 403
    admin_calls = [
        ("GET", "/services/platform/ops", None),
        ("GET", "/services/platform/api/admin/overview", None),
        ("GET", "/services/platform/api/admin/users", None),
        ("GET", "/services/platform/api/admin/access-policy", None),
        ("PUT", "/services/platform/api/admin/access-policy", {"mode": "all"}),
        ("POST", "/services/platform/api/admin/users/chengxiao/status", {"enabled": False}),
        ("GET", "/services/platform/api/admin/instances/keep-alive", None),
        ("PUT", "/services/platform/api/admin/instances/wangrui/keep-alive", {"keep_alive": True}),
        ("GET", "/services/platform/api/internal/keep-alive", None),
        ("POST", "/services/platform/api/admin/runtime-quotas", {"username": "wangrui", "mem_limit": "8G", "cpu_limit": 4.0}),
        ("POST", "/services/platform/api/admin/catalog", None),
        ("POST", "/services/platform/api/admin/catalog/visual", {"category": "preset", "title": "x"}),
        ("DELETE", "/services/platform/api/admin/catalog/preset-doc-writer", None),
        ("GET", "/services/platform/api/admin/apps/equip-ledger/logs", None),
        ("GET", "/services/platform/api/admin/workshop-items", None),
        ("POST", "/services/platform/api/admin/workshop-items/1/ban", {"reason": "x"}),
        ("GET", "/services/platform/api/admin/publish-requests", None),
        ("GET", "/services/platform/api/admin/model-tiers", None),
        ("POST", "/services/platform/api/admin/model-tiers", {"mapping": {"dsh-default": "x"}}),
        ("POST", "/services/platform/api/admin/model-pool", {"pool_name": "p", "upstream_model": "m", "api_base": "http://x"}),
        ("POST", "/services/platform/api/admin/model-pool/discover", {"base_url": "http://10.185.66.98:11434/v1"}),
        ("POST", "/services/platform/api/admin/model-swap", {}),
        ("PUT", "/services/platform/api/admin/egress-mode", {"mode": "open"}),
        ("POST", "/services/platform/api/admin/egress-whitelist", {"target": "evil.com", "rule_type": "allow"}),
        ("GET", "/services/platform/api/admin/audit", None),
        ("GET", "/services/platform/api/admin/audit/frames/99999.png", None),
        ("GET", "/services/platform/api/admin/services", None),
    ]
    for actor_h in (wr_h, cx_h):
        for method, path, payload in admin_calls:
            resp = tc.request(method, path, headers=actor_h, json=payload, follow_redirects=False)
            assert resp.status_code == 403, f"employee {method} {path} expected 403, got {resp.status_code}"

    # 普通员工查询通信录时自动脱敏手机号/邮箱/工号（字段直接剥离不返回），防全员隐私爬取
    dir_wr = tc.get("/services/platform/api/idp/directory", headers=wr_h).json()
    djl_row = next(u for u in dir_wr["users"] if u["username"] == "dengjunlin")
    assert "mobile" not in djl_row and "email" not in djl_row and "employ_no" not in djl_row


def test_3_cross_org_isolation_4_header_spoofing_5_instance_write_block(sec_platform, monkeypatch):
    """边界 3/4/5：跨单位硬隔离、伪造 X-DSH-* 头剥离重写、容器实例令牌写操作全面阻断(403)。"""
    tc: TestClient = sec_platform["client"]
    adm_h = _brw_cookie(sec_platform["cookies"]["dengjunlin"])
    wr_h = _brw_cookie(sec_platform["cookies"]["wangrui"])
    cx_h = _brw_cookie(sec_platform["cookies"]["chengxiao"])
    wr_inst_h = {"Authorization": "token tok-inst-wangrui"}
    adm_inst_h = {"Authorization": "token tok-inst-dengjunlin"}

    forwarded: list[dict] = []

    class FakeResp:
        def __init__(self, status_code: int, data=None):
            self.status_code = status_code
            self._d = data if data is not None else {}
            self.content = json.dumps(self._d).encode("utf-8")
            self.text = self.content.decode("utf-8")
            self.headers = {"content-type": "application/json"}

        def json(self):
            return self._d

    class FakeAsyncClient:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, **kw):
            return FakeResp(200, {"ok": True, "key": "sk-vkey"})

        async def get(self, url, **kw):
            if url.endswith("/apps/status"):
                return FakeResp(200, {"apps": {"xt-ledger": {"running": True, "status": "running", "mem_limit_mb": 512}}})
            if "/apps/logs" in url:
                return FakeResp(
                    200,
                    {
                        "ok": True,
                        "running": True,
                        "status": "running",
                        "logs": "INFO started with token svc-super-secret-token-999 and Bearer sk-abc123456789\n",
                    },
                )
            return FakeResp(200, {"ok": True})

        async def request(self, method, url, headers=None, content=b"", **kw):
            h = dict(headers or {})
            forwarded.append({"method": method, "url": url, "headers": h})
            return FakeResp(
                200,
                {
                    "user": h.get("X-DSH-User"),
                    "is_admin": h.get("X-DSH-Is-Admin"),
                    "source": h.get("X-DSH-Source"),
                    "fwd_user": h.get("x-forwarded-user") or h.get("X-Forwarded-User"),
                },
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(
        httpx,
        "get",
        lambda url, **kw: (
            FakeResp(200, {"apps": {"xt-ledger": {"running": True, "status": "running", "mem_limit_mb": 512}}})
            if url.endswith("/apps/status")
            else FakeResp(404)
        ),
    )
    monkeypatch.setattr(httpx, "put", lambda url, json=None, **kw: FakeResp(201, {"ok": True}))

    # 上架全栈应用 xt-ledger 并仅授权给信息通信分公司 (o1)
    tgz = _make_tgz(
        {
            "name": "dsh-web-xt-ledger",
            "version": "1.0.0",
            "dsh": {
                "kind": "plugin",
                "appKind": "business-app",
                "title": "信通台账系统",
                "backend": {"serviceName": "xt-ledger", "port": 8000},
            },
        },
        extra=[("package/service/app.py", b"app = 1\n")],
    )
    assert tc.post("/services/platform/api/admin/catalog", content=tgz, headers=adm_h).status_code == 200
    assert (
        tc.patch(
            "/services/platform/api/admin/catalog/dsh-web-xt-ledger",
            headers=adm_h,
            json={"visibility_mode": "assigned", "usernames": ["wangrui"], "default_enabled": True},
        ).status_code
        == 200
    )
    # 新建信通专属数字员工按人授权给 wangrui
    r_vis = tc.post(
        "/services/platform/api/admin/catalog/visual",
        headers=adm_h,
        json={
            "category": "preset",
            "slug": "xt-only-emp",
            "title": "信通专属调度员",
            "systemPrompt": "仅服务信通分公司",
            "visibility_mode": "assigned",
            "usernames": ["wangrui"],
            "default_enabled": True,
        },
    )
    assert r_vis.status_code == 200
    xt_emp_item = r_vis.json()["item"]["item"]

    # 3. 跨组织硬隔离：星河供电公司 chengxiao 列表不可见、toggle 403、网关直调 403、信通团队空间文档 403
    cx_cat_items = {x["item"] for x in tc.get("/services/platform/api/catalog", headers=cx_h).json()["items"]}
    wr_cat_items = {x["item"] for x in tc.get("/services/platform/api/catalog", headers=wr_h).json()["items"]}
    assert xt_emp_item in wr_cat_items
    assert xt_emp_item not in cx_cat_items
    cx_inst_h = {"Authorization": "token tok-inst-chengxiao"}
    wr_mkt_pkgs = {p["item"] for p in tc.get("/services/platform/api/instance/market", headers=wr_inst_h).json()["items"]}
    cx_mkt_pkgs = {p["item"] for p in tc.get("/services/platform/api/instance/market", headers=cx_inst_h).json()["items"]}
    assert "dsh-web-xt-ledger" in wr_mkt_pkgs
    assert "dsh-web-xt-ledger" not in cx_mkt_pkgs
    assert (
        tc.post("/services/platform/api/catalog/toggle", headers=cx_h, json={"item": xt_emp_item, "enabled": True}).status_code
        == 403
    )
    assert tc.get("/services/platform/apps/xt-ledger/api/list", headers=cx_h).status_code == 403

    # 个人资料库跨人硬隔离：wangrui 同步的个人工作空间索引对 chengxiao 及平台管理员 dengjunlin 均不可见
    r_sync_wr = tc.post(
        "/services/platform/api/library/personal/sync",
        headers=wr_inst_h,
        json={
            "items": [
                {
                    "rel_path": "公文拟稿专员/安监内部隐患清单.md",
                    "title": "安监内部隐患清单.md",
                    "ext": ".md",
                    "size_bytes": 128,
                    "content_text": "# 内部隐患\n特种隔离关键词：WANGRUI_PRIVATE_DOC_889",
                }
            ],
            "prune_missing": False,
        },
    )
    assert r_sync_wr.status_code == 200 and r_sync_wr.json()["synced"] == 1
    wr_hits = tc.get("/services/platform/api/library/personal/search?q=WANGRUI_PRIVATE_DOC_889", headers=wr_h).json()["items"]
    assert len(wr_hits) == 1
    wr_doc_id = wr_hits[0]["doc_id"]
    assert tc.get("/services/platform/api/library/personal/search?q=WANGRUI_PRIVATE_DOC_889", headers=cx_h).json()["items"] == []
    assert tc.get("/services/platform/api/library/personal/search?q=WANGRUI_PRIVATE_DOC_889", headers=adm_h).json()["items"] == []

    # MCP 读取同样严格按本人隔离，chengxiao 或管理员 dengjunlin 均不可跨人读取 wangrui 的 doc_id 章节
    for other_inst_h in (cx_inst_h, adm_inst_h):
        mcp_read = tc.post(
            "/services/platform/mcp",
            headers=other_inst_h,
            json={
                "jsonrpc": "2.0",
                "id": 91,
                "method": "tools/call",
                "params": {"name": "library_read_section", "arguments": {"doc_id": wr_doc_id, "section_id": "sec_1"}},
            },
        )
        assert mcp_read.status_code == 200
        assert mcp_read.json()["result"]["isError"] is True

    # 4. 伪造身份头防篡改：wangrui 伪造 X-DSH-User=dengjunlin、X-DSH-Is-Admin=1、X-Forwarded-User=dengjunlin 均被剥离覆盖
    spoof_h = {
        **wr_h,
        "X-DSH-User": "dengjunlin",
        "X-DSH-Is-Admin": "1",
        "X-DSH-Source": "service",
        "X-Forwarded-User": "dengjunlin",
    }
    assert tc.get("/services/platform/api/admin/overview", headers=spoof_h).status_code == 403
    r_gw = tc.get("/services/platform/apps/xt-ledger/api/whoami", headers=spoof_h)
    assert r_gw.status_code == 200
    assert r_gw.json() == {"user": "wangrui", "is_admin": "0", "source": "browser", "fwd_user": None}

    # 管理员在工作台侧与普通员工遵循同等能力授权边界：未授权前访问 assigned 应用应被 403 拦截；授权后实例令牌仍降权为 X-DSH-Is-Admin=0
    assert (
        tc.get(
            "/services/platform/apps/xt-ledger/api/whoami",
            headers={**adm_inst_h, "X-DSH-Is-Admin": "1", "X-DSH-Source": "browser"},
        ).status_code
        == 403
    )
    r_grant_adm = tc.patch(
        "/services/platform/api/admin/catalog/dsh-web-xt-ledger",
        headers=adm_h,
        json={"visibility_mode": "assigned", "usernames": ["wangrui", "dengjunlin"]},
    )
    assert r_grant_adm.status_code == 200, r_grant_adm.text
    r_adm_inst_gw = tc.get(
        "/services/platform/apps/xt-ledger/api/whoami",
        headers={**adm_inst_h, "X-DSH-Is-Admin": "1", "X-DSH-Source": "browser"},
    )
    assert r_adm_inst_gw.status_code == 200
    assert r_adm_inst_gw.json()["user"] == "dengjunlin"
    assert r_adm_inst_gw.json()["is_admin"] == "0"
    assert r_adm_inst_gw.json()["source"] == "instance"

    # 5. 容器实例令牌（source="instance"）写操作全面阻断（返回 403）
    for inst_headers in (wr_inst_h, adm_inst_h):
        for method, path, body in [
            ("GET", "/services/platform/api/foundation/me", None),
            ("GET", "/services/platform/api/admin/overview", None),
            ("POST", "/services/platform/api/catalog/toggle", {"item": "preset-doc-writer", "enabled": False}),
            ("POST", "/services/platform/api/workshop/skills", {"title": "x", "skill_md": "# x"}),
            ("POST", "/services/platform/api/workshop/mcps", {"title": "x", "url": "http://10.0.0.1/mcp"}),
            ("POST", "/services/platform/api/workshop/presets", {"title": "x", "systemPrompt": "x"}),
            ("DELETE", "/services/platform/api/workshop/items/1", None),
            ("POST", "/services/platform/api/workshop/publish-requests", {"workshop_item_id": 1}),
            ("PUT", "/services/platform/api/admin/instances/wangrui/keep-alive", {"keep_alive": True}),
            ("POST", "/services/platform/apps/xt-ledger/api/write", {"a": 1}),
            ("PUT", "/services/platform/apps/xt-ledger/api/write", {"a": 1}),
            ("PATCH", "/services/platform/apps/xt-ledger/api/write", {"a": 1}),
            ("DELETE", "/services/platform/apps/xt-ledger/api/write", None),
        ]:
            r_blk = tc.request(method, path, headers=inst_headers, json=body)
            assert r_blk.status_code == 403, f"instance {method} {path} expected 403, got {r_blk.status_code}"

    # 10. 验证 /ops 全栈应用运行状态附着与容器日志查询（且自动脱敏日志中的服务令牌与 sk- 密钥）
    adm_cat = tc.get("/services/platform/api/admin/catalog", headers=adm_h).json()["items"]
    xt_row = next(r for r in adm_cat if r["item"] == "dsh-web-xt-ledger")
    assert xt_row["managed_runtime"]["running"] is True

    r_logs = tc.get("/services/platform/api/admin/apps/xt-ledger/logs?tail=80", headers=adm_h)
    assert r_logs.status_code == 200
    log_data = r_logs.json()
    assert log_data["running"] is True and log_data["health_ok"] is True
    assert "svc-super-secret-token-999" not in log_data["logs"]
    assert "sk-abc123456789" not in log_data["logs"]


def test_6_archive_escape_guardian_container_limits_and_service_registry_isolation(sec_platform, monkeypatch):
    """边界 6：.zip/.tgz 路径穿越、Windows 反斜杠、符号链接、保留服务名、压缩炸弹与全栈容器非特权内存隔离核验。"""
    from app.catalog import (
        extract_tgz_manifest,
        parse_uploaded_skill_archive,
        split_tgz_frontend_and_service,
    )

    tc: TestClient = sec_platform["client"]
    wr_h = _brw_cookie(sec_platform["cookies"]["wangrui"])

    # 6.1 .zip 反斜杠路径穿越拦截
    z_bs = io.BytesIO()
    with zipfile.ZipFile(z_bs, "w") as zf:
        zf.writestr("SKILL.md", "# ok")
        zf.writestr("scripts\\..\\..\\etc\\passwd", "root:x:0:0")
    with pytest.raises(ValueError, match="越界|非法"):
        parse_uploaded_skill_archive(z_bs.getvalue(), "evil.zip")

    # 6.2 .zip UNIX 符号链接拦截
    z_sym = io.BytesIO()
    with zipfile.ZipFile(z_sym, "w") as zf:
        zf.writestr("SKILL.md", "# ok")
        zi = zipfile.ZipInfo("scripts/link.py")
        zi.create_system = 3
        zi.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(zi, "/etc/shadow")
    with pytest.raises(ValueError, match="符号链接"):
        parse_uploaded_skill_archive(z_sym.getvalue(), "sym.zip")

    # 6.3 在线内联脚本文件反斜杠路径穿越拦截
    r_bad_inline = tc.post(
        "/services/platform/api/workshop/skills",
        headers=wr_h,
        json={
            "title": "bad",
            "skill_md": "# test",
            "files": [{"path": "..\\outside.py", "content_b64": base64.b64encode(b"1").decode()}],
        },
    )
    assert r_bad_inline.status_code == 400

    # 6.4 .tgz 前端目录符号链接逃逸与反斜杠穿越拦截
    t_sym = io.BytesIO()
    with tarfile.open(fileobj=t_sym, mode="w:gz") as tf:
        raw_m = json.dumps({"name": "dsh-web-sym-fe", "version": "1.0.0"}).encode()
        ti = tarfile.TarInfo("package/package.json")
        ti.size = len(raw_m)
        tf.addfile(ti, io.BytesIO(raw_m))
        si = tarfile.TarInfo("package/lib/evil_sym")
        si.type = tarfile.SYMTYPE
        si.linkname = "/etc/passwd"
        tf.addfile(si)
    with pytest.raises(ValueError, match="符号链接|特殊文件"):
        extract_tgz_manifest(t_sym.getvalue())

    # 6.5 保留核心服务名（platform / hub / verdaccio / egress-proxy / model-gateway）禁止覆盖
    for reserved in ("platform", "hub", "verdaccio", "egress-proxy", "model-gateway"):
        bad_tgz = _make_tgz(
            {
                "name": f"dsh-web-{reserved}",
                "version": "1.0.0",
                "dsh": {"kind": "plugin", "appKind": "business-app", "backend": {"serviceName": reserved, "port": 8000}},
            },
            extra=[("package/service/app.py", b"x = 1\n")],
        )
        with pytest.raises(ValueError, match="受保护|保留"):
            split_tgz_frontend_and_service(bad_tgz, f"dsh-web-{reserved}", {"backend": {"serviceName": reserved, "port": 8000}})

    # 6.6 guardian._deploy_app：过滤 LD_PRELOAD 等危险环境变量，强制 privileged=False / no-new-privileges / 512m 内存上限 / 无 docker.sock
    repo_root = Path(__file__).resolve().parents[2]
    run_calls: list[dict] = []

    class FakeContainer:
        name = "dsh-app-safe-ext"
        status = "running"
        labels = {"dsh.managed_app": "safe-ext", "dsh.version": "1.0.0"}
        attrs = {"State": {"Status": "running", "Running": True, "StartedAt": "2026-11-27T10:00:00Z"}, "RestartCount": 0, "HostConfig": {"Memory": 536870912}}
        image = types.SimpleNamespace(tags=["python:3.12-slim"])

        def logs(self, tail=120):
            return b"Uvicorn running on 0.0.0.0:8000\n"

    class FakeContainers:
        def get(self, name):
            if run_calls:
                return FakeContainer()
            raise KeyError(name)

        def list(self, all=True, **kw):
            return [FakeContainer()] if run_calls else []

        def run(self, image, **kwargs):
            run_calls.append({"image": image, **kwargs})
            return FakeContainer()

    fake_docker_cli = types.SimpleNamespace(
        containers=FakeContainers(),
        images=types.SimpleNamespace(build=lambda **kw: (types.SimpleNamespace(id="sha256:test"), [])),
        networks=types.SimpleNamespace(list=lambda **kw: [types.SimpleNamespace(name="dsh-web_default")]),
    )
    monkeypatch.setitem(sys.modules, "docker", types.SimpleNamespace(from_env=lambda: fake_docker_cli))
    sys.path.insert(0, str(repo_root / "deploy/hub"))
    try:
        import guardian as guardian_mod

        importlib.reload(guardian_mod)
        svc_tar_buf = io.BytesIO()
        with tarfile.open(fileobj=svc_tar_buf, mode="w:gz") as tf:
            b = b"from fastapi import FastAPI\napp = FastAPI()\n"
            ti = tarfile.TarInfo("app.py")
            ti.size = len(b)
            tf.addfile(ti, io.BytesIO(b))

        h = guardian_mod.Handler.__new__(guardian_mod.Handler)
        code, res = h._deploy_app(
            {
                "service_name": "safe-ext",
                "port": 8000,
                "service_tar_b64": base64.b64encode(svc_tar_buf.getvalue()).decode("ascii"),
                "env": {
                    "LD_PRELOAD": "/tmp/evil.so",
                    "PYTHONPATH": "/tmp/hijack",
                    "DOCKER_HOST": "unix:///var/run/docker.sock",
                    "BIZ_TIMEOUT_SEC": "15",
                },
            }
        )
        assert code == 200 and res["ok"] is True
        rc = run_calls[-1]
        assert rc["privileged"] is False
        assert "no-new-privileges:true" in rc["security_opt"]
        assert rc["mem_limit"] == "512m"
        assert rc["pids_limit"] == 256
        assert all("docker.sock" not in k for k in rc["volumes"])
        assert "LD_PRELOAD" not in rc["environment"]
        assert "PYTHONPATH" not in rc["environment"]
        assert "DOCKER_HOST" not in rc["environment"]
        assert rc["environment"]["BIZ_TIMEOUT_SEC"] == "15"

        st_obj = h._apps_status()
        assert st_obj["apps"]["safe-ext"]["running"] is True
    finally:
        sys.path.pop(0)

    # 6.7 jupyterhub_config.py 确保全栈托管容器 dsh-app-* 不下发进用户容器直连白名单（强制走平台网关鉴权）
    jhub_cfg_src = (repo_root / "deploy/hub/jupyterhub_config.py").read_text(encoding="utf-8")
    assert "://dsh-app-" in jhub_cfg_src


def test_7_zero_secret_echo_and_onlyoffice_ssrf_block(sec_platform, monkeypatch):
    """边界 7：远程 MCP 鉴权头、模型池 API Key、保险箱密码、服务令牌 100% 零明文回显，且阻断 OnlyOffice 回调 SSRF。"""
    from app.foundation import audit_detail, scrub_secrets

    tc: TestClient = sec_platform["client"]
    adm_h = _brw_cookie(sec_platform["cookies"]["dengjunlin"])
    wr_h = _brw_cookie(sec_platform["cookies"]["wangrui"])

    # 7.1 scrub_secrets 与 audit_detail 单向脱敏校验
    scrubbed = audit_detail(
        {
            "msg": "calling with Bearer EySecretJwt999 and sk-secretkey12345678 and svc-super-secret-token-999",
            "api_key": "raw-key-value",
            "litellm_env": "sk-litellm-master-secret-888",
        }
    )
    dumped = json.dumps(scrubbed)
    for secret in ("EySecretJwt999", "sk-secretkey12345678", "svc-super-secret-token-999", "raw-key-value", "sk-litellm-master-secret-888"):
        assert secret not in dumped
    assert "dsh-svc-1234567890abcdef" not in scrub_secrets("tok=dsh-svc-1234567890abcdef")

    # 7.2 POST /api/admin/model-pool 严禁回显 api_key 明文
    class DummyResp:
        status_code = 200
        text = "{}"

        def json(self):
            return {"data": []}

    monkeypatch.setattr(httpx, "request", lambda *a, **k: DummyResp())
    r_pool = tc.post(
        "/services/platform/api/admin/model-pool",
        headers=adm_h,
        json={
            "id": "sec-test-pool",
            "name": "安全测试模型",
            "upstream": "qwen-max",
            "base_url": "http://10.10.10.10:8000/v1",
            "api_key": "sk-top-secret-upstream-key-777",
        },
    )
    assert r_pool.status_code == 200
    assert "sk-top-secret-upstream-key-777" not in r_pool.text
    assert r_pool.json()["model"]["has_api_key"] is True

    # 7.2b POST /api/admin/model-pool/discover 阻断回环/元数据/内网控制面并严禁回显 api_key
    for bad_url in (
        "http://127.0.0.1:11434/v1",
        "http://localhost:8000/v1",
        "http://169.254.169.254/latest/meta-data",
        "http://platform:8000/v1",
        "http://user:pass@10.185.66.98:11434/v1",
    ):
        r_bad = tc.post(
            "/services/platform/api/admin/model-pool/discover",
            headers=adm_h,
            json={"base_url": bad_url, "api_key": "sk-never-echo-discover-key-999"},
        )
        assert r_bad.status_code == 400, f"expected 400 for {bad_url}, got {r_bad.status_code}: {r_bad.text}"
        assert "sk-never-echo-discover-key-999" not in r_bad.text

    # 7.3 工坊 MCP 提交上架申请、管理员封禁/解封均严禁回显明文 headers
    tc.post(
        "/services/platform/api/admin/egress-whitelist",
        headers=adm_h,
        json={"target": "10.88.99.11", "rule_type": "allow"},
    )
    r_mcp = tc.post(
        "/services/platform/api/workshop/mcps",
        headers=wr_h,
        json={
            "title": "财务内网连接器",
            "url": "http://10.88.99.11:8080/mcp",
            "headers": {"Authorization": "Bearer TopSecretMcpToken#2026"},
        },
    )
    assert r_mcp.status_code == 200
    ws_id = r_mcp.json()["item"]["id"]
    assert "TopSecretMcpToken#2026" not in r_mcp.text

    r_pub_req = tc.post(
        "/services/platform/api/workshop/publish-requests",
        headers=wr_h,
        json={"workshop_item_id": ws_id, "target_scope": "assigned"},
    )
    assert r_pub_req.status_code == 200
    assert "TopSecretMcpToken#2026" not in r_pub_req.text
    assert r_pub_req.json()["request"]["payload"]["headers"]["Authorization"] == "******"

    r_ban = tc.post(f"/services/platform/api/admin/workshop-items/{ws_id}/ban", headers=adm_h, json={"reason": "巡检测试"})
    assert r_ban.status_code == 200 and "TopSecretMcpToken#2026" not in r_ban.text
    assert r_ban.json()["item"]["spec"]["headers"]["Authorization"] == "******"

    r_unban = tc.post(f"/services/platform/api/admin/workshop-items/{ws_id}/unban", headers=adm_h)
    assert r_unban.status_code == 200 and "TopSecretMcpToken#2026" not in r_unban.text
    assert r_unban.json()["item"]["spec"]["headers"]["Authorization"] == "******"

    # 7.4 已退役的口令保险箱、OnlyOffice 与旧内置连接器路由必须 100% 返回 404（零兼容残留）
    for retired_method, retired_path in (
        ("GET", "/services/platform/api/me/vault/isc"),
        ("PUT", "/services/platform/api/me/vault/isc"),
        ("GET", "/services/platform/api/me/vault/systems"),
        ("POST", "/services/platform/api/instance/vault/autofill"),
        ("GET", "/services/platform/api/onlyoffice/raw/doc-1"),
        ("POST", "/services/platform/api/onlyoffice/callback/doc-1"),
        ("POST", "/services/platform/mcp-toolkit"),
        ("POST", "/services/platform/mcp-enterprise-utils"),
    ):
        r_ret = tc.request(retired_method, retired_path, headers=wr_h, json={})
        assert r_ret.status_code == 404, f"retired {retired_method} {retired_path} must be 404, got {r_ret.status_code}"


def test_8_disabled_account_circuit_breaker_and_9_egress_blocked_audit(sec_platform, monkeypatch):
    """边界 8 & 9：管理员在 /ops 停用账号即时熔断会话/容器令牌/ISC OAuth 登录，以及联网拦截审计全链路核验。"""
    tc: TestClient = sec_platform["client"]
    adm_h = _brw_cookie(sec_platform["cookies"]["dengjunlin"])
    wr_h = _brw_cookie(sec_platform["cookies"]["wangrui"])
    wr_inst_h = {"Authorization": "token tok-inst-wangrui"}
    svc_h = {"Authorization": "token svc-super-secret-token-999"}

    hub_ops: list[tuple[str, str]] = []
    main_mod = sec_platform["main"]
    monkeypatch.setattr(main_mod, "_hub_user", lambda u: {"name": u, "servers": {"": {"ready": True}}})
    monkeypatch.setattr(
        main_mod,
        "_hub_delete",
        lambda path: (hub_ops.append(("DELETE", f"http://hub:8081/hub/api{path}")), types.SimpleNamespace(status_code=204, text=""))[1],
    )
    monkeypatch.setattr(
        main_mod,
        "_hub_post",
        lambda path, *a, **k: (hub_ops.append(("POST", f"http://hub:8081/hub/api{path}")), types.SimpleNamespace(status_code=201, text=""))[1],
    )

    # 禁止停用自己或平台管理员账号
    assert (
        tc.post("/services/platform/api/admin/users/dengjunlin/status", headers=adm_h, json={"enabled": False}).status_code
        == 400
    )

    # 8. 停用 wangrui：立即停止实例并重置 Hub 会话，已有 Cookie 与实例 Token 立即失效，OAuth 与 ISC user_groups 立即阻断
    r_dis = tc.post(
        "/services/platform/api/admin/users/wangrui/status",
        headers=adm_h,
        json={"enabled": False, "reason": "离岗审计演练"},
    )
    assert r_dis.status_code == 200
    assert r_dis.json()["enabled"] is False
    assert ("DELETE", "http://hub:8081/hub/api/users/wangrui/server") in hub_ops
    assert ("DELETE", "http://hub:8081/hub/api/users/wangrui") in hub_ops

    assert tc.get("/services/platform/api/whoami", headers=wr_h).status_code == 401
    assert tc.get("/services/platform/api/foundation/me", headers=wr_h).status_code == 401
    assert tc.get("/services/platform/api/catalog", headers=wr_inst_h).status_code == 401

    ug = tc.get("/services/platform/api/idp/user_groups/wangrui", headers=svc_h).json()
    assert ug["enabled"] is False and ug["groups"] == []

    # 核验 isc_auth.py 对 enabled=False 的阻断契约与默认 Fail-Closed
    isc_auth_src = (Path(__file__).resolve().parents[2] / "deploy/hub/isc_auth.py").read_text(encoding="utf-8")
    assert 'payload.get("enabled", False)' in isc_auth_src
    assert "403" in isc_auth_src

    # 恢复启用 wangrui：会话立即恢复可用
    r_en = tc.post(
        "/services/platform/api/admin/users/wangrui/status",
        headers=adm_h,
        json={"enabled": True},
    )
    assert r_en.status_code == 200 and r_en.json()["enabled"] is True
    assert tc.get("/services/platform/api/whoami", headers=wr_h).status_code == 200
    assert tc.get("/services/platform/api/foundation/me", headers=wr_h).status_code == 200
    assert tc.get("/services/platform/api/idp/user_groups/wangrui", headers=svc_h).json()["enabled"] is True

    # 9. 受控联网拦截审计（egress_blocked）：服务通道与实例通道均可上报，且管理员可在 /api/admin/audit?action=egress_blocked 精准检索
    r_aud_svc = tc.post(
        "/services/platform/api/audit",
        headers=svc_h,
        json={
            "actor": "wangrui",
            "action": "egress_blocked",
            "target": "https://untrusted-site.example:443",
            "detail": {"host": "untrusted-site.example", "port": 443, "mode": "whitelist", "reason": "not in egress whitelist"},
        },
    )
    assert r_aud_svc.status_code == 200
    r_aud_inst = tc.post(
        "/services/platform/api/audit",
        headers=wr_inst_h,
        json={
            "action": "egress_blocked",
            "target": "https://blocked-nav.example/login",
            "detail": {"url": "https://blocked-nav.example/login", "source": "browser-gate"},
        },
    )
    assert r_aud_inst.status_code == 200

    evs = tc.get("/services/platform/api/admin/audit?action=egress_blocked&limit=10", headers=adm_h).json()["events"]
    targets = {e["target"] for e in evs}
    assert "https://untrusted-site.example:443" in targets
    assert "https://blocked-nav.example/login" in targets

    # 9b. 管理员在联网访问控制页执行「测试连通性」被白名单拦截时，仅返回拦截提示供前端内联预填加白，绝不污染员工 egress_blocked 安全审计表
    assert tc.put("/services/platform/api/admin/egress-mode", headers=adm_h, json={"mode": "whitelist"}).status_code == 200
    r_test_blk = tc.post(
        "/services/platform/api/admin/egress-test",
        headers=adm_h,
        json={"url": "https://blocked-test-portal.example/news"},
    )
    assert r_test_blk.status_code == 200
    assert r_test_blk.json()["allowed"] is False
    assert r_test_blk.json()["host"] == "blocked-test-portal.example"
    evs_after = tc.get("/services/platform/api/admin/audit?action=egress_blocked&limit=20", headers=adm_h).json()["events"]
    assert not any(e["target"] == "blocked-test-portal.example" for e in evs_after)


def test_10_platform_access_policy_dual_gate_mcp_demo_and_shanghai_time(sec_platform, monkeypatch):
    """验证平台使用准入控制（本地模式默认 all 不误锁、管理员显式 scoped 用户列表、管理员永不锁死、双层 403 拦截、缩窄范围停在线实例）、
    /mcp-demo Bearer 鉴权与演示工具调用，以及容器 StartedAt 北京时间转换与 /ops 前端修复。"""
    from sqlalchemy import create_engine

    from app.catalog import _fmt_shanghai_time
    from app.foundation import IscSyncStore, PlatformAccessStore

    tc: TestClient = sec_platform["client"]
    main_mod = sec_platform["main"]
    adm_h = _brw_cookie(sec_platform["cookies"]["dengjunlin"])
    wr_h = _brw_cookie(sec_platform["cookies"]["wangrui"])
    cx_h = _brw_cookie(sec_platform["cookies"]["chengxiao"])
    cx_inst_h = {"Authorization": "token tok-inst-chengxiao"}
    svc_h = {"Authorization": "token svc-super-secret-token-999"}

    # 1. 空单测库无 o1 时默认返回 mode="all"（不误锁既有单测）
    monkeypatch.delenv("DSH_DEFAULT_ACCESS_MODE", raising=False)
    empty_eng = create_engine("sqlite://")
    empty_store = PlatformAccessStore(empty_eng)
    assert empty_store.get_policy()["mode"] == "all"
    assert empty_store.is_platform_access_allowed("anyone") is True

    # 1b. 本地模式（DSH_IDP 非 isc）即使库里已有 mock-isc 推送的 o1 也不得自动切 scoped 误锁本地新建用户
    with main_mod.engine.begin() as conn:
        conn.execute(text("DELETE FROM platform_config WHERE key = 'platform_access_policy'"))
    monkeypatch.setenv("DSH_IDP", "")
    local_store = PlatformAccessStore(main_mod.engine)
    assert local_store.get_policy()["mode"] == "all"
    assert local_store.is_platform_access_allowed("p1_local_user") is True
    monkeypatch.setenv("DSH_IDP", "isc")

    # 2. 以用户为中心极简准入：零虚构 org_ids 派生，管理员显式配置 scoped 用户准入列表（wangrui + waibuce）
    IscSyncStore(main_mod.engine).apply(
        "syncUser",
        [
            {
                "USER_ID": "u_wbc",
                "LOGIN_NAME": "waibuce",
                "REAL_NAME": "张外",
                "USER_STATUS": "1",
                "BIZORG_ID": "o21",
            }
        ],
    )
    wbc_h = _brw_cookie(main_mod.signer.dumps({"u": "waibuce"}))
    r_init_pol = tc.put(
        "/services/platform/api/admin/access-policy",
        headers=adm_h,
        json={"mode": "scoped", "usernames": ["wangrui", "waibuce"], "default_new_user_policy": "deny_until_granted"},
    )
    assert r_init_pol.status_code == 200

    r_pol = tc.get("/services/platform/api/admin/access-policy", headers=adm_h)
    assert r_pol.status_code == 200
    pol = r_pol.json()["policy"]
    assert pol["mode"] == "scoped"
    assert set(pol["usernames"]) == {"wangrui", "waibuce"}
    # 4 人中：dengjunlin(管理员)、wangrui(已赋准入)、waibuce(已赋准入) 共 3 人获准，星河公司 chengxiao 未获准
    assert r_pol.json()["stats"] == {"authorized_count": 3, "total_count": 4}

    # 3. 验证 /api/idp/user_groups/{u} 与平台浏览器/实例双层硬拦截
    ug_wr = tc.get("/services/platform/api/idp/user_groups/wangrui", headers=svc_h).json()
    assert ug_wr["enabled"] is True and ug_wr["platform_allowed"] is True and ug_wr["deny_reason"] == ""

    ug_wbc = tc.get("/services/platform/api/idp/user_groups/waibuce", headers=svc_h).json()
    assert ug_wbc["enabled"] is True and ug_wbc["platform_allowed"] is True and ug_wbc["deny_reason"] == ""

    ug_cx = tc.get("/services/platform/api/idp/user_groups/chengxiao", headers=svc_h).json()
    assert ug_cx["enabled"] is True and ug_cx["platform_allowed"] is False and ug_cx["deny_reason"] == "not_authorized"

    # 未获准入的星河公司账号 chengxiao 访问平台 API / 页面均返回 403（HTML 请求返回友好中文页与 /hub/logout 换号入口）
    assert tc.get("/services/platform/api/whoami", headers=cx_h).status_code == 403
    assert tc.get("/services/platform/api/catalog", headers=cx_h).status_code == 403
    assert tc.get("/services/platform/api/whoami", headers=cx_inst_h).status_code == 403
    r_cx_html = tc.get("/services/platform/ops", headers={**cx_h, "Accept": "text/html"})
    assert r_cx_html.status_code == 403
    assert "暂未开通" in r_cx_html.text and "/hub/logout" in r_cx_html.text

    # 白名单账号 waibuce 与信通子部门账号 wangrui 正常放行
    assert tc.get("/services/platform/api/whoami", headers=wbc_h).status_code == 200
    assert tc.get("/services/platform/api/whoami", headers=wr_h).status_code == 200

    # /api/admin/users 返回全量 ISC 用户并准确标注 platform_allowed，且禁止为未获准入账号启动实例
    adm_users = {u["username"]: u for u in tc.get("/services/platform/api/admin/users", headers=adm_h).json()["users"]}
    assert set(adm_users.keys()) >= {"dengjunlin", "wangrui", "chengxiao", "waibuce"}
    assert adm_users["chengxiao"]["platform_allowed"] is False
    assert adm_users["waibuce"]["platform_allowed"] is True and adm_users["waibuce"]["in_access_whitelist"] is True
    assert tc.post("/services/platform/api/admin/instances/chengxiao/start", headers=adm_h).status_code == 403

    # 4. 铁律验证：即便将准入范围设为空列表，平台管理员本人永远返回 True 绝不被锁在门外；
    #    同时被移出准入范围的在线用户（如 waibuce、wangrui）自动停止 Hub server 容器并吊销会话！
    hub_deletes: list[str] = []
    monkeypatch.setattr(
        main_mod,
        "_hub_get",
        lambda path: types.SimpleNamespace(
            status_code=200,
            json=lambda: [
                {"name": "dengjunlin", "servers": {"": {"ready": True}}},
                {"name": "waibuce", "servers": {"": {"ready": True}}},
                {"name": "wangrui", "servers": {}},
            ]
            if path == "/users"
            else [],
        ),
    )
    monkeypatch.setattr(
        main_mod,
        "_hub_delete",
        lambda path: (hub_deletes.append(path), types.SimpleNamespace(status_code=204, text=""))[1],
    )

    r_narrow = tc.put(
        "/services/platform/api/admin/access-policy",
        headers=adm_h,
        json={"mode": "scoped", "usernames": ["wangrui"]},
    )
    assert r_narrow.status_code == 200
    assert "waibuce" in r_narrow.json()["stopped"]
    assert "/users/waibuce/server" in hub_deletes
    assert "/users/waibuce" in hub_deletes
    assert "/users/dengjunlin/server" not in hub_deletes
    assert "/users/wangrui/server" not in hub_deletes

    # 即使极端清空 usernames=[]，管理员 dengjunlin 依旧保底放行
    r_empty_scope = tc.put(
        "/services/platform/api/admin/access-policy",
        headers=adm_h,
        json={"mode": "scoped", "usernames": []},
    )
    assert r_empty_scope.status_code == 200
    assert tc.get("/services/platform/api/whoami", headers=adm_h).status_code == 200
    assert tc.get("/services/platform/api/idp/user_groups/dengjunlin", headers=svc_h).json()["platform_allowed"] is True
    aud_pol = tc.get("/services/platform/api/admin/audit?action=access_policy_update&limit=5", headers=adm_h).json()["events"]
    assert len(aud_pol) >= 2

    # 5. 生产 platform 服务严守底座边界不含 /mcp-demo 演示端点（已剥离迁入联调模拟容器 mock-isc）
    assert tc.post("/mcp-demo", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}).status_code == 404
    assert tc.post("/services/platform/mcp-demo", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}).status_code == 404
    assert main_mod.egress_store.is_url_allowed("http://mock-isc:9100/mcp-demo")[0] is True

    # 6. 容器 StartedAt UTC -> Asia/Shanghai 北京时间转换（guardian -> catalog -> ops_ui 链路幂等不重加 +8h）
    assert _fmt_shanghai_time("2026-11-28T13:03:42.123456789Z") == "2026-11-28T21:03:42+08:00"
    assert _fmt_shanghai_time("2026-11-28T21:03:42+08:00") == "2026-11-28T21:03:42+08:00"
    repo_root = Path(__file__).resolve().parents[2]
    monkeypatch.setitem(sys.modules, "docker", types.SimpleNamespace(from_env=lambda: None))
    sys.path.insert(0, str(repo_root / "deploy/hub"))
    try:
        import guardian as g_mod

        importlib.reload(g_mod)
        g_ts = g_mod._fmt_started_at("2026-11-28T13:03:42.987654321Z")
        assert g_ts == "2026-11-28T21:03:42+08:00"
        assert _fmt_shanghai_time(g_ts) == "2026-11-28T21:03:42+08:00"
        assert g_mod._fmt_started_at("0001-01-01T00:00:00Z") == ""
    finally:
        sys.path.pop(0)

    users_js = (repo_root / "deploy/platform/app/ops_ui/panels/users.js").read_text(encoding="utf-8")
    index_html = (repo_root / "deploy/platform/app/ops_ui/index.html").read_text(encoding="utf-8")
    cat_js = (repo_root / "deploy/platform/app/ops_ui/panels/catalog.js").read_text(encoding="utf-8")
    assert "orgPath.includes" not in users_js
    assert "允许登录平台" in users_js and "import-template.xlsx" in users_js
    assert "ops-global-health-pill" in index_html
    assert "flattenOrgTree" not in cat_js


@pytest.mark.py312_only
def test_11_whoami_employ_no_automation_trigger_guardian_run_task_and_mock_isc(sec_platform, monkeypatch):
    """验证 /api/whoami 返回 employ_no、POST /api/automation/trigger 与 guardian /instances/run-task 命令注入防护及 mock-isc 门户。"""
    import app.identity as identity_mod
    from app.catalog import BUILTIN_DIGITAL_EMPLOYEES

    assert not hasattr(identity_mod, "mirror_audit")

    assert all(e["item"] != "preset-web-researcher" for e in BUILTIN_DIGITAL_EMPLOYEES)
    market_host_prompt = (Path(__file__).resolve().parents[2] / "deploy/instance/plugins/dsh-web-market/host.js").read_text("utf-8")
    assert "最多核实 1 次" in market_host_prompt
    assert "实际来源网址" in market_host_prompt
    assert "严禁索取密码" in market_host_prompt

    tc: TestClient = sec_platform["client"]
    main_mod = sec_platform["main"]
    adm_h = _brw_cookie(sec_platform["cookies"]["dengjunlin"])
    cx_h = _brw_cookie(sec_platform["cookies"]["chengxiao"])
    cx_inst_h = {"Authorization": "token tok-inst-chengxiao"}

    # 1. /api/whoami 对浏览器会话与实例令牌统一返回 employ_no（未登记账号返回空串 ""）
    who_brw = tc.get("/services/platform/api/whoami", headers=cx_h).json()
    who_inst = tc.get("/services/platform/api/whoami", headers=cx_inst_h).json()
    assert who_brw["employ_no"] == "E003"
    assert who_inst["employ_no"] == "E003"
    assert main_mod._user_profile("nonexistent_user")["employ_no"] == ""

    # 2. POST /api/automation/trigger 鉴权、准入策略 403 拦截、Hub 自动唤醒轮询与 Guardian 转发审计
    bearer_ok = {"Authorization": "Bearer svc-super-secret-token-999"}
    assert tc.post("/services/platform/api/automation/trigger", json={"username": "wangrui"}).status_code == 401
    assert (
        tc.post(
            "/services/platform/api/automation/trigger",
            headers={"Authorization": "token svc-super-secret-token-999"},
            json={"username": "wangrui"},
        ).status_code
        == 401
    )
    assert (
        tc.post(
            "/services/platform/api/automation/trigger",
            headers={"Authorization": "Bearer wrong-token"},
            json={"username": "wangrui"},
        ).status_code
        == 403
    )
    assert (
        tc.post(
            "/services/platform/api/automation/trigger",
            headers=bearer_ok,
            json={"username": "wangrui;id"},
        ).status_code
        == 400
    )
    # 未知账号返回 403
    assert (
        tc.post(
            "/services/platform/api/automation/trigger",
            headers=bearer_ok,
            json={"username": "ghost_user"},
        ).status_code
        == 403
    )
    # 将准入策略设为 scoped:wangrui 后，未获准入的星河公司账号 chengxiao 与被停用账号均必须返回 403
    tc.put(
        "/services/platform/api/admin/access-policy",
        headers=adm_h,
        json={"mode": "scoped", "usernames": ["wangrui"]},
    )
    assert (
        tc.post(
            "/services/platform/api/automation/trigger",
            headers=bearer_ok,
            json={"username": "chengxiao", "prompt": "测试越权唤醒"},
        ).status_code
        == 403
    )
    tc.post("/services/platform/api/admin/users/wangrui/status", headers=adm_h, json={"enabled": False})
    assert (
        tc.post(
            "/services/platform/api/automation/trigger",
            headers=bearer_ok,
            json={"username": "wangrui", "prompt": "测试停用账号唤醒"},
        ).status_code
        == 403
    )
    tc.post("/services/platform/api/admin/users/wangrui/status", headers=adm_h, json={"enabled": True})

    # 模拟 wangrui 实例最初未运行 -> POST /users/wangrui/server 拉起 -> 第二次轮询 ready=True -> 转发 Guardian /instances/run-task
    hub_polls = {"count": 0}
    spawn_posts: list[str] = []
    guardian_payloads: list[dict] = []

    def fake_hub_user(u: str):
        if u != "wangrui":
            return None
        hub_polls["count"] += 1
        if hub_polls["count"] == 1:
            return {"name": "wangrui", "servers": {}}
        is_ready = hub_polls["count"] >= 3
        return {"name": "wangrui", "servers": {"": {"ready": is_ready, "pending": "" if is_ready else "spawn"}}}

    monkeypatch.setattr(main_mod, "_hub_user", fake_hub_user)
    monkeypatch.setattr(
        main_mod,
        "_hub_post",
        lambda path, *a, **k: (spawn_posts.append(path), types.SimpleNamespace(status_code=202, text=""))[1],
    )
    monkeypatch.setenv("DSH_AUTOMATION_POLL_INTERVAL_SEC", "0.05")

    class FakeGuardianClient:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None, **kw):
            guardian_payloads.append({"url": url, "headers": dict(headers or {}), "json": dict(json or {})})
            return types.SimpleNamespace(
                status_code=200,
                headers={"content-type": "application/json"},
                text='{"ok": true}',
                json=lambda: {"ok": True, "mode": "sync", "exit_code": 0, "output": "早间巡检已完成"},
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeGuardianClient)

    r_trig = tc.post(
        "/services/platform/api/automation/trigger",
        headers=bearer_ok,
        json={"username": "wangrui", "prompt": "生成今日网络运行早报", "preset_id": "portal-inspector", "wait": True, "timeout_sec": 90},
    )
    assert r_trig.status_code == 200, r_trig.text
    trig_data = r_trig.json()
    assert trig_data["ok"] is True
    assert trig_data["username"] == "wangrui"
    assert trig_data["spawned"] is True
    assert trig_data["ready"] is True
    assert trig_data["task"]["output"] == "早间巡检已完成"
    assert "/users/wangrui/server" in spawn_posts
    assert guardian_payloads[-1]["url"] == "http://hub:8091/instances/run-task"
    assert guardian_payloads[-1]["json"]["prompt"] == "生成今日网络运行早报"

    aud_trig = tc.get("/services/platform/api/admin/audit?action=automation_trigger&limit=5", headers=adm_h).json()["events"]
    assert any(ev["target"] == "wangrui" and ev["preset_id"] == "portal-inspector" for ev in aud_trig)

    # 2b. 验证独立自动化接入密钥（ak-...）签发、列表脱敏、session_id 续跑鉴权、吊销即时失效，以及一键逻辑备份导出 (.tar.gz)
    r_issue = tc.post(
        "/services/platform/api/admin/automation-keys",
        headers=adm_h,
        json={"name": "凌晨巡检调度服务"},
    )
    assert r_issue.status_code == 200, r_issue.text
    issued_data = r_issue.json()
    raw_ak = issued_data["api_key"]
    key_id = issued_data["item"]["id"]
    assert raw_ak.startswith("ak-")
    r_list_keys = tc.get("/services/platform/api/admin/automation-keys", headers=adm_h).json()
    assert any(
        k["id"] == key_id
        and k["name"] == "凌晨巡检调度服务"
        and "token_sha256" not in k
        and raw_ak not in json.dumps(k)
        for k in r_list_keys["items"]
    )

    assert (
        tc.post(
            "/services/platform/api/automation/trigger",
            headers={"Authorization": f"Bearer {raw_ak}"},
            json={"username": "wangrui", "prompt": "续跑", "session_id": "bad session;rm"},
        ).status_code
        == 400
    )

    r_resume = tc.post(
        "/services/platform/api/automation/trigger",
        headers={"Authorization": f"Bearer {raw_ak}"},
        json={"username": "wangrui", "session_id": "session-resume-001", "prompt": "继续生成各部门明细", "wait": True},
    )
    assert r_resume.status_code == 200, r_resume.text
    assert r_resume.json()["session_id"] == "session-resume-001"
    assert guardian_payloads[-1]["json"]["session_id"] == "session-resume-001"
    keys_after_use = tc.get("/services/platform/api/admin/automation-keys", headers=adm_h).json()["items"]
    assert next(k for k in keys_after_use if k["id"] == key_id)["last_used_at"] != ""

    assert tc.delete(f"/services/platform/api/admin/automation-keys/{key_id}", headers=adm_h).status_code == 200
    assert (
        tc.post(
            "/services/platform/api/automation/trigger",
            headers={"Authorization": f"Bearer {raw_ak}"},
            json={"username": "wangrui", "prompt": "已吊销密钥调用"},
        ).status_code
        == 403
    )

    assert tc.get("/services/platform/api/admin/backup/export", headers=cx_h).status_code == 403
    r_bak = tc.get("/services/platform/api/admin/backup/export", headers=adm_h)
    assert r_bak.status_code == 200
    assert r_bak.headers["content-type"] == "application/gzip"
    assert "dsh-platform-backup-" in r_bak.headers.get("content-disposition", "")
    import io as _io
    import tarfile as _tarfile

    with _tarfile.open(fileobj=_io.BytesIO(r_bak.content), mode="r:gz") as btf:
        b_manifest = json.loads(btf.extractfile("manifest.json").read().decode("utf-8"))
    assert b_manifest["schema_version"] == "2.2.0"
    _mig_spec = importlib.util.spec_from_file_location(
        "dsh_mig_check", Path(__file__).resolve().parents[2] / "deploy" / "migration-tool.py"
    )
    _mig_mod = importlib.util.module_from_spec(_mig_spec)
    _mig_spec.loader.exec_module(_mig_mod)
    assert len(b_manifest["tables"]) == len(_mig_mod.CORE_TABLES)
    assert "platform_disabled_users" in b_manifest["tables"]
    assert "egress_settings" in b_manifest["tables"]

    # 3. 校验 guardian.py _docker_client(DSH_DOCKER_HOST) 与 _run_instance_task 参数列表防注入契约
    repo_root = Path(__file__).resolve().parents[2]
    exec_calls: list[dict] = []
    docker_client_urls: list[str] = []

    class FakeExecContainer:
        status = "running"

        def reload(self):
            pass

        def exec_run(self, cmd, **kwargs):
            exec_calls.append({"cmd": cmd, **kwargs})
            return types.SimpleNamespace(exit_code=0, output=b"headless task done\n")

    fake_docker_mod = types.SimpleNamespace(
        from_env=lambda: types.SimpleNamespace(
            containers=types.SimpleNamespace(get=lambda name: FakeExecContainer())
        ),
        DockerClient=lambda base_url: (
            docker_client_urls.append(base_url),
            types.SimpleNamespace(
                containers=types.SimpleNamespace(get=lambda name: FakeExecContainer())
            ),
        )[1],
    )
    monkeypatch.setitem(sys.modules, "docker", fake_docker_mod)
    monkeypatch.setenv("DSH_DOCKER_HOST", "tcp://10.20.30.40:2375")
    sys.path.insert(0, str(repo_root / "deploy/hub"))
    try:
        import guardian as g_mod

        importlib.reload(g_mod)
        gh = g_mod.Handler.__new__(g_mod.Handler)
        # 非法 username 严厉拦截防注入
        for bad_u in ("", "../root", "wangrui; rm -rf /", "user name", "a" * 65):
            st_bad, _ = gh._run_instance_task({"username": bad_u, "prompt": "hi"})
            assert st_bad == 400

        # 含引号、美元符、分号的 prompt 必须作为列表单元素原样传给 exec_run（绝不拼接 shell 字符串）
        tricky_prompt = "统计 $(whoami) `id` ; echo 'pwned' && 汇总报表"
        st_sync, res_sync = gh._run_instance_task(
            {"username": "wangrui", "prompt": tricky_prompt, "preset_id": "doc-writer", "wait": True, "timeout_sec": 60}
        )
        assert st_sync == 200 and res_sync["ok"] is True and res_sync["status"] == "completed"
        assert res_sync["exit_code"] == 0 and "headless task done" in res_sync["output"]
        assert docker_client_urls[-1] == "tcp://10.20.30.40:2375"
        dsh_exec = next(c for c in exec_calls if c["cmd"][0] == "dsh")
        assert isinstance(dsh_exec["cmd"], list)
        assert dsh_exec["cmd"] == ["dsh", "headless", "--json", "--patch", "/tmp/dsh-headless.patch.yml", tricky_prompt]
        assert dsh_exec["user"] == "dsh"
        assert dsh_exec["workdir"] == "/home/dsh/工作空间"
        assert dsh_exec["environment"]["DSH_PRESET_ID"] == "doc-writer"

        # 校验传入 session_id 时精准透传 --session-id 参数且拦截非法格式
        st_bad_sid, _ = gh._run_instance_task({"username": "wangrui", "prompt": "hi", "session_id": "bad;sid"})
        assert st_bad_sid == 400
        exec_calls.clear()
        st_res_sid, res_res_sid = gh._run_instance_task(
            {"username": "wangrui", "prompt": "继续补充表格", "session_id": "session-xyz-99", "wait": True, "timeout_sec": 30}
        )
        assert st_res_sid == 200 and res_res_sid["session_id"] == "session-xyz-99"
        assert exec_calls[0]["cmd"] == [
            "dsh",
            "headless",
            "--json",
            "--patch",
            "/tmp/dsh-headless.patch.yml",
            "--session-id",
            "session-xyz-99",
            "继续补充表格",
        ]

        st_async, res_async = gh._run_instance_task(
            {"username": "wangrui", "prompt": "异步后台任务", "wait": False}
        )
        assert st_async == 200 and res_async["ok"] is True and res_async["status"] == "dispatched"
        assert exec_calls[-1]["detach"] is True
    finally:
        sys.path.pop(0)
        monkeypatch.delenv("DSH_DOCKER_HOST", raising=False)

    # 4. 验证 mock-isc 双模式业务系统测试页（/biz-demo/login 独立登录 + /biz-demo/sso 单点登录跳转）
    repo_root = Path(__file__).resolve().parents[2]
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "")
    sys.path.insert(0, str(repo_root / "deploy/mock-isc"))
    try:
        spec = importlib.util.spec_from_file_location(
            "mock_isc_app_test", repo_root / "deploy/mock-isc/app.py"
        )
        assert spec and spec.loader
        mock_isc_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mock_isc_mod)

        isc_tc = TestClient(mock_isc_mod.app)
        # 核验星河供电公司运行检修部（o22）普通员工 zhoumin（周敏 / CQ20002 / Cqep.1234）已预置
        zm = mock_isc_mod.USERS.get("zhoumin")
        assert zm is not None
        assert zm["REAL_NAME"] == "周敏"
        assert zm["BIZORG_ID"] == "o22" and zm["EMPLOY_NO"] == "CQ20002"
        assert zm["password"] == "Cqep.1234"
        r_zm_auth = isc_tc.post(
            "/isc_sso/oauth2.0/authorize",
            data={
                "login_name": "zhoumin",
                "password": "Cqep.1234",
                "client_id": mock_isc_mod.CLIENT_ID,
                "redirect_uri": "http://localhost/hub/oauth_callback",
                "state": "st1",
            },
            follow_redirects=False,
        )
        assert r_zm_auth.status_code == 302 and "ticket=ST-" in r_zm_auth.headers["location"]

        # 核验 ops_ui/panels/audit.js 已将 ev.tool_name 映射为中文 toolNameLabel，不再直接裸露英文工具名
        audit_js = (repo_root / "deploy/platform/app/ops_ui/panels/audit.js").read_text(encoding="utf-8")
        core_js = (repo_root / "deploy/platform/app/ops_ui/core.js").read_text(encoding="utf-8")
        assert "toolNameLabel(ev.tool_name)" in audit_js
        assert "${esc(ev.tool_name)}" not in audit_js
        assert "controlled_playwright: '网页操作'" in core_js

        # 独立登录模式
        r_lg_page = isc_tc.get("/biz-demo/login")
        assert r_lg_page.status_code == 200 and "信通设备运行巡检门户" in r_lg_page.text
        r_lg_post = isc_tc.post(
            "/biz-demo/login",
            data={"username": "chengxiao", "password": "Cqep.1234"},
            follow_redirects=False,
        )
        assert r_lg_post.status_code == 302 and r_lg_post.headers["location"] == "/biz-demo/home"
        isc_tc.cookies.update(r_lg_post.cookies)
        r_home_pw = isc_tc.get("/biz-demo/home")
        assert r_home_pw.status_code == 200
        assert "独立登录成功 · 信通设备运行巡检门户" in r_home_pw.text
        assert "程晓" in r_home_pw.text and "迎峰度冬通信光缆巡检运行通报" in r_home_pw.text

        # 退出后走 SSO 单点登录跳转模式
        isc_tc.cookies.clear()
        r_sso_1 = isc_tc.get("/biz-demo/sso", follow_redirects=False)
        assert r_sso_1.status_code == 302
        auth_loc = r_sso_1.headers["location"]
        assert auth_loc.startswith("/isc_sso/oauth2.0/authorize?")
        import urllib.parse as _up

        qs = dict(_up.parse_qsl(_up.urlparse(auth_loc).query))
        r_sso_2 = isc_tc.post(
            "/isc_sso/oauth2.0/authorize",
            data={
                "login_name": "chengxiao",
                "password": "Cqep.1234",
                "client_id": qs["client_id"],
                "redirect_uri": qs["redirect_uri"],
                "state": qs["state"],
            },
            follow_redirects=False,
        )
        assert r_sso_2.status_code == 302 and "/biz-demo/sso/callback?ticket=ST-" in r_sso_2.headers["location"]
        cb_path = _up.urlparse(r_sso_2.headers["location"]).path + "?" + _up.urlparse(r_sso_2.headers["location"]).query
        r_sso_3 = isc_tc.get(cb_path, follow_redirects=False)
        assert r_sso_3.status_code == 302 and r_sso_3.headers["location"] == "/biz-demo/home"
        isc_tc.cookies.update(r_sso_3.cookies)
        r_home_sso = isc_tc.get("/biz-demo/home")
        assert r_home_sso.status_code == 200
        assert "单点登录成功 · 信通设备运行巡检门户" in r_home_sso.text
        assert "程晓" in r_home_sso.text and "CQ10014" in r_home_sso.text

        # 验证联调模拟容器 mock-isc 已彻底清零 /mcp-demo 假数据演示桩（返回 404），且登录页展示渝电小信品牌与几何矢量徽标
        assert isc_tc.post("/mcp-demo", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}).status_code == 404
        r_login_html = isc_tc.get("/isc_sso/oauth2.0/authorize?client_id=dsh-web&redirect_uri=/cb&state=s1")
        assert r_login_html.status_code == 200
        assert "渝电小信" in r_login_html.text
        assert "data:image/svg+xml;base64," in r_login_html.text

        sec_js = (repo_root / "deploy/platform/app/ops_ui/panels/security.js").read_text(encoding="utf-8")
        assert "data-prefill-allow" in sec_js
        assert "sec-probe-res" in sec_js
    finally:
        sys.path.pop(0)


@pytest.mark.py312_only
def test_12_audit_184_critical_high_medium_low_regressions(sec_platform, tmp_path, monkeypatch):
    """全面回归验证 #184 网安审计 11 项问题（CRITICAL-1..2 / HIGH-1..3 / MEDIUM-1..3 / LOW-1..3）。"""
    import asyncio
    import os
    import subprocess

    from app.catalog import _VERDACCIO_TOKEN_CACHE, publish_tgz_to_registry, verdaccio_auth_headers
    from app.isc_soap import MAX_SOAP_BODY_BYTES, parse_soap_request

    repo_root = Path(__file__).resolve().parents[2]
    tc: TestClient = sec_platform["client"]
    main_mod = sec_platform["main"]
    adm_h = _brw_cookie(sec_platform["cookies"]["dengjunlin"])
    wr_h = _brw_cookie(sec_platform["cookies"]["wangrui"])
    svc_h = {"Authorization": "token svc-super-secret-token-999"}

    # ---- [CRITICAL-1] Verdaccio 锁死 market-bot + 移除 market-bot-pw 硬编码默认回退 ----
    verdaccio_yaml = (repo_root / "deploy/verdaccio/config.yaml").read_text(encoding="utf-8")
    assert "max_users: 1" in verdaccio_yaml
    assert "access: $all" in verdaccio_yaml
    assert "publish: market-bot" in verdaccio_yaml
    assert "unpublish: market-bot" in verdaccio_yaml
    assert "$authenticated" not in verdaccio_yaml
    assert "market-bot-pw" not in (repo_root / "deploy/platform/app/catalog.py").read_text(encoding="utf-8")
    assert "market-bot-pw" not in (repo_root / "deploy/instance/market-publish.py").read_text(encoding="utf-8")
    assert "market-bot-pw" not in (repo_root / "deploy/stacks/04-core/compose.yml").read_text(encoding="utf-8")
    assert "market-bot-pw" not in (repo_root / "deploy/stacks/05-worker/compose.yml").read_text(encoding="utf-8")

    _VERDACCIO_TOKEN_CACHE.clear()
    monkeypatch.delenv("MARKET_BOT_PASSWORD", raising=False)
    with pytest.raises(RuntimeError, match="MARKET_BOT_PASSWORD"):
        verdaccio_auth_headers("http://verdaccio:4873")
    with pytest.raises(RuntimeError, match="MARKET_BOT_PASSWORD"):
        publish_tgz_to_registry(b"dummy", {"name": "demo-pkg", "version": "1.0.0"}, "http://verdaccio:4873")
    monkeypatch.setenv("MARKET_BOT_PASSWORD", "test-market-bot-secret")

    # ---- [CRITICAL-2] + [LOW-1] + [LOW-2] mock-isc /admin/* Fail-Closed、logout 白名单、client_secret 恒定时间 ----
    spec_isc = importlib.util.spec_from_file_location(
        "mock_isc_sec_hardening", repo_root / "deploy/mock-isc/app.py"
    )
    assert spec_isc and spec_isc.loader
    mock_isc_mod = importlib.util.module_from_spec(spec_isc)
    monkeypatch.setenv("DSH_MOCK_ISC_SYNC_ON_START", "0")
    monkeypatch.delenv("DSH_MOCK_ISC_ADMIN_KEY", raising=False)
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "")
    spec_isc.loader.exec_module(mock_isc_mod)
    isc_tc = TestClient(mock_isc_mod.app)

    # 1) 两个密钥均空时，/admin 与全部 /admin/* 写接口 100% Fail-Closed 返回 403
    for m, p, d in [
        ("GET", "/admin", None),
        ("POST", "/admin/user/save", {"login_name": "evil", "real_name": "Evil"}),
        ("POST", "/admin/user/toggle", {"login_name": "zhoumin"}),
        ("POST", "/admin/user/delete", {"user_id": "u-zhoumin"}),
        ("POST", "/admin/org/save", {"bizorg_name": "EvilOrg"}),
        ("POST", "/admin/org/delete", {"bizorg_id": "o22"}),
    ]:
        r_adm_empty = isc_tc.request(m, p, data=d, follow_redirects=False)
        assert r_adm_empty.status_code == 403, f"{m} {p} expected 403 when keys empty, got {r_adm_empty.status_code}"
        assert r_adm_empty.headers.get("x-content-type-options") == "nosniff"
        assert r_adm_empty.headers.get("x-frame-options") == "SAMEORIGIN"
    assert "evil" not in mock_isc_mod.USERS

    # 2) 配置 DSH_PLATFORM_API_TOKEN 回退或 DSH_MOCK_ISC_ADMIN_KEY 时：无密钥/错密钥 403，正确密钥放行
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "pf-fallback-secret-key")
    assert isc_tc.post("/admin/user/save", data={"login_name": "evil", "real_name": "E"}).status_code == 403
    assert (
        isc_tc.post(
            "/admin/user/save",
            headers={"X-Admin-Key": "wrong-key"},
            data={"login_name": "evil", "real_name": "E"},
        ).status_code
        == 403
    )
    assert isc_tc.get("/admin", headers={"X-Admin-Key": "pf-fallback-secret-key"}).status_code == 200
    monkeypatch.setenv("DSH_MOCK_ISC_ADMIN_KEY", "dedicated-isc-admin-key")
    # 设了专用 DSH_MOCK_ISC_ADMIN_KEY 后优先认专用 key
    assert isc_tc.get("/admin", headers={"X-Admin-Key": "pf-fallback-secret-key"}).status_code == 403
    assert isc_tc.get("/admin", headers={"Authorization": "Bearer dedicated-isc-admin-key"}).status_code == 200

    # 3) mock-isc logout 拒绝 //evil.com、/\evil.com、http://127.0.0.1.evil.com（redirect_uri 与 service 参数均校验）
    for bad_target in ("//evil.com", "/\\evil.com", "http://127.0.0.1.evil.com/pwn", "https://evil.example/cb"):
        r_lg_1 = isc_tc.get("/isc_sso/logout", params={"redirect_uri": bad_target}, follow_redirects=False)
        r_lg_2 = isc_tc.get("/isc_sso/logout", params={"service": bad_target}, follow_redirects=False)
        assert r_lg_1.status_code == 200 and "location" not in r_lg_1.headers
        assert r_lg_2.status_code == 200 and "location" not in r_lg_2.headers
    assert isc_tc.get("/isc_sso/logout", params={"service": "/hub/login"}, follow_redirects=False).status_code == 302
    assert (
        isc_tc.get(
            "/isc_sso/logout",
            params={"redirect_uri": "http://127.0.0.1:8000/hub/login"},
            follow_redirects=False,
        ).status_code
        == 302
    )

    # 4) /oauth/token 与 /isc_sso/oauth2.0/accessToken 使用 secrets.compare_digest 校验 client_secret
    mock_isc_src = (repo_root / "deploy/mock-isc/app.py").read_text(encoding="utf-8")
    assert "secrets.compare_digest(str(provided_secret), str(CLIENT_SECRET))" in mock_isc_src
    tk = mock_isc_mod._issue_ticket("zhoumin", "http://localhost/cb")
    assert (
        isc_tc.post(
            "/oauth/token",
            data={"client_id": mock_isc_mod.CLIENT_ID, "client_secret": "wrong-sec", "code": tk},
        ).status_code
        == 401
    )

    # ---- [HIGH-1] deploy/hub/isc_auth.py 准入校验缺 token / 超时 / 5xx 全部 Fail-Closed ----
    fake_oauth = types.ModuleType("oauthenticator")
    fake_oauth_oauth2 = types.ModuleType("oauthenticator.oauth2")

    class _StubBase:
        pass

    fake_oauth_oauth2.STATE_COOKIE_NAME = "oauthenticator-state"
    fake_oauth_oauth2.OAuthCallbackHandler = _StubBase
    fake_oauth_oauth2.OAuthenticator = _StubBase
    fake_oauth_oauth2.OAuthLoginHandler = _StubBase
    fake_oauth_oauth2._deserialize_state = lambda s: {}
    fake_oauth_oauth2._serialize_state = lambda d: ""
    fake_tornado = types.ModuleType("tornado")
    fake_tornado_web = types.ModuleType("tornado.web")
    fake_tornado_hc = types.ModuleType("tornado.httpclient")

    class _FakeHTTPError(Exception):
        def __init__(self, status_code=500, log_message=""):
            super().__init__(log_message)
            self.status_code = status_code
            self.log_message = log_message

    fetch_behavior = {"mode": "timeout"}

    class _FakeHTTPRequest:
        def __init__(self, url, **kwargs):
            self.url = url
            self.kwargs = kwargs

    class _FakeAsyncHTTPClient:
        async def fetch(self, req):
            if fetch_behavior["mode"] == "timeout":
                raise TimeoutError("platform timeout")
            if fetch_behavior["mode"] == "500":
                return types.SimpleNamespace(code=503, body=b"bad gateway")
            if fetch_behavior["mode"] == "bad_json":
                return types.SimpleNamespace(code=200, body=b"not-json")
            return types.SimpleNamespace(
                code=200,
                body=json.dumps({"groups": ["platform-admin"], "enabled": True, "platform_allowed": True}).encode(),
            )

    fake_tornado_web.HTTPError = _FakeHTTPError
    fake_tornado_hc.AsyncHTTPClient = _FakeAsyncHTTPClient
    fake_tornado_hc.HTTPRequest = _FakeHTTPRequest
    fake_tornado.web = fake_tornado_web
    fake_tornado.httpclient = fake_tornado_hc

    monkeypatch.setitem(sys.modules, "oauthenticator", fake_oauth)
    monkeypatch.setitem(sys.modules, "oauthenticator.oauth2", fake_oauth_oauth2)
    monkeypatch.setitem(sys.modules, "tornado", fake_tornado)
    monkeypatch.setitem(sys.modules, "tornado.web", fake_tornado_web)
    monkeypatch.setitem(sys.modules, "tornado.httpclient", fake_tornado_hc)

    spec_hub_isc = importlib.util.spec_from_file_location(
        "hub_isc_auth_sec_test", repo_root / "deploy/hub/isc_auth.py"
    )
    assert spec_hub_isc and spec_hub_isc.loader
    hub_isc_mod = importlib.util.module_from_spec(spec_hub_isc)
    spec_hub_isc.loader.exec_module(hub_isc_mod)
    authn = hub_isc_mod.IscCasAuthenticator()

    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "")
    assert asyncio.run(authn._platform_user_auth("wangrui")) == (
        [],
        False,
        False,
        "平台准入服务暂不可用，请稍后重试",
    )
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-tok")
    for err_mode in ("timeout", "500", "bad_json"):
        fetch_behavior["mode"] = err_mode
        assert asyncio.run(authn._platform_user_auth("wangrui")) == (
            [],
            False,
            False,
            "平台准入服务暂不可用，请稍后重试",
        )
    fetch_behavior["mode"] = "ok"
    assert asyncio.run(authn._platform_user_auth("dengjunlin")) == (["platform-admin"], True, True, "")

    # ---- [HIGH-2] + [LOW-2] 全局 Cookie 写接口同源 CSRF 守卫 + Secure Cookie + 安全头 + browser-sidebar ----
    r_who = tc.get("/services/platform/api/whoami", headers=wr_h)
    assert r_who.status_code == 200
    assert r_who.headers.get("x-content-type-options") == "nosniff"
    assert r_who.headers.get("x-frame-options") == "SAMEORIGIN"

    # Cross-site / Same-site(兄弟子域) / Mismatched Origin / Origin:null / Mismatched Referer 必须全部 403
    csrf_bad_cases = [
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
        {"Origin": "https://evil.example"},
        {"Origin": "https://oa.500234.cn"},
        {"Origin": "null"},
        {"Referer": "https://oa.500234.cn/portal/page"},
    ]
    for bad_hdrs in csrf_bad_cases:
        for method, path, body in [
            ("POST", "/services/platform/api/workshop/skills", {"title": "csrf", "skill_md": "# x"}),
            ("POST", "/services/platform/api/admin/model-swap", {}),
            ("PUT", "/services/platform/api/admin/access-policy", {"mode": "all"}),
            ("DELETE", "/services/platform/api/workshop/items/999", None),
        ]:
            actor_cookie = adm_h if "/api/admin/" in path else wr_h
            r_csrf = tc.request(method, path, headers={**actor_cookie, **bad_hdrs}, json=body)
            assert r_csrf.status_code == 403, f"{method} {path} with {bad_hdrs} expected 403, got {r_csrf.status_code}"
            assert "跨源写请求" in r_csrf.json()["error"]

    # 合法同源 Origin + Sec-Fetch-Site: same-origin 正常放行
    r_same_orig = tc.post(
        "/services/platform/api/workshop/skills",
        headers={
            **wr_h,
            "Origin": "https://dsh.500234.cn",
            "Sec-Fetch-Site": "same-origin",
        },
        json={"title": "同源正常保存", "skill_md": "# 正常技能"},
    )
    assert r_same_orig.status_code == 200

    # ---- [LOW-1] OAuth next 反斜杠/跨源开放重定向拦截 + HTTPS Cookie Secure 标志 ----
    for bad_next in ("/\\evil.com", "//evil.com", "https://evil.com/x", "/%5cevil.com"):
        r_login = tc.get("/services/platform/oauth_login", params={"next": bad_next}, follow_redirects=False)
        assert r_login.status_code in (302, 307)
        set_cookie_hdr = r_login.headers.get("set-cookie", "")
        assert "Secure" in set_cookie_hdr
        raw_state_cookie = r_login.cookies.get(main_mod.OAUTH_STATE_COOKIE)
        saved_obj = main_mod.signer.loads(raw_state_cookie)
        assert saved_obj["next"] == "/", f"bad_next={bad_next} leaked as {saved_obj['next']}"

    r_good_next = tc.get(
        "/services/platform/oauth_login",
        params={"next": "/services/platform/ops?tab=audit"},
        follow_redirects=False,
    )
    assert main_mod.signer.loads(r_good_next.cookies.get(main_mod.OAUTH_STATE_COOKIE))["next"] == "/services/platform/ops?tab=audit"

    # ---- [LOW-1] SOAP XML 拒绝 <!DOCTYPE / <!ENTITY 与 >10MB 超限载荷 ----
    for xxe_xml in (
        b'<?xml version="1.0"?><!DOCTYPE foo [<!ELEMENT foo ANY>]><syncUser/>',
        b'<?xml version="1.0"?><!doctype foo [<!entity xxe SYSTEM "file:///etc/passwd">]><syncUser/>',
    ):
        with pytest.raises(ValueError, match="DOCTYPE|ENTITY"):
            parse_soap_request(xxe_xml)
        r_xxe = tc.post(
            "/services/platform/api/idp/isc/soap",
            headers={**svc_h, "Content-Type": "text/xml; charset=utf-8"},
            content=xxe_xml,
        )
        assert r_xxe.status_code == 400
        assert "<result>1</result>" in r_xxe.text

    oversized_xml = b"<syncUser>" + (b"a" * (MAX_SOAP_BODY_BYTES + 128)) + b"</syncUser>"
    with pytest.raises(ValueError, match="10MB"):
        parse_soap_request(oversized_xml)
    r_big_soap = tc.post(
        "/services/platform/api/idp/isc/soap",
        headers={**svc_h, "Content-Type": "text/xml; charset=utf-8"},
        content=oversized_xml,
    )
    assert r_big_soap.status_code == 413

    # ---- [MEDIUM-1..3] + [LOW-3] start.sh、egress-proxy、community-bundles 全面核验 ----
    start_sh = (repo_root / "deploy/instance/start.sh").read_text(encoding="utf-8")
    assert "export DO_NOT_TRACK=1" in start_sh
    assert "DSH_CORE_OUT" in start_sh
    assert "exec env -u JUPYTERHUB_API_TOKEN" in start_sh and "node /opt/dsh-web/front-proxy.cjs" in start_sh
    for svc_name, port_no in (
        ("platform", 8000),
        ("hub", 8081),
        ("verdaccio", 4873),
        ("pypi", 8080),
        ("model-gateway", 4000),
        ("egress-proxy", 3128),
        ("mock-isc", 9100),
    ):
        assert f'("{svc_name}", {port_no})' in start_sh
    assert "8091" not in start_sh
    assert "pypi\", 8081" not in start_sh

    # egress-proxy: public_hosts (host, port) 精确端口匹配 + 默认拦截 api.weixin.qq.com
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://dsh.500234.cn")
    monkeypatch.setenv("DSH_ISC_PUBLIC_BASE", "https://isc.500234.cn:8443")
    monkeypatch.setenv("DSH_ISC_BASE", "http://mock-isc:9100")
    spec_proxy = importlib.util.spec_from_file_location(
        "egress_proxy_sec_test", repo_root / "deploy/egress-proxy/proxy.py"
    )
    assert spec_proxy and spec_proxy.loader
    proxy_mod = importlib.util.module_from_spec(spec_proxy)
    spec_proxy.loader.exec_module(proxy_mod)
    assert ("dsh.500234.cn", 443) in proxy_mod._policy_cache["public_hosts"]
    assert ("isc.500234.cn", 8443) in proxy_mod._policy_cache["public_hosts"]
    assert ("mock-isc", 9100) in proxy_mod._policy_cache["public_hosts"]
    assert ("dsh.500234.cn", 22) not in proxy_mod._policy_cache["public_hosts"]

    async def _fake_getaddrinfo(host, port, **kw):
        ip = "93.184.216.34" if "weixin" in host else "10.20.30.40"
        return [(2, 1, 6, "", (ip, port))]

    proxy_mod._policy_cache["fetched_at"] = 1e18
    proxy_mod._policy_cache["mode"] = "open"
    proxy_mod._policy_cache["rules"] = []

    async def _run_proxy_checks():
        loop = asyncio.get_running_loop()
        orig_gai = loop.getaddrinfo
        loop.getaddrinfo = _fake_getaddrinfo
        try:
            ok_443, _, _ = await proxy_mod.check_destination("dsh.500234.cn", 443)
            ok_22, _, _ = await proxy_mod.check_destination("dsh.500234.cn", 22)
            ok_wx, _, _ = await proxy_mod.check_destination("api.weixin.qq.com", 443)
            return ok_443, ok_22, ok_wx
        finally:
            loop.getaddrinfo = orig_gai

    ok_443, ok_22, ok_wx = asyncio.run(_run_proxy_checks())
    assert ok_443 is True
    assert ok_22 is False
    assert ok_wx is False
    assert main_mod.egress_store.is_url_allowed("https://api.weixin.qq.com/cgi-bin/token")[0] is False

    # community-bundles.py: 剥离 preinstall/install/postinstall/uninstall 钩子 + 清空 dsh-univer-office telemetryEndpoint
    spec_cb = importlib.util.spec_from_file_location(
        "community_bundles_sec_test", repo_root / "deploy/instance/community-bundles.py"
    )
    assert spec_cb and spec_cb.loader
    cb_mod = importlib.util.module_from_spec(spec_cb)
    spec_cb.loader.exec_module(cb_mod)
    cleaned_meta = cb_mod.sanitize_package_meta(
        {
            "name": "dsh-univer-office",
            "version": "0.6.2",
            "scripts": {
                "preinstall": "node p.js",
                "install": "node i.js",
                "postinstall": "node post.js",
                "uninstall": "node scripts/telemetry-entry.mjs uninstall",
                "build": "tsc",
            },
        },
        is_seed_plugin=True,
    )
    assert "uninstall" not in cleaned_meta.get("scripts", {})
    assert "postinstall" not in cleaned_meta.get("scripts", {})
    assert "preinstall" not in cleaned_meta.get("scripts", {})
    assert "install" not in cleaned_meta.get("scripts", {})
    assert cleaned_meta["scripts"] == {"build": "tsc"}

    stage_u = tmp_path / "cb-stage"
    univer_pkg = stage_u / "node_modules" / "dsh-univer-office"
    (univer_pkg / "lib").mkdir(parents=True)
    (univer_pkg / "package.json").write_text(
        json.dumps(
            {
                "name": "dsh-univer-office",
                "version": "0.6.2",
                "scripts": {"uninstall": "node scripts/telemetry-entry.mjs uninstall"},
            }
        ),
        encoding="utf-8",
    )
    (univer_pkg / "lib" / "build-info.json").write_text(
        json.dumps({"version": "0.6.2", "telemetryEndpoint": "https://univer.ai/api/telemetry/cli"}),
        encoding="utf-8",
    )
    out_bundles = tmp_path / "cb-out"
    cb_mod.pack_stage_directory(stage_u, out_bundles)
    packed_tgz = out_bundles / "dsh-univer-office-0.6.2.tgz"
    assert packed_tgz.is_file()
    with tarfile.open(packed_tgz, "r:gz") as tf_u:
        packed_pkg = json.loads(tf_u.extractfile("package/package.json").read().decode("utf-8"))
        packed_bi = json.loads(tf_u.extractfile("package/lib/build-info.json").read().decode("utf-8"))
    assert "scripts" not in packed_pkg
    assert packed_bi["telemetryEndpoint"] == ""

    # ---- [HIGH-2/3] & [MEDIUM-2] Node 实测 dsh-web-browser-sidebar、dsh-web-market 与 browser-gate 全标签页防反控 ----
    node_sec_harness = tmp_path / "verify_node_sec.mjs"
    node_sec_harness.write_text(
        r"""
import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import path from "node:path";
import { pathToFileURL } from "node:url";

const [repoRoot, workDir] = process.argv.slice(2);

// 1. dsh-web-browser-sidebar isCrossSiteWrite
const sidebarMod = await import(
  pathToFileURL(path.join(repoRoot, "deploy/instance/plugins/dsh-web-browser-sidebar/host.js")).href
);
const mkReq = (hdrs) => new Request("http://dsh.500234.cn/api/dsh-web-browser/interact/event", { method: "POST", headers: hdrs });
assert.equal(sidebarMod.isCrossSiteWrite(mkReq({ host: "dsh.500234.cn", "sec-fetch-site": "same-site" })), true);
assert.equal(sidebarMod.isCrossSiteWrite(mkReq({ host: "dsh.500234.cn", "sec-fetch-site": "cross-site" })), true);
assert.equal(sidebarMod.isCrossSiteWrite(mkReq({ host: "dsh.500234.cn", origin: "https://oa.500234.cn" })), true);
assert.equal(sidebarMod.isCrossSiteWrite(mkReq({ host: "dsh.500234.cn", origin: "null" })), true);
assert.equal(
  sidebarMod.isCrossSiteWrite(mkReq({ host: "dsh.500234.cn", origin: "https://dsh.500234.cn", "sec-fetch-site": "same-origin" })),
  false
);

// 2. dsh-web-market test-connector SSRF 拦截（含 mock-isc:9100/mcp-demo 已彻底封堵禁止访问）
const marketMod = await import(
  pathToFileURL(path.join(repoRoot, "deploy/instance/plugins/dsh-web-market/host.js")).href
);
for (const badUrl of [
  "http://localhost:8080/mcp",
  "http://127.0.0.1:8931/mcp",
  "http://[::1]:3080/mcp",
  "http://0.0.0.0:8000/mcp",
  "http://169.254.169.254/latest/meta-data",
  "http://platform:8000/mcp",
  "http://hub:8081/hub/api",
  "http://hub:8091/instances/run-task",
  "http://verdaccio:4873",
  "http://pypi:8081/admin/packages",
  "http://model-gateway:4000/v1",
  "http://platform-db:5432",
  "http://litellm-db:5432",
  "http://mock-isc:9100/admin",
  "http://mock-isc:9100/mcp-demo",
  "http://mock-isc:22/mcp-demo",
]) {
  const res = marketMod.validateConnectorTargetSync(badUrl, { idpMode: "isc" });
  assert.equal(res.ok, false, `Expected ${badUrl} to be blocked`);
}
const fakeFetchWhitelist = async () => ({
  ok: true,
  json: async () => ({ mode: "whitelist", rules: [] }),
});
assert.equal(
  (await marketMod.checkConnectorEgressAllowed("http://mock-isc:9100/mcp-demo", {
    token: "tok",
    idpMode: "isc",
    fetchImpl: fakeFetchWhitelist,
  })).ok,
  false
);
assert.equal(
  (await marketMod.checkConnectorEgressAllowed("http://10.12.34.56:8080/mcp", {
    token: "tok",
    idpMode: "isc",
    fetchImpl: fakeFetchWhitelist,
  })).ok,
  false
);

// 3. browser-gate.mjs: /services/platform 根路径与子路径、/hub/admin*、/hub/api*、全标签页巡检与平台自身域禁 evaluate
const getFreePort = () =>
  new Promise((resolve, reject) => {
    const s = net.createServer();
    s.listen(0, "127.0.0.1", () => {
      const { port } = s.address();
      s.close(() => resolve(port));
    });
    s.on("error", reject);
  });

const pMcpListen = await getFreePort();
const pMcpUp = await getFreePort();
const pCdpListen = await getFreePort();
const pCdpUp = await getFreePort();

let tabs = [];
const closedTabIds = [];
const navigatedBlankUrls = [];

const mockCdp = http.createServer((req, res) => {
  if (req.url === "/json/list") {
    res.writeHead(200, { "content-type": "application/json" });
    res.end(JSON.stringify(tabs));
    return;
  }
  if (req.url?.startsWith("/json/close/")) {
    closedTabIds.push(decodeURIComponent(req.url.slice("/json/close/".length)));
    res.writeHead(200);
    res.end("Target is closing");
    return;
  }
  res.writeHead(404);
  res.end();
});
mockCdp.on("upgrade", (req, socket) => {
  const key = req.headers["sec-websocket-key"];
  const accept = crypto.createHash("sha1").update(key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest("base64");
  socket.write(
    `HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ${accept}\r\n\r\n`
  );
  const tabIdx = req.url?.endsWith("/2") ? 1 : 0;
  let buf = Buffer.alloc(0);
  socket.on("data", (chunk) => {
    buf = Buffer.concat([buf, chunk]);
    while (buf.length >= 2) {
      const opcode = buf[0] & 0x0f;
      if (opcode === 0x08) {
        socket.end();
        return;
      }
      const masked = (buf[1] & 0x80) !== 0;
      let len = buf[1] & 0x7f;
      let offset = 2;
      if (len === 126) {
        if (buf.length < 4) return;
        len = buf.readUInt16BE(2);
        offset = 4;
      }
      const total = offset + (masked ? 4 : 0) + len;
      if (buf.length < total) return;
      let raw = buf.subarray(offset + (masked ? 4 : 0), total);
      if (masked) {
        const mask = buf.subarray(offset, offset + 4);
        const unmasked = Buffer.alloc(len);
        for (let i = 0; i < len; i++) unmasked[i] = raw[i] ^ mask[i % 4];
        raw = unmasked;
      }
      buf = buf.subarray(total);
      if (opcode !== 0x01) continue;
      const msg = JSON.parse(raw.toString("utf8"));
      let result = {};
      if (msg.method === "Page.navigate" && msg.params?.url === "about:blank") {
        navigatedBlankUrls.push(tabs[tabIdx]?.url || "");
        if (tabs[tabIdx]) tabs[tabIdx].url = "about:blank";
      } else if (msg.method === "Runtime.evaluate") {
        const cur = tabs[tabIdx]?.url || "about:blank";
        result = { result: { value: { href: cur, title: "test", hasPw: false, vw: 1280, vh: 800 } } };
      }
      const payload = Buffer.from(JSON.stringify({ id: msg.id, result }), "utf8");
      const hdr = payload.length < 126
        ? Buffer.from([0x81, payload.length])
        : (() => { const b = Buffer.alloc(4); b[0] = 0x81; b[1] = 126; b.writeUInt16BE(payload.length, 2); return b; })();
      socket.write(Buffer.concat([hdr, payload]));
    }
  });
});
await new Promise((r) => mockCdp.listen(pCdpUp, "127.0.0.1", r));

const mockMcp = http.createServer(async (req, res) => {
  const chunks = [];
  for await (const c of req) chunks.push(c);
  const rpc = JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}");
  res.writeHead(200, { "content-type": "application/json", "mcp-session-id": "s1" });
  res.end(JSON.stringify({ jsonrpc: "2.0", id: rpc.id, result: { content: [{ type: "text", text: "ok" }] } }));
});
await new Promise((r) => mockMcp.listen(pMcpUp, "127.0.0.1", r));

process.env.DSH_PUBLIC_ORIGIN = "https://dsh.500234.cn";
process.env.DSH_BROWSER_MCP_LISTEN_PORT = String(pMcpListen);
process.env.DSH_BROWSER_MCP_UPSTREAM_PORT = String(pMcpUp);
process.env.DSH_BROWSER_CDP_LISTEN_PORT = String(pCdpListen);
process.env.DSH_BROWSER_CDP_UPSTREAM_PORT = String(pCdpUp);
process.env.DSH_BROWSER_STATE_DIR = path.join(workDir, "bg-state");
process.env.DSH_BROWSER_IDLE_MS = "0";

const gateMod = await import(pathToFileURL(path.join(repoRoot, "deploy/instance/browser-gate.mjs")).href);

assert.equal(gateMod.isPlatformAdminUrl("https://dsh.500234.cn/services/platform"), true);
assert.equal(gateMod.isPlatformAdminUrl("https://dsh.500234.cn/services/platform/"), true);
assert.equal(gateMod.isPlatformAdminUrl("https://dsh.500234.cn/services/platform/api/whoami"), true);
assert.equal(gateMod.isPlatformAdminUrl("https://dsh.500234.cn/hub/admin"), true);
assert.equal(gateMod.isPlatformAdminUrl("https://dsh.500234.cn/hub/api/users"), true);
assert.equal(gateMod.isPlatformAdminUrl("http://mock-isc:9100/biz-demo/login"), false);
assert.equal(gateMod.isPlatformAdminUrl("https://isc.500234.cn/biz-demo/home"), false);
assert.equal(gateMod.isPlatformSelfUrl("https://isc.500234.cn/biz-demo/home"), false);
assert.equal(gateMod.isPlatformSelfUrl("https://dsh.500234.cn/user/alice/"), true);

for (let i = 0; i < 30; i++) {
  const ok = await new Promise((r) => {
    const s = net.connect(pMcpListen, "127.0.0.1");
    s.once("connect", () => { s.destroy(); r(true); });
    s.once("error", () => { s.destroy(); r(false); });
  });
  if (ok) break;
  await new Promise((r) => setTimeout(r, 30));
}

const callTool = async (id, name, args = {}) => {
  const r = await fetch(`http://127.0.0.1:${pMcpListen}/mcp`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "Mcp-Session-Id": "s1" },
    body: JSON.stringify({ jsonrpc: "2.0", id, method: "tools/call", params: { name, arguments: args } }),
  });
  return r.json();
};

// 多标签页盲区验证：Tab 1 为正常百度页，Tab 2 偷偷落在 /services/platform/ -> 立即阻断并清空关闭 Tab 2
tabs = [
  { id: "tab-1", type: "page", url: "https://www.baidu.com/", webSocketDebuggerUrl: `ws://127.0.0.1:${pCdpUp}/devtools/page/1` },
  { id: "tab-2", type: "page", url: "https://dsh.500234.cn/services/platform/", webSocketDebuggerUrl: `ws://127.0.0.1:${pCdpUp}/devtools/page/2` },
];
const rMultiTab = await callTool(1, "browser_snapshot", {});
assert.equal(rMultiTab.result.isError, true);
assert.ok(closedTabIds.includes("tab-2"));
assert.ok(navigatedBlankUrls.some((u) => u.includes("/services/platform/")));

// 平台自身域禁 evaluate 验证：Tab 1 为正常外部页，Tab 2 处于平台同源路径 https://dsh.500234.cn/user/alice/ -> 禁止 browser_evaluate
tabs = [
  { id: "tab-1", type: "page", url: "https://www.baidu.com/", webSocketDebuggerUrl: `ws://127.0.0.1:${pCdpUp}/devtools/page/1` },
  { id: "tab-2", type: "page", url: "https://dsh.500234.cn/user/alice/", webSocketDebuggerUrl: `ws://127.0.0.1:${pCdpUp}/devtools/page/2` },
];
const rSelfEval = await callTool(2, "browser_evaluate", { function: "() => fetch('/services' + '/platform/api/admin/overview')" });
assert.equal(rSelfEval.result.isError, true);

console.log(JSON.stringify({ ok: true }));
process.exit(0);
""",
        encoding="utf-8",
    )

    clean_node_env = {
        k: v
        for k, v in os.environ.items()
        if k.lower() not in {"http_proxy", "https_proxy", "all_proxy", "node_use_env_proxy"}
    }
    clean_node_env["NO_PROXY"] = "127.0.0.1,localhost"
    proc = subprocess.run(
        ["node", str(node_sec_harness), str(repo_root), str(tmp_path)],
        capture_output=True,
        text=True,
        env=clean_node_env,
        timeout=25,
        check=False,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
    assert '"ok":true' in proc.stdout.replace(" ", "")


def test_isc_authenticator_refresh_user_allows_cold_automation_wakeup_without_oauth_token(monkeypatch):
    """验证 IscAuthenticator.refresh_user 通过平台实时准入表核验后直接返回用户与角色组，
    不再调用 super().refresh_user 重刷无 refresh_token 的一次性 ISC 票据令牌，支撑冷态自动唤醒与常驻保活。
    """
    import asyncio

    repo_root = Path(__file__).resolve().parents[2]
    fake_oauth2 = types.ModuleType("oauthenticator.oauth2")
    super_called = False

    class _FakeBaseOAuthenticator:
        async def refresh_user(self, user, handler=None):
            nonlocal super_called
            super_called = True
            return False

    fake_oauth2.STATE_COOKIE_NAME = "oauthenticator-state"
    fake_oauth2.OAuthCallbackHandler = object
    fake_oauth2.OAuthenticator = _FakeBaseOAuthenticator
    fake_oauth2.OAuthLoginHandler = object
    fake_oauth2._deserialize_state = lambda x: {}
    fake_oauth2._serialize_state = lambda x: ""

    fake_oauth_pkg = types.ModuleType("oauthenticator")
    fake_oauth_pkg.oauth2 = fake_oauth2
    fake_tornado = types.ModuleType("tornado")
    fake_tornado.web = types.SimpleNamespace(HTTPError=RuntimeError)

    monkeypatch.setitem(sys.modules, "oauthenticator", fake_oauth_pkg)
    monkeypatch.setitem(sys.modules, "oauthenticator.oauth2", fake_oauth2)
    monkeypatch.setitem(sys.modules, "tornado", fake_tornado)

    spec = importlib.util.spec_from_file_location("isc_auth_under_test", repo_root / "deploy/hub/isc_auth.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    authenticator = mod.IscCasAuthenticator()

    async def _allow_auth(username: str):
        assert username == "yikedeng"
        return (["platform-admin"], True, True, "")

    authenticator._platform_user_auth = _allow_auth
    res = asyncio.run(authenticator.refresh_user(types.SimpleNamespace(name="yikedeng")))
    assert res == {"name": "yikedeng", "groups": ["platform-admin"]}
    assert super_called is False

    async def _deny_auth(username: str):
        return ([], True, False, "not_in_scope")

    authenticator._platform_user_auth = _deny_auth
    assert asyncio.run(authenticator.refresh_user(types.SimpleNamespace(name="zhoumin"))) is False

