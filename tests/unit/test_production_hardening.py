"""全栈生产健壮性与性能加固回归单测。

覆盖：
1. Compose 资源上限、日志轮转、PG16 调优与 16C/32G 专职文档节点编排；
2. LiteLLM 多实例负载均衡与 workers/timeout 环境变量注入；
3. Platform ConfigStore 短 TTL 缓存与立即失效、SSE 安全 GZip、ops_assets ETag/304、有界进程缓存；
4. OpenGateway LLM HTTPError 主备降级与 gateway_resilience.timeout_sec 生效；
5. Catalog proxy_managed_app 共享 httpx.AsyncClient 连接池复用且不关闭共享池；
6. doc-service 启动/定期孤儿目录清理、OFDRW JVM -Xmx 护栏、排队超时 503 与有界 SHA256 渲染缓存；
7. Hub 端口并发分配锁与在途预留、SQLite WAL/busy_timeout、concurrent_spawn_limit；
8. Guardian DockerClient 连接关闭（零 FD 泄漏）与 OOM exitCode=137 禁自动重拉；
9. Worker start.sh iptables/iptables-legacy 探测、DSH_ALLOW_NO_IPTABLES、远程免轮询与日志截断。
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import importlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
import threading
import time
import types

from fastapi import FastAPI
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.testclient import TestClient
import httpx
from sqlalchemy import create_engine, event, text
from sqlalchemy.pool import StaticPool
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_DIR = REPO_ROOT / "deploy"
PLATFORM_DIR = DEPLOY_DIR / "platform"
HUB_DIR = DEPLOY_DIR / "hub"

if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))


def _load_script_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_compose_limits_logging_pg_tuning_and_doc_node_defaults():
    """验证各子栈 mem_limit、json-file 日志轮转、PG16 参数及 16C/32G 文档节点默认值。"""
    s1 = yaml.safe_load((DEPLOY_DIR / "stacks/01-data/compose.yml").read_text(encoding="utf-8"))
    pg = s1["services"]["platform-db"]
    pg_cmd = " ".join(str(x) for x in pg["command"])
    assert "max_connections=${DSH_PG_MAX_CONNECTIONS:-300}" in pg_cmd
    assert "shared_buffers=${DSH_PG_SHARED_BUFFERS:-512MB}" in pg_cmd
    assert "effective_cache_size=${DSH_PG_EFFECTIVE_CACHE_SIZE:-2GB}" in pg_cmd
    assert "work_mem=${DSH_PG_WORK_MEM:-8MB}" in pg_cmd
    assert pg["mem_limit"] == "${DSH_PG_MEM_LIMIT:-4g}"
    assert pg["logging"] == {"driver": "json-file", "options": {"max-size": "50m", "max-file": "3"}}

    s2 = yaml.safe_load((DEPLOY_DIR / "stacks/02-mirrors/compose.yml").read_text(encoding="utf-8"))
    assert s2["services"]["verdaccio"]["mem_limit"] == "${DSH_VERDACCIO_MEM_LIMIT:-1g}"
    assert s2["services"]["pypi"]["mem_limit"] == "${DSH_PYPI_MEM_LIMIT:-1g}"
    for svc in s2["services"].values():
        assert svc["logging"]["options"] == {"max-size": "50m", "max-file": "3"}

    s3 = yaml.safe_load((DEPLOY_DIR / "stacks/03-llm-gateway/compose.yml").read_text(encoding="utf-8"))
    ldb = s3["services"]["litellm-db"]
    ldb_cmd = " ".join(str(x) for x in ldb["command"])
    assert "max_connections=${DSH_LITELLM_PG_MAX_CONNECTIONS:-150}" in ldb_cmd
    assert "shared_buffers=${DSH_LITELLM_PG_SHARED_BUFFERS:-256MB}" in ldb_cmd
    assert ldb["mem_limit"] == "${DSH_LITELLM_PG_MEM_LIMIT:-1g}"
    assert ldb["logging"]["options"] == {"max-size": "50m", "max-file": "3"}
    mgw = s3["services"]["model-gateway"]
    assert mgw["mem_limit"] == "${DSH_MODEL_GATEWAY_MEM_LIMIT:-2g}"
    assert mgw["logging"]["options"] == {"max-size": "50m", "max-file": "3"}
    assert mgw["environment"]["LITELLM_NUM_WORKERS"] == "${LITELLM_NUM_WORKERS:-2}"

    s4 = yaml.safe_load((DEPLOY_DIR / "stacks/04-core/compose.yml").read_text(encoding="utf-8"))
    expected_mem = {
        "hub": "${DSH_HUB_MEM_LIMIT:-2g}",
        "platform": "${DSH_PLATFORM_MEM_LIMIT:-2g}",
        "doc-service": "${DSH_DOC_MEM_LIMIT:-6g}",
        "egress-proxy": "${DSH_EGRESS_MEM_LIMIT:-512m}",
        "mock-isc": "${DSH_MOCK_ISC_MEM_LIMIT:-512m}",
    }
    for name, mem_expr in expected_mem.items():
        svc = s4["services"][name]
        assert svc["mem_limit"] == mem_expr
        assert svc["logging"]["options"] == {"max-size": "50m", "max-file": "3"}

    doc_node = yaml.safe_load((DEPLOY_DIR / "offline/doc-compose.yml").read_text(encoding="utf-8"))
    for name in ("doc-service-1", "doc-service-2"):
        svc = doc_node["services"][name]
        assert str(svc["cpus"]) == "${DSH_DOC_CPUS:-7}"
        assert svc["mem_limit"] == "${DSH_DOC_MEM_LIMIT:-12g}"
        assert svc["environment"]["DSH_DOC_MAX_CONCURRENCY"] == "${DSH_DOC_MAX_CONCURRENCY:-6}"
        assert svc["environment"]["DSH_DOC_JAVA_XMX"] == "${DSH_DOC_JAVA_XMX:-1536m}"
        assert svc["logging"]["options"] == {"max-size": "50m", "max-file": "3"}


def test_litellm_entrypoint_renders_router_timeouts_and_workers(tmp_path):
    """验证 model-gateway/entrypoint.sh 按环境生成负载均衡 router_settings、超时与 --num_workers。"""
    entry_src = (DEPLOY_DIR / "model-gateway/entrypoint.sh").read_text(encoding="utf-8")
    assert '--num_workers "${_NUM_WORKERS}"' in entry_src

    # 截取配置渲染 Python 片段（第二个 python3 - <<'PY' 块）并在临时目录真实执行
    py_start = entry_src.rindex("python3 - <<'PY'\n") + len("python3 - <<'PY'\n")
    py_end = entry_src.index("\nPY\n", py_start)
    py_body = (
        entry_src[py_start:py_end]
        .replace('"/app/litellm-config.yaml"', json.dumps(str(tmp_path / "litellm-config.yaml")))
        .replace('"/app/sitecustomize.py"', json.dumps(str(tmp_path / "sitecustomize.py")))
    )
    models_json = json.dumps(
        [
            {
                "id": "qwen-pool",
                "upstream": "Qwen3-32B",
                "endpoints": [
                    {"url": "http://10.1.0.1:8000/v1", "weight": 3, "api_key": "k-node-1"},
                    {"url": "http://10.1.0.2:8000/v1", "weight": 2, "api_key": "k-node-2"},
                ],
            }
        ]
    )
    env = {
        **os.environ,
        "LLM_MODELS": models_json,
        "LITELLM_REQUEST_TIMEOUT": "120",
        "LITELLM_STREAM_TIMEOUT": "240",
        "LITELLM_ROUTING_STRATEGY": "least-busy",
        "LITELLM_NUM_RETRIES": "3",
        "LITELLM_ALLOWED_FAILS": "4",
        "LITELLM_COOLDOWN_TIME": "20",
    }
    subprocess.run([sys.executable, "-c", py_body], env=env, check=True)
    cfg = json.loads((tmp_path / "litellm-config.yaml").read_text(encoding="utf-8"))
    assert len(cfg["model_list"]) == 2
    assert cfg["model_list"][0]["litellm_params"]["api_key"] == "k-node-1"
    assert cfg["model_list"][1]["litellm_params"]["api_key"] == "k-node-2"
    assert cfg["router_settings"] == {
        "routing_strategy": "least-busy",
        "num_retries": 3,
        "allowed_fails": 4,
        "cooldown_time": 20,
        "timeout": 120,
    }
    assert cfg["litellm_settings"]["request_timeout"] == 120
    assert cfg["litellm_settings"]["stream_timeout"] == 240


def test_config_store_short_ttl_cache_and_invalidation(monkeypatch):
    """验证 ConfigStore.get_all() 短 TTL 缓存命中免查库，且 set()/delete() 立即失效。"""
    from app.foundation import ConfigStore

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    try:
        store = ConfigStore(eng)
        store.ensure()
        select_count = 0

        @event.listens_for(eng, "before_cursor_execute")
        def _count_selects(_conn, _cursor, statement, _params, _ctx, _many):
            nonlocal select_count
            if "FROM platform_config" in statement and statement.lstrip().upper().startswith("SELECT"):
                select_count += 1

        monkeypatch.setenv("DSH_CONFIG_CACHE_TTL_SEC", "5.0")
        ConfigStore.invalidate_cache(eng)

        c1 = store.get_all()
        assert select_count == 1
        c1["product_name"] = "caller-mutated"
        c2 = store.get_all()
        assert select_count == 1, "TTL 内重复 get_all() 应直接命中内存缓存"
        assert c2["product_name"] != "caller-mutated", "返回值必须为浅拷贝以防外部篡改缓存"

        store.set("admin", "product_name", "新名称")
        c3 = store.get_all()
        assert select_count == 2
        assert c3["product_name"] == "新名称"

        store.delete("product_name")
        c4 = store.get_all()
        assert select_count == 3
        assert c4["product_name"] != "新名称"

        # 设 0 彻底关闭缓存
        monkeypatch.setenv("DSH_CONFIG_CACHE_TTL_SEC", "0")
        store.get_all()
        store.get_all()
        assert select_count == 5
    finally:
        eng.dispose()


def test_safe_gzip_middleware_ops_assets_etag_and_bounded_caches(monkeypatch, tmp_path):
    """验证 SSE 安全 GZip、ops_assets ETag/304/max-age 及主进程 4 组字典缓存上限淘汰。"""
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://dsh.intranet.test")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "test-plat-tok")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "test-plat-secret-1234")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'pf.db').as_posix()}")

    import app.main as main_mod

    # 1. _SafeGZipMiddleware：大 JSON 启用 gzip，SSE / /chat/completions / /stream 严格不压缩
    mini = FastAPI()
    mini.add_middleware(main_mod._SafeGZipMiddleware, minimum_size=1024)

    @mini.get("/api/big-json")
    def _big_json():
        return {"items": [{"idx": i, "text": "渝电小信生产加固测试内容" * 4} for i in range(40)]}

    @mini.get("/api/small-json")
    def _small_json():
        return {"ok": True}

    @mini.get("/api/live/events")
    async def _sse_events():
        async def _gen():
            yield b"data: " + (b"x" * 2048) + b"\n\n"

        return StreamingResponse(_gen(), media_type="text/event-stream")

    @mini.post("/api/open/v1/llm/v1/chat/completions")
    def _chat_comp():
        return JSONResponse({"choices": [{"text": "A" * 2048}]})

    @mini.get("/api/dynamic-sse")
    async def _dyn_sse():
        async def _gen():
            yield b"data: " + (b"y" * 2048) + b"\n\n"

        return StreamingResponse(_gen(), media_type="text/event-stream")

    tc = TestClient(mini)
    r_big = tc.get("/api/big-json", headers={"Accept-Encoding": "gzip"})
    assert r_big.status_code == 200
    assert r_big.headers.get("content-encoding") == "gzip"
    assert len(r_big.json()["items"]) == 40

    r_small = tc.get("/api/small-json", headers={"Accept-Encoding": "gzip"})
    assert r_small.headers.get("content-encoding") is None

    r_sse = tc.get("/api/live/events", headers={"Accept-Encoding": "gzip"})
    assert r_sse.headers.get("content-encoding") is None
    assert b"xxxx" in r_sse.content

    r_dyn_sse = tc.get("/api/dynamic-sse", headers={"Accept-Encoding": "gzip"})
    assert r_dyn_sse.headers.get("content-encoding") is None
    assert b"yyyy" in r_dyn_sse.content

    r_llm = tc.post("/api/open/v1/llm/v1/chat/completions", headers={"Accept-Encoding": "gzip"})
    assert r_llm.headers.get("content-encoding") is None

    # 2. ops_assets ETag / 304 / ?v= 缓存头
    main_tc = TestClient(main_mod.app)
    r_css = main_tc.get("/services/platform/ops-assets/qingheng.css")
    assert r_css.status_code == 200
    assert r_css.headers.get("cache-control") == "no-cache"
    etag = r_css.headers.get("etag")
    assert etag and etag.startswith('"')

    r_304 = main_tc.get("/services/platform/ops-assets/qingheng.css", headers={"If-None-Match": etag})
    assert r_304.status_code == 304
    assert r_304.headers.get("etag") == etag

    r_ver = main_tc.get("/services/platform/ops-assets/qingheng.css?v=20261208")
    assert r_ver.status_code == 200
    assert r_ver.headers.get("cache-control") == "public, max-age=3600"
    assert r_ver.headers.get("etag") == etag

    # 3. 有界缓存驱逐
    cache_exp: dict[str, tuple[str, float]] = {f"u{i}": (f"v{i}", 10.0 if i < 3 else 100.0) for i in range(6)}
    main_mod._prune_bounded_cache(cache_exp, now_mono=20.0, max_entries=5)
    assert len(cache_exp) == 3
    assert all(k not in cache_exp for k in ("u0", "u1", "u2"))

    cache_ts: dict[str, float] = {f"k{i}": 90.0 + i for i in range(5)}
    main_mod._prune_bounded_cache(cache_ts, now_mono=100.0, max_entries=5, ttl_sec=120.0)
    assert len(cache_ts) == 4
    assert "k0" not in cache_ts


def test_open_gateway_llm_http_error_fallback_and_resilience_timeout(monkeypatch):
    """验证主档位抛 httpx.HTTPError 时（同步与 SSE 流式）优雅降级至 fallbackTier，且尊重 gateway_resilience.timeout_sec。"""
    from app.foundation import AuditLog, AutomationKeyStore, ConfigStore, RoleStore, ServiceStore
    from app.model_orchestrator import save_gateway_resilience
    import app.open_gateway as og_mod

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    try:
        AuditLog(engine).ensure()
        RoleStore(engine).ensure()
        ServiceStore(engine).ensure()
        ak_store = AutomationKeyStore(engine)
        ak_store.ensure()
        ConfigStore(engine).ensure()
        save_gateway_resilience(engine, "admin", {"timeout_sec": 42})

        registry = og_mod.OpenCapabilityRegistry(engine)
        registry.ensure()
        _, raw_key = ak_store.create_key("admin", "fallback-tester", scopes=["llm"])

        gw_app = FastAPI()
        og_mod.register_open_gateway_routes(
            gw_app,
            "",
            engine=engine,
            registry=registry,
            automation_keys=ak_store,
            services=ServiceStore(engine),
            audit=AuditLog(engine),
            identify=lambda _req: (None, None),
            require_admin=lambda _req: (None, JSONResponse({"error": "forbidden"}, status_code=403)),
            roles_of=lambda _u: [],
            service_token="svc-tok",
            public_origin="https://dsh.intranet.test",
            llm_gateway_url_fn=lambda: "http://model-gateway:4000/v1",
            primary_model_fn=lambda: "primary-node",
            model_tiers_snapshot_fn=lambda: {
                "default_model": "dsh-fast",
                "tiers": [
                    {"id": "dsh-fast", "name": "极速模式", "fallbackTier": "dsh-default", "nodes": [{"id": "n1"}]},
                    {"id": "dsh-default", "name": "思考模式", "nodes": [{"id": "n2"}]},
                ],
                "pool": [{"id": "n1"}, {"id": "n2"}],
                "mapping": {"dsh-fast": "n1", "dsh-default": "n2"},
                "system_one_router": {"enabled": False},
            },
            automation_trigger_fn=lambda *_a, **_kw: JSONResponse({"ok": True}),
        )

        seen_calls: list[dict] = []

        class _FakeStreamResp:
            def __init__(self, status_code: int, chunks: list[bytes]):
                self.status_code = status_code
                self._chunks = chunks

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def aiter_bytes(self):
                for ch in self._chunks:
                    yield ch

        class _FakeFailingStream:
            async def __aenter__(self):
                raise httpx.ConnectError("primary node dropped")

            async def __aexit__(self, *args):
                return False

        class _FakeClient:
            async def post(self, url, content=None, headers=None, timeout=None, **kw):
                body = json.loads(content.decode("utf-8"))
                seen_calls.append({"mode": "post", "model": body.get("model"), "timeout": timeout})
                if body.get("model") == "dsh-fast":
                    raise httpx.ReadTimeout("primary timed out")
                payload = {"model": body.get("model"), "choices": [{"message": {"content": "备档回复"}}]}
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                return types.SimpleNamespace(
                    status_code=200,
                    content=raw,
                    headers={"content-type": "application/json"},
                )

            def stream(self, method, url, content=None, headers=None, timeout=None, **kw):
                body = json.loads(content.decode("utf-8"))
                seen_calls.append({"mode": "stream", "model": body.get("model"), "timeout": timeout})
                if body.get("model") == "dsh-fast":
                    return _FakeFailingStream()
                return _FakeStreamResp(
                    200,
                    ['data: {"choices":[{"delta":{"content":"SSE备档"}}]}\n\n'.encode("utf-8"), b"data: [DONE]\n\n"],
                )

        monkeypatch.setattr(og_mod, "get_shared_async_client", lambda: _FakeClient())

        tc = TestClient(gw_app)
        hdrs = {"Authorization": f"Bearer {raw_key}"}

        # 1) 非流式主档抛 ReadTimeout -> 自动切 fallbackTier 并透传 X-DSH-Fallback-Model 与 42s 超时
        r_sync = tc.post(
            "/api/open/v1/llm/v1/chat/completions",
            headers=hdrs,
            json={"model": "dsh-fast", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert r_sync.status_code == 200, r_sync.text
        assert r_sync.headers.get("x-dsh-fallback-model") == "dsh-default"
        assert r_sync.json()["choices"][0]["message"]["content"] == "备档回复"
        assert [c["model"] for c in seen_calls[:2]] == ["dsh-fast", "dsh-default"]
        assert isinstance(seen_calls[0]["timeout"], httpx.Timeout)
        assert seen_calls[0]["timeout"].read == 42.0

        # 2) SSE 流式主档连接失败 -> 无缝切 fallbackTier 流出内容
        r_sse = tc.post(
            "/api/open/v1/llm/v1/chat/completions",
            headers=hdrs,
            json={"model": "dsh-fast", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
        )
        assert r_sse.status_code == 200
        assert "SSE备档" in r_sse.text
        assert [c["model"] for c in seen_calls[2:4]] == ["dsh-fast", "dsh-default"]
    finally:
        engine.dispose()


def test_catalog_proxy_managed_app_reuses_shared_client_without_closing(monkeypatch):
    """验证 proxy_managed_app 复用 get_shared_async_client() 且绝不关闭共享连接池。"""
    from app.catalog import CatalogStore, register_catalog_routes
    from app.foundation import AuditLog, RoleStore, ServiceStore
    import app.open_gateway as og_mod
    from app.security import EgressWhitelistStore

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    try:
        audit = AuditLog(engine)
        audit.ensure()
        roles = RoleStore(engine)
        roles.ensure()
        services = ServiceStore(engine)
        services.ensure()
        egress = EgressWhitelistStore(engine)
        egress.ensure()
        catalog = CatalogStore(engine)
        catalog.ensure()

        services.seed("demoapp", "http://dsh-app-demoapp:8000", "svc-demo-tok", title="示例应用")
        catalog.upsert_item(
            "admin",
            item="dsh-web-demoapp",
            category="app",
            kind="plugin",
            title="示例应用",
            description="demo",
            version="1.0.0",
            visibility_mode="public",
            spec={"managedService": "demoapp"},
        )

        app = FastAPI()
        register_catalog_routes(
            app,
            "",
            catalog=catalog,
            egress=egress,
            services=services,
            audit=audit,
            identify=lambda _req: ("alice", "browser"),
            roles_of=lambda _u: [],
            service_token="pf-tok",
        )

        shared_closed = 0
        shared_calls = 0

        class _TrackingSharedClient(httpx.AsyncClient):
            async def aclose(self) -> None:
                nonlocal shared_closed
                shared_closed += 1
                await super().aclose()

        def _handler(req: httpx.Request) -> httpx.Response:
            nonlocal shared_calls
            shared_calls += 1
            return httpx.Response(200, json={"ok": True, "hit": shared_calls})

        tracking_cli = _TrackingSharedClient(transport=httpx.MockTransport(_handler))
        monkeypatch.setattr(og_mod, "get_shared_async_client", lambda: tracking_cli)

        tc = TestClient(app)
        r1 = tc.get("/apps/demoapp/api/ping")
        r2 = tc.get("/apps/demoapp/api/ping")
        assert r1.status_code == 200 and r1.json()["hit"] == 1
        assert r2.status_code == 200 and r2.json()["hit"] == 2
        assert shared_closed == 0, "共享 httpx.AsyncClient 不得被单次代理请求关闭"
    finally:
        engine.dispose()


def test_doc_service_sweeper_jvm_xmx_queue_timeout_and_sha256_cache(monkeypatch, tmp_path):
    """验证 doc-service 孤儿临时目录清理、-Xmx 参数、并发排队超时 503 与 SHA256 内容缓存命中及容量上限。"""
    docsvc = _load_script_module("docsvc_hardening_test", DEPLOY_DIR / "doc-service/app.py")
    monkeypatch.setenv("DSH_DOC_API_TOKEN", "hard-doc-tok")
    monkeypatch.setenv("DSH_DOC_JAVA_XMX", "2048m")
    monkeypatch.setenv("DSH_DOC_CACHE_MAX_ENTRIES", "2")
    docsvc._cache_clear()

    # 1. 孤儿 /tmp/dsh-docsvc-* 目录清理（按年龄过滤与启动全清）
    old_dir = tmp_path / "dsh-docsvc-conv-old"
    fresh_dir = tmp_path / "dsh-docsvc-conv-fresh"
    other_dir = tmp_path / "keep-me-dir"
    for d in (old_dir, fresh_dir, other_dir):
        d.mkdir()
        (d / "dummy.tmp").write_bytes(b"123")
    old_ts = time.time() - 7200
    os.utime(old_dir, (old_ts, old_ts))

    removed_aged = docsvc._cleanup_orphaned_tempdirs(tmp_path, min_age_sec=3600.0)
    assert removed_aged == 1
    assert not old_dir.exists() and fresh_dir.exists() and other_dir.exists()

    removed_startup = docsvc._cleanup_orphaned_tempdirs(tmp_path, min_age_sec=0.0)
    assert removed_startup == 1
    assert not fresh_dir.exists() and other_dir.exists()

    # 2. OFDRW Java 进程强制携带 -Xmx
    captured_cmd: list[str] = []
    monkeypatch.setattr(docsvc, "_resolve_bin", lambda _rel, _fb: "/usr/bin/java")
    monkeypatch.setattr(docsvc, "_resolve_ofd_renderer_jar", lambda: "/opt/dsh-runtime/ofdrw-renderer.jar")
    monkeypatch.setattr(docsvc, "_prepare_ofdrw_font_home", lambda: None)
    monkeypatch.setattr(docsvc, "_run_bounded_cmd", lambda cmd, **kw: captured_cmd.extend(cmd) or b"")
    docsvc._invoke_ofdrw_renderer(tmp_path / "a.ofd", tmp_path / "ofd_out", max_pages=10)
    assert "-Xmx2048m" in captured_cmd

    # 3. 有界 SHA256 内容哈希缓存（重复上传命中缓存 0 次重复计算 + 超上限 LRU 淘汰）
    soffice_calls = 0

    def _fake_soffice(src_path: Path, target_fmt: str, work_dir: Path) -> Path:
        nonlocal soffice_calls
        soffice_calls += 1
        out_p = work_dir / f"{src_path.stem}.{target_fmt}"
        out_p.write_bytes(f"%PDF-1.4-run-{soffice_calls}".encode("utf-8"))
        return out_p

    monkeypatch.setattr(docsvc, "_soffice_convert", _fake_soffice)
    cli = TestClient(docsvc.app)
    hdrs = {"Authorization": "Bearer hard-doc-tok"}

    r1 = cli.post(
        "/v1/convert",
        headers=hdrs,
        data={"target_format": "pdf", "response_mode": "binary"},
        files={"file": ("doc-a.doc", b"SAME-CONTENT-BYTES", "application/msword")},
    )
    r2 = cli.post(
        "/v1/convert",
        headers=hdrs,
        data={"target_format": "pdf", "response_mode": "binary"},
        files={"file": ("renamed-a.doc", b"SAME-CONTENT-BYTES", "application/msword")},
    )
    assert r1.status_code == 200 and r2.status_code == 200
    assert soffice_calls == 1, "相同字节二次转换应直接命中 SHA256 缓存"
    assert r1.content == r2.content
    assert "renamed-a.pdf" in r2.headers.get("content-disposition", "")

    # 写入第 2、第 3 个不同内容触发最大 2 条淘汰
    cli.post("/v1/convert", headers=hdrs, data={"target_format": "pdf"}, files={"file": ("b.doc", b"B-BYTES", "application/msword")})
    cli.post("/v1/convert", headers=hdrs, data={"target_format": "pdf"}, files={"file": ("c.doc", b"C-BYTES", "application/msword")})
    assert len(docsvc._RESULT_CACHE) == 2

    # 4. 信号量排队超时返回 503 中文忙时提示
    monkeypatch.setenv("DSH_DOC_QUEUE_TIMEOUT_SEC", "0.05")
    monkeypatch.setattr(docsvc, "_SEMAPHORE", asyncio.Semaphore(0))
    r_busy = cli.post(
        "/v1/convert",
        headers=hdrs,
        data={"target_format": "pdf"},
        files={"file": ("busy.doc", b"NEW-UNCACHED-BYTES", "application/msword")},
    )
    assert r_busy.status_code == 503
    assert "繁忙" in r_busy.json()["error"]


def test_hub_port_lock_sqlite_wal_and_concurrent_spawn_limit(monkeypatch, tmp_path):
    """验证 Hub 并发端口分配零撞号、SQLite WAL/busy_timeout 与 concurrent_spawn_limit 默认 12。"""
    # 加载 jupyterhub_config.py
    class _CfgNode(dict):
        def __getattr__(self, k):
            return self.setdefault(k, _CfgNode())

        def __setattr__(self, k, v):
            self[k] = v

    cfg = _CfgNode()
    fake_native = types.ModuleType("nativeauthenticator")
    fake_native.__file__ = str(tmp_path / "nativeauthenticator.py")
    fake_intranet_auth = types.ModuleType("intranet_auth")
    fake_intranet_auth.IntranetAuthenticator = type("IntranetAuthenticator", (), {})
    fake_isc_auth = types.ModuleType("isc_auth")
    fake_docker = types.ModuleType("docker")
    fake_docker_errors = types.ModuleType("docker.errors")
    fake_docker_errors.APIError = Exception
    fake_ds = types.ModuleType("dockerspawner")
    fake_ds.DockerSpawner = type("DockerSpawner", (), {})
    fake_jh_login = types.ModuleType("jupyterhub.handlers.login")
    fake_jh_login.LogoutHandler = type("LogoutHandler", (), {"get": lambda self, *a, **kw: None})

    for mod_name, mod_obj in (
        ("nativeauthenticator", fake_native),
        ("intranet_auth", fake_intranet_auth),
        ("isc_auth", fake_isc_auth),
        ("docker", fake_docker),
        ("docker.errors", fake_docker_errors),
        ("dockerspawner", fake_ds),
        ("jupyterhub", types.ModuleType("jupyterhub")),
        ("jupyterhub.handlers", types.ModuleType("jupyterhub.handlers")),
        ("jupyterhub.handlers.login", fake_jh_login),
    ):
        monkeypatch.setitem(sys.modules, mod_name, mod_obj)

    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://dsh.intranet.test")
    monkeypatch.setenv("DSH_INSTANCE_IMAGE", "dsh-web-instance:test")
    monkeypatch.setenv("DSH_INTERNAL_NETWORK", "dsh-web-internal")
    monkeypatch.setenv("DSH_LLM_GATEWAY_URL", "http://model-gateway:4000/v1")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-master")
    monkeypatch.setenv("LLM_MODELS", '[{"id":"m1","upstream":"m1"}]')
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "pf-tok")
    monkeypatch.setenv("DSH_IDP", "")
    monkeypatch.setenv("DSH_CONCURRENT_SPAWN_LIMIT", "16")

    import urllib.request as _ur

    monkeypatch.setattr(_ur, "urlopen", lambda *a, **kw: (_ for _ in ()).throw(OSError("offline")))

    ns = {"get_config": lambda: cfg, "__file__": str(HUB_DIR / "jupyterhub_config.py"), "__name__": "_test_jhub_hard"}
    exec(compile((HUB_DIR / "jupyterhub_config.py").read_text(encoding="utf-8"), str(HUB_DIR / "jupyterhub_config.py"), "exec"), ns)

    assert cfg["JupyterHub"]["concurrent_spawn_limit"] == 16
    assert cfg["JupyterHub"]["db_kwargs"] == {"connect_args": {"timeout": 30}}

    # 验证 SQLite WAL & busy_timeout listener 实际对文件库生效
    db_file = tmp_path / "hub_wal_test.sqlite"
    test_eng = create_engine(f"sqlite:///{db_file.as_posix()}")
    try:
        with test_eng.connect() as conn:
            jmode = conn.execute(text("PRAGMA journal_mode")).scalar()
            btimeout = conn.execute(text("PRAGMA busy_timeout")).scalar()
        assert str(jmode).lower() == "wal"
        assert int(btimeout) == 30000
    finally:
        test_eng.dispose()

    # 验证 8 个并发线程在 8 端口窄池内零撞号
    alloc_fn = ns["allocate_worker_host_port"]
    ns["_PORT_RESERVATIONS"].clear()
    fake_cli = types.SimpleNamespace(base_url="tcp://worker-1:2375", containers=lambda all=True: [])

    barrier = threading.Barrier(8)

    def _alloc_one(idx: int) -> int:
        barrier.wait()
        return alloc_fn(fake_cli, f"concurrent_user_{idx}", (32300, 32307))

    with ThreadPoolExecutor(max_workers=8) as pool:
        assigned = list(pool.map(_alloc_one, range(8)))
    assert len(set(assigned)) == 8, f"并发端口分配发生撞号: {assigned}"


def test_guardian_oom_137_no_respawn_and_docker_client_closing(monkeypatch):
    """验证 guardian 对 OOM exitCode=137 不自动重拉，且所有临时 DockerClient 均被关闭。"""
    if "docker" not in sys.modules:
        monkeypatch.setitem(sys.modules, "docker", types.SimpleNamespace())
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "g-tok")
    g_mod = _load_script_module("guardian_hardening_test", HUB_DIR / "guardian.py")

    assert g_mod._should_respawn_exit(0) == (False, "graceful")
    assert g_mod._should_respawn_exit(143) == (False, "graceful")
    assert g_mod._should_respawn_exit(137) == (False, "oom_killed")
    assert g_mod._should_respawn_exit(1, {"oomKilled": "true"}) == (False, "oom_killed")
    assert g_mod._should_respawn_exit(1, {"oomKilled": "false"}) == (True, "crash")

    closed_labels: list[str] = []

    class _DummyCli:
        def __init__(self, label: str, found_name: str = ""):
            self.label = label
            self._found_name = found_name
            self.containers = types.SimpleNamespace(
                get=self._get,
                list=lambda **_kw: [],
            )

        def _get(self, cname: str):
            if cname == self._found_name:
                return types.SimpleNamespace(name=cname, client=self, attrs={"State": {"Running": False}}, labels={})
            raise RuntimeError("not found")

        def close(self):
            closed_labels.append(self.label)

    # _find_instance_container 必须立即关闭未命中的客户端
    monkeypatch.setattr(
        g_mod,
        "_worker_docker_clients",
        lambda: [("w1", _DummyCli("w1")), ("w2", _DummyCli("w2", "dsh-web-alice")), ("w3", _DummyCli("w3"))],
    )
    node, ctr = g_mod._find_instance_container("dsh-web-alice")
    assert node == "w2" and ctr is not None
    assert "w1" in closed_labels and "w3" in closed_labels and "w2" not in closed_labels

    # _stats 必须关闭全部临时客户端
    closed_labels.clear()
    monkeypatch.setattr(
        g_mod,
        "_worker_docker_clients",
        lambda: [("w1", _DummyCli("w1")), ("w2", _DummyCli("w2"))],
    )
    h = g_mod.Handler.__new__(g_mod.Handler)
    h._stats()
    assert sorted(closed_labels) == ["w1", "w2"]

    # _apps_status / _remove_app 必须关闭 _core_docker_client
    closed_labels.clear()
    monkeypatch.setattr(g_mod, "_core_docker_client", lambda: _DummyCli("core"))
    h._apps_status()
    h._remove_app({"service_name": "demoapp"})
    assert closed_labels == ["core", "core"]


def test_start_sh_iptables_fallback_remote_skip_and_log_guard():
    """验证 start.sh 的 iptables/iptables-legacy 探测、DSH_ALLOW_NO_IPTABLES 开关、远程免轮询与日志截断。"""
    start_sh = (DEPLOY_DIR / "instance/start.sh").read_text(encoding="utf-8")
    assert "for _cand_ipt in iptables iptables-legacy iptables-nft;" in start_sh
    assert "DSH_ALLOW_NO_IPTABLES" in start_sh
    assert "xt_state" in start_sh
    assert "ipt_REJECT" in start_sh
    assert "_POLL_TARGETS" in start_sh
    assert "DSH_LOG_MAX_BYTES" in start_sh
    assert ">> /tmp/dsh.log 2>&1 &" in start_sh
    # 验证语法合法
    subprocess.run(["bash", "-n", str(DEPLOY_DIR / "instance/start.sh")], check=True)


def test_exact_custom_llm_endpoint_detection_and_url_resolution():
    """验证非标精确推理端点判定（OpenAI / Anthropic）、目标 URL 原样保留与协议前缀剥离。"""
    from app.model_orchestrator import (
        is_exact_custom_llm_endpoint,
        resolve_exact_llm_target_url,
        strip_litellm_protocol_prefix,
    )

    # 重庆国网等非标精确路径：必须判为精确自定义端点并原样直连不拼接 /chat/completions
    sgcc_url = "http://25.64.72.153:18064/llm/qwen38/flash"
    assert is_exact_custom_llm_endpoint(sgcc_url, "openai") is True
    assert is_exact_custom_llm_endpoint(sgcc_url + "/", "openai") is True
    assert is_exact_custom_llm_endpoint(sgcc_url + "?tenant=cq", "openai") is True
    assert resolve_exact_llm_target_url(sgcc_url, "openai") == sgcc_url
    assert resolve_exact_llm_target_url(sgcc_url + "?tenant=cq", "openai") == sgcc_url + "?tenant=cq"

    # 标准 OpenAI /v1、/chat/completions、/models、裸域名与环境变量引用均不误判为非标端点
    for std_url in (
        "http://10.88.1.1:8000",
        "http://10.88.1.1:8000/v1",
        "http://10.88.1.1:8000/v1/",
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "http://10.88.1.1:8000/v1/chat/completions",
        "http://10.88.1.1:8000/v1/models",
        "os.environ/LLM_UPSTREAM_BASE_URL",
        "",
    ):
        assert is_exact_custom_llm_endpoint(std_url, "openai") is False, std_url

    # 混合池内标准 /compatible-mode/v1 与 /v1/models 亦能正确解析为 chat/completions
    assert (
        resolve_exact_llm_target_url("https://dashscope.aliyuncs.com/compatible-mode/v1", "openai")
        == "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
    )
    assert (
        resolve_exact_llm_target_url("http://10.88.1.1:8000/v1/models", "openai")
        == "http://10.88.1.1:8000/v1/chat/completions"
    )

    # Anthropic 协议非标与标准路径判定
    assert is_exact_custom_llm_endpoint("http://25.64.72.153:18064/claude/sonnet", "anthropic") is True
    assert (
        resolve_exact_llm_target_url("http://25.64.72.153:18064/claude/sonnet", "anthropic")
        == "http://25.64.72.153:18064/claude/sonnet"
    )
    for std_anth in (
        "http://10.88.1.1:8000",
        "http://10.88.1.1:8000/v1",
        "http://10.88.1.1:8000/v1/messages",
        "http://10.88.1.1:8000/messages",
    ):
        assert is_exact_custom_llm_endpoint(std_anth, "anthropic") is False, std_anth

    # LiteLLM 协议前缀剥离，保留组织/模型斜杠名
    assert strip_litellm_protocol_prefix("openai/qwen38-flash") == "qwen38-flash"
    assert strip_litellm_protocol_prefix("openai/Qwen/Qwen3-32B") == "Qwen/Qwen3-32B"
    assert strip_litellm_protocol_prefix("Qwen/Qwen3-32B") == "Qwen/Qwen3-32B"
    assert strip_litellm_protocol_prefix("deepseek/deepseek-reasoner") == "deepseek-reasoner"


def test_open_gateway_exact_custom_llm_routing_auth_modes_weighted_lb_and_streaming(monkeypatch):
    """验证非标精确端点直连路由：自定义鉴权头零伪造 Bearer、上游 model 重写、reasoning_effort/thinking、多实例加权轮询与 SSE 流式透传。"""
    from app.foundation import AuditLog, AutomationKeyStore, ConfigStore, RoleStore, ServiceStore
    from app.model_orchestrator import NO_BEARER_SENTINEL, save_gateway_resilience
    import app.open_gateway as og_mod

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    try:
        AuditLog(engine).ensure()
        RoleStore(engine).ensure()
        ServiceStore(engine).ensure()
        ak_store = AutomationKeyStore(engine)
        ak_store.ensure()
        ConfigStore(engine).ensure()
        save_gateway_resilience(engine, "admin", {"timeout_sec": 35, "num_retries": 2})

        registry = og_mod.OpenCapabilityRegistry(engine)
        registry.ensure()
        _, raw_key = ak_store.create_key("admin", "exact-llm-tester", scopes=["llm"])

        tier_nodes_map: dict[str, list[dict]] = {
            "dsh-fast": [
                {
                    "id": "qwen38-flash-next",
                    "upstream": "openai/qwen38-flash",
                    "protocol": "openai",
                    "auth_mode": "custom_headers",
                    "api_key": NO_BEARER_SENTINEL,
                    "headers": {"X-App-Id": "sgcc-cq", "X-App-Secret": "sec-custom-888"},
                    "query_params": {"tenant": "cq"},
                    "endpoints": [
                        {"url": "http://25.64.72.153:18064/llm/qwen38/flash", "weight": 1},
                    ],
                }
            ],
            "dsh-lb": [
                {
                    "id": "qwen38-multi",
                    "upstream": "openai/qwen38-flash",
                    "protocol": "openai",
                    "auth_mode": "bearer",
                    "api_key": "global-node-key",
                    "headers": {"X-Cluster": "cq-pool"},
                    "query_params": {},
                    "endpoints": [
                        {"url": "http://25.64.72.153:18064/llm/qwen38/flash-a", "weight": 3, "api_key": "inst-key-a"},
                        {"url": "http://25.64.72.154:18064/v1", "weight": 1, "api_key": "inst-key-b"},
                    ],
                }
            ],
            "dsh-query": [
                {
                    "id": "qwen-query-auth",
                    "upstream": "qwen-q",
                    "protocol": "openai",
                    "auth_mode": "query",
                    "api_key": "",
                    "headers": {},
                    "query_params": {"ak": "q-secret-77"},
                    "endpoints": [{"url": "http://25.64.72.155:18064/llm/qwen/query", "weight": 1}],
                }
            ],
            "dsh-none": [
                {
                    "id": "qwen-no-auth",
                    "upstream": "qwen-open",
                    "protocol": "openai",
                    "auth_mode": "none",
                    "api_key": "dsh-no-bearer",
                    "headers": {},
                    "query_params": {},
                    "endpoints": [{"url": "http://25.64.72.156:18064/llm/qwen/open", "weight": 1}],
                }
            ],
        }

        gw_app = FastAPI()
        og_mod.register_open_gateway_routes(
            gw_app,
            "",
            engine=engine,
            registry=registry,
            automation_keys=ak_store,
            services=ServiceStore(engine),
            audit=AuditLog(engine),
            identify=lambda _req: (None, None),
            require_admin=lambda _req: (None, JSONResponse({"error": "forbidden"}, status_code=403)),
            roles_of=lambda _u: [],
            service_token="svc-tok",
            public_origin="https://dsh.intranet.test",
            llm_gateway_url_fn=lambda: "http://model-gateway:4000/v1",
            primary_model_fn=lambda: "qwen38-flash-next",
            resolve_exact_tier_nodes_fn=lambda tid: tier_nodes_map.get(tid, []),
            model_tiers_snapshot_fn=lambda: {
                "default_model": "dsh-fast",
                "tiers": [
                    {"id": "dsh-fast", "name": "极速模式", "reasoning_effort": "none", "nodes": [{"id": "qwen38-flash-next"}]},
                    {"id": "dsh-lb", "name": "多实例均衡", "reasoning_effort": "low", "nodes": [{"id": "qwen38-multi"}]},
                    {"id": "dsh-query", "name": "查询鉴权", "reasoning_effort": "", "nodes": [{"id": "qwen-query-auth"}]},
                    {"id": "dsh-none", "name": "无鉴权", "reasoning_effort": "", "nodes": [{"id": "qwen-no-auth"}]},
                ],
                "pool": [],
                "mapping": {},
                "system_one_router": {"enabled": False},
            },
            automation_trigger_fn=lambda *_a, **_kw: JSONResponse({"ok": True}),
        )

        recorded: list[dict] = []
        reject_effort_once = {"flag": False}

        class _FakeStreamResp:
            def __init__(self, status_code: int, chunks: list[bytes]):
                self.status_code = status_code
                self._chunks = chunks
                self.headers = {"content-type": "text/event-stream"}

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def aiter_bytes(self):
                for ch in self._chunks:
                    yield ch

        class _MockExactClient:
            async def post(self, url, content=None, headers=None, timeout=None, **kw):
                body = json.loads(content.decode("utf-8"))
                recorded.append({"mode": "post", "url": url, "headers": dict(headers or {}), "body": body, "timeout": timeout})
                if reject_effort_once["flag"] and "reasoning_effort" in body:
                    reject_effort_once["flag"] = False
                    return types.SimpleNamespace(
                        status_code=400,
                        content=b'{"error":"reasoning_effort unsupported"}',
                        headers={"content-type": "application/json"},
                    )
                payload = {"model": body.get("model"), "choices": [{"message": {"content": f"ok:{url}"}}]}
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                return types.SimpleNamespace(status_code=200, content=raw, headers={"content-type": "application/json"})

            def stream(self, method, url, content=None, headers=None, timeout=None, **kw):
                body = json.loads(content.decode("utf-8"))
                recorded.append({"mode": "stream", "url": url, "headers": dict(headers or {}), "body": body, "timeout": timeout})
                return _FakeStreamResp(
                    200,
                    [
                        f'data: {{"choices":[{{"delta":{{"content":"流式:{body.get("model")}"}}}}]}}\n\n'.encode("utf-8"),
                        b"data: [DONE]\n\n",
                    ],
                )

        monkeypatch.setattr(og_mod, "get_shared_async_client", lambda: _MockExactClient())

        tc = TestClient(gw_app)
        hdrs = {"Authorization": f"Bearer {raw_key}"}

        # 1) 重庆国网非标精确端点：原样直连 + custom_headers 鉴权（零伪造 Bearer）+ model 剥离 openai/ + reasoning_effort
        r1 = tc.post(
            "/api/open/v1/llm/v1/chat/completions",
            headers=hdrs,
            json={"model": "dsh-fast", "messages": [{"role": "user", "content": "你好"}]},
        )
        assert r1.status_code == 200, r1.text
        c1 = recorded[-1]
        assert c1["url"] == "http://25.64.72.153:18064/llm/qwen38/flash?tenant=cq"
        assert "/chat/completions" not in c1["url"]
        assert c1["headers"]["X-App-Id"] == "sgcc-cq"
        assert c1["headers"]["X-App-Secret"] == "sec-custom-888"
        assert not any(k.lower() == "authorization" for k in c1["headers"])
        assert c1["body"]["model"] == "qwen38-flash"
        assert c1["body"]["reasoning_effort"] == "none"
        assert isinstance(c1["timeout"], httpx.Timeout) and c1["timeout"].read == 35.0

        # 2) 尊重显式请求体中的 reasoning_effort 与 thinking 字段（不覆写、不冲突注入）
        r_exp_eff = tc.post(
            "/api/open/v1/llm/v1/chat/completions",
            headers=hdrs,
            json={"model": "dsh-fast", "reasoning_effort": "high", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert r_exp_eff.status_code == 200
        assert recorded[-1]["body"]["reasoning_effort"] == "high"

        r_thinking = tc.post(
            "/api/open/v1/llm/v1/chat/completions",
            headers=hdrs,
            json={"model": "dsh-fast", "thinking": {"type": "enabled", "budget_tokens": 512}, "messages": [{"role": "user", "content": "hi"}]},
        )
        assert r_thinking.status_code == 200
        assert "reasoning_effort" not in recorded[-1]["body"]
        assert recorded[-1]["body"]["thinking"] == {"type": "enabled", "budget_tokens": 512}

        # 3) 上游不支持自动注入的 reasoning_effort 返回 400 -> 自动剥离重试成功
        reject_effort_once["flag"] = True
        before_n = len(recorded)
        r_400_retry = tc.post(
            "/api/open/v1/llm/v1/chat/completions",
            headers=hdrs,
            json={"model": "dsh-fast", "messages": [{"role": "user", "content": "retry"}]},
        )
        assert r_400_retry.status_code == 200
        assert len(recorded) == before_n + 2
        assert recorded[-2]["body"].get("reasoning_effort") == "none"
        assert "reasoning_effort" not in recorded[-1]["body"]

        # 4) query / none 鉴权模式零 Authorization 泄漏
        assert tc.post("/api/open/v1/llm/v1/chat/completions", headers=hdrs, json={"model": "dsh-query", "messages": [{"role": "user", "content": "q"}]}).status_code == 200
        assert recorded[-1]["url"] == "http://25.64.72.155:18064/llm/qwen/query?ak=q-secret-77"
        assert not any(k.lower() == "authorization" for k in recorded[-1]["headers"])

        assert tc.post("/api/open/v1/llm/v1/chat/completions", headers=hdrs, json={"model": "dsh-none", "messages": [{"role": "user", "content": "n"}]}).status_code == 200
        assert recorded[-1]["url"] == "http://25.64.72.156:18064/llm/qwen/open"
        assert not any(k.lower() == "authorization" for k in recorded[-1]["headers"])

        # 5) SSE 流式直连（零缓冲 text/event-stream + 精确路径）
        r_sse = tc.post(
            "/api/open/v1/llm/v1/chat/completions",
            headers=hdrs,
            json={"model": "dsh-fast", "stream": True, "messages": [{"role": "user", "content": "流式测试"}]},
        )
        assert r_sse.status_code == 200
        assert "text/event-stream" in (r_sse.headers.get("content-type") or "")
        assert r_sse.headers.get("x-accel-buffering") == "no"
        assert "流式:qwen38-flash" in r_sse.text
        assert recorded[-1]["mode"] == "stream"
        assert recorded[-1]["url"] == "http://25.64.72.153:18064/llm/qwen38/flash?tenant=cq"

        # 6) 多实例平滑加权轮询（3:1 权重，混编非标精确端点 + 标准 /v1 端点 + 每实例独立 Key）
        lb_start = len(recorded)
        for _ in range(8):
            r_lb = tc.post(
                "/api/open/v1/llm/v1/chat/completions",
                headers=hdrs,
                json={"model": "dsh-lb", "messages": [{"role": "user", "content": "lb"}]},
            )
            assert r_lb.status_code == 200
        lb_calls = recorded[lb_start:]
        url_a = "http://25.64.72.153:18064/llm/qwen38/flash-a"
        url_b = "http://25.64.72.154:18064/v1/chat/completions"
        hits_a = [c for c in lb_calls if c["url"] == url_a]
        hits_b = [c for c in lb_calls if c["url"] == url_b]
        assert len(hits_a) == 6, f"3:1 权重 8 次请求应命中实例 A 6 次，实际 {len(hits_a)}"
        assert len(hits_b) == 2, f"3:1 权重 8 次请求应命中实例 B 2 次，实际 {len(hits_b)}"
        assert all(c["headers"].get("Authorization") == "Bearer inst-key-a" for c in hits_a)
        assert all(c["headers"].get("Authorization") == "Bearer inst-key-b" for c in hits_b)
        assert all(c["headers"].get("X-Cluster") == "cq-pool" for c in lb_calls)
    finally:
        engine.dispose()


def test_open_gateway_exact_custom_llm_failover_per_instance_and_fallback_tier(monkeypatch):
    """验证非标精确端点故障转移：同档次实例 404/503/ConnectError 切下一实例，全挂自动降级至 fallback_tier_id（同步与 SSE 流式均透传 X-DSH-Fallback-Model）。"""
    from app.foundation import AuditLog, AutomationKeyStore, ConfigStore, RoleStore, ServiceStore
    from app.model_orchestrator import save_gateway_resilience
    import app.open_gateway as og_mod

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    try:
        AuditLog(engine).ensure()
        RoleStore(engine).ensure()
        ServiceStore(engine).ensure()
        ak_store = AutomationKeyStore(engine)
        ak_store.ensure()
        ConfigStore(engine).ensure()
        save_gateway_resilience(engine, "admin", {"timeout_sec": 25, "num_retries": 1, "allowed_fails": 1, "cooldown_sec": 30})

        registry = og_mod.OpenCapabilityRegistry(engine)
        registry.ensure()
        _, raw_key = ak_store.create_key("admin", "failover-tester", scopes=["llm"])

        tier_nodes_map: dict[str, list[dict]] = {
            "dsh-fast": [
                {
                    "id": "qwen-primary",
                    "upstream": "qwen38-flash",
                    "protocol": "openai",
                    "auth_mode": "custom_headers",
                    "headers": {"X-Auth": "pri-tok"},
                    "endpoints": [
                        {"url": "http://25.64.72.153:18064/llm/qwen38/node1", "weight": 10},
                        {"url": "http://25.64.72.153:18064/llm/qwen38/node2", "weight": 1},
                    ],
                }
            ],
            "dsh-default": [
                {
                    "id": "qwen-fallback",
                    "upstream": "qwen38-think",
                    "protocol": "openai",
                    "auth_mode": "custom_headers",
                    "headers": {"X-Auth": "fb-tok"},
                    "endpoints": [
                        {"url": "http://25.64.72.159:18064/llm/qwen38/think", "weight": 1},
                    ],
                }
            ],
        }

        gw_app = FastAPI()
        og_mod.register_open_gateway_routes(
            gw_app,
            "",
            engine=engine,
            registry=registry,
            automation_keys=ak_store,
            services=ServiceStore(engine),
            audit=AuditLog(engine),
            identify=lambda _req: (None, None),
            require_admin=lambda _req: (None, JSONResponse({"error": "forbidden"}, status_code=403)),
            roles_of=lambda _u: [],
            service_token="svc-tok",
            public_origin="https://dsh.intranet.test",
            llm_gateway_url_fn=lambda: "http://model-gateway:4000/v1",
            primary_model_fn=lambda: "qwen-primary",
            resolve_exact_tier_nodes_fn=lambda tid: tier_nodes_map.get(tid, []),
            model_tiers_snapshot_fn=lambda: {
                "default_model": "dsh-fast",
                "tiers": [
                    {
                        "id": "dsh-fast",
                        "name": "极速模式",
                        "routing_strategy": "priority-failover",
                        "fallbackTier": "dsh-default",
                        "reasoning_effort": "none",
                        "nodes": [{"id": "qwen-primary"}],
                    },
                    {
                        "id": "dsh-default",
                        "name": "思考备档",
                        "reasoning_effort": "high",
                        "nodes": [{"id": "qwen-fallback"}],
                    },
                ],
                "pool": [],
                "mapping": {},
                "system_one_router": {"enabled": False},
            },
            automation_trigger_fn=lambda *_a, **_kw: JSONResponse({"ok": True}),
        )

        behaviors: dict[str, object] = {}
        seen_urls: list[str] = []

        class _FakeStreamResp:
            def __init__(self, status_code: int, chunks: list[bytes], *, fail_before_first: bool = False):
                self.status_code = status_code
                self._chunks = chunks
                self._fail_before_first = fail_before_first
                self.headers = {"content-type": "text/event-stream"}

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def aread(self):
                return b"".join(self._chunks)

            async def aiter_bytes(self):
                if self._fail_before_first:
                    raise httpx.ReadTimeout("dropped before first SSE chunk")
                for ch in self._chunks:
                    yield ch

        class _FakeFailStream:
            def __init__(self, exc: Exception):
                self._exc = exc

            async def __aenter__(self):
                raise self._exc

            async def __aexit__(self, *args):
                return False

        class _FailoverClient:
            async def post(self, url, content=None, headers=None, timeout=None, **kw):
                seen_urls.append(url)
                action = behaviors.get(url, 200)
                if isinstance(action, Exception):
                    raise action
                status = int(action)
                body = json.loads(content.decode("utf-8"))
                if status != 200:
                    return types.SimpleNamespace(status_code=status, content=f"err:{status}".encode(), headers={"content-type": "application/json"})
                raw = json.dumps({"model": body["model"], "choices": [{"message": {"content": f"from:{url}"}}]}).encode("utf-8")
                return types.SimpleNamespace(status_code=200, content=raw, headers={"content-type": "application/json"})

            def stream(self, method, url, content=None, headers=None, timeout=None, **kw):
                seen_urls.append(url)
                action = behaviors.get(url, 200)
                if isinstance(action, Exception):
                    return _FakeFailStream(action)
                if action == "drop_first":
                    return _FakeStreamResp(200, [], fail_before_first=True)
                status = int(action)
                if status != 200:
                    return _FakeStreamResp(status, [f"err:{status}".encode()])
                return _FakeStreamResp(
                    200,
                    [f'data: {{"choices":[{{"delta":{{"content":"sse:{url}"}}}}]}}\n\n'.encode("utf-8"), b"data: [DONE]\n\n"],
                )

        monkeypatch.setattr(og_mod, "get_shared_async_client", lambda: _FailoverClient())
        tc = TestClient(gw_app)
        hdrs = {"Authorization": f"Bearer {raw_key}"}

        u1 = "http://25.64.72.153:18064/llm/qwen38/node1"
        u2 = "http://25.64.72.153:18064/llm/qwen38/node2"
        ufb = "http://25.64.72.159:18064/llm/qwen38/think"

        # 1) 同档位实例 1 返回 503 -> 自动故障转移到实例 2
        behaviors.clear()
        behaviors[u1] = 503
        behaviors[u2] = 200
        seen_urls.clear()
        r_inst_fo = tc.post("/api/open/v1/llm/v1/chat/completions", headers=hdrs, json={"model": "dsh-fast", "messages": [{"role": "user", "content": "a"}]})
        assert r_inst_fo.status_code == 200, r_inst_fo.text
        assert r_inst_fo.json()["choices"][0]["message"]["content"] == f"from:{u2}"
        assert r_inst_fo.headers.get("x-dsh-fallback-model") is None
        assert seen_urls == [u1, u2]

        # 2) 主档位全实例失败（404 + ConnectError）-> 自动降级到 fallback_tier_id 并设置 X-DSH-Fallback-Model
        behaviors.clear()
        behaviors[u1] = 404
        behaviors[u2] = httpx.ConnectError("node2 unreachable")
        behaviors[ufb] = 200
        seen_urls.clear()
        r_tier_fo = tc.post("/api/open/v1/llm/v1/chat/completions", headers=hdrs, json={"model": "dsh-fast", "messages": [{"role": "user", "content": "b"}]})
        assert r_tier_fo.status_code == 200, r_tier_fo.text
        assert r_tier_fo.headers.get("x-dsh-fallback-model") == "dsh-default"
        assert r_tier_fo.json()["choices"][0]["message"]["content"] == f"from:{ufb}"
        assert ufb in seen_urls

        # 3) SSE 流式首包前连接中断 + 503 -> 无损降级到 fallback_tier_id 且 HTTP 头透传 X-DSH-Fallback-Model
        behaviors.clear()
        behaviors[u1] = "drop_first"
        behaviors[u2] = 503
        behaviors[ufb] = 200
        seen_urls.clear()
        r_sse_fo = tc.post("/api/open/v1/llm/v1/chat/completions", headers=hdrs, json={"model": "dsh-fast", "stream": True, "messages": [{"role": "user", "content": "c"}]})
        assert r_sse_fo.status_code == 200, r_sse_fo.text
        assert r_sse_fo.headers.get("x-dsh-fallback-model") == "dsh-default"
        assert f"sse:{ufb}" in r_sse_fo.text
    finally:
        engine.dispose()


def test_ops_playground_and_gateway_exact_custom_llm_end_to_end(monkeypatch, tmp_path):
    """端到端回归：注册重庆国网非标精确端点 qwen38-flash-next 并绑定至 dsh-fast，验证 /ops 档位拨测、A/B 沙箱与 /api/open/v1/llm 100% 直连成功且脱敏。"""
    db_file = tmp_path / "exact_e2e.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "e2e-svc-master-token")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "e2e-session-secret-0123456789")
    monkeypatch.setenv("JUPYTERHUB_API_TOKEN", "e2e-hub-api-token")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("JUPYTERHUB_SERVICE_PREFIX", "/services/platform/")
    monkeypatch.setenv("JUPYTERHUB_OAUTH_CALLBACK_URL", "/services/platform/oauth_callback")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://xiaoxin.cq.sgcc.test:31081")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-e2e-litellm-key")
    monkeypatch.setenv(
        "LLM_MODELS",
        json.dumps([{"id": "seed-fast", "name": "SeedFast", "upstream": "Qwen3-8B", "weight": 10}]),
    )

    import app.main as main_mod
    import app.open_gateway as og_mod
    from app.foundation import RoleStore

    importlib.reload(main_mod)
    try:
        main_mod._seed_internal_roles()
        rs = RoleStore(main_mod.engine)
        rs.ensure()
        rs.grant("admin", "platform-admin")
        monkeypatch.setattr(main_mod, "_hub_user", lambda u: {"name": u} if u == "admin" else None)
        monkeypatch.setattr(main_mod, "_is_admin", lambda u: u == "admin")
        monkeypatch.setattr(main_mod, "_check_enabled", lambda u: None)
        monkeypatch.setattr(
            main_mod,
            "_litellm",
            lambda method, path, body=None, timeout=15: types.SimpleNamespace(
                status_code=200,
                text="{}",
                json=lambda: {"data": []} if path == "/model/info" else {"ok": True},
            ),
        )

        admin_cookie = main_mod.signer.dumps({"u": "admin"})
        adm_hdrs = {
            "Cookie": f"dsh-platform-session={admin_cookie}",
            "Origin": "https://xiaoxin.cq.sgcc.test:31081",
        }
        tc = TestClient(main_mod.app)

        sgcc_url = "http://25.64.72.153:18064/llm/qwen38/flash"
        # 1) 通过 /ops API 纳管重庆国网非标节点并绑定至 dsh-fast 档位
        r_add = tc.post(
            "/services/platform/api/admin/model-pool",
            headers=adm_hdrs,
            json={
                "id": "qwen38-flash-next",
                "name": "国网 Qwen38 Flash",
                "upstream": "qwen38-flash",
                "protocol": "openai",
                "auth_mode": "custom_headers",
                "headers": {"X-SGCC-Auth": "sgcc-secret-token-999"},
                "endpoints": [{"url": sgcc_url, "weight": 1}],
            },
        )
        assert r_add.status_code == 200, r_add.text
        r_bind = tc.post(
            "/services/platform/api/admin/model-tiers",
            headers=adm_hdrs,
            json={"pool_routes": {"dsh-fast": ["qwen38-flash-next"]}},
        )
        assert r_bind.status_code == 200, r_bind.text

        # 2) Mock 共享客户端拦截真实请求：绝不可命中 model-gateway:4000 或 .../flash/chat/completions
        upstream_hits: list[dict] = []
        simulate_error = {"flag": False}

        class _MockSgccStream:
            def __init__(self, url: str):
                self.status_code = 200
                self.headers = {"content-type": "text/event-stream"}
                self._url = url

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def aiter_bytes(self):
                yield b'data: {"choices":[{"delta":{"content":"\xe6\xb8\x9d\xe7\x94\xb5\xe6\xb5\x81\xe5\xbc\x8f"}}]}\n\n'
                yield b"data: [DONE]\n\n"

        class _MockSgccClient:
            async def post(self, url, content=None, headers=None, timeout=None, **kw):
                body = json.loads(content.decode("utf-8"))
                upstream_hits.append({"mode": "post", "url": url, "headers": dict(headers or {}), "body": body})
                assert url == sgcc_url, f"必须原样直连 {sgcc_url}，不应命中 {url}"
                if simulate_error["flag"]:
                    return types.SimpleNamespace(
                        status_code=500,
                        text="upstream failed with sgcc-secret-token-999",
                        content=b"upstream failed with sgcc-secret-token-999",
                        headers={"content-type": "text/plain"},
                    )
                payload = {
                    "model": "qwen38-flash",
                    "choices": [{"message": {"content": "服务当前在线，运行正常。", "reasoning_content": "快速校验通过"}}],
                    "usage": {"total_tokens": 18},
                }
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                return types.SimpleNamespace(
                    status_code=200,
                    text=raw.decode("utf-8"),
                    content=raw,
                    headers={"content-type": "application/json"},
                    json=lambda p=payload: p,
                )

            def stream(self, method, url, content=None, headers=None, timeout=None, **kw):
                body = json.loads(content.decode("utf-8"))
                upstream_hits.append({"mode": "stream", "url": url, "headers": dict(headers or {}), "body": body})
                assert url == sgcc_url, f"流式亦须原样直连 {sgcc_url}，不应命中 {url}"
                return _MockSgccStream(url)

        monkeypatch.setattr(og_mod, "get_shared_async_client", lambda: _MockSgccClient())

        # 3) /ops 逻辑档位一键测速 GET /api/admin/model-test/dsh-fast
        r_tier_probe = tc.get("/services/platform/api/admin/model-test/dsh-fast", headers=adm_hdrs)
        assert r_tier_probe.status_code == 200, r_tier_probe.text
        tp_data = r_tier_probe.json()
        assert tp_data["ok"] is True
        assert tp_data["hit_url"] == sgcc_url
        assert tp_data["reply"] == "服务当前在线，运行正常。"
        assert upstream_hits[-1]["headers"]["X-SGCC-Auth"] == "sgcc-secret-token-999"
        assert not any(k.lower() == "authorization" for k in upstream_hits[-1]["headers"])

        # 4) /ops 在线对话与 A/B 沙箱 POST /api/admin/model-tiers/dsh-fast/test
        r_pg = tc.post(
            "/services/platform/api/admin/model-tiers/dsh-fast/test",
            headers=adm_hdrs,
            json={"prompt": "请汇报当前状态", "reasoning_effort": "none"},
        )
        assert r_pg.status_code == 200, r_pg.text
        pg_data = r_pg.json()
        assert pg_data["ok"] is True
        assert pg_data["hit_url"] == sgcc_url
        assert pg_data["reply"] == "服务当前在线，运行正常。"
        assert pg_data["reasoning_content"] == "快速校验通过"
        assert upstream_hits[-1]["body"]["model"] == "qwen38-flash"

        # 5) 沙箱报错时自动脱敏自定义鉴权头密钥
        simulate_error["flag"] = True
        r_err = tc.post(
            "/services/platform/api/admin/model-tiers/dsh-fast/test",
            headers=adm_hdrs,
            json={"prompt": "trigger error"},
        )
        assert r_err.status_code == 200
        assert r_err.json()["ok"] is False
        assert "sgcc-secret-token-999" not in r_err.json().get("error", "")
        assert "[REDACTED]" in r_err.json().get("error", "")
        simulate_error["flag"] = False

        # 6) 开放模型网关 POST /api/open/v1/llm/v1/chat/completions（同步 + SSE 流式）
        r_ak = tc.post(
            "/services/platform/api/admin/automation-keys",
            headers=adm_hdrs,
            json={"name": "sgcc-caller", "scopes": ["llm"]},
        )
        assert r_ak.status_code == 200, r_ak.text
        ak_hdrs = {"Authorization": f"Bearer {r_ak.json()['api_key']}"}

        r_gw_sync = tc.post(
            "/services/platform/api/open/v1/llm/v1/chat/completions",
            headers=ak_hdrs,
            json={"model": "dsh-fast", "messages": [{"role": "user", "content": "同步调用"}]},
        )
        assert r_gw_sync.status_code == 200, r_gw_sync.text
        assert r_gw_sync.json()["choices"][0]["message"]["content"] == "服务当前在线，运行正常。"

        r_gw_sse = tc.post(
            "/services/platform/api/open/v1/llm/v1/chat/completions",
            headers=ak_hdrs,
            json={"model": "dsh-fast", "stream": True, "messages": [{"role": "user", "content": "流式调用"}]},
        )
        assert r_gw_sse.status_code == 200, r_gw_sse.text
        assert "渝电流式" in r_gw_sse.text
        assert upstream_hits[-1]["mode"] == "stream"
        assert upstream_hits[-1]["url"] == sgcc_url
    finally:
        main_mod.engine.dispose()


def test_normalize_reasoning_effort_full_matrix():
    """回归 P0-6：normalize_reasoning_effort 必须正确解析默认档位、legacy thinking_mode 与 off/on/auto 别名。"""
    from app.model_orchestrator import normalize_reasoning_effort

    # None 走档位默认值
    assert normalize_reasoning_effort(None, tier_id="dsh-fast") == "none"
    assert normalize_reasoning_effort(None, tier_id="dsh-default") == "medium"
    assert normalize_reasoning_effort(None, tier_id="custom-tier") == ""

    # 显式空串保持不传参，但若显式传了 legacy_thinking_mode 则按 legacy 生效
    assert normalize_reasoning_effort("", tier_id="dsh-fast") == ""
    assert normalize_reasoning_effort("", tier_id="dsh-default") == ""
    assert normalize_reasoning_effort("", tier_id="dsh-fast", legacy_thinking_mode="force_on") == "high"
    assert normalize_reasoning_effort(None, tier_id="dsh-default", legacy_thinking_mode="force_off") == "none"
    assert normalize_reasoning_effort(None, tier_id="dsh-default", legacy_thinking_mode="passthrough") == ""
    assert normalize_reasoning_effort(None, tier_id="dsh-fast", legacy_thinking_mode="on") == "high"

    # off / on / auto / force_off / force_on / passthrough 别名
    assert normalize_reasoning_effort("off") == "none"
    assert normalize_reasoning_effort("force_off") == "none"
    assert normalize_reasoning_effort("on") == "high"
    assert normalize_reasoning_effort("force_on") == "high"
    assert normalize_reasoning_effort("auto", tier_id="dsh-default") == ""
    assert normalize_reasoning_effort("passthrough", tier_id="dsh-default") == ""

    # 显式标准档位优先于 legacy
    assert normalize_reasoning_effort("low", tier_id="dsh-default", legacy_thinking_mode="force_off") == "low"
    assert normalize_reasoning_effort("xhigh", tier_id="dsh-fast") == "xhigh"


def test_streaming_cancelled_error_closes_context_manager():
    """回归 P0-7：流式请求在首包前触发 CancelledError 时必须立即调用 cm.__aexit__ 归还连接池。"""
    import asyncio
    from app.open_gateway import dispatch_exact_tier_stream

    exit_calls: list[tuple] = []

    class _CancelAiter:
        def __aiter__(self):
            return self

        async def __anext__(self):
            raise asyncio.CancelledError()

    class _CancelStreamResp:
        status_code = 200
        headers = {"content-type": "text/event-stream"}

        def aiter_bytes(self):
            return _CancelAiter()

    class _TrackingCM:
        async def __aenter__(self):
            return _CancelStreamResp()

        async def __aexit__(self, exc_type, exc, tb):
            exit_calls.append((exc_type, exc))
            return False

    class _FakeStreamClient:
        def stream(self, method, url, **kwargs):
            return _TrackingCM()

    async def _run():
        with pytest.raises(asyncio.CancelledError):
            await dispatch_exact_tier_stream(
                tier_id="dsh-fast",
                base_req={"model": "dsh-fast", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
                tier_def={"id": "dsh-fast", "reasoning_effort": "none"},
                bound_nodes=[
                    {
                        "id": "exact-node",
                        "upstream": "qwen38-flash",
                        "protocol": "openai",
                        "auth_mode": "none",
                        "endpoints": [{"url": "http://10.99.0.1:8000/llm/qwen/flash", "weight": 1}],
                    }
                ],
                client=_FakeStreamClient(),  # type: ignore[arg-type]
            )

    asyncio.run(_run())
    assert len(exit_calls) == 1
    assert exit_calls[0][0] is asyncio.CancelledError


def test_managed_app_auth_bearer_and_token_parity():
    """回归 P0-3：open_gateway 与 foundation_http 必须同时兼容 Authorization: Bearer 与 token 两种标准头。"""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import StaticPool

    from app.foundation import AuditLog, AutomationKeyStore, ConfigStore, RoleStore, ServiceStore
    from app.foundation_http import register_foundation
    from app.open_gateway import OpenCapabilityRegistry, register_open_gateway_routes

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE isc_users (user_id TEXT PRIMARY KEY, login_name TEXT, real_name TEXT,"
                    " user_status TEXT DEFAULT '1', bizorg_id TEXT DEFAULT '', position_name TEXT DEFAULT '',"
                    " position_code TEXT DEFAULT '', duty TEXT DEFAULT '', employ_no TEXT DEFAULT '',"
                    " base_org_id TEXT DEFAULT '', email TEXT DEFAULT '', mobile TEXT DEFAULT '',"
                    " job TEXT DEFAULT '', is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT DEFAULT '{}')"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE isc_bizorgs (bizorg_id TEXT PRIMARY KEY, bizorg_name TEXT, parent_bizorg_id TEXT,"
                    " bizorg_type TEXT DEFAULT '', bizorg_code TEXT DEFAULT '', short_name TEXT DEFAULT '',"
                    " bizorg_catlog TEXT DEFAULT '1', sort_no TEXT DEFAULT '', base_org_code TEXT DEFAULT '',"
                    " bizorg_desc TEXT DEFAULT '', is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT DEFAULT '{}')"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE isc_user_orgs (user_id TEXT, bizorg_id TEXT, is_primary INTEGER DEFAULT 1,"
                    " update_date TEXT DEFAULT '', PRIMARY KEY (user_id, bizorg_id))"
                )
            )
        ConfigStore(engine).ensure()
        audit = AuditLog(engine)
        audit.ensure()
        roles = RoleStore(engine)
        roles.ensure()
        services = ServiceStore(engine)
        services.ensure()
        ak_store = AutomationKeyStore(engine)
        ak_store.ensure()
        reg = OpenCapabilityRegistry(engine)
        reg.ensure()

        reg_svc = services.register("admin", "demoapp", "http://dsh-app-demoapp:8000", title="演示应用")
        app_token = reg_svc["token"]
        master_tok = "pf-master-secret-token-001"

        app = FastAPI()

        def _identify(req):
            auth = req.headers.get("authorization", "")
            if auth == "token user-hub-tok-zhangsan":
                return ("zhangsan", "instance")
            return (None, None)

        register_foundation(app, "", engine, _identify, roles.roles_of, master_tok)
        register_open_gateway_routes(
            app,
            "",
            engine=engine,
            registry=reg,
            automation_keys=ak_store,
            services=services,
            audit=audit,
            identify=_identify,
            require_admin=lambda r: (None, None),
            roles_of=roles.roles_of,
            service_token=master_tok,
            public_origin="http://127.0.0.1:8000",
            llm_gateway_url_fn=lambda: "http://127.0.0.1:4000/v1",
        )

        tc = TestClient(app)
        # foundation_http: /api/idp/directory (_any_service) 同时认 Bearer 与 token
        assert tc.get("/api/idp/directory", headers={"Authorization": f"Bearer {app_token}"}).status_code == 200
        assert tc.get("/api/idp/directory", headers={"Authorization": f"token {app_token}"}).status_code == 200
        assert tc.get("/api/idp/directory", headers={"Authorization": f"Bearer {master_tok}"}).status_code == 200
        assert tc.get("/api/idp/directory", headers={"Authorization": f"token {master_tok}"}).status_code == 200
        # foundation_http: /api/services/registry (_service) 同时认 Bearer 与 token
        assert tc.get("/api/services/registry", headers={"Authorization": f"Bearer {master_tok}"}).status_code == 200
        assert tc.get("/api/services/registry", headers={"Authorization": f"token {master_tok}"}).status_code == 200

        # open_gateway: /api/open/v1/idp/directory 同时认 Bearer / token 场景应用令牌与主令牌，且不破坏普通用户 token 透传
        r_b = tc.get("/api/open/v1/idp/directory", headers={"Authorization": f"Bearer {app_token}"})
        r_t = tc.get("/api/open/v1/idp/directory", headers={"Authorization": f"token {app_token}"})
        r_m = tc.get("/api/open/v1/idp/directory", headers={"Authorization": f"token {master_tok}"})
        r_u = tc.get("/api/open/v1/idp/directory", headers={"Authorization": "token user-hub-tok-zhangsan"})
        assert r_b.status_code == 200
        assert r_t.status_code == 200
        assert r_m.status_code == 200
        assert r_u.status_code == 200
    finally:
        engine.dispose()


def test_library_doc_service_auth_header_rotation_and_skip_unchanged(monkeypatch):
    """回归 P0-4：library.py 调用 doc-service 携带 Bearer 令牌、45s 超时、多副本轮询，并跳过未变化文档。"""
    import base64
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool
    import urllib.request

    import app.library as lib_mod

    seen_calls: list[dict] = []

    class _FakeResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"markdown": "# 提取正文\n测试内容"}).encode("utf-8")

    class _FakeOpener:
        def open(self, req, timeout=None):
            seen_calls.append(
                {
                    "url": req.full_url,
                    "auth": req.get_header("Authorization"),
                    "timeout": timeout,
                }
            )
            return _FakeResp()

    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **kw: _FakeOpener())
    monkeypatch.setenv("DSH_DOC_API_TOKEN", "doc-secret-tok-99")
    monkeypatch.delenv("DSH_LIBRARY_DOC_TIMEOUT_SEC", raising=False)

    urls = ["http://doc-node-1:8090", "http://doc-node-2:8090"]
    md1 = lib_mod._extract_via_doc_service(".pdf", b"%PDF-1.4 fake", doc_urls=urls)
    md2 = lib_mod._extract_via_doc_service(".pdf", b"%PDF-1.4 fake", doc_urls=urls)
    assert md1 == "# 提取正文\n测试内容"
    assert md2 == "# 提取正文\n测试内容"
    assert len(seen_calls) == 2
    assert seen_calls[0]["auth"] == "Bearer doc-secret-tok-99"
    assert seen_calls[0]["timeout"] == 45.0
    assert seen_calls[0]["url"] != seen_calls[1]["url"]

    # 验证 sync_personal_items 跳过未变化文档（mtime/size 与内容哈希未变时不重调 doc-service）
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    try:
        store = lib_mod.LibraryStore(engine, doc_service_resolver=lambda: (urls, "doc-secret-tok-99"))
        store.ensure()
        b64_doc = base64.b64encode(b"%PDF-1.4 sample").decode("ascii")
        item = {
            "rel_path": "报告/测试.pdf",
            "title": "测试.pdf",
            "ext": ".pdf",
            "size_bytes": 15,
            "updated_at": "2026-12-09T01:00:00Z",
            "content_b64": b64_doc,
        }
        before_calls = len(seen_calls)
        res1 = store.sync_personal_items("alice", [item])
        assert res1["synced"] == 1 and res1["skipped"] == 0
        assert len(seen_calls) == before_calls + 1

        # 第二次同步完全一致的条目：跳过提取与重索引，不再调用 doc-service
        res2 = store.sync_personal_items("alice", [item])
        assert res2["synced"] == 1 and res2["skipped"] == 1
        assert len(seen_calls) == before_calls + 1
    finally:
        engine.dispose()


def test_doc_service_dpi_max_pages_validation_and_render_page_cap(monkeypatch, tmp_path):
    """回归 doc-service：非法 dpi/max_pages 返回 400、DSH_DOC_MAX_RENDER_PAGES 限页生效且 _run_bounded_cmd 关闭管道 FD。"""
    import base64
    from fastapi.testclient import TestClient

    docsvc = _load_script_module("docsvc_audit_fix_test", DEPLOY_DIR / "doc-service/app.py")
    monkeypatch.delenv("DSH_DOC_API_TOKEN", raising=False)
    monkeypatch.delenv("DSH_PLATFORM_API_TOKEN", raising=False)
    monkeypatch.setenv("DSH_DOC_MAX_RENDER_PAGES", "2")

    tc = TestClient(docsvc.app)
    b64_small = base64.b64encode(b"hello world").decode("ascii")

    # 1) 非法 dpi / max_pages 返回 HTTP 400（不抛 500 ValueError）
    r_bad_dpi = tc.post(
        "/v1/convert",
        json={"filename": "a.pdf", "content_base64": b64_small, "target_format": "png_pages", "dpi": "not-a-number"},
    )
    assert r_bad_dpi.status_code == 400

    r_bad_mp = tc.post(
        "/v1/extract",
        json={"filename": "a.txt", "content_base64": b64_small, "max_pages": "xyz"},
    )
    assert r_bad_mp.status_code == 400

    # 2) DSH_DOC_MAX_RENDER_PAGES=2 限制 png_pages 单次渲染页数（通过 3 页 OFD bundle 端到端验证）
    import io
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (4, 4), color=(255, 255, 255)).save(buf, format="PNG")
    tiny_png = buf.getvalue()
    monkeypatch.setattr(
        docsvc,
        "_render_ofd_bundle",
        lambda raw, tmp_d, max_p=200: {
            "page_count": 3,
            "pages": [
                {"page": 1, "png_bytes": tiny_png, "text": "p1"},
                {"page": 2, "png_bytes": tiny_png, "text": "p2"},
                {"page": 3, "png_bytes": tiny_png, "text": "p3"},
            ],
        },
    )
    b64_ofd = base64.b64encode(b"PK\x03\x04fake-ofd").decode("ascii")

    r_over = tc.post(
        "/v1/convert",
        json={"filename": "three.ofd", "content_base64": b64_ofd, "target_format": "png_pages"},
    )
    assert r_over.status_code == 422
    assert "最多渲染 2 页" in r_over.json()["error"]

    r_ok = tc.post(
        "/v1/convert",
        json={"filename": "three.ofd", "content_base64": b64_ofd, "target_format": "png_pages", "pages": "1-2"},
    )
    assert r_ok.status_code == 200, r_ok.text
    assert len(r_ok.json()["pages"]) == 2

    # 3) _run_bounded_cmd 正常与失败路径均关闭 stdout/stderr
    out = docsvc._run_bounded_cmd([sys.executable, "-c", "print('ok')"], cwd=tmp_path)
    assert out.strip() == b"ok"
    with pytest.raises(RuntimeError):
        docsvc._run_bounded_cmd([sys.executable, "-c", "import sys; sys.exit(2)"], cwd=tmp_path)


def test_upstream_node_pool_round_robin_tie_breaker():
    """回归 UpstreamNodePool：相同 inflight 下采用轮询游标均匀分流，高载/故障节点自动退后。"""
    from app.open_gateway import UpstreamNodePool

    pool = UpstreamNodePool(cooldown_sec=10.0)
    urls = ["http://doc-a:8090", "http://doc-b:8090"]
    first_picks = [pool.order_candidates(urls)[0] for _ in range(6)]
    assert first_picks == [
        "http://doc-a:8090",
        "http://doc-b:8090",
        "http://doc-a:8090",
        "http://doc-b:8090",
        "http://doc-a:8090",
        "http://doc-b:8090",
    ]
    # inflight 更高时退后
    pool.acquire("http://doc-a:8090")
    assert pool.order_candidates(urls)[0] == "http://doc-b:8090"
    pool.release("http://doc-a:8090", failed=True)
    # 故障冷却期退后
    assert pool.order_candidates(urls)[0] == "http://doc-b:8090"


def test_isc_sync_store_concurrent_isolation(tmp_path):
    """回归 IscSyncStore：并发 apply('syncUser') 绝不共享可变 _deleted_logins/_ensured_logins。"""
    from sqlalchemy import create_engine, text

    from app.foundation import IscSyncStore

    db_path = tmp_path / "isc_conc.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False, "timeout": 30})
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE isc_users (user_id TEXT PRIMARY KEY, login_name TEXT, real_name TEXT,"
                    " user_status TEXT DEFAULT '1', bizorg_id TEXT DEFAULT '', position_name TEXT DEFAULT '',"
                    " position_code TEXT DEFAULT '', duty TEXT DEFAULT '', employ_no TEXT DEFAULT '',"
                    " base_org_id TEXT DEFAULT '', email TEXT DEFAULT '', mobile TEXT DEFAULT '',"
                    " job TEXT DEFAULT '', is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT DEFAULT '{}')"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE isc_user_orgs (user_id TEXT, bizorg_id TEXT, is_primary INTEGER DEFAULT 1,"
                    " update_date TEXT DEFAULT '', PRIMARY KEY (user_id, bizorg_id))"
                )
            )
        store = IscSyncStore(engine)
        assert not hasattr(store, "_deleted_logins")
        assert not hasattr(store, "_ensured_logins")

        def _worker(i: int):
            is_del = (i % 2 == 1)
            login = f"u_conc_{i}"
            res = store.apply(
                "syncUser",
                [
                    {
                        "USER_ID": f"uid_{i}",
                        "LOGIN_NAME": login,
                        "REAL_NAME": f"员工{i}",
                        "USER_STATUS": "0" if is_del else "1",
                        "IS_DELETED": "1" if is_del else "0",
                        "UPDATE_DATE": "2026-12-09 12:00:00",
                    }
                ],
            )
            return i, is_del, login, res

        with ThreadPoolExecutor(max_workers=6) as ex:
            results = list(ex.map(_worker, range(12)))
        for _i, is_del, login, res in results:
            if is_del:
                assert res.get("deleted") == [login]
                assert "ensured" not in res
            else:
                assert res.get("ensured") == [login]
                assert "deleted" not in res
    finally:
        engine.dispose()


def test_workshop_ai_draft_exact_path_dispatch_and_422_retry(monkeypatch):
    """回归 P0-5：POST /api/workshop/ai-draft 支持非标精确端点直连与 422 剥离 reasoning_effort 重试。"""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    from app.catalog import CatalogStore, register_catalog_routes
    from app.foundation import AuditLog, RoleStore, ServiceStore
    from app.security import EgressWhitelistStore

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    try:
        cat = CatalogStore(engine)
        cat.ensure()
        eg = EgressWhitelistStore(engine)
        eg.ensure()
        svcs = ServiceStore(engine)
        svcs.ensure()
        aud = AuditLog(engine)
        aud.ensure()
        roles = RoleStore(engine)
        roles.ensure()

        exact_calls: list[dict] = []
        draft_json = json.dumps(
            {
                "title": "变电巡检助手",
                "avatarChar": "巡",
                "roleTitle": "运维 · 变电巡检",
                "description": "核对每日变电站巡检记录与隐患闭环。",
                "systemPrompt": "1. 逐项核对巡检表；2. 严禁编造数据。",
                "skills": ["office-xlsx"],
                "playwright": False,
                "starterPrompts": ["生成今日巡检日报"],
            },
            ensure_ascii=False,
        )

        async def _fake_exact_dispatch(tier_id: str, payload_obj: dict, *, timeout_sec: float = 60.0):
            exact_calls.append({"tier_id": tier_id, "payload": dict(payload_obj), "timeout_sec": timeout_sec})
            return 200, {"choices": [{"message": {"content": draft_json}}]}

        app = FastAPI()
        register_catalog_routes(
            app,
            "",
            catalog=cat,
            egress=eg,
            services=svcs,
            audit=aud,
            identify=lambda r: ("alice", "browser"),
            roles_of=roles.roles_of,
            default_model_fn=lambda: "dsh-fast",
            exact_llm_dispatch_fn=_fake_exact_dispatch,
        )
        tc = TestClient(app)
        r = tc.post("/api/workshop/ai-draft", json={"idea": "每天核对变电站巡检记录"})
        assert r.status_code == 200, r.text
        assert r.json()["draft"]["title"] == "变电巡检助手"
        assert len(exact_calls) == 1
        assert exact_calls[0]["tier_id"] == "dsh-fast"
        assert exact_calls[0]["payload"]["reasoning_effort"] == "minimal"

        # 当精确端点回调返回 None 时走 LiteLLM 共享客户端，且 422 自动剥离 reasoning_effort 重试
        litellm_payloads: list[dict] = []

        class _Fake422Client:
            def __init__(self, *a, **kw):
                pass

            async def post(self, url, headers=None, json=None, **kw):
                litellm_payloads.append(dict(json or {}))
                if "reasoning_effort" in (json or {}):
                    return type("R", (), {"status_code": 422, "text": "Unprocessable Entity", "json": lambda self: {}})()
                return type(
                    "R",
                    (),
                    {
                        "status_code": 200,
                        "text": draft_json,
                        "json": lambda self: {"choices": [{"message": {"content": draft_json}}]},
                    },
                )()

        monkeypatch.setattr(httpx, "AsyncClient", _Fake422Client)

        async def _none_exact(*a, **kw):
            return None

        app3 = FastAPI()
        register_catalog_routes(
            app3,
            "",
            catalog=cat,
            egress=eg,
            services=svcs,
            audit=aud,
            identify=lambda r: ("alice", "browser"),
            roles_of=roles.roles_of,
            gateway_url_fn=lambda: "http://litellm:4000/v1",
            master_key="sk-test",
            default_model_fn=lambda: "dsh-default",
            exact_llm_dispatch_fn=_none_exact,
        )
        r3 = TestClient(app3).post("/api/workshop/ai-draft", json={"idea": "变电巡检"})
        assert r3.status_code == 200, r3.text
        assert len(litellm_payloads) == 2
        assert litellm_payloads[0].get("reasoning_effort") == "minimal"
        assert "reasoning_effort" not in litellm_payloads[1]
    finally:
        engine.dispose()


def test_p0_p1_hardening_gateway_oauth_non_admin_llm_and_sqlite_path(tmp_path, monkeypatch):
    """回归多项核心审计修复：
    - entrypoint.sh 允许空 LLM_UPSTREAM_API_KEY 且 query_params 不重复进 api_base；
    - builtin_capabilities mcp-sqlite 指向本地 /home/dsh/.dsh/local-analysis.db；
    - _apply_tier_nodes 零中断先增后删 + 多端点按比例缩权；
    - ops_set_tier 非标精确端点遇 LiteLLM 故障返回 200 + litellm_sync_warning；
    - 非管理员调用 /api/open/v1/llm/v1/models 剥离内部池配置，调用直连物理模型 ID 返回 403；
    - oauth_login 遵循 DSH_TRUSTED_HOSTS 双域名 Cookie 且拦截未授权 Host。
    """
    import importlib
    from fastapi.testclient import TestClient

    # 1) mcp-sqlite 已退役，browser 显式纳入内置 MCP 列表
    from app.builtin_capabilities import BUILTIN_GENERAL_MCPS

    assert all(m["item"] != "mcp-sqlite" for m in BUILTIN_GENERAL_MCPS)
    assert any(m["item"] == "browser" and m.get("default_enabled") is True for m in BUILTIN_GENERAL_MCPS)

    # 2) entrypoint.sh 允许空 LLM_UPSTREAM_API_KEY 且 query_params 仅收口至 extra_query
    entry_src = (DEPLOY_DIR / "model-gateway/entrypoint.sh").read_text(encoding="utf-8")
    assert 'export LLM_UPSTREAM_API_KEY="__dsh_no_bearer__"' in entry_src
    py_start = entry_src.rindex("python3 - <<'PY'\n") + len("python3 - <<'PY'\n")
    py_end = entry_src.index("\nPY\n", py_start)
    py_body = (
        entry_src[py_start:py_end]
        .replace('"/app/litellm-config.yaml"', json.dumps(str(tmp_path / "litellm-config.yaml")))
        .replace('"/app/sitecustomize.py"', json.dumps(str(tmp_path / "sitecustomize.py")))
    )
    models_json = json.dumps(
        [
            {
                "id": "q-node",
                "upstream": "qwen-plus",
                "auth_mode": "query",
                "endpoint_url": "http://10.1.0.9:8000/v1?ak=old",
                "query_params": {"ak": "q123"},
            }
        ]
    )
    subprocess.run(
        [sys.executable, "-c", py_body],
        env={**os.environ, "LLM_MODELS": models_json},
        check=True,
    )
    cfg = json.loads((tmp_path / "litellm-config.yaml").read_text(encoding="utf-8"))
    lp = cfg["model_list"][0]["litellm_params"]
    assert "?" not in lp["api_base"]
    assert lp["extra_query"] == {"ak": "q123"}

    # 3) Platform main.py 综合回归：zero-downtime swap + exact non-fatal warning + non-admin LLM + oauth_login
    db_file = tmp_path / "hardening_full.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("JUPYTERHUB_API_URL", "http://hub:8081/hub/api")
    monkeypatch.setenv("DSH_PUBLIC_ORIGIN", "https://dsh.500234.cn")
    monkeypatch.setenv("DSH_TRUSTED_HOSTS", "10.64.10.20:31080,alt.intranet.local")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-tok-hardening-all")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "hardening-all-secret-key-32bytes!")
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-litellm-hardening-all")
    monkeypatch.setenv("DSH_PLATFORM_ADMINS", "admin")
    monkeypatch.setenv("DSH_IDP", "local")
    monkeypatch.setenv(
        "LLM_MODELS",
        json.dumps(
            [
                {
                    "id": "seed-multi",
                    "upstream": "qwen3-32b",
                    "weight": 1,
                    "endpoints": [
                        {"url": "http://10.50.0.1:8000/v1", "weight": 60},
                        {"url": "http://10.50.0.2:8000/v1", "weight": 40},
                    ],
                },
                {
                    "id": "exact-cq",
                    "upstream": "qwen38-flash",
                    "auth_mode": "custom_headers",
                    "headers": {"X-App-Key": "secret-x"},
                    "endpoint_url": "http://10.50.0.9:18064/llm/qwen38/flash",
                },
            ]
        ),
    )

    import app.main as main_mod

    main_mod = importlib.reload(main_mod)
    try:
        main_mod.audit_store.ensure()
        main_mod.service_store.ensure()
        main_mod.user_status_store.ensure()
        main_mod.RoleStore(main_mod.engine).ensure()
        main_mod.RoleStore(main_mod.engine).seed(["admin"])
        main_mod.access_store.ensure()
        main_mod.open_capability_registry.ensure()
        main_mod.automation_key_store.ensure()

        # 3a) _apply_tier_nodes 先 POST /model/new 再 POST /model/delete + 多端点权重同步缩放
        litellm_ops: list[tuple[str, str, dict]] = []
        created_counter = {"n": 0}

        def _fake_litellm(method: str, path: str, body=None):
            litellm_ops.append((method, path, dict(body) if isinstance(body, dict) else {}))
            if method == "GET" and path == "/model/info":
                return type(
                    "R",
                    (),
                    {
                        "status_code": 200,
                        "text": "{}",
                        "json": lambda self: {"data": [{"model_name": "dsh-default", "model_info": {"id": "old-dep-1"}}]},
                    },
                )()
            if method == "POST" and path == "/model/new":
                created_counter["n"] += 1
                cid = f"new-dep-{created_counter['n']}"
                return type(
                    "R",
                    (),
                    {"status_code": 200, "text": "{}", "json": lambda self, _cid=cid: {"model_info": {"id": _cid}}},
                )()
            return type("R", (), {"status_code": 200, "text": "{}", "json": lambda self: {}})()

        monkeypatch.setattr(main_mod, "_litellm", _fake_litellm)
        tier_def_scaled = {"id": "dsh-default", "nodes": [{"id": "seed-multi", "weight": 2}]}
        err = main_mod._apply_tier_nodes("dsh-default", ["seed-multi"], tier_def=tier_def_scaled)
        assert err is None
        paths_seq = [p for _, p, _ in litellm_ops]
        assert paths_seq == ["/model/info", "/model/new", "/model/new", "/model/delete"]
        new_weights = [b["litellm_params"]["weight"] for _, p, b in litellm_ops if p == "/model/new"]
        assert new_weights == [100, 67]  # 60*2=120, 40*2=80 -> 归一化至 max=100 -> [100, 67]
        assert "reasoning_effort" not in litellm_ops[1][2]["litellm_params"]

        # 3b) ops_set_tier 非标精确端点遇 LiteLLM 宕机返回 200 + litellm_sync_warning
        def _failing_litellm(method: str, path: str, body=None):
            raise httpx.ConnectError("litellm down")

        monkeypatch.setattr(main_mod, "_litellm", _failing_litellm)
        monkeypatch.setattr(main_mod, "_users_directory", lambda: {"admin": True})
        tc = TestClient(main_mod.app)
        adm_ck = main_mod.signer.dumps({"u": "admin"})
        adm_h = {"Cookie": f"{main_mod.SESSION_COOKIE}={adm_ck}", "Origin": "https://dsh.500234.cn"}
        r_set = tc.post(
            "/services/platform/api/admin/model-tiers",
            headers=adm_h,
            json={"pool_routes": {"dsh-fast": ["exact-cq"], "dsh-default": ["exact-cq"]}},
        )
        assert r_set.status_code == 200, r_set.text
        assert r_set.json()["ok"] is True
        assert "dsh-fast" in (r_set.json().get("litellm_sync_warning") or {})

        # 3c) 非管理员 /llm/v1/models 剥离内部池细节，且拦截直连底层物理模型 ID
        _, raw_ak = main_mod.automation_key_store.create_key("admin", "non-admin-llm", scopes=["llm"])
        ak_h = {"Authorization": f"Bearer {raw_ak}"}
        r_models = tc.get("/services/platform/api/open/v1/llm/v1/models", headers=ak_h)
        assert r_models.status_code == 200, r_models.text
        m_data = r_models.json()
        assert m_data["ok"] is True and m_data["object"] == "list"
        for forbidden_key in ("pool", "effective_routes", "internal_openai_base_url", "system_one_router"):
            assert forbidden_key not in m_data

        r_phys = tc.post(
            "/services/platform/api/open/v1/llm/v1/chat/completions",
            headers=ak_h,
            json={"model": "seed-multi", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert r_phys.status_code == 403
        assert r_phys.json()["code"] == "physical_model_denied"

        # 3d) oauth_login 支持 DSH_TRUSTED_HOSTS 双域名且拦截未授权 Host
        r_http_trusted = tc.get(
            "/services/platform/oauth_login?next=/ops",
            headers={"Host": "10.64.10.20:31080", "X-Forwarded-Proto": "http"},
            follow_redirects=False,
        )
        assert r_http_trusted.status_code in (302, 307)
        assert r_http_trusted.headers["location"].startswith("http://10.64.10.20:31080/hub/api/oauth2/authorize?")
        assert "Secure" not in r_http_trusted.headers.get("set-cookie", "")

        r_evil_host = tc.get(
            "/services/platform/oauth_login?next=/ops",
            headers={"Host": "evil.attacker.com", "X-Forwarded-Proto": "http"},
            follow_redirects=False,
        )
        assert r_evil_host.headers["location"].startswith("https://dsh.500234.cn/hub/api/oauth2/authorize?")
        assert "Secure" in r_evil_host.headers.get("set-cookie", "")
    finally:
        main_mod.engine.dispose()


def test_flexible_services_removable_presets_and_three_way_speech_full_urls(monkeypatch):
    """验证非核心预置服务可改可删不复活、doc 禁止删除，以及语音 3 能力拆开绑定全量完整 URL 零拼接。"""
    from app.foundation import AuditLog, AutomationKeyStore, ConfigStore, RoleStore, ServiceStore
    import app.open_gateway as og_mod

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    try:
        AuditLog(engine).ensure()
        RoleStore(engine).ensure()
        ServiceStore(engine).ensure()
        ak_store = AutomationKeyStore(engine)
        ak_store.ensure()
        ConfigStore(engine).ensure()

        registry = og_mod.OpenCapabilityRegistry(engine)
        registry.ensure()
        _, raw_key = ak_store.create_key(
            "admin",
            "speech-split-tester",
            scopes=["speech", "vision", "image", "image_edit", "embedding", "rerank"],
        )

        gw_app = FastAPI()
        og_mod.register_open_gateway_routes(
            gw_app,
            "",
            engine=engine,
            registry=registry,
            automation_keys=ak_store,
            services=ServiceStore(engine),
            audit=AuditLog(engine),
            identify=lambda _req: ("admin", "browser"),
            require_admin=lambda _req: ("admin", None),
            roles_of=lambda _u: ["platform-admin"],
            service_token="svc-tok",
            public_origin="https://dsh.intranet.test",
            llm_gateway_url_fn=lambda: "http://model-gateway:4000/v1",
            model_tiers_snapshot_fn=lambda: {"default_model": "dsh-fast", "tiers": [], "pool": [], "system_one_router": {"enabled": False}},
            automation_trigger_fn=lambda *_a, **_kw: JSONResponse({"ok": True}),
        )

        # 屏蔽后台健康探测实际联网
        async def _fake_probe(url, hp, tok="", hdrs=None):
            return {"url": url, "ok": True, "status_code": 200, "ms": 5, "detail": 200, "diagnosis_zh": "ok"}

        monkeypatch.setattr(og_mod, "_probe_node_async", _fake_probe)
        tc = TestClient(gw_app)

        # 1) 全新初始列表：仅 core doc 存在且不可删；不预塞任何未配置的多合一空壳卡；9 项单职责原子模板全部就绪
        r_list = tc.get("/api/admin/open-services")
        assert r_list.status_code == 200, r_list.text
        data0 = r_list.json()
        svc_map = {s["id"]: s for s in data0["services"]}
        assert svc_map["doc"]["removable"] is False
        assert svc_map["doc"]["core_required"] is True
        for ghost_sid in ("speech", "vision", "image", "embedding", "decision"):
            assert ghost_sid not in svc_map
        tpl_ids = [t["id"] for t in data0["preset_templates"]]
        assert tpl_ids == ["asr", "diarize", "tts", "vision", "image", "image_edit", "embedding", "rerank", "decision"]
        assert all(t["installed"] is False for t in data0["preset_templates"])
        assert len(data0["capability_bindings"]) == 9

        # 2) doc 无覆盖时禁止删除（400）
        r_del_doc = tc.delete("/api/admin/open-services/doc")
        assert r_del_doc.status_code == 400

        # 3) 按需新增可选预置服务后支持在线改名、改说明与彻底移除（墓碑持久化，重新实例化 Registry 也不复活）
        r_edit_vis = tc.post(
            "/api/admin/open-services",
            json={"id": "vision", "title": "票据视觉识别", "description": "自定义说明", "urls": ["http://10.185.4.250:8090/v1/ocr"]},
        )
        assert r_edit_vis.status_code == 200, r_edit_vis.text
        assert r_edit_vis.json()["service"]["title"] == "票据视觉识别"
        assert r_edit_vis.json()["service"]["removable"] is True
        assert tc.delete("/api/admin/open-services/vision").status_code == 200

        # 模拟重启：新建 Registry 读取同一数据库，已移除项绝不复活
        fresh_reg = og_mod.OpenCapabilityRegistry(engine)
        fresh_ids = {d["id"] for d in fresh_reg.list_definitions()}
        assert "doc" in fresh_ids and "vision" not in fresh_ids

        # 4) 拆开接入 5 个全量 URL 独立单职责服务（ASR / Diarize / TTS / Embedding / Rerank）并分别映射
        for cid, title, full_url in (
            ("voice-asr", "短语音识别服务", "http://10.185.4.240:8020/v1/audio/transcriptions"),
            ("voice-diarize", "会议声纹分离服务", "http://10.185.4.241:8021/custom/diarize"),
            ("cosyvoice-tts", "CosyVoice 合成服务", "http://10.185.4.242:8022/api/v2/tts"),
            ("bge-embed", "BGE 文本向量化服务", "http://10.185.4.243:8023/api/embed"),
            ("bge-rerank", "BGE 语义重排服务", "http://10.185.4.244:8024/api/rerank"),
        ):
            r_up = tc.post(
                "/api/admin/open-services",
                json={"id": cid, "title": title, "category_id": "multimodal", "urls": [full_url], "auth_mode": "none"},
            )
            assert r_up.status_code == 200, r_up.text

        r_bind = tc.put(
            "/api/admin/open-capability-bindings",
            json={
                "bindings": {
                    "speech_asr": {"target_type": "service", "service_id": "voice-asr", "path": ""},
                    "speech_diarize": {"target_type": "service", "service_id": "voice-diarize", "path": ""},
                    "speech_tts": {"target_type": "service", "service_id": "cosyvoice-tts", "path": ""},
                    "embedding": {"target_type": "service", "service_id": "bge-embed", "path": ""},
                    "rerank": {"target_type": "service", "service_id": "bge-rerank", "path": ""},
                }
            },
        )
        assert r_bind.status_code == 200, r_bind.text

        # 被 speech_tts / rerank 绑定中的自定义服务受 409 删除保护
        assert tc.delete("/api/admin/open-services/cosyvoice-tts").status_code == 409
        assert tc.delete("/api/admin/open-services/bge-rerank").status_code == 409

        captured_urls: list[tuple[str, str]] = []

        class _FakeForwardResp:
            def __init__(self, status_code: int, payload: bytes, ctype: str = "application/json"):
                self.status_code = status_code
                self._payload = payload
                self.headers = {"content-type": ctype}

            async def aiter_bytes(self):
                yield self._payload

            async def aclose(self):
                return None

        class _MockPoolClient:
            def build_request(self, method, url, **kw):
                captured_urls.append((method, str(url)))
                return types.SimpleNamespace(method=method, url=str(url))

            async def send(self, req, stream=False):
                if "tts" in req.url:
                    return _FakeForwardResp(200, b"FAKE_MP3_BYTES", "audio/mpeg")
                return _FakeForwardResp(200, json.dumps({"ok": True, "hit": req.url}).encode("utf-8"))

        monkeypatch.setattr(og_mod, "get_shared_async_client", lambda: _MockPoolClient())
        ak_hdr = {"Authorization": f"Bearer {raw_key}"}

        # 短语音听写 -> 命中 voice-asr 全量 URL，零额外路径拼接
        r_asr = tc.post(
            "/api/open/v1/speech/v1/audio/transcriptions",
            headers=ak_hdr,
            files={"file": ("clip.wav", b"RIFFDATA", "audio/wav")},
        )
        assert r_asr.status_code == 200, r_asr.text
        assert captured_urls[-1] == ("POST", "http://10.185.4.240:8020/v1/audio/transcriptions")

        # 会议声纹分离 -> 命中 voice-diarize 全量 URL，零额外路径拼接
        r_diar = tc.post(
            "/api/open/v1/speech/diarize",
            headers=ak_hdr,
            files={"file": ("meeting.wav", b"RIFFMEET", "audio/wav")},
        )
        assert r_diar.status_code == 200, r_diar.text
        assert captured_urls[-1] == ("POST", "http://10.185.4.241:8021/custom/diarize")

        # 语音合成 TTS -> 命中 cosyvoice-tts 全量 URL，零额外路径拼接
        r_tts = tc.post(
            "/api/open/v1/speech/tts",
            headers=ak_hdr,
            json={"input": "你好重庆电网", "voice": "zh-female"},
        )
        assert r_tts.status_code == 200, r_tts.text
        assert r_tts.content == b"FAKE_MP3_BYTES"
        assert captured_urls[-1] == ("POST", "http://10.185.4.242:8022/api/v2/tts")

        # 向量化 Embedding 与语义重排 Rerank 彻底拆开，各自命中全量 URL
        r_emb = tc.post(
            "/api/open/v1/embedding/v1/embeddings",
            headers=ak_hdr,
            json={"input": "电网调度"},
        )
        assert r_emb.status_code == 200, r_emb.text
        assert captured_urls[-1] == ("POST", "http://10.185.4.243:8023/api/embed")

        r_rr = tc.post(
            "/api/open/v1/rerank/v1/rerank",
            headers=ak_hdr,
            json={"query": "主变冷却", "documents": ["A", "B"]},
        )
        assert r_rr.status_code == 200, r_rr.text
        assert captured_urls[-1] == ("POST", "http://10.185.4.244:8024/api/rerank")

        # 旧路径 /embedding/v1/rerank 亦自动路由至独立 Rerank 服务
        r_rr_legacy = tc.post(
            "/api/open/v1/embedding/v1/rerank",
            headers=ak_hdr,
            json={"query": "主变冷却", "documents": ["A", "B"]},
        )
        assert r_rr_legacy.status_code == 200, r_rr_legacy.text
        assert captured_urls[-1] == ("POST", "http://10.185.4.244:8024/api/rerank")
    finally:
        engine.dispose()


def test_paddleocr_vl_and_qwen_image_model_node_reuse_e2e(monkeypatch):
    """验证 PaddleOCR-VL-0.9B（视觉 OCR）与 qwen-image（文生图/图生图）复用模型池节点直连全链路，含 TSAK-Authorization、extra_body 与图片提取。"""
    import base64

    from app.foundation import AuditLog, AutomationKeyStore, ConfigStore, RoleStore, ServiceStore
    from app.model_orchestrator import NO_BEARER_SENTINEL
    import app.open_gateway as og_mod

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    try:
        AuditLog(engine).ensure()
        RoleStore(engine).ensure()
        ServiceStore(engine).ensure()
        ak_store = AutomationKeyStore(engine)
        ak_store.ensure()
        ConfigStore(engine).ensure()

        registry = og_mod.OpenCapabilityRegistry(engine)
        registry.ensure()
        _, raw_key = ak_store.create_key("admin", "mm-tester", scopes=["vision", "image"])

        pool_nodes = {
            "paddleocr-vl": {
                "id": "paddleocr-vl",
                "name": "PaddleOCR-VL-0.9B",
                "upstream": "PaddleOCR-VL-0.9B",
                "protocol": "openai",
                "auth_mode": "custom_headers",
                "api_key": NO_BEARER_SENTINEL,
                "headers": {"TSAK-Authorization": "ocr-app-key-999"},
                "query_params": {},
                "endpoints": [{"url": "http://25.64.116.194:18064/llm/paddleocr", "weight": 1}],
                "default_body": {},
            },
            "qwen-image": {
                "id": "qwen-image",
                "name": "Qwen-Image",
                "upstream": "qwen-image",
                "protocol": "openai",
                "auth_mode": "custom_headers",
                "api_key": NO_BEARER_SENTINEL,
                "headers": {"TSAK-Authorization": "img-app-key-777"},
                "query_params": {},
                "endpoints": [{"url": "http://25.64.72.153:18064/llm/image", "weight": 1}],
                "default_body": {},
            },
            "qwen-image-edit": {
                "id": "qwen-image-edit",
                "name": "Qwen-Image-Edit",
                "upstream": "qwen-image-edit",
                "protocol": "openai",
                "auth_mode": "custom_headers",
                "api_key": NO_BEARER_SENTINEL,
                "headers": {"TSAK-Authorization": "edit-app-key-888"},
                "query_params": {},
                "endpoints": [{"url": "http://25.64.72.153:18064/llm/image-edit", "weight": 1}],
                "default_body": {},
            },
        }

        gw_app = FastAPI()
        og_mod.register_open_gateway_routes(
            gw_app,
            "",
            engine=engine,
            registry=registry,
            automation_keys=ak_store,
            services=ServiceStore(engine),
            audit=AuditLog(engine),
            identify=lambda _req: ("admin", "browser"),
            require_admin=lambda _req: ("admin", None),
            roles_of=lambda _u: ["platform-admin"],
            service_token="svc-tok",
            public_origin="https://dsh.intranet.test",
            llm_gateway_url_fn=lambda: "http://model-gateway:4000/v1",
            resolve_exact_model_node_fn=lambda nid: pool_nodes.get(nid),
            model_tiers_snapshot_fn=lambda: {"default_model": "dsh-fast", "tiers": [], "pool": list(pool_nodes.values()), "system_one_router": {"enabled": False}},
            automation_trigger_fn=lambda *_a, **_kw: JSONResponse({"ok": True}),
        )

        tc = TestClient(gw_app)
        # 故意先移除 vision 和 image 预置卡片，验证直接通过模型池节点复用依然照常工作
        assert tc.delete("/api/admin/open-services/vision").status_code == 200
        assert tc.delete("/api/admin/open-services/image").status_code == 200

        r_bind = tc.put(
            "/api/admin/open-capability-bindings",
            json={
                "bindings": {
                    "vision_ocr": {"target_type": "model_node", "model_node_id": "paddleocr-vl", "prompt": "提取发票全部文字"},
                    "image_gen": {
                        "target_type": "model_node",
                        "model_node_id": "qwen-image",
                        "default_body": {"width": 512, "height": 512, "num_inference_steps": 28, "guidance_scale": 4.0},
                    },
                }
            },
        )
        assert r_bind.status_code == 200, r_bind.text

        fake_png = b"\x89PNG\r\n\x1a\nFAKEPNGDATA123456"
        fake_png_b64 = base64.b64encode(fake_png).decode("ascii")
        recorded_calls: list[dict] = []

        class _MockMMClient:
            async def post(self, url, content=None, headers=None, timeout=None, **kw):
                body = json.loads(content.decode("utf-8"))
                recorded_calls.append({"method": "POST", "url": str(url), "headers": dict(headers or {}), "body": body})
                if "paddleocr" in str(url):
                    resp_obj = {"choices": [{"message": {"content": "发票号码：CQ-2026-001\n金额：100.00"}}]}
                else:
                    # 文生图返回 data URI，图生图返回 Markdown URL 测试服务端代拉
                    user_content = body["messages"][0]["content"]
                    if isinstance(user_content, list):
                        resp_obj = {"choices": [{"message": {"content": "![result](http://25.64.72.153:19000/generated/ragdoll.png)"}}]}
                    else:
                        resp_obj = {"choices": [{"message": {"content": f"data:image/png;base64,{fake_png_b64}"}}]}
                raw = json.dumps(resp_obj, ensure_ascii=False).encode("utf-8")
                return types.SimpleNamespace(
                    status_code=200,
                    content=raw,
                    text=raw.decode("utf-8"),
                    headers={"content-type": "application/json"},
                    json=lambda _o=resp_obj: _o,
                )

            async def get(self, url, timeout=None, follow_redirects=False, **kw):
                recorded_calls.append({"method": "GET", "url": str(url)})
                return types.SimpleNamespace(
                    status_code=200,
                    content=fake_png,
                    headers={"content-type": "image/png"},
                )

        monkeypatch.setattr(og_mod, "get_shared_async_client", lambda: _MockMMClient())
        ak_hdr = {"Authorization": f"Bearer {raw_key}"}

        # 1) PaddleOCR-VL-0.9B OCR
        r_ocr = tc.post(
            "/api/open/v1/vision/ocr",
            headers=ak_hdr,
            files={"file": ("invoice.png", fake_png, "image/png")},
        )
        assert r_ocr.status_code == 200, r_ocr.text
        ocr_out = r_ocr.json()
        assert ocr_out["ok"] is True
        assert "CQ-2026-001" in ocr_out["text"]
        assert ocr_out["provider"] == "model_node:paddleocr-vl"
        c_ocr = recorded_calls[-1]
        assert c_ocr["url"] == "http://25.64.116.194:18064/llm/paddleocr"
        assert c_ocr["headers"]["TSAK-Authorization"] == "ocr-app-key-999"
        assert not any(k.lower() == "authorization" for k in c_ocr["headers"])
        assert c_ocr["body"]["model"] == "PaddleOCR-VL-0.9B"
        assert c_ocr["body"]["stream"] is False
        assert c_ocr["body"]["messages"][0]["content"][1]["type"] == "image_url"

        # 2) qwen-image 文生图（data URI 返回 -> 标准 data[0].b64_json）
        r_t2i = tc.post(
            "/api/open/v1/image/v1/images/generations",
            headers=ak_hdr,
            json={"prompt": "一只可爱的柯基在草地上奔跑，写实照片，自然光"},
        )
        assert r_t2i.status_code == 200, r_t2i.text
        t2i_out = r_t2i.json()
        assert t2i_out["ok"] is True
        assert t2i_out["data"][0]["b64_json"] == fake_png_b64
        c_t2i = recorded_calls[-1]
        assert c_t2i["url"] == "http://25.64.72.153:18064/llm/image"
        assert c_t2i["headers"]["TSAK-Authorization"] == "img-app-key-777"
        assert not any(k.lower() == "authorization" for k in c_t2i["headers"])
        assert c_t2i["body"]["model"] == "qwen-image"
        assert c_t2i["body"]["messages"] == [{"role": "user", "content": "一只可爱的柯基在草地上奔跑，写实照片，自然光"}]
        assert c_t2i["body"]["extra_body"] == {
            "width": 512,
            "height": 512,
            "num_inference_steps": 28,
            "guidance_scale": 4.0,
        }

        # 3) qwen-image 图生图（传入原图 + 1024x1024 -> 返回 Markdown URL -> 服务端自动代拉转 b64_json）
        r_i2i = tc.post(
            "/api/open/v1/image/v1/images/edits",
            headers=ak_hdr,
            json={
                "prompt": "把图里的猫换成白色布偶猫，保持背景不变",
                "image_base64": fake_png_b64,
                "image_mime": "image/jpeg",
                "width": 1024,
                "height": 1024,
            },
        )
        assert r_i2i.status_code == 200, r_i2i.text
        i2i_out = r_i2i.json()
        assert i2i_out["ok"] is True
        assert i2i_out["mode"] == "image_to_image"
        assert i2i_out["data"][0]["b64_json"] == fake_png_b64
        c_i2i_post = recorded_calls[-2]
        c_i2i_get = recorded_calls[-1]
        assert c_i2i_post["url"] == "http://25.64.72.153:18064/llm/image"
        assert isinstance(c_i2i_post["body"]["messages"][0]["content"], list)
        assert c_i2i_post["body"]["messages"][0]["content"][0]["type"] == "image_url"
        assert c_i2i_post["body"]["messages"][0]["content"][0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        assert c_i2i_post["body"]["messages"][0]["content"][1] == {"type": "text", "text": "把图里的猫换成白色布偶猫，保持背景不变"}
        assert c_i2i_post["body"]["extra_body"]["width"] == 1024
        assert c_i2i_post["body"]["extra_body"]["height"] == 1024
        assert c_i2i_get == {"method": "GET", "url": "http://25.64.72.153:19000/generated/ragdoll.png"}

        # 4) 独立拆分 image_edit 到专用改图节点 qwen-image-edit，文生图仍走 qwen-image 互不干扰
        r_bind_edit = tc.put(
            "/api/admin/open-capability-bindings",
            json={"bindings": {"image_edit": {"target_type": "model_node", "model_node_id": "qwen-image-edit"}}},
        )
        assert r_bind_edit.status_code == 200, r_bind_edit.text
        r_i2i_sep = tc.post(
            "/api/open/v1/image/v1/images/edits",
            headers=ak_hdr,
            json={"prompt": "调亮背景", "image_base64": fake_png_b64},
        )
        assert r_i2i_sep.status_code == 200, r_i2i_sep.text
        assert recorded_calls[-2]["url"] == "http://25.64.72.153:18064/llm/image-edit"
        assert recorded_calls[-2]["headers"]["TSAK-Authorization"] == "edit-app-key-888"
    finally:
        engine.dispose()
