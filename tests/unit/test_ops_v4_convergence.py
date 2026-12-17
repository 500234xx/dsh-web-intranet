"""v4.2 统一资源库、编排路由、网关韧性、单令牌收敛与全量 ISC 治理单元测试。"""

from __future__ import annotations

import importlib
import io
import json
from pathlib import Path
import sys
import tarfile
import types

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import text

REPO_ROOT = Path(__file__).resolve().parents[2]
PLATFORM_DIR = REPO_ROOT / "deploy" / "platform"
if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))


@pytest.fixture()
def v4_platform(monkeypatch, tmp_path):
    db_file = tmp_path / "v4_platform.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "v4-svc-master-token")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "v4-session-secret-key-0123456789")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "v4-hub-api-token")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_SERVICE_PREFIX", "/services/platform/")
    monkeypatch.setenv("JUPYTERHUB_OAUTH_CALLBACK_URL", "/services/platform/oauth_callback")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://xiaoxin.cq.sgcc.test:31081")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-v4-litellm-key")
    monkeypatch.setenv(
        "LLM_MODELS",
        json.dumps(
            [
                {"id": "seed-fast", "name": "SeedFast", "upstream": "Qwen3-8B", "weight": 10},
                {"id": "seed-think", "name": "SeedThink", "upstream": "DeepSeek-R1", "weight": 10},
            ]
        ),
    )

    import app.main as main_mod
    from app.foundation import RoleStore

    importlib.reload(main_mod)
    with main_mod.engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS seen_users (username TEXT PRIMARY KEY, source TEXT, last_seen TEXT)"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS isc_bizorgs (bizorg_id TEXT PRIMARY KEY, bizorg_name TEXT, parent_bizorg_id TEXT, bizorg_type TEXT DEFAULT '', bizorg_code TEXT DEFAULT '', short_name TEXT DEFAULT '', bizorg_catlog TEXT DEFAULT '2', sort_no INTEGER DEFAULT 0, base_org_code TEXT DEFAULT '', bizorg_desc TEXT DEFAULT '', is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS isc_users (user_id TEXT PRIMARY KEY, login_name TEXT, real_name TEXT, user_status TEXT DEFAULT '1', bizorg_id TEXT DEFAULT '', position_name TEXT DEFAULT '', position_code TEXT DEFAULT '', duty TEXT DEFAULT '', employ_no TEXT DEFAULT '', base_org_id TEXT DEFAULT '', email TEXT DEFAULT '', mobile TEXT DEFAULT '', job TEXT DEFAULT '', is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS isc_user_orgs (user_id TEXT, bizorg_id TEXT, is_primary INTEGER DEFAULT 0, update_date TEXT DEFAULT '', PRIMARY KEY (user_id, bizorg_id))"))

    main_mod._seed_internal_roles()
    main_mod.catalog_store.seed_builtins()
    rs = RoleStore(main_mod.engine)
    rs.ensure()
    rs.grant("admin", "platform-admin")

    monkeypatch.setattr(main_mod, "_hub_user", lambda u: {"name": u} if u in ("admin", "alice") else None)
    monkeypatch.setattr(main_mod, "_is_admin", lambda u: u == "admin")
    monkeypatch.setattr(main_mod, "_check_enabled", lambda u: None)
    monkeypatch.setattr(main_mod, "_user_for_token", lambda tok: "alice" if tok == "inst-alice-tok" else None)

    litellm_models: list[dict] = []

    def fake_litellm(method, path, body=None, timeout=15):
        if path == "/model/info":
            return types.SimpleNamespace(status_code=200, text="{}", json=lambda: {"data": litellm_models})
        if path == "/model/new":
            litellm_models.append(
                {
                    "model_name": body["model_name"],
                    "litellm_params": body.get("litellm_params", {}),
                    "model_info": {"id": f"m-{len(litellm_models) + 1}"},
                }
            )
            return types.SimpleNamespace(status_code=200, text="{}", json=lambda: {"ok": True})
        if path == "/model/delete":
            mid = (body or {}).get("id")
            litellm_models[:] = [x for x in litellm_models if x["model_info"]["id"] != mid]
            return types.SimpleNamespace(status_code=200, text="{}", json=lambda: {"ok": True})
        return types.SimpleNamespace(status_code=200, text="{}", json=lambda: {"ok": True})

    monkeypatch.setattr(main_mod, "_litellm", fake_litellm)

    admin_cookie = main_mod.signer.dumps({"u": "admin"})
    return {
        "main": main_mod,
        "client": TestClient(main_mod.app),
        "admin_headers": {"Cookie": f"dsh-platform-session={admin_cookie}", "Origin": "https://xiaoxin.cq.sgcc.test:31081"},
        "litellm_models": litellm_models,
    }


def _make_mode_a_tgz(pkg: str, svc_name: str, version: str = "1.0.0") -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        pkg_json = json.dumps(
            {
                "name": pkg,
                "version": version,
                "dsh": {
                    "title": "样本协同应用",
                    "appKind": "business-app",
                    "backend": {"serviceName": svc_name, "port": 8000, "healthz": "/healthz"},
                },
            }
        ).encode("utf-8")
        for name, data in (
            ("package/package.json", pkg_json),
            ("package/client.js", b"export function activate() {}"),
            ("package/service/Dockerfile", b"FROM python:3.12-slim\n"),
        ):
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def test_auth_modes_no_bogus_bearer_query_params_and_multi_endpoints(v4_platform):
    client: TestClient = v4_platform["client"]
    main_mod = v4_platform["main"]
    adm = v4_platform["admin_headers"]
    from app.model_orchestrator import NO_BEARER_SENTINEL

    r_add = client.post(
        "/services/platform/api/admin/model-pool",
        headers=adm,
        json={
            "id": "nonstd-multi",
            "name": "非标多端点节点",
            "upstream": "custom-qwen",
            "protocol": "anthropic",
            "auth_mode": "query",
            "endpoints": [
                {"url": "http://10.88.1.1:8000/v1", "weight": 80},
                {"url": "http://10.88.1.2:8000/v1", "weight": 20},
            ],
            "headers": {"X-Vendor-Token": "sec-hdr"},
            "query_params": {"ak": "q123"},
            "default_body": {"top_p": 0.9},
        },
    )
    assert r_add.status_code == 200, r_add.text
    node = r_add.json()["model"]
    assert node["auth_mode"] == "query"
    assert node["protocol"] == "anthropic"
    assert len(node["endpoints"]) == 2

    raw_node = main_mod._pool()["nonstd-multi"]
    p0 = main_mod._litellm_params_for_node(raw_node, endpoint_url_override="http://10.88.1.1:8000/v1", weight_override=80)
    assert p0["api_key"] == NO_BEARER_SENTINEL
    assert "custom-header-auth" not in json.dumps(p0)
    assert p0["model"] == "anthropic/custom-qwen"
    assert "ak=q123" in p0["api_base"]
    assert p0["extra_query"] == {"ak": "q123"}
    assert p0["extra_body"] == {"top_p": 0.9}
    assert p0["extra_headers"] == {"X-Vendor-Token": "sec-hdr"}
    assert p0["weight"] == 80

    # Sync tier with multi-endpoint node expands both endpoints into LiteLLM
    v4_platform["litellm_models"].clear()
    err = main_mod._apply_tier_nodes("dsh-default", ["nonstd-multi"])
    assert err is None
    assert len(v4_platform["litellm_models"]) == 2
    weights = sorted(m["litellm_params"]["weight"] for m in v4_platform["litellm_models"])
    assert weights == [20, 80]


def test_reasoning_effort_strip_fallback_resilience_and_playground(v4_platform, monkeypatch):
    client: TestClient = v4_platform["client"]
    adm = v4_platform["admin_headers"]

    # 1. Gateway resilience GET/PUT + bounds check
    assert client.get("/services/platform/api/admin/gateway-resilience", headers=adm).status_code == 200
    r_put = client.put(
        "/services/platform/api/admin/gateway-resilience",
        headers=adm,
        json={"timeout_sec": 180, "num_retries": 3, "allowed_fails": 4, "cooldown_sec": 45},
    )
    assert r_put.status_code == 200, r_put.text
    assert r_put.json()["gateway_resilience"]["timeout_sec"] == 180
    assert client.put("/services/platform/api/admin/gateway-resilience", headers=adm, json={"timeout_sec": 1}).status_code == 400

    # 2. vision_ocr defaults to dsh-fast & migrates legacy dsh-vl -> dsh-fast
    r_slots = client.put(
        "/services/platform/api/admin/open-capability-bindings",
        headers=adm,
        json={"bindings": {"vision_ocr": {"target_type": "model_tier", "model_tier": "dsh-vl"}}},
    )
    assert r_slots.status_code == 200, r_slots.text
    ocr_slot = next(b for b in r_slots.json()["bindings"] if b["slot_id"] == "vision_ocr")
    assert ocr_slot["model_tier"] == "dsh-fast"

    # 3. /api/open/v1/llm/v1/chat/completions strips reasoning_effort on 400 retry & Playground returns reasoning_content
    calls: list[dict] = []

    class FakeLlmClient:
        async def post(self, url, content=None, json=None, headers=None, **kw):
            req_json = json if json is not None else globals()["json"].loads(content.decode("utf-8"))
            calls.append(dict(req_json or {}))
            if len(calls) == 1 and "reasoning_effort" in (req_json or {}):
                return types.SimpleNamespace(
                    status_code=400,
                    content=b"reasoning_effort unsupported",
                    text="reasoning_effort unsupported",
                    headers={"content-type": "application/json"},
                    json=lambda: {"error": "unsupported"},
                )
            payload = {
                "model": (req_json or {}).get("model", "dsh-default"),
                "choices": [{"message": {"content": "正式回复", "reasoning_content": "逐步思考链路"}}],
                "usage": {"total_tokens": 25},
            }
            raw_b = globals()["json"].dumps(payload).encode("utf-8")
            return types.SimpleNamespace(
                status_code=200,
                content=raw_b,
                text=raw_b.decode("utf-8"),
                headers={"content-type": "application/json"},
                json=lambda p=payload: p,
            )

    import app.open_gateway as og_mod

    monkeypatch.setattr(og_mod, "get_shared_async_client", lambda: FakeLlmClient())

    # Create ak-* key with llm scope
    r_ak = client.post("/services/platform/api/admin/automation-keys", headers=adm, json={"name": "test-caller", "scopes": ["llm"]})
    assert r_ak.status_code == 200, r_ak.text
    ak_tok = r_ak.json()["api_key"]

    r_chat = client.post(
        "/services/platform/api/open/v1/llm/v1/chat/completions",
        headers={"Authorization": f"Bearer {ak_tok}"},
        json={"model": "dsh-fast", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert r_chat.status_code == 200, r_chat.text
    assert calls[0].get("reasoning_effort") == "none"
    assert "reasoning_effort" not in calls[1]

    # Playground test
    class PgAsyncClient:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None, **kw):
            payload = {
                "model": "DeepSeek-R1",
                "choices": [{"message": {"content": "沙盒结论", "reasoning_content": "内部推理过程"}}],
                "usage": {"total_tokens": 12},
            }
            return types.SimpleNamespace(status_code=200, text="{}", json=lambda: payload)

    monkeypatch.setattr(httpx, "AsyncClient", PgAsyncClient)
    r_pg = client.post(
        "/services/platform/api/admin/model-tiers/dsh-default/test",
        headers=adm,
        json={"prompt": "请输出测试结论", "reasoning_effort": "high"},
    )
    assert r_pg.status_code == 200, r_pg.text
    assert r_pg.json()["ok"] is True
    assert r_pg.json()["reply"] == "沙盒结论"
    assert r_pg.json()["reasoning_content"] == "内部推理过程"


def test_resource_409_deletion_protection_and_ak_quotas(v4_platform):
    client: TestClient = v4_platform["client"]
    adm = v4_platform["admin_headers"]

    # Add pool node, bind to dsh-default, attempt DELETE -> 409 with referenced_by
    r_add = client.post(
        "/services/platform/api/admin/model-pool",
        headers=adm,
        json={"id": "bound-node", "name": "被引用节点", "upstream": "Qwen3-32B", "endpoint_url": "http://10.88.2.1:8000/v1"},
    )
    assert r_add.status_code == 200
    assert (
        client.post(
            "/services/platform/api/admin/model-tiers",
            headers=adm,
            json={"pool_routes": {"dsh-default": ["bound-node"]}, "primary_pool": "bound-node"},
        ).status_code
        == 200
    )

    r_del_409 = client.delete("/services/platform/api/admin/model-pool/bound-node", headers=adm)
    assert r_del_409.status_code == 409
    assert r_del_409.json()["referenced_by"]

    # Unbind then DELETE succeeds
    client.post(
        "/services/platform/api/admin/model-tiers",
        headers=adm,
        json={"pool_routes": {"dsh-default": ["seed-think"]}, "primary_pool": "seed-think"},
    )
    assert client.delete("/services/platform/api/admin/model-pool/bound-node", headers=adm).status_code == 200

    # Fresh default upstream_pool list only contains core doc (no unconfigured multi-in-one ghost cards)
    r_svcs = client.get("/services/platform/api/admin/open-services", headers=adm)
    assert r_svcs.status_code == 200
    svc_by_id = {s["id"]: s for s in r_svcs.json()["services"]}
    assert svc_by_id["doc"]["referenced_by"] == []
    for ghost_id in ("vision", "speech", "image", "embedding", "decision"):
        assert ghost_id not in svc_by_id

    # Custom OpenService referenced by vision_ocr -> 409 until unbound
    r_svc = client.post(
        "/services/platform/api/admin/open-services",
        headers=adm,
        json={"id": "custom-ocr", "title": "专用OCR", "urls": ["http://10.88.2.9:8090"]},
    )
    assert r_svc.status_code == 200
    client.put(
        "/services/platform/api/admin/open-capability-bindings",
        headers=adm,
        json={"bindings": {"vision_ocr": {"target_type": "service", "service_id": "custom-ocr", "path": "/ocr"}}},
    )
    r_svc_409 = client.delete("/services/platform/api/admin/open-services/custom-ocr", headers=adm)
    assert r_svc_409.status_code == 409
    assert r_svc_409.json()["referenced_by"]

    # ak-* key rpm_limit=1 returns 429 on 2nd request
    r_ak = client.post(
        "/services/platform/api/admin/automation-keys",
        headers=adm,
        json={"name": "rate-limited", "scopes": ["directory"], "rpm_limit": 1, "daily_limit": 5},
    )
    assert r_ak.status_code == 200, r_ak.text
    ak_tok = r_ak.json()["api_key"]
    assert client.get("/services/platform/api/open/v1/directory/presets", headers={"Authorization": f"Bearer {ak_tok}"}).status_code == 200
    assert client.get("/services/platform/api/open/v1/directory/presets", headers={"Authorization": f"Bearer {ak_tok}"}).status_code == 429


def test_single_token_managed_app_and_300s_streaming_proxy(v4_platform, monkeypatch):
    client: TestClient = v4_platform["client"]
    adm = v4_platform["admin_headers"]
    main_mod = v4_platform["main"]

    import app.catalog as cat_mod

    deployed_payloads: list[dict] = []
    reconfig_payloads: list[dict] = []
    litellm_key_calls: list[str] = []

    monkeypatch.setenv("DSH_GUARDIAN_URL", "http://hub:8091")
    monkeypatch.setenv("MARKET_BOT_PASSWORD", "test-bot-pw")
    monkeypatch.setattr(cat_mod, "_httpx_put_compat", lambda *a, **kw: types.SimpleNamespace(status_code=201, text="ok"))
    monkeypatch.setattr(cat_mod, "_httpx_request_compat", lambda *a, **kw: types.SimpleNamespace(status_code=200, text="ok"))

    orig_real_async = httpx.AsyncClient

    async def _mock_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/apps/deploy"):
            deployed_payloads.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"ok": True})
        if url.endswith("/apps/reconfigure"):
            reconfig_payloads.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"ok": True})
        if "/key/generate" in url:
            litellm_key_calls.append(url)
            return httpx.Response(200, json={"key": "should-never-be-called"})
        if url == "http://dsh-app-sample-v4:8000/healthz":
            return httpx.Response(200, json={"ok": True})
        if url == "http://dsh-app-sample-v4:8000/api/stream":
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=b"data: chunk1\n\ndata: chunk2\n\n")
        return httpx.Response(404, json={"error": url})

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: orig_real_async(transport=httpx.MockTransport(_mock_handler), timeout=kw.get("timeout", 10.0)),
    )

    tgz = _make_mode_a_tgz("dsh-web-sample-v4", "sample-v4")
    r_pub = client.post("/services/platform/api/admin/catalog?filename=dsh-web-sample-v4.tgz", headers=adm, content=tgz)
    assert r_pub.status_code == 200, r_pub.text
    assert litellm_key_calls == []
    assert len(deployed_payloads) == 1
    env_sent = deployed_payloads[0]["env"]
    assert env_sent["DSH_LLM_BASE_URL"].endswith("/api/open/v1/llm/v1")
    assert env_sent["DSH_LLM_API_KEY"] == env_sent["DSH_SERVICE_TOKEN"]

    # Update proxy_timeout_sec & verify streaming proxy
    r_rt = client.put(
        "/services/platform/api/admin/apps/sample-v4/runtime-config",
        headers=adm,
        json={"default_model_tier": "dsh-fast", "mem_limit": "2g", "cpu_limit": 2, "proxy_timeout_sec": 360},
    )
    assert r_rt.status_code == 200, r_rt.text
    assert r_rt.json()["runtime_config"]["proxy_timeout_sec"] == 360
    assert reconfig_payloads[-1]["env"]["DSH_LLM_API_KEY"] == env_sent["DSH_SERVICE_TOKEN"]

    main_mod.access_store.set_policy("admin", mode="all")
    # 管理员与普通员工遵循同等能力可见性策略：未获授权前直访 assigned 托管应用必须返回 403
    assert client.get("/services/platform/apps/sample-v4/api/stream", headers=adm).status_code == 403
    r_acl = client.patch(
        "/services/platform/api/admin/catalog/dsh-web-sample-v4",
        headers=adm,
        json={"visibility_mode": "assigned", "usernames": ["admin"]},
    )
    assert r_acl.status_code == 200, r_acl.text
    r_stream = client.get("/services/platform/apps/sample-v4/api/stream", headers=adm)
    assert r_stream.status_code == 200
    assert b"chunk1" in r_stream.content and b"chunk2" in r_stream.content


def test_full_isc_manual_override_grants_delete_and_cleanup_non_isc(v4_platform, monkeypatch):
    client: TestClient = v4_platform["client"]
    adm = v4_platform["admin_headers"]
    main_mod = v4_platform["main"]
    from app.foundation import IscSyncStore, directory_snapshot

    monkeypatch.setattr(main_mod, "stop_and_kick_hub_user", lambda u, **kw: {"kicked": True, "warnings": []})

    # 1. Create/update user with full ISC fields + zero password persistence
    r_mu = client.post(
        "/services/platform/api/admin/idp/manual-user",
        headers=adm,
        json={
            "login_name": "zhaoliu",
            "real_name": "赵六",
            "user_id": "isc-uid-666",
            "company_name": "国网重庆公司",
            "dept_name": "数字化部",
            "bizorg_ids": ["org-a", "org-b"],
            "employ_no": "E666",
            "position_name": "专责",
            "position_code": "POS_666",
            "duty": "系统管理",
            "job": "高工",
            "mobile": "13900006666",
            "email": "zhaoliu@cq.sgcc.com",
            "user_status": "1",
            "source": "isc",
            "allowed": True,
        },
    )
    assert r_mu.status_code == 200, r_mu.text

    # Subsequent ISC sync with empty strings must preserve manual_override fields
    idp_svc = IscSyncStore(main_mod.engine)
    idp_svc.apply(
        "syncUser",
        [
            {
                "USER_ID": "isc-uid-666",
                "LOGIN_NAME": "zhaoliu",
                "REAL_NAME": "赵六",
                "EMPLOY_NO": "",
                "POSITION_NAME": "",
                "MOBILE": "",
                "USER_STATUS": "1",
                "IS_DELETED": "0",
                "UPDATE_DATE": "2026-12-08T00:00:00Z",
            }
        ],
    )
    snap = directory_snapshot(main_mod.engine)
    zl = next(u for u in snap["users"] if u["username"] == "zhaoliu")
    assert zl["employ_no"] == "E666"
    assert zl["position_code"] == "POS_666"
    assert zl["mobile"] == "13900006666"
    assert zl["manual_override"] is True

    # 2. Local test user creation & bidirectional PUT /grants & cleanup-non-isc
    client.post(
        "/services/platform/api/admin/idp/manual-user",
        headers=adm,
        json={"login_name": "temp_tester", "real_name": "测试员", "allowed": True},
    )
    main_mod.catalog_store.upsert_item(
        "admin",
        item="dsh-app-demo-grant",
        category="app",
        kind="plugin",
        title="授权样本",
        version="1.0.0",
        visibility_mode="public",
        default_enabled=True,
        spec={"appKind": "business-app"},
    )
    r_gr = client.put(
        "/services/platform/api/admin/catalog/dsh-app-demo-grant/grants",
        headers=adm,
        json={"usernames": ["zhaoliu", "temp_tester"], "visibility_mode": "assigned"},
    )
    assert r_gr.status_code == 200, r_gr.text
    assert set(r_gr.json()["usernames"]) == {"zhaoliu", "temp_tester"}

    # Dry-run cleanup lists temp_tester, keeps zhaoliu (source=isc) & admin
    r_dry = client.post("/services/platform/api/admin/users/cleanup-non-isc", headers=adm, json={"dry_run": True})
    assert r_dry.status_code == 200, r_dry.text
    c_names = [c["username"] for c in r_dry.json()["candidates"]]
    assert "temp_tester" in c_names
    assert "zhaoliu" not in c_names and "admin" not in c_names

    # Execute cleanup
    r_exec = client.post("/services/platform/api/admin/users/cleanup-non-isc", headers=adm, json={"dry_run": False})
    assert r_exec.status_code == 200, r_exec.text
    assert "temp_tester" in r_exec.json()["deleted"]

    # Deleting admin must be refused (400)
    assert client.delete("/services/platform/api/admin/users/admin", headers=adm).status_code == 400


def test_v43_env_seed_pool_edit_delete_tombstone_and_restore(v4_platform):
    client: TestClient = v4_platform["client"]
    adm = v4_platform["admin_headers"]

    # 1. Edit .env seed model (`seed-think`) online via PUT
    r_upd = client.put(
        "/services/platform/api/admin/model-pool/seed-think",
        headers=adm,
        json={
            "name": "DeepSeek-R1-Pro",
            "upstream": "deepseek-r1-2505",
            "weight": 25,
            "endpoint_url": "http://10.10.0.18:8000/v1",
            "protocol": "openai",
            "auth_mode": "bearer",
            "api_key": "sk-seed-think-override",
        },
    )
    assert r_upd.status_code == 200, r_upd.text
    upd_model = r_upd.json()["model"]
    assert upd_model["name"] == "DeepSeek-R1-Pro"
    assert upd_model["weight"] == 25

    tiers_data = client.get("/services/platform/api/admin/model-tiers", headers=adm).json()
    pool_by_id = {p["id"]: p for p in tiers_data["pool"]}
    assert pool_by_id["seed-think"]["name"] == "DeepSeek-R1-Pro"
    assert pool_by_id["seed-think"]["upstream"] == "deepseek-r1-2505"
    assert pool_by_id["seed-think"]["weight"] == 25

    # 2. Delete unreferenced seed model (`seed-think`) -> 200 & tombstone keeps it out of pool
    r_del_ok = client.delete("/services/platform/api/admin/model-pool/seed-think", headers=adm)
    assert r_del_ok.status_code == 200, r_del_ok.text
    assert r_del_ok.json().get("ok") is True

    pool_after_del = {p["id"] for p in client.get("/services/platform/api/admin/model-tiers", headers=adm).json()["pool"]}
    assert "seed-think" not in pool_after_del
    assert "seed-fast" in pool_after_del

    # 3. Last remaining pool node (`seed-fast`) is protected from deletion (409 tier reference / 400 min-1 guard)
    r_del_last = client.delete("/services/platform/api/admin/model-pool/seed-fast", headers=adm)
    assert r_del_last.status_code in (400, 409), r_del_last.text

    # 4. Re-adding a previously deleted seed id clears tombstone cleanly
    r_readd = client.post(
        "/services/platform/api/admin/model-pool",
        headers=adm,
        json={
            "id": "seed-think",
            "name": "SeedThink-Restored",
            "upstream": "deepseek-r1-restored",
            "endpoint_url": "http://10.10.0.19:8000/v1",
            "protocol": "openai",
            "auth_mode": "none",
            "weight": 15,
        },
    )
    assert r_readd.status_code == 200, r_readd.text
    pool_after_add = {p["id"]: p for p in client.get("/services/platform/api/admin/model-tiers", headers=adm).json()["pool"]}
    assert pool_after_add["seed-think"]["name"] == "SeedThink-Restored"
    assert pool_after_add["seed-think"]["weight"] == 15

    # 5. Deleting a node referenced by an explicit tier route must return 409, then 200 once unbound
    r_bind_think = client.post(
        "/services/platform/api/admin/model-tiers",
        headers=adm,
        json={"pool_routes": {"dsh-default": ["seed-think"]}, "primary_pool": "seed-think"},
    )
    assert r_bind_think.status_code == 200, r_bind_think.text
    r_del_ref = client.delete("/services/platform/api/admin/model-pool/seed-think", headers=adm)
    assert r_del_ref.status_code == 409, r_del_ref.text

    r_rebind = client.post(
        "/services/platform/api/admin/model-tiers",
        headers=adm,
        json={"pool_routes": {"dsh-default": ["seed-fast"]}, "primary_pool": "seed-fast"},
    )
    assert r_rebind.status_code == 200, r_rebind.text
    assert client.delete("/services/platform/api/admin/model-pool/seed-think", headers=adm).status_code == 200


def test_v43_ops_ui_hygiene_and_unnumbered_ia():
    ops_dir = REPO_ROOT / "deploy" / "platform" / "app" / "ops_ui"
    index_html = (ops_dir / "index.html").read_text(encoding="utf-8")
    core_js = (ops_dir / "core.js").read_text(encoding="utf-8")
    ops_css = (ops_dir / "ops.css").read_text(encoding="utf-8")
    comp_css = (REPO_ROOT / "deploy" / "instance" / "ui-kit" / "src" / "components.css").read_text(encoding="utf-8")
    external_js = (ops_dir / "panels" / "external.js").read_text(encoding="utf-8")
    models_js = (ops_dir / "panels" / "models.js").read_text(encoding="utf-8")
    catalog_js = (ops_dir / "panels" / "catalog.js").read_text(encoding="utf-8")
    users_js = (ops_dir / "panels" / "users.js").read_text(encoding="utf-8")
    monitoring_js = (ops_dir / "panels" / "monitoring.js").read_text(encoding="utf-8")

    for label in ("运行总览", "服务与模型", "路由与编排", "能力目录", "人员与权限", "操作审计", "运维与安全"):
        assert label in index_html
        assert f"title: '{label}'" in core_js
    for numbered in ("1. 服务", "2. 路由", "3. 能力", "4. 人员", "5. 操作", "6. 运维"):
        assert numbered not in index_html

    assert ".q-count[hidden]" in comp_css
    assert "select.q-input" in comp_css and "select.q-input" in ops_css
    assert ".q-field__label" in ops_css and "min-height: 20px" in ops_css
    assert ".ops-shell [hidden]" in ops_css and "margin-bottom: 0;" in ops_css
    assert "data-res-type" in external_js and "ops-zero-details" in external_js
    assert "syncSubTabHash" in external_js
    assert "data-orch-tab" in models_js and 'class="q-textarea" id="pg-prompt"' in models_js
    assert "q-seg__item" in models_js and "q-seg__btn" not in models_js
    assert "data-tier-node=" not in models_js
    assert 'name="fast_mode_ptc_default"' not in models_js
    assert "ak-subjects-input" not in models_js
    assert "acl-users-inp" not in catalog_js
    assert "(login_name)" not in users_js and "(company_name)" not in users_js
    assert "btn-diag-sys-ann" not in monitoring_js


def test_v44_model_full_url_per_instance_keys_and_probe(v4_platform, monkeypatch):
    """v4.4: 完整推理 URL 原样直连、每行实例独立 Key 脱敏/保留、以及逐实例 max_tokens=1 探活（零 /models 调用）。"""
    client: TestClient = v4_platform["client"]
    adm = v4_platform["admin_headers"]

    r_add = client.post(
        "/services/platform/api/admin/model-pool",
        headers=adm,
        json={
            "id": "qwen-lb-v44",
            "name": "Qwen3-多实例负载均衡",
            "upstream": "Qwen3-32B",
            "protocol": "openai",
            "auth_mode": "bearer",
            "api_key": "global-fallback-secret",
            "endpoints": [
                {"url": "http://10.88.1.10:8000/v1/chat/completions", "weight": 8, "api_key": "inst-secret-a"},
                {"url": "http://10.88.1.11:8000/custom/chat", "weight": 2, "api_key": "inst-secret-b"},
            ],
            "contextWindow": 128000,
        },
    )
    assert r_add.status_code == 200, r_add.text
    added = r_add.json()["model"]
    assert added["has_api_key"] is True
    assert len(added["endpoints"]) == 2
    assert all(ep["has_api_key"] is True and "api_key" not in ep for ep in added["endpoints"])

    # Put with ****** preserves per-instance secret keys without clobbering
    r_put = client.put(
        "/services/platform/api/admin/model-pool/qwen-lb-v44",
        headers=adm,
        json={
            "name": "Qwen3-多实例负载均衡",
            "upstream": "Qwen3-32B",
            "protocol": "openai",
            "auth_mode": "bearer",
            "api_key": "******",
            "endpoints": [
                {"url": "http://10.88.1.10:8000/v1/chat/completions", "weight": 7, "api_key": "******"},
                {"url": "http://10.88.1.11:8000/custom/chat", "weight": 3, "api_key": "******"},
            ],
        },
    )
    assert r_put.status_code == 200, r_put.text
    assert all(ep["has_api_key"] is True for ep in r_put.json()["model"]["endpoints"])

    seen_calls: list[dict] = []
    orig_async_client = httpx.AsyncClient

    async def _probe_handler(request: httpx.Request) -> httpx.Response:
        seen_calls.append(
            {
                "method": request.method,
                "url": str(request.url),
                "auth": request.headers.get("authorization", ""),
                "body": json.loads(request.content.decode("utf-8")) if request.content else {},
            }
        )
        return httpx.Response(200, json={"id": "chat-1", "choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: orig_async_client(transport=httpx.MockTransport(_probe_handler), timeout=kw.get("timeout", 10.0)),
    )

    r_probe = client.post(
        "/services/platform/api/admin/model-pool/probe",
        headers=adm,
        json={
            "model_id": "qwen-lb-v44",
            "upstream": "Qwen3-32B",
            "protocol": "openai",
            "auth_mode": "bearer",
            "api_key": "******",
            "endpoints": [
                {"url": "http://10.88.1.10:8000/v1/chat/completions", "weight": 7, "api_key": "******"},
                {"url": "http://10.88.1.11:8000/custom/chat", "weight": 3, "api_key": "******"},
            ],
        },
    )
    assert r_probe.status_code == 200, r_probe.text
    pd = r_probe.json()
    assert pd["ok"] is True and pd["healthy_count"] == 2
    assert len(seen_calls) == 2
    assert all(c["method"] == "POST" and not c["url"].endswith("/models") for c in seen_calls)
    assert seen_calls[0]["url"] == "http://10.88.1.10:8000/v1/chat/completions"
    assert seen_calls[0]["auth"] == "Bearer inst-secret-a"
    assert seen_calls[0]["body"]["max_tokens"] == 1
    assert seen_calls[1]["url"] == "http://10.88.1.11:8000/custom/chat"
    assert seen_calls[1]["auth"] == "Bearer inst-secret-b"
    assert seen_calls[1]["body"]["max_tokens"] == 1


def test_v44_native_jev_system_one_verbatim_and_routing(v4_platform, monkeypatch):
    """v4.4: TypeSafe Jev (/v1/systemone) 原样地址调用、criteria 字典校验、以及前置路由 noul 概率解析。"""
    client: TestClient = v4_platform["client"]
    adm = v4_platform["admin_headers"]
    from app.model_orchestrator import evaluate_system_one_route

    r_svc = client.post(
        "/services/platform/api/admin/open-services",
        headers=adm,
        json={
            "id": "decision",
            "adapter": "system_one",
            "instances": [{"url": "http://10.88.2.20:8080/v1/systemone", "weight": 10, "api_key": "jev-token-1"}],
            "auth_mode": "bearer",
        },
    )
    assert r_svc.status_code == 200, r_svc.text

    jev_calls: list[dict] = []

    class FakeJevClient:
        async def post(self, url, json=None, headers=None, **kw):
            jev_calls.append({"url": url, "json": json, "auth": (headers or {}).get("Authorization", "")})
            return types.SimpleNamespace(
                status_code=200,
                text='{"answers":{"route_domain":{"type":"choice","choice":"supervision","confidence":0.95}}}',
                json=lambda: {"answers": {"route_domain": {"type": "choice", "choice": "supervision", "confidence": 0.95}}},
            )

    import app.open_gateway as og_mod

    monkeypatch.setattr(og_mod, "get_shared_async_client", lambda: FakeJevClient())

    r_eval = client.post(
        "/services/platform/api/open/v1/decision/evaluate",
        headers=adm,
        json={
            "state": {"user_prompt": "南岸区供电所督办整改进度"},
            "questions": {
                "route_domain": {
                    "type": "choice",
                    "instructions": "判定业务域",
                    "criteria": {"supervision": "督办", "general": "通用"},
                }
            },
        },
    )
    assert r_eval.status_code == 200, r_eval.text
    assert len(jev_calls) == 1
    assert jev_calls[0]["url"] == "http://10.88.2.20:8080/v1/systemone"
    assert jev_calls[0]["auth"] == "Bearer jev-token-1"
    assert r_eval.json()["answers"]["route_domain"]["choice"] == "supervision"

    # System-One router noul extraction supports nested dict {"type": "noul", "noul": 0.91}
    import asyncio

    async def _mock_dec_pool(reg, defn, *, state, questions, timeout_sec=0.25):
        q_key = next(iter(questions.keys()))
        assert questions[q_key]["type"] == "noul"
        return 200, {"answers": {q_key: {"type": "noul", "noul": 0.91}}, "ms": 14}

    res = asyncio.run(
        evaluate_system_one_route(
            router_cfg={"enabled": True, "provider_mode": "decision_service", "source_tiers": ["dsh-fast"], "target_tier": "dsh-default", "threshold": 0.65},
            requested_tier="dsh-fast",
            user_text="请全面对比近三年电网故障缺陷台账并推导根因",
            registry=v4_platform["main"].open_capability_registry,
            evaluate_decision_pool_fn=_mock_dec_pool,
            pool_map={},
            normalize_api_base_fn=lambda u: u,
            llm_gateway_url="",
            llm_gateway_key="",
        )
    )
    assert res["triggered"] is True
    assert res["resolved_tier"] == "dsh-default"
    assert abs(res["score"] - 0.91) < 1e-6


def test_v44_mcp_debugger_and_skill_frontmatter_autotitle(v4_platform, monkeypatch):
    """v4.4: Skill SKILL.md YAML frontmatter 免填标题自动抽取 + 开放服务转 MCP 进程内 tools/list 与 tools/call 调试。"""
    client: TestClient = v4_platform["client"]
    adm = v4_platform["admin_headers"]

    r_skill = client.post(
        "/services/platform/api/admin/catalog/visual",
        headers=adm,
        json={
            "category": "skill",
            "title": "",
            "description": "",
            "skill_md": "---\nname: grid-check-v44\ndescription: 自动解析电网巡检规范描述\n---\n\n# 巡检规则\n按设备等级核查。\n",
        },
    )
    assert r_skill.status_code == 200, r_skill.text
    sk = r_skill.json()["item"]
    assert sk["title"] == "grid-check-v44"
    assert sk["description"] == "自动解析电网巡检规范描述"

    r_svc = client.post(
        "/services/platform/api/admin/open-services",
        headers=adm,
        json={
            "id": "ping-svc",
            "title": "探活服务",
            "urls": ["http://10.88.9.10:9000"],
            "endpoints": [
                {
                    "method": "POST",
                    "path": "/v1/ping",
                    "operation_id": "ping_check",
                    "summary": "健康探活",
                    "request_body_schema": {
                        "type": "object",
                        "properties": {"echo": {"type": "string", "description": "回显内容"}},
                    },
                }
            ],
            "expose_as_plugin": True,
        },
    )
    assert r_svc.status_code == 200, r_svc.text

    r_list = client.post(
        "/services/platform/api/admin/catalog/test-mcp",
        headers=adm,
        json={"item": "open-svc-ping-svc"},
    )
    assert r_list.status_code == 200, r_list.text
    tools = r_list.json()["tools"]
    assert len(tools) == 1
    assert tools[0]["name"] == "ping-svc__ping_check"
    assert isinstance(tools[0].get("inputSchema"), dict)

    orig_async_client = httpx.AsyncClient

    def _mock_ping_handler(req: httpx.Request) -> httpx.Response:
        body_obj = json.loads(req.content.decode("utf-8")) if req.content else {}
        return httpx.Response(200, json={"echoed": body_obj.get("echo", ""), "ok": True})

    import app.open_gateway as og_mod

    shared_mock_cli = orig_async_client(transport=httpx.MockTransport(_mock_ping_handler))
    monkeypatch.setattr(og_mod, "get_shared_async_client", lambda: shared_mock_cli)

    r_call = client.post(
        "/services/platform/api/admin/catalog/test-mcp",
        headers=adm,
        json={
            "item": "open-svc-ping-svc",
            "call_tool": {"name": "ping-svc__ping_check", "arguments": {"echo": "hello-mcp"}},
        },
    )
    assert r_call.status_code == 200, r_call.text
    d_call = r_call.json()
    assert d_call["ok"] is True
    assert "hello-mcp" in d_call["call_result"]["content"][0]["text"]


def test_v44_ops_ui_convergence_and_audit_invariant():
    """v4.4: 验证原生单层调试台、3-tab 编排、MCP 三模式、以及 audit.js 零改动不变式。"""
    ops_dir = REPO_ROOT / "deploy" / "platform" / "app" / "ops_ui"
    core_js = (ops_dir / "core.js").read_text(encoding="utf-8")
    ext_js = (ops_dir / "panels" / "external.js").read_text(encoding="utf-8")
    models_js = (ops_dir / "panels" / "models.js").read_text(encoding="utf-8")
    catalog_js = (ops_dir / "panels" / "catalog.js").read_text(encoding="utf-8")
    index_html = (ops_dir / "index.html").read_text(encoding="utf-8")

    arch_md = (REPO_ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")

    assert "20261209a" in index_html and "20261208e" not in index_html and "20261208f" not in index_html
    assert "ops-api-client-iframe" not in core_js and "/api/admin/api-client/frame" not in core_js
    assert "openModelDebugDrawer" in core_js and "openJevDebugDrawer" in core_js and "openHttpDebugDrawer" in core_js

    assert "PROVIDER_PRESETS" not in ext_js and "discovered-models-checklist" not in ext_js
    assert "pool-query-editor" not in ext_js and "svc-query-editor" not in ext_js
    assert "model-instances-editor" in ext_js and "svc-instances-editor" in ext_js
    assert "vision-mode-box" in ext_js and "data-to-mcp-svc=" in ext_js
    assert "'open_service'" not in ext_js and '"open_service"' not in ext_js
    assert "能力槽" not in ext_js and "ext-slots-btn" not in ext_js and "openCapabilityBindingsModal" not in ext_js
    assert "标准能力槽绑定" not in arch_md

    assert 'data-orch-tab="slots"' not in models_js and "orch-cap-bindings-wrap" not in models_js
    assert "system-one-jev-card" in models_js and "openJevDebugDrawer" in models_js

    assert "vis-users-inp" not in catalog_js and "data-vis-user-cb" not in catalog_js
    assert "ops-mcp-onboarding-drawer" in catalog_js and "ops-mcp-debug-drawer" in catalog_js
    assert "parseMcpServersJsonText" in catalog_js and "parseSkillMarkdownMeta" in catalog_js


def test_v45_catalog_standards_true_unpublish_and_service_linkage(v4_platform):
    """v4.5: 核心 3 项保护、内置能力真下架不复活、标准 Skill/MCP 契约与服务双向联动。"""
    import base64
    import io
    import zipfile

    client: TestClient = v4_platform["client"]
    adm = v4_platform["admin_headers"]
    catalog_store = v4_platform["main"].catalog_store

    # 1) 核心 3 项受保护不可下架
    for core_id in ("preset-standard", "dsh-univer-office", "skill-platform-help"):
        r_core = client.delete(f"/services/platform/api/admin/catalog/{core_id}", headers=adm)
        assert r_core.status_code == 400, (core_id, r_core.text)

    # 2) 其他内置项真下架，且 seed_builtins() 不会复活
    for bi_id in ("mcp-fetch", "skill-chart-report", "dsh-kill-ai-slop", "preset-cordis"):
        r_del = client.delete(f"/services/platform/api/admin/catalog/{bi_id}", headers=adm)
        assert r_del.status_code == 200, (bi_id, r_del.text)

    catalog_store.seed_builtins()
    live_ids = {it["item"] for it in client.get("/services/platform/api/admin/catalog", headers=adm).json()["items"]}
    for bi_id in ("mcp-fetch", "skill-chart-report", "dsh-kill-ai-slop", "preset-cordis"):
        assert bi_id not in live_ids

    # 重新上架可清除墓碑并恢复可见
    r_reup = client.post(
        "/services/platform/api/admin/catalog/visual",
        headers=adm,
        json={
            "category": "skill",
            "item": "dsh-kill-ai-slop",
            "title": "去 AI 味审稿规范",
            "description": "重新引入",
            "skill_md": "# 去 AI 味\n",
        },
    )
    assert r_reup.status_code == 200, r_reup.text
    assert any(it["item"] == "dsh-kill-ai-slop" for it in client.get("/services/platform/api/admin/catalog", headers=adm).json()["items"])

    # 3) 标准 stdio MCP 接入 + env 敏感键掩码 + 危险变量拦截
    r_bad_env = client.post(
        "/services/platform/api/admin/catalog/visual",
        headers=adm,
        json={
            "category": "mcp",
            "transport": "stdio",
            "title": "危险变量探测",
            "command": "node",
            "args": ["-e", "1"],
            "env": {"LD_PRELOAD": "/tmp/evil.so"},
        },
    )
    assert r_bad_env.status_code == 400

    r_stdio = client.post(
        "/services/platform/api/admin/catalog/visual",
        headers=adm,
        json={
            "category": "mcp",
            "transport": "stdio",
            "title": "知识图谱记忆",
            "description": "stdio 标准 MCP",
            "command": "npx",
            "args": ["-y", "@modelcontextprotocol/server-memory"],
            "env": {"API_TOKEN": "sec-stdio-123456", "LOG_LEVEL": "info"},
        },
    )
    assert r_stdio.status_code == 200, r_stdio.text
    stdio_item = r_stdio.json()["item"]
    stdio_id = stdio_item["item"]
    assert stdio_item["spec"]["mcp"]["env"]["API_TOKEN"] == "******"
    assert stdio_item["spec"]["mcp"]["env"]["LOG_LEVEL"] == "info"

    # 编辑保存 ****** 保留原密钥
    r_stdio_edit = client.post(
        "/services/platform/api/admin/catalog/visual",
        headers=adm,
        json={
            "category": "mcp",
            "item": stdio_id,
            "transport": "stdio",
            "title": "知识图谱记忆 v2",
            "description": "stdio 标准 MCP",
            "command": "npx",
            "args": ["-y", "@modelcontextprotocol/server-memory"],
            "env": {"API_TOKEN": "******", "LOG_LEVEL": "debug"},
        },
    )
    assert r_stdio_edit.status_code == 200, r_stdio_edit.text
    raw_row = catalog_store.get_item(stdio_id)
    assert raw_row["spec"]["mcp"]["env"]["API_TOKEN"] == "sec-stdio-123456"
    assert raw_row["spec"]["mcp"]["env"]["LOG_LEVEL"] == "debug"

    # 4) 标准 Skill .zip 导出与再导入闭环
    r_zip = client.get("/services/platform/api/admin/catalog/skill-pdf-toolkit/export-skill", headers=adm)
    assert r_zip.status_code == 200, r_zip.text
    assert "application/zip" in r_zip.headers.get("content-type", "")
    with zipfile.ZipFile(io.BytesIO(r_zip.content)) as zf:
        names = zf.namelist()
        assert any(n.endswith("SKILL.md") for n in names), names

    r_reimp = client.post(
        "/services/platform/api/admin/catalog/visual",
        headers=adm,
        json={
            "category": "skill",
            "title": "PDF 导出包重导测试",
            "archive_b64": base64.b64encode(r_zip.content).decode("ascii"),
            "filename": "skill-pdf-toolkit.zip",
        },
    )
    assert r_reimp.status_code == 200, r_reimp.text
    assert r_reimp.json()["item"]["spec"]["skill_md"]

    # 5) 选项 A 双向联动：基础引擎 linked_capabilities + 409 删除拦截 + open-svc 下架自动关闭 expose_as_plugin
    assert (
        client.post(
            "/services/platform/api/admin/open-services",
            headers=adm,
            json={"id": "speech", "title": "语音识别服务", "urls": ["http://10.88.9.19:8020/v1/audio/transcriptions"]},
        ).status_code
        == 200
    )
    r_svcs = client.get("/services/platform/api/admin/open-services", headers=adm)
    assert r_svcs.status_code == 200
    svcs_by_id = {s["id"]: s for s in r_svcs.json()["services"]}
    speech_linked = {c["item"] for c in svcs_by_id["speech"].get("linked_capabilities", [])}
    assert "skill-multimodal-studio" in speech_linked
    doc_linked = {c["item"] for c in svcs_by_id["doc"].get("linked_capabilities", [])}
    assert {"skill-pdf-toolkit", "dsh-univer-office"}.issubset(doc_linked)

    r_csvc = client.post(
        "/services/platform/api/admin/open-services",
        headers=adm,
        json={
            "id": "svc-link-test",
            "title": "联动测试服务",
            "urls": ["http://10.88.9.20:8080"],
            "endpoints": [{"method": "GET", "path": "/health", "operation_id": "health", "summary": "探活"}],
            "expose_as_plugin": True,
        },
    )
    assert r_csvc.status_code == 200, r_csvc.text

    r_dep_preset = client.post(
        "/services/platform/api/admin/catalog/visual",
        headers=adm,
        json={
            "category": "preset",
            "item": "preset-link-test",
            "title": "联动专员",
            "description": "依赖测试服务",
            "systemPrompt": "仅用于测试服务依赖拦截。",
            "required_services": ["svc-link-test"],
        },
    )
    assert r_dep_preset.status_code == 200, r_dep_preset.text

    # 被其他目录项依赖时，禁止删除该 HTTP 服务
    r_del_blocked = client.delete("/services/platform/api/admin/open-services/svc-link-test", headers=adm)
    assert r_del_blocked.status_code == 409, r_del_blocked.text

    # 下架衍生 open-svc-svc-link-test 后，自动关闭原服务的 expose_as_plugin
    r_del_mcp = client.delete("/services/platform/api/admin/catalog/open-svc-svc-link-test", headers=adm)
    assert r_del_mcp.status_code == 200, r_del_mcp.text
    r_svcs_after = client.get("/services/platform/api/admin/open-services", headers=adm)
    svc_after = next(s for s in r_svcs_after.json()["services"] if s["id"] == "svc-link-test")
    assert svc_after["expose_as_plugin"] is False

    # 6) 前端静态契约断言
    ops_dir = REPO_ROOT / "deploy" / "platform" / "app" / "ops_ui"
    cat_js = (ops_dir / "panels" / "catalog.js").read_text(encoding="utf-8")
    ext_js = (ops_dir / "panels" / "external.js").read_text(encoding="utf-8")
    assert "标准进程包 (.tgz)" not in cat_js
    assert 'data-mcp-mode="stdio"' in cat_js
    assert "export-skill" in cat_js
    assert "data-jump-svc" in cat_js
    assert "配置与展陈" in cat_js
    assert "data-jump-cat-item" in ext_js
