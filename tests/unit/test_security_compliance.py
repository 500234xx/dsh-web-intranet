"""十大安全合规边界与 /ops 全局可观测性专项单测套件。"""

from __future__ import annotations

import base64
import importlib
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
    monkeypatch.setenv("DSH_ONLYOFFICE_INTERNAL_URL", "http://onlyoffice:80")
    monkeypatch.setenv("DSH_GUARDIAN_URL", "http://hub:8082")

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
        ("GET", "/services/platform/api/library/spaces"),
        ("GET", "/services/platform/api/admin/overview"),
        ("GET", "/services/platform/api/admin/users"),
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
        ("POST", "/services/platform/api/admin/model-swap", {}),
        ("PUT", "/services/platform/api/admin/egress-mode", {"mode": "open"}),
        ("POST", "/services/platform/api/admin/egress-whitelist", {"target": "evil.com", "rule_type": "allow"}),
        ("GET", "/services/platform/api/admin/audit", None),
        ("GET", "/services/platform/api/admin/audit/frames/99999.png", None),
        ("GET", "/services/platform/api/admin/library/spaces-summary", None),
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
            json={"visibility_mode": "orgs", "org_ids": ["o1"], "default_enabled": True},
        ).status_code
        == 200
    )
    # 新建信通专属数字员工授权给 o1
    r_vis = tc.post(
        "/services/platform/api/admin/catalog/visual",
        headers=adm_h,
        json={
            "category": "preset",
            "slug": "xt-only-emp",
            "title": "信通专属调度员",
            "systemPrompt": "仅服务信通分公司",
            "visibility_mode": "orgs",
            "org_ids": ["o1"],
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

    wr_team = tc.post("/services/platform/api/library/spaces", headers=wr_h, json={"name": "信通安监专项库"}).json()["space"]
    wr_doc = tc.post(
        "/services/platform/api/library/docs",
        headers=wr_h,
        json={"space_id": wr_team["id"], "title": "内部隐患清单", "ext": ".md", "content_text": "机密隐患A"},
    ).json()["doc"]
    assert tc.get(f"/services/platform/api/library/docs?space_id={wr_team['id']}", headers=cx_h).status_code == 403
    assert tc.get(f"/services/platform/api/library/docs/{wr_doc['id']}", headers=cx_h).status_code == 403
    assert tc.get(f"/services/platform/api/library/docs/{wr_doc['id']}/raw", headers=cx_h).status_code == 403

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

    # 管理员的容器实例令牌访问网关只读接口时，X-DSH-Is-Admin 也必须降权为 0（防容器脚本借管理员身份越权）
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
            ("POST", "/services/platform/api/library/spaces", {"name": "inst-sp"}),
            ("POST", "/services/platform/api/library/docs", {"space_id": wr_team["id"], "title": "x", "ext": ".md"}),
            ("PUT", "/services/platform/api/me/vault/isc", {"isc_username": "u", "isc_password": "p"}),
            ("GET", "/services/platform/api/me/vault/isc", None),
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

    # 6.5 保留核心服务名（platform / hub / supervision / onlyoffice / verdaccio / egress-proxy / model-gateway）禁止覆盖
    for reserved in ("platform", "hub", "supervision", "onlyoffice", "verdaccio", "egress-proxy", "model-gateway"):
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
        json={"workshop_item_id": ws_id, "target_scope": "dept"},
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

    # 7.4 ISC 自动登录凭据保险箱对浏览器端永远只回显已保存状态，不回显密码
    assert (
        tc.put(
            "/services/platform/api/me/vault/isc",
            headers=wr_h,
            json={"isc_username": "wangrui", "password": "MySuperSecretIscPassword!"},
        ).status_code
        == 200
    )
    r_vault = tc.get("/services/platform/api/me/vault/isc", headers=wr_h)
    assert "MySuperSecretIscPassword!" not in r_vault.text
    assert r_vault.json()["configured"] is True

    # 7.5 OnlyOffice 回调防 SSRF：利用合法 cb_sig 注入内网 platform 或元数据 URL 必须返回 403
    spaces = tc.get("/services/platform/api/library/spaces", headers=wr_h).json()["spaces"]
    p_sp = next(s for s in spaces if s["kind"] == "personal")
    doc_id = tc.post(
        "/services/platform/api/library/docs",
        headers=wr_h,
        json={"space_id": p_sp["id"], "title": "ssrf测试", "ext": ".docx"},
    ).json()["doc"]["id"]
    cb_url = tc.get(f"/services/platform/api/library/docs/{doc_id}/onlyoffice-config", headers=wr_h).json()["config"][
        "editorConfig"
    ]["callbackUrl"]
    cb_path = cb_url.split("https://dsh.500234.cn", 1)[-1]
    for evil_url in (
        "http://platform:8000/api/idp/directory",
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
    ):
        r_cb = tc.post(cb_path, json={"status": 2, "url": evil_url})
        assert r_cb.status_code == 403, f"SSRF callback {evil_url} must be 403, got {r_cb.status_code}"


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

    # 核验 isc_auth.py 对 enabled=False 的阻断契约
    isc_auth_src = (Path(__file__).resolve().parents[2] / "deploy/hub/isc_auth.py").read_text(encoding="utf-8")
    assert 'payload.get("enabled", True)' in isc_auth_src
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

    # 9b. 管理员在联网访问控制页执行「测试连通性」被白名单拦截时，自动同步写入 egress_blocked 拦截审计记录
    assert tc.put("/services/platform/api/admin/egress-mode", headers=adm_h, json={"mode": "whitelist"}).status_code == 200
    r_test_blk = tc.post(
        "/services/platform/api/admin/egress-test",
        headers=adm_h,
        json={"url": "https://blocked-test-portal.example/news"},
    )
    assert r_test_blk.status_code == 200
    assert r_test_blk.json()["allowed"] is False
    assert r_test_blk.json()["host"] == "blocked-test-portal.example"
    evs_after = tc.get("/services/platform/api/admin/audit?action=egress_blocked&limit=10", headers=adm_h).json()["events"]
    assert any(e["target"] == "blocked-test-portal.example" for e in evs_after)


def test_10_platform_access_policy_dual_gate_mcp_demo_and_shanghai_time(sec_platform, monkeypatch):
    """验证平台使用准入控制（自动默认 scoped:o1+waibuce、管理员永不锁死、双层 403 拦截、缩窄范围停在线实例）、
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

    # 2. 存在 o1（信息通信分公司）且未显式配库行时，自动初始化并持久化 scoped: o1 + waibuce
    with main_mod.engine.begin() as conn:
        conn.execute(text("DELETE FROM platform_config WHERE key = 'platform_access_policy'"))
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

    r_pol = tc.get("/services/platform/api/admin/access-policy", headers=adm_h)
    assert r_pol.status_code == 200
    pol = r_pol.json()["policy"]
    assert pol["mode"] == "scoped"
    assert pol["org_ids"] == ["o1"]
    assert pol["usernames"] == ["waibuce"]
    # 4 人中：dengjunlin(管理员+o9)、wangrui(o4<=o1)、waibuce(白名单) 共 3 人获准，星河公司 chengxiao(o21) 未获准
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
        json={"mode": "scoped", "org_ids": ["o1"], "usernames": []},
    )
    assert r_narrow.status_code == 200
    assert "waibuce" in r_narrow.json()["stopped"]
    assert "/users/waibuce/server" in hub_deletes
    assert "/users/waibuce" in hub_deletes
    assert "/users/dengjunlin/server" not in hub_deletes
    assert "/users/wangrui/server" not in hub_deletes

    # 即使极端清空 org_ids=[] 且 usernames=[]，管理员 dengjunlin 依旧保底放行
    r_empty_scope = tc.put(
        "/services/platform/api/admin/access-policy",
        headers=adm_h,
        json={"mode": "scoped", "org_ids": [], "usernames": []},
    )
    assert r_empty_scope.status_code == 200
    assert tc.get("/services/platform/api/whoami", headers=adm_h).status_code == 200
    assert tc.get("/services/platform/api/idp/user_groups/dengjunlin", headers=svc_h).json()["platform_allowed"] is True
    aud_pol = tc.get("/services/platform/api/admin/audit?action=access_policy_update&limit=5", headers=adm_h).json()["events"]
    assert len(aud_pol) >= 2

    # 5. 内置演示连接器 POST /mcp-demo 鉴权与 JSON-RPC 2.0 全链路验证
    assert tc.post("/mcp-demo", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}).status_code == 401
    assert (
        tc.post(
            "/mcp-demo",
            headers={"Authorization": "Bearer wrong-token"},
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
        ).status_code
        == 401
    )
    demo_h = {"Authorization": "Bearer demo-secret-2026"}
    r_init = tc.post("/mcp-demo", headers=demo_h, json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert r_init.status_code == 200 and r_init.json()["result"]["serverInfo"]["name"] == "mcp-intranet-demo"
    assert (
        tc.post("/mcp-demo", headers=demo_h, json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code
        == 202
    )
    r_tools = tc.post("/mcp-demo", headers=demo_h, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    tool_names = [t["name"] for t in r_tools.json()["result"]["tools"]]
    assert tool_names == ["query_meeting_rooms", "query_duty_schedule"]
    r_call = tc.post(
        "/mcp-demo",
        headers=demo_h,
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "query_meeting_rooms", "arguments": {"min_capacity": 20}},
        },
    )
    assert r_call.status_code == 200 and r_call.json()["result"]["isError"] is False
    assert "综合楼 302 第一会议室" in r_call.json()["result"]["content"][0]["text"]
    assert main_mod.egress_store.is_url_allowed("http://platform:8000/mcp-demo")[0] is True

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
    assert "平台准入范围" in users_js
    assert "ops-global-health-pill" in index_html
    assert "flattenOrgTree" in cat_js
