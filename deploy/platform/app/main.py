"""平台后端：场景服务的宿主与治理方（场景仓库经服务接入

身份只认 JupyterHub 证明过的两种来源：
- browser：浏览器完成 hub OAuth 后拿到的平台会话 cookie；
- instance：实例容器里拿 JUPYTERHUB_API_TOKEN 直接调用，平台用
  该令牌回查 hub /api/user 得到令牌属主——伪造不了别人的名字。
"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import asyncio
import datetime
import gzip
import hashlib
import hmac
import io
import ipaddress
import json
import logging
import os
import re
import secrets
import shutil
import ssl
import subprocess
import threading
import time
import urllib.parse
import urllib.request

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import (
    JSONResponse, RedirectResponse, Response)
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import create_engine, inspect as sa_inspect, text
from starlette.datastructures import Headers, MutableHeaders

from app.catalog import CatalogStore, register_catalog_routes
from app.deployment_snapshot import (
    build_runtime_snapshot,
    render_snapshot_markdown,
)
from app.foundation import (
    AuditLog,
    AutomationKeyStore,
    ConfigStore,
    KeepAliveStore,
    PlatformAccessStore,
    RoleStore,
    ServiceStore,
    UserStatusStore,
    directory_snapshot,
    get_platform_version,
    get_product_name,
    get_user_brief,
    is_managed_app_url,
    now_iso,
    parse_fast_mode_ptc_default,
    scrub_secrets,
)
from app.foundation_http import (
    build_public_config_payload,
    register_foundation,
    stop_and_kick_hub_user,
)
from app.help_kb import register_help_routes
from app.mirrors import register_mirrors_routes
from app.collab import CollabStore, LibraryShareStore, register_collab_routes
from app.schedule_wake import ScheduleWakeStore, compute_schedule_plan
from app.library import (
    LIBRARY_MCP_TOOLS,
    LibraryStore,
    handle_library_mcp_call,
    register_library_routes,
)
from app.model_orchestrator import (
    AUTH_MODES,
    LLM_PROTOCOLS,
    MODEL_TIER_DEFS_KEY,
    MODEL_TIER_SEED_TOMBSTONES_KEY,
    NO_BEARER_SENTINEL,
    REASONING_EFFORTS,
    ROUTING_STRATEGIES,
    THINKING_PROTOCOLS,
    advance_fallback_cascade_step,
    append_query_params,
    apply_tier_request_overrides,
    build_direct_llm_headers,
    build_public_chat_model_tiers,
    compute_resource_references,
    detect_gateway_wrapped_auth_error,
    detect_thinking_output,
    evaluate_system_one_route,
    extract_sent_thinking_params,
    format_litellm_model,
    get_node_fingerprint_drift,
    is_qwen_model_node,
    load_dynamic_tier_defs,
    load_gateway_resilience,
    load_system_one_router_config,
    normalize_auth_mode,
    normalize_model_api_base,
    normalize_protocol,
    normalize_protocol_profile,
    normalize_reasoning_effort,
    normalize_thinking_budget,
    normalize_thinking_protocol,
    parse_env_extra_headers,
    probe_llm_protocol_profile,
    resolve_exact_llm_target_url,
    save_gateway_resilience,
    save_system_one_router_config,
    should_use_direct_llm_router,
    strip_litellm_protocol_prefix,
    tier_has_exact_custom_llm_endpoint,
    validate_and_prepare_tier_defs,
)
from app.open_api_bridge import CapabilityBindingStore
from app.open_gateway import (
    _EXACT_LLM_ROUTER,
    OpenCapabilityRegistry,
    _evaluate_decision_pool,
    close_shared_async_clients,
    collect_exact_node_secrets,
    dispatch_exact_tier_sync,
    dispatch_mcp_jsonrpc,
    register_open_gateway_routes,
)
from app.service_center import register_service_center_routes
from app.security import (
    BrowserFrameStore,
    EgressWhitelistStore,
    register_security_routes,
    verify_same_origin_write,
)



logger = logging.getLogger("dsh.platform.main")
HUB_API = os.environ["JUPYTERHUB_API_URL"].rstrip("/")
# /api-ext 挂在 hub 根路径下（认证器注册的页面级路由），不在 /hub/api 下
HUB_BASE = HUB_API.removesuffix("/api")
PUBLIC_ORIGIN = os.environ["DSH_PUBLIC_ORIGIN"].rstrip("/")
SERVICE_TOKEN = os.environ["DSH_PLATFORM_API_TOKEN"]
DATABASE_URL = os.environ["DATABASE_URL"]

SERVICE_PATH = "/services/platform"
CLIENT_ID = "service-platform"
SESSION_COOKIE = "dsh-platform-session"
OAUTH_STATE_COOKIE = "dsh-platform-oauth"

signer = URLSafeTimedSerializer(
    os.environ["DSH_PLATFORM_SECRET"], salt="dsh-platform"
)
def _build_db_engine(
    db_url: str | None = None,
    *,
    dialect_compat: str | None = None,
    pool_size: int | None = None,
    max_overflow: int | None = None,
):
    """创建平台数据库引擎：支持可配连接池（默认 20/30，recycle=1800s）与 GaussDB 会话参数兼容。"""
    target_url = str(db_url if db_url is not None else DATABASE_URL).strip()
    compat_mode = str(
        dialect_compat
        if dialect_compat is not None
        else os.environ.get("DSH_DB_DIALECT_COMPAT", "")
    ).strip().lower()
    is_pg = target_url.startswith("postgresql")
    is_sqlite = target_url.startswith("sqlite")
    is_gaussdb = compat_mode == "gaussdb" or "gaussdb" in target_url.lower()

    try:
        resolved_pool_size = max(1, int(pool_size if pool_size is not None else os.environ.get("DSH_DB_POOL_SIZE", "20") or 20))
    except (TypeError, ValueError):
        resolved_pool_size = 20
    try:
        resolved_max_overflow = max(0, int(max_overflow if max_overflow is not None else os.environ.get("DSH_DB_MAX_OVERFLOW", "30") or 30))
    except (TypeError, ValueError):
        resolved_max_overflow = 30

    connect_args: dict = {}
    if is_pg and not is_gaussdb:
        connect_args["options"] = (
            "-c lock_timeout=10s"
            " -c idle_in_transaction_session_timeout=30s"
        )

    engine_kwargs: dict = {
        "pool_pre_ping": True,
        "pool_recycle": 1800,
        "connect_args": connect_args,
    }
    if not is_sqlite:
        engine_kwargs["pool_size"] = resolved_pool_size
        engine_kwargs["max_overflow"] = resolved_max_overflow

    eng = create_engine(target_url, **engine_kwargs)
    if is_pg and not is_gaussdb:
        # 若实际连接的 GaussDB 未显式设 DSH_DB_DIALECT_COMPAT=gaussdb 且拒绝 idle_in_transaction_session_timeout，自动回退重试
        from sqlalchemy import event as _sa_event

        @_sa_event.listens_for(eng, "do_connect")
        def _pg_gaussdb_connect_fallback(dialect, conn_rec, cargs, cparams):
            try:
                return dialect.connect(*cargs, **cparams)
            except Exception as exc:
                if "idle_in_transaction_session_timeout" in str(exc) and "options" in cparams:
                    retry_params = {k: v for k, v in cparams.items() if k != "options"}
                    cparams.pop("options", None)
                    return dialect.connect(*cargs, **retry_params)
                raise

    return eng


engine = _build_db_engine()


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    _seed_internal_roles()
    stop_event = asyncio.Event()
    daemon_task = asyncio.create_task(_keep_alive_daemon(stop_event))
    gw_health_task = None
    if hasattr(open_capability_registry, "health_probe_daemon"):
        gw_health_task = asyncio.create_task(open_capability_registry.health_probe_daemon(stop_event))
    library_store.night_scheduler.start()
    try:
        yield
    finally:
        library_store.night_scheduler.stop()
        stop_event.set()
        daemon_task.cancel()
        if gw_health_task is not None:
            gw_health_task.cancel()
        for t in (daemon_task, gw_health_task):
            if t is not None:
                try:
                    await t
                except asyncio.CancelledError:
                    pass
        await close_shared_async_clients()
        _shutdown_activity_executor()


app = FastAPI(title="dsh-web platform", lifespan=_lifespan)


class _SafeGZipMiddleware:
    """SSE 安全的 GZip 压缩中间件：对 >= minimum_size 的非流式 JSON/文本/静态响应压缩，
    严格跳过 text/event-stream、/events、/stream、/chat/completions、/mcp 与流式分片响应，防止 SSE 缓冲。"""

    _SKIP_PATH_TOKENS = ("/events", "/stream", "/chat/completions")
    _SKIP_CONTENT_TYPES = (
        "text/event-stream",
        "application/grpc",
        "application/gzip",
        "application/x-gzip",
        "application/zip",
        "application/pdf",
        "application/octet-stream",
        "font/woff",
        "font/woff2",
    )
    _SKIP_TYPE_PREFIXES = ("image/", "audio/", "video/")

    def __init__(self, app_asgi, minimum_size: int = 1024, compresslevel: int = 6):
        self.app = app_asgi
        self.minimum_size = max(256, int(minimum_size))
        self.compresslevel = max(1, min(9, int(compresslevel)))

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        req_headers = Headers(scope=scope)
        accept_enc = req_headers.get("accept-encoding", "").lower()
        if "gzip" not in accept_enc:
            await self.app(scope, receive, send)
            return

        path = (scope.get("path") or "").lower()
        accept = req_headers.get("accept", "").lower()
        if (
            "text/event-stream" in accept
            or any(tok in path for tok in self._SKIP_PATH_TOKENS)
            or path.endswith("/mcp")
        ):
            await self.app(scope, receive, send)
            return

        initial_message = None
        passthrough = False
        started = False

        async def _send_wrapper(message):
            nonlocal initial_message, passthrough, started
            msg_type = message.get("type")
            if msg_type == "http.response.start":
                resp_headers = Headers(raw=message.get("headers") or [])
                ctype = resp_headers.get("content-type", "").partition(";")[0].strip().lower()
                status_code = int(message.get("status") or 200)
                if (
                    status_code in (204, 206, 304)
                    or "content-encoding" in resp_headers
                    or ctype in self._SKIP_CONTENT_TYPES
                    or ctype.startswith(self._SKIP_TYPE_PREFIXES)
                ):
                    passthrough = True
                    await send(message)
                    return
                initial_message = message
                return

            if passthrough or initial_message is None:
                await send(message)
                return

            if msg_type == "http.response.body" and not started:
                started = True
                body = message.get("body", b"") or b""
                more_body = bool(message.get("more_body", False))
                if more_body or len(body) < self.minimum_size:
                    passthrough = True
                    await send(initial_message)
                    await send(message)
                    return
                compressed = gzip.compress(body, compresslevel=self.compresslevel)
                headers = MutableHeaders(scope=initial_message)
                headers.add_vary_header("Accept-Encoding")
                if len(compressed) < len(body):
                    headers["Content-Encoding"] = "gzip"
                    headers["Content-Length"] = str(len(compressed))
                    message = {**message, "body": compressed}
                await send(initial_message)
                await send(message)
                return

            if msg_type != "http.response.body" and not started:
                passthrough = True
                await send(initial_message)
            await send(message)

        await self.app(scope, receive, _send_wrapper)


@app.middleware("http")
async def _security_headers_and_csrf_guard(request: Request, call_next):
    if (
        request.method.upper() in ("POST", "PUT", "PATCH", "DELETE")
        and not (request.headers.get("authorization") or "").strip()
        and not (request.headers.get("x-isc-token") or "").strip()
        and not (request.headers.get("x-api-key") or "").strip()
        and bool(request.cookies.get(SESSION_COOKIE))
    ):
        csrf_err = verify_same_origin_write(request, PUBLIC_ORIGIN)
        if csrf_err:
            denied = JSONResponse({"error": csrf_err}, status_code=403)
            denied.headers["X-Content-Type-Options"] = "nosniff"
            denied.headers["X-Frame-Options"] = "SAMEORIGIN"
            return denied
    auth_hdr = (request.headers.get("authorization") or "").strip()
    if auth_hdr.lower().startswith("token "):
        req_path = request.url.path or ""
        if SERVICE_PATH and req_path.startswith(SERVICE_PATH):
            req_path = req_path[len(SERVICE_PATH) :] or "/"
        skip_hub_pre = (
            req_path.startswith("/api/idp/")
            or req_path.startswith("/api/internal/")
            or req_path in ("/healthz", "/metrics", "/login", "/logout", "/oauth_callback")
        )
        tok_parts = auth_hdr.split(None, 1)
        raw_tok = tok_parts[1].strip() if len(tok_parts) == 2 else ""
        if (
            not skip_hub_pre
            and raw_tok
            and not (SERVICE_TOKEN and hmac.compare_digest(raw_tok, SERVICE_TOKEN))
        ):
            tok_sha = hashlib.sha256(raw_tok.encode("utf-8")).hexdigest()
            now_mono = time.monotonic()
            cached = None
            if _user_for_token is _DEFAULT_USER_FOR_TOKEN:
                with _USER_CACHE_LOCK:
                    cached = _TOKEN_USER_CACHE.get(tok_sha)
            if cached is not None and cached[1] > now_mono:
                resolved_user = cached[0]
            else:
                # 严禁在 asyncio 事件循环线程同步调用 Hub GET /hub/api/user：
                # Hub 在 refresh_user 时会回查本进程 /api/idp/user_groups/{user}，
                # 同步阻塞事件循环会导致 8s 自死锁并锁死 /healthz 与登录准入。
                resolved_user = await asyncio.to_thread(_user_for_token, raw_tok)
            request.state._dsh_resolved_token = (tok_sha, resolved_user)
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    return resp


try:
    _GZIP_MIN_SIZE = max(256, int(os.environ.get("DSH_GZIP_MIN_SIZE", "1024") or 1024))
except ValueError:
    _GZIP_MIN_SIZE = 1024
app.add_middleware(_SafeGZipMiddleware, minimum_size=_GZIP_MIN_SIZE)

audit_store = AuditLog(engine)
service_store = ServiceStore(engine)
user_status_store = UserStatusStore(engine)
access_store = PlatformAccessStore(engine, is_admin_fn=lambda u: _is_admin(u))
keep_alive_store = KeepAliveStore(engine)
schedule_wake_store = ScheduleWakeStore(engine)
automation_key_store = AutomationKeyStore(engine)
open_capability_registry = OpenCapabilityRegistry(engine)
catalog_store = CatalogStore(engine)


def _resolve_doc_service_for_library() -> tuple[list[str], str]:
    try:
        defn = open_capability_registry.get_definition("doc")
    except Exception:
        defn = None
    urls = list((defn or {}).get("urls") or [])
    tok = str(
        (defn or {}).get("auth_token")
        or os.environ.get("DSH_DOC_API_TOKEN")
        or SERVICE_TOKEN
        or ""
    ).strip()
    return urls, tok


library_store = LibraryStore(engine, doc_service_resolver=_resolve_doc_service_for_library)
collab_store = CollabStore(engine)
share_store = LibraryShareStore(engine, collab_store)
library_store.set_shared_spaces_resolver(share_store.get_accessible_shared_spaces)


def _sync_llm_summarize_for_library(prompt: str, tier_id: str) -> str:
    """资料库 L1/L0 摘要大模型同步调用器：优先精确直连配置模型池，否则回落内置 LiteLLM 网关。"""
    payload = {
        "model": str(tier_id or _default_chat_model_id() or "dsh-fast"),
        "messages": [
            {"role": "system", "content": "你是严谨的企业资料库索引助手，严格按照要求输出 JSON，不编造文档未提及的事实。"},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
        "max_tokens": 900,
    }
    r_cfg = dict(load_gateway_resilience(engine))
    timeout_sec = max(float(r_cfg.get("timeout_sec") or 60), 60.0)
    max_attempts = 1 + max(0, min(2, int(r_cfg.get("num_retries") or 1)))
    try:
        nodes = _resolve_exact_tier_nodes(payload["model"])
        if tier_has_exact_custom_llm_endpoint(nodes):
            t_def = next((t for t in _tier_defs() if t.get("id") == payload["model"]), None)
            r_cfg["timeout_sec"] = timeout_sec
            res = asyncio.run(
                dispatch_exact_tier_sync(
                    tier_id=payload["model"],
                    base_req=payload,
                    tier_def=t_def,
                    bound_nodes=nodes,
                    resilience_cfg=r_cfg,
                    has_fallback_tier=False,
                    router=_EXACT_LLM_ROUTER,
                )
            )
            resp = res.get("response")
            if resp is None or resp.status_code >= 400:
                raise RuntimeError(f"模型节点调用失败：{res.get('error') or getattr(resp, 'status_code', 'unknown')}")
            data = resp.json()
            return str((((data.get("choices") or [{}])[0]).get("message") or {}).get("content") or "")
    except RuntimeError:
        raise
    except Exception:
        pass
    gw_base = (
        os.environ.get("DSH_LLM_GATEWAY_URL")
        or f"{os.environ.get('DSH_MODEL_GATEWAY_URL', 'http://model-gateway:4000').rstrip('/').removesuffix('/v1')}/v1"
    ).rstrip("/")
    hdrs = {"Content-Type": "application/json"}
    if _LITELLM_KEY:
        hdrs["Authorization"] = f"Bearer {_LITELLM_KEY}"
    last_exc: Exception | None = None
    for attempt in range(max_attempts):
        try:
            with httpx.Client(timeout=timeout_sec, trust_env=False) as cli:
                r = cli.post(f"{gw_base}/chat/completions", json=payload, headers=hdrs)
                if r.status_code in (429, 502, 503, 504) and attempt + 1 < max_attempts:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                r.raise_for_status()
                data = r.json()
            return str((((data.get("choices") or [{}])[0]).get("message") or {}).get("content") or "")
        except httpx.TimeoutException as exc:
            last_exc = exc
            if attempt + 1 < max_attempts:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise
    assert last_exc is not None
    raise last_exc


library_store.night_scheduler.set_llm_call_fn(_sync_llm_summarize_for_library)
egress_store = EgressWhitelistStore(engine)
frame_store = BrowserFrameStore(engine)

try:
    _PROCESS_CACHE_MAX_ENTRIES = max(64, int(os.environ.get("DSH_PROCESS_CACHE_MAX_ENTRIES", "4096") or 4096))
except ValueError:
    _PROCESS_CACHE_MAX_ENTRIES = 4096


def _prune_bounded_cache(
    cache: dict,
    *,
    now_mono: float,
    max_entries: int | None = None,
    ttl_sec: float | None = None,
) -> None:
    """限制进程内字典缓存最大容量：先清理已过期项，若仍达上限则按插入顺序淘汰最旧项。"""
    limit = _PROCESS_CACHE_MAX_ENTRIES if max_entries is None else max(1, int(max_entries))
    if len(cache) < limit:
        return
    if ttl_sec is not None:
        expired = [k for k, v in cache.items() if (now_mono - v) >= ttl_sec]
    else:
        expired = [k for k, v in cache.items() if isinstance(v, tuple) and len(v) >= 2 and v[1] <= now_mono]
    for k in expired:
        cache.pop(k, None)
    overflow = len(cache) - limit + 1
    if overflow > 0:
        for k in list(cache.keys())[:overflow]:
            cache.pop(k, None)


HUB_ACTIVITY_THROTTLE_SEC = 120.0
_LAST_HUB_ACTIVITY_TOUCH: dict[str, float] = {}
_ACTIVITY_TOUCH_LOCK = threading.Lock()
_ACTIVITY_EXECUTOR: ThreadPoolExecutor | None = ThreadPoolExecutor(max_workers=4, thread_name_prefix="hub-activity")


def _get_activity_executor() -> ThreadPoolExecutor:
    global _ACTIVITY_EXECUTOR
    with _ACTIVITY_TOUCH_LOCK:
        if _ACTIVITY_EXECUTOR is None or getattr(_ACTIVITY_EXECUTOR, "_shutdown", False):
            _ACTIVITY_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="hub-activity")
        return _ACTIVITY_EXECUTOR


def _shutdown_activity_executor() -> None:
    global _ACTIVITY_EXECUTOR
    with _ACTIVITY_TOUCH_LOCK:
        ex = _ACTIVITY_EXECUTOR
        _ACTIVITY_EXECUTOR = None
    if ex is not None:
        try:
            ex.shutdown(wait=False, cancel_futures=True)
        except TypeError:
            ex.shutdown(wait=False)
        except Exception:
            pass


def _post_hub_user_activity(username: str) -> bool:
    """向 Hub 上报用户最近活跃时间戳（绕过环境代理，不抢占测试侧 httpx 全局补丁）。"""
    uname = str(username or "").strip()
    if not uname or not HUB_API or not SERVICE_TOKEN:
        return False
    ts = now_iso()
    payload = json.dumps(
        {"last_activity": ts, "servers": {"": {"last_activity": ts}}},
        ensure_ascii=False,
    ).encode("utf-8")
    q_user = urllib.parse.quote(uname, safe="")
    req = urllib.request.Request(
        f"{HUB_API}/users/{q_user}/activity",
        data=payload,
        headers={
            "Authorization": f"token {SERVICE_TOKEN}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=5.0) as resp:
            return 200 <= int(getattr(resp, "status", 200)) < 300
    except Exception:
        return False


def _maybe_touch_hub_activity(username: str) -> bool:
    """浏览器访问平台或业务应用网关时，按每用户 120s 节流异步向 Hub 续期活跃状态。"""
    uname = str(username or "").strip()
    if not uname:
        return False
    now_mono = time.monotonic()
    with _ACTIVITY_TOUCH_LOCK:
        last = _LAST_HUB_ACTIVITY_TOUCH.get(uname)
        if last is not None and (now_mono - last) < HUB_ACTIVITY_THROTTLE_SEC:
            return False
        if uname not in _LAST_HUB_ACTIVITY_TOUCH:
            _prune_bounded_cache(
                _LAST_HUB_ACTIVITY_TOUCH,
                now_mono=now_mono,
                ttl_sec=HUB_ACTIVITY_THROTTLE_SEC,
            )
        _LAST_HUB_ACTIVITY_TOUCH[uname] = now_mono
    try:
        _get_activity_executor().submit(_post_hub_user_activity, uname)
    except RuntimeError:
        pass
    return True


TOKEN_USER_CACHE_TTL_SEC = 30.0
USER_BRIEF_CACHE_TTL_SEC = 15.0
USERS_DIR_CACHE_TTL_SEC = 15.0
SEEN_USER_WRITE_THROTTLE_SEC = 60.0

_USER_CACHE_LOCK = threading.Lock()
_TOKEN_USER_CACHE: dict[str, tuple[str, float]] = {}
_USER_BRIEF_CACHE: dict[str, tuple[dict | None, float]] = {}
_USERS_DIR_CACHE: tuple[str, dict | None, float] | None = None
_SEEN_USER_LAST_WRITE: dict[tuple[str, str], float] = {}


def evict_user_caches(username: str | None = None) -> None:
    """0ms 同步驱逐进程内令牌、用户档案与认证/准入短缓存（账号启停、准入调整、角色变更、Excel 导入时立即调用）。"""
    global _USERS_DIR_CACHE
    target = str(username or "").strip() if username is not None else None
    with _USER_CACHE_LOCK:
        _USERS_DIR_CACHE = None
        if not target:
            _TOKEN_USER_CACHE.clear()
            _USER_BRIEF_CACHE.clear()
            _SEEN_USER_LAST_WRITE.clear()
        else:
            _USER_BRIEF_CACHE.pop(target, None)
            stale_tokens = [k for k, (u, _) in _TOKEN_USER_CACHE.items() if u == target]
            for k in stale_tokens:
                _TOKEN_USER_CACHE.pop(k, None)
            stale_seen = [k for k in _SEEN_USER_LAST_WRITE if k[0] == target]
            for k in stale_seen:
                _SEEN_USER_LAST_WRITE.pop(k, None)
    UserStatusStore.invalidate_cache(engine)
    RoleStore.invalidate_cache(engine)
    PlatformAccessStore.invalidate_cache(engine, target if target else None)


def _cached_user_brief(username: str) -> dict | None:
    uname = str(username or "").strip()
    if not uname:
        return None
    now_mono = time.monotonic()
    with _USER_CACHE_LOCK:
        cached = _USER_BRIEF_CACHE.get(uname)
        if cached is not None and cached[1] > now_mono:
            return dict(cached[0]) if cached[0] is not None else None
    brief = get_user_brief(engine, uname)
    with _USER_CACHE_LOCK:
        if uname not in _USER_BRIEF_CACHE:
            _prune_bounded_cache(_USER_BRIEF_CACHE, now_mono=now_mono)
        _USER_BRIEF_CACHE[uname] = (dict(brief) if brief is not None else None, now_mono + USER_BRIEF_CACHE_TTL_SEC)
    return brief


def _seen_user(username: str, source: str) -> None:
    """记下访问过的用户（每用户每来源 60s 节流写库；首次访问立即落库）。"""
    uname = str(username or "").strip()
    src = str(source or "").strip()
    if not uname:
        return
    now_mono = time.monotonic()
    key = (uname, src)
    with _USER_CACHE_LOCK:
        last_ts = _SEEN_USER_LAST_WRITE.get(key)
        if last_ts is not None and (now_mono - last_ts) < SEEN_USER_WRITE_THROTTLE_SEC:
            return
        for other_k in [k for k in _SEEN_USER_LAST_WRITE if k[0] == uname and k[1] != src]:
            _SEEN_USER_LAST_WRITE.pop(other_k, None)
        if key not in _SEEN_USER_LAST_WRITE:
            _prune_bounded_cache(
                _SEEN_USER_LAST_WRITE,
                now_mono=now_mono,
                ttl_sec=SEEN_USER_WRITE_THROTTLE_SEC,
            )
        _SEEN_USER_LAST_WRITE[key] = now_mono
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO seen_users (username, source) VALUES (:u, :s)"
                    " ON CONFLICT (username) DO UPDATE SET"
                    " source = :s, last_seen = CURRENT_TIMESTAMP"
                ),
                {"u": uname, "s": src},
            )
    except Exception:
        with _USER_CACHE_LOCK:
            _SEEN_USER_LAST_WRITE.pop(key, None)
        raise


def _user_for_token(token: str) -> str | None:
    """用调用方的令牌问 hub 它是谁的（带 SHA-256 30s 短 TTL 内存缓存）；无效返回 None。"""
    clean_tok = str(token or "").strip()
    if not clean_tok:
        return None
    tok_sha = hashlib.sha256(clean_tok.encode("utf-8")).hexdigest()
    now_mono = time.monotonic()
    with _USER_CACHE_LOCK:
        cached = _TOKEN_USER_CACHE.get(tok_sha)
        if cached is not None and cached[1] > now_mono:
            return cached[0]
    try:
        r = httpx.get(
            f"{HUB_API}/user",
            headers={"Authorization": f"token {clean_tok}"},
            timeout=10,
        )
    except httpx.HTTPError:
        return None
    if r.status_code != 200:
        with _USER_CACHE_LOCK:
            _TOKEN_USER_CACHE.pop(tok_sha, None)
        return None
    payload = r.json()
    if isinstance(payload, dict) and payload.get("kind") == "service":
        return None
    resolved = payload.get("name") if isinstance(payload, dict) else None
    if resolved:
        with _USER_CACHE_LOCK:
            if tok_sha not in _TOKEN_USER_CACHE:
                _prune_bounded_cache(_TOKEN_USER_CACHE, now_mono=now_mono)
            _TOKEN_USER_CACHE[tok_sha] = (str(resolved), now_mono + TOKEN_USER_CACHE_TTL_SEC)
    return resolved


_DEFAULT_USER_FOR_TOKEN = _user_for_token


def _resolve_request_token_user(request: Request | None, token: str) -> str | None:
    """优先复用中间件已在线程池预解析的实例令牌属主（含无效令牌负结果），彻底杜绝事件循环重复回查 Hub。"""
    clean_tok = str(token or "").strip()
    if not clean_tok:
        return None
    if request is not None:
        pre = getattr(request.state, "_dsh_resolved_token", None)
        if isinstance(pre, tuple) and len(pre) == 2:
            tok_sha = hashlib.sha256(clean_tok.encode("utf-8")).hexdigest()
            if pre[0] == tok_sha:
                return pre[1]
    return _user_for_token(clean_tok)


def _browser_user(request: Request) -> str | None:
    raw = request.cookies.get(SESSION_COOKIE)
    if not raw:
        return None
    try:
        return signer.loads(raw, max_age=86400).get("u")
    except BadSignature:
        return None


def _user_profile(username: str) -> dict:
    """按主键单行点查 + 15s 短缓存读取本人资料（彻底告别全表 directory_snapshot）。"""
    brief = _cached_user_brief(username)
    if brief is not None:
        return {
            "display_name": brief.get("real_name") or "",
            "employ_no": brief.get("employ_no") or "",
            "company_name": brief.get("company_name") or "",
            "dept": brief.get("dept_path") or brief.get("dept") or "",
            "position": brief.get("position_name") or "",
            "duty": brief.get("duty") or "",
        }
    return {
        "display_name": "",
        "employ_no": "",
        "company_name": "",
        "dept": "",
        "position": "",
        "duty": "",
    }


def _display_name(username: str) -> str:
    return _user_profile(username).get("display_name") or ""


def _is_instance_account_disabled(username: str) -> bool:
    if not username:
        return True
    if user_status_store.is_disabled(username):
        return True
    brief = _cached_user_brief(username)
    if brief is not None:
        return not bool(brief.get("enabled", True))
    return False


def _whoami_public_extras() -> dict:
    pub = build_public_config_payload(engine)
    return {
        "product_name": pub["product_name"],
        "announcement": pub["announcement"],
        "library_quota_mb": pub["library_quota_mb"],
        "fast_mode_ptc_default": pub["fast_mode_ptc_default"],
        "auto_thinking_upgrade": pub["auto_thinking_upgrade"],
        "tls_ca_available": pub["tls_ca_available"],
        "root_ca_url": pub["root_ca_url"],
    }


def whoami(request: Request):
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("token "):
        # 实例侧：令牌属主就是用户名，头部/参数里报谁都不算数
        name = _resolve_request_token_user(request, auth.split(None, 1)[1])
        if not name:
            return JSONResponse({"error": "invalid token"}, status_code=401)
        if _is_instance_account_disabled(name):
            return JSONResponse({"error": "account disabled"}, status_code=401)
        if not access_store.is_platform_access_allowed(name):
            prod = get_product_name(engine)
            return JSONResponse(
                {
                    "error": f"当前账号暂未开通「{prod}」平台使用权限，请联系管理员在运营管理台开通授权",
                    "code": "not_authorized",
                },
                status_code=403,
            )
        _seen_user(name, "instance")
        prof = _user_profile(name)
        return {"username": name, "source": "instance", **prof, **_whoami_public_extras()}
    name = _browser_user(request)
    if name:
        _check_enabled(name)
        _check_platform_access(name)
        _seen_user(name, "browser")
        _maybe_touch_hub_activity(name)
        prof = _user_profile(name)
        return {
            "username": name,
            "source": "browser",
            **prof,
            "is_admin": _is_admin(name),
            **_whoami_public_extras(),
        }
    return JSONResponse(
        {
            "error": "login required",
            "login_url": f"{SERVICE_PATH}/oauth_login",
        },
        status_code=401,
    )


def _sanitize_next_url(raw_next: str | None) -> str:
    val = str(raw_next or "/").strip()
    if not val or "\\" in val or "\r" in val or "\n" in val:
        return "/"
    if not val.startswith("/") or val.startswith("//"):
        return "/"
    parsed = urllib.parse.urlsplit(val)
    if parsed.scheme or parsed.netloc or "\\" in urllib.parse.unquote(parsed.path or ""):
        return "/"
    return val


def _iframe_session_bridge_html(next_url: str) -> str:
    """嵌入窗口不能跟着跳到 Hub：Hub 的 frame-ancestors 'none' 会把 iframe 刷成空白。"""
    payload = json.dumps(next_url)
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>正在准备登录状态</title>
<style>
body {{ margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
  font:14px/1.6 "PingFang SC","Microsoft YaHei",sans-serif; color:#3D4746; background:#fff; }}
</style></head>
<body><p data-testid="iframe-session-bridge">正在准备登录状态，请稍候…</p>
<script>
const nextUrl = {payload};
const retryKey = "dsh-frame-session-retry";
function go() {{ location.replace(nextUrl); }}
window.addEventListener("message", (ev) => {{
  if (ev.origin !== location.origin) return;
  const data = ev.data || {{}};
  if (data.type === "dsh-warm-session-done" && data.ok) go();
}});
if (window.parent && window.parent !== window) {{
  if (sessionStorage.getItem(retryKey) === nextUrl) {{
    document.body.textContent = "登录状态未能在嵌入窗口中完成。请使用「新窗口全屏打开」。";
  }} else {{
    sessionStorage.setItem(retryKey, nextUrl);
    window.parent.postMessage({{ type: "dsh-warm-session" }}, location.origin);
  }}
}} else {{
  location.replace("/services/platform/oauth_login?next=" + encodeURIComponent(nextUrl));
}}
</script></body></html>"""


def _resolve_oauth_origin(request: Request) -> str:
    """解析浏览器登录请求所属的可信站点源（支持 DSH_TRUSTED_HOSTS 双域名/IP+域名场景；未命中白名单一律回落 PUBLIC_ORIGIN 防 Host 注入）。"""
    pub = PUBLIC_ORIGIN.rstrip("/")
    pub_p = urllib.parse.urlsplit(pub)
    trusted_netlocs: set[str] = set()
    trusted_hosts: set[str] = set()
    if pub_p.netloc:
        trusted_netlocs.add(pub_p.netloc.lower())
    if pub_p.hostname:
        trusted_hosts.add(pub_p.hostname.lower())
    raw_trusted = os.environ.get("DSH_TRUSTED_HOSTS", "")
    for tok in re.split(r"[,;\s]+", raw_trusted):
        item = tok.strip().lower()
        if not item:
            continue
        if "://" in item:
            tp = urllib.parse.urlsplit(item)
            if tp.netloc:
                trusted_netlocs.add(tp.netloc.lower())
            if tp.hostname:
                trusted_hosts.add(tp.hostname.lower())
        else:
            clean_item = item.split("/", 1)[0].strip()
            if clean_item:
                trusted_netlocs.add(clean_item)
                hp = urllib.parse.urlsplit(f"http://{clean_item}")
                if hp.hostname:
                    trusted_hosts.add(hp.hostname.lower())

    raw_host = (
        request.headers.get("x-forwarded-host")
        or request.headers.get("host")
        or ""
    ).split(",")[0].strip().lower()
    if not raw_host or any(ch in raw_host for ch in ("/", "\\", "@", " ", "\r", "\n")):
        return pub
    parsed_req_host = urllib.parse.urlsplit(f"http://{raw_host}")
    bare_host = (parsed_req_host.hostname or "").lower()
    if raw_host not in trusted_netlocs and bare_host not in trusted_hosts:
        return pub

    xfp = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if xfp in ("http", "https"):
        scheme = xfp
    elif raw_host == (pub_p.netloc or "").lower():
        scheme = pub_p.scheme or "http"
    else:
        scheme = (request.url.scheme or pub_p.scheme or "http").lower()
    return f"{scheme}://{raw_host}"


async def oauth_login(request: Request):
    state = secrets.token_urlsafe(16)
    next_url = _sanitize_next_url(request.query_params.get("next", "/"))
    if (request.headers.get("sec-fetch-dest") or "").strip().lower() == "iframe":
        from fastapi.responses import HTMLResponse

        return HTMLResponse(
            _iframe_session_bridge_html(next_url),
            headers={
                "Cache-Control": "no-store",
                "Content-Security-Policy": "frame-ancestors 'self'",
            },
        )
    eff_origin = _resolve_oauth_origin(request)
    redirect_uri = f"{eff_origin}{SERVICE_PATH}/oauth_callback"
    query = urllib.parse.urlencode(
        {
            "client_id": CLIENT_ID,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "state": state,
        }
    )
    resp = RedirectResponse(f"{eff_origin}/hub/api/oauth2/authorize?{query}")
    resp.set_cookie(
        OAUTH_STATE_COOKIE,
        signer.dumps({"s": state, "next": next_url, "ru": redirect_uri, "orig": eff_origin}),
        httponly=True,
        secure=eff_origin.startswith("https://"),
        samesite="lax",
        max_age=600,
        path="/",
    )
    return resp


def oauth_callback(request: Request, code: str = "", state: str = ""):
    raw = request.cookies.get(OAUTH_STATE_COOKIE)
    if not raw:
        return JSONResponse({"error": "bad oauth state"}, status_code=400)
    try:
        saved = signer.loads(raw, max_age=600)
    except (BadSignature, TypeError, ValueError):
        saved = None
    if not code or not saved or saved.get("s") != state:
        return JSONResponse({"error": "bad oauth state"}, status_code=400)
    eff_origin = str(saved.get("orig") or "").strip().rstrip("/") or _resolve_oauth_origin(request)
    redirect_uri = str(saved.get("ru") or f"{eff_origin}{SERVICE_PATH}/oauth_callback")
    r = httpx.post(
        f"{HUB_API}/oauth2/token",
        data={
            "client_id": CLIENT_ID,
            "client_secret": SERVICE_TOKEN,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
        },
        timeout=15,
    )
    if r.status_code != 200:
        return JSONResponse({"error": "token exchange failed"}, status_code=502)
    name = _user_for_token(r.json()["access_token"])
    if not name:
        return JSONResponse({"error": "identify failed"}, status_code=502)
    if user_status_store.is_disabled(name):
        return JSONResponse({"error": "account disabled"}, status_code=403)
    if os.environ.get("DSH_IDP", "").strip().lower() == "isc":
        u_brief = _cached_user_brief(name)
        if u_brief is not None and not u_brief.get("enabled", True):
            return JSONResponse({"error": "account disabled"}, status_code=403)
    else:
        directory = _users_directory()
        if directory is not None and not directory.get(name, True):
            return JSONResponse({"error": "account disabled"}, status_code=403)
    if not access_store.is_platform_access_allowed(name):
        accept = (request.headers.get("accept") or "").lower()
        prod = get_product_name(engine)
        msg = f"当前账号暂未开通「{prod}」平台使用权限，请联系管理员在运营管理台开通授权"
        if "text/html" in accept and "application/json" not in accept:
            from fastapi.responses import HTMLResponse

            return HTMLResponse(
                _render_access_denied_html(name, _display_name(name), msg),
                status_code=403,
                headers={"Cache-Control": "no-store"},
            )
        return JSONResponse({"error": msg, "code": "not_authorized"}, status_code=403)
    resp = RedirectResponse(_sanitize_next_url(saved.get("next")))
    resp.set_cookie(
        SESSION_COOKIE,
        signer.dumps({"u": name}),
        httponly=True,
        secure=eff_origin.startswith("https://"),
        samesite="lax",
        max_age=86400,
        path="/",
    )
    resp.delete_cookie(OAUTH_STATE_COOKIE, path="/")
    return resp


async def healthz():
    return {"ok": True}



# ---------- P3：智能体工具与企业资料库的内置 MCP 通道 ----------

_MCP_TOOLS = [
    {
        "name": "whoami",
        "description": "返回当前调用者的用户名（平台按实例令牌认定，"
        "实例不能冒充别的用户）",
        "inputSchema": {"type": "object", "properties": {}},
    },
    *LIBRARY_MCP_TOOLS,
]
_LIBRARY_TOOL_NAMES = {t["name"] for t in LIBRARY_MCP_TOOLS}


async def mcp(request: Request):
    """平台内置 MCP 服务（streamable-http）：身份核验 + 资料库分块检索与母版读取。

    身份 = Authorization: token <实例的 JUPYTERHUB_API_TOKEN>，
    回查 hub 得到令牌属主——谁调用就是谁，报不出别人的名字。
    """
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("token "):
        return JSONResponse({"error": "login required"}, status_code=401)
    parts = auth.split(None, 1)
    if len(parts) != 2 or not parts[1].strip():
        return JSONResponse({"error": "invalid token"}, status_code=401)
    def _auth_mcp_caller(tok_str: str) -> tuple[str | None, JSONResponse | None]:
        uname = _resolve_request_token_user(request, tok_str)
        if not uname or _is_instance_account_disabled(uname):
            return None, JSONResponse({"error": "invalid token"}, status_code=401)
        if not access_store.is_platform_access_allowed(uname):
            return None, JSONResponse({"error": "platform access not authorized"}, status_code=403)
        _seen_user(uname, "instance")
        return uname, None

    name, auth_err = await asyncio.to_thread(_auth_mcp_caller, parts[1].strip())
    if auth_err is not None or not name:
        return auth_err or JSONResponse({"error": "invalid token"}, status_code=401)

    def _handle_builtin_tool(tool_name: str, args: dict) -> dict:
        if tool_name == "whoami":
            return {"content": [{"type": "text", "text": name}], "isError": False}
        if tool_name in _LIBRARY_TOOL_NAMES:
            return handle_library_mcp_call(
                library_store,
                audit_store,
                name,
                tool_name,
                args,
            )
        raise ValueError(f"unknown tool: {tool_name}")

    return await dispatch_mcp_jsonrpc(
        request,
        server_name="dsh-web-platform",
        server_version=get_platform_version(),
        tools=_MCP_TOOLS,
        call_handler=_handle_builtin_tool,
    )




# ---------- P2：部门名单和角色 ----------

# hub 里管账号的角色名（A4 定的）；平台管理员 = 有这些角色的人
HUB_ADMIN_ROLE = "platform-admin"
# 部门内三类角色：部门管理员 / 部门负责人 / 分管领导

class _AuthDenied(Exception):
    """已识别的浏览器身份被平台拒绝（停用/状态不可核验）。"""

    def __init__(self, message: str, status: int):
        self.message = message
        self.status = status


@app.exception_handler(_AuthDenied)
async def _auth_denied(request: Request, exc: _AuthDenied):
    req_path = request.url.path or ""
    is_api_req = req_path.startswith("/api/") or "/api/" in req_path or req_path.endswith("/api")
    if exc.status == 403 and not is_api_req:
        accept = (request.headers.get("accept") or "").lower()
        if "text/html" in accept and "application/json" not in accept:
            from fastapi.responses import HTMLResponse

            uname = _browser_user(request) or ""
            return HTMLResponse(
                _render_access_denied_html(uname, _display_name(uname) if uname else "", exc.message),
                status_code=403,
                headers={"Cache-Control": "no-store"},
            )
        return JSONResponse({"error": exc.message, "code": "not_authorized"}, status_code=403)
    if exc.status == 403:
        return JSONResponse({"error": exc.message, "code": "not_authorized"}, status_code=403)
    return JSONResponse({"error": exc.message}, status_code=exc.status)


def _check_enabled(username: str):
    """停用账号的浏览器会话立即失效；查不到状态时按平台故障拒绝
    （不能把 hub 抖动误判成"全员停用"）。"""
    directory = _users_directory()
    if directory is None:
        raise _AuthDenied("cannot verify account status", 503)
    if not directory.get(username, False):
        raise _AuthDenied("account disabled", 401)


def _check_platform_access(username: str):
    """平台准入范围硬拦截：未纳入准入范围的账号拒绝访问任何平台页面与 API（403）。"""
    if not access_store.is_platform_access_allowed(username):
        prod = get_product_name(engine)
        raise _AuthDenied(
            f"当前账号暂未开通「{prod}」平台使用权限，请联系管理员在运营管理台开通授权",
            403,
        )


def _identify(request: Request):
    """返回 (username, source)；未认出时 (None, None)。

    browser 来源会被停用与平台准入检查（抛 _AuthDenied）；instance 来源若已被停用或未获准入同样拒绝。
    """
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("token "):
        name = _resolve_request_token_user(request, auth.split(None, 1)[1])
        if (
            not name
            or _is_instance_account_disabled(name)
            or not access_store.is_platform_access_allowed(name)
        ):
            return (None, None)
        return (name, "instance")
    name = _browser_user(request)
    if name:
        _check_enabled(name)
        _check_platform_access(name)
        _maybe_touch_hub_activity(name)
        return (name, "browser")
    return (None, None)


def _hub_get(path: str) -> httpx.Response:
    return httpx.get(
        f"{HUB_API}{path}",
        headers={"Authorization": f"token {SERVICE_TOKEN}"},
        timeout=10,
    )


def _hub_post(path: str) -> httpx.Response:
    return httpx.post(
        f"{HUB_API}{path}",
        headers={"Authorization": f"token {SERVICE_TOKEN}"},
        timeout=30,
    )


def _hub_delete(path: str) -> httpx.Response:
    return httpx.delete(
        f"{HUB_API}{path}",
        headers={"Authorization": f"token {SERVICE_TOKEN}"},
        timeout=15,
    )


def _hub_user(username: str) -> dict | None:
    try:
        r = _hub_get("/users/" + urllib.parse.quote(username, safe=""))
    except httpx.HTTPError:
        return None
    if r.status_code != 200:
        return None
    data = r.json()
    if not isinstance(data, dict) or data.get("name") != username:
        return None
    return data


def _roles_of(username: str) -> set:
    """平台内部角色以 platform_user_roles（RoleStore）为唯一事实源，
    保证 /ops 设撤管理员与 DSH_PLATFORM_ADMINS 立即生效；仅当库表无记录时回退 Hub。"""
    from app.foundation import RoleStore

    try:
        db_roles = set(RoleStore(engine).roles_of(username))
        if db_roles:
            return db_roles
        # 若表里已有任意管理员配置，则以库表为准（撤销后立即失权）
        if RoleStore(engine).list():
            return set()
    except Exception:
        pass
    user = _hub_user(username)
    if not user:
        return set()
    return set(user.get("roles") or [])


def _is_admin(username: str) -> bool:
    """平台管理员 = RoleStore（platform_user_roles）中拥有 platform-admin 角色。"""
    return HUB_ADMIN_ROLE in _roles_of(username)


def _users_directory() -> dict | None:
    """账号是否还能用（带 15s 短 TTL 内存缓存，evict_user_caches 实时清零）。本地认证模式查授权表；ISC 模式直接以 Hub 与 isc_users 为准。"""
    global _USERS_DIR_CACHE
    idp_mode = os.environ.get("DSH_IDP", "").strip().lower()
    now_mono = time.monotonic()
    with _USER_CACHE_LOCK:
        cached = _USERS_DIR_CACHE
        if cached is not None and cached[0] == idp_mode and cached[2] > now_mono:
            return dict(cached[1]) if cached[1] is not None else None

    native = {}
    is_isc = idp_mode == "isc"
    if not is_isc:
        r = None
        try:
            r = httpx.get(
                f"{HUB_BASE}/api-ext/users",
                headers={"Authorization": f"token {SERVICE_TOKEN}"},
                timeout=10,
            )
        except httpx.HTTPError:
            r = None
        if r is not None and r.status_code == 200:
            native = {
                u["username"]: bool(u["authorized"]) for u in r.json()["users"]
            }
        elif r is not None and r.status_code != 404:
            return None
    listed = None
    try:
        listed = _hub_get("/users")
    except httpx.HTTPError:
        if not is_isc:
            res = native or None
            if res is not None:
                with _USER_CACHE_LOCK:
                    _USERS_DIR_CACHE = (idp_mode, dict(res), time.monotonic() + USERS_DIR_CACHE_TTL_SEC)
            return res
    if listed is not None and listed.status_code == 200:
        for user in listed.json():
            name = user.get("name")
            if name and name not in native:
                native[name] = True
    elif not is_isc:
        res = native or None
        if res is not None:
            with _USER_CACHE_LOCK:
                _USERS_DIR_CACHE = (idp_mode, dict(res), time.monotonic() + USERS_DIR_CACHE_TTL_SEC)
        return res
    try:
        with engine.connect() as conn:
            # 按 update_date 升序覆盖：同 LOGIN_NAME 重建新 USER_ID 时以最新行定启停，
            # 防止历史 is_deleted=1 行永久锁死新账号
            for row in conn.execute(text(
                "SELECT login_name, is_deleted, user_status, update_date"
                " FROM isc_users ORDER BY update_date ASC, is_deleted DESC"
            )):
                ln = (row.login_name or "").strip()
                if not ln:
                    continue
                st = str(row.user_status or "").strip().lower()
                inactive = (int(row.is_deleted or 0) == 1) or st in (
                    "0", "2", "disabled", "inactive", "停用", "冻结"
                )
                native[ln] = not inactive
    except Exception:
        if is_isc and not native:
            return None
    for disabled_u in user_status_store.disabled_usernames():
        native[disabled_u] = False
    res = native or None
    if res is not None:
        with _USER_CACHE_LOCK:
            _USERS_DIR_CACHE = (idp_mode, dict(res), time.monotonic() + USERS_DIR_CACHE_TTL_SEC)
    return res


def _require_admin(request: Request):
    """管理端点：必须是"人在页面"的登录 + hub 管理员角色。"""
    name, source = _identify(request)
    if not name:
        return None, JSONResponse({"error": "login required"}, 401)
    if source != "browser":
        return None, JSONResponse(
            {"error": "admin actions require browser session"}, 403
        )
    if not _is_admin(name):
        return None, JSONResponse({"error": "not a platform admin"}, 403)
    return name, None


def _check_selectable(username: str):
    """被选为角色的人：必须在 hub 账号表里、且没被停用。"""
    directory = _users_directory()
    if directory is None:
        return JSONResponse(
            {"error": "cannot verify account status"}, status_code=503
        )
    if username not in directory:
        return JSONResponse({"error": f"no such user: {username}"}, 404)
    if not directory[username]:
        return JSONResponse(
            {"error": f"user disabled: {username}"}, status_code=409
        )
    return None


def _render_status_card_html(
    *,
    prod_raw: str,
    title_suffix: str,
    heading: str,
    desc_html: str,
    primary_href: str,
    primary_label: str,
    secondary_href: str,
    secondary_label: str,
    card_width: int = 440,
) -> str:
    import html as _html

    prod = _html.escape(prod_raw)
    suf = _html.escape(title_suffix)
    suf_js = json.dumps(title_suffix, ensure_ascii=False)
    head_esc = _html.escape(heading)
    p_href = _html.escape(primary_href, quote=True)
    p_lbl = _html.escape(primary_label)
    s_href = _html.escape(secondary_href, quote=True)
    s_lbl = _html.escape(secondary_label)
    return f"""<!DOCTYPE html>
<html lang="zh-CN" translate="no" class="notranslate">
<head>
<meta charset="utf-8">
<meta name="google" content="notranslate">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{prod} · {suf}</title>
<link rel="icon" type="image/png" href="{SERVICE_PATH}/ops-assets/brand-logo.png?v=20261207e">
<link rel="stylesheet" href="{SERVICE_PATH}/ops-assets/qingheng.css?v=20261207e">
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; min-height: 100vh; display: flex;
    align-items: center; justify-content: center;
    font: 14px/1.6 var(--q-font-sans);
    background: var(--q-canvas); color: var(--q-text-1);
  }}
  .card {{
    width: {card_width}px; max-width: calc(100vw - 32px);
    background: var(--q-surface-0); border: 1px solid var(--q-line);
    border-radius: var(--q-r-lg); padding: 32px;
    text-align: center; box-shadow: var(--q-shadow-card);
  }}
  .brand {{
    display: inline-flex; align-items: center; justify-content: center; gap: 9px;
    font-size: 20px; line-height: 28px; font-weight: 650;
    color: var(--q-text-1); margin-bottom: 16px;
  }}
  .brand img {{ width: 28px; height: 28px; object-fit: contain; display: block; }}
  h1 {{ font-size: 16px; font-weight: 600; margin: 0 0 8px; color: var(--q-text-1); }}
  .desc {{ color: var(--q-text-2); font-size: 13px; margin: 0 0 24px; line-height: 1.65; }}
  .who {{
    display: inline-block; padding: 2px 8px; border-radius: var(--q-r-sm);
    background: var(--q-surface-2); color: var(--q-text-1); font-weight: 500; font-size: 13px;
  }}
  .actions {{ display: flex; gap: 10px; justify-content: center; flex-wrap: wrap; }}
</style>
</head>
<body class="q-root" data-theme="light">
<script>
  (function () {{
    try {{
      var saved = localStorage.getItem('dsh.ops.theme') || localStorage.getItem('dsh-theme') || '';
      var t = (saved === 'dark' || saved === 'light')
        ? saved
        : (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
      document.documentElement.setAttribute('data-theme', t);
      document.body.setAttribute('data-theme', t);
    }} catch (e) {{}}
  }})();
</script>
<div class="card">
  <div class="brand"><img id="pf-logo" src="{SERVICE_PATH}/ops-assets/brand-logo.png?v=20261207e" width="28" height="28" alt="{prod}"><span id="pf-name">{prod}</span></div>
  <h1>{head_esc}</h1>
  <p class="desc">{desc_html}</p>
  <div class="actions">
    <a class="q-btn q-btn--primary q-btn--md" href="{p_href}">{p_lbl}</a>
    <a class="q-btn q-btn--secondary q-btn--md" href="{s_href}">{s_lbl}</a>
  </div>
</div>
<script>
  if (window.fetch) {{
    fetch('{SERVICE_PATH}/api/public/config', {{ cache: 'no-store' }}).then(function (r) {{
      return r.ok ? r.json() : null;
    }}).then(function (d) {{
      if (!d || !d.config || !d.config.product_name) return;
      var nm = d.config.product_name;
      var pf = document.getElementById('pf-name');
      if (pf) pf.textContent = nm;
      var lg = document.getElementById('pf-logo');
      if (lg) lg.alt = nm;
      document.title = nm + ' · ' + {suf_js};
    }}).catch(function () {{}});
  }}
</script>
</body>
</html>"""


def _render_access_denied_html(username: str, display_name: str = "", message: str = "") -> str:
    import html as _html

    who = _html.escape(f"{display_name}（{username}）" if display_name else username)
    prod_raw = get_product_name(engine)
    msg = _html.escape(
        message or f"当前账号暂未开通「{prod_raw}」平台使用权限，请联系管理员在运营管理台开通授权"
    )
    who_line = f'当前登录账号为 <span class="who">{who}</span>。<br>' if who else ""
    return _render_status_card_html(
        prod_raw=prod_raw,
        title_suffix="暂未开通访问权限",
        heading="暂未开通平台使用权限",
        desc_html=f"{who_line}{msg}",
        primary_href="/hub/logout",
        primary_label="切换其他账号重新登录",
        secondary_href="/hub/oauth_login",
        secondary_label="重新发起认证",
        card_width=460,
    )


def _render_forbidden_html(username: str, display_name: str = "") -> str:
    import html as _html

    who = _html.escape(f"{display_name}（{username}）" if display_name else username)
    user_href = f"/user/{urllib.parse.quote(username, safe='')}/" if username else "/hub/home"
    prod_raw = get_product_name(engine)
    return _render_status_card_html(
        prod_raw=prod_raw,
        title_suffix="访问受限",
        heading="无权访问运营管理台",
        desc_html=f'当前登录身份为 <span class="who">{who}</span>。<br>运营管理台仅向具备平台管理员权限的账号开放。',
        primary_href=user_href,
        primary_label="返回我的工作台",
        secondary_href="/hub/logout",
        secondary_label="切换管理员账号登录",
        card_width=440,
    )


_OPS_UI_DIR = os.path.realpath(os.path.join(os.path.dirname(__file__), "ops_ui"))
_OPS_ASSET_VER_RE = re.compile(r"\?v=[A-Za-z0-9._-]+")


def _compute_ops_ui_asset_hash() -> str:
    """按 ops_ui 静态资源真实文件内容计算 12 位 SHA-256 指纹，升级即自动破除浏览器 max-age 缓存。"""
    h = hashlib.sha256()
    if os.path.isdir(_OPS_UI_DIR):
        rel_files: list[str] = []
        for root, _, files in os.walk(_OPS_UI_DIR):
            for fname in files:
                if fname.endswith((".js", ".css", ".png")):
                    full = os.path.join(root, fname)
                    rel_files.append(os.path.relpath(full, _OPS_UI_DIR))
        for rel in sorted(rel_files):
            h.update(rel.encode("utf-8"))
            with open(os.path.join(_OPS_UI_DIR, rel), "rb") as fh:
                h.update(fh.read())
    return h.hexdigest()[:12]


_OPS_UI_ASSET_HASH = _compute_ops_ui_asset_hash()


def ops_page(request: Request):
    """运营管理台：账号与实例、能力与授权、网络与凭据、行为审计、模型与网关。"""
    from fastapi.responses import HTMLResponse

    name, source = _identify(request)
    if not name:
        return RedirectResponse(
            f"{SERVICE_PATH}/oauth_login?next={SERVICE_PATH}/ops"
        )
    accept = (request.headers.get("accept") or "").lower()
    wants_json = "application/json" in accept and "text/html" not in accept
    if source != "browser":
        return JSONResponse({"error": "forbidden", "code": "forbidden"}, status_code=403)
    roles = _roles_of(name)
    if "platform-admin" not in roles:
        if wants_json:
            return JSONResponse({"error": "forbidden", "code": "forbidden"}, status_code=403)
        return HTMLResponse(
            _render_forbidden_html(name, _display_name(name)),
            status_code=403,
            headers={"Cache-Control": "no-store"},
        )
    index_path = os.path.join(_OPS_UI_DIR, "index.html")
    with open(index_path, encoding="utf-8") as f:
        html = f.read()
    html = _OPS_ASSET_VER_RE.sub(f"?v={_OPS_UI_ASSET_HASH}", html)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


def ops_assets(asset_path: str, request: Request):
    """托管运营管理台模块化静态资源（CSS 供受限/等待页共用，JS 模块仅向已登录管理员开放）。"""
    from fastapi.responses import Response

    rel = str(asset_path or "").strip().lstrip("/")
    if not rel or ".." in rel.split("/"):
        return JSONResponse({"error": "not found", "code": "not_found"}, status_code=404)
    full = os.path.realpath(os.path.join(_OPS_UI_DIR, rel))
    if not full.startswith(_OPS_UI_DIR + os.sep) or not os.path.isfile(full):
        return JSONResponse({"error": "not found", "code": "not_found"}, status_code=404)
    ext = os.path.splitext(full)[1].lower()
    if ext == ".js":
        _, err = _require_admin(request)
        if err:
            return err
        media_type = "application/javascript; charset=utf-8"
    elif ext == ".css":
        media_type = "text/css; charset=utf-8"
    elif ext == ".png":
        media_type = "image/png"
    else:
        return JSONResponse({"error": "unsupported asset", "code": "bad_asset"}, status_code=404)
    with open(full, "rb") as f:
        content = f.read()
    etag = f'"{hashlib.sha256(content).hexdigest()[:16]}"'
    has_version = bool((request.query_params.get("v") or "").strip())
    cache_control = "public, max-age=3600" if has_version else "no-cache"
    asset_headers = {
        "Cache-Control": cache_control,
        "ETag": etag,
        "X-Content-Type-Options": "nosniff",
    }
    raw_inm = (request.headers.get("if-none-match") or "").strip()
    if raw_inm:
        candidates = [tok.strip().removeprefix("W/").strip() for tok in raw_inm.split(",")]
        if "*" in candidates or etag in candidates:
            return Response(status_code=304, headers=asset_headers)
    return Response(
        content=content,
        media_type=media_type,
        headers=asset_headers,
    )


GUARDIAN_URL = (
    os.environ.get("DSH_GUARDIAN_URL")
    or os.environ.get("DSH_RUNNER_URL")
    or "http://hub:8091"
).rstrip("/")


def _instance_live_stats() -> dict:
    """经 guardian /stats 采集用户实例容器实时 CPU/内存/PIDs 与所在节点标识。"""
    try:
        stats_timeout = max(2.0, min(60.0, float(os.environ.get("DSH_GUARDIAN_STATS_TIMEOUT_SEC") or 10)))
    except ValueError:
        stats_timeout = 10.0
    try:
        r = httpx.get(
            f"{GUARDIAN_URL}/stats",
            headers={"Authorization": f"Bearer {SERVICE_TOKEN}"},
            timeout=stats_timeout,
        )
        if r.status_code == 200:
            return r.json().get("stats") or {}
    except Exception:
        pass
    return {}


def _paused_users_from_guardian(*, timeout: float = 2.0) -> tuple[bool, set[str]]:
    """轻量读取 guardian /instances/paused 冻结用户集合（零 Docker stats 扇出，供 /ops 总览秒级响应）。"""
    try:
        r = httpx.get(
            f"{GUARDIAN_URL}/instances/paused",
            headers={"Authorization": f"Bearer {SERVICE_TOKEN}"},
            timeout=timeout,
        )
        if r.status_code == 200:
            raw = r.json().get("paused") or {}
            if isinstance(raw, dict):
                return True, {str(k).strip() for k in raw.keys() if str(k).strip()}
    except Exception:
        pass
    return False, set()


def _unpause_instance_via_guardian(username: str, *, reason: str = "admin_wake") -> bool:
    """若目标用户容器处于弹性冻结态，经 guardian 秒级解冻（非冻结容器为安全幂等空操作）。"""
    uname = str(username or "").strip()
    if not uname:
        return False
    try:
        r = httpx.post(
            f"{GUARDIAN_URL}/instances/unpause",
            headers={"Authorization": f"Bearer {SERVICE_TOKEN}"},
            json={"username": uname, "reason": reason},
            timeout=4.0,
        )
        return r.status_code == 200
    except Exception:
        return False


def ops_instances(request: Request):
    """hub 里的用户实例状态 + 实时容器资源监控。仅平台管理员。"""
    name, err = _require_admin(request)
    if err:
        return err
    try:
        r = _hub_get("/users")
    except httpx.HTTPError:
        return JSONResponse(
            {"error": "cannot reach hub"}, status_code=503
        )
    if r.status_code != 200:
        return JSONResponse({"error": "hub error"}, status_code=502)
    live_stats = _instance_live_stats()
    keep_alive_set = set(keep_alive_store.list_usernames())
    out = []
    for user in r.json():
        uname = user.get("name") or ""
        servers = user.get("servers") or {}
        running = [
            {"url": f"/user/{uname}/" + ("" if sname == "" else sname + "/")}
            for sname, srv in servers.items()
            if srv.get("ready")
        ]
        st = live_stats.get(uname) or {}
        is_paused = bool(st.get("paused"))
        inst_running = bool(running)
        out.append({
            "username": uname,
            "running": inst_running,
            "paused": is_paused,
            "paused_at": st.get("paused_at", ""),
            "state": "paused" if is_paused else ("running" if inst_running else "stopped"),
            "keep_alive": uname in keep_alive_set,
            "url": running[0]["url"] if running else "",
            "node": st.get("node", ""),
            "cpu_pct": 0.0 if is_paused else st.get("cpu_pct"),
            "mem_mb": st.get("mem_mb"),
            "mem_limit_mb": st.get("mem_limit_mb"),
            "mem_pct": st.get("mem_pct"),
            "pids": st.get("pids"),
            "started_at": st.get("started_at", ""),
        })
    return {"instances": sorted(out, key=lambda x: (not x["running"], x["paused"], x["username"]))}


def root_page(request: Request):
    """服务根路径：直接送去运维门户，不裸 404。"""
    return RedirectResponse(f"{SERVICE_PATH}/ops")


def _trigger_hub_spawn_nonblocking(qname: str, *, fast_join_sec: float = 0.3) -> None:
    """后台触发 Hub 实例拉起并最多等待 fast_join_sec，避免 Hub slow_spawn_timeout 阻塞 HTTP 响应。"""

    def _run() -> None:
        try:
            sp_res = _hub_post(f"/users/{qname}/server")
            if sp_res.status_code in (404, 405):
                _hub_post(f"/users/{qname}/servers/")
        except httpx.HTTPError:
            pass

    t = threading.Thread(target=_run, name=f"dsh-respawn-{qname[:24]}", daemon=True)
    t.start()
    if fast_join_sec > 0:
        t.join(timeout=fast_join_sec)


def _stop_and_trigger_respawn(
    username: str,
    *,
    user: dict | None = None,
    wait_stop_sec: float = 20.0,
    trigger_spawn: bool = True,
) -> list[str]:
    """统一执行停旧实例 → 等待彻底退出 → 异步触发新拉起，供自助重启、重置插件与管理员重启同源复用。"""
    qname = urllib.parse.quote(username, safe="")
    cur_user = user if user is not None else _hub_user(username)
    stopped: list[str] = []
    if cur_user:
        servers = cur_user.get("servers") or {}
        for sname, srv_info in list(servers.items()):
            pending_state = str((srv_info or {}).get("pending") or "").lower()
            if pending_state == "stop":
                stopped.append(sname)
                continue
            del_path = (
                f"/users/{qname}/server"
                if sname in ("", "default")
                else f"/users/{qname}/servers/{urllib.parse.quote(sname, safe='')}"
            )
            try:
                r = _hub_delete(del_path)
            except httpx.HTTPError:
                continue
            if r.status_code in (200, 202, 204):
                stopped.append(sname)
        # 等待旧容器彻底退出后再触发新 spawn，消除 stop_pending 竞态
        deadline = time.time() + max(1.0, float(wait_stop_sec))
        while time.time() < deadline:
            cur = _hub_user(username) or {}
            if not (cur.get("servers") or {}):
                break
            time.sleep(0.35)
    if trigger_spawn:
        _trigger_hub_spawn_nonblocking(qname)
    return stopped


def instance_restart(request: Request):
    """用户自助重启本人实例（工具箱装卸需重启生效项或账户页调用）：
    先完整停掉本人旧实例，再异步触发新实例拉起，秒级返回 spawn_url 交由浏览器直落进度页。"""
    name, source = _identify(request)
    if not name:
        return JSONResponse({"error": "login required"}, status_code=401)
    if source != "browser":
        return JSONResponse({"error": "browser session required"}, status_code=403)
    qname = urllib.parse.quote(name, safe="")
    user = _hub_user(name)
    if not user:
        return JSONResponse({"error": "no such user"}, status_code=404)
    stopped = _stop_and_trigger_respawn(name, user=user, wait_stop_sec=20.0, trigger_spawn=True)
    audit_store.record(
        name, "instance_stop", "self-restart", {"count": len(stopped)}
    )
    return {"ok": True, "stopped": stopped, "spawn_url": f"/hub/spawn/{qname}"}


def _perform_instance_plugin_reset(actor: str, target_user: str) -> tuple[int, dict]:
    """一键重置指定用户的插件运行环境为镜像预烘焙黄金 Profile（保留工作空间文件与对话历史零丢失）。"""
    qname = urllib.parse.quote(target_user, safe="")
    nonce = catalog_store.mark_user_profile_reset(actor, target_user)
    try:
        httpx.post(
            f"{GUARDIAN_URL}/instances/reset-plugins",
            headers={"Authorization": f"Bearer {SERVICE_TOKEN}"},
            json={"username": target_user},
            timeout=10.0,
        )
    except Exception:
        pass

    user = _hub_user(target_user)
    stopped: list[str] = []
    if user:
        raw_stopped = _stop_and_trigger_respawn(
            target_user, user=user, wait_stop_sec=15.0, trigger_spawn=True
        )
        stopped = [s or "default" for s in raw_stopped]

    audit_store.record(
        actor,
        "instance_reset_plugins",
        target_user,
        {"reset_nonce": nonce, "stopped": len(stopped)},
    )
    return 200, {
        "ok": True,
        "username": target_user,
        "reset_nonce": nonce,
        "stopped": stopped,
        "spawn_url": f"/hub/spawn/{qname}",
    }


def instance_reset_plugins(request: Request):
    """员工在设置页自助重置本人工作台插件运行环境（恢复黄金 Profile，工作空间与历史对话零丢失）。"""
    name, source = _identify(request)
    if not name:
        return JSONResponse({"error": "login required"}, status_code=401)
    if source != "browser":
        return JSONResponse({"error": "browser session required"}, status_code=403)
    code, payload = _perform_instance_plugin_reset(name, name)
    return JSONResponse(payload, status_code=code)


def ops_reset_instance_plugins(username: str, request: Request):
    """管理员在 /ops 运维监控面板一键为指定成员重置实例插件运行环境。"""
    actor, err = _require_admin(request)
    if err:
        return err
    target = str(username or "").strip()
    if not target:
        return JSONResponse({"error": "用户名不能为空"}, status_code=400)
    code, payload = _perform_instance_plugin_reset(actor, target)
    return JSONResponse(payload, status_code=code)


def _extract_service_container_hint(raw_url: str) -> str:
    host = (urllib.parse.urlparse(str(raw_url or "")).hostname or "").strip().lower()
    if not host or host in ("localhost", "127.0.0.1", "::1"):
        return ""
    try:
        ipaddress.ip_address(host)
        return ""
    except ValueError:
        pass
    return host if re.fullmatch(r"[a-z0-9][a-z0-9_.-]{1,63}", host) else ""


def ops_log_targets(request: Request):
    """返回 /ops 免 SSH 日志查看器可选目标：核心控制面组件、已接入外部场景服务（platform_services）与托管业务应用。"""
    _, err = _require_admin(request)
    if err:
        return err
    core_services = [
        {"id": "platform", "label": "控制面与开放网关 (platform)"},
        {"id": "hub", "label": "门户认证与实例调度 (hub)"},
        {"id": "model-gateway", "label": "逻辑模型网关 (model-gateway)"},
        {"id": "doc-service", "label": "离线公共文档处理 (doc-service)"},
        {"id": "egress-proxy", "label": "受控出站代理 (egress-proxy)"},
        {"id": "pypi", "label": "离线 Python/驱动软件源 (pypi)"},
        {"id": "verdaccio", "label": "离线前端/插件制品源 (verdaccio)"},
        {"id": "platform-db", "label": "平台主数据库 (platform-db)"},
    ]
    svc_rows = service_store.list()
    svc_by_name = {str(s.get("name") or "").strip().lower(): s for s in svc_rows}
    managed_apps: list[dict] = []
    managed_svc_set: set[str] = set()
    for ci in catalog_store.list_all():
        if ci.get("category") != "app":
            continue
        msvc = str((ci.get("spec") or {}).get("managedService") or "").strip().lower()
        if msvc:
            srow = svc_by_name.get(msvc)
            if srow and srow.get("url") and not is_managed_app_url(srow.get("url")):
                continue
            managed_svc_set.add(msvc)
            managed_apps.append({"svc": msvc, "title": ci.get("title") or ci["item"]})

    external_services: list[dict] = []
    for s in svc_rows:
        sname = str(s.get("name") or "").strip().lower()
        surl = str(s.get("url") or "").strip()
        if not sname or sname in managed_svc_set or is_managed_app_url(surl):
            continue
        external_services.append(
            {
                "name": sname,
                "title": str(s.get("title") or sname).strip() or sname,
                "url": surl,
                "container_hint": _extract_service_container_hint(surl),
            }
        )
    return {
        "ok": True,
        "core_services": core_services,
        "external_services": external_services,
        "managed_apps": managed_apps,
    }


async def ops_diagnostics_logs(request: Request):
    """免 SSH 在线日志查看器：统一读取核心控制面服务、已接入外部场景服务、指定用户实例或托管应用最近日志并脱敏。"""
    _, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    scope = (request.query_params.get("scope") or "core").strip().lower()
    target = (request.query_params.get("target") or "platform").strip()
    try:
        tail = max(20, min(int(request.query_params.get("tail") or 200), 800))
    except ValueError:
        tail = 200

    registered_svcs = {str(s.get("name") or "").strip().lower(): s for s in service_store.list()}
    if scope == "core" and target.lower().startswith("service:"):
        scope = "service"
        target = target.split(":", 1)[1].strip()
    elif scope == "core" and target.lower() in registered_svcs and target.lower() not in {
        "hub", "platform", "model-gateway", "doc-service", "egress-proxy", "pypi", "verdaccio", "platform-db", "litellm-db"
    }:
        scope = "service"

    if scope == "core":
        path = "/logs/core"
        params = {"service": target.lower(), "tail": str(tail)}
    elif scope == "service":
        svc_key = target.lower()
        svc_row = registered_svcs.get(svc_key)
        if not svc_row:
            return JSONResponse({"error": f"未在服务接入表登记的场景服务，拒绝读取容器日志: {target}"}, status_code=403)
        hint = _extract_service_container_hint(str(svc_row.get("url") or ""))
        path = "/logs/service"
        params = {"service": svc_key, "tail": str(tail), **({"container_hint": hint} if hint else {})}
    elif scope == "instance":
        path = "/logs/instance"
        params = {"username": target, "tail": str(tail)}
    elif scope == "app":
        path = "/apps/logs"
        params = {"service_name": target.lower(), "tail": str(tail)}
    else:
        return JSONResponse({"error": f"未知的日志查询范围: {scope}"}, status_code=400)

    try:
        async with httpx.AsyncClient(timeout=10.0) as cli:
            r = await cli.get(
                f"{GUARDIAN_URL}{path}",
                params=params,
                headers={"Authorization": f"Bearer {SERVICE_TOKEN}"},
            )
    except httpx.HTTPError as exc:
        return JSONResponse({"error": f"连接守护服务读取日志失败: {exc}"}, status_code=502)

    if r.status_code != 200:
        detail = r.json().get("error") if r.headers.get("content-type", "").startswith("application/json") else r.text[:200]
        return JSONResponse({"error": detail or "日志目标不存在或未运行"}, status_code=r.status_code)

    data = dict(r.json() if isinstance(r.json(), dict) else {})
    if "logs" in data:
        data["logs"] = scrub_secrets(str(data.get("logs") or ""))
    if isinstance(data.get("boot_logs"), dict):
        data["boot_logs"] = {
            str(k): scrub_secrets(str(v or ""))
            for k, v in data["boot_logs"].items()
        }
    return data


def _collect_deployment_snapshot(
    *,
    include_alerts: bool = True,
    redact_ips: bool = False,
) -> dict:
    """采集当前平台全量脱敏运行实况快照（供 /ops 导出、诊断包与宿主机 dshctl.sh snapshot 同源复用）。"""
    health_snap = _collect_health_snapshot()
    quotas_snap = _runtime_quotas()
    dir_snap = directory_snapshot(engine)
    user_status_store.ensure()
    access_store.ensure()
    egress_store.ensure()
    catalog_store.ensure()
    audit_store.ensure()
    disabled_set = user_status_store.disabled_usernames()
    admin_users = [
        str(r.get("username") or "").strip()
        for r in RoleStore(engine).list()
        if str(r.get("role") or "").strip() == "platform-admin"
        and str(r.get("username") or "").strip()
    ]
    access_pol = access_store.get_policy()
    egress_mode = egress_store.get_mode() if hasattr(egress_store, "get_mode") else "open"
    egress_wl_cnt = len(egress_store.list_rules(only_enabled=True))
    tdefs = _tier_defs()
    troutes = _tier_routes()
    s1_cfg = load_system_one_router_config(engine, tdefs)
    open_svcs = open_capability_registry.list_definitions()
    slot_bindings = CapabilityBindingStore(engine).list_bindings()
    cat_items = catalog_store.list_all()

    managed_cfgs: dict[str, dict] = {}
    all_cfg = ConfigStore(engine).get_all()
    for ck, cv in all_cfg.items():
        if isinstance(ck, str) and ck.startswith("managed_app_cfg:") and cv:
            svc_key = ck.split(":", 1)[1].strip()
            try:
                parsed = json.loads(cv)
                if isinstance(parsed, dict) and svc_key:
                    managed_cfgs[svc_key] = parsed
            except Exception:
                continue

    guardian_payload: dict = {}
    try:
        r_g = httpx.get(
            f"{GUARDIAN_URL}/stats",
            headers={"Authorization": f"Bearer {SERVICE_TOKEN}"},
            timeout=4.0,
        )
        if r_g.status_code == 200:
            raw_g = r_g.json()
            if isinstance(raw_g, dict):
                guardian_payload = raw_g
    except Exception:
        guardian_payload = {}

    recent_err_logs = (
        [
            r for r in audit_store.list(200)
            if r.get("is_error") or "deny" in str(r.get("action") or "") or "block" in str(r.get("action") or "")
        ][:100]
        if include_alerts
        else []
    )

    return build_runtime_snapshot(
        platform_version=get_platform_version(),
        product_name=get_product_name(engine),
        public_origin=PUBLIC_ORIGIN,
        health_snap=health_snap,
        runtime_quotas=quotas_snap,
        directory_snap=dir_snap,
        disabled_usernames=disabled_set,
        admin_usernames=admin_users,
        access_policy=access_pol,
        egress_mode=egress_mode,
        egress_whitelist_count=egress_wl_cnt,
        model_pool=_pool(),
        tier_defs=tdefs,
        tier_routes=troutes,
        system_one_cfg=s1_cfg,
        open_services=open_svcs,
        capability_bindings=slot_bindings,
        catalog_items=cat_items,
        managed_app_configs=managed_cfgs,
        guardian_stats_payload=guardian_payload,
        recent_alerts=recent_err_logs,
        include_alerts=include_alerts,
        redact_ips=redact_ips,
    )


async def ops_deployment_snapshot(request: Request):
    """管理员一键导出脱敏部署实况快照（支持 format=md|json 与 redact_ips=1）。仅平台管理员浏览器会话。"""
    actor, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    fmt = (request.query_params.get("format") or "md").strip().lower()
    if fmt not in ("md", "markdown", "json"):
        return JSONResponse({"error": "format 仅支持 md 或 json"}, status_code=400)
    redact_ips = (request.query_params.get("redact_ips") or "").strip().lower() in ("1", "true", "yes", "on")
    include_alerts = (request.query_params.get("include_alerts") or "1").strip().lower() not in ("0", "false", "no", "off")
    snap = await asyncio.to_thread(
        _collect_deployment_snapshot,
        include_alerts=include_alerts,
        redact_ips=redact_ips,
    )
    audit_store.record(
        actor,
        "deployment_snapshot_export",
        "cluster",
        {"format": fmt, "redact_ips": redact_ips, "include_alerts": include_alerts},
    )
    ts = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y%m%d-%H%M%S")
    if fmt == "json":
        download = (request.query_params.get("download") or "").strip().lower() in ("1", "true", "yes", "on")
        headers = {"Cache-Control": "no-store"}
        if download:
            headers["Content-Disposition"] = f'attachment; filename="dsh-deployment-snapshot-{ts}.json"'
        return Response(
            content=json.dumps(snap, ensure_ascii=False, indent=2) + "\n",
            media_type="application/json; charset=utf-8",
            headers=headers,
        )
    md_text = render_snapshot_markdown(snap)
    return Response(
        content=md_text,
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="dsh-deployment-snapshot-{ts}.md"',
            "Cache-Control": "no-store",
        },
    )


async def api_internal_deployment_snapshot(request: Request):
    """宿主机 dshctl.sh snapshot 专用内部接口（仅允许 DSH_PLATFORM_API_TOKEN 凭据访问，返回脱敏 JSON）。"""
    auth = request.headers.get("authorization", "")
    parts = auth.split(None, 1)
    if (
        len(parts) != 2
        or parts[0].lower() not in ("token", "bearer")
        or not secrets.compare_digest(parts[1].strip(), SERVICE_TOKEN)
    ):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    redact_ips = (request.query_params.get("redact_ips") or "").strip().lower() in ("1", "true", "yes", "on")
    include_alerts = (request.query_params.get("include_alerts") or "1").strip().lower() not in ("0", "false", "no", "off")
    snap = await asyncio.to_thread(
        _collect_deployment_snapshot,
        include_alerts=include_alerts,
        redact_ips=redact_ips,
    )
    return JSONResponse(snap, headers={"Cache-Control": "no-store"})


async def ops_diagnostics_bundle(request: Request):
    """一键导出脱敏诊断包（.zip）：含链路拨测快照、配额配置、脱敏部署快照、最近异常审计与核心/目标用户容器日志，全程免 SSH。"""
    import io as _io
    import zipfile as _zipfile
    from fastapi.responses import Response

    actor, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    target_user = (request.query_params.get("username") or "").strip()
    health_snap = await asyncio.to_thread(ops_health, request)
    quotas_snap = _runtime_quotas()
    deploy_snap = await asyncio.to_thread(_collect_deployment_snapshot, include_alerts=True, redact_ips=False)
    recent_err_logs = [
        r for r in audit_store.list(200)
        if r.get("is_error") or "deny" in str(r.get("action") or "") or "block" in str(r.get("action") or "")
    ][:100]

    buf = _io.BytesIO()
    with _zipfile.ZipFile(buf, mode="w", compression=_zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("deployment-snapshot.md", render_snapshot_markdown(deploy_snap))
        zf.writestr("deployment-snapshot.json", json.dumps(deploy_snap, ensure_ascii=False, indent=2) + "\n")
        zf.writestr("health.json", scrub_secrets(json.dumps(health_snap, ensure_ascii=False, indent=2)))
        zf.writestr("runtime_quotas.json", json.dumps(quotas_snap, ensure_ascii=False, indent=2))
        zf.writestr("recent_alerts.json", scrub_secrets(json.dumps(recent_err_logs, ensure_ascii=False, indent=2)))
        try:
            async with httpx.AsyncClient(timeout=6.0) as cli:
                for svc in ("hub", "platform", "model-gateway", "doc-service", "egress-proxy"):
                    try:
                        lr = await cli.get(
                            f"{GUARDIAN_URL}/logs/core",
                            params={"service": svc, "tail": "200"},
                            headers={"Authorization": f"Bearer {SERVICE_TOKEN}"},
                        )
                        if lr.status_code == 200:
                            zf.writestr(f"logs/core-{svc}.log", scrub_secrets(str(lr.json().get("logs") or "")))
                    except Exception:
                        continue
                for srow in service_store.list():
                    sname = str(srow.get("name") or "").strip().lower()
                    surl = str(srow.get("url") or "").strip()
                    if not sname or is_managed_app_url(surl):
                        continue
                    try:
                        hint = _extract_service_container_hint(surl)
                        sr = await cli.get(
                            f"{GUARDIAN_URL}/logs/service",
                            params={"service": sname, "tail": "200", **({"container_hint": hint} if hint else {})},
                            headers={"Authorization": f"Bearer {SERVICE_TOKEN}"},
                        )
                        if sr.status_code == 200:
                            zf.writestr(f"logs/service-{sname}.log", scrub_secrets(str(sr.json().get("logs") or "")))
                    except Exception:
                        continue
                if target_user:
                    try:
                        ur = await cli.get(
                            f"{GUARDIAN_URL}/logs/instance",
                            params={"username": target_user, "tail": "250"},
                            headers={"Authorization": f"Bearer {SERVICE_TOKEN}"},
                        )
                        if ur.status_code == 200:
                            ud = ur.json()
                            zf.writestr(f"logs/instance-{target_user}.log", scrub_secrets(str(ud.get("logs") or "")))
                            for bname, btxt in (ud.get("boot_logs") or {}).items():
                                zf.writestr(f"logs/instance-{target_user}-{bname}", scrub_secrets(str(btxt or "")))
                    except Exception:
                        pass
        except Exception:
            pass

    audit_store.record(actor, "diagnostics_export", target_user or "cluster", {})
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    fname = f"dsh-diagnostics-{ts}.zip"
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{fname}"', "Cache-Control": "no-store"},
    )


def ops_stop_instance(username: str, request: Request):
    """停掉某用户的全部运行实例（强制下线）。仅平台管理员。"""
    name, err = _require_admin(request)
    if err:
        return err
    user = _hub_user(username)
    if not user:
        return JSONResponse({"error": "no such user"}, status_code=404)
    q_user = urllib.parse.quote(username, safe="")
    servers = user.get("servers") or {}
    stopped = []
    for sname in servers:
        del_path = (
            f"/users/{q_user}/server"
            if sname in ("", "default")
            else f"/users/{q_user}/servers/{urllib.parse.quote(sname, safe='')}"
        )
        try:
            r = _hub_delete(del_path)
        except httpx.HTTPError:
            continue
        if r.status_code in (200, 202, 204):
            stopped.append(sname)
    if stopped:
        audit_store.record(
            name, "instance_stop", username, {"count": len(stopped)}
        )
    return {"stopped": stopped}


def ops_start_instance(username: str, request: Request):
    """管理员为指定成员启动/唤醒个人工作台实例。"""
    name, err = _require_admin(request)
    if err:
        return err
    chk = _check_selectable(username)
    if chk is not None:
        return chk
    if not access_store.is_platform_access_allowed(username):
        return JSONResponse(
            {"error": f"账号 {username} 当前未开通平台准入权限，请先加入准入范围或个人白名单"},
            status_code=403,
        )
    q_user = urllib.parse.quote(username, safe="")
    _unpause_instance_via_guardian(username, reason="admin_start")
    try:
        r = _hub_post(f"/users/{q_user}/server")
        if r.status_code in (404, 405):
            r = _hub_post(f"/users/{q_user}/servers/")
    except httpx.HTTPError:
        return JSONResponse({"error": "无法连接工作台调度服务"}, status_code=503)
    if r.status_code not in (200, 201, 202, 400):
        return JSONResponse({"error": f"启动工作台失败（HTTP {r.status_code}）"}, status_code=502)
    audit_store.record(name, "instance_start", username, {})
    return {"ok": True, "username": username}


def ops_restart_instance(username: str, request: Request):
    """管理员在 /ops 一键重启指定成员的工作台实例（先停旧容器，再异步触发新拉起）。"""
    actor, err = _require_admin(request)
    if err:
        return err
    chk = _check_selectable(username)
    if chk is not None:
        return chk
    if not access_store.is_platform_access_allowed(username):
        return JSONResponse(
            {"error": f"账号 {username} 当前未开通平台准入权限，请先加入准入范围或个人白名单"},
            status_code=403,
        )
    user = _hub_user(username)
    if not user:
        return JSONResponse({"error": "no such user"}, status_code=404)
    q_user = urllib.parse.quote(username, safe="")
    stopped = _stop_and_trigger_respawn(username, user=user, wait_stop_sec=20.0, trigger_spawn=True)
    audit_store.record(actor, "instance_restart", username, {"stopped": len(stopped)})
    return {"ok": True, "username": username, "stopped": stopped, "spawn_url": f"/hub/spawn/{q_user}"}


_AUTOMATION_USERNAME_RE = re.compile(r"^[a-zA-Z0-9._-]{1,64}$")


def _active_keep_alive_usernames() -> list[str]:
    """返回当前未停用且满足平台准入范围的有效常驻保活成员列表。"""
    out: list[str] = []
    for uname in keep_alive_store.list_usernames():
        if _is_instance_account_disabled(uname):
            continue
        if not access_store.is_platform_access_allowed(uname):
            continue
        out.append(uname)
    return out


def _ensure_keep_alive_user(username: str) -> dict:
    """对单个常驻保活成员：向 Hub 续期活跃状态，并在实例未运行且未处于拉起中时自动请求拉起。"""
    uname = str(username or "").strip()
    q_user = urllib.parse.quote(uname, safe="")
    h_user = _hub_user(uname)
    if h_user is None:
        try:
            _hub_post(f"/users/{q_user}")
        except httpx.HTTPError:
            pass
        h_user = _hub_user(uname)

    renewed = False
    try:
        ts = now_iso()
        act_resp = httpx.post(
            f"{HUB_API}/users/{q_user}/activity",
            headers={"Authorization": f"token {SERVICE_TOKEN}"},
            json={"last_activity": ts, "servers": {"": {"last_activity": ts}}},
            timeout=5.0,
        )
        renewed = 200 <= act_resp.status_code < 300
    except httpx.HTTPError:
        renewed = _post_hub_user_activity(uname)

    spawned = False
    if isinstance(h_user, dict):
        srv = (h_user.get("servers") or {}).get("") or {}
        if srv.get("ready"):
            _unpause_instance_via_guardian(uname, reason="keep_alive")
        elif not srv.get("pending"):
            try:
                sp = _hub_post(f"/users/{q_user}/server")
                if sp.status_code in (404, 405):
                    sp = _hub_post(f"/users/{q_user}/servers/")
                spawned = sp.status_code in (200, 201, 202)
            except httpx.HTTPError:
                spawned = False
    return {"username": uname, "renewed": renewed, "spawned": spawned}


def _keep_alive_tick() -> list[dict]:
    """执行一轮常驻保活守护巡检：仅针对未停用且符合平台准入范围的保活账号。"""
    results: list[dict] = []
    for uname in _active_keep_alive_usernames():
        try:
            results.append(_ensure_keep_alive_user(uname))
        except Exception:
            results.append({"username": uname, "renewed": False, "spawned": False})
    return results


def _prewarm_enabled() -> bool:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    return bool(_runtime_quotas().get("prewarm_enabled", True)) and bool(HUB_API and SERVICE_TOKEN and GUARDIAN_URL)


def _prewarm_candidate_usernames(limit: int = 50) -> list[str]:
    """按优先级汇总热实例预热池目标账号：
    (1) keep_alive 常驻保活成员；
    (2) 近期有登录或使用活跃记录的成员（seen_users / action_log）；
    (3) platform-admin 平台管理员；
    (4) 显式准入名单与定向赋权成员。
    严格排除任何已停用或未满足当前 access_policy 准入范围的账号。
    """
    ordered: list[str] = []
    seen: set[str] = set()
    directory = None
    try:
        if HUB_BASE and SERVICE_TOKEN and not os.environ.get("PYTEST_CURRENT_TEST"):
            directory = _users_directory()
        elif callable(_users_directory) and getattr(_users_directory, "__module__", "") != __name__:
            directory = _users_directory()
    except Exception:
        directory = None

    def _push(raw_name: object) -> None:
        u = str(raw_name or "").strip()
        if not u or u in seen or not _AUTOMATION_USERNAME_RE.match(u):
            return
        if isinstance(directory, dict) and u in directory and not directory[u]:
            return
        if _is_instance_account_disabled(u) or not access_store.is_platform_access_allowed(u):
            return
        seen.add(u)
        ordered.append(u)

    # (1) 常驻保活成员优先
    for u in _active_keep_alive_usernames():
        _push(u)

    # (2) 近期登录 / 活跃成员（合并 seen_users 与 action_log 最新活跃时间降序）
    recent_ts: dict[str, str] = {}
    try:
        with engine.connect() as conn:
            insp = sa_inspect(conn)
            if insp.has_table("seen_users"):
                rows_s = conn.execute(
                    text("SELECT username, last_seen FROM seen_users ORDER BY last_seen DESC LIMIT 100")
                ).fetchall()
                for uname, ts in rows_s:
                    cu = str(uname or "").strip()
                    cts = str(ts or "")
                    if cu and cts > recent_ts.get(cu, ""):
                        recent_ts[cu] = cts
            if insp.has_table("action_log"):
                rows_a = conn.execute(
                    text(
                        "SELECT actor, MAX(at) AS latest_at FROM action_log "
                        "WHERE actor <> '' AND actor NOT IN ('system', 'isc-sync') "
                        "AND action IN ('login', 'user_input', 'turn_end', 'instance_start') "
                        "GROUP BY actor ORDER BY latest_at DESC LIMIT 100"
                    )
                ).fetchall()
                for actor, ts in rows_a:
                    cu = str(actor or "").strip()
                    cts = str(ts or "")
                    if cu and cts > recent_ts.get(cu, ""):
                        recent_ts[cu] = cts
    except Exception:
        pass
    for u, _ in sorted(recent_ts.items(), key=lambda kv: kv[1], reverse=True):
        _push(u)

    # (3) 平台管理员（RoleStore platform-admin 及初始 DSH_ADMIN_USER）
    try:
        for r in RoleStore(engine).list():
            if r.get("role") == "platform-admin":
                _push(r.get("username"))
    except Exception:
        pass
    env_admin = str(os.environ.get("DSH_ADMIN_USER") or "").strip()
    if env_admin:
        _push(env_admin)

    # (4) 显式准入白名单与定向赋权成员兜底填充
    try:
        pol = access_store.get_policy()
        for u in (pol.get("usernames") or pol.get("allowed_users") or []):
            _push(u)
    except Exception:
        pass
    try:
        with engine.connect() as conn:
            if sa_inspect(conn).has_table("user_capability_grants"):
                rows_g = conn.execute(
                    text("SELECT DISTINCT username FROM user_capability_grants ORDER BY granted_at DESC LIMIT 64")
                ).fetchall()
                for r in rows_g:
                    _push(r[0])
    except Exception:
        pass
    return ordered[: max(1, min(int(limit or 50), 200))]


def _dispatch_prewarm(usernames: list[str]) -> dict:
    """确保目标账号在 Hub 建档后，交由 guardian 按宿主机内存水位静默预热拉起。"""
    if not usernames or not HUB_API or not SERVICE_TOKEN or not GUARDIAN_URL:
        return {"ok": True, "queued": []}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for u in usernames:
        q_u = urllib.parse.quote(u, safe="")
        req_u = urllib.request.Request(
            f"{HUB_API}/users/{q_u}",
            data=b"{}",
            headers={"Authorization": f"token {SERVICE_TOKEN}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with opener.open(req_u, timeout=4.0):
                pass
        except Exception:
            pass
    rq = _runtime_quotas()
    try:
        max_inst = max(1, int(rq.get("prewarm_max_instances") or 12))
    except (TypeError, ValueError):
        max_inst = 12
    try:
        max_per_worker = max(0, int(rq.get("prewarm_max_per_worker") or 0))
    except (TypeError, ValueError):
        max_per_worker = 0
    try:
        min_mem = float(rq.get("pause_min_free_mem_pct") or 20)
    except (TypeError, ValueError):
        min_mem = 20.0
    payload_obj = {
        "usernames": usernames,
        "max_instances": max_inst,
        "min_free_mem_pct": min_mem,
    }
    if max_per_worker > 0:
        payload_obj["max_per_worker"] = max_per_worker
    payload = json.dumps(payload_obj, ensure_ascii=False).encode("utf-8")
    req_g = urllib.request.Request(
        f"{GUARDIAN_URL}/instances/prewarm",
        data=payload,
        headers={"Authorization": f"Bearer {SERVICE_TOKEN}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with opener.open(req_g, timeout=6.0) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


async def _keep_alive_daemon(stop_event: asyncio.Event) -> None:
    """后台常驻保活与启动热实例预热池守护协程（启动后自动预热准入热池，随后每 60s 巡检保活）。"""
    initial_delay = max(0.05, float(os.environ.get("DSH_KEEP_ALIVE_INITIAL_DELAY_SEC", "5") or 5))
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=initial_delay)
        return
    except asyncio.TimeoutError:
        pass
    prewarm_boot_done = False
    while not stop_event.is_set():
        try:
            await asyncio.to_thread(_keep_alive_tick)
            if not prewarm_boot_done and _prewarm_enabled():
                try:
                    max_inst = max(1, int(_runtime_quotas().get("prewarm_max_instances") or 12))
                except (TypeError, ValueError):
                    max_inst = 12
                cands = await asyncio.to_thread(_prewarm_candidate_usernames, max_inst)
                res_pw = await asyncio.to_thread(_dispatch_prewarm, cands)
                if res_pw.get("ok") or not cands:
                    prewarm_boot_done = True
        except Exception:
            pass
        interval = max(1.0, float(os.environ.get("DSH_KEEP_ALIVE_INTERVAL_SEC", "60") or 60))
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
            return
        except asyncio.TimeoutError:
            continue


def _require_hub_service_token(request: Request) -> JSONResponse | None:
    """校验 Hub / Guardian 内部服务调用令牌（支持 token <tok> 或 Bearer <tok>）。"""
    auth = request.headers.get("authorization", "")
    parts = auth.split(None, 1)
    scheme = parts[0].lower() if parts else ""
    tok = parts[1].strip() if len(parts) == 2 else ""
    if (
        scheme not in ("token", "bearer")
        or not tok
        or not SERVICE_TOKEN
        or not hmac.compare_digest(tok, SERVICE_TOKEN)
    ):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    return None


def _build_spawn_profile_payload(username: str) -> dict:
    """汇总工作台启动加载页所需的实时身份、组织岗位与当前生效能力列表（零硬编码）。"""
    uname = str(username or "").strip()
    pub = build_public_config_payload(engine)
    prof = _user_profile(uname)
    display_name = str(prof.get("display_name") or "").strip() or uname
    raw_org = str(prof.get("dept") or prof.get("company_name") or "").strip()
    org_name = re.sub(r"\s*/\s*", " / ", raw_org) if raw_org else "未配置组织"
    pos = str(prof.get("position") or "").strip()
    duty = str(prof.get("duty") or "").strip()
    if pos and duty and duty not in pos:
        role_label = f"{pos} · {duty}"
    else:
        role_label = pos or duty or ("平台管理员" if _is_admin(uname) else "员工账号")

    presets: list[str] = []
    apps: list[str] = []
    skills: list[str] = []
    plugins: list[str] = []
    mcps: list[str] = []
    seen_presets: set[str] = set()
    seen_apps: set[str] = set()
    seen_skills: set[str] = set()
    seen_plugins: set[str] = set()
    seen_mcps: set[str] = set()

    def _add_unique(bucket: list[str], seen: set[str], raw_title: str) -> None:
        t = str(raw_title or "").strip()
        if t and t not in seen:
            seen.add(t)
            bucket.append(t)

    try:
        items = catalog_store.list_authorized_for_user(uname, include_apps=True)
    except Exception:
        items = []

    def _preset_sort_key(row: dict):
        spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
        if row.get("item") == "preset-standard" or spec.get("systemAgent"):
            tier = 0
        elif row.get("source") == "builtin":
            tier = 1
        elif row.get("category") == "app":
            tier = 2
        else:
            tier = 3
        return (tier, int(spec.get("order") or 50), str(row.get("title") or row.get("item") or ""))

    enabled_presets = [
        r for r in items
        if r and r.get("enabled") and (r.get("category") == "preset" or r.get("kind") == "preset")
    ]
    enabled_presets.sort(key=_preset_sort_key)
    for r in enabled_presets:
        _add_unique(presets, seen_presets, r.get("title") or r.get("item") or "")

    for r in items:
        if not r or not r.get("enabled"):
            continue
        cat = str(r.get("category") or "").strip()
        title = str(r.get("title") or r.get("item") or "").strip()
        if cat == "app":
            _add_unique(apps, seen_apps, title)
            spec = r.get("spec") if isinstance(r.get("spec"), dict) else {}
            if isinstance(spec.get("digital_employee"), dict) and spec["digital_employee"].get("title"):
                _add_unique(presets, seen_presets, spec["digital_employee"]["title"])
        elif cat == "skill":
            _add_unique(skills, seen_skills, title)
        elif cat == "plugin":
            _add_unique(plugins, seen_plugins, title)
        elif cat == "mcp":
            _add_unique(mcps, seen_mcps, title)

    try:
        for w in catalog_store.list_workshop_items(username=uname):
            if not w or not w.get("enabled", True):
                continue
            wkind = str(w.get("kind") or "").strip()
            wtitle = str(w.get("title") or w.get("slug") or "").strip()
            if wkind == "preset":
                _add_unique(presets, seen_presets, wtitle)
            elif wkind == "skill":
                _add_unique(skills, seen_skills, wtitle)
            elif wkind == "mcp":
                _add_unique(mcps, seen_mcps, wtitle)
    except Exception:
        pass

    return {
        "ok": True,
        "product_name": pub["product_name"],
        "login_notice": pub.get("login_notice") or "",
        "username": uname,
        "display_name": display_name,
        "org_name": org_name,
        "role_label": role_label,
        "presets": presets,
        "apps": apps,
        "skills": skills,
        "plugins": plugins,
        "mcps": mcps,
    }


def api_me_spawn_profile(request: Request):
    """认证用户本人查询实例启动页实时身份与能力清单。"""
    name, source = _identify(request)
    if not name or source not in ("browser", "instance"):
        return JSONResponse({"error": "login required"}, status_code=401)
    if _is_instance_account_disabled(name):
        return JSONResponse({"error": "account disabled"}, status_code=401)
    if not access_store.is_platform_access_allowed(name):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    return _build_spawn_profile_payload(name)


def api_internal_spawn_profile(username: str, request: Request):
    """供 JupyterHub 在 /hub/spawn-pending 阶段代已认证登录用户拉取实时身份与能力清单（仅服务令牌可调）。"""
    err = _require_hub_service_token(request)
    if err is not None:
        return err
    uname = str(username or "").strip()
    if not uname or not _AUTOMATION_USERNAME_RE.fullmatch(uname):
        return JSONResponse({"error": "invalid username"}, status_code=400)
    if _is_instance_account_disabled(uname) or not access_store.is_platform_access_allowed(uname):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    return _build_spawn_profile_payload(uname)


async def api_instance_schedule_state(request: Request):
    """接收用户容器内 dsh-web-activity.mjs 上报的定时任务快照与最近人工交互时间。"""
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("token "):
        return JSONResponse({"error": "instance token required"}, status_code=401)
    parts = auth.split(None, 1)
    raw_tok = parts[1].strip() if len(parts) == 2 else ""
    if not raw_tok:
        return JSONResponse({"error": "invalid token"}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "bad json"}, status_code=400)

    def _auth_and_upsert() -> tuple[dict | None, JSONResponse | None]:
        name = _resolve_request_token_user(request, raw_tok)
        if not name:
            return None, JSONResponse({"error": "invalid token"}, status_code=401)
        if _is_instance_account_disabled(name):
            return None, JSONResponse({"error": "account disabled"}, status_code=401)
        if not access_store.is_platform_access_allowed(name):
            return None, JSONResponse({"error": "forbidden"}, status_code=403)
        return schedule_wake_store.upsert_instance_state(name, body), None

    state, err_resp = await asyncio.to_thread(_auth_and_upsert)
    if err_resp is not None:
        return err_resp
    return {"ok": True, "state": state}


def _list_hub_users() -> list[dict]:
    """查询 JupyterHub 当前用户列表；Hub 暂不可达时返回空列表。"""
    try:
        r = _hub_get("/users")
        if r.status_code != 200:
            return []
        data = r.json() or []
        return [u for u in data if isinstance(u, dict)]
    except Exception:
        return []


def _schedule_allowed_user(uname: str) -> bool:
    return not _is_instance_account_disabled(uname) and access_store.is_platform_access_allowed(uname)


def api_internal_schedule_plan(request: Request):
    """供 Hub guardian 轮询计算：待按时唤醒的休眠用户、任务完成待关闭的唤醒实例及受保护实例名单。"""
    err = _require_hub_service_token(request)
    if err is not None:
        return err
    raw_running = request.query_params.get("running")
    raw_pending = request.query_params.get("pending")
    running_set: set[str] = set()
    pending_set: set[str] = set()
    if raw_running is not None or raw_pending is not None:
        running_set = {u.strip() for u in str(raw_running or "").split(",") if u.strip()}
        pending_set = {u.strip() for u in str(raw_pending or "").split(",") if u.strip()}
    else:
        for hu in _list_hub_users():
            uname = str(hu.get("name") or "").strip()
            if not uname:
                continue
            srv = (hu.get("servers") or {}).get("") or {}
            if srv.get("ready"):
                running_set.add(uname)
            if srv.get("pending"):
                pending_set.add(uname)

    plan = compute_schedule_plan(
        schedule_wake_store.list_all(),
        running_users=running_set,
        pending_users=pending_set,
        keep_alive_users=set(_active_keep_alive_usernames()),
        allowed_fn=_schedule_allowed_user,
    )
    return {"ok": True, **plan, "ts": now_iso()}


async def api_internal_schedule_wake_ack(request: Request):
    """接收 Hub guardian 唤醒或自动关闭定时任务实例的回执并记录审计日志。"""
    err = _require_hub_service_token(request)
    if err is not None:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "bad json"}, status_code=400)
    uname = str(body.get("username") or "").strip()
    action = str(body.get("action") or "").strip().lower()
    if not uname or not _AUTOMATION_USERNAME_RE.fullmatch(uname):
        return JSONResponse({"error": "invalid username"}, status_code=400)
    if action == "woke":
        schedule_wake_store.mark_woken(uname, now_iso_str=now_iso(), reason="scheduled_task")
        audit_store.record("system-scheduler", "schedule_instance_wake", uname, {"reason": "scheduled_task"})
    elif action == "stopped":
        schedule_wake_store.clear_woken(uname)
        audit_store.record("system-scheduler", "schedule_instance_autostop", uname, {"reason": "post_schedule_idle"})
    else:
        return JSONResponse({"error": "invalid action"}, status_code=400)
    return {"ok": True, "username": uname, "action": action}


def api_internal_keep_alive(request: Request):
    """供 Hub idle-culler 内部读取当前生效的常驻保活与定时任务保护用户名单（仅服务令牌可调）。"""
    err = _require_hub_service_token(request)
    if err is not None:
        return err
    base_users = _active_keep_alive_usernames()
    sched_plan = compute_schedule_plan(
        schedule_wake_store.list_all(),
        keep_alive_users=set(base_users),
        allowed_fn=_schedule_allowed_user,
    )
    merged = list(dict.fromkeys([*base_users, *sched_plan.get("protected_users", [])]))
    return {"ok": True, "usernames": merged}


def api_internal_prewarm_candidates(request: Request):
    """供 Hub guardian 定时维持热实例池读取优先预热候选名单（仅服务令牌可调，上限 50，严禁含未授权或停用账号）。"""
    err = _require_hub_service_token(request)
    if err is not None:
        return err
    if not bool(_runtime_quotas().get("prewarm_enabled", True)):
        return {"ok": True, "usernames": []}
    raw_lim = request.query_params.get("limit", "50")
    try:
        cap = max(1, min(int(raw_lim), 50))
    except (TypeError, ValueError):
        cap = 50
    return {"ok": True, "usernames": _prewarm_candidate_usernames(cap)}


def ops_list_keep_alive(request: Request):
    _, err = _require_admin(request)
    if err:
        return err
    return {
        "ok": True,
        "usernames": keep_alive_store.list_usernames(),
        "active_usernames": _active_keep_alive_usernames(),
    }


async def ops_trigger_prewarm(request: Request):
    """管理员按需触发热实例预热池（或预检当前优先预热候选名单）。"""
    actor, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    try:
        default_pw_max = int(_runtime_quotas().get("prewarm_max_instances") or 12)
        max_inst = max(1, min(200, int(body.get("max_instances") or default_pw_max)))
    except (TypeError, ValueError):
        max_inst = 12
    cands = _prewarm_candidate_usernames(max_inst)
    if body.get("dry_run"):
        return {"ok": True, "candidates": cands, "max_instances": max_inst}
    res_pw = await asyncio.to_thread(_dispatch_prewarm, cands)
    audit_store.record(
        actor,
        "instance_prewarm_trigger",
        "pool",
        {
            "candidate_count": len(cands),
            "candidates_csv": ",".join(cands)[:300],
            "ok": bool(res_pw.get("ok", True)),
        },
    )
    return {"ok": bool(res_pw.get("ok", True)), "candidates": cands, **res_pw}


async def ops_set_keep_alive(username: str, request: Request):
    actor, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    target = str(username or "").strip()
    if not _AUTOMATION_USERNAME_RE.match(target):
        return JSONResponse({"error": f"非法的用户名格式: {username}"}, status_code=400)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, status_code=400)
    if not isinstance(body, dict) or "keep_alive" not in body:
        return JSONResponse({"error": "keep_alive (bool) required"}, status_code=400)
    keep_alive = bool(body.get("keep_alive"))

    def _apply_keep_alive() -> tuple[dict | None, JSONResponse | None]:
        directory = _users_directory()
        from app.foundation import directory_snapshot

        snap_map = {
            u["username"]: bool(u.get("enabled", True))
            for u in (directory_snapshot(engine).get("users") or [])
            if u.get("username")
        }
        currently_listed = keep_alive_store.is_keep_alive(target)
        known_user = (
            currently_listed
            or (directory is not None and target in directory)
            or (target in snap_map)
            or (_hub_user(target) is not None)
        )
        if not known_user:
            return None, JSONResponse({"error": f"no such user: {target}"}, status_code=404)

        if keep_alive:
            if (
                _is_instance_account_disabled(target)
                or (directory is not None and target in directory and not directory[target])
                or (target in snap_map and not snap_map[target])
            ):
                return None, JSONResponse({"error": f"user disabled: {target}"}, status_code=409)
            if not access_store.is_platform_access_allowed(target):
                return None, JSONResponse(
                    {"error": f"账号 {target} 当前未开通平台准入权限，请先纳入准入范围后再开启常驻保活", "code": "not_authorized"},
                    status_code=403,
                )

        updated = keep_alive_store.set_user(actor, target, keep_alive)
        return updated, None

    updated, ka_err = await asyncio.to_thread(_apply_keep_alive)
    if ka_err is not None:
        return ka_err
    audit_store.record(
        actor,
        "instance_keep_alive_update",
        target,
        {"keep_alive": keep_alive},
    )
    if keep_alive:
        try:
            await asyncio.to_thread(_ensure_keep_alive_user, target)
        except Exception:
            pass
    return {
        "ok": True,
        "username": target,
        "keep_alive": keep_alive,
        "usernames": updated,
    }


async def api_automation_trigger(request: Request):
    """受控外部自动化唤醒、任务投递与会话续跑入口（支持主令牌与独立 ak-... 密钥恒定时间鉴权）。"""
    auth = request.headers.get("authorization", "")
    parts = auth.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return JSONResponse({"error": "Bearer token required"}, status_code=401)
    provided_token = parts[1].strip()
    if not provided_token:
        return JSONResponse({"error": "invalid bearer token"}, status_code=403)

    is_master = bool(SERVICE_TOKEN and hmac.compare_digest(provided_token, SERVICE_TOKEN))
    matched_key = (
        None
        if is_master
        else await asyncio.to_thread(
            automation_key_store.verify_and_touch, provided_token, service_id="automation"
        )
    )
    if not is_master and matched_key is None:
        return JSONResponse({"error": "invalid bearer token"}, status_code=403)
    if not is_master and matched_key.get("_rate_limited_reason"):
        return JSONResponse(
            {
                "error": str(matched_key["_rate_limited_reason"]),
                "code": str(matched_key.get("_rate_limited_code") or "rate_limited"),
            },
            status_code=429,
        )
    if not is_master and not AutomationKeyStore.allows_scope(matched_key, "automation"):
        return JSONResponse(
            {
                "error": f"当前接入密钥「{matched_key['name']}」未开通 'automation' 自动唤醒权限",
                "code": "scope_denied",
            },
            status_code=403,
        )
    caller_label = "master-token" if is_master else f"key:{matched_key['name']}"
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)
    target_uname = str(body.get("username") or "").strip()
    if not is_master and target_uname and not AutomationKeyStore.allows_subject(matched_key, target_uname):
        return JSONResponse(
            {
                "error": f"当前接入密钥「{matched_key['name']}」未被授权代理操作员工 '{target_uname}'",
                "code": "subject_denied",
            },
            status_code=403,
        )
    return await _execute_automation_trigger(request, body, caller_label)


async def _execute_automation_trigger(_request: Request | None, body: dict, caller_label: str):
    """共享外部自动化唤醒、任务投递与会话续跑执行内核（供 /api/automation/trigger 与开放网关共用）。"""
    username = str(body.get("username") or "").strip()
    if not _AUTOMATION_USERNAME_RE.match(username):
        return JSONResponse({"error": f"非法的用户名格式: {username}"}, status_code=400)

    prompt = str(body.get("prompt") or "").strip()
    raw_preset = body.get("preset_id")
    preset_id = str(raw_preset).strip() if raw_preset is not None and str(raw_preset).strip() else None
    raw_sid = body.get("session_id")
    session_id = str(raw_sid).strip() if raw_sid is not None and str(raw_sid).strip() else None
    if session_id and not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", session_id):
        return JSONResponse({"error": "非法的 session_id 格式"}, status_code=400)
    wait = bool(body.get("wait", False))
    raw_timeout = body.get("timeout_sec", 180)
    try:
        timeout_sec = max(15, min(600, int(180 if raw_timeout is None or raw_timeout == "" else raw_timeout)))
    except (TypeError, ValueError):
        return JSONResponse({"error": "timeout_sec 必须为 15~600 之间的整数"}, status_code=400)

    directory = await asyncio.to_thread(_users_directory)
    from app.foundation import directory_snapshot

    snap_map = {
        u["username"]: bool(u.get("enabled", True))
        for u in (directory_snapshot(engine).get("users") or [])
        if u.get("username")
    }
    h_user = await asyncio.to_thread(_hub_user, username)
    user_exists = (
        (directory is not None and username in directory)
        or (username in snap_map)
        or (h_user is not None)
    )
    if not user_exists:
        return JSONResponse(
            {"error": f"账号不存在或未授权唤醒: {username}", "code": "user_not_found"},
            status_code=403,
        )
    if (
        _is_instance_account_disabled(username)
        or (directory is not None and username in directory and not directory[username])
        or (username in snap_map and not snap_map[username])
    ):
        return JSONResponse(
            {"error": f"账号已停用，拒绝唤醒: {username}", "code": "account_disabled"},
            status_code=403,
        )
    if not access_store.is_platform_access_allowed(username):
        return JSONResponse(
            {"error": f"账号未纳入平台准入范围，拒绝唤醒: {username}", "code": "not_authorized"},
            status_code=403,
        )

    q_user = urllib.parse.quote(username, safe="")
    if h_user is None:
        try:
            await asyncio.to_thread(_hub_post, f"/users/{q_user}")
        except httpx.HTTPError:
            pass
        h_user = await asyncio.to_thread(_hub_user, username)

    srv = ((h_user or {}).get("servers") or {}).get("") or {}
    spawned = False
    if not srv.get("ready"):
        spawned = True
        if not srv.get("pending"):
            try:
                sp = await asyncio.to_thread(_hub_post, f"/users/{q_user}/server")
                if sp.status_code in (404, 405):
                    sp = await asyncio.to_thread(_hub_post, f"/users/{q_user}/servers/")
            except httpx.HTTPError as exc:
                return JSONResponse({"error": f"连接 Hub 发起实例唤醒失败: {exc}"}, status_code=503)
            if sp.status_code not in (200, 201, 202, 400):
                return JSONResponse(
                    {"error": f"Hub 拒绝拉起实例（HTTP {sp.status_code}）"},
                    status_code=502,
                )

        spawn_timeout = max(1.0, float(os.environ.get("DSH_AUTOMATION_SPAWN_TIMEOUT_SEC", "90") or 90))
        poll_interval = max(0.05, float(os.environ.get("DSH_AUTOMATION_POLL_INTERVAL_SEC", "1.0") or 1.0))
        deadline = time.monotonic() + spawn_timeout
        is_ready = False
        while time.monotonic() < deadline:
            cur_u = await asyncio.to_thread(_hub_user, username)
            cur_srv = ((cur_u or {}).get("servers") or {}).get("") or {}
            if cur_srv.get("ready") is True:
                is_ready = True
                break
            await asyncio.sleep(poll_interval)
        if not is_ready:
            audit_store.record(
                "automation",
                "automation_trigger",
                username,
                {"spawned": spawned, "ready": False, "error": "spawn_timeout"},
                preset_id=preset_id or "",
                is_error=True,
            )
            return JSONResponse(
                {"error": f"等待用户 {username} 实例就绪超时（{int(spawn_timeout)}s）", "code": "spawn_timeout"},
                status_code=504,
            )

    await asyncio.to_thread(_unpause_instance_via_guardian, username, reason="automation")
    await asyncio.to_thread(_post_hub_user_activity, username)

    task_res = None
    if prompt:
        try:
            async with httpx.AsyncClient(timeout=max(15.0, float(timeout_sec) + 10.0)) as gcli:
                gr = await gcli.post(
                    f"{GUARDIAN_URL}/instances/run-task",
                    headers={"Authorization": f"Bearer {SERVICE_TOKEN}"},
                    json={
                        "username": username,
                        "prompt": prompt,
                        "preset_id": preset_id,
                        **({"session_id": session_id} if session_id else {}),
                        "wait": wait,
                        "timeout_sec": timeout_sec,
                    },
                )
        except httpx.HTTPError as exc:
            audit_store.record(
                "automation",
                "automation_trigger",
                username,
                {"spawned": spawned, "ready": True, "has_prompt": True, "wait": wait, "error": str(exc)[:200]},
                preset_id=preset_id or "",
                is_error=True,
            )
            return JSONResponse({"error": f"连接容器执行守护服务失败: {exc}"}, status_code=502)

        if gr.status_code >= 400:
            err_msg = (
                gr.json().get("error")
                if (gr.headers.get("content-type") or "").startswith("application/json")
                else gr.text[:240]
            ) or f"HTTP {gr.status_code}"
            audit_store.record(
                "automation",
                "automation_trigger",
                username,
                {"spawned": spawned, "ready": True, "has_prompt": True, "wait": wait, "error": str(err_msg)[:200]},
                preset_id=preset_id or "",
                is_error=True,
            )
            return JSONResponse(
                {"error": f"执行自动化任务失败: {err_msg}"},
                status_code=502 if gr.status_code >= 500 else gr.status_code,
            )
        task_res = gr.json()

    resolved_sid = (task_res.get("session_id") if isinstance(task_res, dict) else None) or session_id or ""
    audit_store.record(
        "automation",
        "automation_trigger",
        username,
        {
            "spawned": spawned,
            "ready": True,
            "has_prompt": bool(prompt),
            "prompt_len": len(prompt),
            "wait": wait,
            "caller": caller_label,
            "resumed": bool(session_id),
        },
        session_id=resolved_sid,
        preset_id=preset_id or "",
    )
    return {
        "ok": True,
        "username": username,
        "spawned": spawned,
        "ready": True,
        "session_id": resolved_sid or None,
        "task": task_res,
    }


def ops_list_automation_keys(request: Request):
    _, err = _require_admin(request)
    if err:
        return err
    return {
        "ok": True,
        "public_origin": PUBLIC_ORIGIN,
        "endpoint": f"{PUBLIC_ORIGIN}/services/platform/api/automation/trigger",
        "open_gateway_base": f"{PUBLIC_ORIGIN}/services/platform/api/open/v1",
        "available_scopes": [d["id"] for d in open_capability_registry.list_definitions()],
        "items": automation_key_store.list_keys(),
    }


async def ops_create_automation_key(request: Request):
    actor, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
    name = str((body or {}).get("name") or "").strip() if isinstance(body, dict) else ""
    raw_scopes = body.get("scopes") if isinstance(body, dict) and "scopes" in body else None
    raw_subjects = body.get("subjects") if isinstance(body, dict) and "subjects" in body else None
    rpm_lim = body.get("rpm_limit") if isinstance(body, dict) and "rpm_limit" in body else None
    day_lim = body.get("daily_limit") if isinstance(body, dict) and "daily_limit" in body else (body.get("daily_token_limit") if isinstance(body, dict) and "daily_token_limit" in body else None)
    try:
        item, raw_token = automation_key_store.create_key(
            actor,
            name,
            scopes=raw_scopes,
            subjects=raw_subjects,
            rpm_limit=rpm_lim,
            daily_limit=day_lim,
        )
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    audit_store.record(
        actor,
        "automation_key_create",
        item["name"],
        {
            "key_id": item["id"],
            "prefix": item["prefix"],
            "scopes_cnt": len(item["scopes"]),
            "subjects_cnt": len(item.get("subjects") or []),
            "rpm_limit": item.get("rpm_limit", 0),
            "daily_limit": item.get("daily_limit", 0),
        },
    )
    return {"ok": True, "item": item, "api_key": raw_token}


async def ops_update_automation_key(key_id: str, request: Request):
    actor, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)
    rpm_lim = body.get("rpm_limit") if "rpm_limit" in body else None
    day_lim = body.get("daily_limit") if "daily_limit" in body else (body.get("daily_token_limit") if "daily_token_limit" in body else None)
    try:
        updated = automation_key_store.update_key(
            actor,
            key_id,
            scopes=body.get("scopes") if "scopes" in body else None,
            subjects=body.get("subjects") if "subjects" in body else None,
            name=body.get("name") if "name" in body else None,
            rpm_limit=rpm_lim,
            daily_limit=day_lim,
        )
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    if updated is None:
        return JSONResponse({"error": "未找到该接入密钥"}, status_code=404)
    audit_store.record(
        actor,
        "automation_key_update",
        updated["name"],
        {
            "key_id": updated["id"],
            "scopes_cnt": len(updated["scopes"]),
            "subjects_cnt": len(updated.get("subjects") or []),
            "rpm_limit": updated.get("rpm_limit", 0),
            "daily_limit": updated.get("daily_limit", 0),
        },
    )
    return {"ok": True, "item": updated}


def ops_revoke_automation_key(key_id: str, request: Request):
    actor, err = _require_admin(request)
    if err:
        return err
    removed = automation_key_store.revoke_key(actor, key_id)
    if removed is None:
        return JSONResponse({"error": "未找到该自动化接入密钥"}, status_code=404)
    audit_store.record(
        actor,
        "automation_key_revoke",
        removed["name"],
        {"key_id": removed["id"], "prefix": removed["prefix"]},
    )
    return {"ok": True, "revoked": removed}


def _load_migration_tool_module():
    import importlib.util
    from pathlib import Path

    candidates = [
        Path("/app/migration-tool.py"),
        Path(__file__).resolve().parents[2] / "migration-tool.py",
    ]
    for p in candidates:
        if p.is_file():
            spec = importlib.util.spec_from_file_location("dsh_migration_tool", p)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                return mod
    raise RuntimeError("未找到 migration-tool.py 备份模块")


async def ops_export_backup(request: Request):
    actor, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    import datetime as _dt
    import tempfile
    from pathlib import Path

    def _build_archive() -> tuple[bytes, dict]:
        mod = _load_migration_tool_module()
        with tempfile.TemporaryDirectory(prefix="dsh-ops-backup-") as td:
            out_tar = Path(td) / "dsh-logical-backup.tar.gz"
            manifest = mod.export_migration(
                out_tar, sa_engine=engine, skip_volumes=True, exclude_media=True
            )
            return out_tar.read_bytes(), manifest

    try:
        tar_bytes, manifest = await asyncio.to_thread(_build_archive)
    except Exception as exc:
        return JSONResponse({"error": f"生成逻辑备份归档失败: {exc}"}, status_code=500)

    sh_tz = _dt.timezone(_dt.timedelta(hours=8))
    stamp = _dt.datetime.now(sh_tz).strftime("%Y%m%d-%H%M%S")
    fname = f"dsh-platform-backup-{stamp}.tar.gz"
    total_rows = sum(int(v or 0) for v in (manifest.get("tables") or {}).values())
    audit_store.record(
        actor,
        "backup_export",
        fname,
        {"tables": len(manifest.get("tables") or {}), "rows": total_rows, "size_bytes": len(tar_bytes)},
    )
    return Response(
        content=tar_bytes,
        media_type="application/gzip",
        headers={
            "Content-Disposition": f'attachment; filename="{fname}"',
            "Cache-Control": "no-store",
        },
    )


def _probe(url: str, timeout: float = 3.0):
    """健康探测：能拿到 <500 的 HTTP 响应就算活着。"""
    import time as _time

    start = _time.monotonic()
    try:
        r = httpx.get(url, timeout=timeout)
        ms = int((_time.monotonic() - start) * 1000)
        return {"ok": r.status_code < 500, "ms": ms, "detail": r.status_code}
    except httpx.HTTPError as exc:
        ms = int((_time.monotonic() - start) * 1000)
        return {"ok": False, "ms": ms, "detail": str(exc)[:80]}


def _collect_health_snapshot() -> dict:
    """采集底座各核心服务可达性聚合（供 ops_health 与部署快照引擎同源复用）。"""
    checks: list[tuple[str, str | None, bool]] = [
        ("platform", "self", False),
        ("platform-db", None, False),
        ("hub", f"{HUB_API}/", False),
    ]
    from app.foundation import ServiceStore

    for svc in ServiceStore(engine).list():
        checks.append((svc["name"], svc["url"].rstrip("/") + svc["healthz"], False))
    checks.append((
        "model-gateway",
        os.environ.get("DSH_MODEL_GATEWAY_URL", "http://model-gateway:4000")
        .rstrip("/") + "/health/liveliness",
        False,
    ))
    checks.append((
        "verdaccio",
        os.environ.get("DSH_NPM_REGISTRY", "http://verdaccio:4873")
        .rstrip("/") + "/-/verdaccio/data/packages",
        False,
    ))
    checks.append((
        "pypi",
        os.environ.get("DSH_PYPI_PUBLIC_URL", "http://pypi:8080")
        .rstrip("/") + "/healthz",
        False,
    ))
    checks.append((
        "egress-proxy",
        os.environ.get("DSH_EGRESS_PROXY_HEALTH_URL", "http://egress-proxy:3128/healthz"),
        True,
    ))
    doc_defn = open_capability_registry.get_definition("doc")
    doc_urls = [str(u).strip().rstrip("/") for u in ((doc_defn or {}).get("urls") or []) if str(u or "").strip()]
    doc_check_idx = len(checks)
    checks.append((
        "doc-service",
        (doc_urls[0] + "/healthz") if len(doc_urls) == 1 else (None if not doc_urls else "__multi_doc__"),
        True,
    ))
    if os.environ.get("DSH_IDP", "").strip().lower() == "isc":
        isc_base = os.environ.get("DSH_ISC_BASE", "").rstrip("/")
        checks.append((
            "isc",
            f"{isc_base}/isc_sso/login" if isc_base else None,
            False,
        ))

    from concurrent.futures import ThreadPoolExecutor

    services: list[dict | None] = [None] * len(checks)
    http_tasks: list[tuple[int, str, str, bool]] = []
    multi_doc_urls: list[str] = doc_urls if len(doc_urls) > 1 else []
    for idx, (svc, url, is_opt) in enumerate(checks):
        if svc == "platform":
            services[idx] = {"name": svc, "ok": True, "ms": 0, "detail": "self", "optional": False}
        elif svc == "platform-db":
            import time as _time

            start = _time.monotonic()
            try:
                with engine.connect() as conn:
                    conn.execute(text("SELECT 1"))
                services[idx] = {
                    "name": svc, "ok": True,
                    "ms": int((_time.monotonic() - start) * 1000),
                    "detail": 200,
                    "optional": False,
                }
            except Exception as exc:
                services[idx] = {
                    "name": svc, "ok": False,
                    "ms": int((_time.monotonic() - start) * 1000),
                    "detail": str(exc)[:80],
                    "optional": False,
                }
        elif url == "__multi_doc__":
            continue
        elif not url:
            services[idx] = {"name": svc, "ok": False, "ms": 0, "detail": "未配置", "optional": is_opt}
        else:
            http_tasks.append((idx, svc, url, is_opt))

    if http_tasks or multi_doc_urls:
        def _run_probe(item: tuple[int, str, str, bool]):
            i, s_name, u_str, opt_flag = item
            probed = _probe(u_str, timeout=1.5 if opt_flag else 3.0)
            return i, {"name": s_name, **probed, "optional": opt_flag}

        def _run_doc_node(u_base: str) -> dict:
            probed = _probe(f"{u_base}/healthz", timeout=1.5)
            return {"url": u_base, **probed}

        total_jobs = len(http_tasks) + len(multi_doc_urls)
        with ThreadPoolExecutor(max_workers=min(8, max(1, total_jobs))) as pool:
            futs_std = [pool.submit(_run_probe, item) for item in http_tasks]
            futs_doc = [pool.submit(_run_doc_node, u_base) for u_base in multi_doc_urls]
            for fut in futs_std:
                i, res_item = fut.result()
                services[i] = res_item
            if futs_doc:
                node_rows = [fut.result() for fut in futs_doc]
                healthy_cnt = sum(1 for row in node_rows if row.get("ok"))
                max_ms = max((int(row.get("ms") or 0) for row in node_rows), default=0)
                services[doc_check_idx] = {
                    "name": "doc-service",
                    "ok": healthy_cnt > 0,
                    "ms": max_ms,
                    "detail": f"{healthy_cnt}/{len(node_rows)} 节点在线",
                    "healthy_nodes": healthy_cnt,
                    "total_nodes": len(node_rows),
                    "nodes": node_rows,
                    "optional": True,
                }

    out_services = [s for s in services if s is not None]
    builtin_titles = {
        "platform": "平台治理服务",
        "platform-db": "平台数据库",
        "hub": "工作台调度中心",
        "model-gateway": "大模型网关",
        "verdaccio": "内部能力制品库",
        "pypi": "内网软件源",
        "egress-proxy": "联网受控代理",
        "doc-service": "公共离线文档服务",
        "isc": "统一身份认证",
    }
    titles = {
        **builtin_titles,
        **{s["name"]: s.get("title") or "" for s in ServiceStore(engine).list() if s.get("title")},
    }
    for s in out_services:
        s["title"] = titles.get(s["name"], "")
    return {"services": out_services, "ops_alerts": _collect_ops_alerts()}


def ops_health(request: Request):
    """集成状态健康墙：底座各服务的可达性聚合。仅平台管理员。"""
    _name, err = _require_admin(request)
    if err:
        return err
    return _collect_health_snapshot()


# ---- 模型网关运营：极速模式（dsh-fast，默认关思考、PTC 按需开启）与思考模式（dsh-default）两档路由池 ----

_LITELLM = os.environ.get(
    "DSH_MODEL_GATEWAY_URL", "http://model-gateway:4000").rstrip("/")
_LITELLM_KEY = os.environ.get("LITELLM_MASTER_KEY", "")

_DEFAULT_MODEL_TIERS = [
    {
        "id": "dsh-fast",
        "name": "渝电小信 · 极速模式",
        "fallbackTier": "dsh-default",
        "reasoning_effort": "none",
        "contextWindow": 128000,
    },
    {
        "id": "dsh-default",
        "name": "渝电小信 · 思考模式",
        "default": "intranet-chat",
        "reasoning_effort": "medium",
        "contextWindow": 200000,
    },
    {
        "id": "dsh-memory",
        "name": "渝电小信 · 记忆模型",
        "short_name": "记忆",
        "description": "后台异步跨会话记忆提取与整合专用档位（不出现在员工对话开关，未单独绑定节点时自动复用极速模式）",
        "fallbackTier": "dsh-fast",
        "reasoning_effort": "none",
        "visible_in_chat": False,
        "ptc_enabled": False,
        "contextWindow": 128000,
    },
]

_normalize_model_api_base = normalize_model_api_base


def _tier_defs() -> list[dict]:
    return load_dynamic_tier_defs(
        engine,
        default_seed_tiers=_DEFAULT_MODEL_TIERS,
        env_tiers_json=os.environ.get("DSH_MODEL_TIERS") or "[]",
        default_env_model=(os.environ.get("DSH_DEFAULT_MODEL") or "dsh-fast").strip() or "dsh-fast",
        pool_map=_pool(),
    )


def _primary_model_id() -> str:
    defs = _tier_defs()
    enabled = [t for t in defs if t.get("enabled", True)] or defs
    for t in enabled:
        if t["id"] == "dsh-default":
            return "dsh-default"
    for t in enabled:
        if t.get("is_default"):
            return t["id"]
    return enabled[0]["id"]


def _default_chat_model_id() -> str:
    default_id, _, _ = build_public_chat_model_tiers(_tier_defs())
    return default_id


def _merge_model_headers(raw_headers, prev_headers: dict | None = None) -> dict[str, str]:
    """合并上游模型节点自定义鉴权/路由 Header 字典：对 ****** 掩码占位自动继承已存密文。"""
    prev = prev_headers if isinstance(prev_headers, dict) else {}
    incoming = raw_headers if isinstance(raw_headers, dict) else {}
    clean: dict[str, str] = {}
    for k, v in incoming.items():
        ck = str(k or "").strip()[:80]
        if not ck or any(ch in ck for ch in ("\r", "\n", ":")):
            continue
        sv = str(v if v is not None else "")[:512]
        if any(ch in sv for ch in ("\r", "\n")):
            continue
        if sv in ("******", "") and ck in prev:
            clean[ck] = str(prev[ck])[:512]
        elif sv and sv != "******":
            clean[ck] = sv
    return clean


def _mask_model_headers(headers) -> dict[str, str]:
    if not isinstance(headers, dict):
        return {}
    return {str(k): "******" for k in headers if str(k).strip()}


def _env_seed_models() -> dict[str, dict]:
    """解析部署环境变量 LLM_MODELS 提供的初始种子模型节点。"""
    from app.model_orchestrator import parse_pool_records

    return {str(m["id"]).strip(): m for m in parse_pool_records(os.environ.get("LLM_MODELS"))}


def _pool_raw_records() -> list[dict]:
    from app.foundation import ConfigStore
    from app.model_orchestrator import parse_pool_records

    return parse_pool_records(ConfigStore(engine).get_all().get("model_pool"))


def _pool() -> dict:
    """池 = 部署侧 LLM_MODELS 初始种子（支持在线编辑覆盖与墓碑删除） + 运营台加的模型节点。"""
    from app.foundation import ConfigStore
    from app.model_orchestrator import merge_env_and_stored_pool

    return merge_env_and_stored_pool(
        os.environ.get("LLM_MODELS"),
        ConfigStore(engine).get_all().get("model_pool"),
    )


def _tier_routes() -> dict[str, list[str]]:
    """读取各逻辑模型档位显式绑定的 1~N 个上游节点列表（支持多节点加权负载均衡）。"""
    pool_map = _pool()
    routes: dict[str, list[str]] = {}
    for t in _tier_defs():
        tid = t["id"]
        nodes = [
            str(n.get("id") or "").strip()
            for n in (t.get("nodes") or [])
            if isinstance(n, dict) and str(n.get("id") or "").strip() in pool_map
        ]
        dedup: list[str] = []
        for nid in nodes:
            if nid not in dedup:
                dedup.append(nid)
        routes[tid] = dedup
    return routes


def _effective_tier_routes() -> tuple[dict[str, list[str]], dict[str, str]]:
    """计算各启用逻辑模型档位实际生效的节点列表（未单独配节点时沿 fallbackTier 多跳无环回退，再回退主池）。"""
    defs = _tier_defs()
    by_id = {t["id"]: t for t in defs}
    explicit = _tier_routes()
    primary_id = _primary_model_id()
    first = next(iter(_pool()), "")
    primary_nodes = explicit.get(primary_id) or ([first] if first else [])
    effective: dict[str, list[str]] = {}
    inherited_from: dict[str, str] = {}
    for t in defs:
        if not t.get("enabled", True):
            continue
        tid = t["id"]
        own = explicit.get(tid) or []
        if own:
            effective[tid] = list(own)
            continue
        visited = {tid}
        cur_fb = str(t.get("fallbackTier") or "").strip()
        resolved_nodes: list[str] = []
        resolved_from = ""
        while cur_fb and cur_fb not in visited:
            visited.add(cur_fb)
            fb_def = by_id.get(cur_fb)
            cand_nodes = explicit.get(cur_fb) or []
            if cand_nodes and (fb_def is None or fb_def.get("enabled", True)):
                resolved_nodes = list(cand_nodes)
                resolved_from = cur_fb
                break
            if not fb_def:
                break
            cur_fb = str(fb_def.get("fallbackTier") or "").strip()
        if not resolved_nodes:
            resolved_nodes = list(primary_nodes)
            resolved_from = primary_id
        effective[tid] = resolved_nodes
        if tid != resolved_from and effective[tid]:
            inherited_from[tid] = resolved_from
    return effective, inherited_from


def _tier_map() -> dict:
    eff, _ = _effective_tier_routes()
    return {tid: (nodes[0] if nodes else "") for tid, nodes in eff.items()}


def _backup_pool_id() -> str:
    from app.foundation import ConfigStore

    val = (ConfigStore(engine).get_all().get("model_backup") or "").strip()
    return val if val in _pool() else ""


def _litellm(method: str, path: str, body=None) -> httpx.Response:
    return httpx.request(
        method, f"{_LITELLM}{path}",
        headers={"Authorization": f"Bearer {_LITELLM_KEY}"},
        json=body, timeout=15)


def _node_endpoints(m: dict, *, mask_keys: bool = False) -> list[dict]:
    raw_eps = m.get("endpoints") if isinstance(m.get("endpoints"), list) else []
    out: list[dict] = []
    for ep in raw_eps:
        if isinstance(ep, dict):
            u = str(ep.get("url") or ep.get("endpoint_url") or "").strip().rstrip("/")
            if not u:
                continue
            try:
                w = max(1, min(100, int(ep.get("weight") or m.get("weight") or 1)))
            except (TypeError, ValueError):
                w = 1
            ep_key = str(ep.get("api_key") or "").strip()
            has_key = bool(ep_key or ep.get("has_api_key"))
            item: dict = {"url": u, "weight": w}
            if mask_keys:
                item["has_api_key"] = has_key
            elif ep_key:
                item["api_key"] = ep_key
            out.append(item)
        elif isinstance(ep, str) and ep.strip():
            item = {"url": ep.strip().rstrip("/"), "weight": max(1, min(100, int(m.get("weight") or 1)))}
            if mask_keys:
                item["has_api_key"] = False
            out.append(item)
    if out:
        return out
    single = str(m.get("endpoint_url") or m.get("base_url") or "").strip().rstrip("/")
    try:
        sw = max(1, min(100, int(m.get("weight") or 1)))
    except (TypeError, ValueError):
        sw = 1
    item = {"url": single, "weight": sw}
    if mask_keys:
        item["has_api_key"] = False
    return [item]


def _pool_entry_protocol_fields(nid: str, m: dict) -> dict:
    """模型节点脱敏投影的公共协议、画像与指纹漂移字段（供管理台、CRUD 响应与网关快照同源复用）。"""
    fp_drift = get_node_fingerprint_drift(nid)
    if not fp_drift and isinstance(m.get("fingerprint_drift"), dict) and m.get("fingerprint_drift"):
        fp_drift = dict(m["fingerprint_drift"])
    return {
        "protocol": normalize_protocol(m.get("protocol")),
        "thinking_protocol": normalize_thinking_protocol(m.get("thinking_protocol")),
        "auth_mode": normalize_auth_mode(
            m.get("auth_mode"),
            has_api_key=bool(m.get("api_key")),
            has_headers=bool(m.get("headers")),
            has_query=bool(m.get("query_params")),
        ),
        "endpoints": _node_endpoints(m, mask_keys=True),
        "default_body": dict(m["default_body"]) if isinstance(m.get("default_body"), dict) else {},
        "protocol_profile": normalize_protocol_profile(m.get("protocol_profile")),
        "fingerprint_drift": fp_drift,
    }


def _build_model_tiers_snapshot() -> dict:
    """构造供开放网关与 MCP 共用的逻辑档位与脱敏物理节点快照（含 protocol_profile 与 fingerprint_drift）。"""
    return {
        "default_model": _default_chat_model_id(),
        "fast_mode_ptc_default": parse_fast_mode_ptc_default(
            ConfigStore(engine).get_all().get("fast_mode_ptc_default")
        ),
        "auto_thinking_upgrade": bool(load_system_one_router_config(engine, _tier_defs()).get("enabled")),
        "system_one_router": load_system_one_router_config(engine, _tier_defs()),
        "tiers": _tier_defs(),
        "mapping": _tier_map(),
        "pool_routes": _tier_routes(),
        "effective_routes": _effective_tier_routes()[0],
        "backup": _backup_pool_id(),
        "pool": [
            {
                "id": k,
                "name": m.get("name", k),
                "upstream": m.get("upstream", ""),
                "weight": int(m.get("weight") or 1),
                "contextWindow": m.get("contextWindow", ""),
                "thinking_budget": normalize_thinking_budget(m.get("thinking_budget")),
                "reasoning_effort": str(m.get("reasoning_effort") or "").strip(),
                "thinking_mode": str(m.get("thinking_mode") or "").strip(),
                **_pool_entry_protocol_fields(k, m),
            }
            for k, m in _pool().items()
        ],
    }


def _build_exact_node_dict(nid: str, m: dict, *, tier_weight: int | None = None) -> dict:
    eps = [ep for ep in _node_endpoints(m, mask_keys=False) if ep.get("url")]
    hdrs = (
        {str(k).strip(): str(v) for k, v in m["headers"].items() if str(k).strip()}
        if isinstance(m.get("headers"), dict)
        else {}
    )
    q_params = _normalize_kv_dict(m.get("query_params"))
    raw_key = str(m.get("api_key") or "").strip()
    auth_mode = normalize_auth_mode(
        m.get("auth_mode"),
        has_api_key=bool(raw_key or any(ep.get("api_key") for ep in eps)),
        has_headers=bool(hdrs),
        has_query=bool(q_params),
    )
    try:
        node_w = max(1, min(100, int(m.get("weight") or 1)))
    except (TypeError, ValueError):
        node_w = 1
    return {
        "id": nid,
        "name": str(m.get("name") or nid).strip(),
        "upstream": str(m.get("upstream") or nid).strip(),
        "protocol": normalize_protocol(m.get("protocol")),
        "endpoints": eps,
        "headers": hdrs,
        "query_params": q_params,
        "auth_mode": auth_mode,
        "api_key": raw_key,
        "weight": node_w,
        "tier_weight": tier_weight,
        "contextWindow": m.get("contextWindow", ""),
        "default_body": dict(m["default_body"]) if isinstance(m.get("default_body"), dict) else {},
        "thinking_protocol": normalize_thinking_protocol(m.get("thinking_protocol")),
        "thinking_budget": normalize_thinking_budget(m.get("thinking_budget")),
        "reasoning_effort": str(m.get("reasoning_effort") or "").strip(),
        "thinking_mode": str(m.get("thinking_mode") or "").strip(),
        "protocol_profile": normalize_protocol_profile(m.get("protocol_profile")),
    }


def _resolve_exact_model_node(node_id: str) -> dict | None:
    """直接按节点 ID 解析模型接口池中的单个未脱敏物理节点（供 vision_ocr / image_gen 复用专用模型，如 PaddleOCR-VL / qwen-image）。"""
    nid = str(node_id or "").strip()
    if not nid:
        return None
    m = _pool().get(nid)
    if not isinstance(m, dict):
        return None
    return _build_exact_node_dict(nid, m)


def _resolve_exact_tier_nodes(
    tier_id: str,
    *,
    allow_disabled: bool = False,
    allow_pool_direct: bool = False,
) -> list[dict]:
    """解析逻辑档位当前生效的完整未脱敏节点池（默认严守 enabled=True 且拒绝直连底层物理模型 ID），供非标精确端点直连网关与 /ops 沙箱共用。"""
    tid = str(tier_id or "").strip()
    if not tid:
        return []
    pool_map = _pool()
    tdefs = _tier_defs()
    tdef = next((t for t in tdefs if t.get("id") == tid), None)
    if isinstance(tdef, dict) and not allow_disabled and not tdef.get("enabled", True):
        return []
    eff_routes, _ = _effective_tier_routes()
    node_ids = list(eff_routes.get(tid) or []) if (tdef is not None or tid in eff_routes) else []
    if not node_ids and isinstance(tdef, dict):
        node_ids = [
            str(n.get("id") or "").strip()
            for n in (tdef.get("nodes") or [])
            if isinstance(n, dict) and str(n.get("id") or "").strip() in pool_map
        ]
    if not node_ids and allow_pool_direct and tid in pool_map:
        node_ids = [tid]

    tier_node_weights: dict[str, int] = {}
    if isinstance(tdef, dict):
        for n in tdef.get("nodes") or []:
            if isinstance(n, dict) and str(n.get("id") or "").strip():
                try:
                    tier_node_weights[str(n["id"]).strip()] = max(1, min(100, int(n.get("weight") or 1)))
                except (TypeError, ValueError):
                    pass

    resolved: list[dict] = []
    for nid in node_ids:
        m = pool_map.get(nid)
        if not isinstance(m, dict):
            continue
        resolved.append(_build_exact_node_dict(nid, m, tier_weight=tier_node_weights.get(nid)))
    return resolved


def _litellm_params_for_node(
    m: dict,
    *,
    tier_id: str = "",
    tier_def: dict | None = None,
    weight_override: int | None = None,
    endpoint_url_override: str | None = None,
    endpoint_api_key_override: str | None = None,
) -> dict:
    raw_url = str(
        endpoint_url_override if endpoint_url_override is not None else (m.get("endpoint_url") or m.get("base_url") or "")
    ).strip()
    api_base = _normalize_model_api_base(raw_url) if raw_url else "os.environ/LLM_UPSTREAM_BASE_URL"
    env_extra: dict[str, str] = {}
    raw_env_extra = (os.environ.get("LLM_UPSTREAM_EXTRA_HEADERS") or "").strip()
    if raw_env_extra:
        try:
            parsed = json.loads(raw_env_extra)
            if isinstance(parsed, dict):
                env_extra = {str(k): str(v) for k, v in parsed.items() if str(k).strip()}
        except ValueError:
            pass
    node_hdrs = m.get("headers") if isinstance(m.get("headers"), dict) else {}
    merged_hdrs = {
        **env_extra,
        **{str(k).strip(): str(v) for k, v in node_hdrs.items() if str(k).strip()},
    }
    raw_q = m.get("query_params") if isinstance(m.get("query_params"), dict) else {}
    query_params = {str(k).strip(): str(v) for k, v in raw_q.items() if str(k).strip()}
    auth_mode = normalize_auth_mode(
        m.get("auth_mode"),
        has_api_key=bool(str(endpoint_api_key_override or m.get("api_key") or "").strip()),
        has_headers=bool(merged_hdrs),
        has_query=bool(query_params),
    )
    ep_key = str(endpoint_api_key_override or "").strip()
    raw_key = ep_key or str(m.get("api_key") or "").strip()
    if auth_mode in ("none", "custom_headers", "query"):
        api_key = NO_BEARER_SENTINEL
    elif ep_key:
        api_key = ep_key
    elif raw_key:
        api_key = raw_key
    elif merged_hdrs or query_params:
        api_key = NO_BEARER_SENTINEL
    else:
        api_key = "os.environ/LLM_UPSTREAM_API_KEY"

    if query_params and api_base and not api_base.startswith("os.environ/"):
        api_base = append_query_params(api_base, query_params)

    params: dict = {
        "model": format_litellm_model(m["upstream"], m.get("protocol")),
        "api_base": api_base,
        "api_key": api_key,
    }
    if merged_hdrs:
        params["extra_headers"] = merged_hdrs
    elif raw_env_extra and not env_extra:
        params["extra_headers"] = "os.environ/LLM_UPSTREAM_EXTRA_HEADERS"
    if query_params:
        params["extra_query"] = query_params
    try:
        weight = int(weight_override if weight_override is not None else (m.get("weight") or 1))
    except (TypeError, ValueError):
        weight = 1
    if weight > 1:
        params["weight"] = min(weight, 100)

    # reasoning_effort 由开放模型网关按请求动态注入并支持 400/422 剥离重试，不再固化进 LiteLLM DB litellm_params

    merged_eb: dict = {}
    node_body = m.get("default_body")
    if isinstance(node_body, dict) and node_body:
        merged_eb.update(node_body)
    tier_extra_body = (tier_def or {}).get("extra_body")
    if isinstance(tier_extra_body, dict) and tier_extra_body:
        merged_eb.update(tier_extra_body)
    if merged_eb:
        params["extra_body"] = merged_eb
    return params


def _apply_tier_nodes(tier_id: str, pool_ids: list[str], *, tier_def: dict | None = None) -> str | None:
    """将逻辑模型池无损热同步至 LiteLLM：先注册全部新部署再删除旧部署 ID（零中断平滑切换，失败自动回滚新部署）。"""
    pool_map = _pool()
    valid_nodes = [pid for pid in pool_ids if pid in pool_map]
    if not valid_nodes:
        return f"模型池节点为空或不存在: {pool_ids}"
    tdef = tier_def or next((t for t in _tier_defs() if t["id"] == tier_id), None)
    node_weights = {
        str(n.get("id") or "").strip(): int(n.get("weight") or 1)
        for n in ((tdef or {}).get("nodes") or [])
        if isinstance(n, dict) and str(n.get("id") or "").strip()
    }
    old_ids: list[str] = []
    new_ids: list[str] = []
    try:
        info = _litellm("GET", "/model/info")
        if info.status_code == 200:
            for d in info.json().get("data") or []:
                if d.get("model_name") == tier_id:
                    old_id = (d.get("model_info") or {}).get("id")
                    if old_id:
                        old_ids.append(str(old_id))

        for pid in valid_nodes:
            node_obj = pool_map[pid]
            eps = _node_endpoints(node_obj)
            has_tier_w = pid in node_weights
            try:
                node_base_w = max(1, int(node_obj.get("weight") or 1))
            except (TypeError, ValueError):
                node_base_w = 1
            tier_w = max(1, min(100, int(node_weights[pid]))) if has_tier_w else node_base_w
            if len(eps) == 1:
                ep_weights = [tier_w if has_tier_w else max(1, int(eps[0].get("weight") or 1))]
            elif has_tier_w and tier_w != node_base_w:
                scaled = [max(1, round(max(1, int(ep.get("weight") or 1)) * tier_w / node_base_w)) for ep in eps]
                max_s = max(scaled, default=1)
                if max_s > 100:
                    factor = 100.0 / float(max_s)
                    scaled = [max(1, round(w * factor)) for w in scaled]
                ep_weights = scaled
            else:
                ep_weights = [max(1, int(ep.get("weight") or 1)) for ep in eps]

            for ep, w_override in zip(eps, ep_weights, strict=False):
                params = _litellm_params_for_node(
                    node_obj,
                    tier_id=tier_id,
                    tier_def=tdef,
                    weight_override=w_override,
                    endpoint_url_override=ep["url"] if ep["url"] else None,
                    endpoint_api_key_override=str(ep.get("api_key") or "").strip() or None,
                )
                r = _litellm("POST", "/model/new",
                             {"model_name": tier_id, "litellm_params": params})
                if r.status_code != 200:
                    for nid_new in new_ids:
                        try:
                            _litellm("POST", "/model/delete", {"id": nid_new})
                        except Exception:
                            pass
                    return f"model/new({pid}) HTTP {r.status_code}: {r.text[:150]}"
                try:
                    rj = r.json()
                    created_id = (rj.get("model_info") or {}).get("id") or rj.get("model_id") or rj.get("id")
                    if created_id:
                        new_ids.append(str(created_id))
                except Exception:
                    pass

        new_id_set = set(new_ids)
        for oid in old_ids:
            if oid and oid not in new_id_set:
                try:
                    _litellm("POST", "/model/delete", {"id": oid})
                except Exception:
                    pass
    except httpx.HTTPError as exc:
        for nid_new in new_ids:
            try:
                _litellm("POST", "/model/delete", {"id": nid_new})
            except Exception:
                pass
        return str(exc)[:200]
    return None


def _apply_tier(tier_id: str, pool_id: str | list[str]) -> str | None:
    nodes = [pool_id] if isinstance(pool_id, str) else list(pool_id)
    return _apply_tier_nodes(tier_id, nodes)


def _apply_tiers() -> None:
    defs = _tier_defs()
    by_id = {t["id"]: t for t in defs}
    eff, _ = _effective_tier_routes()
    pool_map = _pool()
    primary_id = _primary_model_id()
    primary_nodes = eff.get(primary_id) or ([next(iter(pool_map), "")] if pool_map else [])
    for tier_id, node_ids in eff.items():
        if not node_ids:
            continue
        err = _apply_tier_nodes(tier_id, node_ids, tier_def=by_id.get(tier_id))
        if err:
            print(f"[model-gateway] {tier_id}→{node_ids} 应用失败: {err}",
                  flush=True)
    if primary_nodes and "dsh-default" not in eff:
        _apply_tier_nodes("dsh-default", primary_nodes)
    # 清理已删除或已停用的自定义逻辑档位残留部署
    keep_names = set(eff.keys()) | set(pool_map.keys()) | {"dsh-default"}
    try:
        info = _litellm("GET", "/model/info")
        if info.status_code == 200:
            for d in info.json().get("data") or []:
                mname = d.get("model_name")
                mid = (d.get("model_info") or {}).get("id")
                if mname and mid and mname not in keep_names:
                    _litellm("POST", "/model/delete", {"id": mid})
    except httpx.HTTPError:
        pass


def _apply_tiers_with_retry(attempts: int = 12) -> None:
    """启动时网关可能还没就绪，重放到通为止。"""
    for _ in range(attempts):
        try:
            if _litellm("GET", "/health/liveliness").status_code == 200:
                _apply_tiers()
                return
        except httpx.HTTPError:
            pass
        time.sleep(10)


def ops_model_tiers(request: Request):
    name, err = _require_admin(request)
    if err:
        return err
    live = []
    try:
        info = _litellm("GET", "/model/info")
        if info.status_code == 200:
            live = sorted(
                {d.get("model_name") for d in info.json().get("data") or []
                 if d.get("model_name")})
    except httpx.HTTPError:
        pass
    try:
        env_ids = {m["id"] for m in json.loads(
            os.environ.get("LLM_MODELS") or "[]")
            if isinstance(m, dict) and m.get("id")}
    except ValueError:
        env_ids = set()
    tdefs = _tier_defs()
    explicit_routes = _tier_routes()
    eff_routes, inherited_from = _effective_tier_routes()
    tmap = {tid: (nodes[0] if nodes else "") for tid, nodes in eff_routes.items()}
    primary_id = _primary_model_id()
    default_chat_id, chat_tiers, _ = build_public_chat_model_tiers(tdefs)
    conf_all = ConfigStore(engine).get_all()
    fast_tier = next((t for t in tdefs if t["id"] == "dsh-fast"), None)
    if fast_tier is not None and "fast_mode_ptc_default" not in conf_all:
        fast_ptc_default = bool(fast_tier.get("ptc_enabled", True))
    else:
        fast_ptc_default = parse_fast_mode_ptc_default(conf_all.get("fast_mode_ptc_default"))
    s1_router = load_system_one_router_config(engine, tdefs)
    auto_upgrade = bool(s1_router.get("enabled"))
    dec_defn = open_capability_registry.get_definition("decision") or {}
    decision_configured = bool(dec_defn.get("urls")) or (
        s1_router.get("provider_mode") == "pool_node" and bool(s1_router.get("bound_pool_node"))
    )
    pool_map = _pool()
    stored_ids = {str(x["id"]) for x in _pool_stored()}
    slot_bindings = CapabilityBindingStore(engine).list_bindings()
    llm_refs, _ = compute_resource_references(
        pool_map=pool_map,
        tier_defs=tdefs,
        sys1_cfg=s1_router,
        slot_bindings=slot_bindings,
        open_services=[],
    )
    gw_resilience = load_gateway_resilience(engine)
    return {
        "primary_id": primary_id,
        "default_model": default_chat_id,
        "backup_pool": _backup_pool_id(),
        "fast_mode_ptc_default": fast_ptc_default,
        "auto_thinking_upgrade": auto_upgrade,
        "decision_configured": decision_configured,
        "system_one_router": s1_router,
        "gateway_resilience": gw_resilience,
        "routing_strategies": list(ROUTING_STRATEGIES),
        "reasoning_efforts": list(REASONING_EFFORTS),
        "thinking_protocols": list(THINKING_PROTOCOLS),
        "llm_protocols": list(LLM_PROTOCOLS),
        "auth_modes": list(AUTH_MODES),
        "chat_model_tiers": chat_tiers,
        "tiers": [
            {
                **t,
                "inherited_from": inherited_from.get(t["id"], ""),
            }
            for t in tdefs
        ],
        # api_key 与自定义 headers 密文值永不出服务端
        "pool": [
            {
                "id": k,
                "name": m.get("name", k),
                "upstream": m["upstream"],
                "source": (
                    "env"
                    if (
                        k in env_ids
                        and (
                            k not in stored_ids
                            or not any(ep.get("url") for ep in _node_endpoints(m, mask_keys=True))
                        )
                    )
                    else "console"
                ),
                "base_url": m.get("base_url", ""),
                "endpoint_url": m.get("endpoint_url") or m.get("base_url", ""),
                "weight": int(m.get("weight") or 1),
                "has_api_key": bool(m.get("api_key")),
                "headers": _mask_model_headers(m.get("headers")),
                "query_params": (dict(m.get("query_params")) if isinstance(m.get("query_params"), dict) else {}),
                "referenced_by": llm_refs.get(k, []),
                "contextWindow": m.get("contextWindow", ""),
                **_pool_entry_protocol_fields(k, m),
            }
            for k, m in pool_map.items()
        ],
        "mapping": tmap,
        "pool_routes": explicit_routes,
        "effective_routes": eff_routes,
        "live": live,
    }


def _pool_stored() -> list:
    return [x for x in _pool_raw_records() if not x.get("_deleted")]


_FORBIDDEN_MODEL_PROBE_HOSTS = {
    "localhost",
    "platform",
    "hub",
    "platform-db",
    "litellm-db",
    "verdaccio",
    "pypi",
    "egress-proxy",
    "mock-isc",
}


def _validate_upstream_model_base_url(raw_url: str) -> tuple[str | None, str | None]:
    """校验待探测的上游模型接口地址，允许内网私网地址，阻断回环、元数据与平台内部核心面。"""
    cleaned = str(raw_url or "").strip().rstrip("/")
    if not cleaned:
        return None, "请先填写上游接口地址（例如 http://10.185.66.98:11434/v1）"
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None, "接口地址要以 http(s):// 开头且包含有效主机地址"
    if parsed.username or parsed.password:
        return None, "接口地址中不得内嵌账号或口令"
    host = parsed.hostname.lower()
    if host in _FORBIDDEN_MODEL_PROBE_HOSTS:
        return None, f"安全策略禁止探测平台内部或本地回环地址：{host}"
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None
    if ip_obj is not None and (
        ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_unspecified
    ):
        return None, f"安全策略禁止探测回环或链路本地地址：{host}"
    return cleaned, None


def _extract_discovered_model_ids(payload: object) -> list[str]:
    """兼容 OpenAI /v1/models（{data:[{id}]}）、{models:[{id|name}]} 与纯数组返回格式。"""
    raw_items: list = []
    if isinstance(payload, dict):
        if isinstance(payload.get("data"), list):
            raw_items = payload["data"]
        elif isinstance(payload.get("models"), list):
            raw_items = payload["models"]
        else:
            raise ValueError("上游响应缺少 data/models 模型数组字段")
    elif isinstance(payload, list):
        raw_items = payload
    else:
        raise ValueError("上游模型列表响应格式不正确")

    seen: set[str] = set()
    models: list[str] = []
    for item in raw_items:
        if isinstance(item, dict):
            mid = str(item.get("id") or item.get("model") or item.get("name") or "").strip()
        elif isinstance(item, str):
            mid = item.strip()
        else:
            mid = ""
        if mid and mid not in seen:
            seen.add(mid)
            models.append(mid[:200])
            if len(models) >= 200:
                break
    return models


async def ops_discover_pool_models(request: Request):
    """由平台服务端代发 GET {base_url}/models 探测上游可用模型列表（密钥不出服务端、绝不回显）。"""
    name, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, 400)

    raw_probe_url = str(body.get("endpoint_url") or body.get("base_url") or "").strip()
    raw_valid, url_err = _validate_upstream_model_base_url(raw_probe_url)
    if url_err or not raw_valid:
        return JSONResponse({"error": url_err or "无效的上游接口地址"}, 400)
    had_explicit_models_suffix = raw_valid.split("?", 1)[0].endswith("/models")
    clean_base = _normalize_model_api_base(raw_valid)

    lookup_id = str(body.get("model_id") or body.get("clone_from_id") or "").strip()
    existing_node = _pool().get(lookup_id) or {}
    q_params = _normalize_kv_dict(body.get("query_params") if "query_params" in body else existing_node.get("query_params"))
    auth_mode_raw = body.get("auth_mode") if "auth_mode" in body else existing_node.get("auth_mode")
    api_key = str(body.get("api_key") or "").strip()
    if api_key in ("******", "") and lookup_id and existing_node.get("api_key"):
        if api_key == "******" or body.get("clone_from_id"):
            api_key = str(existing_node.get("api_key") or "").strip()
    custom_hdrs = _merge_model_headers(body.get("headers"), existing_node.get("headers"))
    headers = {"Accept": "application/json", **custom_hdrs}
    auth_mode = normalize_auth_mode(
        auth_mode_raw,
        has_api_key=bool(api_key),
        has_headers=bool(custom_hdrs),
        has_query=bool(q_params),
    )
    if auth_mode == "bearer" and api_key and not any(k.lower() == "authorization" for k in headers):
        headers["Authorization"] = f"Bearer {api_key}"

    base_path_only = clean_base.split("?", 1)[0]
    if re.search(r"/v\d+$", base_path_only, re.IGNORECASE):
        candidates = [(append_query_params(f"{base_path_only}/models", q_params), append_query_params(clean_base, q_params))]
    elif had_explicit_models_suffix:
        candidates = [
            (append_query_params(f"{base_path_only}/models", q_params), append_query_params(clean_base, q_params)),
            (append_query_params(f"{base_path_only}/v1/models", q_params), append_query_params(f"{base_path_only}/v1", q_params)),
        ]
    else:
        candidates = [
            (append_query_params(f"{base_path_only}/v1/models", q_params), append_query_params(f"{base_path_only}/v1", q_params)),
            (append_query_params(f"{base_path_only}/models", q_params), append_query_params(clean_base, q_params)),
        ]

    started = time.time()
    used_endpoint = candidates[0][0]
    normalized_base = candidates[0][1]
    resp = None
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
            for idx, (ep, norm_base) in enumerate(candidates):
                used_endpoint = ep
                normalized_base = norm_base
                resp = await client.get(ep, headers=headers)
                if resp.status_code == 404 and idx + 1 < len(candidates):
                    continue
                break
    except httpx.HTTPError as exc:
        safe_err = scrub_secrets(str(exc))[:200]
        if api_key:
            safe_err = safe_err.replace(api_key, "[REDACTED]")
        return JSONResponse({"error": f"连接上游模型服务失败：{safe_err}"}, 502)

    elapsed_ms = int((time.time() - started) * 1000)
    if resp is None:
        return JSONResponse({"error": "探测上游模型服务失败"}, 502)
    if resp.status_code in (401, 403):
        return JSONResponse(
            {"error": f"上游模型接口鉴权未通过（HTTP {resp.status_code}），请检查调用密钥"},
            400,
        )
    if resp.status_code == 404:
        return JSONResponse(
            {"error": "上游未提供 OpenAI 兼容 /models 接口（HTTP 404），请核对接口地址（通常以 /v1 结尾）"},
            502,
        )
    if resp.status_code >= 400:
        return JSONResponse(
            {"error": f"上游模型列表接口返回异常（HTTP {resp.status_code}）"},
            502,
        )

    try:
        payload = resp.json()
    except ValueError:
        return JSONResponse(
            {"error": "上游返回了非 JSON 内容（例如 HTML 登录页），请确认接口地址指向 OpenAI 兼容 API 根路径（通常以 /v1 结尾）"},
            502,
        )

    try:
        models = _extract_discovered_model_ids(payload)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, 502)

    audit_store.record(
        name,
        "model_pool_discover",
        used_endpoint[:120],
        {"count": len(models), "ms": elapsed_ms},
    )
    return {
        "ok": True,
        "endpoint": used_endpoint,
        "normalized_base_url": normalized_base,
        "resolved_base_url": normalized_base,
        "ms": elapsed_ms,
        "models": models,
    }


def _slugify_unique_pool_id(raw_hint: str, taken_ids: set[str]) -> str:
    """按模型名或上游标识自动生成池内唯一合法主键（[a-z0-9][a-z0-9_-]{0,60}）。"""
    cleaned = re.sub(r"[^a-z0-9_-]+", "-", str(raw_hint or "").strip().lower())
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-_")
    if not cleaned or not re.match(r"[a-z0-9]", cleaned):
        cleaned = f"m-{cleaned}" if cleaned else "model"
    base = cleaned[:52].rstrip("-_") or "model"
    cand = base
    seq = 2
    while cand in taken_ids:
        suffix = f"-{seq}"
        cand = f"{base[: 60 - len(suffix)].rstrip('-_')}{suffix}"
        seq += 1
    return cand


def _normalize_kv_dict(raw_obj) -> dict[str, str]:
    if not isinstance(raw_obj, dict):
        return {}
    out: dict[str, str] = {}
    for k, v in raw_obj.items():
        ck = str(k or "").strip()[:80]
        if ck:
            out[ck] = str(v if v is not None else "")[:512]
    return out


def _normalize_default_body_dict(raw_obj) -> dict:
    if raw_obj in (None, ""):
        return {}
    if isinstance(raw_obj, str):
        parsed = json.loads(raw_obj)
        if not isinstance(parsed, dict):
            raise ValueError("default_body 必须是 JSON 对象")
        return parsed
    if isinstance(raw_obj, dict):
        return dict(raw_obj)
    raise ValueError("default_body 必须是 JSON 对象")


def _normalize_endpoints_input(
    raw_eps,
    fallback_weight: int = 1,
    prev_eps: list[dict] | None = None,
) -> tuple[list[dict], JSONResponse | None]:
    if not isinstance(raw_eps, list):
        return [], None
    prev_list = [p for p in (prev_eps or []) if isinstance(p, dict)]
    prev_key_by_url = {
        str(p.get("url") or p.get("endpoint_url") or "").strip().rstrip("/"): str(p.get("api_key") or "").strip()
        for p in prev_list
        if str(p.get("api_key") or "").strip()
    }
    out: list[dict] = []
    for idx, ep in enumerate(raw_eps[:16]):
        if isinstance(ep, dict):
            raw_u = str(ep.get("url") or ep.get("endpoint_url") or "").strip().rstrip("/")
            w_raw = ep.get("weight")
            raw_ep_key = str(ep.get("api_key") or "").strip()
        else:
            raw_u = str(ep or "").strip().rstrip("/")
            w_raw = None
            raw_ep_key = ""
        if not raw_u:
            continue
        valid_u, u_err = _validate_upstream_model_base_url(raw_u)
        if u_err or not valid_u:
            return [], JSONResponse({"error": u_err or "端点地址不合法"}, 400)
        try:
            w = max(1, min(100, int(w_raw if w_raw is not None else fallback_weight)))
        except (TypeError, ValueError):
            w = fallback_weight
        item: dict = {"url": valid_u, "weight": w}
        if raw_ep_key == "******":
            kept = prev_key_by_url.get(valid_u, "")
            if not kept and idx < len(prev_list):
                kept = str(prev_list[idx].get("api_key") or "").strip()
            if kept:
                item["api_key"] = kept
        elif raw_ep_key:
            item["api_key"] = raw_ep_key
        out.append(item)
    return out, None


def _mask_pool_entry_for_response(entry: dict) -> dict:
    safe_model = {k: v for k, v in entry.items() if k not in ("api_key", "headers", "api_key_enc")}
    safe_model["has_api_key"] = bool(entry.get("api_key"))
    safe_model["headers"] = _mask_model_headers(entry.get("headers"))
    safe_model["query_params"] = dict(entry.get("query_params") or {}) if isinstance(entry.get("query_params"), dict) else {}
    safe_model.update(_pool_entry_protocol_fields(str(entry.get("id") or ""), entry))
    return safe_model


def _validate_and_build_pool_entry(
    raw_item: dict,
    taken_ids: set[str],
    *,
    defaults: dict | None = None,
    existing_pool: dict | None = None,
) -> tuple[dict | None, JSONResponse | None]:
    """校验单个候选模型入参并构造持久化字典（支持多协议、显式鉴权模式、Query/Body 与多节点端点）。"""
    defs = defaults if isinstance(defaults, dict) else {}
    pool_lookup = existing_pool if isinstance(existing_pool, dict) else {}
    clone_id = str(raw_item.get("clone_from_id") or defs.get("clone_from_id") or "").strip()
    clone_src = pool_lookup.get(clone_id) if clone_id else None
    if not isinstance(clone_src, dict):
        clone_src = None

    upstream = str(raw_item.get("upstream") or "").strip()
    if not upstream or len(upstream) > 200:
        return None, JSONResponse({"error": "要填真实上游模型名"}, 400)

    has_explicit_id = "id" in raw_item and raw_item.get("id") is not None and str(raw_item.get("id")).strip() != ""
    if has_explicit_id:
        mid = str(raw_item.get("id") or "").strip()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,60}", mid):
            return None, JSONResponse({"error": "节点 id 只能使用小写字母、数字、连字符或下划线"}, 400)
        if mid in taken_ids:
            return None, JSONResponse({"error": f"池里已有 {mid}"}, 409)
    else:
        mid = _slugify_unique_pool_id(str(raw_item.get("name") or upstream), taken_ids)

    raw_weight = raw_item.get("weight") if "weight" in raw_item else defs.get("weight")
    try:
        weight = max(1, min(100, int(raw_weight or 1)))
    except (TypeError, ValueError):
        weight = 1

    raw_eps_src = raw_item.get("endpoints") if "endpoints" in raw_item else defs.get("endpoints")
    endpoints_list, ep_list_err = _normalize_endpoints_input(
        raw_eps_src,
        weight,
        prev_eps=_node_endpoints(clone_src) if clone_src else None,
    )
    if ep_list_err is not None:
        return None, ep_list_err

    raw_ep_src = (
        raw_item.get("endpoint_url")
        if "endpoint_url" in raw_item
        else (
            raw_item.get("base_url")
            if "base_url" in raw_item
            else (
                raw_item.get("api_base")
                if "api_base" in raw_item
                else (
                    defs.get("endpoint_url")
                    or defs.get("base_url")
                    or defs.get("api_base")
                    or (clone_src.get("endpoint_url") if clone_src else "")
                    or (clone_src.get("base_url") if clone_src else "")
                    or (clone_src.get("api_base") if clone_src else "")
                    or ""
                )
            )
        )
    )
    raw_ep = str(raw_ep_src or "").strip().rstrip("/")
    if not raw_ep and endpoints_list:
        raw_ep = endpoints_list[0]["url"]
    if raw_ep:
        valid_ep, ep_err = _validate_upstream_model_base_url(raw_ep)
        if ep_err or not valid_ep:
            return None, JSONResponse({"error": ep_err or "接口地址不合法"}, 400)
        raw_ep = valid_ep
        if not endpoints_list:
            endpoints_list = [{"url": raw_ep, "weight": weight}]
    norm_base = _normalize_model_api_base(raw_ep) if raw_ep else ""

    clone_prev_hdrs = clone_src.get("headers") if (clone_src and isinstance(clone_src.get("headers"), dict)) else None
    if "headers" in defs:
        base_hdrs = _merge_model_headers(defs.get("headers"), clone_prev_hdrs)
    elif clone_prev_hdrs:
        base_hdrs = dict(clone_prev_hdrs)
    else:
        base_hdrs = {}
    custom_headers = (
        _merge_model_headers(raw_item.get("headers"), base_hdrs or clone_prev_hdrs)
        if "headers" in raw_item
        else base_hdrs
    )

    q_src = raw_item.get("query_params") if "query_params" in raw_item else (defs.get("query_params") if "query_params" in defs else (clone_src.get("query_params") if clone_src else None))
    query_params = _normalize_kv_dict(q_src)

    try:
        db_src = raw_item.get("default_body") if "default_body" in raw_item else (defs.get("default_body") if "default_body" in defs else (clone_src.get("default_body") if clone_src else None))
        default_body = _normalize_default_body_dict(db_src)
    except ValueError as exc:
        return None, JSONResponse({"error": str(exc)}, 400)

    proto_raw = raw_item.get("protocol") if "protocol" in raw_item else (defs.get("protocol") or (clone_src.get("protocol") if clone_src else "openai"))
    protocol = normalize_protocol(proto_raw)
    t_proto_raw = (
        raw_item.get("thinking_protocol")
        if "thinking_protocol" in raw_item
        else (defs.get("thinking_protocol") or (clone_src.get("thinking_protocol") if clone_src else "auto"))
    )
    thinking_protocol = normalize_thinking_protocol(t_proto_raw)

    raw_key_src = raw_item.get("api_key") if "api_key" in raw_item else defs.get("api_key")
    raw_key = str(raw_key_src or "").strip()
    final_key = ""
    if raw_key and raw_key != "******":
        final_key = raw_key
    elif clone_src and (raw_key == "******" or not raw_key):
        if clone_src.get("api_key"):
            final_key = str(clone_src["api_key"])

    auth_mode_raw = raw_item.get("auth_mode") if "auth_mode" in raw_item else (defs.get("auth_mode") or (clone_src.get("auth_mode") if clone_src else ""))
    auth_mode = normalize_auth_mode(
        auth_mode_raw,
        has_api_key=bool(final_key),
        has_headers=bool(custom_headers),
        has_query=bool(query_params),
    )
    if auth_mode == "none":
        final_key = ""

    display_name = str(raw_item.get("name") or upstream.split("/")[-1] or mid).strip()[:80] or mid
    entry: dict = {
        "id": mid,
        "name": display_name,
        "upstream": upstream,
        "protocol": protocol,
        "thinking_protocol": thinking_protocol,
        "auth_mode": auth_mode,
        "weight": weight,
    }
    if raw_ep:
        entry["endpoint_url"] = raw_ep
        entry["base_url"] = norm_base
    if endpoints_list:
        entry["endpoints"] = endpoints_list
    if final_key:
        entry["api_key"] = final_key
    elif clone_src and clone_src.get("api_key_enc") and auth_mode != "none":
        entry["api_key_enc"] = str(clone_src["api_key_enc"])
    if custom_headers:
        entry["headers"] = custom_headers
    if query_params:
        entry["query_params"] = query_params
    if default_body:
        entry["default_body"] = default_body
    # protocol_profile 严格绑定具体模型行为，同地址克隆新增另一模型时绝不继承源模型画像
    raw_profile = raw_item.get("protocol_profile") if "protocol_profile" in raw_item else defs.get("protocol_profile")
    norm_profile = normalize_protocol_profile(raw_profile)
    if norm_profile:
        entry["protocol_profile"] = norm_profile
    ctx_win = raw_item.get("contextWindow") if "contextWindow" in raw_item else defs.get("contextWindow")
    if ctx_win:
        entry["contextWindow"] = ctx_win
    max_out = raw_item.get("maxOutput") if "maxOutput" in raw_item else defs.get("maxOutput")
    if max_out:
        entry["maxOutput"] = max_out
    taken_ids.add(mid)
    return entry, None


async def ops_add_pool_model(request: Request):
    """新增模型池上游节点：支持单对象接入与 {"models": [...]} 原子批量接入（自动生成唯一 id、脱敏保存、支持 clone_from_id）。"""
    name, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, 400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "bad json"}, 400)

    from app.foundation import ConfigStore

    existing_pool = _pool()
    taken_ids: set[str] = set(existing_pool.keys()) | {t["id"] for t in _tier_defs()}

    if "models" in body:
        raw_list = body.get("models")
        if not isinstance(raw_list, list) or not raw_list:
            return JSONResponse({"error": "models 必须是非空数组"}, 400)
        if len(raw_list) > 100:
            return JSONResponse({"error": "单次批量接入模型数量不能超过 100 个"}, 400)
        built_entries: list[dict] = []
        for item in raw_list:
            if not isinstance(item, dict):
                return JSONResponse({"error": "models 数组元素必须是对象"}, 400)
            # 批量模式下同批重名 id 或已有池内同 id 的判断：池里已有返回 409
            entry, v_err = _validate_and_build_pool_entry(
                item, taken_ids, defaults=body, existing_pool=existing_pool
            )
            if v_err is not None:
                return v_err
            assert entry is not None
            built_entries.append(entry)

        added_ids = {e["id"] for e in built_entries}
        raw_records = [
            x for x in _pool_raw_records()
            if not (x.get("_deleted") and x.get("id") in added_ids)
        ]
        raw_records.extend(built_entries)
        ConfigStore(engine).set(name, "model_pool", json.dumps(raw_records, ensure_ascii=False))
        _EXACT_LLM_ROUTER.reset()
        added_id_list = [e["id"] for e in built_entries]
        audit_store.record(
            name,
            "model_pool_add",
            ",".join(added_id_list)[:120],
            {
                "batch": True,
                "added_count": len(built_entries),
                "ids": added_id_list[:50],
                "upstreams": [e["upstream"] for e in built_entries[:50]],
            },
        )
        safe_models = [_mask_pool_entry_for_response(e) for e in built_entries]
        return {"ok": True, "models": safe_models, "added_count": len(safe_models)}

    # 单对象模式：保持原有契约，同时支持省略 id 时自动生成唯一 slug 与 clone_from_id 继承密钥
    raw_id_check = body.get("id")
    if raw_id_check is not None and str(raw_id_check).strip() != "":
        mid_chk = str(raw_id_check).strip()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,60}", mid_chk):
            return JSONResponse({"error": "节点 id 只能使用小写字母、数字、连字符或下划线"}, 400)
        if mid_chk in existing_pool:
            return JSONResponse({"error": f"池里已有 {mid_chk}"}, 409)

    entry, v_err = _validate_and_build_pool_entry(body, taken_ids, existing_pool=existing_pool)
    if v_err is not None:
        return v_err
    assert entry is not None

    raw_records = [
        x for x in _pool_raw_records()
        if not (x.get("_deleted") and x.get("id") == entry["id"])
    ]
    raw_records.append(entry)
    ConfigStore(engine).set(name, "model_pool", json.dumps(raw_records, ensure_ascii=False))
    _EXACT_LLM_ROUTER.reset()
    custom_headers = entry.get("headers") if isinstance(entry.get("headers"), dict) else {}
    audit_store.record(
        name,
        "model_pool_add",
        entry["id"],
        {
            "upstream": entry["upstream"],
            "own_upstream": bool(entry.get("endpoint_url")),
            "weight": entry["weight"],
            "header_keys": sorted(custom_headers.keys()),
        },
    )
    return {"ok": True, "model": _mask_pool_entry_for_response(entry)}


async def ops_update_pool_model(model_id: str, request: Request):
    """编辑已有模型节点（支持台加节点及初始种子节点在线覆盖，保留 ****** 未改动的密钥与自定义 Header，热重放关联档位与 System-One）。"""
    name, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, 400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "bad json"}, 400)
    from app.foundation import ConfigStore

    raw_records = _pool_raw_records()
    deleted_ids = {str(x["id"]) for x in raw_records if x.get("_deleted")}
    idx = next((i for i, x in enumerate(raw_records) if x.get("id") == model_id and not x.get("_deleted")), -1)
    if idx >= 0:
        prev = dict(raw_records[idx])
    else:
        seed_entry = _env_seed_models().get(model_id) if model_id not in deleted_ids else None
        if not seed_entry:
            return JSONResponse({"error": "未找到对应的模型节点"}, 404)
        prev = dict(seed_entry)
    upstream = str(body.get("upstream") if "upstream" in body else prev.get("upstream") or "").strip()
    if not upstream or len(upstream) > 200:
        return JSONResponse({"error": "要填真实上游模型名"}, 400)
    try:
        weight = max(1, min(100, int(body.get("weight", prev.get("weight") or 1))))
    except (TypeError, ValueError):
        weight = 1

    if "endpoints" in body:
        endpoints_list, ep_list_err = _normalize_endpoints_input(
            body.get("endpoints"),
            weight,
            prev_eps=_node_endpoints(prev),
        )
        if ep_list_err is not None:
            return ep_list_err
    else:
        endpoints_list = _node_endpoints(prev)

    raw_ep_val = (
        body.get("endpoint_url")
        if "endpoint_url" in body
        else body.get("base_url", prev.get("endpoint_url") or prev.get("base_url") or "")
    )
    raw_ep = str(raw_ep_val or "").strip().rstrip("/")
    if not raw_ep and endpoints_list:
        raw_ep = endpoints_list[0]["url"]
    if raw_ep:
        valid_ep, ep_err = _validate_upstream_model_base_url(raw_ep)
        if ep_err or not valid_ep:
            return JSONResponse({"error": ep_err or "接口地址不合法"}, 400)
        raw_ep = valid_ep
        if not endpoints_list:
            endpoints_list = [{"url": raw_ep, "weight": weight}]
    else:
        endpoints_list = []

    protocol = normalize_protocol(body.get("protocol") if "protocol" in body else prev.get("protocol"))
    thinking_protocol = normalize_thinking_protocol(
        body.get("thinking_protocol") if "thinking_protocol" in body else prev.get("thinking_protocol")
    )
    merged_hdrs = (
        _merge_model_headers(body.get("headers"), prev.get("headers"))
        if "headers" in body
        else (dict(prev["headers"]) if isinstance(prev.get("headers"), dict) else {})
    )
    query_params = (
        _normalize_kv_dict(body.get("query_params"))
        if "query_params" in body
        else (dict(prev["query_params"]) if isinstance(prev.get("query_params"), dict) else {})
    )
    try:
        default_body = (
            _normalize_default_body_dict(body.get("default_body"))
            if "default_body" in body
            else (dict(prev["default_body"]) if isinstance(prev.get("default_body"), dict) else {})
        )
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, 400)

    final_key = ""
    if "api_key" in body:
        rk = str(body.get("api_key") or "").strip()
        if rk == "******" and prev.get("api_key"):
            final_key = str(prev["api_key"])
        elif rk and rk != "******":
            final_key = rk
    elif prev.get("api_key"):
        final_key = str(prev["api_key"])

    auth_mode = normalize_auth_mode(
        body.get("auth_mode") if "auth_mode" in body else prev.get("auth_mode"),
        has_api_key=bool(final_key),
        has_headers=bool(merged_hdrs),
        has_query=bool(query_params),
    )
    if auth_mode == "none":
        final_key = ""

    updated: dict = {
        "id": model_id,
        "name": str(body.get("name") or prev.get("name") or model_id)[:80],
        "upstream": upstream,
        "protocol": protocol,
        "thinking_protocol": thinking_protocol,
        "auth_mode": auth_mode,
        "weight": weight,
    }
    if raw_ep:
        updated["endpoint_url"] = raw_ep
        updated["base_url"] = _normalize_model_api_base(raw_ep)
    if endpoints_list:
        updated["endpoints"] = endpoints_list
    if final_key:
        updated["api_key"] = final_key
    if merged_hdrs:
        updated["headers"] = merged_hdrs
    if query_params:
        updated["query_params"] = query_params
    if default_body:
        updated["default_body"] = default_body
    raw_profile_upd = body.get("protocol_profile") if "protocol_profile" in body else prev.get("protocol_profile")
    norm_profile_upd = normalize_protocol_profile(raw_profile_upd)
    if norm_profile_upd:
        updated["protocol_profile"] = norm_profile_upd
    if body.get("contextWindow", prev.get("contextWindow")):
        updated["contextWindow"] = body.get("contextWindow", prev.get("contextWindow"))
    if body.get("maxOutput", prev.get("maxOutput")):
        updated["maxOutput"] = body.get("maxOutput", prev.get("maxOutput"))

    if idx >= 0:
        raw_records[idx] = updated
    else:
        raw_records = [x for x in raw_records if x.get("id") != model_id]
        raw_records.append(updated)
    ConfigStore(engine).set(name, "model_pool", json.dumps(raw_records, ensure_ascii=False))
    _EXACT_LLM_ROUTER.reset()
    eff_routes, _ = _effective_tier_routes()
    for tid, nids in eff_routes.items():
        if model_id in nids:
            await asyncio.to_thread(_apply_tier_nodes, tid, nids)
    dec_svc = open_capability_registry.get_definition("decision") or {}
    if dec_svc.get("bound_pool_node") == model_id:
        await asyncio.to_thread(
            open_capability_registry.upsert_service,
            name,
            {"id": "decision", "bind_pool_node": model_id, "adapter": "openai_structured"},
        )
    audit_store.record(
        name,
        "model_pool_update",
        model_id,
        {
            "upstream": upstream,
            "protocol": protocol,
            "thinking_protocol": thinking_protocol,
            "has_protocol_profile": bool(updated.get("protocol_profile")),
            "auth_mode": auth_mode,
            "weight": weight,
            "header_keys": sorted(merged_hdrs.keys()),
        },
    )
    return {"ok": True, "model": _mask_pool_entry_for_response(updated)}


async def ops_remove_pool_model(model_id: str, request: Request):
    name, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    from app.foundation import ConfigStore

    pool_map = _pool()
    if model_id not in pool_map:
        return JSONResponse({"error": "未找到对应的模型节点"}, 404)
    tdefs = _tier_defs()
    s1_cfg = load_system_one_router_config(engine, tdefs)
    llm_refs, _ = compute_resource_references(
        pool_map=pool_map,
        tier_defs=tdefs,
        sys1_cfg=s1_cfg,
        slot_bindings=CapabilityBindingStore(engine).list_bindings(),
        open_services=[],
    )
    refs = list(llm_refs.get(model_id) or [])
    if model_id == _backup_pool_id():
        refs.append({"kind": "backup", "id": "model_backup", "label": "全局热备节点"})
    if not refs:
        if any(model_id in nids for nids in _tier_routes().values()) or model_id in _tier_map().values():
            refs.append({"kind": "tier", "id": "route", "label": "逻辑模型路由"})
    if refs:
        labels = "、".join(r["label"] for r in refs)
        return JSONResponse(
            {
                "error": f"{model_id} 正被 {labels} 引用，请先在路由或编排中解绑后再删除",
                "referenced_by": refs,
            },
            409,
        )
    if len(pool_map) <= 1:
        return JSONResponse({"error": "资源库至少需保留 1 个可用大模型节点"}, 400)
    next_records = [x for x in _pool_raw_records() if x.get("id") != model_id]
    if model_id in _env_seed_models():
        next_records.append({"id": model_id, "_deleted": True})
    ConfigStore(engine).set(name, "model_pool", json.dumps(next_records, ensure_ascii=False))
    _EXACT_LLM_ROUTER.reset()
    audit_store.record(name, "model_pool_remove", model_id, {})
    return {"ok": True}


def _redact_model_probe_text(raw_text: str, secrets: list[str]) -> str:
    cleaned = scrub_secrets(str(raw_text or ""))
    for sec in secrets:
        s = str(sec or "").strip()
        if s and len(s) >= 4:
            cleaned = cleaned.replace(s, "[REDACTED]")
    return cleaned[:200]


def _parse_llm_reply_payload(r_json: dict) -> tuple[str, str, dict | None, str]:
    reply_text = ""
    reasoning_text = ""
    model_used = str(r_json.get("model") or "")
    usage = r_json.get("usage") if isinstance(r_json.get("usage"), dict) else None
    choices = r_json.get("choices")
    if isinstance(choices, list) and choices:
        msg_obj = (choices[0].get("message") or {}) if isinstance(choices[0], dict) else {}
        reply_text = str(msg_obj.get("content") or "")
        reasoning_text = str(msg_obj.get("reasoning_content") or msg_obj.get("reasoning") or "")
    elif isinstance(r_json.get("content"), list):
        reply_parts: list[str] = []
        think_parts: list[str] = []
        for blk in r_json["content"]:
            if not isinstance(blk, dict):
                continue
            btype = str(blk.get("type") or "")
            if btype == "thinking" and blk.get("thinking"):
                think_parts.append(str(blk["thinking"]))
            elif btype == "text" and blk.get("text"):
                reply_parts.append(str(blk["text"]))
        reply_text = "".join(reply_parts)
        reasoning_text = "\n".join(think_parts)
    return reply_text, reasoning_text, usage, model_used


async def _probe_llm_instance_once(
    client: httpx.AsyncClient,
    *,
    inst_url: str,
    protocol: str,
    upstream: str,
    base_headers: dict[str, str],
    default_key: str,
    inst_key: str,
    auth_mode: str,
    q_params: dict[str, str],
    probe_messages: list[dict],
    max_toks: int,
    effort_to_send: str = "",
    thinking_protocol: str = "auto",
    thinking_budget: int = 0,
    protocol_profile: dict | None = None,
    default_body: dict | None = None,
    secret_vals: list[str] | None = None,
    allow_internal_gateway: bool = False,
) -> dict:
    """向单个大模型完整实例地址直发真实推理探活/调试请求（零 /models 依赖，不拼接已有完整路径，支持协议级思考控制与逐字段降级）。"""
    if allow_internal_gateway:
        valid_ep = str(inst_url or "").strip().rstrip("/")
        if not valid_ep:
            return {"url": inst_url, "ok": False, "ms": 0, "error": "内部模型网关地址未配置"}
    else:
        valid_ep, ep_err = _validate_upstream_model_base_url(inst_url)
        if ep_err or not valid_ep:
            return {"url": inst_url, "ok": False, "ms": 0, "error": ep_err or "接口地址不合法"}

    proto = normalize_protocol(protocol)
    t_proto = normalize_thinking_protocol(thinking_protocol)
    raw_target = resolve_exact_llm_target_url(valid_ep, proto)
    target_url = append_query_params(raw_target, q_params)
    norm_base = append_query_params(_normalize_model_api_base(raw_target), q_params)

    req_headers = build_direct_llm_headers(
        protocol=proto,
        auth_mode=auth_mode,
        node_headers=base_headers,
        default_api_key=default_key,
        endpoint_api_key=inst_key,
        include_content_type=False,
    )
    secrets = list(secret_vals or [])
    for k_cand in (inst_key, default_key):
        sk = str(k_cand or "").strip()
        if sk:
            secrets.append(sk)

    pseudo_node = {
        "upstream": upstream,
        "protocol": proto,
        "thinking_protocol": t_proto,
        "protocol_profile": normalize_protocol_profile(protocol_profile),
        "default_body": default_body if isinstance(default_body, dict) else {},
    }
    pseudo_tier = {
        "id": "probe",
        "reasoning_effort": effort_to_send,
        "thinking_budget": normalize_thinking_budget(thinking_budget),
    }
    cur_body, cur_inj = apply_tier_request_overrides(
        {
            "model": strip_litellm_protocol_prefix(upstream),
            "max_tokens": max_toks,
            "messages": probe_messages,
        },
        pseudo_tier,
        pseudo_node,
    )
    is_qwen = is_qwen_model_node(pseudo_node)
    tried_fields: set[str] = set(cur_inj)
    dropped_accum: set[str] = set()
    t0 = time.time()
    try:
        r = await client.post(target_url, headers=req_headers, json=cur_body)
        cascade_steps = 0
        while r.status_code in (400, 422) and cur_inj and cascade_steps < 4:
            err_txt = str(getattr(r, "text", "") or "")
            step_out = advance_fallback_cascade_step(
                cascade_steps=cascade_steps,
                cur_body=cur_body,
                cur_inj=cur_inj,
                err_txt=err_txt,
                tried_fields=tried_fields,
                dropped_accum=dropped_accum,
                is_qwen_family=is_qwen,
                thinking_protocol=t_proto,
                effort=effort_to_send,
                write_cache=False,
            )
            if step_out is None:
                break
            cur_body, cur_inj, _ = step_out
            cascade_steps += 1
            r = await client.post(target_url, headers=req_headers, json=cur_body)
    except httpx.HTTPError as exc:
        return {
            "url": valid_ep,
            "target_url": target_url,
            "resolved_base_url": norm_base,
            "ok": False,
            "ms": int((time.time() - t0) * 1000),
            "error": _redact_model_probe_text(str(exc), secrets),
        }

    ms = int((time.time() - t0) * 1000)
    sent_params = extract_sent_thinking_params(cur_body)
    wrapped_auth = detect_gateway_wrapped_auth_error(r.status_code, getattr(r, "content", b"") or r.text)
    if wrapped_auth:
        return {
            "url": valid_ep,
            "target_url": target_url,
            "resolved_base_url": norm_base,
            "ok": False,
            "status_code": 401,
            "ms": ms,
            "sent_thinking_params": sent_params,
            "error": f"HTTP 401 (上游 500 包装鉴权失败): {_redact_model_probe_text(wrapped_auth, secrets)}",
        }
    if r.status_code != 200:
        return {
            "url": valid_ep,
            "target_url": target_url,
            "resolved_base_url": norm_base,
            "ok": False,
            "status_code": r.status_code,
            "ms": ms,
            "sent_thinking_params": sent_params,
            "error": f"HTTP {r.status_code}: {_redact_model_probe_text(r.text, secrets)}",
        }
    reply_text, reasoning_text, usage, model_used = ("", "", None, "")
    try:
        r_json = r.json()
        if isinstance(r_json, dict):
            reply_text, reasoning_text, usage, model_used = _parse_llm_reply_payload(r_json)
    except ValueError:
        pass
    thinking_detected, reasoning_chars = detect_thinking_output(reply_text, reasoning_text, usage=usage)
    return {
        "url": valid_ep,
        "target_url": target_url,
        "resolved_base_url": norm_base,
        "ok": True,
        "status_code": r.status_code,
        "ms": ms,
        "reply": reply_text,
        "reasoning_content": reasoning_text,
        "thinking_detected": thinking_detected,
        "reasoning_chars": reasoning_chars,
        "sent_thinking_params": sent_params,
        "usage": usage,
        "model": model_used,
    }


_TINY_VISION_PROBE_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAIAAAD8GO2jAAAAJklEQVR42u3NMQ0AAAwDoPo33arYsQQMkB6LQCAQCAQCgUAg+BIMi1X0ptsIcT0AAAAASUVORK5CYII="
)


def _is_vision_ocr_probe_node(pool_id: str, upstream_name: str = "") -> bool:
    """判断节点是否绑定了 vision_ocr 能力槽位或属于专用视觉 OCR 模型（此类模型测速须携带合法 32×32 RGB PNG 图片载荷）。"""
    pid = str(pool_id or "").strip()
    up = str(upstream_name or "").strip().lower()
    if any(tok in f"{pid.lower()} {up}" for tok in ("paddleocr", "vision_ocr", "vision-ocr", "ocr-vl", "ocr_vl")):
        return True
    if pid:
        try:
            for b in CapabilityBindingStore(engine).list_bindings():
                if (
                    str(b.get("slot_id") or "").strip().lower() == "vision_ocr"
                    and str(b.get("target_type") or "").strip().lower() == "model_node"
                    and str(b.get("model_node_id") or "").strip() == pid
                ):
                    return True
        except Exception as exc:
            logger.warning("查询 vision_ocr 能力槽绑定失败: %s", exc)
    return False


def _build_vision_ocr_probe_messages(protocol: str = "openai") -> list[dict]:
    if normalize_protocol(protocol) == "anthropic":
        return [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "识别图片文字"},
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/png",
                            "data": _TINY_VISION_PROBE_PNG_B64,
                        },
                    },
                ],
            }
        ]
    return [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "识别图片文字"},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{_TINY_VISION_PROBE_PNG_B64}"},
                },
            ],
        }
    ]


async def ops_model_test(tier_id: str, request: Request):
    """在线拨测与沙箱实测：支持逻辑模型池（经 LiteLLM）或候选节点，支持传入自定义 prompt/messages 与返回思考正文。"""
    _name, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    req_body: dict = {}
    if request.method == "POST":
        try:
            raw_b = await request.body()
            if raw_b and raw_b.strip():
                parsed_b = json.loads(raw_b)
                if isinstance(parsed_b, dict):
                    req_body = parsed_b
        except Exception:
            req_body = {}

    tdefs = _tier_defs()
    tdefs_by_id = {t["id"]: t for t in tdefs}
    tmap = _tier_map()
    pool_map = _pool()
    valid_tiers = set(tdefs_by_id.keys())

    is_candidate_node = tier_id not in valid_tiers and tier_id in pool_map
    if tier_id in valid_tiers:
        pool_id = tmap.get(tier_id) or tmap.get(_primary_model_id())
        m = pool_map.get(pool_id) or {}
    elif is_candidate_node:
        pool_id = tier_id
        m = pool_map.get(tier_id) or {}
    else:
        return JSONResponse({"error": f"未知逻辑模型: {tier_id}"}, 400)

    upstream_name = str(m.get("upstream") or "").strip()
    out: dict = {
        "tier": tier_id,
        "pool": pool_id,
        "upstream": upstream_name,
    }
    custom_prompt = str(req_body.get("prompt") or "").strip()
    custom_msgs = req_body.get("messages") if isinstance(req_body.get("messages"), list) and req_body.get("messages") else None
    is_playground = bool(custom_prompt or custom_msgs)
    is_ocr_node = (not is_playground) and _is_vision_ocr_probe_node(pool_id, upstream_name)
    probe_proto = normalize_protocol(m.get("protocol")) if (is_candidate_node and _node_endpoints(m)) else "openai"
    probe_messages = (
        custom_msgs
        if custom_msgs is not None
        else (
            [{"role": "user", "content": custom_prompt}]
            if custom_prompt
            else (_build_vision_ocr_probe_messages(protocol=probe_proto) if is_ocr_node else [{"role": "user", "content": "回复一个字：ok"}])
        )
    )
    try:
        max_toks = max(1, min(4096, int(req_body.get("max_tokens") or (1024 if is_playground else 16))))
    except (TypeError, ValueError):
        max_toks = 1024 if is_playground else 16
    tier_def = tdefs_by_id.get(tier_id)
    tier_effort = ""
    if "reasoning_effort" in req_body and req_body.get("reasoning_effort") is not None:
        tier_effort = normalize_reasoning_effort(req_body.get("reasoning_effort"))
    elif tier_def:
        tier_effort = normalize_reasoning_effort(
            tier_def.get("reasoning_effort"),
            tier_id=tier_id,
            legacy_thinking_mode=tier_def.get("thinking_mode"),
        )
    out["reasoning_effort"] = tier_effort

    sent_thinking_params: dict = {}

    async def _post_chat_with_reasoning_fallback(
        client: httpx.AsyncClient,
        target_url: str,
        req_headers: dict[str, str],
        model_name: str,
        *,
        override_tdef: dict | None = None,
        override_node: dict | None = None,
    ) -> httpx.Response:
        nonlocal sent_thinking_params
        eff_node = override_node if isinstance(override_node, dict) else (m if isinstance(m, dict) else None)
        base_tdef = override_tdef if isinstance(override_tdef, dict) else (tier_def or {"id": tier_id})
        if override_tdef is not None:
            effort_to_send = normalize_reasoning_effort(
                override_tdef.get("reasoning_effort"),
                tier_id=str(override_tdef.get("id") or model_name),
                legacy_thinking_mode=override_tdef.get("thinking_mode"),
            )
            eff_tdef = {**base_tdef, "reasoning_effort": effort_to_send}
        else:
            effort_to_send = tier_effort if is_playground else (tier_effort or "minimal")
            eff_tdef = {**base_tdef, "reasoning_effort": effort_to_send}
        cur_body, cur_inj = apply_tier_request_overrides(
            {
                "model": model_name,
                "max_tokens": max_toks,
                "messages": probe_messages,
            },
            eff_tdef,
            eff_node,
        )
        is_qwen = is_qwen_model_node(eff_node)
        t_proto = normalize_thinking_protocol((eff_node or {}).get("thinking_protocol") if isinstance(eff_node, dict) else "auto")
        tried_fields: set[str] = set(cur_inj)
        dropped_accum: set[str] = set()
        resp = await client.post(target_url, headers=req_headers, json=cur_body)
        cascade_steps = 0
        while resp.status_code in (400, 422) and cur_inj and cascade_steps < 4:
            err_txt = str(getattr(resp, "text", "") or "")
            step_out = advance_fallback_cascade_step(
                cascade_steps=cascade_steps,
                cur_body=cur_body,
                cur_inj=cur_inj,
                err_txt=err_txt,
                tried_fields=tried_fields,
                dropped_accum=dropped_accum,
                is_qwen_family=is_qwen,
                thinking_protocol=t_proto,
                effort=effort_to_send,
                write_cache=False,
            )
            if step_out is None:
                break
            cur_body, cur_inj, _ = step_out
            cascade_steps += 1
            resp = await client.post(target_url, headers=req_headers, json=cur_body)
        sent_thinking_params = extract_sent_thinking_params(cur_body)
        return resp

    secret_vals: list[str] = [_LITELLM_KEY]
    started = time.time()
    gw_timeout = float(load_gateway_resilience(engine).get("timeout_sec") or 30)

    cand_eps = [ep for ep in _node_endpoints(m) if ep.get("url")] if is_candidate_node else []
    if is_candidate_node and cand_eps:
        q_params = _normalize_kv_dict(m.get("query_params"))
        env_extra = parse_env_extra_headers()
        node_hdrs = m.get("headers") if isinstance(m.get("headers"), dict) else {}
        req_headers: dict[str, str] = {
            **env_extra,
            **{str(k).strip(): str(v) for k, v in node_hdrs.items() if str(k).strip()},
        }
        secret_vals.extend(str(v) for v in req_headers.values())
        raw_key = str(m.get("api_key") or "").strip()
        if raw_key:
            secret_vals.append(raw_key)
        auth_mode = normalize_auth_mode(
            m.get("auth_mode"),
            has_api_key=bool(raw_key),
            has_headers=bool(req_headers),
            has_query=bool(q_params),
        )
        proto = normalize_protocol(m.get("protocol"))
        target_model = upstream_name or tier_id
        effort_to_send = tier_effort if is_playground else (tier_effort or "minimal")
        default_body = m.get("default_body") if isinstance(m.get("default_body"), dict) else {}

        inst_results: list[dict] = []
        async with httpx.AsyncClient(timeout=min(gw_timeout, 60.0), follow_redirects=False) as client:
            for ep in cand_eps:
                res = await _probe_llm_instance_once(
                    client,
                    inst_url=ep["url"],
                    protocol=proto,
                    upstream=target_model,
                    base_headers=req_headers,
                    default_key=raw_key,
                    inst_key=str(ep.get("api_key") or ""),
                    auth_mode=auth_mode,
                    q_params=q_params,
                    probe_messages=probe_messages,
                    max_toks=max_toks,
                    effort_to_send=effort_to_send,
                    thinking_protocol=normalize_thinking_protocol(m.get("thinking_protocol")),
                    thinking_budget=normalize_thinking_budget((tier_def or {}).get("thinking_budget")),
                    protocol_profile=normalize_protocol_profile(
                        req_body.get("protocol_profile")
                        if "protocol_profile" in req_body
                        else m.get("protocol_profile")
                    ),
                    default_body=default_body,
                    secret_vals=secret_vals,
                )
                inst_results.append({k: res.get(k) for k in ("url", "target_url", "ok", "ms", "status_code", "error") if res.get(k) is not None})
                if res.get("ok") and "reply" not in out:
                    out["hit_url"] = res.get("target_url") or res.get("url")
                    out["resolved_base_url"] = res.get("resolved_base_url")
                    reply_text = str(res.get("reply") or "")
                    reasoning_text = str(res.get("reasoning_content") or "")
                    thinking_detected = bool(res.get("thinking_detected"))
                    reasoning_chars = int(res.get("reasoning_chars") or 0)
                    if res.get("model"):
                        out["model"] = str(res["model"])
                    if isinstance(res.get("usage"), dict):
                        out["usage"] = res["usage"]
                    out.update(
                        ok=True,
                        ms=int(res.get("ms") or ((time.time() - started) * 1000)),
                        snippet=str(reply_text or reasoning_text)[:120],
                        reply=reply_text,
                        reasoning_content=reasoning_text,
                        thinking_detected=thinking_detected,
                        reasoning_chars=reasoning_chars,
                        sent_thinking_params=res.get("sent_thinking_params") or {},
                    )
                    if is_playground:
                        break
        out["instances"] = inst_results
        if out.get("ok"):
            if (
                is_candidate_node
                and cand_eps
                and out.get("resolved_base_url")
                and not urllib.parse.urlsplit(cand_eps[0]["url"]).path.strip("/")
            ):
                from app.foundation import ConfigStore

                healed = str(out["resolved_base_url"]).strip()
                raw_records = _pool_raw_records()
                for rec in raw_records:
                    if rec.get("id") == pool_id and not rec.get("_deleted"):
                        rec["endpoint_url"] = healed
                        rec["base_url"] = healed
                        if isinstance(rec.get("endpoints"), list) and rec["endpoints"]:
                            rec["endpoints"][0]["url"] = healed
                        ConfigStore(engine).set(_name or "admin", "model_pool", json.dumps(raw_records, ensure_ascii=False))
                        _EXACT_LLM_ROUTER.reset()
                        break
            out["ms"] = int((time.time() - started) * 1000)
            return out
        first_err = next((x.get("error") for x in inst_results if x.get("error")), "上游未返回 200")
        out.update(ok=False, ms=int((time.time() - started) * 1000), error=first_err)
        return out

    if is_candidate_node:
        litellm_hdrs = {"Authorization": f"Bearer {_LITELLM_KEY}"}
        try:
            async with httpx.AsyncClient(timeout=min(gw_timeout, 60.0)) as client:
                r = await _post_chat_with_reasoning_fallback(
                    client, f"{_LITELLM}/chat/completions", litellm_hdrs, tier_id
                )
                if r.status_code in (400, 404) and upstream_name and upstream_name != tier_id:
                    r = await _post_chat_with_reasoning_fallback(
                        client, f"{_LITELLM}/chat/completions", litellm_hdrs, upstream_name
                    )
        except httpx.HTTPError as exc:
            out.update(ok=False, error=_redact_model_probe_text(str(exc), secret_vals))
            return out
    else:
        bound_nodes = _resolve_exact_tier_nodes(tier_id, allow_disabled=True)
        if should_use_direct_llm_router(bound_nodes, tier_def):
            resilience_cfg = load_gateway_resilience(engine)
            fallback_tier_id = str((tier_def or {}).get("fallbackTier") or "").strip()
            if fallback_tier_id == tier_id:
                fallback_tier_id = ""
            fb_tier_def = tdefs_by_id.get(fallback_tier_id) if fallback_tier_id else None
            fb_nodes = _resolve_exact_tier_nodes(fallback_tier_id, allow_disabled=True) if fallback_tier_id else []
            secret_vals.extend(collect_exact_node_secrets([*bound_nodes, *fb_nodes]))

            effort_to_send = tier_effort if is_playground else (tier_effort or "minimal")
            eff_tier_def = {**(tier_def or {"id": tier_id}), "reasoning_effort": effort_to_send}
            probe_base_req: dict = {
                "model": tier_id,
                "max_tokens": max_toks,
                "messages": probe_messages,
            }
            if isinstance(req_body.get("thinking"), dict):
                probe_base_req["thinking"] = req_body["thinking"]
            dispatch_res = await dispatch_exact_tier_sync(
                tier_id=tier_id,
                base_req=probe_base_req,
                tier_def=eff_tier_def,
                bound_nodes=bound_nodes,
                resilience_cfg=resilience_cfg,
                has_fallback_tier=bool(fallback_tier_id),
                skip_cache_write=is_playground,
            )
            r = dispatch_res.get("response")
            matched_cand = dispatch_res.get("candidate")
            if isinstance(dispatch_res.get("sent_thinking_params"), dict):
                sent_thinking_params = dict(dispatch_res["sent_thinking_params"])
            if dispatch_res.get("failed_retryable") and fallback_tier_id:
                if should_use_direct_llm_router(fb_nodes, fb_tier_def):
                    fb_res = await dispatch_exact_tier_sync(
                        tier_id=fallback_tier_id,
                        base_req={**probe_base_req, "model": fallback_tier_id},
                        tier_def=fb_tier_def,
                        bound_nodes=fb_nodes,
                        resilience_cfg=resilience_cfg,
                        has_fallback_tier=False,
                    )
                    fb_r = fb_res.get("response")
                    if fb_r is not None and (r is None or fb_r.status_code < 500):
                        r = fb_r
                        matched_cand = fb_res.get("candidate")
                        if isinstance(fb_res.get("sent_thinking_params"), dict):
                            sent_thinking_params = dict(fb_res["sent_thinking_params"])
                        out["fallback_tier"] = fallback_tier_id
                    elif fb_res.get("error") and r is None:
                        dispatch_res = fb_res
                else:
                    litellm_hdrs = {"Authorization": f"Bearer {_LITELLM_KEY}"}
                    try:
                        async with httpx.AsyncClient(timeout=max(30.0, min(gw_timeout, 120.0))) as client:
                            fb_r = await _post_chat_with_reasoning_fallback(
                                client,
                                f"{_LITELLM}/chat/completions",
                                litellm_hdrs,
                                fallback_tier_id,
                                override_tdef=fb_tier_def,
                                override_node=(fb_nodes[0] if fb_nodes else None),
                            )
                        if r is None or fb_r.status_code < 500:
                            r = fb_r
                            matched_cand = None
                            out["fallback_tier"] = fallback_tier_id
                    except httpx.HTTPError as fb_exc:
                        if r is None:
                            out.update(
                                ok=False,
                                ms=int((time.time() - started) * 1000),
                                error=_redact_model_probe_text(str(fb_exc), secret_vals),
                            )
                            return out

            if isinstance(matched_cand, dict):
                if matched_cand.get("target_url"):
                    out["hit_url"] = matched_cand["target_url"]
                if matched_cand.get("node_id"):
                    out["pool"] = matched_cand["node_id"]
                if matched_cand.get("upstream"):
                    out["upstream"] = matched_cand["upstream"]
            if r is None:
                out.update(
                    ok=False,
                    ms=int((time.time() - started) * 1000),
                    error=_redact_model_probe_text(str(dispatch_res.get("error") or "上游不可达"), secret_vals),
                )
                return out
        else:
            litellm_hdrs = {"Authorization": f"Bearer {_LITELLM_KEY}"}
            try:
                async with httpx.AsyncClient(timeout=max(30.0, min(gw_timeout, 120.0))) as client:
                    r = await _post_chat_with_reasoning_fallback(
                        client, f"{_LITELLM}/chat/completions", litellm_hdrs, tier_id
                    )
            except httpx.HTTPError as exc:
                out.update(ok=False, error=_redact_model_probe_text(str(exc), secret_vals))
                return out

    out["ms"] = int((time.time() - started) * 1000)
    raw_resp_text = getattr(r, "text", None)
    if not isinstance(raw_resp_text, str):
        raw_bytes = getattr(r, "content", b"")
        raw_resp_text = raw_bytes.decode("utf-8", errors="replace") if isinstance(raw_bytes, (bytes, bytearray)) else str(raw_bytes or "")
    wrapped_auth_err = detect_gateway_wrapped_auth_error(r.status_code, raw_resp_text)
    if wrapped_auth_err:
        out.update(
            ok=False,
            error=f"HTTP 401 (上游 500 包装鉴权失败): {_redact_model_probe_text(wrapped_auth_err, secret_vals)}",
        )
        return out
    if r.status_code != 200:
        out.update(
            ok=False,
            error=f"HTTP {r.status_code}: {_redact_model_probe_text(raw_resp_text, secret_vals)}",
        )
        return out
    usage = None
    try:
        j_fn = getattr(r, "json", None)
        r_json = j_fn() if callable(j_fn) else json.loads(raw_resp_text)
        reply_text, reasoning_text, usage, model_used = _parse_llm_reply_payload(r_json) if isinstance(r_json, dict) else ("", "", None, "")
        snippet = str(reply_text or reasoning_text)[:120]
        if model_used:
            out["model"] = model_used
        if usage is not None:
            out["usage"] = usage
    except ValueError:
        reply_text = ""
        reasoning_text = ""
        snippet = ""
    thinking_detected, reasoning_chars = detect_thinking_output(reply_text, reasoning_text, usage=usage)
    out.update(
        ok=True,
        snippet=snippet,
        reply=reply_text,
        reasoning_content=reasoning_text,
        thinking_detected=thinking_detected,
        reasoning_chars=reasoning_chars,
        sent_thinking_params=sent_thinking_params,
    )
    return out


def _resolve_draft_probe_params(body: dict) -> tuple[dict | None, JSONResponse | None]:
    """解析模型连接拨测与协议自动探测的共同入参（支持已落库 model_id、env 网关种子节点或未落库草稿节点）。"""
    explicit_model_id = str(body.get("model_id") or "").strip()
    lookup_id = explicit_model_id or str(body.get("clone_from_id") or "").strip()
    pool_map = _pool()
    existing_node = pool_map.get(lookup_id) or {}
    upstream = str(body.get("upstream") or body.get("model") or existing_node.get("upstream") or "").strip()
    if not upstream:
        return None, JSONResponse({"error": "要填真实上游模型名"}, 400)

    raw_eps = body.get("endpoints")
    prev_eps = (
        [ep for ep in _node_endpoints(existing_node) if str(ep.get("url") or "").strip()]
        if existing_node
        else []
    )
    ep_list: list[dict] = []
    if isinstance(raw_eps, list) and raw_eps:
        ep_list, ep_err = _normalize_endpoints_input(raw_eps, 1, prev_eps=prev_eps)
        if ep_err is not None:
            return None, ep_err
    via_litellm = False
    litellm_model = ""
    if not ep_list:
        raw_url = str(
            body.get("endpoint_url")
            or body.get("base_url")
            or existing_node.get("endpoint_url")
            or existing_node.get("base_url")
            or ""
        ).strip()
        if raw_url:
            ep_list = [{"url": raw_url, "weight": 1}]
        elif prev_eps:
            ep_list = prev_eps
        elif explicit_model_id and explicit_model_id in pool_map:
            via_litellm = True
            litellm_model = explicit_model_id
        else:
            return None, JSONResponse({"error": "至少需要填写 1 个实例接口地址"}, 400)

    q_params = _normalize_kv_dict(body.get("query_params") if "query_params" in body else existing_node.get("query_params"))
    api_key = str(body.get("api_key") or "").strip()
    if api_key in ("******", "") and lookup_id and existing_node.get("api_key"):
        if api_key == "******" or body.get("clone_from_id") or ("api_key" not in body):
            api_key = str(existing_node.get("api_key") or "").strip()
    env_extra = parse_env_extra_headers()
    merged_custom_hdrs = (
        _merge_model_headers(body.get("headers"), existing_node.get("headers"))
        if "headers" in body
        else (dict(existing_node.get("headers") or {}) if isinstance(existing_node.get("headers"), dict) else {})
    )
    custom_hdrs = {**env_extra, **merged_custom_hdrs}
    secret_vals = [str(v) for v in custom_hdrs.values()] + [str(v) for v in q_params.values()]
    if api_key:
        secret_vals.append(api_key)
    auth_mode = normalize_auth_mode(
        body.get("auth_mode") if "auth_mode" in body else existing_node.get("auth_mode"),
        has_api_key=bool(api_key),
        has_headers=bool(custom_hdrs),
        has_query=bool(q_params),
    )
    proto = normalize_protocol(body.get("protocol") if "protocol" in body else existing_node.get("protocol"))
    thinking_proto = normalize_thinking_protocol(
        body.get("thinking_protocol") if "thinking_protocol" in body else existing_node.get("thinking_protocol")
    )
    protocol_profile = normalize_protocol_profile(
        body.get("protocol_profile")
        if "protocol_profile" in body
        else (existing_node.get("protocol_profile") if explicit_model_id else None)
    )
    try:
        default_body = _normalize_default_body_dict(
            body.get("default_body") if "default_body" in body else existing_node.get("default_body")
        )
    except ValueError:
        default_body = {}
    return {
        "lookup_id": lookup_id,
        "existing_node": existing_node,
        "upstream": upstream,
        "ep_list": ep_list,
        "via_litellm": via_litellm,
        "litellm_model": litellm_model,
        "q_params": q_params,
        "api_key": api_key,
        "custom_hdrs": custom_hdrs,
        "secret_vals": secret_vals,
        "auth_mode": auth_mode,
        "proto": proto,
        "thinking_proto": thinking_proto,
        "protocol_profile": protocol_profile,
        "default_body": default_body,
    }, None


async def ops_probe_draft_pool_model(request: Request):
    """未落库草稿节点连接拨测：直接向每个完整实例地址发 max_tokens=1 真实请求探活（支持 env 种子节点透明经由内嵌模型网关探测）。"""
    _name, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, 400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "bad json"}, 400)

    params, p_err = _resolve_draft_probe_params(body)
    if p_err is not None or params is None:
        return p_err

    started = time.time()
    inst_results: list[dict] = []
    is_draft_ocr = _is_vision_ocr_probe_node(params["lookup_id"], params["upstream"])
    draft_probe_proto = "openai" if params["via_litellm"] else params["proto"]
    draft_probe_msgs = (
        _build_vision_ocr_probe_messages(protocol=draft_probe_proto)
        if is_draft_ocr
        else [{"role": "user", "content": "hi"}]
    )
    draft_max_toks = 16 if is_draft_ocr else 1
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=False) as client:
        if params["via_litellm"]:
            gw_url = f"{_LITELLM}/chat/completions"
            gw_secrets = [*params["secret_vals"], _LITELLM_KEY] if _LITELLM_KEY else list(params["secret_vals"])
            res = await _probe_llm_instance_once(
                client,
                inst_url=gw_url,
                protocol="openai",
                upstream=params["litellm_model"],
                base_headers={},
                default_key=_LITELLM_KEY,
                inst_key="",
                auth_mode="bearer" if _LITELLM_KEY else "none",
                q_params={},
                probe_messages=draft_probe_msgs,
                max_toks=draft_max_toks,
                thinking_protocol=params["thinking_proto"],
                protocol_profile=params["protocol_profile"],
                default_body=params["default_body"],
                secret_vals=gw_secrets,
                allow_internal_gateway=True,
            )
            if (
                not res.get("ok")
                and res.get("status_code") in (400, 404)
                and params["upstream"]
                and params["upstream"] != params["litellm_model"]
            ):
                res = await _probe_llm_instance_once(
                    client,
                    inst_url=gw_url,
                    protocol="openai",
                    upstream=params["upstream"],
                    base_headers={},
                    default_key=_LITELLM_KEY,
                    inst_key="",
                    auth_mode="bearer" if _LITELLM_KEY else "none",
                    q_params={},
                    probe_messages=draft_probe_msgs,
                    max_toks=draft_max_toks,
                    thinking_protocol=params["thinking_proto"],
                    protocol_profile=params["protocol_profile"],
                    default_body=params["default_body"],
                    secret_vals=gw_secrets,
                    allow_internal_gateway=True,
                )
            inst_results.append({
                "url": gw_url,
                "target_url": res.get("target_url") or gw_url,
                "ok": bool(res.get("ok")),
                "ms": int(res.get("ms") or 0),
                **({"status_code": res["status_code"]} if res.get("status_code") is not None else {}),
                **({"error": res["error"]} if res.get("error") else {}),
            })
        else:
            for ep in params["ep_list"]:
                res = await _probe_llm_instance_once(
                    client,
                    inst_url=ep["url"],
                    protocol=params["proto"],
                    upstream=params["upstream"],
                    base_headers=params["custom_hdrs"],
                    default_key=params["api_key"],
                    inst_key=str(ep.get("api_key") or ""),
                    auth_mode=params["auth_mode"],
                    q_params=params["q_params"],
                    probe_messages=draft_probe_msgs,
                    max_toks=draft_max_toks,
                    thinking_protocol=params["thinking_proto"],
                    protocol_profile=params["protocol_profile"],
                    default_body=params["default_body"],
                    secret_vals=params["secret_vals"],
                )
                inst_results.append({
                    "url": res.get("url") or ep["url"],
                    "target_url": res.get("target_url") or ep["url"],
                    "ok": bool(res.get("ok")),
                    "ms": int(res.get("ms") or 0),
                    **({"status_code": res["status_code"]} if res.get("status_code") is not None else {}),
                    **({"error": res["error"]} if res.get("error") else {}),
                })

    total_ms = int((time.time() - started) * 1000)
    ok_all = bool(inst_results) and all(x["ok"] for x in inst_results)
    first_ok = next((x for x in inst_results if x["ok"]), None)
    first_fail = next((x for x in inst_results if not x["ok"]), None)
    return {
        "ok": ok_all,
        "ms": (first_ok["ms"] if first_ok else total_ms),
        "healthy_count": sum(1 for x in inst_results if x["ok"]),
        "total_count": len(inst_results),
        "hit_url": (first_ok or inst_results[0]).get("target_url", ""),
        "resolved_base_url": "" if params["via_litellm"] else _normalize_model_api_base(params["ep_list"][0]["url"]),
        "via_gateway": params["via_litellm"],
        "upstream": params["upstream"],
        "instances": inst_results,
        **({"error": first_fail["error"]} if (not ok_all and first_fail and first_fail.get("error")) else {}),
    }


async def ops_probe_pool_model_protocol(request: Request):
    """主动行为实证探测模型节点的请求/响应协议画像（自动识别静默吞参、关思考真实写法、reasoning_effort 合法枚举、流式用量与思考字段；env 种子节点透明经由内嵌网关探测）。"""
    actor, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, 400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "bad json"}, 400)

    params, p_err = _resolve_draft_probe_params(body)
    if p_err is not None or params is None:
        return p_err

    if params["via_litellm"]:
        target_url = f"{_LITELLM}/chat/completions"
        req_headers = {"Authorization": f"Bearer {_LITELLM_KEY}"} if _LITELLM_KEY else {}
        secrets = [*params["secret_vals"], _LITELLM_KEY] if _LITELLM_KEY else list(params["secret_vals"])
        probe_proto = "openai"
        probe_model = params["litellm_model"]
    else:
        ep0 = params["ep_list"][0]
        valid_ep, ep_err = _validate_upstream_model_base_url(ep0["url"])
        if ep_err or not valid_ep:
            return JSONResponse({"error": ep_err or "接口地址不合法"}, 400)

        raw_target = resolve_exact_llm_target_url(valid_ep, params["proto"])
        target_url = append_query_params(raw_target, params["q_params"])
        req_headers = build_direct_llm_headers(
            protocol=params["proto"],
            auth_mode=params["auth_mode"],
            node_headers=params["custom_hdrs"],
            default_api_key=params["api_key"],
            endpoint_api_key=str(ep0.get("api_key") or ""),
            include_content_type=False,
        )
        secrets = list(params["secret_vals"])
        if ep0.get("api_key"):
            secrets.append(str(ep0["api_key"]).strip())
        probe_proto = params["proto"]
        probe_model = params["upstream"]

    async with httpx.AsyncClient(timeout=45.0, follow_redirects=False) as client:
        res = await probe_llm_protocol_profile(
            client,
            target_url=target_url,
            req_headers=req_headers,
            upstream=probe_model,
            protocol=probe_proto,
            default_body=params["default_body"],
            secret_vals=secrets,
        )
        if (
            params["via_litellm"]
            and not res.get("ok")
            and params["upstream"]
            and params["upstream"] != probe_model
            and isinstance(res.get("traces"), list)
            and res["traces"]
            and res["traces"][0].get("status") in (400, 404)
        ):
            res = await probe_llm_protocol_profile(
                client,
                target_url=target_url,
                req_headers=req_headers,
                upstream=params["upstream"],
                protocol=probe_proto,
                default_body=params["default_body"],
                secret_vals=secrets,
            )

    saved = False
    model_id = str(body.get("model_id") or "").strip()
    if res.get("ok") and body.get("save") and model_id and model_id in _pool():
        from app.foundation import ConfigStore

        raw_records = _pool_raw_records()
        idx = next((i for i, x in enumerate(raw_records) if x.get("id") == model_id and not x.get("_deleted")), -1)
        if idx >= 0:
            raw_records[idx]["protocol_profile"] = res["protocol_profile"]
        else:
            seed_entry = dict(_env_seed_models().get(model_id) or {})
            if seed_entry:
                seed_entry["protocol_profile"] = res["protocol_profile"]
                raw_records = [x for x in raw_records if x.get("id") != model_id]
                raw_records.append(seed_entry)
        ConfigStore(engine).set(actor, "model_pool", json.dumps(raw_records, ensure_ascii=False))
        _EXACT_LLM_ROUTER.reset()
        saved = True
        audit_store.record(
            actor,
            "model_pool_probe_protocol",
            model_id,
            {
                "upstream": params["upstream"],
                "probe_summary": str((res.get("protocol_profile") or {}).get("probe_summary") or ""),
            },
        )

    return {
        **res,
        "target_url": target_url,
        "upstream": params["upstream"],
        "via_gateway": params["via_litellm"],
        "saved": saved,
    }


def _sync_tier_routes_into_defs(
    conf_store: ConfigStore,
    actor: str,
    explicit_routes: dict[str, list[str]],
    *,
    fast_ptc_default: bool | None = None,
) -> list[dict]:
    """保持 model_tier_defs 与兼容接口 model_pool_routes 严格同源，消除双写分叉。"""
    pool_map = _pool()
    cur_defs = _tier_defs()
    updated_defs: list[dict] = []
    for t in cur_defs:
        tid = t["id"]
        old_w = {
            str(n.get("id") or "").strip(): int(n.get("weight") or 1)
            for n in (t.get("nodes") or [])
            if isinstance(n, dict) and str(n.get("id") or "").strip()
        }
        node_ids = explicit_routes.get(tid)
        if isinstance(node_ids, list):
            new_nodes = [
                {
                    "id": nid,
                    "weight": old_w.get(nid, int((pool_map.get(nid) or {}).get("weight") or 1)),
                }
                for nid in node_ids
                if nid in pool_map
            ]
        else:
            new_nodes = list(t.get("nodes") or [])
        nt = {**t, "nodes": new_nodes}
        if tid == "dsh-fast" and fast_ptc_default is not None:
            nt["ptc_enabled"] = bool(fast_ptc_default)
        updated_defs.append(nt)
    conf_store.set(actor, MODEL_TIER_DEFS_KEY, json.dumps(updated_defs, ensure_ascii=False))
    return updated_defs


async def ops_set_tier(request: Request):
    name, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, 400)
    from app.foundation import ConfigStore

    conf_store = ConfigStore(engine)
    flags_updated = False
    fast_ptc_val: bool | None = None
    if "fast_mode_ptc_default" in body:
        fast_ptc_val = bool(body.get("fast_mode_ptc_default"))
        conf_store.set(name, "fast_mode_ptc_default", "1" if fast_ptc_val else "0")
        flags_updated = True
    if "auto_thinking_upgrade" in body:
        auto_up = bool(body.get("auto_thinking_upgrade"))
        conf_store.set(name, "auto_thinking_upgrade", "1" if auto_up else "0")
        tdefs_cur = _tier_defs()
        s1_cur = load_system_one_router_config(engine, tdefs_cur)
        s1_cur["enabled"] = auto_up
        save_system_one_router_config(engine, name, s1_cur, tiers=tdefs_cur, pool_map=_pool())
        flags_updated = True

    raw_routes = body.get("pool_routes")
    raw_mapping = body.get("mapping")
    if not raw_routes and not raw_mapping and body.get("primary_pool"):
        raw_mapping = {_primary_model_id(): str(body["primary_pool"]).strip()}

    wanted_routes: dict[str, list[str]] = {}
    if isinstance(raw_routes, dict):
        for tid, val in raw_routes.items():
            if isinstance(val, list):
                wanted_routes[str(tid)] = [str(x).strip() for x in val if str(x).strip()]
            elif isinstance(val, str):
                wanted_routes[str(tid)] = [val.strip()] if val.strip() else []
    if isinstance(raw_mapping, dict):
        for tid, val in raw_mapping.items():
            if str(tid) in wanted_routes:
                continue
            if isinstance(val, list):
                wanted_routes[str(tid)] = [str(x).strip() for x in val if str(x).strip()]
            elif isinstance(val, str) and val.strip():
                wanted_routes[str(tid)] = [val.strip()]

    if not wanted_routes:
        if flags_updated:
            _sync_tier_routes_into_defs(
                conf_store, name, _tier_routes(), fast_ptc_default=fast_ptc_val
            )
            eff_routes, _ = _effective_tier_routes()
            all_cfg = conf_store.get_all()
            return {
                "ok": True,
                "applied": {},
                "pool_routes": _tier_routes(),
                "effective_routes": eff_routes,
                "backup_pool": _backup_pool_id(),
                "fast_mode_ptc_default": parse_fast_mode_ptc_default(all_cfg.get("fast_mode_ptc_default")),
                "auto_thinking_upgrade": str(all_cfg.get("auto_thinking_upgrade") or "0").strip().lower() in ("1", "true", "yes"),
            }
        return JSONResponse(
            {"error": "mapping 或 pool_routes 不能为空", "code": "invalid_mapping"}, 400)
    valid_tiers = {t["id"]: t for t in _tier_defs()}
    bad_tier = [t for t in wanted_routes if t not in valid_tiers]
    if bad_tier:
        return JSONResponse(
            {"error": f"未知逻辑模型池: {', '.join(bad_tier)}"}, 400)
    pool_map = _pool()
    bad_pool = [
        p
        for nlist in wanted_routes.values()
        for p in nlist
        if p not in pool_map
    ]
    if bad_pool:
        return JSONResponse(
            {"error": f"池里没有: {', '.join(sorted(set(bad_pool)))}"}, 400)
    primary_id = _primary_model_id()
    if primary_id in wanted_routes and not wanted_routes[primary_id]:
        return JSONResponse(
            {"error": f"主力通用池 {primary_id} 至少需要绑定 1 个上游节点"}, 400)
    if "backup_pool" in body:
        bp = str(body.get("backup_pool") or "").strip()
        if bp and bp not in pool_map:
            return JSONResponse({"error": f"模型池里没有热备模型: {bp}"}, 400)
        ConfigStore(engine).set(name, "model_backup", bp)
        audit_store.record(name, "model_backup", primary_id, {"backup": bp})

    explicit_routes = _tier_routes()
    for tid, nlist in wanted_routes.items():
        dedup = []
        for x in nlist:
            if x not in dedup:
                dedup.append(x)
        explicit_routes[tid] = dedup
    conf_store.set(name, "model_pool_routes", json.dumps(explicit_routes, ensure_ascii=False))
    _sync_tier_routes_into_defs(
        conf_store, name, explicit_routes, fast_ptc_default=fast_ptc_val
    )
    eff_routes, _ = _effective_tier_routes()
    single_map = {tid: (nids[0] if nids else "") for tid, nids in eff_routes.items()}
    conf_store.set(name, "model_tiers", json.dumps(single_map, ensure_ascii=False))

    errors = {}
    warnings = {}
    tdefs_by_id = {t["id"]: t for t in _tier_defs()}
    for tier, nids in eff_routes.items():
        if not nids:
            continue
        err = await asyncio.to_thread(_apply_tier_nodes, tier, nids, tier_def=tdefs_by_id.get(tier))
        if tier in wanted_routes:
            audit_store.record(
                name, "model_tier", tier, {"pool": nids[0], "nodes": nids, "err": err or ""})
        if err:
            tier_nodes_exact = _resolve_exact_tier_nodes(tier, allow_disabled=True)
            if tier_has_exact_custom_llm_endpoint(tier_nodes_exact):
                warnings[tier] = err
            else:
                errors[tier] = err
    _EXACT_LLM_ROUTER.reset()
    if errors:
        return JSONResponse(
            {
                "ok": False,
                "error": f"已存路由池但网关热更新失败: {errors}",
                **({"litellm_sync_warning": warnings} if warnings else {}),
            },
            502)
    applied_single = {tid: (eff_routes.get(tid) or [""])[0] for tid in wanted_routes}
    return {
        "ok": True,
        "applied": applied_single,
        "pool_routes": explicit_routes,
        "effective_routes": eff_routes,
        "backup_pool": _backup_pool_id(),
        **({"litellm_sync_warning": warnings} if warnings else {}),
    }


async def ops_save_model_tier_defs(request: Request):
    """新增、编辑或重排序动态逻辑模型档位定义并即时生效至 LiteLLM 与前端工作台。"""
    name, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, 400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "请求体必须是 JSON 对象"}, 400)

    pool_map = _pool()
    prod_name = get_product_name(engine)
    raw_tiers = body.get("tiers")
    if isinstance(raw_tiers, list):
        candidate_list = list(raw_tiers)
    elif isinstance(body.get("tier"), dict):
        single = dict(body["tier"])
        tid = str(single.get("id") or "").strip().lower()
        cur_list = _tier_defs()
        if single.get("is_default"):
            for item in cur_list:
                item["is_default"] = False
        idx = next((i for i, x in enumerate(cur_list) if x["id"] == tid), -1)
        if idx >= 0:
            cur_list[idx] = {**cur_list[idx], **single, "id": tid}
        else:
            cur_list.append({**single, "id": tid})
        candidate_list = cur_list
    else:
        return JSONResponse({"error": "需要传入 tiers 数组或 tier 对象"}, 400)

    try:
        prepared = validate_and_prepare_tier_defs(
            candidate_list, prod_name=prod_name, pool_map=pool_map
        )
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, 400)

    conf_store = ConfigStore(engine)
    conf_store.set(name, MODEL_TIER_DEFS_KEY, json.dumps(prepared, ensure_ascii=False))
    seed_bg_ids = {
        str(bt.get("id") or "").strip().lower()
        for bt in _DEFAULT_MODEL_TIERS
        if bt.get("visible_in_chat") is False and bt.get("id")
    }
    if seed_bg_ids:
        prepared_ids = {t["id"] for t in prepared}
        try:
            prev_ts = json.loads(conf_store.get_all().get(MODEL_TIER_SEED_TOMBSTONES_KEY) or "[]")
            ts_set = {str(x).strip().lower() for x in prev_ts if str(x).strip()} if isinstance(prev_ts, list) else set()
        except Exception:
            ts_set = set()
        ts_set -= prepared_ids
        if isinstance(raw_tiers, list):
            ts_set |= (seed_bg_ids - prepared_ids)
        conf_store.set(name, MODEL_TIER_SEED_TOMBSTONES_KEY, json.dumps(sorted(ts_set), ensure_ascii=False))
    explicit_routes = {
        t["id"]: [n["id"] for n in (t.get("nodes") or []) if isinstance(n, dict) and n.get("id")]
        for t in prepared
    }
    conf_store.set(name, "model_pool_routes", json.dumps(explicit_routes, ensure_ascii=False))
    fast_t = next((t for t in prepared if t["id"] == "dsh-fast"), None)
    if fast_t is not None:
        conf_store.set(name, "fast_mode_ptc_default", "1" if fast_t.get("ptc_enabled") else "0")

    eff_routes, _ = _effective_tier_routes()
    single_map = {tid: (nids[0] if nids else "") for tid, nids in eff_routes.items()}
    conf_store.set(name, "model_tiers", json.dumps(single_map, ensure_ascii=False))
    await asyncio.to_thread(_apply_tiers)
    _EXACT_LLM_ROUTER.reset()

    default_id, chat_tiers, _ = build_public_chat_model_tiers(prepared)
    audit_store.record(
        name,
        "model_tier_defs_save",
        ",".join(t["id"] for t in prepared)[:120],
        {"count": len(prepared), "default_model": default_id},
    )
    return {
        "ok": True,
        "tiers": prepared,
        "default_model": default_id,
        "chat_model_tiers": chat_tiers,
        "pool_routes": explicit_routes,
        "effective_routes": eff_routes,
    }


async def ops_delete_model_tier_def(tier_id: str, request: Request):
    """删除一个逻辑模型档位（保护最后 1 个默认对话档位不被删空）。"""
    name, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    clean_id = str(tier_id or "").strip().lower()
    cur_list = _tier_defs()
    rest = [dict(t) for t in cur_list if t["id"] != clean_id]
    if len(rest) == len(cur_list):
        return JSONResponse({"error": f"不存在逻辑模型档位 '{clean_id}'"}, 404)
    try:
        prepared = validate_and_prepare_tier_defs(
            rest, prod_name=get_product_name(engine), pool_map=_pool()
        )
    except ValueError as exc:
        return JSONResponse({"error": f"无法删除：{exc}"}, 400)

    conf_store = ConfigStore(engine)
    conf_store.set(name, MODEL_TIER_DEFS_KEY, json.dumps(prepared, ensure_ascii=False))
    if clean_id in {str(bt.get("id") or "").strip().lower() for bt in _DEFAULT_MODEL_TIERS if bt.get("id")}:
        try:
            prev_ts = json.loads(conf_store.get_all().get(MODEL_TIER_SEED_TOMBSTONES_KEY) or "[]")
            ts_set = {str(x).strip().lower() for x in prev_ts if str(x).strip()} if isinstance(prev_ts, list) else set()
        except Exception:
            ts_set = set()
        ts_set.add(clean_id)
        conf_store.set(name, MODEL_TIER_SEED_TOMBSTONES_KEY, json.dumps(sorted(ts_set), ensure_ascii=False))
    explicit_routes = {
        t["id"]: [n["id"] for n in (t.get("nodes") or []) if isinstance(n, dict) and n.get("id")]
        for t in prepared
    }
    conf_store.set(name, "model_pool_routes", json.dumps(explicit_routes, ensure_ascii=False))
    eff_routes, _ = _effective_tier_routes()
    single_map = {tid: (nids[0] if nids else "") for tid, nids in eff_routes.items()}
    conf_store.set(name, "model_tiers", json.dumps(single_map, ensure_ascii=False))
    await asyncio.to_thread(_apply_tiers)
    _EXACT_LLM_ROUTER.reset()

    default_id, chat_tiers, _ = build_public_chat_model_tiers(prepared)
    audit_store.record(name, "model_tier_def_delete", clean_id, {})
    return {
        "ok": True,
        "tiers": prepared,
        "default_model": default_id,
        "chat_model_tiers": chat_tiers,
    }


async def ops_get_gateway_resilience(request: Request):
    """读取网关全局超时、重试与熔断韧性配置。"""
    _name, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    return {"ok": True, "gateway_resilience": await asyncio.to_thread(load_gateway_resilience, engine)}


async def ops_put_gateway_resilience(request: Request):
    """保存网关全局超时、重试与熔断韧性配置并尽力同步 LiteLLM 路由设置。"""
    name, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, 400)
    try:
        valid_tier_ids = {
            str(t.get("id") or "").strip()
            for t in _tier_defs()
            if isinstance(t, dict) and t.get("id") and t.get("enabled", True)
        }
        saved = save_gateway_resilience(engine, name, body, valid_tier_ids=valid_tier_ids)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, 400)
    _EXACT_LLM_ROUTER.reset()
    sync_err = ""
    try:
        r = await asyncio.to_thread(
            _litellm,
            "POST",
            "/config/update",
            {
                "router_settings": {
                    "num_retries": saved["num_retries"],
                    "allowed_fails": saved["allowed_fails"],
                    "cooldown_time": saved["cooldown_sec"],
                    "timeout": saved["timeout_sec"],
                    "stream_timeout": saved["timeout_sec"],
                }
            },
        )
        if r.status_code >= 400:
            sync_err = f"LiteLLM HTTP {r.status_code}"
    except Exception as exc:
        sync_err = str(exc)[:120]
    audit_store.record(name, "admin_gateway_resilience", "gateway_resilience", saved)
    return {"ok": True, "gateway_resilience": saved, **({"litellm_sync_note": sync_err} if sync_err else {})}


async def ops_put_model_router(request: Request):
    """更新前置意图路由（System-One）编排配置。"""
    name, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, 400)
    try:
        saved = save_system_one_router_config(
            engine, name, body, tiers=_tier_defs(), pool_map=_pool()
        )
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, 400)
    if saved.get("provider_mode") == "pool_node" and saved.get("bound_pool_node"):
        try:
            open_capability_registry.upsert_service(
                name,
                {"id": "decision", "bind_pool_node": saved["bound_pool_node"]},
            )
        except ValueError:
            pass
    audit_store.record(
        name,
        "model_router_update",
        "system_one",
        {
            "enabled": saved["enabled"],
            "provider_mode": saved["provider_mode"],
            "bound_pool_node": saved["bound_pool_node"],
            "target_tier": saved["target_tier"],
            "threshold": saved["threshold"],
        },
    )
    return {"ok": True, "system_one_router": saved}


async def ops_test_model_router(request: Request):
    """在运营管理台对任意测试句执行单次前置意图路由试跑打分（不改变落库配置）。"""
    _name, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, 400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "bad json"}, 400)

    tdefs = _tier_defs()
    cfg = load_system_one_router_config(engine, tdefs)
    if isinstance(body.get("router"), dict):
        draft = body["router"]
        cfg = {
            **cfg,
            **{
                k: draft[k]
                for k in (
                    "enabled",
                    "provider_mode",
                    "service_id",
                    "bound_pool_node",
                    "source_tiers",
                    "target_tier",
                    "timeout_ms",
                    "threshold",
                    "rule_prompt",
                )
                if k in draft
            },
        }
    req_tier = str(
        body.get("requested_tier")
        or (cfg.get("source_tiers") or ["dsh-fast"])[0]
        or "dsh-fast"
    ).strip()
    user_text = str(body.get("text") or "").strip()
    return await evaluate_system_one_route(
        router_cfg=cfg,
        requested_tier=req_tier,
        user_text=user_text,
        registry=open_capability_registry,
        evaluate_decision_pool_fn=_evaluate_decision_pool,
        pool_map=_pool(),
        normalize_api_base_fn=_normalize_model_api_base,
        llm_gateway_url=f"{_LITELLM}/v1",
        llm_gateway_key=_LITELLM_KEY,
        force_evaluate=True,
    )


async def ops_swap_backup(request: Request):
    """一键主备热切换：将唯一主力逻辑池的主用节点与热备节点对调并即时热更新 LiteLLM，员工侧零感知。"""
    name, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    from app.foundation import ConfigStore

    primary_id = _primary_model_id()
    explicit_routes = _tier_routes()
    cur_nodes = list(explicit_routes.get(primary_id) or [])
    cur_primary = cur_nodes[0] if cur_nodes else (_tier_map().get(primary_id) or "")
    cur_backup = _backup_pool_id()
    if not cur_backup:
        return JSONResponse({"error": "尚未配置热备模型，请先在下拉框选择热备池模型并保存"}, 400)
    if cur_backup == cur_primary:
        return JSONResponse({"error": "当前热备模型与主用模型相同，无需切换"}, 400)

    new_nodes = [cur_backup] + [x for x in cur_nodes[1:] if x != cur_backup]
    explicit_routes[primary_id] = new_nodes
    conf_store = ConfigStore(engine)
    conf_store.set(name, "model_pool_routes", json.dumps(explicit_routes, ensure_ascii=False))
    _sync_tier_routes_into_defs(conf_store, name, explicit_routes)
    eff_routes, _ = _effective_tier_routes()
    single_map = {tid: (nids[0] if nids else "") for tid, nids in eff_routes.items()}
    ConfigStore(engine).set(name, "model_tiers", json.dumps(single_map, ensure_ascii=False))
    ConfigStore(engine).set(name, "model_backup", cur_primary)
    err_msg = None
    sync_warnings: dict[str, str] = {}
    for tid, nids in eff_routes.items():
        if nids:
            e = await asyncio.to_thread(_apply_tier_nodes, tid, nids)
            if e:
                tier_nodes_exact = _resolve_exact_tier_nodes(tid, allow_disabled=True)
                if tier_has_exact_custom_llm_endpoint(tier_nodes_exact):
                    sync_warnings[tid] = e
                elif not err_msg:
                    err_msg = e
    _EXACT_LLM_ROUTER.reset()
    audit_store.record(
        name,
        "model_backup",
        primary_id,
        {
            "swapped_from": cur_primary,
            "swapped_to": cur_backup,
            "err": err_msg or "",
            **({"warning": json.dumps(sync_warnings, ensure_ascii=False)[:240]} if sync_warnings else {}),
        },
    )
    if err_msg:
        return JSONResponse(
            {
                "ok": False,
                "error": f"主备对调已保存但网关热更新失败: {err_msg}",
                **({"litellm_sync_warning": sync_warnings} if sync_warnings else {}),
            },
            502,
        )
    return {
        "ok": True,
        "primary_pool": cur_backup,
        "backup_pool": cur_primary,
        **({"litellm_sync_warning": sync_warnings} if sync_warnings else {}),
    }


# ---- 工作台：/ops 首屏一屏看全 ----

def parse_event_timestamp(raw):
    """把审计时间戳归一成带时区的 UTC datetime。无法解析时返回 None。"""
    if raw is None:
        return None
    if isinstance(raw, datetime.datetime):
        dt = raw
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    text_val = str(raw).strip()
    if not text_val:
        return None
    try:
        dt = datetime.datetime.fromisoformat(text_val.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def timestamp_in_half_open(raw, start: datetime.datetime, end: datetime.datetime) -> bool:
    dt = parse_event_timestamp(raw)
    if dt is None:
        return False
    return start <= dt < end


def _distinct_ids_in_window(conn, *, table: str, id_sql: str, ts_sql: str, start, end, where_sql: str = "") -> set[str]:
    """按真实时间窗统计，避免把不同偏移量的 ISO 文本做字符串比较。"""
    floor = (start - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    extra = f" AND ({where_sql})" if where_sql else ""
    rows = conn.execute(
        text(
            f"SELECT {id_sql} AS ident, {ts_sql} AS ts FROM {table}"
            f" WHERE {ts_sql} >= :floor{extra}"
        ),
        {"floor": floor},
    ).all()
    found: set[str] = set()
    for row in rows:
        ident = str(row.ident or "").strip()
        if not ident:
            continue
        if timestamp_in_half_open(row.ts, start, end):
            found.add(ident)
    return found


def ops_overview(request: Request):
    name, err = _require_admin(request)
    if err:
        return err
    users = _hub_get("/users")
    total, running, paused_cnt = 0, 0, 0
    guardian_ok, paused_set_ov = _paused_users_from_guardian(timeout=2.0)
    idle_names: list[str] = []
    idle_secs = _runtime_quotas()["idle_timeout_minutes"] * 60
    idle_after = datetime.datetime.now(datetime.timezone.utc) \
        - datetime.timedelta(seconds=idle_secs)
    keep_alive_set = set(_active_keep_alive_usernames())
    if users.status_code == 200:
        for u in users.json():
            total += 1
            uname = u.get("name") or ""
            servers = (u.get("servers") or {}).values()
            if not any(s.get("ready") for s in servers):
                continue
            running += 1
            is_paused_u = uname in paused_set_ov
            if is_paused_u:
                paused_cnt += 1
                continue
            if uname in keep_alive_set:
                continue
            last = u.get("last_activity")
            try:
                seen = datetime.datetime.fromisoformat(
                    str(last).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                continue
            if seen < idle_after:
                idle_names.append(uname)
    from zoneinfo import ZoneInfo

    sh_tz = ZoneInfo("Asia/Shanghai")
    sh_now = datetime.datetime.now(sh_tz)
    sh_day_start = sh_now.replace(hour=0, minute=0, second=0, microsecond=0)
    sh_day_end = sh_day_start + datetime.timedelta(days=1)
    utc_start_dt = sh_day_start.astimezone(datetime.timezone.utc)
    utc_end_dt = sh_day_end.astimezone(datetime.timezone.utc)
    with engine.connect() as conn:
        active_names = _distinct_ids_in_window(
            conn,
            table="seen_users",
            id_sql="username",
            ts_sql="last_seen",
            start=utc_start_dt,
            end=utc_end_dt,
            where_sql="username <> 'automation' AND username NOT LIKE 'key:%' AND username NOT LIKE 'service:%'",
        )
        session_ids = _distinct_ids_in_window(
            conn,
            table="action_log",
            id_sql="session_id",
            ts_sql="at",
            start=utc_start_dt,
            end=utc_end_dt,
            where_sql=(
                "session_id <> '' AND action <> 'admin_inspect_instance'"
                " AND actor <> 'automation' AND actor NOT LIKE 'key:%' AND actor NOT LIKE 'service:%'"
            ),
        )
    if users.status_code == 200:
        for u in users.json():
            uname = str(u.get("name") or "").strip()
            servers = (u.get("servers") or {}).values()
            if uname and any(s.get("ready") for s in servers):
                active_names.add(uname)
    active_today = len(active_names)
    sessions_today = len(session_ids)
    health = ops_health(request)["services"]
    unhealthy = [s["name"] for s in health if not s.get("ok") and not s.get("optional")]
    _sync_noise = {
        "isc_syncUser", "isc_syncBizOrganization", "isc_syncBizRole",
        "isc_syncBizRoleGroup", "isc_syncBizOrgRole",
        "isc_syncBizRoleOfUser", "isc_syncBizOrgRoleOfUser",
    }
    pending_reqs = len(catalog_store.list_publish_requests(status="pending"))
    catalog_total = len(catalog_store.list_all())
    egress_count = len(egress_store.list_rules(only_enabled=True))
    egress_mode = egress_store.get_mode() if hasattr(egress_store, "get_mode") else "open"

    library_docs_total = 0
    try:
        with engine.connect() as conn:
            doc_cols = set(conn.execute(text("SELECT * FROM library_docs LIMIT 0")).keys())
            del_clause = (
                " AND COALESCE(is_deleted, 0) = 0"
                if "is_deleted" in doc_cols
                else (" AND COALESCE(deleted, 0) = 0" if "deleted" in doc_cols else "")
            )
            library_docs_total = int(
                conn.execute(
                    text(f"SELECT COUNT(DISTINCT id) FROM library_docs WHERE COALESCE(is_folder, 0) = 0{del_clause}")
                ).scalar()
                or 0
            )
    except Exception:
        library_docs_total = 0

    top_presets = []
    catalog_titles: dict[str, str] = {"standard": "办公助手"}
    try:
        preset_canon: dict[str, tuple[str, str]] = {"standard": ("standard", "办公助手")}
        for crow in catalog_store.list_all():
            item_key = str(crow["item"])
            title_val = str(crow["title"] or item_key)
            catalog_titles[item_key] = title_val
            short_key = item_key.split("/")[-1]
            catalog_titles.setdefault(short_key, title_val)
            if crow.get("category") == "preset":
                pid = str((crow.get("spec") or {}).get("presetId") or "").strip()
                aliases = {item_key, short_key}
                if pid:
                    aliases.add(pid)
                if short_key.startswith("preset-"):
                    aliases.add(short_key[7:])
                for ak in aliases:
                    if ak:
                        preset_canon[ak] = (item_key, title_val)
                        catalog_titles[ak] = title_val
        with engine.connect() as conn:
            tp_rows = conn.execute(
                text(
                    "SELECT preset_id, COUNT(*) AS cnt, COUNT(DISTINCT session_id) AS sess_cnt"
                    " FROM action_log"
                    " WHERE preset_id IS NOT NULL AND preset_id <> ''"
                    " AND action <> 'admin_inspect_instance'"
                    " AND actor <> 'automation'"
                    " AND actor NOT LIKE 'key:%'"
                    " AND actor NOT LIKE 'service:%'"
                    " GROUP BY preset_id"
                    " ORDER BY cnt DESC"
                )
            ).all()
        merged_presets: dict[str, dict] = {}
        for r_tp in tp_rows:
            pid = str(r_tp.preset_id)
            if pid not in preset_canon:
                continue
            canon_id, canon_title = preset_canon[pid]
            bucket = merged_presets.setdefault(
                canon_id,
                {"preset_id": canon_id, "title": canon_title, "count": 0, "sessions": 0},
            )
            bucket["count"] += int(r_tp.cnt or 0)
            bucket["sessions"] += int(r_tp.sess_cnt or 0)
        top_presets = sorted(
            merged_presets.values(),
            key=lambda x: (-x["count"], x["preset_id"]),
        )[:6]
    except Exception:
        top_presets = []

    return {
        "users_total": total, "users_active_today": active_today,
        "instances_running": running,
        "instances_paused": paused_cnt,
        "guardian_reachable": guardian_ok,
        "instances_idle": idle_names,
        "sessions_today": int(sessions_today),
        "pending_publish_requests": pending_reqs,
        "catalog_total": catalog_total,
        "egress_rules_count": egress_count,
        "egress_mode": egress_mode,
        "library_docs_total": library_docs_total,
        "top_presets": top_presets,
        "catalog_titles": catalog_titles,
        "health": health,
        "unhealthy": unhealthy,
        "ops_last": audit_store.list(12, exclude_actions=_sync_noise),
    }


_MEM_SPEC_RE = re.compile(r"^\d+(?:\.\d+)?[mMgG]$")


def _parse_bool_flag(val, default: bool = True) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    raw = str(val if val is not None else "").strip().lower()
    if not raw:
        return default
    if raw in ("0", "false", "no", "off"):
        return False
    if raw in ("1", "true", "yes", "on"):
        return True
    return default


def _default_runtime_quotas() -> dict:
    try:
        cpu = float(os.environ.get("DSH_INSTANCE_CPU_LIMIT", "2") or 2)
    except ValueError:
        cpu = 2.0
    mem = (os.environ.get("DSH_INSTANCE_MEM_LIMIT", "4g") or "4g").strip().lower()
    if not _MEM_SPEC_RE.match(mem):
        mem = "4g"
    try:
        pids = int(os.environ.get("DSH_INSTANCE_PIDS_LIMIT", "512") or 512)
    except ValueError:
        pids = 512
    try:
        max_conc = int(os.environ.get("DSH_MAX_CONCURRENT_INSTANCES", "0") or 0)
    except ValueError:
        max_conc = 0
    try:
        raw_idle_s = int(os.environ.get("DSH_IDLE_TIMEOUT", "86400") or 86400)
        idle_m = max(1, min(1440, max(60, raw_idle_s) // 60))
    except ValueError:
        idle_m = 1440
    try:
        browser_ms = os.environ.get("DSH_BROWSER_IDLE_MS", "")
        browser_m = int(browser_ms) // 60000 if browser_ms.strip() != "" else 2
    except ValueError:
        browser_m = 2
    try:
        spawn_t = int(os.environ.get("DSH_SPAWN_HTTP_TIMEOUT", "180") or 180)
    except ValueError:
        spawn_t = 180
    pause_enabled = _parse_bool_flag(os.environ.get("DSH_PAUSE_ENABLED", "1"), True)
    try:
        raw_pause_idle = int(os.environ.get("DSH_PAUSE_IDLE_SECONDS", "1800") or 1800)
        pause_idle_m = max(1, min(720, max(60, raw_pause_idle) // 60))
    except ValueError:
        pause_idle_m = 30
    try:
        raw_hard_env = os.environ.get("DSH_PAUSE_HARD_STOP_SECONDS")
        raw_hard_s = 14400 if (raw_hard_env is None or not str(raw_hard_env).strip()) else int(str(raw_hard_env).strip())
        pause_hard_m = 0 if raw_hard_s <= 0 else max(1, min(1440, max(60, raw_hard_s) // 60))
    except ValueError:
        pause_hard_m = 240
    try:
        pause_min_mem = round(
            max(
                5.0,
                min(
                    85.0,
                    float(
                        os.environ.get(
                            "DSH_PAUSE_MIN_FREE_MEM_PCT",
                            os.environ.get("DSH_PREWARM_MIN_FREE_MEM_PCT", "20"),
                        )
                        or 20
                    ),
                ),
            ),
            1,
        )
    except ValueError:
        pause_min_mem = 20.0
    try:
        pause_max_p = max(0, min(500, int(os.environ.get("DSH_PAUSE_MAX_PAUSED", "0") or 0)))
    except ValueError:
        pause_max_p = 0
    prewarm_enabled = _parse_bool_flag(os.environ.get("DSH_PREWARM_ENABLED", "1"), True)
    try:
        prewarm_max_i = max(1, min(200, int(os.environ.get("DSH_PREWARM_MAX_INSTANCES", "12") or 12)))
    except ValueError:
        prewarm_max_i = 12
    try:
        raw_pw_w = str(os.environ.get("DSH_PREWARM_MAX_PER_WORKER", "") or "").strip()
        prewarm_max_w = max(0, min(50, int(raw_pw_w))) if raw_pw_w else 0
    except ValueError:
        prewarm_max_w = 0
    return {
        "instance_cpu_limit": cpu,
        "instance_mem_limit": mem,
        "instance_pids_limit": pids,
        "max_concurrent_instances": max_conc,
        "idle_timeout_minutes": idle_m,
        "browser_idle_minutes": max(0, browser_m),
        "spawn_http_timeout": spawn_t,
        "default_model_tier": os.environ.get("DSH_DEFAULT_MODEL", "dsh-fast").strip() or "dsh-fast",
        "pause_enabled": pause_enabled,
        "pause_idle_minutes": pause_idle_m,
        "pause_hard_stop_minutes": pause_hard_m,
        "pause_min_free_mem_pct": pause_min_mem,
        "pause_max_paused": pause_max_p,
        "prewarm_enabled": prewarm_enabled,
        "prewarm_max_instances": prewarm_max_i,
        "prewarm_max_per_worker": prewarm_max_w,
    }


def _explicit_runtime_quotas() -> dict:
    from app.foundation import ConfigStore

    try:
        raw = ConfigStore(engine).get_all().get("runtime_quotas") or ""
        if not raw.strip():
            return {}
        ov = json.loads(raw)
        if isinstance(ov, dict):
            return {k: v for k, v in ov.items() if v is not None and v != ""}
    except Exception:
        pass
    return {}


def _runtime_quotas() -> dict:
    base = _default_runtime_quotas()
    ov = _explicit_runtime_quotas()
    for k in base:
        if k in ov:
            base[k] = ov[k]
    return base


def api_runtime_quotas(request: Request):
    """Hub pre_spawn_hook 与 guardian 内部拉取管理员在 /ops 显式设定的配额覆盖（未设时回空字典，保留部署 env 默认值）。"""
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("token ") or not secrets.compare_digest(
        auth.split(None, 1)[1].strip(), SERVICE_TOKEN
    ):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    return {"quotas": _explicit_runtime_quotas(), "effective": _runtime_quotas()}


def ops_get_runtime_quotas(request: Request):
    name, err = _require_admin(request)
    if err:
        return err
    return {
        "quotas": _runtime_quotas(),
        "defaults": _default_runtime_quotas(),
        "tiers": _tier_defs(),
    }


async def ops_set_runtime_quotas(request: Request):
    name, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    body = await request.json()
    if not isinstance(body, dict):
        return JSONResponse({"error": "body 必须为 JSON 对象"}, status_code=400)
    cur = await asyncio.to_thread(_runtime_quotas)
    try:
        cpu = round(float(body.get("instance_cpu_limit", cur["instance_cpu_limit"])), 2)
        if not (0.5 <= cpu <= 32):
            return JSONResponse({"error": "CPU 上限需在 0.5 ~ 32 核之间"}, status_code=400)
        mem = str(body.get("instance_mem_limit", cur["instance_mem_limit"])).strip().lower()
        if not _MEM_SPEC_RE.match(mem):
            return JSONResponse({"error": "内存上限格式需如 4g、2.5g、3072m"}, status_code=400)
        pids = int(body.get("instance_pids_limit", cur["instance_pids_limit"]))
        if not (64 <= pids <= 4096):
            return JSONResponse({"error": "单实例最大进程数需在 64 ~ 4096 之间"}, status_code=400)
        max_conc = int(body.get("max_concurrent_instances", cur["max_concurrent_instances"]))
        if not (0 <= max_conc <= 500):
            return JSONResponse({"error": "最大并发实例数需在 0 ~ 500 之间（0 表示不限）", "code": "invalid_quota"}, status_code=400)
        if "idle_timeout_seconds" in body or "idle_timeout" in body:
            raw_secs = int(body.get("idle_timeout_seconds", body.get("idle_timeout")))
            if raw_secs < 60:
                return JSONResponse(
                    {"error": "实例空闲回收时长不能低于 60 秒（1 分钟）", "code": "invalid_quota"},
                    status_code=400,
                )
            idle_m = max(1, raw_secs // 60)
        else:
            idle_m = int(body.get("idle_timeout_minutes", cur["idle_timeout_minutes"]))
        if idle_m < 1:
            return JSONResponse(
                {"error": "实例空闲回收时长不能低于 60 秒（1 分钟）", "code": "invalid_quota"},
                status_code=400,
            )
        if idle_m > 1440:
            return JSONResponse({"error": "实例空闲回收时长不能超过 1440 分钟（24 小时）", "code": "invalid_quota"}, status_code=400)
        browser_m = int(body.get("browser_idle_minutes", cur["browser_idle_minutes"]))
        if not (0 <= browser_m <= 240):
            return JSONResponse({"error": "浏览器空闲回收时长需在 0 ~ 240 分钟之间（0 表示不回收）"}, status_code=400)
        spawn_t = int(body.get("spawn_http_timeout", cur["spawn_http_timeout"]))
        if not (30 <= spawn_t <= 600):
            return JSONResponse({"error": "实例启动超时需在 30 ~ 600 秒之间"}, status_code=400)
        default_tier = str(body.get("default_model_tier", cur["default_model_tier"]) or "").strip()
        pause_enabled = _parse_bool_flag(body.get("pause_enabled", cur["pause_enabled"]), bool(cur["pause_enabled"]))
        pause_idle_m = int(body.get("pause_idle_minutes", cur["pause_idle_minutes"]))
        if not (1 <= pause_idle_m <= 720):
            return JSONResponse({"error": "容器闲置冻结阈值需在 1 ~ 720 分钟之间", "code": "invalid_quota"}, status_code=400)
        pause_hard_m = int(body.get("pause_hard_stop_minutes", cur["pause_hard_stop_minutes"]))
        if not (0 <= pause_hard_m <= 1440):
            return JSONResponse({"error": "冻结超时硬回收时长需在 0 ~ 1440 分钟之间（0 表示不硬回收）", "code": "invalid_quota"}, status_code=400)
        pause_min_mem = round(float(body.get("pause_min_free_mem_pct", cur["pause_min_free_mem_pct"])), 1)
        if not (5.0 <= pause_min_mem <= 85.0):
            return JSONResponse({"error": "Worker 内存安全保留水位需在 5% ~ 85% 之间", "code": "invalid_quota"}, status_code=400)
        pause_max_p = int(body.get("pause_max_paused", cur["pause_max_paused"]))
        if not (0 <= pause_max_p <= 500):
            return JSONResponse({"error": "最大冻结容器数需在 0 ~ 500 之间（0 表示按内存水位自动控制）", "code": "invalid_quota"}, status_code=400)
        prewarm_enabled = _parse_bool_flag(body.get("prewarm_enabled", cur["prewarm_enabled"]), bool(cur["prewarm_enabled"]))
        prewarm_max_i = int(body.get("prewarm_max_instances", cur["prewarm_max_instances"]))
        if not (1 <= prewarm_max_i <= 200):
            return JSONResponse({"error": "热实例预热池总上限需在 1 ~ 200 之间", "code": "invalid_quota"}, status_code=400)
        prewarm_max_w = int(body.get("prewarm_max_per_worker", cur["prewarm_max_per_worker"]))
        if not (0 <= prewarm_max_w <= 50):
            return JSONResponse({"error": "单台 Worker 预热上限需在 0 ~ 50 之间（0 表示按节点内存自动估算）", "code": "invalid_quota"}, status_code=400)
    except (TypeError, ValueError):
        return JSONResponse({"error": "参数格式不正确，请检查数值字段"}, status_code=400)

    saved = {
        "instance_cpu_limit": cpu,
        "instance_mem_limit": mem,
        "instance_pids_limit": pids,
        "max_concurrent_instances": max_conc,
        "idle_timeout_minutes": idle_m,
        "browser_idle_minutes": browser_m,
        "spawn_http_timeout": spawn_t,
        "default_model_tier": default_tier,
        "pause_enabled": pause_enabled,
        "pause_idle_minutes": pause_idle_m,
        "pause_hard_stop_minutes": pause_hard_m,
        "pause_min_free_mem_pct": pause_min_mem,
        "pause_max_paused": pause_max_p,
        "prewarm_enabled": prewarm_enabled,
        "prewarm_max_instances": prewarm_max_i,
        "prewarm_max_per_worker": prewarm_max_w,
    }
    from app.foundation import AuditLog, ConfigStore

    def _persist_quotas():
        ConfigStore(engine).set(name, "runtime_quotas", json.dumps(saved, ensure_ascii=False))
        AuditLog(engine).record(name, "runtime_quota", "instances", saved)

    await asyncio.to_thread(_persist_quotas)
    if GUARDIAN_URL and SERVICE_TOKEN and (
        not os.environ.get("PYTEST_CURRENT_TEST")
        or GUARDIAN_URL.startswith(("http://127.0.0.1", "http://localhost"))
    ):
        def _notify_guardian():
            try:
                httpx.post(
                    f"{GUARDIAN_URL}/quotas/refresh",
                    headers={"Authorization": f"Bearer {SERVICE_TOKEN}"},
                    json={"unpause_if_disabled": not pause_enabled},
                    timeout=2.0,
                )
            except Exception:
                pass

        asyncio.create_task(asyncio.to_thread(_notify_guardian))
    return {"ok": True, "quotas": saved}


def ops_recycle(request: Request):
    """一键回收：停掉所有闲置超时的用户实例（和 idle-culler 同口径）。"""
    name, err = _require_admin(request)
    if err:
        return err
    stopped = []
    idle_secs = _runtime_quotas()["idle_timeout_minutes"] * 60
    idle_after = datetime.datetime.now(datetime.timezone.utc) \
        - datetime.timedelta(seconds=idle_secs)
    users = _hub_get("/users")
    if users.status_code != 200:
        return JSONResponse({"error": "hub 不可达"}, status_code=502)
    base_keep_alive = _active_keep_alive_usernames()
    sched_plan = compute_schedule_plan(
        schedule_wake_store.list_all(),
        keep_alive_users=set(base_keep_alive),
        allowed_fn=_schedule_allowed_user,
    )
    keep_alive_set = set(base_keep_alive) | set(sched_plan.get("protected_users") or [])
    for u in users.json():
        uname = u.get("name") or ""
        if uname in keep_alive_set:
            continue
        servers = u.get("servers") or {}
        if not any(s.get("ready") for s in servers.values()):
            continue
        try:
            seen = datetime.datetime.fromisoformat(
                str(u.get("last_activity")).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            continue
        if seen >= idle_after:
            continue
        for sname in servers:
            path = "/users/" + urllib.parse.quote(uname, safe="") \
                + "/server" if sname in ("", "default") else \
                "/users/" + urllib.parse.quote(uname, safe="") \
                + "/servers/" + urllib.parse.quote(sname, safe="")
            r = _hub_delete(path)
            if r.status_code in (200, 202, 204):
                stopped.append(uname + (f"/{sname}" if sname else ""))
    from app.foundation import AuditLog
    AuditLog(engine).record(
        name, "ops_recycle", "instances", {"stopped": stopped})
    return {"stopped": stopped, "idle_timeout": idle_secs}


def ops_ai_usage(request: Request):
    """AI 调用日志：按人/按档的用量聚合 + 最近调用流水。
    归属取每行自带的 user_api_key_alias（dsh-web-<用户>，签发时
    写入）——/key/list 只回 hash 串，映射不出人。"""
    name, err = _require_admin(request)
    if err:
        return err
    try:
        logs = _litellm(
            "GET", "/spend/logs",
            ).json()
        rows = logs if isinstance(logs, list) else logs.get("data") or []
    except Exception:
        rows = []
    by_user, by_model = {}, {}
    recent = []
    for r in rows[-200:]:
        md = r.get("metadata") or {}
        u = (md.get("user_api_key_alias") or "").removeprefix("dsh-web-") \
            or "?"
        m = r.get("model") or "?"
        t = int(r.get("total_tokens") or 0)
        by_user[u] = by_user.get(u, 0) + t
        by_model[m] = by_model.get(m, 0) + t
        recent.append({
            "user": u, "model": m, "tokens": t,
            "spend": r.get("spend"), "at": r.get("startTime"),
        })
    return {"by_user": by_user, "by_model": by_model,
            "recent": recent[-50:]}


def _ai_call_events(actor, limit):
    """审计时间线用的模型调用事件（P6）：归属取每行自带的
    user_api_key_alias（dsh-web-<用户>，签发时写入），转成 action_log
    同形的行。不复制进 action_log——按需合并，网关日志仍是唯一
    事实源。"""
    try:
        logs = _litellm("GET", "/spend/logs").json()
        rows = logs if isinstance(logs, list) else logs.get("data") or []
    except Exception:
        return []
    out = []
    for r in rows:
        md = r.get("metadata") or {}
        u = (md.get("user_api_key_alias") or "").removeprefix("dsh-web-")
        if not u:
            continue
        if actor and u != actor:
            continue
        at = str(r.get("startTime") or "")
        if at.endswith("Z"):
            at = at[:-1] + "+00:00"
        out.append({
            "at": at,
            "actor": u,
            "action": "ai_call",
            "target": r.get("model_group") or r.get("model") or "?",
            "duration_ms": r.get("request_duration_ms"),
            "detail": {
                "tier": r.get("model_group") or "",
                "model": r.get("model") or "",
                "prompt_tokens": int(r.get("prompt_tokens") or 0),
                "completion_tokens": int(r.get("completion_tokens") or 0),
                "tokens": int(r.get("total_tokens") or 0),
            },
        })
    return out[-limit:]


def _revoke_unauthorized_hub_instances() -> list[str]:
    """当管理员缩窄平台准入范围时，扫描当前 Hub 在线用户：
    凡不再满足 is_platform_access_allowed(u) 的用户，立即停止其运行容器并吊销 Hub 会话。"""
    stopped_users: list[str] = []
    hub_users = _list_hub_users()
    if not hub_users:
        return []

    for hu in hub_users:
        uname = str(hu.get("name") or "").strip()
        if not uname or access_store.is_platform_access_allowed(uname):
            continue
        q_user = urllib.parse.quote(uname, safe="")
        servers = hu.get("servers") or {}
        had_server = False
        for sname in list(servers.keys()):
            del_path = (
                f"/users/{q_user}/server"
                if sname in ("", "default")
                else f"/users/{q_user}/servers/{urllib.parse.quote(sname, safe='')}"
            )
            try:
                sr = _hub_delete(del_path)
                if sr.status_code in (200, 202, 204):
                    had_server = True
            except httpx.HTTPError:
                pass
        try:
            dr = _hub_delete(f"/users/{q_user}")
            if had_server or dr.status_code in (200, 202, 204):
                stopped_users.append(uname)
        except httpx.HTTPError:
            if had_server:
                stopped_users.append(uname)
    return stopped_users


def ops_users(request: Request):
    """用户台账：ISC 全量多公司名录 + 平台准入状态 + 平台角色 + 实例状态 + 最近活跃。"""
    name, err = _require_admin(request)
    if err:
        return err
    from app.foundation import directory_snapshot

    snap = directory_snapshot(engine)
    policy, access_verdicts = access_store.evaluate_directory_users(snap)
    whitelist_set = set(policy.get("usernames") or [])
    keep_alive_set = set(keep_alive_store.list_usernames())
    users = {u["username"]: u for u in snap["users"]}
    roles = {}
    with engine.connect() as conn:
        for r in conn.execute(text(
                "SELECT username, role FROM platform_user_roles")):
            roles.setdefault(r.username, []).append(r.role)

    activity = {}
    try:
        r = _hub_get("/users")
        if r.status_code == 200:
            for u in r.json():
                servers = u.get("servers") or {}
                activity[u["name"]] = {
                    "last_activity": u.get("last_activity") or "",
                    "running": any(
                        s.get("ready") for s in servers.values()),
                }
    except httpx.HTTPError:
        pass

    out = []
    for n in sorted(set(users) | set(activity)):
        u = users.get(n, {})
        a = activity.get(n, {})
        if n in access_verdicts:
            pf_allowed, deny_reason = access_verdicts[n]
        else:
            pf_allowed, deny_reason = access_store.check_access(n)
        out.append({
            "username": n,
            "real_name": u.get("real_name", ""),
            "company_id": u.get("company_id", ""),
            "company_name": u.get("company_name", ""),
            "bizorg_id": u.get("bizorg_id", ""),
            "bizorg_ids": u.get("bizorg_ids", []),
            "dept": u.get("dept_path", ""),
            "dept_paths": u.get("dept_paths", []),
            "position": u.get("position_name", ""),
            "duty": u.get("duty", ""),
            "employ_no": u.get("employ_no", ""),
            "enabled": u.get("enabled", True),
            "platform_allowed": bool(pf_allowed),
            "deny_reason": deny_reason,
            "in_access_whitelist": n in whitelist_set,
            "keep_alive": n in keep_alive_set,
            "roles": roles.get(n, []),
            "running": bool(a.get("running")),
            "last_activity": a.get("last_activity", ""),
        })
    sync_last = ""
    try:
        with engine.connect() as conn:
            row = conn.execute(text(
                "SELECT at FROM action_log WHERE action LIKE 'isc_%'"
                " ORDER BY id DESC LIMIT 1")).first()
        sync_last = row.at if row else ""
    except Exception:
        sync_last = ""
    return {
        "users": out,
        "companies": snap["companies"],
        "orgs": snap["orgs"],
        "access_policy": policy,
        "idp": os.environ.get("DSH_IDP", ""),
        "idp_sync": {"last": sync_last, "count": len(users) or len(out)},
    }


async def ops_set_user_status(username: str, request: Request):
    """管理员在 /ops 即时停用或恢复成员账号：停用后立即阻断浏览器会话、停止运行实例并吊销 Hub 会话与令牌。"""
    actor, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    target = str(username or "").strip()
    if not target:
        return JSONResponse({"error": "用户名不能为空"}, status_code=400)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, status_code=400)
    if not isinstance(body, dict) or "enabled" not in body:
        return JSONResponse({"error": "enabled (bool) required"}, status_code=400)
    enabled = bool(body.get("enabled"))
    reason = str(body.get("reason") or "").strip()[:200]
    def _apply_user_status() -> tuple[tuple[list[str], list[str]] | None, JSONResponse | None]:
        if not enabled and (target == actor or _is_admin(target)):
            return None, JSONResponse({"error": "不能停用平台管理员账号，请先移除其管理员角色"}, status_code=400)

        directory = _users_directory()
        from app.foundation import directory_snapshot

        snap_users = {u["username"] for u in (directory_snapshot(engine).get("users") or []) if u.get("username")}
        if (directory is not None and target not in directory) and target not in snap_users:
            return None, JSONResponse({"error": f"未找到成员账号: {target}"}, status_code=404)

        user_status_store.set_disabled(target, not enabled, actor=actor, reason=reason)
        evict_user_caches(target)
        q_user = urllib.parse.quote(target, safe="")
        stopped_list: list[str] = []
        warn_list: list[str] = []
        if not enabled:
            kick_res = stop_and_kick_hub_user(
                target,
                service_token=SERVICE_TOKEN,
                hub_api_url=HUB_API,
                hub_user_fn=_hub_user,
                hub_delete_fn=_hub_delete,
            )
            stopped_list = kick_res["stopped_servers"]
            warn_list.extend(kick_res["warnings"])
        else:
            try:
                pr = _hub_post(f"/users/{q_user}")
                if pr.status_code not in (200, 201, 202, 409):
                    msg = f"在 Hub 恢复建档用户 {target} 失败（HTTP {pr.status_code}）"
                    logger.warning(msg)
                    warn_list.append(msg)
            except httpx.HTTPError as exc:
                msg = f"在 Hub 恢复建档用户 {target} 通信失败：{exc}"
                logger.warning(msg)
                warn_list.append(msg)
        return (stopped_list, warn_list), None

    status_res, status_err = await asyncio.to_thread(_apply_user_status)
    if status_err is not None:
        return status_err
    stopped_servers, warnings = status_res

    audit_store.record(
        actor,
        "account_update",
        target,
        {
            "enabled": enabled,
            "stopped": len(stopped_servers),
            "hub_synced": len(warnings) == 0,
            **({"reason": reason} if reason else {}),
            **({"warnings": warnings} if warnings else {}),
        },
    )
    return {
        "ok": len(warnings) == 0,
        "hub_synced": len(warnings) == 0,
        "username": target,
        "enabled": enabled,
        "stopped": stopped_servers,
        "warnings": warnings,
    }


# ---- 问题反馈工单、管理员原生轨迹巡检核验与三 Sheet 运营统计导出 ----

# 员工提单与运维工单共用这一套分类、状态文案。改这里，两边接口一起变。
FEEDBACK_CATEGORY_LABELS = {
    "quality": "回答质量",
    "tool": "文档与工具",
    "ui": "界面体验",
    "suggestion": "功能建议",
    "other": "其他问题",
    "general": "常规反馈",
}
FEEDBACK_STATUS_LABELS = {
    "open": "待处理",
    "in_progress": "处理中",
    "resolved": "已解决",
    "closed": "已关闭",
}


def feedback_vocabulary() -> dict:
    return {
        "categories": [
            {"value": key, "label": label}
            for key, label in FEEDBACK_CATEGORY_LABELS.items()
            if key != "general"
        ],
        "statuses": [
            {"value": key, "label": label} for key, label in FEEDBACK_STATUS_LABELS.items()
        ],
    }


class FeedbackStore:
    STATUSES = tuple(FEEDBACK_STATUS_LABELS)

    def __init__(self, db_engine):
        self.engine = db_engine

    def ensure(self) -> None:
        if getattr(self.engine, "_dsh_feedback_ensured", False):
            return
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS feedback_tickets ("
                    " ticket_id VARCHAR(64) PRIMARY KEY,"
                    " username VARCHAR(128) NOT NULL,"
                    " session_id VARCHAR(128) DEFAULT '',"
                    " preset_id VARCHAR(128) DEFAULT '',"
                    " category VARCHAR(64) DEFAULT 'general',"
                    " content TEXT NOT NULL,"
                    " error_summary TEXT DEFAULT '',"
                    " status VARCHAR(32) NOT NULL DEFAULT 'open',"
                    " admin_reply TEXT DEFAULT '',"
                    " created_at VARCHAR(64) NOT NULL,"
                    " updated_at VARCHAR(64) NOT NULL)"
                )
            )
        try:
            self.engine._dsh_feedback_ensured = True
        except Exception:
            pass

    @staticmethod
    def _row_to_dict(r) -> dict:
        sid = str(r.session_id or "")
        uname = str(r.username or "")
        q_u = urllib.parse.quote(uname, safe="")
        q_s = urllib.parse.quote(sid, safe="")
        return {
            "ticket_id": str(r.ticket_id),
            "username": uname,
            "session_id": sid,
            "preset_id": str(r.preset_id or ""),
            "category": str(r.category or "general"),
            "content": str(r.content or ""),
            "error_summary": str(r.error_summary or ""),
            "status": str(r.status or "open"),
            "admin_reply": str(r.admin_reply or ""),
            "status_label": FEEDBACK_STATUS_LABELS.get(str(r.status or "open"), str(r.status or "")),
            "category_label": FEEDBACK_CATEGORY_LABELS.get(
                str(r.category or "general"), str(r.category or "")
            ),
            "created_at": str(r.created_at or ""),
            "updated_at": str(r.updated_at or ""),
            "inspect_url": f"/user/{q_u}/#inspect_session={q_s}" if (uname and sid) else (f"/user/{q_u}/" if uname else ""),
        }

    def create(
        self,
        username: str,
        *,
        content: str,
        category: str = "general",
        session_id: str = "",
        preset_id: str = "",
        error_summary: str = "",
    ) -> dict:
        self.ensure()
        clean_content = str(content or "").strip()
        if not clean_content:
            raise ValueError("请填写问题反馈描述内容")
        tid = f"tkt-{secrets.token_hex(6)}"
        now = now_iso()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO feedback_tickets"
                    " (ticket_id, username, session_id, preset_id, category,"
                    "  content, error_summary, status, admin_reply, created_at, updated_at)"
                    " VALUES (:tid, :u, :sid, :pid, :cat, :cnt, :err, 'open', '', :at, :at)"
                ),
                {
                    "tid": tid,
                    "u": str(username).strip()[:128],
                    "sid": str(session_id or "").strip()[:128],
                    "pid": str(preset_id or "").strip()[:128],
                    "cat": str(category or "general").strip()[:64] or "general",
                    "cnt": clean_content[:4000],
                    "err": scrub_secrets(str(error_summary or ""))[:2000],
                    "at": now,
                },
            )
        return self.get(tid) or {"ticket_id": tid}

    def get(self, ticket_id: str) -> dict | None:
        self.ensure()
        with self.engine.connect() as conn:
            r = conn.execute(
                text("SELECT * FROM feedback_tickets WHERE ticket_id = :tid LIMIT 1"),
                {"tid": str(ticket_id or "").strip()},
            ).first()
        return self._row_to_dict(r) if r else None

    def list_tickets(self, *, username: str = "", status: str = "", q: str = "", limit: int = 200) -> list[dict]:
        self.ensure()
        clauses = []
        params: dict = {"n": max(1, min(int(limit), 500))}
        if username:
            clauses.append("username = :u")
            params["u"] = username
        if status and status in self.STATUSES:
            clauses.append("status = :st")
            params["st"] = status
        if q:
            clauses.append("(content LIKE :q OR username LIKE :q OR session_id LIKE :q OR error_summary LIKE :q)")
            params["q"] = f"%{q}%"
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(f"SELECT * FROM feedback_tickets{where} ORDER BY created_at DESC LIMIT :n"),
                params,
            ).all()
        return [self._row_to_dict(r) for r in rows]

    def count_pending(self) -> int:
        self.ensure()
        with self.engine.connect() as conn:
            return int(
                conn.execute(
                    text("SELECT COUNT(*) FROM feedback_tickets WHERE status IN ('open', 'in_progress')")
                ).scalar()
                or 0
            )

    def update(self, ticket_id: str, *, status: str | None = None, admin_reply: str | None = None) -> dict | None:
        cur = self.get(ticket_id)
        if not cur:
            return None
        next_status = cur["status"]
        if status is not None and str(status).strip():
            cand = str(status).strip().lower()
            if cand not in self.STATUSES:
                raise ValueError(f"工单状态仅支持: {', '.join(self.STATUSES)}")
            next_status = cand
        next_reply = str(admin_reply).strip()[:3000] if admin_reply is not None else cur["admin_reply"]
        now = now_iso()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE feedback_tickets SET status = :st, admin_reply = :rp, updated_at = :at"
                    " WHERE ticket_id = :tid"
                ),
                {"st": next_status, "rp": next_reply, "at": now, "tid": cur["ticket_id"]},
            )
        return self.get(cur["ticket_id"])


feedback_store = FeedbackStore(engine)


async def api_submit_feedback(request: Request):
    uname, source = await asyncio.to_thread(_identify, request)
    if not uname or source not in ("browser", "instance"):
        return JSONResponse({"error": "login required"}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "bad json"}, status_code=400)
    try:
        tkt = feedback_store.create(
            uname,
            content=str(body.get("content") or ""),
            category=str(body.get("category") or "general"),
            session_id=str(body.get("session_id") or ""),
            preset_id=str(body.get("preset_id") or ""),
            error_summary=str(body.get("error_summary") or ""),
        )
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    audit_store.record(
        uname,
        "feedback_submit",
        tkt["ticket_id"],
        {"category": tkt.get("category", ""), "has_session": bool(tkt.get("session_id"))},
        session_id=tkt.get("session_id", ""),
        preset_id=tkt.get("preset_id", ""),
    )
    return {"ok": True, "ticket": tkt}


def api_list_my_feedback(request: Request):
    uname, source = _identify(request)
    if not uname or source not in ("browser", "instance"):
        return JSONResponse({"error": "login required"}, status_code=401)
    return {
        "ok": True,
        "tickets": feedback_store.list_tickets(username=uname, limit=100),
        **feedback_vocabulary(),
    }


def ops_list_feedback(request: Request):
    _, err = _require_admin(request)
    if err:
        return err
    st = (request.query_params.get("status") or "").strip().lower()
    q = (request.query_params.get("q") or "").strip()
    items = feedback_store.list_tickets(status=st, q=q, limit=300)
    snap = directory_snapshot(engine)
    umap = {u["username"]: u for u in (snap.get("users") or []) if u.get("username")}
    for it in items:
        u = umap.get(it["username"]) or {}
        it["real_name"] = u.get("real_name") or it["username"]
        it["unit_name"] = u.get("company_name") or ""
        it["dept_name"] = u.get("dept") or u.get("dept_path") or ""
    pending_cnt = feedback_store.count_pending()
    return {
        "ok": True,
        "pending_count": pending_cnt,
        "open_count": pending_cnt,
        "tickets": items,
        **feedback_vocabulary(),
    }


async def ops_patch_feedback(ticket_id: str, request: Request):
    actor, err = await asyncio.to_thread(_require_admin, request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "bad json"}, status_code=400)
    try:
        updated = feedback_store.update(
            ticket_id,
            status=body.get("status") if "status" in body else None,
            admin_reply=body.get("admin_reply") if "admin_reply" in body else None,
        )
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    if not updated:
        return JSONResponse({"error": "反馈工单不存在"}, status_code=404)
    audit_store.record(
        actor,
        "feedback_reply",
        updated["ticket_id"],
        {"status": updated["status"], "has_reply": bool(updated["admin_reply"])},
    )
    return {"ok": True, "ticket": updated}


_INSPECT_AUDIT_THROTTLE: dict[tuple[str, str, str], float] = {}
_INSPECT_LOCK = threading.Lock()


def api_internal_verify_inspector(request: Request):
    """内部快速巡检核验口（供实例 front-proxy.cjs 核验访问者是否为非属主 platform-admin，并记录 admin_inspect_instance 审计）。"""
    target_user = (
        request.query_params.get("target_user")
        or request.query_params.get("owner")
        or request.headers.get("x-dsh-target-user")
        or request.headers.get("x-dsh-owner")
        or ""
    ).strip()
    inspect_session = (
        request.query_params.get("session_id")
        or request.query_params.get("inspect_session")
        or request.headers.get("x-dsh-inspect-session")
        or ""
    ).strip()

    auth = (request.headers.get("authorization") or "").strip()
    provided_tok = ""
    if auth.lower().startswith("token "):
        provided_tok = auth.split(None, 1)[1].strip()
    elif auth.lower().startswith("bearer "):
        provided_tok = auth.split(None, 1)[1].strip()

    is_service_caller = bool(
        provided_tok and SERVICE_TOKEN and secrets.compare_digest(provided_tok, SERVICE_TOKEN)
    )
    token_owner = ""
    if not is_service_caller and provided_tok:
        token_owner = str(_user_for_token(provided_tok) or "").strip()
    is_owner_instance_caller = bool(
        token_owner and (not target_user or token_owner == target_user)
    )
    if not is_service_caller and not is_owner_instance_caller:
        return JSONResponse({"ok": False, "allowed": False, "error": "service or owner instance token required"}, status_code=403)
    if not target_user and token_owner:
        target_user = token_owner

    raw_cookie_val = (
        request.query_params.get("session_cookie")
        or request.headers.get("x-dsh-session-cookie")
        or ""
    ).strip()
    if not raw_cookie_val:
        forwarded_cookies = request.headers.get("x-forwarded-cookie") or request.headers.get("cookie") or ""
        for part in forwarded_cookies.split(";"):
            kv = part.strip()
            if kv.startswith(f"{SESSION_COOKIE}="):
                raw_cookie_val = kv[len(SESSION_COOKIE) + 1 :].strip()
                break

    inspector = ""
    if raw_cookie_val:
        try:
            inspector = str(signer.loads(raw_cookie_val, max_age=86400).get("u") or "").strip()
        except BadSignature:
            inspector = ""
    if not inspector:
        hub_tok = (request.query_params.get("hub_token") or request.headers.get("x-dsh-hub-token") or "").strip()
        if hub_tok:
            inspector = str(_user_for_token(hub_tok) or "").strip()
    if not inspector and (is_service_caller or is_owner_instance_caller):
        inspector = (
            request.query_params.get("inspector")
            or request.query_params.get("username")
            or ""
        ).strip()

    if not inspector or _is_instance_account_disabled(inspector) or not _is_admin(inspector):
        return JSONResponse({"ok": False, "allowed": False, "error": "not platform-admin"}, status_code=403)

    is_owner = bool(target_user and inspector == target_user)
    if target_user and not is_owner:
        now_m = time.monotonic()
        t_key = (inspector, target_user, inspect_session)
        should_log = False
        with _INSPECT_LOCK:
            last_m = _INSPECT_AUDIT_THROTTLE.get(t_key)
            if last_m is None or (now_m - last_m) >= 60.0:
                if t_key not in _INSPECT_AUDIT_THROTTLE:
                    _prune_bounded_cache(
                        _INSPECT_AUDIT_THROTTLE,
                        now_mono=now_m,
                        max_entries=1024,
                        ttl_sec=60.0,
                    )
                _INSPECT_AUDIT_THROTTLE[t_key] = now_m
                should_log = True
        if should_log:
            audit_store.record(
                inspector,
                "admin_inspect_instance",
                target_user,
                {"read_only": True, **({"inspect_session": inspect_session} if inspect_session else {})},
                session_id=inspect_session,
            )

    return {
        "ok": True,
        "allowed": True,
        "username": inspector,
        "inspector": inspector,
        "target_user": target_user,
        "is_admin": True,
        "is_owner": is_owner,
        "inspect_mode": not is_owner,
        "read_only": not is_owner,
    }


def _parse_tls_cert_not_after_utc(cert_path: str) -> datetime.datetime | None:
    """离线解析 X.509 PEM 证书到期时间（优先 stdlib ssl._ssl._test_decode_cert，回退 cryptography / openssl）。"""
    if not cert_path or not os.path.isfile(cert_path):
        return None
    test_decode = getattr(getattr(ssl, "_ssl", None), "_test_decode_cert", None)
    if callable(test_decode):
        try:
            decoded = test_decode(cert_path) or {}
            not_after_raw = decoded.get("notAfter")
            if not_after_raw:
                epoch_sec = ssl.cert_time_to_seconds(not_after_raw)
                return datetime.datetime.fromtimestamp(epoch_sec, tz=datetime.timezone.utc)
        except Exception:
            pass
    try:
        from cryptography import x509 as _x509

        raw_pem = open(cert_path, "rb").read()
        cert_obj = _x509.load_pem_x509_certificate(raw_pem)
        dt_val = getattr(cert_obj, "not_valid_after_utc", None) or cert_obj.not_valid_after
        if dt_val is not None:
            return dt_val if dt_val.tzinfo else dt_val.replace(tzinfo=datetime.timezone.utc)
    except Exception:
        pass
    try:
        proc = subprocess.run(
            ["openssl", "x509", "-enddate", "-noout", "-in", cert_path],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode == 0 and "=" in proc.stdout:
            val = proc.stdout.split("=", 1)[1].strip()
            epoch_sec = ssl.cert_time_to_seconds(val)
            return datetime.datetime.fromtimestamp(epoch_sec, tz=datetime.timezone.utc)
    except Exception:
        pass
    return None


def _collect_ops_alerts() -> list[dict]:
    """主动采集宿主机/容器磁盘水位（>=80% warn / >=90% danger）与 TLS 证书剩余有效期（<30d warn / <7d danger）。"""
    alerts: list[dict] = []
    disk_targets: list[tuple[str, str]] = [("/", "系统分区 (/)")]
    data_disk = os.environ.get("DSH_DATA_DISK_PATH", "").strip()
    if data_disk and data_disk != "/":
        disk_targets.append((data_disk, f"数据盘 ({data_disk})"))

    seen_fs_stats: set[tuple[int, int, int]] = set()
    for dpath, dlabel in disk_targets:
        try:
            du = shutil.disk_usage(dpath)
        except OSError:
            continue
        if not du.total or du.total <= 0:
            continue
        sig = (int(du.total), int(du.used), int(du.free))
        if dpath != "/" and sig in seen_fs_stats:
            continue
        seen_fs_stats.add(sig)
        pct = round((du.used / du.total) * 100.0, 1)
        free_gb = round(du.free / (1024 ** 3), 1)
        if pct >= 90.0:
            alerts.append(
                {
                    "level": "danger",
                    "code": "disk_usage",
                    "message": f"{dlabel} 磁盘使用率已达 {pct}%（仅剩 {free_gb} GB），请立即清理过期归档或扩容存储卷",
                }
            )
        elif pct >= 80.0:
            alerts.append(
                {
                    "level": "warn",
                    "code": "disk_usage",
                    "message": f"{dlabel} 磁盘使用率达 {pct}%（剩余 {free_gb} GB），建议提前规划扩容或执行定时备份清理",
                }
            )

    explicit_cert = os.environ.get("DSH_TLS_CERT_FILE", "").strip()
    cert_candidates = (
        [explicit_cert]
        if explicit_cert
        else ["/etc/dsh-tls/server.crt", "/etc/dsh-tls/certs/server.crt"]
    )
    cert_path = next((p for p in cert_candidates if p and os.path.isfile(p)), "")
    if cert_path:
        not_after_utc = _parse_tls_cert_not_after_utc(cert_path)
        if not_after_utc is not None:
            rem_days = (not_after_utc - datetime.datetime.now(datetime.timezone.utc)).total_seconds() / 86400.0
            rem_int = int(rem_days)
            if rem_days < 0:
                alerts.append(
                    {
                        "level": "danger",
                        "code": "tls_cert_expiry",
                        "message": f"HTTPS 服务端证书已过期 {abs(rem_int)} 天（{cert_path}），请立即轮换证书",
                    }
                )
            elif rem_days < 7:
                alerts.append(
                    {
                        "level": "danger",
                        "code": "tls_cert_expiry",
                        "message": f"HTTPS 服务端证书剩余有效期不足 7 天（仅剩 {max(0, rem_int)} 天），请尽快更新证书",
                    }
                )
            elif rem_days < 30:
                alerts.append(
                    {
                        "level": "warn",
                        "code": "tls_cert_expiry",
                        "message": f"HTTPS 服务端证书剩余有效期不足 30 天（剩余 {rem_int} 天），建议提前安排续签",
                    }
                )
    return alerts


_EXEC_GATEWAY_ACTIONS: frozenset[str] = frozenset(
    {
        "open_api_call",
        "ai_call",
        "tool_call",
        "mcp_call",
        "ptc_call",
        "automation_trigger",
        "turn_end",
        "decision_evaluate",
        "command",
        "fetch_url",
    }
)


def _compute_usage_statistics(days: int = 30) -> dict:
    """聚合最近 N 天的总览指标、每日趋势、执行质量 KPI、零调用能力、分能力明细与分单位部门成效。"""
    from zoneinfo import ZoneInfo

    sh_tz = ZoneInfo("Asia/Shanghai")
    clean_days = max(1, min(int(days or 30), 365))
    sh_now = datetime.datetime.now(sh_tz)
    since_dt = (sh_now - datetime.timedelta(days=clean_days - 1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    since_day = since_dt.strftime("%Y-%m-%d")
    since_utc_iso = since_dt.astimezone(datetime.timezone.utc).isoformat()
    seen_since = (
        since_dt.astimezone(datetime.timezone.utc)
        if engine.dialect.name == "postgresql"
        else since_dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    )

    window_dates = [
        (since_dt + datetime.timedelta(days=idx)).strftime("%Y-%m-%d")
        for idx in range(clean_days)
    ]
    trend_users: dict[str, set[str]] = {d_str: set() for d_str in window_dates}
    trend_calls: dict[str, int] = {d_str: 0 for d_str in window_dates}

    def _to_shanghai_day(raw_val) -> str:
        if raw_val is None:
            return ""
        if isinstance(raw_val, datetime.datetime):
            dt_obj = raw_val if raw_val.tzinfo else raw_val.replace(tzinfo=datetime.timezone.utc)
            return dt_obj.astimezone(sh_tz).strftime("%Y-%m-%d")
        if isinstance(raw_val, datetime.date):
            return raw_val.strftime("%Y-%m-%d")
        s = str(raw_val).strip()
        if not s:
            return ""
        norm = s.replace("Z", "+00:00")
        if " " in norm and "T" not in norm:
            norm = norm.replace(" ", "T", 1)
        try:
            dt_obj = datetime.datetime.fromisoformat(norm)
            if dt_obj.tzinfo is None:
                dt_obj = dt_obj.replace(tzinfo=datetime.timezone.utc)
            return dt_obj.astimezone(sh_tz).strftime("%Y-%m-%d")
        except ValueError:
            return s[:10] if len(s) >= 10 else ""

    snap = directory_snapshot(engine)
    _, verdicts = access_store.evaluate_directory_users(snap)
    users_by_name = {u["username"]: u for u in (snap.get("users") or []) if u.get("username")}
    authorized_set = {u for u, (ok, _) in verdicts.items() if ok}

    def _is_human_actor(actor_name: str) -> bool:
        a = str(actor_name or "").strip()
        if not a or a in ("automation", "isc", "system", "migration", "downgrade"):
            return False
        if a.startswith(("key:", "service:")):
            return False
        return True

    catalog_items = catalog_store.list_all()
    installed_counts = catalog_store.enabled_user_counts()
    feedback_store.ensure()
    catalog_store.ensure()

    # 归一化数字员工别名 -> catalog item
    preset_alias_to_item: dict[str, str] = {}
    for ci in catalog_items:
        item_id = ci["item"]
        if ci["category"] == "preset":
            pid = str((ci.get("spec") or {}).get("presetId") or "").strip()
            for al in (item_id, item_id.removeprefix("preset-"), pid):
                if al:
                    preset_alias_to_item[al] = item_id

    cap_users: dict[str, set[str]] = {}
    cap_calls: dict[str, int] = {}
    cap_sessions: dict[str, set[str]] = {}
    active_human_users: set[str] = set()
    user_sessions: dict[str, set[str]] = {}
    user_calls: dict[str, int] = {}
    user_org_fallback: dict[str, tuple[str, str]] = {}
    gw_total_calls = 0
    gw_error_calls = 0
    gw_durations: list[int] = []

    with engine.connect() as conn:
        if sa_inspect(conn).has_table("seen_users"):
            for r in conn.execute(
                text("SELECT username, last_seen FROM seen_users WHERE last_seen >= :s"),
                {"s": seen_since},
            ):
                un = str(r.username or "").strip()
                if _is_human_actor(un):
                    active_human_users.add(un)
                    d_key = _to_shanghai_day(r.last_seen)
                    if d_key in trend_users:
                        trend_users[d_key].add(un)

        if sa_inspect(conn).has_table("usage_daily"):
            for r in conn.execute(
                text(
                    "SELECT day, item_kind, item_id, username, unit_name, dept_name, call_count"
                    " FROM usage_daily WHERE day >= :d"
                ),
                {"d": since_day},
            ):
                un = str(r.username or "").strip()
                iid = str(r.item_id or "").strip()
                if not _is_human_actor(un) or not iid:
                    continue
                cnt = int(r.call_count or 0)
                d_key = str(r.day or "").strip()[:10]
                active_human_users.add(un)
                if d_key in trend_users:
                    trend_users[d_key].add(un)
                    trend_calls[d_key] += cnt
                cap_users.setdefault(iid, set()).add(un)
                cap_calls[iid] = cap_calls.get(iid, 0) + cnt
                user_calls[un] = user_calls.get(un, 0) + cnt
                if r.unit_name or r.dept_name:
                    user_org_fallback[un] = (str(r.unit_name or ""), str(r.dept_name or ""))

        for r in conn.execute(
            text(
                "SELECT at, actor, action, target, session_id, preset_id, duration_ms, is_error"
                " FROM action_log WHERE at >= :s AND action <> 'admin_inspect_instance'"
            ),
            {"s": since_utc_iso},
        ):
            act = str(r.action or "")
            has_dur = r.duration_ms is not None
            is_err = bool(r.is_error)
            if act != "egress_blocked" and (
                act in _EXEC_GATEWAY_ACTIONS or act == "assistant_step" or act.startswith("browser_") or has_dur
            ):
                gw_total_calls += 1
                if is_err:
                    gw_error_calls += 1
                if has_dur:
                    try:
                        gw_durations.append(max(0, int(r.duration_ms)))
                    except (TypeError, ValueError):
                        pass

            un = str(r.actor or "").strip()
            if not _is_human_actor(un):
                continue
            sid = str(r.session_id or "")
            pid = str(r.preset_id or "")
            d_key = _to_shanghai_day(r.at)
            if sid:
                active_human_users.add(un)
                user_sessions.setdefault(un, set()).add(sid)
                if d_key in trend_users:
                    trend_users[d_key].add(un)
            if act in ("user_input", "turn_end", "open_api_call", "mcp_call", "ptc_call", "tool_call"):
                active_human_users.add(un)
                if d_key in trend_users:
                    trend_users[d_key].add(un)
                inc = 1 if act in ("user_input", "open_api_call") else 0
                user_calls[un] = user_calls.get(un, 0) + inc
                if inc and d_key in trend_calls:
                    trend_calls[d_key] += inc
            if pid and pid in preset_alias_to_item:
                mapped_item = preset_alias_to_item[pid]
                cap_users.setdefault(mapped_item, set()).add(un)
                if act == "user_input":
                    cap_calls[mapped_item] = cap_calls.get(mapped_item, 0) + 1
                if sid:
                    cap_sessions.setdefault(mapped_item, set()).add(sid)

        open_tickets = feedback_store.count_pending()

    by_capability: list[dict] = []
    for ci in catalog_items:
        iid = ci["item"]
        by_capability.append(
            {
                "item": iid,
                "title": ci["title"],
                "category": ci["category"],
                "visibility_mode": ci["visibility_mode"],
                "owner_dept": ci.get("owner_dept") or "",
                "featured": bool(ci.get("featured")),
                "installed_users": int(installed_counts.get(iid, 0)),
                "active_users": len(cap_users.get(iid, set())),
                "session_count": len(cap_sessions.get(iid, set())),
                "call_count": int(cap_calls.get(iid, 0)),
            }
        )
    by_capability.sort(key=lambda x: (-x["call_count"], -x["active_users"], -x["installed_users"], x["item"]))

    # 按 单位 × 部门 聚合（同时维护全局 DISTINCT username 去重汇总）
    org_buckets: dict[tuple[str, str], dict] = {}
    all_known_humans = (set(users_by_name.keys()) | active_human_users)
    global_total_users: set[str] = set()
    global_auth_users: set[str] = set()
    global_active_users: set[str] = set()
    global_sessions: set[str] = set()
    global_calls_sum = 0

    for uname in sorted(all_known_humans):
        if not _is_human_actor(uname):
            continue
        u = users_by_name.get(uname) or {}
        fb_unit, fb_dept = user_org_fallback.get(uname, ("", ""))
        unit_name = str(u.get("company_name") or fb_unit or "未分配单位").strip()
        dept_name = str(u.get("dept") or u.get("dept_path") or fb_dept or "未分配部门").strip()
        key = (unit_name, dept_name)
        b = org_buckets.setdefault(
            key,
            {
                "unit_name": unit_name,
                "dept_name": dept_name,
                "_total_set": set(),
                "_auth_set": set(),
                "_active_set": set(),
                "_sess_set": set(),
                "call_count": 0,
            },
        )
        b["_total_set"].add(uname)
        global_total_users.add(uname)
        is_auth = (uname in authorized_set) or access_store.is_platform_access_allowed(uname)
        if is_auth:
            b["_auth_set"].add(uname)
            global_auth_users.add(uname)
        if uname in active_human_users:
            b["_active_set"].add(uname)
            global_active_users.add(uname)
        u_sids = user_sessions.get(uname, set())
        b["_sess_set"].update(u_sids)
        global_sessions.update(u_sids)
        c_val = int(user_calls.get(uname, 0))
        b["call_count"] += c_val
        global_calls_sum += c_val

    by_org: list[dict] = []
    for b in org_buckets.values():
        by_org.append(
            {
                "unit_name": b["unit_name"],
                "dept_name": b["dept_name"],
                "total_users": len(b["_total_set"]),
                "authorized_users": len(b["_auth_set"]),
                "active_users": len(b["_active_set"]),
                "session_count": len(b["_sess_set"]),
                "call_count": b["call_count"],
            }
        )
    by_org.sort(key=lambda x: (-x["active_users"], -x["call_count"], x["unit_name"], x["dept_name"]))

    daily_trend = [
        {
            "date": d_str,
            "active_users": len(trend_users[d_str]),
            "invocations": int(trend_calls[d_str]),
        }
        for d_str in window_dates
    ]
    zero_usage_capabilities = [
        {
            "id": r["item"],
            "title": r["title"],
            "category": r["category"],
        }
        for r in by_capability
        if r["call_count"] == 0
    ]
    gateway_metrics = {
        "total_calls": int(gw_total_calls),
        "error_calls": int(gw_error_calls),
        "error_rate_pct": round((gw_error_calls / gw_total_calls) * 100.0, 2) if gw_total_calls > 0 else 0.0,
        "avg_duration_ms": int(round(sum(gw_durations) / len(gw_durations))) if gw_durations else 0,
    }
    ops_alerts = _collect_ops_alerts()

    summary = {
        "window_days": clean_days,
        "since_day": since_day,
        "total_users": len(global_total_users),
        "authorized_users": len(global_auth_users),
        "active_users": len(global_active_users),
        "total_sessions": len(global_sessions),
        "total_calls": global_calls_sum,
        "catalog_total": len(catalog_items),
        "zero_usage_count": len(zero_usage_capabilities),
        "open_feedback_tickets": open_tickets,
    }
    return {
        "ok": True,
        "window_days": clean_days,
        "overview": summary,
        "daily_trend": daily_trend,
        "zero_usage_capabilities": zero_usage_capabilities,
        "gateway_metrics": gateway_metrics,
        "ops_alerts": ops_alerts,
        "by_capability": by_capability,
        "by_org": by_org,
        "global_dedup_totals": {
            "total_users": len(global_total_users),
            "authorized_users": len(global_auth_users),
            "active_users": len(global_active_users),
            "session_count": len(global_sessions),
            "call_count": global_calls_sum,
        },
    }


def ops_stats_usage(request: Request):
    _, err = _require_admin(request)
    if err:
        return err
    try:
        days = int(request.query_params.get("days") or 30)
    except ValueError:
        days = 30
    return _compute_usage_statistics(days=days)


def ops_stats_export_xlsx(request: Request):
    """生成三 Sheet 标准运营成效统计报表（总览指标 / 分场景与能力运营明细 / 分单位部门成效［全局去重］）。"""
    _, err = _require_admin(request)
    if err:
        return err
    try:
        days = int(request.query_params.get("days") or 30)
    except ValueError:
        days = 30
    stats = _compute_usage_statistics(days=days)
    ov = stats["overview"]
    dedup = stats["global_dedup_totals"]
    prod = get_product_name(engine)

    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = openpyxl.Workbook()
    hdr_fill = PatternFill(fill_type="solid", start_color="006B5B", end_color="006B5B")
    sub_fill = PatternFill(fill_type="solid", start_color="E6F2EF", end_color="E6F2EF")
    hdr_font = Font(name="Microsoft YaHei", size=11, bold=True, color="FFFFFF")
    bold_font = Font(name="Microsoft YaHei", size=10, bold=True)
    body_font = Font(name="Microsoft YaHei", size=10)

    def _style_header(ws, count: int, widths: list[int]):
        for c in range(1, count + 1):
            cell = ws.cell(row=1, column=c)
            cell.fill = hdr_fill
            cell.font = hdr_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
        for idx, w in enumerate(widths, start=1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(idx)].width = w

    # Sheet 1: 总览指标
    ws1 = wb.active
    ws1.title = "总览指标"
    ws1.append(["指标名称", "统计数值", "统计口径说明"])
    _style_header(ws1, 3, [28, 18, 52])
    gw = stats.get("gateway_metrics") or {}
    s1_rows = [
        ("平台名称", prod, "当前平台品牌标识"),
        ("统计周期（天）", ov["window_days"], f"自 {ov['since_day']} 起至今日（北京时间）"),
        ("纳管总人数（全局去重）", ov["total_users"], "按 DISTINCT username 去重，剔除系统与自动化密钥"),
        ("已开通准入人数（全局去重）", ov["authorized_users"], "满足平台登录准入策略的唯一实名员工数"),
        ("活跃使用人数 UV（全局去重）", ov["active_users"], "周期内发生真实会话或应用调用的唯一员工数（剔除管理员巡检）"),
        ("累计智能体会话数", ov["total_sessions"], "真实员工智能体交互会话数"),
        ("累计场景与能力调用次数", ov["total_calls"], "业务应用访问与智能体任务调用总次数"),
        ("模型与工具执行总次数", gw.get("total_calls", 0), "周期内开放网关、模型与工具执行日志总数"),
        ("平均执行响应耗时 (ms)", gw.get("avg_duration_ms", 0), "周期内具备耗时记录的模型与工具调用均值"),
        ("执行异常报错率 (%)", gw.get("error_rate_pct", 0.0), "周期内执行错误事件占执行总次数比例"),
        ("已上架场景与能力总数", ov["catalog_total"], "含业务应用、工作台插件、数字员工、技能与连接器"),
        ("周期零调用闲置能力数", len(stats.get("zero_usage_capabilities") or []), "周期内调用次数为 0 的已上架能力数量"),
        ("待处理反馈工单数", ov["open_feedback_tickets"], "状态为 open 或 in_progress 的员工反馈工单"),
    ]
    for r_vals in s1_rows:
        ws1.append(list(r_vals))
        for c in range(1, 4):
            ws1.cell(row=ws1.max_row, column=c).font = body_font

    # Sheet 2: 分场景与能力运营明细
    ws2 = wb.create_sheet("分场景与能力运营明细")
    ws2.append(["能力ID", "能力名称", "能力分类", "可见范围", "归口部门", "真实启用人数", "周期活跃人数(UV)", "关联会话数", "周期调用次数"])
    _style_header(ws2, 9, [30, 24, 14, 14, 20, 16, 18, 14, 16])
    for row in stats["by_capability"]:
        ws2.append(
            [
                row["item"],
                row["title"],
                row["category"],
                row["visibility_mode"],
                row["owner_dept"],
                row["installed_users"],
                row["active_users"],
                row["session_count"],
                row["call_count"],
            ]
        )
        for c in range(1, 10):
            ws2.cell(row=ws2.max_row, column=c).font = body_font

    # Sheet 3: 分单位部门成效
    ws3 = wb.create_sheet("分单位部门成效")
    ws3.append(["所属单位", "所属部门", "登记人数", "已准入人数", "活跃人数(UV)", "智能体会话数", "能力调用次数"])
    _style_header(ws3, 7, [30, 26, 14, 14, 16, 16, 16])
    for row in stats["by_org"]:
        ws3.append(
            [
                row["unit_name"],
                row["dept_name"],
                row["total_users"],
                row["authorized_users"],
                row["active_users"],
                row["session_count"],
                row["call_count"],
            ]
        )
        for c in range(1, 8):
            ws3.cell(row=ws3.max_row, column=c).font = body_font

    ws3.append(
        [
            "全局总计（按人员 DISTINCT 去重）",
            "—",
            dedup["total_users"],
            dedup["authorized_users"],
            dedup["active_users"],
            dedup["session_count"],
            dedup["call_count"],
        ]
    )
    for c in range(1, 8):
        cell = ws3.cell(row=ws3.max_row, column=c)
        cell.font = bold_font
        cell.fill = sub_fill

    buf = io.BytesIO()
    wb.save(buf)
    stamp = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y%m%d")
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="xiaoxin-usage-report-{stamp}.xlsx"',
            "Cache-Control": "no-store",
        },
    )


# 同一套路由挂两份：浏览器经 hub 代理走 /services/platform 前缀，
# 实例直接打容器 http://platform:8000 不带前缀
for prefix in ("", SERVICE_PATH):
    register_foundation(
        app,
        prefix,
        engine,
        _identify,
        _roles_of,
        SERVICE_TOKEN,
        ai_calls=_ai_call_events,
        on_access_policy_change=_revoke_unauthorized_hub_instances,
        catalog=catalog_store,
        evict_user_caches_fn=evict_user_caches,
    )
    async def _dispatch_workshop_exact_llm(tier_id: str, payload_obj: dict, *, timeout_sec: float = 60.0):
        def _load_ctx():
            nodes = _resolve_exact_tier_nodes(tier_id)
            if not tier_has_exact_custom_llm_endpoint(nodes):
                return None, None, None
            t_def = next((t for t in _tier_defs() if t.get("id") == tier_id), None)
            r_cfg = dict(load_gateway_resilience(engine))
            r_cfg["timeout_sec"] = max(float(r_cfg.get("timeout_sec") or 60), float(timeout_sec))
            return nodes, t_def, r_cfg

        nodes, t_def, r_cfg = await asyncio.to_thread(_load_ctx)
        if not nodes:
            return None
        res = await dispatch_exact_tier_sync(
            tier_id=tier_id,
            base_req=payload_obj,
            tier_def=t_def,
            bound_nodes=nodes,
            resilience_cfg=r_cfg,
            has_fallback_tier=False,
            router=_EXACT_LLM_ROUTER,
        )
        resp = res.get("response")
        if resp is None:
            raise httpx.ConnectError(str(res.get("error") or "exact upstream unreachable"))
        try:
            parsed = resp.json()
        except Exception:
            parsed = getattr(resp, "text", "")
        return resp.status_code, parsed

    register_catalog_routes(
        app,
        prefix,
        catalog=catalog_store,
        egress=egress_store,
        services=service_store,
        audit=audit_store,
        identify=_identify,
        roles_of=_roles_of,
        service_token=SERVICE_TOKEN,
        gateway_url_fn=lambda: _LITELLM,
        master_key=_LITELLM_KEY,
        default_model_fn=_default_chat_model_id,
        exact_llm_dispatch_fn=_dispatch_workshop_exact_llm,
    )
    register_mirrors_routes(
        app,
        prefix,
        catalog=catalog_store,
        services=service_store,
        audit=audit_store,
        identify=_identify,
        roles_of=_roles_of,
        service_token=SERVICE_TOKEN,
        public_origin=PUBLIC_ORIGIN,
    )
    register_library_routes(
        app,
        prefix,
        library=library_store,
        audit=audit_store,
        identify=_identify,
        require_admin=_require_admin,
    )
    register_collab_routes(
        app,
        prefix,
        engine=engine,
        collab_store=collab_store,
        share_store=share_store,
        library=library_store,
        services=service_store,
        automation_keys=automation_key_store,
        audit=audit_store,
        identify=_identify,
        roles_of=_roles_of,
        display_name_fn=_display_name,
        service_token=SERVICE_TOKEN,
        hub_api_url=HUB_API,
        service_path=SERVICE_PATH,
    )
    register_security_routes(
        app,
        prefix,
        egress=egress_store,
        frames=frame_store,
        audit=audit_store,
        identify=_identify,
        roles_of=_roles_of,
        service_token=SERVICE_TOKEN,
    )
    register_help_routes(app, prefix)
    register_service_center_routes(
        app,
        prefix,
        engine=engine,
        registry=open_capability_registry,
        automation_keys=automation_key_store,
        services=service_store,
        identify=_identify,
        require_admin=_require_admin,
        service_token=SERVICE_TOKEN,
        public_origin=PUBLIC_ORIGIN,
        service_path=SERVICE_PATH,
    )
    register_open_gateway_routes(
        app,
        prefix,
        engine=engine,
        registry=open_capability_registry,
        automation_keys=automation_key_store,
        services=service_store,
        catalog=catalog_store,
        library=library_store,
        audit=audit_store,
        identify=_identify,
        require_admin=_require_admin,
        roles_of=_roles_of,
        service_token=SERVICE_TOKEN,
        public_origin=PUBLIC_ORIGIN,
        hub_api_url=HUB_API,
        llm_gateway_url_fn=lambda: (
            os.environ.get("DSH_LLM_GATEWAY_URL")
            or f"{os.environ.get('DSH_MODEL_GATEWAY_URL', 'http://model-gateway:4000').rstrip('/').removesuffix('/v1')}/v1"
        ),
        llm_gateway_key_fn=lambda: _LITELLM_KEY,
        primary_model_fn=lambda: _tier_map().get("dsh-default", ""),
        resolve_exact_tier_nodes_fn=_resolve_exact_tier_nodes,
        resolve_exact_model_node_fn=_resolve_exact_model_node,
        model_tiers_snapshot_fn=_build_model_tiers_snapshot,
        automation_trigger_fn=_execute_automation_trigger,
    )
    app.add_api_route(prefix + "/", root_page, methods=["GET"])
    app.add_api_route(prefix + "/api/whoami", whoami, methods=["GET"])
    app.add_api_route(
        prefix + "/api/me/spawn-profile", api_me_spawn_profile, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/internal/spawn-profile/{username}",
        api_internal_spawn_profile,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/instance/schedule-state",
        api_instance_schedule_state,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/instance/restart", instance_restart, methods=["POST"]
    )
    app.add_api_route(
        prefix + "/api/instance/reset-plugins", instance_reset_plugins, methods=["POST"]
    )
    app.add_api_route(prefix + "/oauth_login", oauth_login, methods=["GET"])
    app.add_api_route(
        prefix + "/oauth_callback", oauth_callback, methods=["GET"]
    )
    app.add_api_route(prefix + "/healthz", healthz, methods=["GET"])
    # P3 MCP 通道（streamable-http）：实例直连，含身份核验与个人资料库检索读取
    app.add_api_route(prefix + "/mcp", mcp, methods=["POST"])
    app.add_api_route(prefix + "/ops", ops_page, methods=["GET"])
    app.add_api_route(
        prefix + "/ops/ops-assets/{asset_path:path}", ops_assets, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/ops-assets/{asset_path:path}", ops_assets, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/instances", ops_instances, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/instances/keep-alive",
        ops_list_keep_alive,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/instances/{username}/keep-alive",
        ops_set_keep_alive,
        methods=["PUT"],
    )
    app.add_api_route(
        prefix + "/api/internal/keep-alive",
        api_internal_keep_alive,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/internal/schedule-plan",
        api_internal_schedule_plan,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/internal/schedule-wake-ack",
        api_internal_schedule_wake_ack,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/internal/prewarm-candidates",
        api_internal_prewarm_candidates,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/instances/prewarm",
        ops_trigger_prewarm,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/automation/trigger",
        api_automation_trigger,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/automation-keys",
        ops_list_automation_keys,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/automation-keys",
        ops_create_automation_key,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/automation-keys/{key_id}",
        ops_update_automation_key,
        methods=["PUT"],
    )
    app.add_api_route(
        prefix + "/api/admin/automation-keys/{key_id}",
        ops_revoke_automation_key,
        methods=["DELETE"],
    )
    app.add_api_route(
        prefix + "/api/admin/backup/export",
        ops_export_backup,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/instances/{username}/stop",
        ops_stop_instance,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/instances/{username}/start",
        ops_start_instance,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/instances/{username}/restart",
        ops_restart_instance,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/instances/{username}/reset-plugins",
        ops_reset_instance_plugins,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/ops/log-targets",
        ops_log_targets,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/diagnostics/logs",
        ops_diagnostics_logs,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/diagnostics/bundle",
        ops_diagnostics_bundle,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/deployment/snapshot",
        ops_deployment_snapshot,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/internal/deployment-snapshot",
        api_internal_deployment_snapshot,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/runtime-quotas",
        api_runtime_quotas,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/runtime-quotas",
        ops_get_runtime_quotas,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/runtime-quotas",
        ops_set_runtime_quotas,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/health", ops_health, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/model-tiers", ops_model_tiers,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-tiers", ops_set_tier,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-tiers/defs", ops_save_model_tier_defs,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-tiers/defs/{tier_id}", ops_delete_model_tier_def,
        methods=["DELETE"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-router", ops_put_model_router,
        methods=["PUT"],
    )
    app.add_api_route(
        prefix + "/api/admin/gateway-resilience", ops_get_gateway_resilience,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/gateway-resilience", ops_put_gateway_resilience,
        methods=["PUT"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-router/test", ops_test_model_router,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-swap", ops_swap_backup,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-pool", ops_add_pool_model,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-pool/discover", ops_discover_pool_models,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-pool/probe", ops_probe_draft_pool_model,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-pool/probe-protocol", ops_probe_pool_model_protocol,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-pool/{tier_id}/probe",
        ops_model_test, methods=["GET", "POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-pool/{model_id}",
        ops_update_pool_model, methods=["PUT"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-pool/{model_id}",
        ops_remove_pool_model, methods=["DELETE"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-test/{tier_id}",
        ops_model_test, methods=["GET", "POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-tiers/{tier_id}/test",
        ops_model_test, methods=["GET", "POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/overview", ops_overview, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/recycle", ops_recycle, methods=["POST"]
    )
    app.add_api_route(
        prefix + "/api/admin/ai-usage", ops_ai_usage, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/users", ops_users, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/users/{username}/status",
        ops_set_user_status,
        methods=["POST"],
    )
    app.add_api_route(prefix + "/api/feedback", api_submit_feedback, methods=["POST"])
    app.add_api_route(prefix + "/api/feedback/mine", api_list_my_feedback, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/feedback", ops_list_feedback, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/feedback/{ticket_id}", ops_patch_feedback, methods=["PATCH"])
    app.add_api_route(
        prefix + "/api/internal/verify-inspector",
        api_internal_verify_inspector,
        methods=["GET"],
    )
    app.add_api_route(prefix + "/api/admin/stats/usage", ops_stats_usage, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/stats/export.xlsx", ops_stats_export_xlsx, methods=["GET"])


def _seed_internal_roles():
    """种子管理员、配置中心、服务接入、内置数字员工与个人资料库检索表幂等初始化。"""
    from app.foundation import ConfigStore, RoleStore

    audit_store.ensure()
    user_status_store.ensure()
    egress_store.ensure()
    egress_store.seed_defaults()
    frame_store.ensure()
    catalog_store.ensure()
    catalog_store.seed_builtins()
    library_store.ensure()
    feedback_store.ensure()
    automation_key_store.ensure()
    open_capability_registry.ensure()

    names = [
        n.strip()
        for n in os.environ.get("DSH_PLATFORM_ADMINS", "").split(",")
        if n.strip()
    ]
    if not names and os.environ.get("DSH_IDP", "").strip().lower() != "isc":
        adm = os.environ.get("DSH_ADMIN_USER", "").strip()
        if adm:
            names = [adm]
    role_store = RoleStore(engine)
    role_store.ensure()
    if names:
        role_store.seed(names)
    conf = ConfigStore(engine)
    conf.ensure()
    keep_alive_store.ensure()
    schedule_wake_store.ensure()
    access_store.ensure()
    service_store.ensure()
    for seed in json.loads(os.environ.get("DSH_SEED_SERVICES") or "[]"):
        if seed.get("name") and seed.get("url"):
            service_store.seed(
                seed["name"], seed["url"], seed.get("token") or "",
                title=seed.get("title") or "",
            )
    threading.Thread(
        target=_apply_tiers_with_retry, daemon=True).start()
