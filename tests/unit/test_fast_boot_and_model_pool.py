"""实例秒级启动四层加速与候选模型直连拨测 / 批量接入接口单元测试。

覆盖：
1. JupyterHub `IntranetSpawner.wait_up` 150ms 线性高频探活与 `poll_interval=2`（消除 2.5s~4.5s 指数退避空睡）；
2. `/api/internal/prewarm-candidates`（保活 -> 近期活跃 -> 管理员，严禁含未准入/停用账号）+ `guardian` 后台自动热池 + 登录即预拉起；
3. `start.sh` 单趟 Python 初始化、`.deploy-plugins-stamp` 0ms 跳过 `preinstall-plugins.sh`、延迟启动旁路守护与启动耗时日志；
4. `fulfill-plugins.sh` 稳态 0 临时文件单趟快路径、卸载/安装/同版本摘要重装与重置口令恢复黄金 Profile；
5. `ops_model_test` 未绑池候选模型直连真实端点拨测（400 自动剥离 `reasoning_effort`、错误敏感凭据脱敏）与 `POST /api/admin/model-pool` 原子批量接入。
"""

from __future__ import annotations

import asyncio
import http.server
import importlib
import json
import os
from pathlib import Path
import socketserver
import subprocess
import sys
import threading
import time
import types

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import text

REPO_ROOT = Path(__file__).resolve().parents[2]
PLATFORM_DIR = REPO_ROOT / "deploy" / "platform"
HUB_DIR = REPO_ROOT / "deploy" / "hub"
for _p in (str(PLATFORM_DIR), str(HUB_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _load_hub_config_isolated(monkeypatch, extra_env: dict[str, str] | None = None):
    """在无 dockerspawner/nativeauthenticator 的纯单测环境中安全加载 jupyterhub_config.py 核心定义。"""
    base_env = {
        "DSH_PUBLIC_ORIGIN": "http://10.0.0.10:31081",
        "DSH_ADMIN_USER": "admin",
        "DSH_INSTANCE_IMAGE": "dsh-web-instance:local",
        "DSH_INTERNAL_NETWORK": "dsh-web-internal",
        "DSH_LLM_GATEWAY_URL": "http://model-gateway:4000/v1",
        "LITELLM_MASTER_KEY": "sk-litellm-test",
        "LLM_MODELS": "[]",
        "DSH_PLATFORM_API_TOKEN": "pf-tok-test",
    }
    if extra_env:
        base_env.update(extra_env)
    for k, v in base_env.items():
        monkeypatch.setenv(k, v)

    class _CfgNode(dict):
        def __getattr__(self, name):
            if name not in self:
                self[name] = _CfgNode()
            return self[name]

        def __setattr__(self, name, value):
            self[name] = value

    cfg = _CfgNode()

    fake_intranet_auth = types.ModuleType("intranet_auth")
    fake_intranet_auth.AUDIT_HOOK = None
    fake_intranet_auth.IntranetAuthenticator = type("IntranetAuthenticator", (), {})

    fake_native = types.ModuleType("nativeauthenticator")
    fake_native.__file__ = str(HUB_DIR / "intranet_auth.py")

    fake_docker = types.ModuleType("docker")
    fake_docker_errors = types.ModuleType("docker.errors")

    class _FakeAPIError(Exception):
        status_code = 500

    fake_docker_errors.APIError = _FakeAPIError
    fake_docker.errors = fake_docker_errors
    fake_docker.APIClient = lambda *a, **kw: None

    fake_dockerspawner = types.ModuleType("dockerspawner")

    class _FakeDockerSpawner:
        http_timeout = 180
        super_wait_calls: list[tuple] = []

        async def wait_up(self, http=False, *args, **kwargs):
            self.super_wait_calls.append((http, args, kwargs))
            return "super-fallback"

    fake_dockerspawner.DockerSpawner = _FakeDockerSpawner

    fake_jhub = types.ModuleType("jupyterhub")
    fake_jhub_handlers = types.ModuleType("jupyterhub.handlers")
    fake_jhub_login = types.ModuleType("jupyterhub.handlers.login")
    fake_jhub_login.LogoutHandler = type("LogoutHandler", (), {"get": lambda self, *a, **kw: None})
    fake_jhub_handlers.login = fake_jhub_login
    fake_jhub.handlers = fake_jhub_handlers

    monkeypatch.setitem(sys.modules, "intranet_auth", fake_intranet_auth)
    monkeypatch.setitem(sys.modules, "nativeauthenticator", fake_native)
    monkeypatch.setitem(sys.modules, "docker", fake_docker)
    monkeypatch.setitem(sys.modules, "docker.errors", fake_docker_errors)
    monkeypatch.setitem(sys.modules, "dockerspawner", fake_dockerspawner)
    monkeypatch.setitem(sys.modules, "jupyterhub", fake_jhub)
    monkeypatch.setitem(sys.modules, "jupyterhub.handlers", fake_jhub_handlers)
    monkeypatch.setitem(sys.modules, "jupyterhub.handlers.login", fake_jhub_login)
    monkeypatch.setattr(time, "sleep", lambda *_: None)
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda *a, **kw: (_ for _ in ()).throw(OSError("offline-unit-test")),
    )

    src = (HUB_DIR / "jupyterhub_config.py").read_text("utf-8")
    ns: dict = {
        "__file__": str(HUB_DIR / "jupyterhub_config.py"),
        "__name__": "_test_jupyterhub_config_mod",
        "get_config": lambda: cfg,
    }
    exec(compile(src, str(HUB_DIR / "jupyterhub_config.py"), "exec"), ns)
    return cfg, ns


@pytest.fixture()
def fast_boot_app(tmp_path, monkeypatch):
    db_file = tmp_path / "fast_boot_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "pf-svc-tok-fast")
    monkeypatch.setenv("JUPYTERHUB_CLIENT_ID", "service-platform")
    monkeypatch.setenv("JUPYTERHUB_OAUTH_CALLBACK_URL", "/services/platform/oauth_callback")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "http://10.0.0.10:31081")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "pf-svc-tok-fast")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "fast-boot-unit-secret-key-32bytes!")
    monkeypatch.setenv("DSH_PLATFORM_ADMINS", "admin")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-litellm-master-secret")
    monkeypatch.setenv("MARKET_BOT_PASSWORD", "bot-pw-fast")
    monkeypatch.setenv(
        "LLM_MODELS",
        json.dumps([{"id": "seed-qwen", "name": "内置千问节点", "upstream": "Qwen2.5-72B"}]),
    )

    import app.main as main_mod

    importlib.reload(main_mod)
    main_mod._seed_internal_roles()
    monkeypatch.setattr(main_mod, "_check_enabled", lambda u: None)
    with main_mod.engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS seen_users "
                "(username TEXT PRIMARY KEY, source TEXT, last_seen TEXT)"
            )
        )
    tc = TestClient(main_mod.app)
    adm_cookie = main_mod.signer.dumps({"u": "admin"})
    emp_cookie = main_mod.signer.dumps({"u": "alice"})
    return {
        "main": main_mod,
        "client": tc,
        "admin_headers": {
            "Cookie": f"dsh-platform-session={adm_cookie}",
            "Origin": "http://10.0.0.10:31081",
        },
        "alice_headers": {
            "Cookie": f"dsh-platform-session={emp_cookie}",
            "Origin": "http://10.0.0.10:31081",
        },
        "svc_headers": {"Authorization": "token pf-svc-tok-fast"},
    }


def test_spawner_fast_linear_wait_up_and_poll_interval(monkeypatch):
    """验证 IntranetSpawner.wait_up 消除指数退避 2.5s~4.5s 空睡，poll_interval 默认 2s 且支持环境变量覆盖。"""
    cfg, ns = _load_hub_config_isolated(monkeypatch)
    assert cfg.Spawner.poll_interval == 2
    assert cfg.JupyterHub.services[1]["environment"]["DSH_PREWARM_AUTO"] == "1"
    assert cfg.JupyterHub.services[1]["environment"]["DSH_PLATFORM_URL"] == "http://platform:8000"

    cfg_override, _ = _load_hub_config_isolated(monkeypatch, {"DSH_SPAWN_POLL_INTERVAL": "3"})
    assert cfg_override.Spawner.poll_interval == 3

    wait_fn = ns["wait_for_http_ready_fast"]
    spawner_cls = ns["IntranetSpawner"]

    async def _exercise():
        attempts = []

        class _FakeResp:
            def __init__(self, code: int):
                self.code = code

        async def _fake_fetch(url: str, rem: float):
            attempts.append((url, time.monotonic()))
            if len(attempts) < 3:
                return _FakeResp(599)
            return _FakeResp(302)

        t0 = time.monotonic()
        resp = await wait_fn(
            "http://172.18.0.9:8888/user/alice/",
            timeout=5.0,
            fast_interval=0.05,
            fast_window=2.0,
            steady_interval=0.2,
            fetch_fn=_fake_fetch,
        )
        elapsed = time.monotonic() - t0
        assert resp.code == 302
        assert len(attempts) == 3
        assert elapsed < 0.45, f"线性探活不应触发秒级指数退避: {elapsed}s"

        # 持续 502 超时必须按预算抛出 TimeoutError
        async def _always_502(url: str, rem: float):
            return _FakeResp(502)

        with pytest.raises(TimeoutError):
            await wait_fn(
                "http://172.18.0.9:8888/user/bob/",
                timeout=0.5,
                fast_interval=0.05,
                fetch_fn=_always_502,
            )

        # IntranetSpawner.wait_up：http=False 或附加参数平滑回退 super().wait_up
        sp = spawner_cls()
        sp.super_wait_calls = []
        sp.server = types.SimpleNamespace(url="http://172.18.0.9:8888/user/alice/")
        sp.get_ssl_context = lambda: "mock-ssl-ctx"
        assert await sp.wait_up(http=False) == "super-fallback"
        assert await sp.wait_up(True, "extra-arg") == "super-fallback"
        assert len(sp.super_wait_calls) == 2

        captured_wait: dict = {}

        async def _spy_wait(url: str, *, timeout: float = 180.0, ssl_context=None, **kw):
            captured_wait.update(url=url, timeout=timeout, ssl_context=ssl_context)
            return _FakeResp(200)

        ns["wait_for_http_ready_fast"] = _spy_wait
        sp.http_timeout = 95
        ok_resp = await sp.wait_up(http=True)
        assert ok_resp.code == 200
        assert captured_wait == {
            "url": "http://172.18.0.9:8888/user/alice/",
            "timeout": 95.0,
            "ssl_context": "mock-ssl-ctx",
        }

    asyncio.run(_exercise())


def test_prewarm_candidates_endpoint_guardian_loop_and_eager_login_spawn(fast_boot_app, monkeypatch):
    """验证 /api/internal/prewarm-candidates 严格鉴权/排序/剔除停用与未准入账号，以及 guardian 自动热池与登录预拉起。"""
    main_mod = fast_boot_app["main"]
    tc: TestClient = fast_boot_app["client"]
    svc_h = fast_boot_app["svc_headers"]
    alice_h = fast_boot_app["alice_headers"]

    # 1. 未授权与普通员工会话调用 /api/internal/prewarm-candidates 一律 403
    assert tc.get("/services/platform/api/internal/prewarm-candidates").status_code == 403
    assert tc.get("/services/platform/api/internal/prewarm-candidates", headers=alice_h).status_code == 403

    # 2. 构造准入白名单策略：仅允许 keep_u, active_login_u, active_seen_u, admin, disabled_u（不放行 unauth_u）
    main_mod.access_store.set_policy(
        "admin",
        mode="scoped",
        usernames=["keep_u", "active_login_u", "active_seen_u", "admin", "disabled_u", "tail_allowed_u"],
    )
    main_mod.keep_alive_store.set_user("admin", "keep_u", True)
    main_mod.keep_alive_store.set_user("admin", "disabled_u", True)
    main_mod.keep_alive_store.set_user("admin", "unauth_u", True)
    main_mod.user_status_store.set_disabled("disabled_u", True, actor="admin", reason="离岗停用")

    with main_mod.engine.begin() as conn:
        conn.execute(
            text("INSERT INTO seen_users (username, source, last_seen) VALUES (:u, 'browser', :ts)"),
            [
                {"u": "active_seen_u", "ts": "2026-12-07T08:10:00Z"},
                {"u": "unauth_u", "ts": "2026-12-07T09:59:00Z"},
                {"u": "disabled_u", "ts": "2026-12-07T09:58:00Z"},
            ],
        )
    main_mod.audit_store.record("active_login_u", "login", "account", {}, at="2026-12-07T08:30:00Z")

    r_cand = tc.get("/services/platform/api/internal/prewarm-candidates", headers=svc_h)
    assert r_cand.status_code == 200, r_cand.text
    usernames = r_cand.json()["usernames"]
    assert "disabled_u" not in usernames
    assert "unauth_u" not in usernames
    # 顺序校验：(1) keep_alive -> (2) 近期活跃 (active_login_u, active_seen_u) -> (3) platform-admin -> (4) 其余白名单
    assert usernames[:4] == ["keep_u", "active_login_u", "active_seen_u", "admin"]
    assert "tail_allowed_u" in usernames
    assert len(usernames) <= 50

    # 3. 验证 guardian._auto_prewarm_once 与内存水位/上限保护、404 自动补建 Hub 用户
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "hub-guardian-tok")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "pf-svc-tok-fast")
    monkeypatch.setenv("DSH_PREWARM_SPAWN_GAP_SEC", "0")
    fake_docker_mod = types.ModuleType("docker")
    fake_docker_mod.from_env = lambda: types.SimpleNamespace(
        containers=types.SimpleNamespace(
            list=lambda **kw: [types.SimpleNamespace(name="dsh-web-keep_u", labels={})]
        )
    )
    monkeypatch.setitem(sys.modules, "docker", fake_docker_mod)
    import guardian as guardian_mod

    importlib.reload(guardian_mod)
    monkeypatch.setattr(guardian_mod, "_fetch_prewarm_candidates", lambda: ["keep_u", "active_login_u", "admin"])
    monkeypatch.setattr(
        guardian_mod,
        "_host_memory_summary",
        lambda: {"total_mb": 32768.0, "available_mb": 16384.0, "available_pct": 50.0},
    )
    hub_posts: list[str] = []

    def _fake_hub_post(path: str, body: bytes | None = None) -> int:
        hub_posts.append(path)
        if path == "/users/active_login_u/server" and hub_posts.count(path) == 1:
            return 404
        return 202

    monkeypatch.setattr(guardian_mod, "_hub_post", _fake_hub_post)
    monkeypatch.setenv("DSH_PREWARM_MAX_INSTANCES", "2")
    res_auto = guardian_mod._auto_prewarm_once()
    assert res_auto["ok"] is True
    # keep_u 已运行占 1 席，上限 2 席仅补拉 active_login_u，且遇到首次 404 自动先建用户再拉起
    assert res_auto["queued"] == ["active_login_u"]
    assert hub_posts == [
        "/users/active_login_u/server",
        "/users/active_login_u",
        "/users/active_login_u/server",
    ]

    # 内存不足时自动跳过不拉起
    monkeypatch.setattr(
        guardian_mod,
        "_host_memory_summary",
        lambda: {"total_mb": 32768.0, "available_mb": 2048.0, "available_pct": 6.2},
    )
    _, low_mem_res = guardian_mod._trigger_prewarm_for_users(["admin"], sync=True)
    assert low_mem_res["skipped_reason"] == "low_memory"

    # 4. 验证登录成功非阻塞预拉起（isc_auth.schedule_eager_login_spawn）并发安全防重入
    import isc_auth

    spawned_users: list[str] = []

    class _FakeHandler:
        users: dict = {}

        async def spawn_single_user(self, u):
            spawned_users.append(u.name)

    async def _test_eager_spawn():
        handler = _FakeHandler()
        idle_user = types.SimpleNamespace(
            name="alice",
            spawner=types.SimpleNamespace(
                ready=False, active=False, pending=None, _spawn_pending=False, _start_pending=False, _stop_pending=False
            ),
        )
        busy_user = types.SimpleNamespace(
            name="bob",
            spawner=types.SimpleNamespace(
                ready=False, active=False, pending="spawn", _spawn_pending=True, _start_pending=False, _stop_pending=False
            ),
        )
        handler.users = {"alice": idle_user, "bob": busy_user}

        assert isc_auth.is_spawner_idle_for_eager_spawn(idle_user.spawner) is True
        assert isc_auth.is_spawner_idle_for_eager_spawn(busy_user.spawner) is False

        assert isc_auth.schedule_eager_login_spawn(handler, idle_user) is True
        assert isc_auth.schedule_eager_login_spawn(handler, busy_user) is True
        assert isc_auth.schedule_eager_login_spawn(handler, "alice", delay_sec=0.01) is True
        await asyncio.sleep(0.05)
        assert "bob" not in spawned_users
        assert spawned_users.count("alice") >= 1

    asyncio.run(_test_eager_spawn())


def test_start_sh_single_pass_sidecar_deferral_and_plugin_fast_scripts(tmp_path):
    """验证 start.sh 子进程收敛与旁路延迟拉起，并实跑 preinstall-plugins.sh 指纹跳过与 fulfill-plugins.sh 单趟快路径。"""
    start_sh = (REPO_ROOT / "deploy/instance/start.sh").read_text("utf-8")

    # 1. start.sh 结构契约：Default Deny 先于后台白名单拉取、.npmrc 极速标志、旁路守护延迟拉起且不提前误删令牌文件、耗时日志
    reject_pos = start_sh.index("OUTPUT -j REJECT --reject-with icmp-port-unreachable")
    wl_pos = start_sh.index('${DSH_PLATFORM_URL%/}/api/instance/egress-whitelist')
    assert reject_pos < wl_pos, "Default Deny REJECT 必须在后台拉取 egress-whitelist 之前生效"
    for fast_flag in (
        '("prefer-offline", "true")',
        '("package-import-method", "clone-or-copy")',
        '("verify-store-integrity", "false")',
    ):
        assert fast_flag in start_sh
    assert ".deploy-plugins-stamp" in start_sh
    assert "/tmp/dsh-boot-timing.log" in start_sh

    dsh_launch_pos = start_sh.index("env -u JUPYTERHUB_API_TOKEN dsh web")
    audit_launch_pos = start_sh.index("node /opt/dsh-web/audit-watch.mjs")
    browser_launch_pos = start_sh.index("node /opt/dsh-web/browser-gate.mjs")
    assert dsh_launch_pos < audit_launch_pos and dsh_launch_pos < browser_launch_pos
    assert 'rm -f "$_HOST_HUB_TOK_FILE"\n' in start_sh
    assert 'rm -f "$_HOST_HUB_TOK_FILE" "$_AUDIT_HUB_TOK_FILE" "$_BROWSER_HUB_TOK_FILE"\nif [ -z "${TOKEN_URL}" ]' not in start_sh

    # 1b. 实跑 start.sh root 单趟初始化片段（模拟 Landlock ABI v5）：验证外层 exec 3>&1 不污染 _WAIT_HOSTS / _CORE_TARGETS
    root_blk_start = start_sh.index("exec 3>&1\n    _ROOT_INIT=")
    root_blk_end = start_sh.index("unset _ROOT_INIT", root_blk_start) + len("unset _ROOT_INIT")
    fake_pip_conf = tmp_path / "etc_pip.conf"
    root_snippet = (
        start_sh[root_blk_start:root_blk_end]
        .replace(
            "abi = ctypes.CDLL(None, use_errno=True).syscall(\n        444, None, 0, 1)  # landlock_create_ruleset(NULL,0,VERSION)",
            "abi = 5",
        )
        .replace('"/etc/pip.conf"', json.dumps(str(fake_pip_conf)))
    )
    root_probe = subprocess.run(
        [
            "bash",
            "-c",
            f"set -euo pipefail\n{root_snippet}\nprintf 'WAIT=%s\\n' \"$_WAIT_HOSTS\"\nprintf 'FIRST_TARGET=%s\\n' \"${{_CORE_TARGETS%%$'\\n'*}}\"\n",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert root_probe.stdout.splitlines() == [
        "[dsh-web] Landlock ABI v5",
        "WAIT=platform model-gateway",
        "FIRST_TARGET=platform\t8000",
    ]
    assert "index-url = http://pypi:8080/simple/" in fake_pip_conf.read_text("utf-8")

    # 2. 实跑 preinstall-plugins.sh 验证写入 .deploy-plugins-stamp
    dsh_home = tmp_path / "dsh_home"
    web_prof = dsh_home / "profiles" / "web"
    (web_prof / "node_modules" / "dsh-web-nav").mkdir(parents=True)
    (web_prof / "node_modules" / ".modules.yaml").write_text("storeDir: /tmp/store\n", encoding="utf-8")
    (web_prof / "node_modules" / "dsh-web-nav" / "host.js").write_text("// nav\n", encoding="utf-8")
    plugins_dir = tmp_path / "opt_plugins"
    (plugins_dir / "dsh-web-nav").mkdir(parents=True)
    (plugins_dir / "dsh-web-nav" / "package.json").write_text('{"name":"dsh-web-nav","version":"0.1.0"}\n', encoding="utf-8")
    (plugins_dir / "dsh-web-nav" / "host.js").write_text("// nav-v2\n", encoding="utf-8")
    (web_prof / "package.json").write_text(
        json.dumps(
            {
                "name": "dsh-profile-web",
                "dependencies": {"dsh-web-nav": f"file:{plugins_dir / 'dsh-web-nav'}"},
                "dsh": {"profile": {"bundles": ["@deepseek-ai/dsh-base", "dsh-web-nav"]}},
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    pre_env = {
        **os.environ,
        "HOME": str(tmp_path),
        "DSH_HOME": str(dsh_home),
        "DSH_PLUGINS": "dsh-web-nav",
        "DSH_PLUGINS_DIR": str(plugins_dir),
    }
    subprocess.run(["sh", str(REPO_ROOT / "deploy/instance/preinstall-plugins.sh")], env=pre_env, check=True)
    stamp_val = (dsh_home / ".deploy-plugins-stamp").read_text("utf-8").strip()
    assert len(stamp_val) == 64

    # 3. 实跑 fulfill-plugins.sh 稳态快路径（0 dsh 调用、自动同步文件夹）与重置口令恢复黄金 Profile
    market_state = {
        "profile_reset_nonce": "",
        "items": [
            {
                "kind": "plugin",
                "item": "dsh-univer-office",
                "title": "办公套件",
                "spec": {
                    "version": "0.6.2",
                    "tarballSha256": "a" * 64,
                    "nativePresets": [{"presetId": "preset-writer", "title": "公文写作专员"}],
                },
            }
        ],
    }

    class _MarketHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            raw = json.dumps(market_state, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    class _ReusableTCPServer(socketserver.TCPServer):
        allow_reuse_address = True

    srv = _ReusableTCPServer(("127.0.0.1", 0), _MarketHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        ws_root = tmp_path / "ws"
        ws_root.mkdir()
        (web_prof / "package.json").write_text(
            json.dumps(
                {
                    "name": "dsh-profile-web",
                    "dependencies": {
                        "dsh-web-nav": f"file:{plugins_dir / 'dsh-web-nav'}",
                        "dsh-univer-office": "0.6.2",
                    },
                    "dsh": {"profile": {"bundles": ["dsh-web-nav", "dsh-univer-office"]}},
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        (dsh_home / ".market-fulfilled").write_text("dsh-univer-office\n", encoding="utf-8")
        (dsh_home / ".market-pkg-digests.json").write_text(
            json.dumps({"dsh-univer-office": "a" * 64}), encoding="utf-8"
        )
        fake_bin = tmp_path / "fake_bin"
        fake_bin.mkdir()
        dsh_calls = tmp_path / "dsh_calls.log"
        dsh_shim = fake_bin / "dsh"
        dsh_shim.write_text(f'#!/bin/sh\necho "$*" >> {json.dumps(str(dsh_calls))}\nexit 0\n', encoding="utf-8")
        dsh_shim.chmod(0o755)

        tmp_only = tmp_path / "isolated_tmp"
        tmp_only.mkdir()
        fulfill_env = {
            **os.environ,
            "PATH": f"{fake_bin}{os.pathsep}/usr/bin{os.pathsep}/bin",
            "HOME": str(tmp_path),
            "TMPDIR": str(tmp_only),
            "DSH_HOME": str(dsh_home),
            "DSH_WORKSPACE_ROOT": str(ws_root),
            "DSH_PLATFORM_URL": f"http://127.0.0.1:{port}",
            "JUPYTERHUB_API_TOKEN": "inst-fast-tok",
        }
        proc_steady = subprocess.run(
            ["sh", str(REPO_ROOT / "deploy/instance/fulfill-plugins.sh")],
            env=fulfill_env,
            capture_output=True,
            text=True,
            check=True,
        )
        assert proc_steady.returncode == 0
        assert not dsh_calls.exists()
        assert list(tmp_only.iterdir()) == [], "稳态单趟快路径不得遗留或创建任何临时文件"
        folders = json.loads((dsh_home / "storages" / "enabled-employee-folders.json").read_text("utf-8"))
        assert folders == ["个人上传与笔记", "办公助手", "公文写作专员"]
        seen_folders = json.loads((dsh_home / "storages" / "seen-employee-folders.json").read_text("utf-8"))
        assert set(["个人上传与笔记", "办公助手", "公文写作专员"]).issubset(set(seen_folders))
        assert not (ws_root / "公文写作专员").exists(), "fulfill-plugins.sh 不得在工作空间预建 0 文件空员工目录"
    finally:
        srv.shutdown()
        srv.server_close()


def test_candidate_model_direct_probe_and_batch_model_pool_api(fast_boot_app, monkeypatch):
    """验证未绑池候选模型直连拨测（400 自动剥离 reasoning_effort + 密钥脱敏）与批量原子接入模型池接口。"""
    main_mod = fast_boot_app["main"]
    tc: TestClient = fast_boot_app["client"]
    adm_h = fast_boot_app["admin_headers"]

    # 1. 原子校验失败时整批零落库（如混入非法回环地址 127.0.0.1）
    r_bad_batch = tc.post(
        "/services/platform/api/admin/model-pool",
        headers=adm_h,
        json={
            "models": [
                {"upstream": "Qwen/Qwen3-32B", "endpoint_url": "http://10.185.66.88:8000/v1"},
                {"upstream": "Evil-Model", "endpoint_url": "http://127.0.0.1:11434/v1"},
            ]
        },
    )
    assert r_bad_batch.status_code == 400
    assert "qwen-qwen3-32b" not in main_mod._pool()

    # 2. 批量原子接入：支持顶层共享地址/密钥/自定义头、省略 id 自动生成唯一 slug、重名自动递增后缀、auto 推断思考方言
    r_batch = tc.post(
        "/services/platform/api/admin/model-pool",
        headers=adm_h,
        json={
            "endpoint_url": "http://10.185.66.88:8000/v1",
            "api_key": "sk-batch-super-secret-key",
            "headers": {"X-Vendor-Secret": "hdr-secret-999"},
            "weight": 4,
            "models": [
                {"upstream": "Qwen/Qwen3-32B", "protocol": "openai", "auth_mode": "custom_headers"},
                {"upstream": "Qwen/Qwen3-32B", "name": "Qwen3 备用实例", "weight": 2},
                {"id": "cand-deepseek-v3", "upstream": "deepseek-ai/DeepSeek-V3", "protocol": "deepseek"},
            ],
        },
    )
    assert r_batch.status_code == 200, r_batch.text
    bdata = r_batch.json()
    assert bdata["ok"] is True
    assert bdata["added_count"] == 3
    assert len(bdata["models"]) == 3
    assert "sk-batch-super-secret-key" not in r_batch.text
    assert "hdr-secret-999" not in r_batch.text

    ids = [m["id"] for m in bdata["models"]]
    assert ids[0] == "qwen-qwen3-32b"
    assert ids[1] != ids[0] and ids[1].startswith("qwen3")
    assert ids[2] == "cand-deepseek-v3"
    assert bdata["models"][0]["protocol"] == "openai"
    assert bdata["models"][0]["auth_mode"] == "custom_headers"
    assert bdata["models"][2]["protocol"] == "deepseek"
    assert bdata["models"][0]["has_api_key"] is True
    assert bdata["models"][0]["headers"] == {"X-Vendor-Secret": "******"}

    # 3. 未绑定逻辑池的候选模型（cand-deepseek-v3）直接拨测：必须直打该节点自身端点 + 自身模型名，不经 LiteLLM 主模型
    probed_calls: list[dict] = []
    fail_mode = {"mode": "reject_reasoning_once"}

    class _FakeProbeResp:
        def __init__(self, status_code: int, body: dict | None = None, text: str = ""):
            self.status_code = status_code
            self._body = body or {}
            self.text = text or json.dumps(self._body, ensure_ascii=False)

        def json(self):
            return self._body

    class _FakeProbeClient:
        def __init__(self, *args, **kwargs):
            self.timeout = kwargs.get("timeout")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url: str, headers: dict | None = None, json: dict | None = None):
            probed_calls.append({"url": url, "headers": dict(headers or {}), "json": dict(json or {})})
            if fail_mode["mode"] == "reject_reasoning_once" and "reasoning_effort" in (json or {}):
                return _FakeProbeResp(400, {"error": "Extra inputs are not permitted"})
            if fail_mode["mode"] == "leak_secret_500":
                return _FakeProbeResp(
                    500,
                    text="upstream rejected key=sk-batch-super-secret-key and header=hdr-secret-999",
                )
            if fail_mode["mode"] == "conn_err_secret":
                raise httpx.ConnectError("dial tcp failed auth=sk-batch-super-secret-key hdr=hdr-secret-999")
            if url == "http://model-gateway:4000/chat/completions" and (json or {}).get("model") == "seed-qwen":
                return _FakeProbeResp(404, {"error": "model seed-qwen not mounted"})
            return _FakeProbeResp(200, {"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(main_mod.httpx, "AsyncClient", _FakeProbeClient)

    # 同时支持 GET /api/admin/model-test/<id> 与 POST /api/admin/model-tiers/<id>/test
    r_probe = tc.post("/services/platform/api/admin/model-tiers/cand-deepseek-v3/test", headers=adm_h)
    assert r_probe.status_code == 200, r_probe.text
    pdata = r_probe.json()
    assert pdata["ok"] is True
    assert pdata["tier"] == "cand-deepseek-v3"
    assert pdata["pool"] == "cand-deepseek-v3"
    assert pdata["upstream"] == "deepseek-ai/DeepSeek-V3"
    assert pdata["snippet"] == "ok"
    assert len(probed_calls) == 2
    assert probed_calls[0]["url"] == "http://10.185.66.88:8000/v1/chat/completions"
    assert probed_calls[0]["json"]["model"] == "deepseek-ai/DeepSeek-V3"
    assert probed_calls[0]["headers"]["Authorization"] == "Bearer sk-batch-super-secret-key"
    assert probed_calls[0]["headers"]["X-Vendor-Secret"] == "hdr-secret-999"
    assert "reasoning_effort" not in probed_calls[1]["json"]

    # 上游报错原文若回显密钥/自定义鉴权头，响应必须彻底脱敏
    fail_mode["mode"] = "leak_secret_500"
    r_err = tc.get("/services/platform/api/admin/model-test/cand-deepseek-v3", headers=adm_h)
    assert r_err.status_code == 200
    assert r_err.json()["ok"] is False
    assert "sk-batch-super-secret-key" not in r_err.text
    assert "hdr-secret-999" not in r_err.text
    assert "[REDACTED]" in r_err.json()["error"]

    fail_mode["mode"] = "conn_err_secret"
    r_conn_err = tc.get("/services/platform/api/admin/model-test/cand-deepseek-v3", headers=adm_h)
    assert r_conn_err.status_code == 200
    assert r_conn_err.json()["ok"] is False
    assert "sk-batch-super-secret-key" not in r_conn_err.text
    assert "hdr-secret-999" not in r_conn_err.text

    # 无独立端点的部署种子模型（seed-qwen）拨测：经 LiteLLM 先试 tier_id 再回退真实 upstream 模型名
    probed_calls.clear()
    fail_mode["mode"] = "none"
    r_seed = tc.get("/services/platform/api/admin/model-test/seed-qwen", headers=adm_h)
    assert r_seed.status_code == 200
    assert r_seed.json()["ok"] is True
    assert [c["json"]["model"] for c in probed_calls] == ["seed-qwen", "Qwen2.5-72B"]


def test_landlock_fallback_opt_in_and_admin_patch_sync(tmp_path):
    """验证默认硬门禁拒启无 Landlock 内核，且显式设置 DSH_ALLOW_NO_LANDLOCK=1 时自动降级 start.sh 与 admin-patch.mjs。"""
    start_sh = (REPO_ROOT / "deploy" / "instance" / "start.sh").read_text(encoding="utf-8")
    compose_txt = (REPO_ROOT / "deploy" / "stacks" / "04-core" / "compose.yml").read_text(encoding="utf-8")
    jhub_txt = (REPO_ROOT / "deploy" / "hub" / "jupyterhub_config.py").read_text(encoding="utf-8")

    assert "DSH_ALLOW_NO_LANDLOCK: ${DSH_ALLOW_NO_LANDLOCK:-0}" in compose_txt
    assert '"DSH_ALLOW_NO_LANDLOCK": os.environ.get("DSH_ALLOW_NO_LANDLOCK", "0")' in jhub_txt
    assert 'export DSH_PERMISSION_MODE="${DSH_PERMISSION_MODE:-danger-full-access}"' in start_sh

    py_init = start_sh.split("_ROOT_INIT=\"$(python3 - <<'PY'\n", 1)[1].split("\nPY\n)\"", 1)[0]
    fake_pip_conf = tmp_path / "etc_pip.conf"
    flag_file = tmp_path / ".dsh-no-landlock"

    py_no_ll = (
        py_init.replace(
            "abi = ctypes.CDLL(None, use_errno=True).syscall(\n        444, None, 0, 1)  # landlock_create_ruleset(NULL,0,VERSION)",
            "has_syscall = False; abi = -1",
        )
        .replace('"/etc/pip.conf"', json.dumps(fake_pip_conf.as_posix()))
        .replace("os.write(3, ", "sys.stdout.buffer.write(")
    )

    # 1) 默认 DSH_ALLOW_NO_LANDLOCK=0：严格拒启并退出非 0
    r_refuse = subprocess.run(
        [sys.executable, "-c", py_no_ll],
        env={**os.environ, "PYTHONUTF8": "1", "DSH_ALLOW_NO_LANDLOCK": "0", "DSH_NO_LANDLOCK_FLAG_FILE": str(flag_file)},
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r_refuse.returncode != 0
    assert "实例拒绝启动" in r_refuse.stderr
    assert not flag_file.exists()

    # 2) 显式开启 DSH_ALLOW_NO_LANDLOCK=1（适配 5.10 旧内核）：告警放行并落盘标记
    r_allow = subprocess.run(
        [sys.executable, "-c", py_no_ll],
        env={**os.environ, "PYTHONUTF8": "1", "DSH_ALLOW_NO_LANDLOCK": "1", "DSH_NO_LANDLOCK_FLAG_FILE": str(flag_file)},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert "降级为容器隔离模式继续启动" in r_allow.stderr
    assert flag_file.read_text(encoding="utf-8") == "1"

    # 3) admin-patch.mjs 检测到降级标记时，向 admin 与 headless 补丁同步写入 danger-full-access + approval=never
    admin_yml = tmp_path / "dsh-admin.patch.yml"
    headless_yml = tmp_path / "dsh-headless.patch.yml"
    plat_cfg = tmp_path / "dsh-platform-config.json"
    subprocess.run(
        ["node", str(REPO_ROOT / "deploy" / "instance" / "admin-patch.mjs")],
        env={
            **os.environ,
            "DSH_MODEL_BASE_URL": "http://127.0.0.1:18935/api/open/v1/llm/v1",
            "DSH_MODEL_LIST": json.dumps([{"id": "dsh-fast", "name": "极速", "contextWindow": 128000}]),
            "DSH_NO_LANDLOCK_FLAG_FILE": str(flag_file),
            "DSH_WORKSPACE_DIR": "/home/dsh/工作空间",
            "ADMIN_PATCH_PATH": str(admin_yml),
            "HEADLESS_PATCH_PATH": str(headless_yml),
            "PLATFORM_CONFIG_PATH": str(plat_cfg),
        },
        check=True,
    )
    for yml_p in (admin_yml, headless_yml):
        entries = json.loads(yml_p.read_text(encoding="utf-8"))
        sb_row = next((e for e in entries if e.get("id") == "sandbox-policy"), None)
        ap_row = next((e for e in entries if e.get("id") == "approval"), None)
        assert sb_row is not None and sb_row["config"] == {
            "mode": "danger-full-access",
            "workspaceRoot": "/home/dsh/工作空间",
        }
        assert ap_row is not None and ap_row["config"] == {"policy": "never"}

    # 4) 当内核升级至 5.13+（abi >= 1）时，即使保留 DSH_ALLOW_NO_LANDLOCK=1 亦自动清理标记并恢复原生 workspace-write
    py_has_ll = (
        py_init.replace(
            "abi = ctypes.CDLL(None, use_errno=True).syscall(\n        444, None, 0, 1)  # landlock_create_ruleset(NULL,0,VERSION)",
            "abi = 4",
        )
        .replace('"/etc/pip.conf"', json.dumps(fake_pip_conf.as_posix()))
        .replace("os.write(3, ", "sys.stdout.buffer.write(")
    )
    subprocess.run(
        [sys.executable, "-c", py_has_ll],
        env={**os.environ, "PYTHONUTF8": "1", "DSH_ALLOW_NO_LANDLOCK": "1", "DSH_NO_LANDLOCK_FLAG_FILE": str(flag_file)},
        check=True,
    )
    assert not flag_file.exists()
