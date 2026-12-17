"""回归单测：弹性容器冻结秒醒池、业务应用按需开关与直出申请上架、内网源去 macOS、表单对齐与底座离线运行时（v1.2.5）。"""

from __future__ import annotations

import importlib.util
import json
import socket
import sys
import threading
import time
import types
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "deploy/platform") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "deploy/platform"))


def _load_guardian(monkeypatch, tmp_path: Path):
    if "docker" not in sys.modules:
        monkeypatch.setitem(sys.modules, "docker", types.SimpleNamespace())
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://127.0.0.1:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "test-hub-tok")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "test-pf-tok")
    monkeypatch.setenv("DSH_PAUSED_STATE_FILE", str(tmp_path / "paused-users.json"))
    monkeypatch.setenv("DSH_PAUSE_ENABLED", "1")
    monkeypatch.setenv("DSH_PAUSE_IDLE_SECONDS", "60")
    monkeypatch.setenv("DSH_PAUSE_MIN_FREE_MEM_PCT", "20")
    monkeypatch.setenv("CONFIGPROXY_AUTH_TOKEN", "chp-test-secret")
    spec = importlib.util.spec_from_file_location(
        f"guardian_pause_test_{tmp_path.name}",
        REPO_ROOT / "deploy/hub/guardian.py",
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


class _FakeContainer:
    def __init__(self, name: str, *, paused: bool = False, ip: str = "172.18.0.99"):
        self.id = f"cid-{name}"
        self.name = name
        self.labels = {}
        self._paused = paused
        self.pause_calls = 0
        self.unpause_calls = 0
        self.client = None
        self._ip = ip

    @property
    def status(self):
        return "paused" if self._paused else "running"

    @property
    def attrs(self):
        return {
            "State": {"Running": True, "Paused": self._paused, "StartedAt": "2026-12-16T08:00:00Z"},
            "NetworkSettings": {"Networks": {"dsh-web-internal": {"IPAddress": self._ip}}},
        }

    def pause(self):
        self.pause_calls += 1
        self._paused = True

    def unpause(self):
        self.unpause_calls += 1
        self._paused = False


def test_guardian_pause_unpause_and_chp_rollback(monkeypatch, tmp_path):
    """验证暂停写状态+切 CHP、CHP 失败自动回滚解冻防 504、正常解冻清状态并恢复 CHP 路由。"""
    g = _load_guardian(monkeypatch, tmp_path)
    ctr = _FakeContainer("dsh-web-alice")
    chp_routes = {
        "/user/alice/": {"target": "http://172.18.0.21:8888", "jupyterhub": True},
    }
    chp_fail = {"flag": False}
    audits = []

    monkeypatch.setattr(g, "_find_instance_container", lambda cname: ("local", ctr) if cname == "dsh-web-alice" else (None, None))
    monkeypatch.setattr(g, "_chp_get_routes", lambda timeout=5.0: dict(chp_routes))

    def _fake_chp_set(routespec, target, data=None, timeout=5.0):
        if chp_fail["flag"]:
            return False
        chp_routes[routespec] = {"target": target, **(data or {})}
        return True

    monkeypatch.setattr(g, "_chp_set_route", _fake_chp_set)
    monkeypatch.setattr(g, "_wait_tcp_ready", lambda url, timeout_sec=1.5: True)
    monkeypatch.setattr(g, "_bump_hub_activity_async", lambda u: None)
    monkeypatch.setattr(g, "_post_platform_audit_async", lambda a, actor, target="instance", detail=None: audits.append((a, actor)))

    # 1. CHP 切换失败时必须回滚解冻，绝不遗留无唤醒代理的冻结容器
    chp_fail["flag"] = True
    code_fail, obj_fail = g._pause_user_instance("alice", reason="idle")
    assert code_fail == 502
    assert ctr._paused is False
    assert "alice" not in g._load_paused_map()

    # 2. 正常冻结：容器暂停 + 状态文件记录原目标 + CHP 改指向 wake-proxy
    chp_fail["flag"] = False
    code_ok, obj_ok = g._pause_user_instance("alice", reason="idle")
    assert code_ok == 200 and obj_ok["paused"] is True
    assert ctr._paused is True
    assert chp_routes["/user/alice/"]["target"] == "http://127.0.0.1:8091"
    saved = g._load_paused_map()
    assert saved["alice"]["orig_target"] == "http://172.18.0.21:8888"

    # 3. 解冻：恢复容器 + 清理状态文件 + 恢复 CHP 路由 + 记录审计
    code_unp, obj_unp = g._unpause_user_instance("alice", reason="traffic")
    assert code_unp == 200 and obj_unp["unpaused"] is True
    assert ctr._paused is False
    assert chp_routes["/user/alice/"]["target"] == "http://172.18.0.21:8888"
    assert "alice" not in g._load_paused_map()
    assert ("instance_pause", "alice") in audits
    assert ("instance_unpause", "alice") in audits


def test_guardian_transparent_http_and_websocket_wake_proxy(monkeypatch, tmp_path):
    """真实回环网络验证：并发 HTTP 请求命中唤醒代理时合并为单次 unpause 并透明返回 200，WebSocket Upgrade 双向中继零 504。"""
    g = _load_guardian(monkeypatch, tmp_path)

    # 启动真实本地 mock 实例上游（支持 HTTP 与 raw WebSocket 101 握手）
    class _MockUpstreamHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if str(self.headers.get("Upgrade") or "").lower() == "websocket":
                self.wfile.write(
                    b"HTTP/1.1 101 Switching Protocols\r\n"
                    b"Upgrade: websocket\r\n"
                    b"Connection: Upgrade\r\n\r\n"
                )
                self.wfile.flush()
                data = self.connection.recv(64)
                if data:
                    self.connection.sendall(b"ECHO:" + data)
                return
            payload = json.dumps({"ok": True, "path": self.path, "cookie": self.headers.get("Cookie", "")}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    upstream_srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockUpstreamHandler)
    up_port = upstream_srv.server_address[1]
    threading.Thread(target=upstream_srv.serve_forever, daemon=True).start()

    proxy_srv = ThreadingHTTPServer(("127.0.0.1", 0), g.Handler)
    px_port = proxy_srv.server_address[1]
    threading.Thread(target=proxy_srv.serve_forever, daemon=True).start()

    try:
        ctr = _FakeContainer("dsh-web-alice", paused=True)
        chp_routes = {"/user/alice/": {"target": f"http://127.0.0.1:{px_port}", "jupyterhub": True}}
        g._set_paused_user(
            "alice",
            {
                "username": "alice",
                "paused_at": time.time() - 120,
                "orig_target": f"http://127.0.0.1:{up_port}",
                "routespec": "/user/alice/",
                "route_data": {"jupyterhub": True},
                "node": "local",
                "container": "dsh-web-alice",
            },
        )
        monkeypatch.setattr(g, "_find_instance_container", lambda cname: ("local", ctr) if cname == "dsh-web-alice" else (None, None))
        monkeypatch.setattr(g, "_chp_set_route", lambda rs, tgt, data=None, timeout=5.0: chp_routes.__setitem__(rs, {"target": tgt}) or True)
        monkeypatch.setattr(g, "_bump_hub_activity_async", lambda u: None)
        monkeypatch.setattr(g, "_post_platform_audit_async", lambda *a, **kw: None)

        # 0. 安全门禁验证：匿名请求（无会话 Cookie / Authorization）直接 302 登录页且不解冻容器；点段穿越返回 404
        class _NoRedir(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        no_redir_opener = urllib.request.build_opener(_NoRedir)
        try:
            no_redir_opener.open(f"http://127.0.0.1:{px_port}/user/alice/api/ping", timeout=5)
            raise AssertionError("匿名请求应返回 302 跳转登录页")
        except urllib.error.HTTPError as he:
            assert he.code == 302
            assert "/hub/login?next=" in str(he.headers.get("Location") or "")
        assert ctr.unpause_calls == 0 and ctr._paused is True

        try:
            urllib.request.urlopen(f"http://127.0.0.1:{px_port}/user/%2e%2e/secret", timeout=5)
            raise AssertionError("点段用户名应返回 404")
        except urllib.error.HTTPError as he:
            assert he.code == 404

        # 并发 5 个已认证请求同时命中唤醒代理，验证只触发 1 次 unpause 且 5/5 返回 200
        results = []
        errs = []

        def _hit(idx: int):
            try:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{px_port}/user/alice/api/ping?i={idx}",
                    headers={"Cookie": "jupyterhub-user-alice=ok"},
                )
                with urllib.request.urlopen(req, timeout=5) as r:
                    results.append((r.status, json.loads(r.read().decode("utf-8"))))
            except Exception as exc:
                errs.append(exc)

        threads = [threading.Thread(target=_hit, args=(i,)) for i in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=8)

        assert not errs, f"Proxy errors: {errs}"
        assert len(results) == 5
        assert all(st == 200 and body["ok"] and body["cookie"] == "jupyterhub-user-alice=ok" for st, body in results)
        assert ctr.unpause_calls == 1
        assert chp_routes["/user/alice/"]["target"] == f"http://127.0.0.1:{up_port}"

        # 超大请求体拦截返回 413（防 hub 2G 内存 OOM）
        monkeypatch.setenv("DSH_WAKE_PROXY_MAX_BODY_MB", "1")
        try:
            req_big = urllib.request.Request(
                f"http://127.0.0.1:{px_port}/user/alice/api/upload",
                data=b"x" * 16,
                headers={
                    "Cookie": "jupyterhub-user-alice=ok",
                    "Content-Length": str(2 * 1024 * 1024),
                },
                method="POST",
            )
            urllib.request.urlopen(req_big, timeout=5)
            raise AssertionError("超限 Content-Length 应返回 413")
        except urllib.error.HTTPError as he:
            assert he.code == 413
        monkeypatch.delenv("DSH_WAKE_PROXY_MAX_BODY_MB", raising=False)

        # 再测试带会话 Cookie 的 WebSocket 升级帧透传（含 selectors 中继）
        with socket.create_connection(("127.0.0.1", px_port), timeout=5) as s:
            s.sendall(
                b"GET /user/alice/ws HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\n"
                b"Cookie: jupyterhub-user-alice=ok\r\n"
                b"Connection: Upgrade\r\n"
                b"Upgrade: websocket\r\n"
                b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                b"Sec-WebSocket-Version: 13\r\n\r\n"
            )
            head = s.recv(1024)
            assert b"101 Switching Protocols" in head
            s.sendall(b"PING")
            echo = s.recv(64)
            assert echo == b"ECHO:PING"
    finally:
        proxy_srv.shutdown()
        proxy_srv.server_close()
        upstream_srv.shutdown()
        upstream_srv.server_close()


def test_guardian_pause_loop_lru_eviction_and_schedule_fast_unpause(monkeypatch, tmp_path):
    """验证闲置自动冻结避让保活/定时保护用户、低内存按最久冻结 LRU 淘汰非保活用户，以及定时任务优先秒级解冻。"""
    g = _load_guardian(monkeypatch, tmp_path)
    old_ts = (datetime.now(timezone.utc) - timedelta(minutes=45)).isoformat().replace("+00:00", "Z")
    fresh_ts = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat().replace("+00:00", "Z")

    ctrs = {
        "dsh-web-alice": _FakeContainer("dsh-web-alice"),
        "dsh-web-bob": _FakeContainer("dsh-web-bob"),
        "dsh-web-vip": _FakeContainer("dsh-web-vip"),
        "dsh-web-cronu": _FakeContainer("dsh-web-cronu"),
        "dsh-web-active": _FakeContainer("dsh-web-active"),
    }
    chp_routes = {
        f"/user/{u}/": {"target": f"http://172.18.0.{i+10}:8888", "jupyterhub": True}
        for i, u in enumerate(("alice", "bob", "vip", "cronu", "active"))
    }
    deleted_servers = []

    monkeypatch.setattr(g, "_find_instance_container", lambda cname: ("local", ctrs.get(cname)) if cname in ctrs else (None, None))
    monkeypatch.setattr(g, "_chp_get_routes", lambda timeout=5.0: dict(chp_routes))
    monkeypatch.setattr(g, "_chp_set_route", lambda rs, tgt, data=None, timeout=5.0: chp_routes.__setitem__(rs, {"target": tgt}) or True)
    monkeypatch.setattr(g, "_wait_tcp_ready", lambda url, timeout_sec=1.5: True)
    monkeypatch.setattr(g, "_bump_hub_activity_async", lambda u: None)
    monkeypatch.setattr(g, "_post_platform_audit_async", lambda *a, **kw: None)
    monkeypatch.setattr(g, "_fetch_keep_alive_users_checked", lambda max_stale_sec=300.0: (True, {"vip"}))
    monkeypatch.setattr(g, "_fetch_schedule_plan", lambda run, pend: {"protected_users": ["cronu"], "wake_users": [], "stop_users": []})
    monkeypatch.setattr(g, "parse_worker_docker_hosts", lambda env_map=None: [])
    monkeypatch.setattr(g, "_host_memory_summary", lambda: {"total_mb": 16000.0, "available_mb": 8000.0, "available_pct": 50.0})
    monkeypatch.setattr(
        g,
        "_list_hub_users_activity",
        lambda: [
            {"name": "alice", "last_activity": old_ts, "servers": {"": {"ready": True, "last_activity": old_ts}}},
            {"name": "bob", "last_activity": old_ts, "servers": {"": {"ready": True, "last_activity": old_ts}}},
            {"name": "vip", "last_activity": old_ts, "servers": {"": {"ready": True, "last_activity": old_ts}}},
            {"name": "cronu", "last_activity": old_ts, "servers": {"": {"ready": True, "last_activity": old_ts}}},
            {"name": "active", "last_activity": fresh_ts, "servers": {"": {"ready": True, "last_activity": fresh_ts}}},
        ],
    )

    res1 = g._pause_and_lru_once()
    assert set(res1["paused"]) == {"alice", "bob"}
    assert ctrs["dsh-web-alice"]._paused is True
    assert ctrs["dsh-web-bob"]._paused is True
    assert ctrs["dsh-web-vip"]._paused is False
    assert ctrs["dsh-web-cronu"]._paused is False
    assert ctrs["dsh-web-active"]._paused is False

    # 将 alice 设为更早冻结（LRU 最久），随后模拟宿主机内存跌破 20%
    pmap = g._load_paused_map()
    pmap["alice"]["paused_at"] = 1000.0
    pmap["bob"]["paused_at"] = 2000.0
    g._save_paused_map_atomic(pmap)

    monkeypatch.setattr(g, "_host_memory_summary", lambda: {"total_mb": 16000.0, "available_mb": 2000.0, "available_pct": 12.5})
    monkeypatch.setattr(g, "_hub_delete", lambda path, timeout=30.0: deleted_servers.append(path) or 204)

    code_ev, res_ev = g._evict_lru_paused(count=1, only_if_low_memory=True, reason="low_mem")
    assert code_ev == 200
    assert res_ev["evicted"] == ["alice"]
    assert "/users/alice/server" in deleted_servers
    assert ctrs["dsh-web-alice"]._paused is False  # 停机前已先解冻，防 Docker 409
    assert ctrs["dsh-web-bob"]._paused is True

    # 定时任务唤醒冻结中的 bob：优先秒级解冻而非调用 Hub spawn
    acks = []
    monkeypatch.setattr(g, "_list_hub_server_states", lambda: ({"bob", "active"}, set()))
    monkeypatch.setattr(g, "_fetch_schedule_plan", lambda awake, pend: {"wake_users": ["bob"], "stop_users": []})
    monkeypatch.setattr(g, "_ack_schedule_action", lambda u, act: acks.append((u, act)) or True)
    sw = g._schedule_wake_once()
    assert sw["woke"] == ["bob"]
    assert ctrs["dsh-web-bob"]._paused is False
    assert ("bob", "woke") in acks


def test_hub_elastic_pause_proxy_and_spawner_unpause_before_stop(tmp_path):
    """静态+动态双重验证 pause_state.py 跨进程文件锁、jupyterhub_config.py ElasticPauseProxy 与先解冻后停机。"""
    src = (REPO_ROOT / "deploy/hub/jupyterhub_config.py").read_text("utf-8")
    assert "class ElasticPauseProxy" in src
    assert "async def get_all_routes" in src
    assert "c.ConfigurableHTTPProxy.auth_token = _CHP_AUTH_TOKEN" in src
    assert "_best_effort_unpause_before_stop" in src
    assert "_request_guardian_evict_lru" in src
    assert 'item.get("State") in ("running", "paused")' in src
    assert "DSH_PAUSE_ENABLED" in src
    assert "DSH_PAUSE_IDLE_SECONDS" in src
    assert "DSH_PAUSE_MIN_FREE_MEM_PCT" in src

    # 验证共享 pause_state.py 的跨进程文件锁与防点段穿越解析
    if str(REPO_ROOT / "deploy/hub") not in sys.path:
        sys.path.insert(0, str(REPO_ROOT / "deploy/hub"))
    import pause_state

    assert pause_state.extract_user_from_routespec("/user/dengjunlin/") == "dengjunlin"
    assert pause_state.extract_user_from_routespec("/user/dengjunlin") == "dengjunlin"
    assert pause_state.extract_user_from_routespec("/user/..") == ""
    assert pause_state.extract_user_from_routespec("/services/platform/") == ""
    assert pause_state.is_pause_pool_enabled({"DSH_PAUSE_ENABLED": "1"}) is True
    assert pause_state.is_pause_pool_enabled({"DSH_PAUSE_ENABLED": "0"}) is False
    assert pause_state.pause_hard_stop_seconds({}) == 14400
    assert pause_state.pause_hard_stop_seconds({"DSH_PAUSE_HARD_STOP_SECONDS": "0"}) == 0
    assert pause_state.pause_hard_stop_seconds({"DSH_PAUSE_HARD_STOP_SECONDS": "3600"}) == 3600

    sf = str(tmp_path / "paused-lock-test.json")
    pause_state.set_paused_user("alice", {"orig_target": "http://172.18.0.5:8888"}, sf)
    pause_state.set_paused_user("bob", {"orig_target": "http://172.18.0.6:8888"}, sf)
    assert set(pause_state.load_paused_map(sf).keys()) == {"alice", "bob"}
    pause_state.remove_paused_user("alice", sf)
    assert set(pause_state.load_paused_map(sf).keys()) == {"bob"}


def test_ui_polish_mirrors_no_macos_and_base_image_runtime():
    """验证业务应用开关与直出申请上架 UI、内网源零 macOS、表单对齐类与底座镜像离线办公/Playwright 运行时。"""
    mirrors_jsx = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/toolbox/IntranetMirrorsPanel.jsx").read_text("utf-8")
    pypi_df = (REPO_ROOT / "deploy/pypi/Dockerfile").read_text("utf-8")
    inst_df = (REPO_ROOT / "deploy/instance/Dockerfile").read_text("utf-8")
    gate_mjs = (REPO_ROOT / "deploy/instance/browser-gate.mjs").read_text("utf-8")
    grid_jsx = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/toolbox/CatalogGrid.jsx").read_text("utf-8")
    ui_css = (REPO_ROOT / "deploy/instance/ui-kit/src/components.css").read_text("utf-8")
    ops_users_js = (REPO_ROOT / "deploy/platform/app/ops_ui/panels/users.js").read_text("utf-8")

    # 1. 内网源零 macOS，默认 Windows PowerShell
    assert "macOS" not in mirrors_jsx
    assert "macOS" not in pypi_df
    assert "useState('win')" in mirrors_jsx
    assert "Windows PowerShell" in mirrors_jsx

    # 2. 业务应用 Switch + 个人 .tgz 直出申请上架
    assert "catalog-switch-${it.item}" in grid_jsx
    assert "workshop-publish-${ws.slug}" in grid_jsx

    # 3. 表单对齐基础类
    assert ".q-form-grid" in ui_css
    assert "min-height: 20px;" in ui_css

    # 4. 底座镜像离线 Python 办公包 + 全局 Node playwright/tsx + CDP 流量保活
    from app.mirrors import GOLDEN_PYPI_PACKAGES

    assert "olefile" in GOLDEN_PYPI_PACKAGES and "defusedxml" in GOLDEN_PYPI_PACKAGES
    assert "olefile>=0.47" in inst_df and "defusedxml>=0.7.1" in inst_df
    assert "olefile>=0.47" in pypi_df and "defusedxml>=0.7.1" in pypi_df
    assert "NODE_PATH=/usr/local/lib/node_modules" in inst_df
    assert "tsx@4.19.3" in inst_df and "/usr/local/lib/node_modules/playwright" in inst_df
    assert "chromium.launch" in inst_df and "node_probe" in inst_df
    assert 'upstream.on("data", touchCdp)' in gate_mjs and 'client.on("data", touchCdp)' in gate_mjs
    assert "if (!ok || client.destroyed)" in gate_mjs

    # 5. /ops 用户状态支持 已冻结（秒醒）且实例运行配额表单暴露完整容器冻结与预热参数
    assert "已冻结（秒醒）" in ops_users_js
    for field_name in (
        "pause_enabled",
        "pause_idle_minutes",
        "pause_hard_stop_minutes",
        "pause_min_free_mem_pct",
        "pause_max_paused",
        "prewarm_enabled",
        "prewarm_max_instances",
        "prewarm_max_per_worker",
    ):
        assert field_name in ops_users_js


def test_ops_runtime_quotas_container_pause_and_prewarm_live_sync(monkeypatch, tmp_path):
    """验证 /ops 在线调整容器冻结池与预热参数后，platform 校验持久化且 guardian 免重启热生效（关闭时自动解冻）。"""
    import importlib
    from sqlalchemy import text
    from starlette.testclient import TestClient

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'pf-quotas.sqlite').as_posix()}")
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_PLATFORM_ADMINS", "admin")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://127.0.0.1:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "test-hub-tok-quotas")
    monkeypatch.setenv("JUPYTERHUB_SERVICE_PREFIX", "/services/platform/")
    monkeypatch.setenv("JUPYTERHUB_OAUTH_CALLBACK_URL", "/services/platform/oauth_callback")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "test-secret-quotas")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-tok-quotas")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "http://127.0.0.1:31081")
    monkeypatch.setenv("DSH_ADMIN_USER", "admin")

    import app.main as main_mod

    importlib.reload(main_mod)
    with main_mod.engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS isc_users (user_id TEXT PRIMARY KEY, login_name TEXT, real_name TEXT, user_status TEXT, bizorg_id TEXT, position_name TEXT, position_code TEXT DEFAULT '', duty TEXT DEFAULT '', employ_no TEXT DEFAULT '', base_org_id TEXT DEFAULT '', email TEXT DEFAULT '', mobile TEXT DEFAULT '', job TEXT DEFAULT '', is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS isc_bizorgs (bizorg_id TEXT PRIMARY KEY, bizorg_name TEXT, parent_bizorg_id TEXT, bizorg_type TEXT, bizorg_code TEXT DEFAULT '', short_name TEXT DEFAULT '', bizorg_catlog TEXT DEFAULT '', sort_no TEXT DEFAULT '', base_org_code TEXT DEFAULT '', bizorg_desc TEXT DEFAULT '', is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT)"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS isc_user_orgs (user_id TEXT, bizorg_id TEXT, is_primary INTEGER DEFAULT 0, update_date TEXT DEFAULT '', PRIMARY KEY (user_id, bizorg_id))"))
        conn.execute(text("CREATE TABLE IF NOT EXISTS seen_users (username TEXT PRIMARY KEY, source TEXT, last_seen TEXT)"))
    from app.foundation import IscSyncStore, RoleStore

    IscSyncStore(main_mod.engine).apply("syncUser", [{"USER_ID": "u_admin", "LOGIN_NAME": "admin", "REAL_NAME": "管理员", "USER_STATUS": "1"}])
    main_mod._seed_internal_roles()
    RoleStore(main_mod.engine).grant("admin", "platform-admin")
    adm_h = {"Cookie": f"dsh-platform-session={main_mod.signer.dumps({'u': 'admin'})}"}
    with TestClient(main_mod.app) as tc:
        # 1. 默认值包含 0-Swap 4 小时硬回收（240 分钟）与预热池配置
        r0 = tc.get("/services/platform/api/admin/runtime-quotas", headers=adm_h)
        assert r0.status_code == 200
        q0 = r0.json()["quotas"]
        assert q0["pause_enabled"] is True
        assert q0["pause_idle_minutes"] == 30
        assert q0["pause_hard_stop_minutes"] == 240
        assert q0["pause_min_free_mem_pct"] == 20.0
        assert q0["pause_max_paused"] == 0
        assert q0["prewarm_enabled"] is True
        assert q0["prewarm_max_instances"] == 12
        assert q0["prewarm_max_per_worker"] == 0

        # 2. 越界参数拦截返回 400 中文错误
        assert tc.post("/services/platform/api/admin/runtime-quotas", headers=adm_h, json={"pause_idle_minutes": 0}).status_code == 400
        assert tc.post("/services/platform/api/admin/runtime-quotas", headers=adm_h, json={"pause_hard_stop_minutes": 9999}).status_code == 400
        assert tc.post("/services/platform/api/admin/runtime-quotas", headers=adm_h, json={"pause_min_free_mem_pct": 95}).status_code == 400
        assert tc.post("/services/platform/api/admin/runtime-quotas", headers=adm_h, json={"prewarm_max_instances": 0}).status_code == 400

        # 3. 合法更新保存后，/api/admin/runtime-quotas 与内部 /api/runtime-quotas 立即反映新策略
        r_set = tc.post(
            "/services/platform/api/admin/runtime-quotas",
            headers=adm_h,
            json={
                "pause_enabled": False,
                "pause_idle_minutes": 45,
                "pause_hard_stop_minutes": 180,
                "pause_min_free_mem_pct": 25.5,
                "pause_max_paused": 16,
                "prewarm_enabled": False,
                "prewarm_max_instances": 8,
                "prewarm_max_per_worker": 3,
            },
        )
        assert r_set.status_code == 200
        saved = r_set.json()["quotas"]
        assert saved["pause_enabled"] is False
        assert saved["pause_idle_minutes"] == 45
        assert saved["pause_hard_stop_minutes"] == 180
        assert saved["pause_min_free_mem_pct"] == 25.5
        assert saved["pause_max_paused"] == 16
        assert saved["prewarm_enabled"] is False
        assert saved["prewarm_max_instances"] == 8
        assert saved["prewarm_max_per_worker"] == 3

        r_int = tc.get(
            "/services/platform/api/runtime-quotas",
            headers={"Authorization": "token svc-tok-quotas"},
        )
        assert r_int.status_code == 200
        int_q = r_int.json()["quotas"]
        assert int_q["pause_enabled"] is False
        assert int_q["pause_hard_stop_minutes"] == 180
        assert int_q["prewarm_enabled"] is False
        assert int_q["prewarm_max_per_worker"] == 3

    # 4. guardian 实时消费 /ops 新参数；当 pause_enabled 被在线关停时自动解冻当前全部冻结容器防 504
    g = _load_guardian(monkeypatch, tmp_path)
    monkeypatch.setattr(g, "_fetch_runtime_quotas_cached", lambda max_age_sec=15.0: dict(int_q))
    assert g._is_pause_pool_enabled() is False
    assert g._pause_idle_seconds() == 45 * 60
    assert g._pause_hard_stop_seconds() == 180 * 60
    assert g._pause_min_free_mem_pct() == 25.5
    assert g._pause_max_paused() == 16
    assert g._is_auto_prewarm_enabled() is False
    assert g._resolve_prewarm_max_per_worker() == 3

    # 显式传入 env_map 时仍以 env_map 为准
    assert g._is_pause_pool_enabled({"DSH_PAUSE_ENABLED": "1"}) is True
    assert g._pause_hard_stop_seconds({"DSH_PAUSE_HARD_STOP_SECONDS": "0"}) == 0

    ctr = _FakeContainer("dsh-web-alice", paused=True)
    chp_routes = {"/user/alice/": {"target": "http://127.0.0.1:8091", "jupyterhub": True}}
    g._set_paused_user(
        "alice",
        {
            "username": "alice",
            "paused_at": time.time() - 60,
            "orig_target": "http://172.18.0.22:8888",
            "routespec": "/user/alice/",
            "route_data": {"jupyterhub": True},
            "node": "local",
            "container": "dsh-web-alice",
        },
    )
    monkeypatch.setattr(g, "_find_instance_container", lambda cname: ("local", ctr) if cname == "dsh-web-alice" else (None, None))
    monkeypatch.setattr(g, "_chp_set_route", lambda rs, tgt, data=None, timeout=5.0: chp_routes.__setitem__(rs, {"target": tgt}) or True)
    monkeypatch.setattr(g, "_wait_tcp_ready", lambda url, timeout_sec=1.5: True)
    monkeypatch.setattr(g, "_bump_hub_activity_async", lambda u: None)
    monkeypatch.setattr(g, "_post_platform_audit_async", lambda *a, **kw: None)

    res_dis = g._pause_and_lru_once()
    assert res_dis["disabled"] is True
    assert res_dis["unpaused"] == ["alice"]
    assert ctr._paused is False
    assert "alice" not in g._load_paused_map()
    assert chp_routes["/user/alice/"]["target"] == "http://172.18.0.22:8888"
