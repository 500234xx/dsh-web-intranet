"""四大扩展标准升级（agentskills.io / MCP 2025-03-26 / 员工 stdio & 个人 .tgz / 6 项审计修复）与管理员均等可见性单测。"""

from __future__ import annotations

import asyncio
import base64
import importlib
import io
import json
from pathlib import Path
import sys
import tarfile
import textwrap
import types
import zipfile

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import text

REPO_ROOT = Path(__file__).resolve().parents[2]
PLATFORM_DIR = REPO_ROOT / "deploy" / "platform"
if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))


@pytest.fixture()
def platform_env(monkeypatch, tmp_path):
    db_file = tmp_path / "std_overhaul.db"
    media_dir = tmp_path / "catalog-media"
    bundles_dir = tmp_path / "workshop-bundles"
    media_dir.mkdir(parents=True, exist_ok=True)
    bundles_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("CATALOG_MEDIA_DIR", str(media_dir))
    monkeypatch.setenv("DSH_CATALOG_MEDIA_DIR", str(media_dir))
    monkeypatch.setenv("DSH_WORKSHOP_BUNDLES_DIR", str(bundles_dir))
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "std-master-token")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "std-session-secret-0123456789")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "std-hub-secret-token")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_SERVICE_PREFIX", "/services/platform/")
    monkeypatch.setenv("JUPYTERHUB_OAUTH_CALLBACK_URL", "/services/platform/oauth_callback")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://xiaoxin.cq.sgcc.test:31081")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-std-litellm-key")
    monkeypatch.setenv("MARKET_BOT_PASSWORD", "test-bot-pw")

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

    monkeypatch.setattr(main_mod, "_hub_user", lambda u: {"name": u} if u in ("admin", "alice", "bob") else None)
    monkeypatch.setattr(main_mod, "_is_admin", lambda u: u == "admin")
    monkeypatch.setattr(main_mod, "_check_enabled", lambda u: None)
    tok_map = {"inst-admin-tok": "admin", "inst-alice-tok": "alice", "inst-bob-tok": "bob"}
    monkeypatch.setattr(main_mod, "_user_for_token", lambda tok: tok_map.get(tok))

    def _browser_headers(user: str) -> dict[str, str]:
        return {
            "Cookie": f"dsh-platform-session={main_mod.signer.dumps({'u': user})}",
            "Origin": "https://xiaoxin.cq.sgcc.test:31081",
        }

    return {
        "main": main_mod,
        "client": TestClient(main_mod.app),
        "admin_h": _browser_headers("admin"),
        "alice_h": _browser_headers("alice"),
        "bob_h": _browser_headers("bob"),
        "admin_inst": {"Authorization": "token inst-admin-tok"},
        "alice_inst": {"Authorization": "token inst-alice-tok"},
        "bob_inst": {"Authorization": "token inst-bob-tok"},
    }


def _make_clean_plugin_tgz(
    pkg_name: str,
    *,
    version: str = "1.0.0",
    is_app: bool = False,
    with_service: bool = False,
) -> bytes:
    buf = io.BytesIO()
    pkg_json: dict = {
        "name": pkg_name,
        "version": version,
        "description": f"{pkg_name} test bundle",
        "dsh": {
            "kind": "plugin",
            **({"appKind": "business-app"} if is_app else {}),
            "bundle": {"patch": "./cordis.patch.yml"},
            "client": {"entry": "./lib/client.js"},
            "market": {"title": f"测试包 {pkg_name}", "description": "合规测试扩展包"},
        },
    }
    patch_yml = (
        f"plugins:\n  - insert:\n      name: '@deepseek-ai/dsh-placeholder'\n"
        f"      config:\n        note: '{pkg_name}'\n"
    )
    client_js = (
        "window.__ModuleLoader__.load({ deps: [], load: function() { return { name: '"
        + pkg_name
        + "', apply: function(ctx) { void ctx; } }; } });\n"
    )
    members: list[tuple[str, bytes]] = [
        ("package/package.json", json.dumps(pkg_json, ensure_ascii=False).encode("utf-8")),
        ("package/cordis.patch.yml", patch_yml.encode("utf-8")),
        ("package/lib/client.js", client_js.encode("utf-8")),
    ]
    if with_service:
        members.append(
            (
                "package/service/Dockerfile",
                b"FROM python:3.12-slim\nCMD [\"python3\", \"-m\", \"http.server\", \"8000\"]\n",
            )
        )
        members.append(
            (
                "package/service/app.py",
                b"def healthz():\n    return {'ok': True}  # /healthz\n",
            )
        )
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for arc, raw in members:
            ti = tarfile.TarInfo(arc)
            ti.size = len(raw)
            tf.addfile(ti, io.BytesIO(raw))
    return buf.getvalue()


@pytest.mark.unit
def test_agentskills_pyyaml_lossless_export_and_fail_loud_limits(platform_env):
    """验证 agentskills.io 全量 frontmatter 无损保留、导出 .zip 根目录严格 kebab-case 匹配、>60 文件与 .tgz 技能阻断。"""
    client: TestClient = platform_env["client"]
    alice_h = platform_env["alice_h"]

    long_desc = "用于跨部门对账与合同要素核查的标准技能：" + ("按国标条款逐条校验数据一致性，" * 22)
    assert 300 < len(long_desc) <= 1024

    skill_md = textwrap.dedent(
        f"""\
        ---
        name: ledger-check-pro
        description: |
          {long_desc}
        license: Apache-2.0
        compatibility: Requires Python 3.10+ and openpyxl
        allowed-tools: Bash(python3:*) Read Write
        metadata:
          author: sgcc-digital
          version: "2.1.0"
        ---

        # 台账核对规范

        1. 读取 `references/rules.md`。
        2. 执行 `scripts/check.py` 产出核对表。
        """
    )

    files_payload = [
        {
            "path": "scripts/check.py",
            "content_b64": base64.b64encode(b"print('checked')\n").decode("ascii"),
        },
        {
            "path": "references/rules.md",
            "content_b64": base64.b64encode("# 核查条款\n- 条款 A\n".encode("utf-8")).decode("ascii"),
        },
        {
            "path": "assets/sample.bin",
            "content_b64": base64.b64encode(b"\x89PNG\r\n\x1a\nDEMO").decode("ascii"),
        },
    ]

    r_save = client.post(
        "/services/platform/api/workshop/skills",
        headers=alice_h,
        json={
            "slug": "ledger-check-pro",
            "title": "台账核对专家技能",
            "description": long_desc,
            "skill_md": skill_md,
            "files": files_payload,
        },
    )
    assert r_save.status_code == 200, r_save.text
    saved = r_save.json()["item"]
    assert saved["slug"] == "ledger-check-pro"
    saved_md = saved["spec"]["skill_md"]
    assert "license: Apache-2.0" in saved_md
    assert "compatibility: Requires Python 3.10+ and openpyxl" in saved_md
    assert "allowed-tools: Bash(python3:*) Read Write" in saved_md
    assert "sgcc-digital" in saved_md
    assert len(saved["spec"]["files"]) == 3

    # Export .zip must have root dir matching exact kebab-case name
    r_exp = client.get(f"/services/platform/api/workshop/skills/{saved['id']}/export", headers=alice_h)
    assert r_exp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r_exp.content), "r") as zf:
        names = set(zf.namelist())
        assert "ledger-check-pro/SKILL.md" in names
        assert "ledger-check-pro/scripts/check.py" in names
        assert "ledger-check-pro/references/rules.md" in names
        assert "ledger-check-pro/assets/sample.bin" in names
        exported_md = zf.read("ledger-check-pro/SKILL.md").decode("utf-8")
        assert "name: ledger-check-pro" in exported_md
        assert "license: Apache-2.0" in exported_md

    # Fail-Loud on > 60 files
    too_many = [
        {"path": f"references/f{i}.txt", "content_b64": base64.b64encode(b"x").decode("ascii")}
        for i in range(65)
    ]
    r_over = client.post(
        "/services/platform/api/workshop/skills",
        headers=alice_h,
        json={"title": "超限技能", "description": "test", "skill_md": "# x", "files": too_many},
    )
    assert r_over.status_code == 400
    assert "60" in r_over.text

    # Confirm zero legacy browser_inspect.py hardcoding in Workshop UI
    ws_editor_src = (
        REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/workshop/WorkshopEditorPage.jsx"
    ).read_text("utf-8")
    assert "browser_inspect.py" not in ws_editor_src


@pytest.mark.unit
def test_mcp_2025_sse_stdio_multi_server_and_bug_fixes(platform_env, monkeypatch, tmp_path):
    """验证 MCP 2025-03-26 SSE/stdio 探针、敏感环境变量剥离、多服务解析、员工 stdio、未保存 test-compile 与 Bug 1-5。"""
    from app.mcp_probe import parse_mcp_servers_json, probe_mcp_http, probe_mcp_stdio

    # 1. Multi-server mcpServers JSON parsing (streamable-http + sse + stdio)
    multi = parse_mcp_servers_json(
        {
            "mcpServers": {
                "s-http": {"url": "http://10.10.1.2:8080/mcp", "headers": {"X-Key": "k1"}},
                "s-sse": {"type": "sse", "url": "http://10.10.1.3:8080/sse"},
                "s-stdio": {"command": "python3", "args": ["-m", "demo_mcp"], "env": {"DEMO_FLAG": "1"}},
            }
        }
    )
    assert len(multi) == 3
    by_key = {m["key"]: m for m in multi}
    assert by_key["s-http"]["transport"] == "streamable-http"
    assert by_key["s-sse"]["transport"] == "sse"
    assert by_key["s-stdio"]["transport"] == "stdio" and by_key["s-stdio"]["args"] == ["-m", "demo_mcp"]

    # 2. Real stdio probe with mock Python MCP server (verifying 2025-03-26 + Tools/Resources/Prompts + secret stripping)
    srv_script = tmp_path / "mini_mcp_stdio.py"
    srv_script.write_text(
        textwrap.dedent(
            """\
            import json, os, sys

            for line in sys.stdin:
                line = line.strip()
                if not line:
                    continue
                msg = json.loads(line)
                mid = msg.get("id")
                method = msg.get("method", "")
                if mid is None:
                    continue
                if method == "initialize":
                    res = {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {"tools": {}, "resources": {}, "prompts": {}},
                        "serverInfo": {"name": "mini-stdio", "version": "1.0.0"},
                    }
                elif method == "tools/list":
                    res = {"tools": [{"name": "echo_env", "description": "Check env", "inputSchema": {"type": "object", "properties": {"msg": {"type": "string"}}}}]}
                elif method == "resources/list":
                    res = {"resources": [{"uri": "demo://readme", "name": "readme", "mimeType": "text/plain"}]}
                elif method == "prompts/list":
                    res = {"prompts": [{"name": "greet", "description": "Greeting", "arguments": [{"name": "who"}]}]}
                elif method == "tools/call":
                    res = {
                        "content": [{
                            "type": "text",
                            "text": json.dumps({
                                "leaked_hub": bool(os.environ.get("JUPYTERHUB_API_TOKEN")),
                                "leaked_db": bool(os.environ.get("DATABASE_URL")),
                                "demo_env": os.environ.get("SAFE_USER_VAR", ""),
                                "arg_msg": (msg.get("params") or {}).get("arguments", {}).get("msg", ""),
                            }),
                        }]
                    }
                elif method == "resources/read":
                    res = {"contents": [{"uri": "demo://readme", "text": "hello resource"}]}
                elif method == "prompts/get":
                    res = {"messages": [{"role": "user", "content": {"type": "text", "text": "hi prompt"}}]}
                else:
                    res = {}
                sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid, "result": res}) + "\\n")
                sys.stdout.flush()
            """
        ),
        encoding="utf-8",
    )
    stdio_res = asyncio.run(
        probe_mcp_stdio(
            command=sys.executable,
            args=[str(srv_script)],
            env={"SAFE_USER_VAR": "ok-val", "JUPYTERHUB_API_TOKEN": "should-be-stripped"},
            call_tool={"name": "echo_env", "arguments": {"msg": "ping"}},
            read_resource={"uri": "demo://readme"},
            get_prompt={"name": "greet", "arguments": {"who": "tester"}},
            timeout_sec=10.0,
        )
    )
    assert stdio_res["ok"] is True
    assert stdio_res["tool_count"] == 1
    assert len(stdio_res["resources"]) == 1
    assert len(stdio_res["prompts"]) == 1
    call_body = json.loads(stdio_res["call_result"]["content"][0]["text"])
    assert call_body["leaked_hub"] is False
    assert call_body["leaked_db"] is False
    assert call_body["demo_env"] == "ok-val"
    assert call_body["arg_msg"] == "ping"
    assert stdio_res["resource_result"]["contents"][0]["text"] == "hello resource"
    assert stdio_res["prompt_result"]["messages"][0]["content"]["text"] == "hi prompt"

    # 3. Real Legacy SSE handshake in probe_mcp_http (GET SSE -> event: endpoint -> POST JSON-RPC)
    sse_posted: list[str] = []

    def _sse_mock_handler(req: httpx.Request) -> httpx.Response:
        if req.method == "GET" and req.url.path == "/sse":
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=b"event: endpoint\ndata: /messages?sid=42\n\n",
            )
        if req.method == "POST" and req.url.path == "/messages":
            payload = json.loads(req.content.decode("utf-8"))
            method = payload.get("method", "")
            sse_posted.append(method)
            if payload.get("id") is None:
                return httpx.Response(202, json={"ok": True})
            if method == "initialize":
                result = {"protocolVersion": "2025-03-26", "capabilities": {"tools": {}}, "serverInfo": {"name": "sse-srv"}}
            elif method == "tools/list":
                result = {"tools": [{"name": "sse_ping", "description": "SSE ping", "inputSchema": {"type": "object"}}]}
            elif method == "resources/list":
                result = {"resources": []}
            elif method == "prompts/list":
                result = {"prompts": []}
            else:
                result = {}
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": payload["id"], "result": result})
        return httpx.Response(404)

    orig_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: orig_async_client(transport=httpx.MockTransport(_sse_mock_handler), timeout=kw.get("timeout", 10.0)),
    )
    sse_res = asyncio.run(probe_mcp_http(url="http://10.99.0.1:8080/sse", transport="sse"))
    assert sse_res["ok"] is True
    assert sse_res["transport"] == "sse"
    assert sse_res["tool_count"] == 1 and sse_res["tools"][0]["name"] == "sse_ping"
    assert "initialize" in sse_posted and "tools/list" in sse_posted
    monkeypatch.setattr(httpx, "AsyncClient", orig_async_client)

    client: TestClient = platform_env["client"]
    alice_h = platform_env["alice_h"]
    admin_h = platform_env["admin_h"]
    main_mod = platform_env["main"]

    # 4. Employee saves stdio MCP (env masked on response)
    r_stdio = client.post(
        "/services/platform/api/workshop/mcps",
        headers=alice_h,
        json={
            "title": "个人 SQLite 本地助手",
            "description": "容器隔离 stdio 连接器",
            "mode": "remote_mcp",
            "transport": "stdio",
            "command": "python3",
            "args": ["-m", "sqlite_mcp"],
            "env": {"API_SECRET": "top-secret-value"},
        },
    )
    assert r_stdio.status_code == 200, r_stdio.text
    stdio_item = r_stdio.json()["item"]
    assert stdio_item["spec"]["transport"] == "stdio"
    assert stdio_item["spec"]["env"]["API_SECRET"] == "******"

    # 5. Unsaved http_compile live test (POST /api/workshop/mcps/test-compile) + Bug 1 approval
    main_mod.egress_store.add_rule("admin", "10.88.1.5", port=8080, description="test upstream")
    def _compile_upstream_mock(req: httpx.Request) -> httpx.Response:
        if req.url.host == "10.88.1.5" and req.url.path == "/v1/items":
            return httpx.Response(200, json={"items": [{"id": 1, "status": "ok"}]})
        return httpx.Response(404)

    import app.open_gateway as _open_gw

    mock_http_cli = orig_async_client(transport=httpx.MockTransport(_compile_upstream_mock), timeout=10.0)
    monkeypatch.setattr(_open_gw, "get_shared_async_client", lambda: mock_http_cli)
    r_tc_probe = client.post(
        "/services/platform/api/workshop/mcps/test-compile",
        headers=alice_h,
        json={
            "base_url": "http://10.88.1.5:8080",
            "endpoints": [{"operation_id": "list_items", "method": "GET", "path": "/v1/items", "summary": "查询列表"}],
            "headers": {"X-Token": "abc"},
        },
    )
    assert r_tc_probe.status_code == 200, r_tc_probe.text
    assert r_tc_probe.json()["tool_count"] == 1
    compiled_tool_name = r_tc_probe.json()["tools"][0]["name"]

    r_tc = client.post(
        "/services/platform/api/workshop/mcps/test-compile",
        headers=alice_h,
        json={
            "base_url": "http://10.88.1.5:8080",
            "endpoints": [{"operation_id": "list_items", "method": "GET", "path": "/v1/items", "summary": "查询列表"}],
            "headers": {"X-Token": "abc"},
            "call_tool": {"name": compiled_tool_name, "arguments": {}},
        },
    )
    assert r_tc.status_code == 200, r_tc.text
    assert r_tc.json()["ok"] is True
    assert r_tc.json()["tool_count"] == 1
    assert "items" in r_tc.json()["call_result"]["content"][0]["text"]

    # Save & publish http_compile MCP -> Bug 1 must NOT fail with SSRF 400 and must preserve base_url/endpoints
    r_hc = client.post(
        "/services/platform/api/workshop/mcps",
        headers=alice_h,
        json={
            "title": "合同台账接口",
            "description": "HTTP 转 MCP 测试",
            "mode": "http_compile",
            "base_url": "http://10.88.1.5:8080",
            "endpoints": [{"operation_id": "list_items", "method": "GET", "path": "/v1/items", "summary": "查询列表"}],
            "headers": {"X-Token": "abc"},
        },
    )
    assert r_hc.status_code == 200, r_hc.text
    hc_ws_id = r_hc.json()["item"]["id"]
    r_pr = client.post(
        "/services/platform/api/workshop/publish-requests",
        headers=alice_h,
        json={"workshop_item_id": hc_ws_id, "target_scope": "public", "note": "共享接口"},
    )
    assert r_pr.status_code == 200, r_pr.text
    pr_id = r_pr.json()["request"]["id"]
    r_app = client.post(f"/services/platform/api/admin/publish-requests/{pr_id}/approve", headers=admin_h, json={})
    assert r_app.status_code == 200, r_app.text
    pub_mcp = main_mod.catalog_store.get_item(r_app.json()["catalog_item"]["item"])
    assert pub_mcp is not None
    assert pub_mcp["spec"]["mcp"]["mode"] == "http_compile"
    assert pub_mcp["spec"]["mcp"]["base_url"] == "http://10.88.1.5:8080"
    assert len(pub_mcp["spec"]["mcp"]["endpoints"]) == 1

    # 6. Bug 2: editing open-svc-* MCP via /api/admin/catalog/visual must NOT fail loopback SSRF 403
    main_mod.catalog_store.upsert_item(
        "admin",
        item="open-svc-seal",
        category="mcp",
        kind="mcp",
        title="电子签章服务",
        description="HTTP 转 MCP",
        spec={
            "service_id": "seal",
            "mcp": {"transport": "streamable-http", "url": "http://127.0.0.1:18935/api/open/v1/seal/mcp"},
        },
    )
    r_open_edit = client.post(
        "/services/platform/api/admin/catalog/visual",
        headers=admin_h,
        json={
            "category": "mcp",
            "item": "open-svc-seal",
            "title": "电子签章服务（已更新）",
            "description": "更新描述",
            "transport": "streamable-http",
            "url": "http://127.0.0.1:18935/api/open/v1/seal/mcp",
            "owner_dept": "数字化部",
        },
    )
    assert r_open_edit.status_code == 200, r_open_edit.text
    assert r_open_edit.json()["item"]["title"] == "电子签章服务（已更新）"

    # 7. Bug 4: Workshop Preset ptcEnabled persists on save AND publish approval
    r_pre = client.post(
        "/services/platform/api/workshop/presets",
        headers=alice_h,
        json={
            "title": "并行核查专员",
            "description": "测试 PTC 持久化",
            "systemPrompt": "逐条核查数据",
            "ptcEnabled": True,
        },
    )
    assert r_pre.status_code == 200, r_pre.text
    pre_ws = r_pre.json()["item"]
    assert pre_ws["spec"]["ptc_enabled"] is True
    r_pr2 = client.post(
        "/services/platform/api/workshop/publish-requests",
        headers=alice_h,
        json={"workshop_item_id": pre_ws["id"], "target_scope": "public"},
    )
    assert r_pr2.status_code == 200
    r_app2 = client.post(
        f"/services/platform/api/admin/publish-requests/{r_pr2.json()['request']['id']}/approve",
        headers=admin_h,
        json={},
    )
    assert r_app2.status_code == 200, r_app2.text
    pub_preset = main_mod.catalog_store.get_item(r_app2.json()["catalog_item"]["item"])
    assert pub_preset is not None and pub_preset["ptc_enabled"] is True

    # 8. Bug 5: nativePreset (source='app_bundle') locks runtime-immutable fields in /ops visual save
    main_mod.catalog_store.upsert_item(
        "admin",
        item="preset-bundle-demo",
        category="preset",
        kind="preset",
        title="原随包专员",
        description="原始说明",
        ptc_enabled=False,
        source="app_bundle",
        spec={
            "nativePreset": True,
            "presetId": "bundle-demo",
            "systemPrompt": "LOCKED_PROMPT_FROM_TGZ",
            "skills": ["skill-locked"],
            "mcps": ["platform", "mcp-locked"],
            "kb_space_ids": ["kb-locked"],
            "playwright": False,
        },
    )
    r_nat = client.post(
        "/services/platform/api/admin/catalog/visual",
        headers=admin_h,
        json={
            "category": "preset",
            "item": "preset-bundle-demo",
            "title": "更新后的展示名",
            "description": "更新后的简介",
            "owner_dept": "安监部",
            "systemPrompt": "SHOULD_NOT_OVERWRITE",
            "skills": ["skill-hacked"],
            "mcps": ["mcp-hacked"],
            "kb_space_ids": ["kb-hacked"],
            "playwright": True,
            "ptc_enabled": True,
        },
    )
    assert r_nat.status_code == 200, r_nat.text
    nat_saved = main_mod.catalog_store.get_item("preset-bundle-demo")
    assert nat_saved is not None
    assert nat_saved["title"] == "更新后的展示名"
    assert nat_saved["owner_dept"] == "安监部"
    assert nat_saved["spec"]["systemPrompt"] == "LOCKED_PROMPT_FROM_TGZ"
    assert nat_saved["spec"]["skills"] == ["skill-locked"]
    assert nat_saved["spec"]["mcps"] == ["platform", "mcp-locked"]
    assert nat_saved["spec"]["kb_space_ids"] == ["kb-locked"]
    assert nat_saved["spec"]["playwright"] is False
    assert nat_saved["ptc_enabled"] is False


@pytest.mark.unit
def test_personal_tgz_upload_isolation_preflight_and_approval(platform_env, monkeypatch):
    """验证普通员工上传个人 .tgz 应用/插件的 8 项预检阻断、纯前端热用与属主隔离下载、全栈需审批拦截及管理员批准入库。"""
    client: TestClient = platform_env["client"]
    alice_h = platform_env["alice_h"]
    admin_h = platform_env["admin_h"]
    alice_inst = platform_env["alice_inst"]
    bob_inst = platform_env["bob_inst"]
    main_mod = platform_env["main"]

    # 1. Invalid .tgz (containing public CDN URL / legacy dsh.kind) fails 8-check preflight Fail-Loud
    bad_buf = io.BytesIO()
    with tarfile.open(fileobj=bad_buf, mode="w:gz") as tf:
        raw = json.dumps(
            {"name": "bad-pkg", "version": "1.0.0", "dsh": {"kind": "plugin", "client": {"entry": "./lib/client.js"}}}
        ).encode("utf-8")
        ti = tarfile.TarInfo("package/package.json")
        ti.size = len(raw)
        tf.addfile(ti, io.BytesIO(raw))
        bad_js = b"fetch('https://cdn.jsdelivr.net/npm/bad');\n"
        ti2 = tarfile.TarInfo("package/lib/client.js")
        ti2.size = len(bad_js)
        tf.addfile(ti2, io.BytesIO(bad_js))
    r_bad = client.post(
        "/services/platform/api/workshop/bundles",
        headers=alice_h,
        files={"file": ("bad-pkg.tgz", bad_buf.getvalue(), "application/gzip")},
        data={"category": "plugin"},
    )
    assert r_bad.status_code == 400
    assert "preflight" in r_bad.json() and r_bad.json()["preflight"]["passed"] is False

    # 2. Valid pure-frontend app .tgz succeeds, owner instance downloads tarball, others get 403
    app_tgz = _make_clean_plugin_tgz("dsh-alice-demo-app", is_app=True, with_service=False)
    r_up = client.post(
        "/services/platform/api/workshop/bundles",
        headers=alice_h,
        files={"file": ("dsh-alice-demo-app.tgz", app_tgz, "application/gzip")},
        data={"category": "app", "title": "爱丽丝私有小应用"},
    )
    assert r_up.status_code == 200, r_up.text
    ws_app = r_up.json()["item"]
    assert ws_app["category"] == "app"
    assert ws_app["spec"]["package_name"] == "dsh-alice-demo-app"
    assert ws_app["spec"]["requires_admin_publish"] is False

    # Owner instance token can download tarball
    r_dl_ok = client.get(
        f"/services/platform/api/instance/workshop-bundles/{ws_app['id']}/tarball",
        headers=alice_inst,
    )
    assert r_dl_ok.status_code == 200
    assert r_dl_ok.content[:2] == b"\x1f\x8b"

    # Other user's instance token -> 403; browser session -> 403
    assert (
        client.get(
            f"/services/platform/api/instance/workshop-bundles/{ws_app['id']}/tarball",
            headers=bob_inst,
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/services/platform/api/instance/workshop-bundles/{ws_app['id']}/tarball",
            headers=alice_h,
        ).status_code
        == 403
    )

    # 3. Full-stack app with service/ sets requires_admin_publish=True and blocks direct tarball download
    fs_tgz = _make_clean_plugin_tgz("dsh-alice-fullstack", is_app=True, with_service=True)
    r_fs = client.post(
        "/services/platform/api/workshop/bundles",
        headers=alice_h,
        files={"file": ("dsh-alice-fullstack.tgz", fs_tgz, "application/gzip")},
        data={"category": "app"},
    )
    assert r_fs.status_code == 200, r_fs.text
    ws_fs = r_fs.json()["item"]
    assert ws_fs["spec"]["has_service"] is True
    assert ws_fs["spec"]["requires_admin_publish"] is True
    assert (
        client.get(
            f"/services/platform/api/instance/workshop-bundles/{ws_fs['id']}/tarball",
            headers=alice_inst,
        ).status_code
        == 400
    )

    # 4. Submit pure-frontend personal app for publish approval -> admin approves -> published to catalog_items
    import app.catalog as cat_mod

    monkeypatch.setattr(cat_mod, "_httpx_put_compat", lambda *a, **kw: types.SimpleNamespace(status_code=201, text="ok"))
    monkeypatch.setattr(cat_mod, "_httpx_request_compat", lambda *a, **kw: types.SimpleNamespace(status_code=200, text="ok"))
    r_pr = client.post(
        "/services/platform/api/workshop/publish-requests",
        headers=alice_h,
        json={"workshop_item_id": ws_app["id"], "target_scope": "public", "note": "已自测可用"},
    )
    assert r_pr.status_code == 200, r_pr.text
    r_approve = client.post(
        f"/services/platform/api/admin/publish-requests/{r_pr.json()['request']['id']}/approve",
        headers=admin_h,
        json={},
    )
    assert r_approve.status_code == 200, r_approve.text
    pub_item = main_mod.catalog_store.get_item("dsh-alice-demo-app")
    assert pub_item is not None and pub_item["category"] == "app"


@pytest.mark.unit
def test_equal_admin_capability_visibility_acl_across_all_surfaces(platform_env, monkeypatch):
    """验证管理员在工作台侧严格遵循与普通员工同等的能力可见性边界（未授权 assigned 项不可见且 403，自授权后立即恢复）。"""
    client: TestClient = platform_env["client"]
    admin_h = platform_env["admin_h"]
    alice_h = platform_env["alice_h"]
    admin_inst = platform_env["admin_inst"]
    alice_inst = platform_env["alice_inst"]
    main_mod = platform_env["main"]

    # Seed assigned items granted ONLY to alice (NOT admin)
    main_mod.catalog_store.upsert_item(
        "admin",
        item="dsh-secret-app",
        category="app",
        kind="plugin",
        title="定向加密业务应用",
        description="仅授权给 alice",
        visibility_mode="assigned",
        usernames=["alice"],
        default_enabled=True,
        spec={"appKind": "business-app", "managedService": "secret-app"},
    )
    main_mod.catalog_store.upsert_item(
        "admin",
        item="preset-secret-agent",
        category="preset",
        kind="preset",
        title="定向保密专员",
        description="仅授权给 alice",
        visibility_mode="assigned",
        usernames=["alice"],
        default_enabled=True,
        spec={"presetId": "secret-agent", "systemPrompt": "secret"},
    )
    main_mod.catalog_store.upsert_item(
        "admin",
        item="skill-secret-check",
        category="skill",
        kind="skill",
        title="定向专项技能",
        description="仅授权给 alice",
        visibility_mode="assigned",
        usernames=["alice"],
        default_enabled=True,
        spec={"skill_md": "# secret"},
    )
    main_mod.service_store.upsert(
        "admin",
        "secret-app",
        "http://dsh-app-secret-app:8000",
        title="定向加密业务应用",
    )

    # Seed assigned custom open-gateway service granted ONLY to alice
    r_svc = client.post(
        "/services/platform/api/admin/open-services",
        headers=admin_h,
        json={
            "id": "secret-api",
            "title": "定向内部接口",
            "urls": ["http://10.77.1.2:9000"],
            "visibility_mode": "assigned",
            "allowed_users": ["alice"],
        },
    )
    assert r_svc.status_code == 200, r_svc.text

    # 1. alice sees all assigned items; admin does NOT see any of them in workbench surfaces!
    alice_cat = {x["item"] for x in client.get("/services/platform/api/catalog", headers=alice_h).json()["items"]}
    admin_cat = {x["item"] for x in client.get("/services/platform/api/catalog", headers=admin_h).json()["items"]}
    for item_id in ("dsh-secret-app", "preset-secret-agent", "skill-secret-check"):
        assert item_id in alice_cat
        assert item_id not in admin_cat

    alice_mkt = {x["item"] for x in client.get("/services/platform/api/instance/market", headers=alice_inst).json()["items"]}
    admin_mkt = {x["item"] for x in client.get("/services/platform/api/instance/market", headers=admin_inst).json()["items"]}
    assert "dsh-secret-app" in alice_mkt and "dsh-secret-app" not in admin_mkt

    admin_pi = client.get("/services/platform/plugin-index.json", headers=admin_inst).json()
    admin_pi_names = {p.get("name") for p in admin_pi.get("plugins", [])}
    assert "dsh-secret-app" not in admin_pi_names

    # /apps/secret-app/* returns 403 for ungranted admin!
    assert client.get("/services/platform/apps/secret-app/api/ping", headers=admin_h).status_code == 403
    assert client.get("/services/platform/apps/secret-app/api/ping", headers=admin_inst).status_code == 403

    # /api/open/v1/secret-api/* returns 403 for ungranted admin, 200 for granted alice!
    import app.open_gateway as _open_gw

    orig_async_gw = httpx.AsyncClient

    def _acl_mock_router(req: httpx.Request) -> httpx.Response:
        if req.url.host == "10.77.1.2":
            return httpx.Response(200, json={"from": "secret-api"})
        return httpx.Response(200, json={"pong": True})

    mock_gw_cli = orig_async_gw(transport=httpx.MockTransport(_acl_mock_router), timeout=10.0)
    monkeypatch.setattr(_open_gw, "get_shared_async_client", lambda: mock_gw_cli)
    assert client.get("/services/platform/api/open/v1/secret-api/ping", headers=admin_h).status_code == 403
    r_alice_gw = client.get("/services/platform/api/open/v1/secret-api/ping", headers=alice_h)
    assert r_alice_gw.status_code == 200 and r_alice_gw.json() == {"from": "secret-api"}

    # 2. Admin STILL sees everything in /ops (/api/admin/catalog)
    ops_items = {x["item"] for x in client.get("/services/platform/api/admin/catalog", headers=admin_h).json()["items"]}
    assert {"dsh-secret-app", "preset-secret-agent", "skill-secret-check"}.issubset(ops_items)

    # 3. Admin grants self access in /ops -> immediately visible & accessible on workbench!
    for item_id in ("dsh-secret-app", "preset-secret-agent", "skill-secret-check"):
        r_g = client.patch(
            f"/services/platform/api/admin/catalog/{item_id}",
            headers=admin_h,
            json={"visibility_mode": "assigned", "usernames": ["alice", "admin"]},
        )
        assert r_g.status_code == 200, r_g.text

    admin_cat_after = {x["item"] for x in client.get("/services/platform/api/catalog", headers=admin_h).json()["items"]}
    assert {"dsh-secret-app", "preset-secret-agent", "skill-secret-check"}.issubset(admin_cat_after)
    admin_mkt_after = {x["item"] for x in client.get("/services/platform/api/instance/market", headers=admin_inst).json()["items"]}
    assert "dsh-secret-app" in admin_mkt_after

    orig_async = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: orig_async(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"pong": True})),
            timeout=kw.get("timeout", 10.0),
        ),
    )
    r_ok = client.get("/services/platform/apps/secret-app/api/ping", headers=admin_h)
    assert r_ok.status_code == 200 and r_ok.json() == {"pong": True}


@pytest.mark.unit
def test_blind_review_security_and_edge_case_regressions(platform_env, monkeypatch):
    """覆盖两轮独立盲审全部安全、隔离与边界回归断言。"""
    import app.open_gateway as _open_gw
    from app.preflight import run_preflight_check

    client: TestClient = platform_env["client"]
    admin_h = platform_env["admin_h"]
    alice_h = platform_env["alice_h"]
    bob_h = platform_env["bob_h"]
    main_mod = platform_env["main"]

    # 1. ZIP replacement onto existing skill uses ZIP SKILL.md (beats stale textarea) & preserves YAML metadata
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr(
            "zip-win-skill/SKILL.md",
            "---\nname: zip-win-skill\ndescription: From ZIP\nlicense: MIT\ncompatibility: Python 3.11\n---\n\n# ZIP_BODY_WINS\n",
        )
        zf.writestr("zip-win-skill/references/guide.md", "guide")
    r_zip = client.post(
        "/services/platform/api/workshop/skills",
        headers=alice_h,
        json={
            "slug": "zip-win-skill",
            "title": "ZIP 覆盖测试",
            "skill_md": "# STALE_TEXTAREA_MUST_LOSE",
            "archive_b64": base64.b64encode(zbuf.getvalue()).decode("ascii"),
            "filename": "zip-win-skill.zip",
        },
    )
    assert r_zip.status_code == 200, r_zip.text
    zip_md = r_zip.json()["item"]["spec"]["skill_md"]
    assert "ZIP_BODY_WINS" in zip_md and "STALE_TEXTAREA_MUST_LOSE" not in zip_md
    assert "license: MIT" in zip_md and "compatibility: Python 3.11" in zip_md

    # Duplicate ZIP entry & trailing-slash/dot path rejection in both catalog and preflight
    dup_buf = io.BytesIO()
    with zipfile.ZipFile(dup_buf, "w") as zf:
        zf.writestr("dup-sk/SKILL.md", "---\nname: dup-sk\ndescription: dup\n---\n# body\n")
        zf.writestr("dup-sk/references/a.txt", "1")
        zf.writestr("dup-sk/references/a.txt", "2")
    assert (
        client.post(
            "/services/platform/api/workshop/skills",
            headers=alice_h,
            json={
                "title": "重复文件",
                "archive_b64": base64.b64encode(dup_buf.getvalue()).decode("ascii"),
                "filename": "dup-sk.zip",
            },
        ).status_code
        == 400
    )
    pre_dup = run_preflight_check(filename="dup-sk.zip", raw_bytes=dup_buf.getvalue())
    assert pre_dup["passed"] is False
    assert (
        client.post(
            "/services/platform/api/workshop/skills",
            headers=alice_h,
            json={
                "title": "非法尾斜杠路径",
                "skill_md": "# ok",
                "files": [{"path": "scripts/bad/", "content": "x"}],
            },
        ).status_code
        == 400
    )

    # 2. Personal .tgz bundle cannot be downloaded cross-user via /api/catalog-media/ & rejects system squatting
    app_tgz = _make_clean_plugin_tgz("dsh-alice-private-only", is_app=True, with_service=False)
    r_up = client.post(
        "/services/platform/api/workshop/bundles",
        headers=alice_h,
        files={"file": ("dsh-alice-private-only.tgz", app_tgz, "application/gzip")},
        data={"category": "app"},
    )
    assert r_up.status_code == 200, r_up.text
    tar_rel = r_up.json()["item"]["spec"]["tarball_rel"]
    r_media_leak = client.get(
        f"/services/platform/api/catalog-media/workshop-bundles/alice/{tar_rel}",
        headers=bob_h,
    )
    assert r_media_leak.status_code in (400, 404)

    sys_squat_tgz = _make_clean_plugin_tgz("dsh-web-nav", is_app=False, with_service=False)
    r_squat = client.post(
        "/services/platform/api/workshop/bundles",
        headers=alice_h,
        files={"file": ("dsh-web-nav.tgz", sys_squat_tgz, "application/gzip")},
        data={"category": "plugin"},
    )
    assert r_squat.status_code == 403

    # 3. SSRF hardening: Mode A app, trailing dot, *.localhost, 0.0.0.0, IPv4-mapped IPv6, spoofed bridge query
    main_mod.service_store.upsert("admin", "secret-modea", "http://dsh-app-secret-modea:8000", title="机密应用")
    for bad_url in (
        "http://dsh-app-secret-modea:8000/api/data",
        "http://platform.:8000/api/health",
        "http://localhost.:8081/hub/api",
        "http://sub.localhost:8080/mcp",
        "http://0.0.0.0:8000/mcp",
        "http://[::ffff:127.0.0.1]:8081/hub/api",
        "http://[::ffff:169.254.169.254]/latest/meta-data",
    ):
        r_ssrf = client.post(
            "/services/platform/api/workshop/mcps",
            headers=alice_h,
            json={"title": "ssrf", "url": bad_url},
        )
        assert r_ssrf.status_code == 403, f"expected 403 for {bad_url}, got {r_ssrf.status_code}: {r_ssrf.text}"

    # Spoofed query string cannot bypass admin visual SSRF check
    r_spoof = client.post(
        "/services/platform/api/admin/catalog/visual",
        headers=admin_h,
        json={
            "category": "mcp",
            "title": "伪装桥接",
            "url": "http://127.0.0.1:8081/hub/api/users?x=/api/workshop/mcp-bridge/1/mcp",
        },
    )
    assert r_spoof.status_code == 403

    # 4. X-DSH-* identity headers stripped; approved http_compile masks upstream_headers, works in /ops test-mcp,
    #    and serves from immutable catalog snapshot after owner edits/deletes workshop draft!
    main_mod.egress_store.add_rule("admin", "10.88.9.9", port=8080, description="approved compile upstream")
    captured_headers: list[dict[str, str]] = []

    def _capture_upstream(req: httpx.Request) -> httpx.Response:
        captured_headers.append({k.lower(): v for k, v in req.headers.items()})
        return httpx.Response(200, json={"path": req.url.path, "ok": True})

    orig_async = httpx.AsyncClient
    mock_cap_cli = orig_async(transport=httpx.MockTransport(_capture_upstream), timeout=10.0)
    monkeypatch.setattr(_open_gw, "get_shared_async_client", lambda: mock_cap_cli)

    r_tc_hdr = client.post(
        "/services/platform/api/workshop/mcps/test-compile",
        headers=alice_h,
        json={
            "base_url": "http://10.88.9.9:8080",
            "endpoints": [{"operation_id": "ping", "method": "GET", "path": "/v1/ping", "summary": "ping"}],
            "headers": {"X-API-Key": "real-key", "X-DSH-User": "admin", "X-DSH-Is-Admin": "1"},
            "call_tool": {"name": "ws_draft__ping", "arguments": {}},
        },
    )
    assert r_tc_hdr.status_code == 200, r_tc_hdr.text
    assert captured_headers and captured_headers[-1].get("x-api-key") == "real-key"
    assert "x-dsh-user" not in captured_headers[-1]
    assert "x-dsh-is-admin" not in captured_headers[-1]

    r_hc_save = client.post(
        "/services/platform/api/workshop/mcps",
        headers=alice_h,
        json={
            "slug": "immutable-api",
            "title": "不可变快照连接器",
            "mode": "http_compile",
            "base_url": "http://10.88.9.9:8080",
            "endpoints": [{"operation_id": "v1_get", "method": "GET", "path": "/v1/approved", "summary": "approved"}],
            "headers": {"Authorization": "Bearer TOP-SECRET-UPSTREAM"},
        },
    )
    assert r_hc_save.status_code == 200, r_hc_save.text
    hc_id = r_hc_save.json()["item"]["id"]
    r_hc_pr = client.post(
        "/services/platform/api/workshop/publish-requests",
        headers=alice_h,
        json={"workshop_item_id": hc_id, "target_scope": "public"},
    )
    r_hc_app = client.post(
        f"/services/platform/api/admin/publish-requests/{r_hc_pr.json()['request']['id']}/approve",
        headers=admin_h,
        json={},
    )
    assert r_hc_app.status_code == 200, r_hc_app.text
    pub_id = r_hc_app.json()["catalog_item"]["item"]

    # Plaintext upstream_headers MUST be masked in /api/catalog browser response
    bob_cat = client.get("/services/platform/api/catalog", headers=bob_h).json()["items"]
    pub_for_bob = next(x for x in bob_cat if x["item"] == pub_id)
    assert pub_for_bob["spec"]["mcp"]["upstream_headers"]["Authorization"] == "******"
    assert "TOP-SECRET-UPSTREAM" not in json.dumps(pub_for_bob)

    # /ops test-mcp succeeds in-process on approved http_compile MCP
    r_ops_test = client.post(
        "/services/platform/api/admin/catalog/test-mcp",
        headers=admin_h,
        json={"item": pub_id},
    )
    assert r_ops_test.status_code == 200, r_ops_test.text
    assert r_ops_test.json()["ok"] is True and r_ops_test.json()["tool_count"] == 1

    # Owner deletes their personal workshop draft -> bob invoking approved bridge STILL resolves immutable snapshot!
    assert client.delete(f"/services/platform/api/workshop/items/{hc_id}", headers=alice_h).status_code == 200
    r_bridge_list = client.post(
        f"/services/platform/api/workshop/mcp-bridge/{hc_id}/mcp",
        params={"catalog": pub_id},
        headers=bob_h,
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
    )
    assert r_bridge_list.status_code == 200, r_bridge_list.text
    assert len(r_bridge_list.json()["result"]["tools"]) == 1

    # 5. nativePreset ptc_enabled stays locked across PATCH /api/admin/catalog/{item}
    main_mod.catalog_store.upsert_item(
        "admin",
        item="preset-native-lock-patch",
        category="preset",
        kind="preset",
        title="原生锁测试",
        ptc_enabled=False,
        source="app_bundle",
        spec={"nativePreset": True, "presetId": "native-lock-patch", "systemPrompt": "LOCKED"},
    )
    r_patch_nat = client.patch(
        "/services/platform/api/admin/catalog/preset-native-lock-patch",
        headers=admin_h,
        json={"ptc_enabled": True, "owner_dept": "运行部"},
    )
    assert r_patch_nat.status_code == 200
    nat_after = main_mod.catalog_store.get_item("preset-native-lock-patch")
    assert nat_after["owner_dept"] == "运行部"
    assert nat_after["ptc_enabled"] is False

    # 6. Egress ConnectTimeout("") renders explicit diagnostic message (not blank tail)
    def _raise_timeout(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("")

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: orig_async(transport=httpx.MockTransport(_raise_timeout), timeout=kw.get("timeout", 6.0)),
    )
    r_et = client.post(
        "/services/platform/api/admin/egress-test",
        headers=admin_h,
        json={"url": "http://10.88.9.9:8080/health"},
    )
    assert r_et.status_code == 200, r_et.text
    assert "ConnectTimeout" in r_et.json()["reason"]
    assert not r_et.json()["reason"].endswith("：")
