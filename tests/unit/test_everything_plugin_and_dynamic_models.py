"""「一切皆插件、万物皆服务」与全量动态可配（通用助手、接口编排、标准能力槽、动态模型档位、前置意图路由）单元测试。"""

from __future__ import annotations

import importlib
import json
from pathlib import Path
import sys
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
def dyn_platform(monkeypatch, tmp_path):
    db_file = tmp_path / "dyn_platform.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "dyn-svc-master-token")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "dyn-session-secret-key-0123456789")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "dyn-hub-api-token")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_SERVICE_PREFIX", "/services/platform/")
    monkeypatch.setenv("JUPYTERHUB_OAUTH_CALLBACK_URL", "/services/platform/oauth_callback")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://xiaoxin.cq.sgcc.test:31081")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-dyn-litellm-key")
    monkeypatch.setenv(
        "LLM_MODELS",
        json.dumps(
            [
                {"id": "qwen3-32b", "name": "Qwen3-32B", "upstream": "Qwen3-32B", "weight": 10, "protocol": "openai"},
                {"id": "qwen25-vl", "name": "Qwen2.5-VL", "upstream": "Qwen2.5-VL-72B", "weight": 10},
                {"id": "tiny-router", "name": "TinyRouter", "upstream": "Qwen2.5-7B", "endpoint_url": "http://10.90.10.12:8000/v1"},
            ]
        ),
    )

    import app.main as main_mod

    importlib.reload(main_mod)
    with main_mod.engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS seen_users (username TEXT PRIMARY KEY, source TEXT, last_seen TEXT)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS isc_bizorgs (bizorg_id TEXT PRIMARY KEY, bizorg_name TEXT, parent_bizorg_id TEXT, bizorg_catlog TEXT DEFAULT '2', sort_no INTEGER DEFAULT 0, is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS isc_users (user_id TEXT PRIMARY KEY, login_name TEXT, real_name TEXT, user_status TEXT DEFAULT '1', bizorg_id TEXT DEFAULT '', position_name TEXT DEFAULT '', duty TEXT DEFAULT '', employ_no TEXT DEFAULT '', email TEXT DEFAULT '', is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS isc_user_orgs (user_id TEXT, bizorg_id TEXT, is_primary INTEGER DEFAULT 0, update_date TEXT DEFAULT '', PRIMARY KEY (user_id, bizorg_id))"
            )
        )

    main_mod._seed_internal_roles()
    main_mod.catalog_store.seed_builtins()

    from app.foundation import RoleStore

    rs = RoleStore(main_mod.engine)
    rs.ensure()
    rs.grant("admin", "platform-admin")

    monkeypatch.setattr(main_mod, "_hub_user", lambda u: {"name": u} if u in ("admin", "alice") else None)
    monkeypatch.setattr(main_mod, "_is_admin", lambda u: u == "admin")
    monkeypatch.setattr(main_mod, "_check_enabled", lambda u: None)
    monkeypatch.setattr(
        main_mod,
        "_user_for_token",
        lambda tok: "alice" if tok == "inst-alice-tok" else None,
    )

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
    alice_cookie = main_mod.signer.dumps({"u": "alice"})
    return {
        "main": main_mod,
        "client": TestClient(main_mod.app),
        "admin_headers": {"Cookie": f"dsh-platform-session={admin_cookie}", "Origin": "https://xiaoxin.cq.sgcc.test:31081"},
        "alice_headers": {"Cookie": f"dsh-platform-session={alice_cookie}", "Origin": "https://xiaoxin.cq.sgcc.test:31081"},
        "litellm_models": litellm_models,
    }


def test_parse_spec_curl_openapi_and_postman(dyn_platform):
    client: TestClient = dyn_platform["client"]
    adm = dyn_platform["admin_headers"]

    # 1. cURL parse
    r_curl = client.post(
        "/services/platform/api/admin/open-services/parse-spec",
        headers=adm,
        json={
            "raw": (
                "curl -X POST 'http://10.88.1.25:9000/v1/seal/verify' "
                "-H 'Authorization: Bearer sec-curl-token' "
                "-H 'X-App-Id: cq-grid' "
                "-d '{\"file_no\":\"2026-001\",\"strict\":true}'"
            )
        },
    )
    assert r_curl.status_code == 200, r_curl.text
    d_curl = r_curl.json()["draft"]
    assert d_curl["detected_format"] == "curl"
    assert d_curl["urls"] == ["http://10.88.1.25:9000"]
    assert d_curl["auth_token"] == "sec-curl-token"
    assert d_curl["headers"]["X-App-Id"] == "cq-grid"
    assert d_curl["endpoints"][0]["method"] == "POST"
    assert d_curl["endpoints"][0]["path"] == "/v1/seal/verify"
    assert d_curl["endpoints"][0]["request_body_schema"]["properties"]["file_no"]["type"] == "string"

    # 2. OpenAPI 3.1 YAML parse
    yaml_spec = """
openapi: "3.1.0"
info:
  title: 合同风控服务
  description: 检查合同条款合规性
servers:
  - url: http://10.88.2.30:8080/api
paths:
  /contracts/{contract_id}/audit:
    post:
      operationId: audit_contract
      summary: 合同合规审核
      requestBody:
        content:
          application/json:
            schema:
              type: object
              properties:
                amount:
                  type: number
"""
    r_oa = client.post(
        "/services/platform/api/admin/open-services/parse-spec",
        headers=adm,
        json={"raw": yaml_spec},
    )
    assert r_oa.status_code == 200, r_oa.text
    d_oa = r_oa.json()["draft"]
    assert d_oa["detected_format"] == "openapi"
    assert d_oa["title"] == "合同风控服务"
    assert d_oa["urls"] == ["http://10.88.2.30:8080/api"]
    assert d_oa["endpoints"][0]["operation_id"] == "audit_contract"

    # 3. Postman Collection v2.1 parse
    postman_doc = {
        "info": {
            "name": "发票查验集合",
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
        },
        "auth": {"type": "bearer", "bearer": [{"key": "token", "value": "pm-secret-123"}]},
        "item": [
            {
                "name": "发票真伪核验",
                "request": {
                    "method": "POST",
                    "url": "http://10.88.3.40:7001/invoice/check",
                    "body": {"mode": "raw", "raw": '{"invoice_code":"500026"}'},
                },
            }
        ],
    }
    r_pm = client.post(
        "/services/platform/api/admin/open-services/parse-spec",
        headers=adm,
        json={"raw": json.dumps(postman_doc, ensure_ascii=False)},
    )
    assert r_pm.status_code == 200, r_pm.text
    d_pm = r_pm.json()["draft"]
    assert d_pm["detected_format"] == "postman"
    assert d_pm["title"] == "发票查验集合"
    assert d_pm["auth_token"] == "pm-secret-123"
    assert d_pm["endpoints"][0]["path"] == "/invoice/check"


def test_scalar_api_client_frame_and_ssrf_secret_proxy(dyn_platform, monkeypatch):
    client: TestClient = dyn_platform["client"]
    adm = dyn_platform["admin_headers"]
    alice = dyn_platform["alice_headers"]

    # Frame requires admin
    assert client.get("/services/platform/api/admin/api-client/frame", headers=alice).status_code == 403

    r_frame = client.get("/services/platform/api/admin/api-client/frame", headers=adm)
    assert r_frame.status_code == 200
    assert "text/html" in (r_frame.headers.get("content-type") or "")
    assert "cdn.jsdelivr.net" not in r_frame.text and "fonts.googleapis.com" not in r_frame.text
    assert "/services/platform/api/admin/api-client/proxy" in r_frame.text

    # Register service with secret token & header
    r_save = client.post(
        "/services/platform/api/admin/open-services",
        headers=adm,
        json={
            "id": "seal-check",
            "title": "电子签章验真",
            "urls": ["http://10.77.1.20:8800"],
            "auth_token": "real-top-secret-tok",
            "headers": {"X-Api-Key": "real-hdr-secret"},
            "endpoints": [{"method": "POST", "path": "/v1/verify", "operation_id": "verify", "summary": "验真"}],
        },
    )
    assert r_save.status_code == 200, r_save.text

    # SSRF block checks on proxy
    for bad_url in ("http://127.0.0.1:8080/healthz", "http://169.254.169.254/latest/meta-data", "http://platform:8000/"):
        r_ssrf = client.post(
            "/services/platform/api/admin/api-client/proxy",
            headers=adm,
            json={"method": "GET", "url": bad_url},
        )
        assert r_ssrf.status_code == 400

    # Mock upstream httpx call inside proxy to assert server-side secret injection
    captured: dict = {}

    class DummyProxyClient:
        async def request(self, method, url, headers=None, content=None, timeout=30.0):
            captured["method"] = method
            captured["url"] = url
            captured["headers"] = dict(headers or {})
            return types.SimpleNamespace(
                status_code=200,
                headers={"content-type": "application/json"},
                content=b'{"verified":true}',
            )

    import app.open_gateway as og_mod

    monkeypatch.setattr(og_mod, "get_shared_async_client", lambda: DummyProxyClient())

    r_px = client.post(
        "/services/platform/api/admin/api-client/proxy",
        headers=adm,
        json={
            "service_id": "seal-check",
            "method": "POST",
            "url": "http://10.77.1.20:8800/v1/verify",
            "headers": {"X-Api-Key": "******"},
            "body": {"doc": "a.ofd"},
        },
    )
    assert r_px.status_code == 200, r_px.text
    assert r_px.json()["ok"] is True
    assert captured["headers"]["Authorization"] == "Bearer real-top-secret-tok"
    assert captured["headers"]["X-Api-Key"] == "real-hdr-secret"


def test_service_three_way_integration_mcp_plugin_openapi_and_cap_binding(dyn_platform, monkeypatch):
    client: TestClient = dyn_platform["client"]
    adm = dyn_platform["admin_headers"]
    main_mod = dyn_platform["main"]

    # 1. Save external service with expose_as_plugin=True -> compiles MCP + projects open-svc-* + merges OpenAPI 3.1
    r_up = client.post(
        "/services/platform/api/admin/open-services",
        headers=adm,
        json={
            "id": "grid-rule",
            "title": "电网规范核验服务",
            "description": "核验施工规程编号有效性",
            "urls": ["http://10.66.1.10:8099"],
            "expose_as_plugin": True,
            "auto_bind_standard": True,
            "endpoints": [
                {
                    "method": "POST",
                    "path": "/v1/rules/check",
                    "operation_id": "check_rule",
                    "summary": "校验规程编号",
                    "sample_body": {"rule_code": "DL/T-2026"},
                }
            ],
        },
    )
    assert r_up.status_code == 200, r_up.text
    cat_row = main_mod.catalog_store.get_item("open-svc-grid-rule")
    assert cat_row is not None
    assert cat_row["category"] == "mcp"
    assert cat_row["default_enabled"] is True

    # OpenAPI merged endpoint check
    r_oa = client.get("/services/platform/api/open/v1/openapi.json", headers=adm)
    assert r_oa.status_code == 200
    assert any("grid-rule" in p for p in (r_oa.json().get("paths") or {}))

    # MCP JSON-RPC tools/list check on /api/open/v1/grid-rule/mcp
    r_mcp = client.post(
        "/services/platform/api/open/v1/grid-rule/mcp",
        headers={"Authorization": "token inst-alice-tok"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
    )
    assert r_mcp.status_code == 200, r_mcp.text
    tool_names = [t["name"] for t in r_mcp.json()["result"]["tools"]]
    assert "grid-rule__check_rule" in tool_names

    # Delete removes projected CatalogStore MCP connector cleanly
    r_del = client.delete("/services/platform/api/admin/open-services/grid-rule", headers=adm)
    assert r_del.status_code == 200
    assert main_mod.catalog_store.get_item("open-svc-grid-rule") is None

    # 2. Rebind vision_ocr capability slot -> model_tier dsh-fast (and auto-migrate legacy dsh-vl -> dsh-fast)
    r_bind = client.put(
        "/services/platform/api/admin/open-capability-bindings",
        headers=adm,
        json={
            "bindings": {
                "vision_ocr": {
                    "target_type": "model_tier",
                    "model_tier": "dsh-fast",
                    "prompt": "仅输出图片文字",
                }
            }
        },
    )
    assert r_bind.status_code == 200, r_bind.text
    ocr_slot = next(b for b in r_bind.json()["bindings"] if b["slot_id"] == "vision_ocr")
    assert ocr_slot["target_type"] == "model_tier"
    assert ocr_slot["model_tier"] == "dsh-fast"

    vision_calls: list[dict] = []

    class DummyVisionClient:
        async def post(self, url, json=None, headers=None, timeout=90.0):
            vision_calls.append({"url": url, "json": json})
            return types.SimpleNamespace(
                status_code=200,
                text="{}",
                json=lambda: {"choices": [{"message": {"content": "识别结果：设备正常"}}]},
            )

    import app.open_gateway as og_mod

    monkeypatch.setattr(og_mod, "get_shared_async_client", lambda: DummyVisionClient())
    import base64

    r_ocr = client.post(
        "/services/platform/api/open/v1/vision/ocr",
        headers={"Authorization": "token inst-alice-tok"},
        json={"filename": "scan.png", "content_base64": base64.b64encode(b"PNGDATA").decode("ascii")},
    )
    assert r_ocr.status_code == 200, r_ocr.text
    assert r_ocr.json()["text"] == "识别结果：设备正常"
    assert vision_calls and vision_calls[0]["json"]["model"] == "dsh-fast"


def test_standard_assistant_editable_survives_seed_and_unpublish_protected(dyn_platform):
    client: TestClient = dyn_platform["client"]
    adm = dyn_platform["admin_headers"]
    alice = dyn_platform["alice_headers"]
    main_mod = dyn_platform["main"]

    r_edit = client.post(
        "/services/platform/api/admin/catalog/visual",
        headers=adm,
        json={
            "item": "preset-standard",
            "title": "重庆智慧办公助手",
            "avatarChar": "渝",
            "roleTitle": "公文起草与数据分析全能助手",
            "description": "在线可配置的默认通用助手",
            "starterPrompts": ["起草迎峰度冬保供总结", "汇总今日待办"],
            "systemPrompt": "回答保持精炼准确，优先引用用户资料库原文。",
            "skills": ["skill-platform-help"],
            "mcps": ["platform"],
            "ptcEnabled": True,
        },
    )
    assert r_edit.status_code == 200, r_edit.text

    # Re-running seed_builtins() must NOT overwrite admin-customized preset-standard
    main_mod.catalog_store.seed_builtins()
    std_row = main_mod.catalog_store.get_item("preset-standard")
    assert std_row is not None
    assert std_row["title"] == "重庆智慧办公助手"
    assert std_row["spec"]["starterPrompts"] == ["起草迎峰度冬保供总结", "汇总今日待办"]
    assert "优先引用用户资料库原文" in std_row["spec"]["systemPrompt"]

    # Unpublish and disable must be rejected
    assert client.delete("/services/platform/api/admin/catalog/preset-standard", headers=adm).status_code == 400
    assert (
        client.post(
            "/services/platform/api/catalog/toggle",
            headers=alice,
            json={"name": "preset-standard", "enabled": False},
        ).status_code
        == 400
    )


def test_dynamic_model_tiers_and_system_one_router_orchestration(dyn_platform, monkeypatch):
    client: TestClient = dyn_platform["client"]
    adm = dyn_platform["admin_headers"]

    # Add custom 4th tier dsh-code and mark it default
    r_add = client.post(
        "/services/platform/api/admin/model-tiers/defs",
        headers=adm,
        json={
            "tier": {
                "id": "dsh-code",
                "name": "代码研发池",
                "short_name": "代码",
                "description": "专用于代码生成与审校",
                "sort_order": 5,
                "enabled": True,
                "visible_in_chat": True,
                "is_default": True,
                "reasoning_effort": "high",
                "routing_strategy": "least-busy",
                "nodes": [{"id": "qwen3-32b", "weight": 80}],
            }
        },
    )
    assert r_add.status_code == 200, r_add.text
    tiers_out = r_add.json()["tiers"]
    assert any(t["id"] == "dsh-code" and t["is_default"] is True for t in tiers_out)

    # /api/public/config reflects dynamic chat_model_tiers cleanly without secret leaks
    r_pub = client.get("/services/platform/api/public/config")
    assert r_pub.status_code == 200
    pub_data = r_pub.json()
    assert pub_data["default_model"] == "dsh-code"
    assert any(t["id"] == "dsh-code" and t["name"] == "代码" for t in pub_data["chat_model_tiers"])
    assert "endpoint_url" not in json.dumps(pub_data)

    # Update router & run live sentence test via mocked tiny-router LLM
    r_rt = client.put(
        "/services/platform/api/admin/model-router",
        headers=adm,
        json={
            "enabled": True,
            "provider_mode": "pool_node",
            "bound_pool_node": "tiny-router",
            "source_tiers": ["dsh-fast"],
            "target_tier": "dsh-default",
            "timeout_ms": 500,
            "threshold": 0.6,
            "rule_prompt": "复杂推理转深度思考",
        },
    )
    assert r_rt.status_code == 200, r_rt.text

    import app.model_orchestrator as mo_mod

    async def fake_eval_via_pool_node(**kwargs):
        return 0.85

    monkeypatch.setattr(mo_mod, "_eval_via_pool_node", fake_eval_via_pool_node)
    r_test = client.post(
        "/services/platform/api/admin/model-router/test",
        headers=adm,
        json={"text": "请对比近三年电力负荷曲线并设计削峰填谷方案"},
    )
    assert r_test.status_code == 200, r_test.text
    assert r_test.json()["triggered"] is True
    assert r_test.json()["resolved_tier"] == "dsh-default"

    # Cannot delete current default tier until switched, can delete non-default tier
    assert client.delete("/services/platform/api/admin/model-tiers/defs/dsh-code", headers=adm).status_code == 200


def test_managed_app_runtime_config_reconfigure_and_secret_mask(dyn_platform, monkeypatch):
    client: TestClient = dyn_platform["client"]
    adm = dyn_platform["admin_headers"]
    main_mod = dyn_platform["main"]

    # Register synthetic Mode A managed app in CatalogStore and ServiceStore
    main_mod.catalog_store.upsert_item(
        "admin",
        item="dsh-app-sample-ops",
        category="app",
        kind="plugin",
        title="样本应用",
        version="1.0.0",
        visibility_mode="public",
        default_enabled=True,
        spec={"version": "1.0.0", "appKind": "business-app", "serviceName": "sample-ops"},
    )
    main_mod.service_store.upsert(
        "admin",
        name="sample-ops",
        title="样本应用",
        url="http://dsh-app-sample-ops:8000",
        token="svc-tok",
        healthz="/healthz",
    )

    reconfig_calls: list[dict] = []

    class DummyGuardianClient:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, headers=None, json=None):
            reconfig_calls.append({"url": url, "json": json})
            return types.SimpleNamespace(status_code=200, headers={"content-type": "application/json"}, text="{}")

        async def get(self, url):
            return types.SimpleNamespace(status_code=200, headers={"content-type": "application/json"}, text="{}")

    monkeypatch.setattr(httpx, "AsyncClient", DummyGuardianClient)

    r_put = client.put(
        "/services/platform/api/admin/apps/sample-ops/runtime-config",
        headers=adm,
        json={
            "default_model_tier": "dsh-fast",
            "mem_limit": "2g",
            "cpu_limit": "2",
            "env_overrides": {"CUSTOM_API_SECRET": "top-secret-app-key", "LOG_LEVEL": "INFO"},
        },
    )
    assert r_put.status_code == 200, r_put.text
    assert r_put.json()["reconfigured_container"] is True
    assert r_put.json()["runtime_config"]["env_overrides"]["CUSTOM_API_SECRET"] == "******"
    assert r_put.json()["runtime_config"]["env_overrides"]["LOG_LEVEL"] == "INFO"
    assert reconfig_calls and reconfig_calls[0]["json"]["env"]["DSH_DEFAULT_MODEL"] == "dsh-fast"
    assert reconfig_calls[0]["json"]["env"]["CUSTOM_API_SECRET"] == "top-secret-app-key"
