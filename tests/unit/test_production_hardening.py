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
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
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
