"""手动重启全链路与全链路巡检 5 项底座 Bug 回归单测。

覆盖：
1. /api/instance/restart 与 /api/instance/reset-plugins：未登录返 401、实例令牌返 403、浏览器会话异步拉起不阻塞；
2. /api/admin/instances/{username}/restart：非管理员 403、管理员 200 非阻塞返回 spawn_url 并记 instance_restart 审计；
3. /api/audit：实例令牌上报 session_delete 返 200 并落库（不再 400）；
4. front-proxy.cjs：属主无 dsh-platform-session 优先命中本机 __dsh_hub_visitor__，零次误刷 verify-inspector；跨人访问才调 verify-inspector；
5. community-bundles.py：Univer 闲时预取请求 ${viewerRoot}index.html 而非裸 /univer-viewer/；
6. library_indexer + _sync_llm_summarize_for_library：非文本空正文标记 skipped（不标红 failed），真实 LLM 故障仍 Fail-Loud 标 failed，超时与重试动态读取 gateway_resilience；
7. @dsh-web/ui warmSession 失败不误标 ready=true，requestSelfInstanceRestart 抑制看门狗并在异常时复位。
"""

from __future__ import annotations

import importlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import types

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import text

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_DIR = REPO_ROOT / "deploy"
PLATFORM_DIR = DEPLOY_DIR / "platform"

if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))


def _load_mod(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def chain_platform(monkeypatch, tmp_path):
    db_file = tmp_path / "chain_fixes.db"
    media_dir = tmp_path / "catalog-media"
    media_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "chain-svc-token")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "chain-session-secret-0123456789")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "chain-hub-token")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_SERVICE_PREFIX", "/services/platform/")
    monkeypatch.setenv("JUPYTERHUB_OAUTH_CALLBACK_URL", "/services/platform/oauth_callback")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://dsh.chain.test")
    monkeypatch.setenv("DSH_CATALOG_MEDIA_DIR", str(media_dir))
    monkeypatch.setenv("DSH_DISABLE_SCHEDULER", "1")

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

    IscSyncStore(main_mod.engine).apply(
        "syncUser",
        [
            {
                "USER_ID": "u_admin",
                "LOGIN_NAME": "admin",
                "REAL_NAME": "管理员",
                "USER_STATUS": "1",
                "EMPLOY_NO": "A001",
            },
            {
                "USER_ID": "u_alice",
                "LOGIN_NAME": "alice",
                "REAL_NAME": "张晓明",
                "USER_STATUS": "1",
                "EMPLOY_NO": "E001",
            },
        ],
    )
    main_mod._seed_internal_roles()
    RoleStore(main_mod.engine).grant("admin", "platform-admin")

    real_httpx_get = httpx.get

    def _fake_httpx_get(url, *args, **kwargs):
        if str(url).endswith("/hub/api/user"):
            auth_h = (kwargs.get("headers") or {}).get("Authorization", "")
            tok = auth_h.split(" ", 1)[1] if " " in auth_h else ""
            uname = {"tok-alice": "alice", "tok-admin": "admin"}.get(tok)
            if uname:
                return httpx.Response(200, json={"name": uname})
            return httpx.Response(401, json={"error": "invalid"})
        return real_httpx_get(url, *args, **kwargs)

    monkeypatch.setattr(httpx, "get", _fake_httpx_get)

    try:
        with TestClient(main_mod.app, raise_server_exceptions=True) as tc:
            yield {
                "main": main_mod,
                "client": tc,
                "cookies": {
                    "admin": main_mod.signer.dumps({"u": "admin"}),
                    "alice": main_mod.signer.dumps({"u": "alice"}),
                },
            }
    finally:
        main_mod.engine.dispose()


def _ck(val: str) -> dict[str, str]:
    return {"Cookie": f"dsh-platform-session={val}"}


def test_instance_restart_and_reset_auth_and_nonblocking(chain_platform, monkeypatch):
    main_mod = chain_platform["main"]
    tc = chain_platform["client"]
    cookies = chain_platform["cookies"]

    # 1. 未登录返回 401（触发前端 platformFetch 自动 warmSession 重试），实例令牌返回 403
    for ep in ("/api/instance/restart", "/api/instance/reset-plugins"):
        r_unauth = tc.post(ep, json={})
        assert r_unauth.status_code == 401, f"{ep} unauth should be 401, got {r_unauth.status_code}"
        r_inst = tc.post(ep, json={}, headers={"Authorization": "token tok-alice"})
        assert r_inst.status_code == 403, f"{ep} instance token should be 403, got {r_inst.status_code}"

    # 2. 模拟 Hub slow_spawn_timeout（_hub_post 耗时 2.5s）：接口应在 <1.2s 内完成停旧并异步拉起返回 spawn_url
    state = {"servers": {"": {"ready": True, "pending": ""}}}
    deleted: list[str] = []
    spawn_called: list[str] = []

    def _fake_hub_user(username: str):
        return {"name": username, "servers": dict(state["servers"])}

    def _fake_hub_delete(path: str):
        deleted.append(path)
        state["servers"] = {}
        return types.SimpleNamespace(status_code=204, text="")

    def _fake_hub_post(path: str):
        spawn_called.append(path)
        time.sleep(2.5)
        return types.SimpleNamespace(status_code=202, text="")

    monkeypatch.setattr(main_mod, "_hub_user", _fake_hub_user)
    monkeypatch.setattr(main_mod, "_hub_delete", _fake_hub_delete)
    monkeypatch.setattr(main_mod, "_hub_post", _fake_hub_post)
    monkeypatch.setattr(main_mod, "_users_directory", lambda: {"admin": True, "alice": True})

    t0 = time.monotonic()
    r = tc.post("/api/instance/restart", json={}, headers=_ck(cookies["alice"]))
    elapsed = time.monotonic() - t0
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["spawn_url"] == "/hub/spawn/alice"
    assert deleted == ["/users/alice/server"]
    assert elapsed < 1.2, f"instance_restart blocked on Hub spawn ({elapsed:.2f}s)"
    assert spawn_called == ["/users/alice/server"]

    # 3. 已处于 pending=stop 时不重复发 DELETE，等待退出后照常返回
    deleted.clear()
    spawn_called.clear()
    polls = {"n": 0}

    def _pending_stop_user(username: str):
        polls["n"] += 1
        if polls["n"] == 1:
            return {"name": username, "servers": {"": {"ready": False, "pending": "stop"}}}
        return {"name": username, "servers": {}}

    monkeypatch.setattr(main_mod, "_hub_user", _pending_stop_user)
    t1 = time.monotonic()
    r_pend = tc.post("/api/instance/restart", json={}, headers=_ck(cookies["alice"]))
    assert r_pend.status_code == 200, r_pend.text
    assert deleted == []
    assert (time.monotonic() - t1) < 1.2

    # 4. reset-plugins 同样非阻塞返回 spawn_url
    state["servers"] = {"": {"ready": True, "pending": ""}}
    monkeypatch.setattr(main_mod, "_hub_user", _fake_hub_user)
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *a, **kw: httpx.Response(200, json={"ok": True}),
    )
    t2 = time.monotonic()
    r_rst = tc.post("/api/instance/reset-plugins", json={}, headers=_ck(cookies["alice"]))
    assert r_rst.status_code == 200, r_rst.text
    assert r_rst.json()["spawn_url"] == "/hub/spawn/alice"
    assert (time.monotonic() - t2) < 1.2

    events = main_mod.audit_store.list(limit=20)
    assert any(e["action"] == "instance_stop" and e["target"] == "self-restart" for e in events)
    assert any(e["action"] == "instance_reset_plugins" and e["target"] == "alice" for e in events)


def test_ops_admin_restart_instance_and_ui_wiring(chain_platform, monkeypatch):
    main_mod = chain_platform["main"]
    tc = chain_platform["client"]
    cookies = chain_platform["cookies"]

    monkeypatch.setattr(main_mod, "_users_directory", lambda: {"admin": True, "alice": True})

    # 非管理员禁止调用
    r_deny = tc.post("/api/admin/instances/alice/restart", json={}, headers=_ck(cookies["alice"]))
    assert r_deny.status_code == 403

    # 管理员一键重启，非阻塞且记 instance_restart 审计
    state = {"servers": {"": {"ready": True}}}
    monkeypatch.setattr(main_mod, "_hub_user", lambda u: {"name": u, "servers": dict(state["servers"])})
    monkeypatch.setattr(
        main_mod,
        "_hub_delete",
        lambda p: (state.__setitem__("servers", {}), types.SimpleNamespace(status_code=204, text=""))[1],
    )
    monkeypatch.setattr(
        main_mod,
        "_hub_post",
        lambda p: (time.sleep(2.0), types.SimpleNamespace(status_code=202, text=""))[1],
    )

    t0 = time.monotonic()
    r_ok = tc.post("/api/admin/instances/alice/restart", json={}, headers=_ck(cookies["admin"]))
    elapsed = time.monotonic() - t0
    assert r_ok.status_code == 200, r_ok.text
    assert r_ok.json()["ok"] is True
    assert r_ok.json()["spawn_url"] == "/hub/spawn/alice"
    assert elapsed < 1.2

    events = main_mod.audit_store.list(limit=20)
    assert any(e["action"] == "instance_restart" and e["target"] == "alice" and e["actor"] == "admin" for e in events)

    # /ops 前端面板接线核验
    users_js = (PLATFORM_DIR / "app/ops_ui/panels/users.js").read_text(encoding="utf-8")
    core_js = (PLATFORM_DIR / "app/ops_ui/core.js").read_text(encoding="utf-8")
    assert "data-restart-inst" in users_js
    assert "/admin/instances/${encodeURIComponent(uname)}/restart" in users_js
    assert "instance_restart:" in core_js and "session_delete:" in core_js


def test_audit_accepts_session_delete_from_instance_token(chain_platform, monkeypatch):
    main_mod = chain_platform["main"]
    tc = chain_platform["client"]

    monkeypatch.setattr(main_mod, "_users_directory", lambda: {"admin": True, "alice": True})
    r = tc.post(
        "/api/audit",
        json={"action": "session_delete", "target": "sess-demo-01", "detail": {"source": "workspace"}},
        headers={"Authorization": "token tok-alice"},
    )
    assert r.status_code == 200, r.text
    events = main_mod.audit_store.list(limit=10)
    assert any(
        e["action"] == "session_delete" and e["actor"] == "alice" and e["target"] == "sess-demo-01"
        for e in events
    )


def test_front_proxy_owner_visit_avoids_verify_inspector_403():
    fp_path = (DEPLOY_DIR / "instance/front-proxy.cjs").as_posix()
    script = f"""
const assert = require("node:assert/strict");
const EventEmitter = require("node:events");
const http = require("node:http");

const calls = [];
http.request = (urlObj, opts, cb) => {{
  const href = typeof urlObj === "string" ? urlObj : urlObj.href;
  calls.push({{ href, headers: opts && opts.headers ? opts.headers : {{}} }});
  const req = new EventEmitter();
  req.destroy = () => {{}};
  req.end = () => {{
    const resp = new EventEmitter();
    let statusCode = 404;
    let body = "{{}}";
    if (href.includes("/__dsh_hub_visitor__")) {{
      const ck = String((opts && opts.headers && opts.headers.cookie) || "");
      if (ck.includes("owner-ok")) {{
        statusCode = 200;
        body = JSON.stringify({{ authenticated: true, username: "alice", admin: false }});
      }} else if (ck.includes("bob-visit")) {{
        statusCode = 200;
        body = JSON.stringify({{ authenticated: true, username: "bob", admin: false }});
      }} else {{
        statusCode = 401;
        body = JSON.stringify({{ authenticated: false }});
      }}
    }} else if (href.includes("/api/internal/verify-inspector")) {{
      statusCode = 200;
      body = JSON.stringify({{ is_admin: true, inspect_mode: true, allowed: true }});
    }}
    resp.statusCode = statusCode;
    process.nextTick(() => {{
      cb(resp);
      resp.emit("data", Buffer.from(body));
      resp.emit("end");
    }});
  }};
  return req;
}};

process.env.JUPYTERHUB_USER = "alice";
process.env.DSH_PLATFORM_URL = "http://platform.mock:8082/services/platform";
process.env.JUPYTERHUB_API_TOKEN = "hub-tok-123";

const fp = require({json.dumps(fp_path)});

(async () => {{
  // 1. 属主仅带 Hub Cookie（无 dsh-platform-session）：只打本机 __dsh_hub_visitor__，严禁请求 verify-inspector
  calls.length = 0;
  const ownerId = await fp.resolveVisitorIdentity({{
    url: "/user/alice/api/ping",
    headers: {{ host: "dsh.test", cookie: "jupyterhub-user-alice=owner-ok" }},
  }});
  assert.deepEqual(ownerId, {{ authenticated: true, username: "alice", isAdmin: false }});
  assert.equal(calls.filter((c) => c.href.includes("verify-inspector")).length, 0);
  assert.equal(calls.filter((c) => c.href.includes("__dsh_hub_visitor__")).length, 1);

  // 2. 跨人访问（bob 访问 alice 实例）：必须向平台 verify-inspector 核验管理员巡检授权
  calls.length = 0;
  const crossId = await fp.resolveVisitorIdentity({{
    url: "/user/alice/api/ping",
    headers: {{ host: "dsh.test", cookie: "jupyterhub-user-alice=bob-visit" }},
  }});
  assert.deepEqual(crossId, {{ authenticated: true, username: "bob", isAdmin: true }});
  assert.equal(calls.filter((c) => c.href.includes("verify-inspector")).length, 1);

  // 3. 无效 Hub Cookie 且无 dsh-platform-session：不误刷 verify-inspector
  calls.length = 0;
  const anonId = await fp.resolveVisitorIdentity({{
    url: "/user/alice/api/ping",
    headers: {{ host: "dsh.test", cookie: "jupyterhub-user-alice=expired" }},
  }});
  assert.deepEqual(anonId, {{ authenticated: false, username: "", isAdmin: false }});
  assert.equal(calls.filter((c) => c.href.includes("verify-inspector")).length, 0);
}})().catch((e) => {{
  console.error(e);
  process.exit(1);
}});
"""
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_univer_office_prefetch_uses_index_html(tmp_path):
    cb = _load_mod("community_bundles_check", DEPLOY_DIR / "instance/community-bundles.py")
    pkg = tmp_path / "dsh-univer-office"
    (pkg / "lib").mkdir(parents=True)
    # 构造仅包含 apply 锚点的最小 client.js，验证补丁实际写入 ${viewerRoot}index.html
    (pkg / "lib/client.js").write_text(
        "    function apply(ctx) {\n"
        "      const getViewerLocale = () => viewerLocaleOf(ctx.locale.getSnapshot().active);\n"
        "    }\n",
        encoding="utf-8",
    )
    cb._patch_dsh_univer_office(pkg)
    patched = (pkg / "lib/client.js").read_text(encoding="utf-8")
    assert 'fetch(`${viewerRoot}index.html`, { credentials: "same-origin", priority: "low" })' in patched
    assert "fetch(viewerRoot," not in patched


def test_library_indexer_skips_empty_text_and_retries_llm_timeout(chain_platform, monkeypatch):
    from app.library import personal_doc_id

    main_mod = chain_platform["main"]
    store = main_mod.library_store

    # 1. 同步 1 份无正文图片(.png) 与 1 份正文文档(.md) 至个人空间
    store.sync_personal_items(
        "alice",
        [
            {
                "rel_path": "资料/架构图.png",
                "title": "架构图.png",
                "ext": ".png",
                "size_bytes": 1024,
                "content_text": "",
                "updated_at": "2026-12-13T00:00:00Z",
            },
            {
                "rel_path": "资料/值班规范.md",
                "title": "值班规范.md",
                "ext": ".md",
                "size_bytes": 256,
                "content_text": "# 值班规范\n每日 08:30 交接班并核对告警清单。\n",
                "updated_at": "2026-12-13T00:00:00Z",
            },
        ],
    )
    png_id = personal_doc_id("alice", "资料/架构图.png")
    md_id = personal_doc_id("alice", "资料/值班规范.md")

    # 初始结构化入库：图片直接为 skipped，文本文档为 structural_ready
    st0 = store.get_global_index_status()
    assert st0["counts"]["skipped"] == 1
    assert st0["counts"]["structural_ready"] == 1
    assert st0["counts"]["failed"] == 0

    # 2. 模拟云端历史脏状态：把 .png 行人为标成 failed，再运行增量扫描 -> 自动恢复 skipped 且 0 failed
    with main_mod.engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE library_doc_index SET index_status = 'failed',"
                " index_error = '文档正文为空，无法生成语义摘要' WHERE doc_id = :did"
            ),
            {"did": png_id},
        )

    llm_calls: list[str] = []

    def _ok_llm(prompt: str, tier_id: str) -> str:
        llm_calls.append(tier_id)
        return json.dumps(
            {
                "summary": "明确了每日交接班时间与告警核对要求。",
                "keywords": ["值班", "交接班"],
                "section_briefs": {"sec_1": "每日 08:30 交接班并核对告警。"},
            },
            ensure_ascii=False,
        )

    res = store.night_scheduler.run_incremental_scan(llm_call_fn=_ok_llm, reason="test_fix")
    assert res["skipped"] == 1
    assert res["succeeded"] == 1
    assert res["failed"] == 0

    st1 = store.get_global_index_status()
    assert st1["counts"]["skipped"] == 1
    assert st1["counts"]["ready"] == 1
    assert st1["counts"]["failed"] == 0

    # 二次非强制扫描应直接跳过已 skipped 与 ready 的未改动文档
    res_again = store.night_scheduler.run_incremental_scan(llm_call_fn=_ok_llm, reason="test_noop")
    assert res_again["processed"] == 0

    # 3. Fail-Loud 守护：正文文档大模型真实报错时必须标红 failed
    def _fail_llm(prompt: str, tier_id: str) -> str:
        raise RuntimeError("upstream_502_boom")

    res_fail = store.night_scheduler.run_incremental_scan(
        doc_ids=[md_id], force=True, llm_call_fn=_fail_llm, reason="test_fail_loud"
    )
    assert res_fail["failed"] == 1
    st2 = store.get_global_index_status()
    assert st2["counts"]["failed"] == 1
    assert any(item["doc_id"] == md_id and "upstream_502_boom" in item["error"] for item in st2["recent_failures"])

    # 4. _sync_llm_summarize_for_library 动态读取 gateway_resilience 超时并在瞬态超时时重试一次
    monkeypatch.setattr(
        main_mod,
        "load_gateway_resilience",
        lambda _eng: {"timeout_sec": 95, "num_retries": 1},
    )
    monkeypatch.setattr(main_mod, "_resolve_exact_tier_nodes", lambda _m: [])
    monkeypatch.setattr(time, "sleep", lambda _s: None)

    captured_timeouts: list[float] = []
    attempts = {"n": 0}

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            captured_timeouts.append(float(kwargs.get("timeout") or 0))

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def post(self, url, **kwargs):
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise httpx.ReadTimeout("timed out")
            return httpx.Response(
                200,
                request=httpx.Request("POST", url),
                json={"choices": [{"message": {"content": '{"summary":"重试后成功","keywords":["值班"]}'}}]},
            )

    monkeypatch.setattr(httpx, "Client", _FakeClient)
    reply = main_mod._sync_llm_summarize_for_library("请总结", "fast")
    assert "重试后成功" in reply
    assert attempts["n"] == 2
    assert captured_timeouts == [95.0, 95.0]


def test_ui_kit_warm_session_and_restart_helper(tmp_path):
    ui_src = DEPLOY_DIR / "instance/ui-kit/src"
    raw_utils = (ui_src / "utils.js").read_text(encoding="utf-8")
    # 剥离 react 依赖并将所有相对 ./xxx.js 重写为真实 file:// URI，纯 Node ESM 直接执行真实 utils.js 函数
    shim_utils = raw_utils.replace(
        "import { useEffect, useRef, useState } from 'react';",
        "const useEffect = () => {}; const useRef = (v) => ({ current: v }); const useState = (v) => [v, () => {}];",
    )
    shim_utils = re.sub(
        r"""(['"])\.\/([^'"]+\.js)\1""",
        lambda m: json.dumps((ui_src / m.group(2)).as_uri()),
        shim_utils,
    )
    test_mod = tmp_path / "utils_runtime.mjs"
    test_mod.write_text(shim_utils, encoding="utf-8")
    utils_url = test_mod.as_uri()
    script = f"""
import assert from "node:assert/strict";
import {{ warmSession, requestSelfInstanceRestart }} from {json.dumps(utils_url)};

const dispatched = [];
globalThis.window = {{
  location: {{ pathname: "/user/alice/", href: "https://dsh.test/user/alice/", origin: "https://dsh.test" }},
  dispatchEvent(ev) {{ dispatched.push(ev.type); }},
}};
globalThis.location = globalThis.window.location;
globalThis.CustomEvent = class CustomEvent {{
  constructor(type) {{ this.type = type; }}
}};

const jsonResp = (status, obj) => ({{
  ok: status >= 200 && status < 300,
  status,
  headers: new Headers({{ "content-type": "application/json" }}),
  json: async () => obj,
  text: async () => JSON.stringify(obj),
}});

// 1. warmSession 在 oauth_login 后 whoami 仍 401 时必须返回 false 且不误标 ready=true
globalThis.fetch = async (url) => {{
  if (String(url).includes("/api/whoami")) return jsonResp(401, {{}});
  return {{ ok: true, status: 200, headers: new Headers({{}}), text: async () => "" }};
}};
const okFail = await warmSession("/services/platform", true);
assert.equal(okFail, false, "whoami 失败绝不能返回 true");

// 2. requestSelfInstanceRestart 成功时抑制看门狗并跳 spawn_url
let restartCalledWithSuppressed = false;
dispatched.length = 0;
globalThis.fetch = async (url) => {{
  if (String(url).includes("/api/whoami")) {{
    return jsonResp(200, {{ username: "alice", roles: [] }});
  }}
  if (String(url).includes("/api/instance/restart")) {{
    restartCalledWithSuppressed = globalThis.__DSH_INTENTIONAL_RESTART === true;
    return jsonResp(200, {{ ok: true, spawn_url: "/hub/spawn/alice" }});
  }}
  return jsonResp(200, {{}});
}};
await requestSelfInstanceRestart("/services/platform", {{ username: "alice" }});
assert.equal(restartCalledWithSuppressed, true);
assert.equal(globalThis.__DSH_INTENTIONAL_RESTART, true);
assert.ok(dispatched.includes("dsh:intentional-restart"));
assert.equal(globalThis.window.location.href, "/hub/spawn/alice");

// 3. requestSelfInstanceRestart 失败时自动恢复看门狗
dispatched.length = 0;
globalThis.fetch = async (url) => {{
  if (String(url).includes("/api/whoami")) {{
    return jsonResp(200, {{ username: "alice", roles: [] }});
  }}
  return jsonResp(500, {{ error: "boom" }});
}};
await assert.rejects(() => requestSelfInstanceRestart("/services/platform", {{ username: "alice" }}));
assert.equal(globalThis.__DSH_INTENTIONAL_RESTART, false);
assert.ok(dispatched.includes("dsh:intentional-restart-cancel"));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
