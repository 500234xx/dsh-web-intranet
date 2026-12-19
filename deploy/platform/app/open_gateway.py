"""统一开放公共能力网关（Open Capability Gateway，/api/open/v1/*）。

复用底座既有身份名录、模型网关、自动化唤醒、个人资料库与无状态公共服务容器池（doc / vision / speech / decision 等），
向三类调用方（Web 个人容器、外部业务后端/脚本、员工本地 PC 智能体）同时提供：
  1. 标准双向真流式 REST 接口：/api/open/v1/<service_id>/<action>
  2. 按能力域拆分的独立 Streamable-HTTP MCP：POST /api/open/v1/<service_id>/mcp
  3. 按需多域组合 Streamable-HTTP MCP：POST /api/open/v1/mcp?services=doc,idp,decision
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Callable
import copy
import hashlib
import hmac
import ipaddress
import json
import logging
import mimetypes
import os
import re
import secrets
import ssl
import sys
import threading
import time
from typing import Any
import urllib.parse
import weakref

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
import httpx
from sqlalchemy import text

from app.catalog import CatalogStore, record_usage_daily
from app.foundation import (
    PLATFORM_VERSION,
    AutomationKeyStore,
    ConfigStore,
    RoleStore,
    ServiceStore,
    directory_snapshot,
    get_platform_internal_url,
    now_iso,
    scrub_secrets,
)
from app.model_orchestrator import (
    LlmSseNormalizer,
    advance_fallback_cascade_step,
    append_query_params,
    apply_tier_request_overrides,
    build_direct_llm_headers,
    build_thinking_recovery_retry_request,
    canonical_thinking_intent,
    clear_node_rejected_fields,
    coerce_bool_strict,
    compute_resource_references,
    detect_gateway_wrapped_auth_error,
    detect_thinking_exhausted_empty_response,
    evaluate_system_one_route,
    expand_exact_llm_candidates,
    extract_sent_thinking_params,
    finalize_cascade_cache,
    get_node_rejected_fields,
    is_exact_custom_llm_endpoint,
    is_qwen_model_node,
    load_gateway_resilience,
    load_system_one_router_config,
    normalize_auth_mode,
    normalize_llm_error_response,
    normalize_llm_json_response,
    normalize_model_api_base,
    normalize_protocol_profile,
    normalize_reasoning_effort,
    normalize_thinking_protocol,
    parse_env_extra_headers,
    should_use_direct_llm_router,
    tier_has_exact_custom_llm_endpoint,
)
from app.open_api_bridge import (
    CapabilityBindingStore,
    build_endpoint_invocation_from_args,
    compile_endpoints_to_mcp_tools,
    execute_admin_api_client_proxy,
    execute_image_gen_via_chat_model,
    execute_vision_ocr_via_model_tier,
    extract_json_path,
    normalize_service_endpoints,
    parse_api_import_spec,
    sanitize_operation_id,
    strip_internal_mcp_tool_fields,
)
from app.roster_import import VALID_USERNAME_RE, split_delimited_tokens

logger = logging.getLogger("dsh.platform.open_gateway")
MAX_ALLOWED_USERS = int(os.environ.get("DSH_OPEN_SERVICE_MAX_ALLOWED_USERS", "2000") or 2000)

SERVICE_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")
CATEGORY_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
FORBIDDEN_UPSTREAM_PORTS = {5432, 15432, 32108, 8081, 18081, 32101, 32106}
FORBIDDEN_UPSTREAM_HOSTS = {"hub", "platform-db", "litellm-db", "platform"}
RESERVED_SERVICE_IDS = {
    "catalog",
    "mcp",
    "directory",
    "library",
    "collab",
    "kb",
    "decision",
    "image",
    "embedding",
}
CORE_NON_DELETABLE_SERVICES = frozenset({"doc"})
OPTIONAL_PRESET_SERVICE_IDS = frozenset({"speech", "vision", "image", "embedding", "decision"})
SLOT_ROUTED_VIRTUAL_SERVICE_IDS = frozenset({"speech", "vision", "image", "image_edit", "embedding", "rerank", "decision"})
DECISION_ADAPTERS = ("system_one", "openai_structured")
VISION_ADAPTERS = ("", "rest", "openai_chat_vision")
IMAGE_ADAPTERS = ("", "openai_images", "openai_chat_image")


def _is_openai_v1_upstream(adapter: str, urls: list[str] | tuple[str, ...]) -> bool:
    """判断是否为 OpenAI Structured 适配器或以 /v1 结尾的模型网关节点。"""
    if str(adapter or "").strip().lower() == "openai_structured":
        return True
    return any(str(u or "").strip().rstrip("/").endswith("/v1") for u in (urls or ()))


def _effective_health_path(
    adapter: str,
    urls: list[str] | tuple[str, ...],
    raw_health_path: str = "",
    default_spec_hp: str = "/healthz",
) -> str:
    """解析上游服务有效健康检查路径：openai_structured 或 /v1 节点默认走 /models，避免打 /v1/healthz 误报 404。"""
    hp = str(raw_health_path or "").strip()
    if hp and not hp.startswith("/"):
        hp = "/" + hp
    if _is_openai_v1_upstream(adapter, urls) and hp in ("", "/healthz"):
        return "/models"
    return hp or default_spec_hp or "/healthz"


def _internal_model_gateway_token_for_url(url: str) -> str:
    """仅当目标节点与平台内置 model-gateway 同源且未显式填写令牌时，自动复用 LITELLM_MASTER_KEY 探活与调用。"""
    master = (os.environ.get("LITELLM_MASTER_KEY") or "").strip()
    if not master:
        return ""
    parsed_target = urllib.parse.urlparse(str(url or "").strip())
    if not parsed_target.scheme or not parsed_target.netloc:
        return ""
    target_origin = f"{parsed_target.scheme.lower()}://{parsed_target.netloc.lower()}"
    internal_origins: set[str] = set()
    for raw_gw in (
        os.environ.get("DSH_MODEL_GATEWAY_URL") or "http://model-gateway:4000",
        os.environ.get("DSH_LLM_GATEWAY_URL") or "http://model-gateway:4000/v1",
    ):
        pg = urllib.parse.urlparse(str(raw_gw).strip())
        if pg.scheme and pg.netloc:
            internal_origins.add(f"{pg.scheme.lower()}://{pg.netloc.lower()}")
    return master if target_origin in internal_origins else ""

DEFAULT_OPEN_CATEGORIES: tuple[tuple[str, str, int], ...] = (
    ("agent", "智能体对话与会话", 10),
    ("llm", "模型路由与快速决策", 20),
    ("doc", "公共文档与个人资料库", 30),
    ("multimodal", "视觉与语音多模态", 40),
    ("idp", "身份与能力目录发现", 50),
    ("automation", "自动化编排唤醒", 60),
    ("mcp", "标准 MCP 工具协议网关", 70),
    ("custom", "自定义扩展服务", 100),
)

_REAL_ASYNC_CLIENT = httpx.AsyncClient
_LOOP_HTTP_CLIENTS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient] = weakref.WeakKeyDictionary()
_BG_AGENT_TASKS: set[asyncio.Task] = set()
_AUDIT_BG_TASKS: set[asyncio.Task] = set()
_AUDIT_BG_MAX_PENDING = 512


async def close_shared_async_clients() -> None:
    """应用关闭时优雅收尾进程级共享 httpx.AsyncClient 与后台异步审计/任务句柄，防止连接与任务泄漏。"""
    clients = list(_LOOP_HTTP_CLIENTS.values())
    _LOOP_HTTP_CLIENTS.clear()
    for cli in clients:
        try:
            if not cli.is_closed:
                await cli.aclose()
        except Exception:
            pass
    if _AUDIT_BG_TASKS:
        pending_audit = [t for t in list(_AUDIT_BG_TASKS) if not t.done()]
        if pending_audit:
            try:
                await asyncio.wait(pending_audit, timeout=2.0)
            except Exception:
                pass
        for t in list(_AUDIT_BG_TASKS):
            if not t.done():
                t.cancel()
    if _BG_AGENT_TASKS:
        for t in list(_BG_AGENT_TASKS):
            if not t.done():
                t.cancel()


def _build_tls_verify_context() -> ssl.SSLContext | bool:
    """加载系统默认根证书并在存在内网自签根证书（DSH_TLS_CA_FILE）时追加信任，绝不关闭证书校验。"""
    ca_path = (os.environ.get("DSH_TLS_CA_FILE") or "").strip()
    if ca_path and os.path.isfile(ca_path):
        try:
            ctx = ssl.create_default_context()
            ctx.load_verify_locations(cafile=ca_path)
            return ctx
        except ssl.SSLError:
            return True
    return True


def resolve_hub_proxy_base(effective_hub_api: str) -> str:
    """解析 JupyterHub ConfigurableHTTPProxy（/user/<u_enc>/* 路由面）基址：
    - 优先读取 DSH_HUB_PROXY_URL 显式覆盖；
    - 单机 Compose 内部 API 口（:8081）自动映射至同主机 ConfigurableHTTPProxy（:8000，按 DSH_TLS_ENABLE 切协议）；
    - 五子栈集群宿主机内部 API 高端口（默认 :32101）优先回落至 DSH_PUBLIC_ORIGIN 或同主机 :31081；
    - 其余地址（如单测回环桩端口）原样剥离 /hub/api 后返回。
    """
    explicit = (os.environ.get("DSH_HUB_PROXY_URL") or "").strip().rstrip("/")
    if explicit:
        return explicit
    raw_base = (effective_hub_api or "").rstrip("/").removesuffix("/hub/api").removesuffix("/api")
    if not raw_base:
        return ""
    parsed = urllib.parse.urlsplit(raw_base)
    if not parsed.hostname:
        return raw_base
    tls_on = (os.environ.get("DSH_TLS_ENABLE") or "").strip().lower() in ("1", "true", "yes")
    if parsed.port == 8081:
        scheme = "https" if tls_on else (parsed.scheme or "http")
        return f"{scheme}://{parsed.hostname}:8000"
    try:
        hub_api_port = int(os.environ.get("DSH_HUB_API_PORT") or "32101")
    except ValueError:
        hub_api_port = 32101
    if parsed.port == hub_api_port:
        pub = (os.environ.get("DSH_PUBLIC_ORIGIN") or "").strip().rstrip("/")
        if pub:
            return pub
        scheme = "https" if tls_on else (parsed.scheme or "http")
        return f"{scheme}://{parsed.hostname}:31081"
    return raw_base


def get_shared_async_client() -> httpx.AsyncClient:
    """获取绑定当前事件循环的进程级共享 httpx.AsyncClient（max_connections=200, max_keepalive=60）。
    若单元测试对 httpx.AsyncClient 进行了 monkeypatch，则尊重桩实现而不走全局池缓存。
    """
    if httpx.AsyncClient is not _REAL_ASYNC_CLIENT:
        try:
            return httpx.AsyncClient(
                limits=httpx.Limits(max_connections=200, max_keepalive_connections=60),
                timeout=httpx.Timeout(180.0, connect=10.0),
                trust_env=False,
                follow_redirects=False,
            )
        except TypeError:
            return httpx.AsyncClient(timeout=180.0)
    loop = asyncio.get_running_loop()
    cli = _LOOP_HTTP_CLIENTS.get(loop)
    if cli is None or cli.is_closed:
        cli = _REAL_ASYNC_CLIENT(
            limits=httpx.Limits(max_connections=200, max_keepalive_connections=60),
            timeout=httpx.Timeout(180.0, connect=10.0),
            trust_env=False,
            follow_redirects=False,
            verify=_build_tls_verify_context(),
        )
        _LOOP_HTTP_CLIENTS[loop] = cli
    return cli


def _merge_upstream_headers(raw_headers: Any, prev_headers: dict | None = None) -> dict[str, str]:
    """合并上游服务池自定义鉴权/路由 Header 字典：对掩码占位符（******）自动保留已存密文。"""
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


def _mask_upstream_headers(headers: dict | None) -> dict[str, str]:
    if not isinstance(headers, dict):
        return {}
    return {str(k): "******" for k in headers if str(k).strip()}


async def dispatch_mcp_jsonrpc(
    request: Request,
    *,
    server_name: str,
    server_version: str = PLATFORM_VERSION,
    tools: list[dict],
    call_handler: Callable[[str, dict], Any],
):
    """全仓共享 Streamable-HTTP MCP JSON-RPC 2.0 协议分发器（供 /mcp 与 /api/open/v1/*/mcp 共用）。"""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid JSON body"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "invalid JSON body"}, status_code=400)

    method = str(body.get("method") or "")
    mid = body.get("id")

    def _result(res: Any) -> dict:
        return {"jsonrpc": "2.0", "id": mid, "result": res}

    def _error(code: int, msg: str) -> dict:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": msg}}

    if method == "initialize":
        params = body.get("params") if isinstance(body.get("params"), dict) else {}
        return _result(
            {
                "protocolVersion": str(params.get("protocolVersion") or "2025-03-26"),
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"listChanged": False},
                    "prompts": {"listChanged": False},
                },
                "serverInfo": {"name": server_name, "version": server_version},
            }
        )
    if method == "ping":
        return _result({})
    if method.startswith("notifications/"):
        return Response(status_code=202)
    if method == "tools/list":
        return _result({"tools": tools})
    if method == "resources/list":
        return _result({"resources": []})
    if method == "resources/templates/list":
        return _result({"resourceTemplates": []})
    if method == "prompts/list":
        return _result({"prompts": []})
    if method == "tools/call":
        params = body.get("params") if isinstance(body.get("params"), dict) else {}
        tool_name = str(params.get("name") or "").strip()
        raw_args = params.get("arguments")
        args = raw_args if isinstance(raw_args, dict) else {}
        known_names = {t["name"] for t in tools}
        if tool_name not in known_names:
            return _error(-32601, f"unknown tool: {tool_name}")
        try:
            outcome = call_handler(tool_name, args)
            if asyncio.iscoroutine(outcome):
                outcome = await outcome
        except Exception as exc:
            return _result(
                {
                    "content": [{"type": "text", "text": f"工具执行失败：{exc}"}],
                    "isError": True,
                }
            )
        return _result(outcome)
    return _error(-32601, f"method not found: {method}")


def validate_upstream_service_url(raw_url: str) -> str:
    """校验公共能力后端节点 URL，拦截宿主机回环、云元数据与核心控制面敏感端口防 SSRF。"""
    u_str = str(raw_url or "").strip().rstrip("/")
    if not u_str:
        raise ValueError("后端节点 URL 不能为空")
    parsed = urllib.parse.urlparse(u_str)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"非法的后端节点 URL：{raw_url}")
    host = parsed.hostname.strip().lower().rstrip(".")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if (
        not host
        or host in ("localhost", "0.0.0.0")
        or host.endswith(".localhost")
        or host in FORBIDDEN_UPSTREAM_HOSTS
        or re.match(r"^dsh-(?:web|app)-", host)
    ):
        raise ValueError(f"安全限制：禁止将平台控制面或本机回环作为公共能力上游（{host}）")
    if port in FORBIDDEN_UPSTREAM_PORTS:
        raise ValueError(f"安全限制：禁止指向受保护的内部管理或数据库端口（:{port}）")
    try:
        ip = ipaddress.ip_address(host)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise ValueError(f"安全限制：禁止指向回环或链路本地元数据网段（{host}）")
    except ValueError as exc:
        if "安全限制" in str(exc):
            raise
    return u_str


class UpstreamNodePool:
    """无状态公共服务多节点池负载均衡器（least-inflight 最少在途请求优先 + 同载轮询游标 + 故障自动摘除转移）。"""

    def __init__(self, cooldown_sec: float = 15.0):
        self.cooldown_sec = cooldown_sec
        self._lock = threading.Lock()
        self._rr_cursor = 0
        self._inflight: dict[str, int] = {}
        self._unhealthy_until: dict[str, float] = {}

    def order_candidates(self, urls: list[str]) -> list[str]:
        clean = list(dict.fromkeys(u.strip().rstrip("/") for u in urls if u and u.strip()))
        if not clean:
            return []
        now = time.monotonic()
        with self._lock:
            start = self._rr_cursor % len(clean)
            self._rr_cursor += 1
            rotated = clean[start:] + clean[:start]
            healthy = [u for u in rotated if self._unhealthy_until.get(u, 0.0) <= now]
            degraded = [u for u in rotated if self._unhealthy_until.get(u, 0.0) > now]
            healthy.sort(key=lambda u: self._inflight.get(u, 0))
            degraded.sort(key=lambda u: self._inflight.get(u, 0))
        return healthy + degraded

    def acquire(self, url: str) -> None:
        key = url.rstrip("/")
        with self._lock:
            self._inflight[key] = self._inflight.get(key, 0) + 1

    def release(self, url: str, *, failed: bool = False) -> None:
        key = url.rstrip("/")
        with self._lock:
            cur = self._inflight.get(key, 0)
            if cur <= 1:
                self._inflight.pop(key, None)
            else:
                self._inflight[key] = cur - 1
            if failed:
                self._unhealthy_until[key] = time.monotonic() + self.cooldown_sec
            else:
                self._unhealthy_until.pop(key, None)

    def inflight_of(self, url: str) -> int:
        with self._lock:
            return self._inflight.get(url.rstrip("/"), 0)


def _extract_msg_text_head(msg: Any, limit: int = 512) -> str:
    if not isinstance(msg, dict):
        return ""
    val = msg.get("content")
    if isinstance(val, str):
        return val[:limit]
    if isinstance(val, list):
        parts: list[str] = []
        total = 0
        for blk in val:
            if isinstance(blk, dict) and isinstance(blk.get("text"), str):
                seg = blk["text"][: max(0, limit - total)]
                if seg:
                    parts.append(seg)
                    total += len(seg)
                    if total >= limit:
                        break
        return "".join(parts)[:limit]
    return ""


def compute_llm_session_affinity_key(
    base_req: dict[str, Any] | None,
    *,
    caller: dict[str, Any] | None = None,
    headers: Any = None,
    strategy: str = "simple-shuffle",
) -> str:
    """提取会话前缀粘滞指纹（仅在 `prefix-affinity` 策略下启用，严格尊重管理员显式选择的随机/最少在途/低延迟/主备策略）。"""
    if strategy != "prefix-affinity" or not isinstance(base_req, dict):
        return ""
    sess_hdr = ""
    if headers is not None and hasattr(headers, "get"):
        sess_hdr = str(
            headers.get("x-dsh-session-id")
            or headers.get("x-session-id")
            or headers.get("x-conversation-id")
            or ""
        ).strip()
    explicit_user = str(base_req.get("user") or "").strip()
    actor = str((caller or {}).get("actor") or "").strip()
    if sess_hdr:
        return f"sid:{actor}|{sess_hdr}"

    msgs = base_req.get("messages") if isinstance(base_req.get("messages"), list) else []
    sys_head = ""
    first_user_head = ""
    for m in msgs:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "")
        if role == "system" and not sys_head:
            sys_head = _extract_msg_text_head(m, 384)
        elif role == "user" and not first_user_head:
            first_user_head = _extract_msg_text_head(m, 512)
        if sys_head and first_user_head:
            break
    seed = f"{actor}|{explicit_user}|{sys_head}|{first_user_head}"
    if not seed.replace("|", "").strip():
        return ""
    return hashlib.blake2b(seed.encode("utf-8", errors="ignore"), digest_size=12).hexdigest()


class ExactLlmEndpointRouter:
    """模型多实例端点直连负载均衡器（完整支持 prefix-affinity / simple-shuffle / least-busy / latency-based-routing / priority-failover）。"""

    def __init__(self, max_pools: int = 256, max_endpoints: int = 512):
        self._lock = threading.Lock()
        self._max_pools = max_pools
        self._max_endpoints = max_endpoints
        self._swrr_state: dict[tuple, dict[str, int]] = {}
        self._inflight: dict[str, int] = {}
        self._ewma_ms: dict[str, float] = {}
        self._fail_counts: dict[str, int] = {}
        self._unhealthy_until: dict[str, float] = {}

    def order_candidates(
        self,
        pool_key: str,
        candidates: list[dict[str, Any]],
        *,
        strategy: str = "simple-shuffle",
        affinity_key: str = "",
    ) -> list[dict[str, Any]]:
        if len(candidates) <= 1:
            return list(candidates)
        now = time.monotonic()
        with self._lock:
            healthy = [c for c in candidates if self._unhealthy_until.get(c["key"], 0.0) <= now]
            degraded = [c for c in candidates if self._unhealthy_until.get(c["key"], 0.0) > now]
            if strategy == "priority-failover":
                return healthy + degraded

            active = healthy if healthy else degraded
            tail = degraded if healthy else []
            if len(active) <= 1:
                return active + tail

            if strategy == "least-busy":
                ordered_busy = sorted(
                    active,
                    key=lambda c: (self._inflight.get(c["key"], 0), -int(c.get("weight") or 1)),
                )
                return [*ordered_busy, *tail]

            if strategy == "latency-based-routing":
                ordered_lat = sorted(
                    active,
                    key=lambda c: (self._ewma_ms.get(c["key"], 0.0), -int(c.get("weight") or 1)),
                )
                return [*ordered_lat, *tail]

            total_w = sum(max(1, int(c.get("weight") or 1)) for c in active)
            if strategy == "prefix-affinity" and affinity_key:
                digest = hashlib.blake2b(
                    f"{pool_key}|{affinity_key}".encode("utf-8", errors="ignore"),
                    digest_size=8,
                ).digest()
                slot = int.from_bytes(digest, "big") % total_w
                acc = 0
                sticky_idx = 0
                for idx, c in enumerate(active):
                    acc += max(1, int(c.get("weight") or 1))
                    if slot < acc:
                        sticky_idx = idx
                        break
                chosen = active[sticky_idx]
                rest = [c for i, c in enumerate(active) if i != sticky_idx]
                rest.sort(key=lambda c: -int(c.get("weight") or 1))
                return [chosen, *rest, *tail]

            sig = (str(pool_key or ""), tuple((c["key"], int(c.get("weight") or 1)) for c in active))
            cur = self._swrr_state.get(sig)
            if cur is None:
                if len(self._swrr_state) >= self._max_pools:
                    self._swrr_state.pop(next(iter(self._swrr_state)), None)
                cur = {c["key"]: 0 for c in active}
                self._swrr_state[sig] = cur

            best_idx = 0
            best_val: int | None = None
            for idx, c in enumerate(active):
                ck = c["key"]
                w = max(1, int(c.get("weight") or 1))
                cur[ck] = cur.get(ck, 0) + w
                if best_val is None or cur[ck] > best_val:
                    best_val = cur[ck]
                    best_idx = idx
            chosen = active[best_idx]
            cur[chosen["key"]] -= total_w

            rest = [c for i, c in enumerate(active) if i != best_idx]
            rest.sort(key=lambda c: -int(c.get("weight") or 1))
            return [chosen, *rest, *tail]

    def acquire(self, candidate_key: str) -> None:
        with self._lock:
            self._inflight[candidate_key] = self._inflight.get(candidate_key, 0) + 1

    def release(self, candidate_key: str, *, latency_ms: float | None = None) -> None:
        with self._lock:
            cur = self._inflight.get(candidate_key, 0)
            if cur <= 1:
                self._inflight.pop(candidate_key, None)
            else:
                self._inflight[candidate_key] = cur - 1
            if latency_ms is not None and latency_ms >= 0:
                prev = self._ewma_ms.get(candidate_key)
                self._ewma_ms[candidate_key] = latency_ms if prev is None else (prev * 0.7 + latency_ms * 0.3)

    def record_success(self, candidate_key: str) -> None:
        with self._lock:
            self._fail_counts.pop(candidate_key, None)
            self._unhealthy_until.pop(candidate_key, None)

    def record_failure(
        self,
        candidate_key: str,
        *,
        allowed_fails: int = 2,
        cooldown_sec: float = 15.0,
    ) -> None:
        with self._lock:
            if len(self._fail_counts) >= self._max_endpoints and candidate_key not in self._fail_counts:
                self._fail_counts.pop(next(iter(self._fail_counts)), None)
            cnt = self._fail_counts.get(candidate_key, 0) + 1
            self._fail_counts[candidate_key] = cnt
            if cooldown_sec > 0 and cnt >= max(1, int(allowed_fails)):
                if len(self._unhealthy_until) >= self._max_endpoints and candidate_key not in self._unhealthy_until:
                    self._unhealthy_until.pop(next(iter(self._unhealthy_until)), None)
                self._unhealthy_until[candidate_key] = time.monotonic() + float(cooldown_sec)

    def reset(self) -> None:
        with self._lock:
            self._swrr_state.clear()
            self._inflight.clear()
            self._ewma_ms.clear()
            self._fail_counts.clear()
            self._unhealthy_until.clear()
        clear_node_rejected_fields()


_EXACT_LLM_ROUTER = ExactLlmEndpointRouter()


def _is_retryable_exact_llm_status(status_code: int) -> bool:
    return status_code in (404, 429) or 500 <= status_code < 600


def collect_exact_node_secrets(bound_nodes: list[dict[str, Any]] | None) -> list[str]:
    secrets_list: list[str] = []
    for n in bound_nodes or []:
        if not isinstance(n, dict):
            continue
        for k_val in (n.get("api_key"),):
            s = str(k_val or "").strip()
            if s:
                secrets_list.append(s)
        for ep in n.get("endpoints") or []:
            if isinstance(ep, dict) and ep.get("api_key"):
                secrets_list.append(str(ep["api_key"]).strip())
        for d_key in ("headers", "query_params"):
            d_val = n.get(d_key)
            if isinstance(d_val, dict):
                for v in d_val.values():
                    sv = str(v or "").strip()
                    if sv:
                        secrets_list.append(sv)
    return secrets_list


def _redact_exact_error(raw_err: str, secrets_list: list[str] | None = None) -> str:
    cleaned = scrub_secrets(str(raw_err or ""))
    for sec in secrets_list or []:
        s = str(sec or "").strip()
        if s and len(s) >= 4:
            cleaned = cleaned.replace(s, "[REDACTED]")
    return cleaned[:300]


def _resolve_effective_effort_for_cascade(
    base_req: dict[str, Any],
    tier_def: dict[str, Any] | None,
    node_obj: dict[str, Any] | None,
    *,
    tier_id: str = "",
) -> str:
    if isinstance(base_req, dict) and "reasoning_effort" in base_req and base_req.get("reasoning_effort") is not None:
        return normalize_reasoning_effort(base_req.get("reasoning_effort"))
    eff = normalize_reasoning_effort(
        (tier_def or {}).get("reasoning_effort"),
        tier_id=tier_id or str((tier_def or {}).get("id") or ""),
        legacy_thinking_mode=(tier_def or {}).get("thinking_mode"),
    )
    if not eff and isinstance(node_obj, dict):
        eff = normalize_reasoning_effort(
            node_obj.get("reasoning_effort"),
            legacy_thinking_mode=node_obj.get("thinking_mode"),
        )
    return eff


def _build_node_cache_key(base_key: str, *, tier_id: str = "", effort: str = "") -> str:
    bk = str(base_key or "").strip()
    if not bk:
        return ""
    tid = str(tier_id or "").strip()
    intent = canonical_thinking_intent(effort) or "default"
    return f"{bk}|{tid}|{intent}"


def build_exact_candidate_request(
    base_req: dict[str, Any],
    tier_def: dict[str, Any] | None,
    candidate: dict[str, Any],
    *,
    tier_id: str = "",
    env_extra_headers: dict[str, str] | None = None,
) -> tuple[str, dict[str, str], dict[str, Any], frozenset[str]]:
    """为单个非标/直连模型端点构造完整目标 URL、鉴权头与上游请求体（与模型调试 100% 同源，并按档位+意图隔离复用节点拒绝字段缓存）。"""
    req_body = dict(base_req)
    node_obj = candidate.get("node") if isinstance(candidate.get("node"), dict) else None
    eff_effort = _resolve_effective_effort_for_cascade(base_req, tier_def, node_obj, tier_id=tier_id)
    cache_key = _build_node_cache_key(
        str(candidate.get("key") or candidate.get("node_id") or ""),
        tier_id=tier_id or str((tier_def or {}).get("id") or ""),
        effort=eff_effort,
    )
    skip_fields = get_node_rejected_fields(cache_key)
    req_body, injected_effort = apply_tier_request_overrides(
        req_body, tier_def, node_obj, skip_fields=skip_fields
    )
    upstream_model = str(candidate.get("upstream") or "").strip()
    if upstream_model:
        req_body["model"] = upstream_model
    req_headers = build_direct_llm_headers(
        protocol=str(candidate.get("protocol") or "openai"),
        auth_mode=str(candidate.get("auth_mode") or "bearer"),
        node_headers=candidate.get("headers") if isinstance(candidate.get("headers"), dict) else None,
        default_api_key=str(candidate.get("default_api_key") or ""),
        endpoint_api_key=str(candidate.get("api_key") or ""),
        env_extra_headers=env_extra_headers,
        include_content_type=True,
    )
    return str(candidate["target_url"]), req_headers, req_body, injected_effort


async def _read_stream_error_body(sresp: Any) -> tuple[bytes, str]:
    raw = b""
    try:
        if hasattr(sresp, "aread"):
            raw = await sresp.aread()
        else:
            parts: list[bytes] = []
            async for ch in sresp.aiter_bytes():
                parts.append(ch)
            raw = b"".join(parts)
    except Exception:
        pass
    hdrs = getattr(sresp, "headers", None) or {}
    ctype = hdrs.get("content-type", "application/json") if hasattr(hdrs, "get") else "application/json"
    return raw, str(ctype or "application/json")


async def _maybe_recover_thinking_empty_response(
    cli: httpx.AsyncClient,
    *,
    resp: httpx.Response,
    cur_body: dict[str, Any],
    target_url: str,
    headers: dict[str, str],
    timeout: float,
    node_obj: dict[str, Any] | None,
    tier_def: dict[str, Any] | None,
    node_label: str,
    secrets_list: list[str] | None = None,
) -> tuple[httpx.Response, dict[str, Any], bool]:
    """非流式思考耗尽空正文单次透明自愈重试（直连路由与 LiteLLM 路由共用单一实现）。"""
    if resp.status_code != 200 or cur_body.get("stream"):
        return resp, cur_body, False
    raw_resp_b = getattr(resp, "content", b"") or b""
    empty_diag = detect_thinking_exhausted_empty_response(raw_resp_b)
    if empty_diag is None:
        return resp, cur_body, False
    rec_body = build_thinking_recovery_retry_request(
        cur_body, node_obj=node_obj, tier_def=tier_def, diag=empty_diag
    )
    if rec_body is None:
        return resp, cur_body, False
    try:
        rec_bytes = json.dumps(rec_body, ensure_ascii=False).encode("utf-8")
        rec_resp = await cli.post(target_url, content=rec_bytes, headers=headers, timeout=timeout)
        if rec_resp.status_code == 200:
            rec_raw = getattr(rec_resp, "content", b"") or b""
            rec_still_empty = detect_thinking_exhausted_empty_response(rec_raw)
            cur_mt = cur_body.get("max_completion_tokens") or cur_body.get("max_tokens")
            rec_mt = rec_body.get("max_completion_tokens") or rec_body.get("max_tokens")
            print(
                f"[open-gateway] non-stream thinking empty-content recovery: node={node_label} "
                f"finish_reason={empty_diag['finish_reason']} reasoning_tokens={empty_diag['reasoning_tokens']} "
                f"max_tokens={cur_mt}->{rec_mt} recovered={rec_still_empty is None}",
                file=sys.stderr,
            )
            return rec_resp, rec_body, True
        print(
            f"[open-gateway] non-stream thinking recovery non-200: node={node_label} status={rec_resp.status_code}",
            file=sys.stderr,
        )
    except httpx.HTTPError as rec_exc:
        redacted = _redact_exact_error(str(rec_exc), secrets_list or [])
        print(
            f"[open-gateway] non-stream thinking recovery retry failed: node={node_label} err={redacted}",
            file=sys.stderr,
        )
    return resp, cur_body, False


async def dispatch_exact_tier_sync(
    *,
    tier_id: str,
    base_req: dict[str, Any],
    tier_def: dict[str, Any] | None,
    bound_nodes: list[dict[str, Any]],
    resilience_cfg: dict[str, int] | None = None,
    has_fallback_tier: bool = False,
    affinity_key: str = "",
    skip_cache_write: bool = False,
    client: httpx.AsyncClient | None = None,
    router: ExactLlmEndpointRouter | None = None,
) -> dict[str, Any]:
    """向包含非标精确或多实例端点的逻辑档位执行同步直连分发（会话前缀粘滞 / 平滑加权轮询 + 单端点重试/故障转移 + 400 扩展参数无损降级）。"""
    candidates = expand_exact_llm_candidates(bound_nodes)
    if not candidates:
        return {
            "ok": False,
            "failed_retryable": True,
            "response": None,
            "error": f"逻辑档位 {tier_id} 未配置可用模型端点",
            "candidate": None,
        }
    eff_router = router or _EXACT_LLM_ROUTER
    strategy = str((tier_def or {}).get("routing_strategy") or "simple-shuffle")
    eff_affinity = affinity_key or compute_llm_session_affinity_key(base_req, strategy=strategy)
    ordered = eff_router.order_candidates(tier_id, candidates, strategy=strategy, affinity_key=eff_affinity)

    res_cfg = resilience_cfg or {}
    timeout_sec = float(res_cfg.get("timeout_sec") or 180)
    gw_timeout = httpx.Timeout(timeout_sec, connect=min(10.0, timeout_sec))
    num_retries = max(0, int(res_cfg.get("num_retries", 2)))
    allowed_fails = max(1, int(res_cfg.get("allowed_fails", 2)))
    cooldown_sec = float(res_cfg.get("cooldown_sec", 15))
    env_extra = parse_env_extra_headers()
    secrets_list = collect_exact_node_secrets(bound_nodes)
    cli = client or get_shared_async_client()

    last_resp: Any = None
    last_err = ""
    last_cand: dict[str, Any] | None = None
    transient_candidates: list[dict[str, Any]] = []

    async def _try_one(cand: dict[str, Any]) -> tuple[str, Any, str, dict[str, Any]]:
        target_url, req_headers, cur_body, cur_inj = build_exact_candidate_request(
            base_req, tier_def, cand, tier_id=tier_id, env_extra_headers=env_extra
        )
        node_obj = cand.get("node") if isinstance(cand.get("node"), dict) else None
        is_qwen = is_qwen_model_node(node_obj)
        t_proto = normalize_thinking_protocol((node_obj or {}).get("thinking_protocol"))
        eff_effort = _resolve_effective_effort_for_cascade(base_req, tier_def, node_obj, tier_id=tier_id)
        cache_key = _build_node_cache_key(
            str(cand.get("key") or cand.get("node_id") or ""), tier_id=tier_id, effort=eff_effort
        )
        tried_fields: set[str] = set(get_node_rejected_fields(cache_key)) | set(cur_inj)
        dropped_accum: set[str] = set()
        t_call = time.monotonic()
        eff_router.acquire(cand["key"])
        released = False

        def _release_once(latency_ms: float | None = None) -> None:
            nonlocal released
            if not released:
                released = True
                eff_router.release(cand["key"], latency_ms=latency_ms)

        try:
            try:
                send_bytes = json.dumps(cur_body, ensure_ascii=False).encode("utf-8")
                resp = await cli.post(target_url, content=send_bytes, headers=req_headers, timeout=gw_timeout)
                cascade_steps = 0
                while resp.status_code in (400, 422) and cur_inj and cascade_steps < 4:
                    err_txt = (getattr(resp, "content", b"") or b"").decode("utf-8", errors="ignore")
                    step_out = advance_fallback_cascade_step(
                        cascade_steps=cascade_steps,
                        cur_body=cur_body,
                        cur_inj=cur_inj,
                        err_txt=err_txt,
                        tried_fields=tried_fields,
                        dropped_accum=dropped_accum,
                        is_qwen_family=is_qwen,
                        thinking_protocol=t_proto,
                        effort=eff_effort,
                        cache_key=cache_key,
                        write_cache=not skip_cache_write,
                    )
                    if step_out is None:
                        break
                    cur_body, cur_inj, _ = step_out
                    cascade_steps += 1
                    retry_bytes = json.dumps(cur_body, ensure_ascii=False).encode("utf-8")
                    resp = await cli.post(target_url, content=retry_bytes, headers=req_headers, timeout=gw_timeout)
                finalize_cascade_cache(
                    status_code=resp.status_code,
                    dropped_accum=dropped_accum,
                    cache_key=cache_key,
                    write_cache=not skip_cache_write,
                )
            except httpx.HTTPError as exc:
                _release_once()
                eff_router.record_failure(cand["key"], allowed_fails=allowed_fails, cooldown_sec=cooldown_sec)
                return "transient_err", None, _redact_exact_error(str(exc), secrets_list), {}

            sent_params = extract_sent_thinking_params(cur_body)
            elapsed_ms = (time.monotonic() - t_call) * 1000.0
            raw_resp_b = getattr(resp, "content", b"") or b""
            if detect_gateway_wrapped_auth_error(resp.status_code, raw_resp_b):
                _release_once()
                return "done", resp, "", sent_params
            resp, eff_body, recovered_hit = await _maybe_recover_thinking_empty_response(
                cli,
                resp=resp,
                cur_body=cur_body,
                target_url=target_url,
                headers=req_headers,
                timeout=gw_timeout,
                node_obj=node_obj,
                tier_def=tier_def,
                node_label=str(cand.get("node_id") or cand.get("key") or "direct"),
                secrets_list=secrets_list,
            )
            if recovered_hit:
                sent_params = extract_sent_thinking_params(eff_body)
                elapsed_ms = (time.monotonic() - t_call) * 1000.0
            if _is_retryable_exact_llm_status(resp.status_code):
                _release_once()
                eff_router.record_failure(cand["key"], allowed_fails=allowed_fails, cooldown_sec=cooldown_sec)
                return ("retryable_404" if resp.status_code == 404 else "transient_status"), resp, "", sent_params

            _release_once(latency_ms=elapsed_ms if resp.status_code < 400 else None)
            if resp.status_code < 400:
                eff_router.record_success(cand["key"])
            return "done", resp, "", sent_params
        finally:
            _release_once()

    for cand in ordered:
        last_cand = cand
        outcome, resp, err_msg, sent_params = await _try_one(cand)
        if outcome == "done":
            return {
                "ok": True,
                "failed_retryable": False,
                "response": resp,
                "error": "",
                "candidate": cand,
                "sent_thinking_params": sent_params,
            }
        if resp is not None:
            last_resp = resp
        if err_msg:
            last_err = err_msg
        if outcome in ("transient_err", "transient_status"):
            transient_candidates.append(cand)

    extra_budget = max(0, (1 + num_retries) - len(ordered))
    if extra_budget > 0 and transient_candidates and (len(ordered) == 1 or not has_fallback_tier):
        for retry_idx in range(extra_budget):
            cand = transient_candidates[retry_idx % len(transient_candidates)]
            last_cand = cand
            outcome, resp, err_msg, sent_params = await _try_one(cand)
            if outcome == "done":
                return {
                    "ok": True,
                    "failed_retryable": False,
                    "response": resp,
                    "error": "",
                    "candidate": cand,
                    "sent_thinking_params": sent_params,
                }
            if resp is not None:
                last_resp = resp
            if err_msg:
                last_err = err_msg
            if outcome == "retryable_404":
                break

    return {
        "ok": False,
        "failed_retryable": True,
        "response": last_resp,
        "error": last_err,
        "candidate": last_cand,
    }


async def dispatch_exact_tier_stream(
    *,
    tier_id: str,
    base_req: dict[str, Any],
    tier_def: dict[str, Any] | None,
    bound_nodes: list[dict[str, Any]],
    resilience_cfg: dict[str, int] | None = None,
    has_fallback_tier: bool = False,
    affinity_key: str = "",
    client: httpx.AsyncClient | None = None,
    router: ExactLlmEndpointRouter | None = None,
) -> dict[str, Any]:
    """向包含非标精确或多实例端点的逻辑档位执行真流式直连分发（会话前缀粘滞 + 首包前无损故障转移至下一实例或备档）。"""
    candidates = expand_exact_llm_candidates(bound_nodes)
    if not candidates:
        return {
            "ok": False,
            "failed_retryable": True,
            "cm": None,
            "aiter": None,
            "first_chunk": None,
            "status_code": 0,
            "body": b"",
            "media_type": "application/json",
            "error": f"逻辑档位 {tier_id} 未配置可用模型端点",
            "candidate": None,
        }
    eff_router = router or _EXACT_LLM_ROUTER
    strategy = str((tier_def or {}).get("routing_strategy") or "simple-shuffle")
    eff_affinity = affinity_key or compute_llm_session_affinity_key(base_req, strategy=strategy)
    ordered = eff_router.order_candidates(tier_id, candidates, strategy=strategy, affinity_key=eff_affinity)

    res_cfg = resilience_cfg or {}
    timeout_sec = float(res_cfg.get("timeout_sec") or 180)
    gw_timeout = httpx.Timeout(timeout_sec, connect=min(10.0, timeout_sec))
    num_retries = max(0, int(res_cfg.get("num_retries", 2)))
    allowed_fails = max(1, int(res_cfg.get("allowed_fails", 2)))
    cooldown_sec = float(res_cfg.get("cooldown_sec", 15))
    env_extra = parse_env_extra_headers()
    secrets_list = collect_exact_node_secrets(bound_nodes)
    cli = client or get_shared_async_client()

    last_status = 0
    last_body = b""
    last_media = "application/json"
    last_err = ""
    last_cand: dict[str, Any] | None = None
    transient_candidates: list[dict[str, Any]] = []

    async def _open_one(cand: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        target_url, req_headers, cur_body, cur_inj = build_exact_candidate_request(
            base_req, tier_def, cand, tier_id=tier_id, env_extra_headers=env_extra
        )
        node_obj = cand.get("node") if isinstance(cand.get("node"), dict) else None
        is_qwen = is_qwen_model_node(node_obj)
        t_proto = normalize_thinking_protocol((node_obj or {}).get("thinking_protocol"))
        eff_effort = _resolve_effective_effort_for_cascade(base_req, tier_def, node_obj, tier_id=tier_id)
        cache_key = _build_node_cache_key(
            str(cand.get("key") or cand.get("node_id") or ""), tier_id=tier_id, effort=eff_effort
        )
        tried_fields: set[str] = set(get_node_rejected_fields(cache_key)) | set(cur_inj)
        dropped_accum: set[str] = set()
        send_bytes = json.dumps(cur_body, ensure_ascii=False).encode("utf-8")

        async def _enter_stream(payload_bytes: bytes):
            cm = cli.stream("POST", target_url, content=payload_bytes, headers=req_headers, timeout=gw_timeout)
            try:
                sresp = await cm.__aenter__()
            except httpx.HTTPError as exc:
                return None, None, _redact_exact_error(str(exc), secrets_list)
            return cm, sresp, ""

        t_call = time.monotonic()
        eff_router.acquire(cand["key"])
        handed_off = False
        released_stream = False

        def _release_stream_once(latency_ms: float | None = None) -> None:
            nonlocal released_stream
            if not released_stream:
                released_stream = True
                eff_router.release(cand["key"], latency_ms=latency_ms)

        active_cm = None
        try:
            cm, sresp, err_s = await _enter_stream(send_bytes)
            if err_s or cm is None or sresp is None:
                eff_router.record_failure(cand["key"], allowed_fails=allowed_fails, cooldown_sec=cooldown_sec)
                return "transient_err", {"error": err_s}

            active_cm = cm
            cascade_steps = 0
            cached_err_body: bytes | None = None
            cached_err_media: str = "application/json"
            while sresp.status_code in (400, 422) and cur_inj and cascade_steps < 4:
                raw_err_b, raw_err_m = await _read_stream_error_body(sresp)
                err_txt = raw_err_b.decode("utf-8", errors="ignore")
                step_out = advance_fallback_cascade_step(
                    cascade_steps=cascade_steps,
                    cur_body=cur_body,
                    cur_inj=cur_inj,
                    err_txt=err_txt,
                    tried_fields=tried_fields,
                    dropped_accum=dropped_accum,
                    is_qwen_family=is_qwen,
                    thinking_protocol=t_proto,
                    effort=eff_effort,
                    cache_key=cache_key,
                    write_cache=True,
                )
                if step_out is None:
                    cached_err_body = raw_err_b
                    cached_err_media = raw_err_m
                    break
                cur_body, cur_inj, _ = step_out
                cm_to_close = active_cm
                active_cm = None
                try:
                    await cm_to_close.__aexit__(None, None, None)
                except Exception:
                    pass
                cascade_steps += 1
                retry_bytes = json.dumps(cur_body, ensure_ascii=False).encode("utf-8")
                cm, sresp, err_s = await _enter_stream(retry_bytes)
                if err_s or cm is None or sresp is None:
                    eff_router.record_failure(cand["key"], allowed_fails=allowed_fails, cooldown_sec=cooldown_sec)
                    return "transient_err", {"error": err_s}
                active_cm = cm
            finalize_cascade_cache(
                status_code=sresp.status_code,
                dropped_accum=dropped_accum,
                cache_key=cache_key,
                write_cache=True,
            )

            if sresp.status_code >= 400:
                status_code = sresp.status_code
                if cached_err_body is not None:
                    err_body, err_media = cached_err_body, cached_err_media
                else:
                    err_body, err_media = await _read_stream_error_body(sresp)
                cm_to_close = active_cm
                active_cm = None
                try:
                    await cm_to_close.__aexit__(None, None, None)
                except Exception:
                    pass
                if detect_gateway_wrapped_auth_error(status_code, err_body):
                    return "done_error", {
                        "ok": True,
                        "failed_retryable": False,
                        "cm": None,
                        "aiter": None,
                        "first_chunk": None,
                        "status_code": status_code,
                        "body": err_body,
                        "media_type": err_media,
                        "error": "",
                        "candidate": cand,
                    }
                if _is_retryable_exact_llm_status(status_code):
                    eff_router.record_failure(cand["key"], allowed_fails=allowed_fails, cooldown_sec=cooldown_sec)
                    kind = "retryable_404" if status_code == 404 else "transient_status"
                    return kind, {"status_code": status_code, "body": err_body, "media_type": err_media}
                return "done_error", {
                    "ok": True,
                    "failed_retryable": False,
                    "cm": None,
                    "aiter": None,
                    "first_chunk": None,
                    "status_code": status_code,
                    "body": err_body,
                    "media_type": err_media,
                    "error": "",
                    "candidate": cand,
                }

            aiter = sresp.aiter_bytes()
            first_chunk: bytes | None = None
            try:
                first_chunk = await aiter.__anext__()
            except StopAsyncIteration:
                first_chunk = None
            except httpx.HTTPError as exc:
                cm_to_close = active_cm
                active_cm = None
                try:
                    await cm_to_close.__aexit__(None, None, None)
                except Exception:
                    pass
                eff_router.record_failure(cand["key"], allowed_fails=allowed_fails, cooldown_sec=cooldown_sec)
                return "transient_err", {"error": _redact_exact_error(str(exc), secrets_list)}

            eff_router.record_success(cand["key"])
            handed_cm = active_cm
            active_cm = None
            handed_off = True
            return "done_stream", {
                "ok": True,
                "failed_retryable": False,
                "cm": handed_cm,
                "aiter": aiter,
                "first_chunk": first_chunk,
                "status_code": sresp.status_code,
                "body": b"",
                "media_type": "text/event-stream",
                "error": "",
                "candidate": cand,
                "router_release": _release_stream_once,
                "stream_started_at": t_call,
                "recovery_ctx": {
                    "target_url": target_url,
                    "headers": req_headers,
                    "cur_body": cur_body,
                    "node_obj": node_obj,
                    "tier_def": tier_def,
                    "timeout": gw_timeout,
                    "secrets_list": secrets_list,
                    "node_label": str(cand.get("node_id") or cand.get("key") or "direct"),
                },
            }
        except BaseException:
            if active_cm is not None:
                try:
                    await active_cm.__aexit__(*sys.exc_info())
                except Exception:
                    pass
            raise
        finally:
            if not handed_off:
                _release_stream_once()

    for cand in ordered:
        last_cand = cand
        outcome, info = await _open_one(cand)
        if outcome in ("done_stream", "done_error"):
            return info
        if info.get("status_code"):
            last_status = int(info["status_code"])
            last_body = info.get("body", b"")
            last_media = str(info.get("media_type") or "application/json")
        if info.get("error"):
            last_err = str(info["error"])
        if outcome in ("transient_err", "transient_status"):
            transient_candidates.append(cand)

    extra_budget = max(0, (1 + num_retries) - len(ordered))
    if extra_budget > 0 and transient_candidates and (len(ordered) == 1 or not has_fallback_tier):
        for retry_idx in range(extra_budget):
            cand = transient_candidates[retry_idx % len(transient_candidates)]
            last_cand = cand
            outcome, info = await _open_one(cand)
            if outcome in ("done_stream", "done_error"):
                return info
            if info.get("status_code"):
                last_status = int(info["status_code"])
                last_body = info.get("body", b"")
                last_media = str(info.get("media_type") or "application/json")
            if info.get("error"):
                last_err = str(info["error"])
            if outcome == "retryable_404":
                break

    return {
        "ok": False,
        "failed_retryable": True,
        "cm": None,
        "aiter": None,
        "first_chunk": None,
        "status_code": last_status,
        "body": last_body,
        "media_type": last_media,
        "error": last_err,
        "candidate": last_cand,
    }


DOC_MCP_TOOLS: list[dict] = [
    {
        "name": "doc_convert",
        "description": "使用平台无状态公共文档服务将国标版式 .ofd、旧版 .doc/.xls/.ppt 或 Office/PDF 转换为 pdf（含可检索透明文本层）/docx/xlsx/pptx 或逐页高清含印章 PNG（png_pages）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "源文件名（含后缀，如 notice.ofd 或 report.doc）"},
                "content_base64": {"type": "string", "description": "源文件字节的 Base64 编码"},
                "target_format": {
                    "type": "string",
                    "enum": ["pdf", "docx", "xlsx", "pptx", "png_pages"],
                    "description": "目标格式（.ofd 原生支持转 pdf 或 png_pages）",
                },
                "dpi": {"type": "integer", "description": "png_pages 渲染分辨率（72~300，默认 150，.ofd 默认 200）"},
                "pages": {"type": "string", "description": "可选页码范围，如 '1-3'"},
            },
            "required": ["filename", "content_base64", "target_format"],
        },
    },
    {
        "name": "doc_extract",
        "description": "原生提取 .ofd、.doc/.docx/.xls/.xlsx/.ppt/.pptx/.pdf/.csv/.html 文档的结构化 Markdown 正文、表格 JSON、页数与章节分块",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "源文件名（含后缀，原生支持 .ofd 国标公文）"},
                "content_base64": {"type": "string", "description": "源文件字节的 Base64 编码"},
                "include_chunks": {"type": "boolean", "description": "是否同时返回分块数组"},
            },
            "required": ["filename", "content_base64"],
        },
    },
    {
        "name": "doc_archive_list",
        "description": "列出 .rar（含 RAR4/RAR5）、.7z 或 .zip 归档包内的文件成员清单",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "归档包文件名（如 archive.rar）"},
                "content_base64": {"type": "string", "description": "归档包 Base64 内容"},
            },
            "required": ["filename", "content_base64"],
        },
    },
    {
        "name": "doc_archive_extract",
        "description": "从 .rar / .7z / .zip 归档包中安全提取单个成员文件（返回 Base64）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "归档包文件名"},
                "content_base64": {"type": "string", "description": "归档包 Base64 内容"},
                "member": {"type": "string", "description": "待提取成员相对路径"},
            },
            "required": ["filename", "content_base64", "member"],
        },
    },
    {
        "name": "doc_pdf_watermark",
        "description": "为 PDF / OFD / Office 文档批量加盖斜向半透明防泄密文字水印，输出标准 PDF（Base64）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string", "description": "源文件名"},
                "content_base64": {"type": "string", "description": "源文件 Base64"},
                "watermark_text": {"type": "string", "description": "水印文本（如 内部材料·严禁外传）"},
                "opacity": {"type": "number", "description": "透明度 0.05~0.85（默认 0.22）"},
                "angle": {"type": "number", "description": "倾斜角度（默认 32）"},
            },
            "required": ["filename", "content_base64", "watermark_text"],
        },
    },
    {
        "name": "doc_pdf_manipulate",
        "description": "对 PDF / OFD / Word 执行多文档混排合并（merge）、按页提取拆分（split）、删除指定页（delete_pages）或旋转（rotate）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "operation": {"type": "string", "enum": ["merge", "split", "delete_pages", "rotate"]},
                "filename": {"type": "string"},
                "content_base64": {"type": "string"},
                "pages": {"type": "string", "description": "页码范围，如 1-3,5"},
                "angle": {"type": "integer", "enum": [90, 180, 270]},
                "files": {"type": "array", "items": {"type": "object"}},
            },
            "required": ["operation"],
        },
    },
    {
        "name": "doc_word_clean",
        "description": "按单位公文标准版式规范清洗 Word 公文版式与字号行距（gbt9704_clean），或将多份 Word/Markdown 合册并生成目录（merge_docx）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "operation": {"type": "string", "enum": ["gbt9704_clean", "merge_docx"]},
                "filename": {"type": "string"},
                "content_base64": {"type": "string"},
                "title": {"type": "string", "description": "多材料合册总标题"},
                "files": {"type": "array", "items": {"type": "object"}},
            },
            "required": ["operation"],
        },
    },
]

IDP_MCP_TOOLS: list[dict] = [
    {
        "name": "idp_list_orgs",
        "description": "查询平台同步的组织机构名录（支持关键词过滤）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "可选组织名称过滤词"},
            },
        },
    },
    {
        "name": "idp_search_users",
        "description": "按姓名、账号或所属单位部门查询实名成员名录",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "姓名、账号或部门关键词"},
                "limit": {"type": "integer", "description": "返回条数上限（默认 50，最大 200）"},
            },
        },
    },
]

LLM_MCP_TOOLS: list[dict] = [
    {
        "name": "llm_list_models",
        "description": "查询平台逻辑模型路由池（默认 dsh-fast 极速模式 / dsh-default 思考模式及自定义逻辑档位）当前生效节点与接入端点",
        "inputSchema": {"type": "object", "properties": {}},
    },
]

KB_MCP_TOOLS: list[dict] = [
    {
        "name": "kb_list_spaces",
        "description": "查询当前调用方有权访问的公司公共知识空间与专属 Token 知识空间清单",
        "inputSchema": {
            "type": "object",
            "properties": {
                "refresh": {"type": "boolean", "description": "是否强制刷新在线空间缓存"},
            },
        },
    },
    {
        "name": "kb_search",
        "description": "跨公司公共知识空间与专属 Token 知识空间执行按令牌自动分组并发检索与 ReRank 精排",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "检索问题或条文关键词"},
                "space_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "可选限定检索的知识空间 ID 列表",
                },
                "top_k": {"type": "integer", "description": "返回最大条数（默认 10）"},
            },
            "required": ["query"],
        },
    },
]

DECISION_MCP_TOOLS: list[dict] = [
    {
        "name": "decision_evaluate",
        "description": "调用平台 System-One 快速决策服务（Jev 同构契约），毫秒级对输入 state 执行二元概率(noul)、分类选择(choice)或连续打分(score)判定",
        "inputSchema": {
            "type": "object",
            "properties": {
                "state": {"description": "待评估的上下文状态（文本或结构化 JSON）"},
                "questions": {
                    "type": "object",
                    "description": "问题字典：{key: {type: 'noul'|'choice'|'score', instructions: '...', choices: [...], score: [...]}}",
                },
            },
            "required": ["state", "questions"],
        },
    },
]

AGENT_MCP_TOOLS: list[dict] = [
    {
        "name": "agent_chat",
        "description": "向个人隔离 DSH 智能体实例发起或按 session_id 续接多轮对话（支持指定数字员工 preset_id 与工作空间文件引用）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "username": {"type": "string", "description": "目标员工账号（个人会话可省略，默认当前登录人）"},
                "message": {"type": "string", "description": "发送给智能体的对话消息或指令"},
                "preset_id": {"type": "string", "description": "可选数字员工标识（默认 standard 办公助手）"},
                "session_id": {"type": "string", "description": "可选历史会话 ID（传入则在同一会话多轮续聊）"},
                "files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "可选工作空间相对路径列表（如 ['个人上传与笔记/台账.xlsx']）",
                },
                "timeout_sec": {"type": "integer", "description": "同步等待超时秒数（15~600，默认 180）"},
            },
            "required": ["message"],
        },
    },
    {
        "name": "agent_list_sessions",
        "description": "查询用户个人 DSH 实例的历史对话会话列表（含 session_id、数字员工与最近活跃时间）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "username": {"type": "string", "description": "目标员工账号（个人会话默认当前登录人）"},
                "preset_id": {"type": "string", "description": "可选按数字员工标识过滤"},
                "limit": {"type": "integer", "description": "返回条数上限（默认 30，最大 100）"},
            },
        },
    },
    {
        "name": "agent_get_session_messages",
        "description": "查询指定 DSH 会话（session_id）的结构化多轮消息记录与工作空间产出文件列表",
        "inputSchema": {
            "type": "object",
            "properties": {
                "username": {"type": "string", "description": "目标员工账号（个人会话默认当前登录人）"},
                "session_id": {"type": "string", "description": "DSH 会话标识"},
            },
            "required": ["session_id"],
        },
    },
]

AUTOMATION_MCP_TOOLS: list[dict] = [
    {
        "name": "automation_trigger",
        "description": "按员工账号冷态唤醒个人工作台容器并投递自动化任务，或传 session_id 恢复已有自动化会话",
        "inputSchema": {
            "type": "object",
            "properties": {
                "username": {"type": "string", "description": "目标员工账号"},
                "prompt": {"type": "string", "description": "任务指令"},
                "preset_id": {"type": "string", "description": "可选数字员工标识"},
                "session_id": {"type": "string", "description": "可选恢复续跑会话 ID"},
                "wait": {"type": "boolean", "description": "是否同步等待执行结果"},
                "timeout_sec": {"type": "integer", "description": "超时秒数（15~600）"},
            },
            "required": ["username"],
        },
    },
]

VISION_MCP_TOOLS: list[dict] = [
    {
        "name": "vision_ocr",
        "description": "调用平台视觉 OCR 公共服务识别图片或扫描件文字（标准 multipart/form-data 上传）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string"},
                "content_base64": {"type": "string"},
            },
            "required": ["filename", "content_base64"],
        },
    },
]

SPEECH_MCP_TOOLS: list[dict] = [
    {
        "name": "speech_asr",
        "description": "调用平台语音识别（ASR）公共服务将音频转写为文本或说话人分离稿（支持 diarize=true 与 response_format=diarized_json）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filename": {"type": "string"},
                "content_base64": {"type": "string"},
                "language": {"type": "string"},
                "diarize": {"type": "boolean"},
                "response_format": {"type": "string"},
            },
            "required": ["filename", "content_base64"],
        },
    },
    {
        "name": "speech_tts",
        "description": "调用平台语音合成（TTS）公共服务将文本合成为音频（兼容 OpenedAI-Speech）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input": {"type": "string", "description": "待合成文本"},
                "voice": {"type": "string", "description": "音色标识"},
            },
            "required": ["input"],
        },
    },
]

IMAGE_MCP_TOOLS: list[dict] = [
    {
        "name": "image_gen",
        "description": "调用平台文生图与图生图公共服务（兼容 OpenAI Images 与 qwen-image Chat 协议；传 input_image_base64/input_image_url 时自动执行图生图）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "画面生成或编辑描述词"},
                "size": {"type": "string", "description": "图像尺寸，如 512x512 或 1024x1024"},
                "width": {"type": "integer", "description": "可选宽度（像素）"},
                "height": {"type": "integer", "description": "可选高度（像素）"},
                "num_inference_steps": {"type": "integer", "description": "可选推理步数（如 28）"},
                "guidance_scale": {"type": "number", "description": "可选引导系数（如 4.0）"},
                "input_image_base64": {"type": "string", "description": "可选原图 Base64（传入即执行图生图）"},
                "input_image_url": {"type": "string", "description": "可选原图 URL（传入即执行图生图）"},
            },
            "required": ["prompt"],
        },
    },
]


def _parse_env_urls(var_name: str, default_val: str = "") -> list[str]:
    raw = os.environ.get(var_name)
    val = default_val if raw is None else raw
    return [u.strip().rstrip("/") for u in val.split(",") if u.strip()]


def _normalize_instances_from_record(rec: dict, urls: list[str]) -> list[dict]:
    raw_inst = rec.get("instances") if isinstance(rec.get("instances"), list) else []
    by_url = {
        str(x.get("url") or "").strip().rstrip("/"): x
        for x in raw_inst
        if isinstance(x, dict) and str(x.get("url") or "").strip()
    }
    out: list[dict] = []
    for u in urls:
        clean_u = str(u or "").strip().rstrip("/")
        if not clean_u:
            continue
        matched = by_url.get(clean_u) or {}
        try:
            w = max(1, min(100, int(matched.get("weight") or 1)))
        except (TypeError, ValueError):
            w = 1
        item: dict[str, Any] = {"url": clean_u, "weight": w}
        k = str(matched.get("api_key") or "").strip()
        if k:
            item["api_key"] = k
        out.append(item)
    return out


def _parse_service_instances_payload(
    raw_instances: list,
    *,
    prev_instances: list[dict] | None = None,
) -> tuple[list[dict], list[str]]:
    prev_list = [p for p in (prev_instances or []) if isinstance(p, dict)]
    prev_by_url = {
        str(p.get("url") or "").rstrip("/"): str(p.get("api_key") or "").strip()
        for p in prev_list
        if str(p.get("api_key") or "").strip()
    }
    clean_inst: list[dict] = []
    clean_urls: list[str] = []
    for idx, item in enumerate(raw_instances[:16]):
        if isinstance(item, dict):
            raw_u = str(item.get("url") or "").strip()
            try:
                w = max(1, min(100, int(item.get("weight") or 1)))
            except (TypeError, ValueError):
                w = 1
            rk = str(item.get("api_key") or "").strip()
        else:
            raw_u = str(item or "").strip()
            w = 1
            rk = ""
        if not raw_u:
            continue
        vu = validate_upstream_service_url(raw_u)
        eff_k = prev_by_url.get(vu, "") if rk == "******" else rk
        if rk == "******" and not eff_k and idx < len(prev_list):
            eff_k = str(prev_list[idx].get("api_key") or "").strip()
        rec: dict[str, Any] = {"url": vu, "weight": w}
        if eff_k:
            rec["api_key"] = eff_k
        clean_inst.append(rec)
        clean_urls.append(vu)
    return clean_inst, clean_urls


def _mask_service_instances(raw_instances: Any) -> list[dict]:
    out: list[dict] = []
    for inst in raw_instances if isinstance(raw_instances, list) else []:
        if not isinstance(inst, dict):
            continue
        u = str(inst.get("url") or "").strip()
        if not u:
            continue
        out.append(
            {
                "url": u,
                "weight": int(inst.get("weight") or 1),
                "has_api_key": bool(inst.get("api_key") or inst.get("has_api_key")),
            }
        )
    return out


class OpenCapabilityRegistry:
    """统一开放公共能力目录、有序服务分类与动态后端节点池注册中心。"""

    CONFIG_KEY = "open_capability_services"

    BUILTIN_SPECS: tuple[dict, ...] = (
        {
            "id": "agent",
            "title": "DSH 平台智能体多轮对话与会话服务",
            "category_id": "agent",
            "category": "智能体对话与会话",
            "description": "直调个人隔离 DSH 原生会话引擎发起或按 session_id 续接多轮数字员工对话（支持无损同步、15s 心跳 SSE 流式及 async 异步作业轮询）。",
            "mode": "native",
            "rest_examples": [
                "/api/open/v1/agent/chat",
                "/api/open/v1/agent/jobs/{job_id}",
                "/api/open/v1/agent/sessions",
                "/api/open/v1/agent/sessions/{session_id}/messages",
            ],
            "mcp_tools": AGENT_MCP_TOOLS,
        },
        {
            "id": "llm",
            "title": "极速/思考两档逻辑模型路由网关",
            "category_id": "llm",
            "category": "模型路由与快速决策",
            "description": "默认提供 dsh-fast（极速模式：默认关闭思考并开启并发工具加速）与 dsh-default（思考模式），原生支持多模态图文输入、快速决策 200ms 自动升档与多节点负载均衡。",
            "mode": "native",
            "rest_examples": ["/api/open/v1/llm/v1/chat/completions", "/api/open/v1/llm/v1/models"],
            "mcp_tools": LLM_MCP_TOOLS,
        },
        {
            "id": "decision",
            "title": "System-One 快速结构化决策服务",
            "category_id": "llm",
            "category": "模型路由与快速决策",
            "description": "兼容 Jev / Strands Decider / Von 的 System-One 快速决策契约（noul / choice / score），同时支持 system_one 原生转发与 openai_structured JSON Schema 适配。",
            "mode": "upstream_pool",
            "env_var": "DSH_DECISION_SERVICE_URLS",
            "default_urls": "",
            "health_path": "/healthz",
            "default_adapter": "system_one",
            "rest_examples": ["/api/open/v1/decision/evaluate"],
            "mcp_tools": DECISION_MCP_TOOLS,
        },
        {
            "id": "doc",
            "title": "公共离线文档与 OFD 版式处理服务",
            "category_id": "doc",
            "category": "公共文档与个人资料库",
            "description": "集中提供国标 .ofd 含章渲染与可检索透明文本层 PDF 合成、LibreOffice 旧版 .doc/.xls/.ppt 转换、结构化抽取及 .rar/.7z/.zip 安全流式解压。",
            "mode": "upstream_pool",
            "env_var": "DSH_DOC_SERVICE_URLS",
            "default_urls": "http://doc-service:8090",
            "health_path": "/healthz",
            "rest_examples": ["/api/open/v1/doc/convert", "/api/open/v1/doc/extract", "/api/open/v1/doc/archive/list"],
            "mcp_tools": DOC_MCP_TOOLS,
        },
        {
            "id": "library",
            "title": "个人多级资料库同源流式网关",
            "category_id": "doc",
            "category": "公共文档与个人资料库",
            "description": "在严格人员边界与隐藏目录护栏下，提供个人资料库目录列举、全文检索、流式上传与下载接口。",
            "mode": "native",
            "rest_examples": [
                "/api/open/v1/library/list",
                "/api/open/v1/library/search",
                "/api/open/v1/library/upload",
                "/api/open/v1/library/download",
            ],
            "mcp_tools": [],
        },
        {
            "id": "collab",
            "title": "平台级多人实时协同文档服务",
            "category_id": "doc",
            "category": "公共文档与个人资料库",
            "description": "面向资料库与独立业务场景的开源 Univer 多人实时协同文档引擎（.docx/.xlsx 实名光标、动态 ACL/锁房、实时导出与快照回滚）。",
            "mode": "native",
            "rest_examples": [
                "/api/open/v1/collab/docs",
                "/api/open/v1/collab/docs/{collab_id}",
                "/api/open/v1/collab/docs/{collab_id}/acl",
                "/api/open/v1/collab/docs/{collab_id}/export",
                "/api/open/v1/collab/docs/{collab_id}/snapshots",
                "/api/open/v1/collab/docs/{collab_id}/rollback",
                "/api/open/v1/collab/docs/{collab_id}/save-to-library",
            ],
            "mcp_tools": [],
        },
        {
            "id": "kb",
            "title": "公司与专属多令牌知识服务底座网关",
            "category_id": "doc",
            "category": "公共文档与个人资料库",
            "description": "基于平台公共多 Token 池与员工专属多 Token 池（支持外部应用透传 X-KB-Token），统一提供知识空间发现与分组并发 ReRank 检索接口。",
            "mode": "native",
            "rest_examples": [
                "/api/open/v1/kb/spaces",
                "/api/open/v1/kb/search",
            ],
            "mcp_tools": KB_MCP_TOOLS,
        },
        {
            "id": "idp",
            "title": "统一组织与人员名录服务",
            "category_id": "idp",
            "category": "身份与能力目录发现",
            "description": "只读提供组织架构、实名成员归属与平台角色组查询，供业务场景与智能体联动。",
            "mode": "native",
            "rest_examples": ["/api/open/v1/idp/directory", "/api/open/v1/idp/user_groups"],
            "mcp_tools": IDP_MCP_TOOLS,
        },
        {
            "id": "directory",
            "title": "已授权数字员工与技能目录发现服务",
            "category_id": "idp",
            "category": "身份与能力目录发现",
            "description": "按调用方权限实时查询当前可用的数字员工（Presets）与专业技能（Skills）清单。",
            "mode": "native",
            "rest_examples": ["/api/open/v1/directory/presets", "/api/open/v1/directory/skills"],
            "mcp_tools": [],
        },
        {
            "id": "automation",
            "title": "个人工作台自动唤醒与续跑服务",
            "category_id": "automation",
            "category": "自动化编排唤醒",
            "description": "支持外部定时调度与工单系统按员工账号冷态唤醒隔离容器执行任务，或传 session_id 恢复多轮会话。",
            "mode": "native",
            "rest_examples": ["/api/open/v1/automation/trigger"],
            "mcp_tools": AUTOMATION_MCP_TOOLS,
        },
        {
            "id": "vision",
            "title": "通用视觉与票据公文 OCR 服务",
            "category_id": "multimodal",
            "category": "视觉与语音多模态",
            "description": "标准视觉/OCR 能力域，可直接挂载开源 RapidOCR / PaddleOCR 服务容器节点池并自动负载均衡。",
            "mode": "upstream_pool",
            "env_var": "DSH_VISION_SERVICE_URLS",
            "default_urls": "",
            "health_path": "/healthz",
            "rest_examples": ["/api/open/v1/vision/ocr"],
            "mcp_tools": VISION_MCP_TOOLS,
        },
        {
            "id": "speech",
            "title": "语音识别服务（ASR）",
            "category_id": "multimodal",
            "category": "视觉与语音多模态",
            "description": "单职责语音识别服务（如 voice-desk / Whisper）；若同服务兼任会议说话人分离，可在「工作台能力映射」复用指向，也可拆分独立服务。",
            "mode": "upstream_pool",
            "env_var": "DSH_SPEECH_SERVICE_URLS",
            "default_urls": "",
            "health_path": "/healthz",
            "rest_examples": [
                "/api/open/v1/speech/v1/audio/transcriptions",
                "/api/open/v1/speech/diarize",
                "/api/open/v1/speech/tts",
            ],
            "mcp_tools": SPEECH_MCP_TOOLS,
        },
        {
            "id": "image",
            "title": "文生图服务（Text-to-Image）",
            "category_id": "multimodal",
            "category": "视觉与语音多模态",
            "description": "单职责文生图服务（支持 OpenAI Images 协议或 Chat 生图协议，亦可在「工作台能力映射」直接复用模型池节点如 qwen-image）。",
            "mode": "upstream_pool",
            "env_var": "DSH_IMAGE_SERVICE_URLS",
            "default_urls": "",
            "health_path": "/healthz",
            "rest_examples": ["/api/open/v1/image/v1/images/generations"],
            "mcp_tools": IMAGE_MCP_TOOLS,
        },
        {
            "id": "embedding",
            "title": "文本向量化服务（Embedding）",
            "category_id": "llm",
            "category": "模型路由与快速决策",
            "description": "单职责文本向量化服务（支持全量完整 URL 直发；语义重排 Rerank 独立接入与映射）。",
            "mode": "upstream_pool",
            "env_var": "DSH_EMBEDDING_SERVICE_URLS",
            "default_urls": "",
            "health_path": "/healthz",
            "rest_examples": ["/api/open/v1/embedding/v1/embeddings"],
            "mcp_tools": [],
        },
    )

    def __init__(self, engine):
        self.engine = engine
        self.conf = ConfigStore(engine)
        self.pool = UpstreamNodePool()
        self._health_snapshot: dict[tuple[str, str], dict] = {}
        self._health_snapshot_ts: float = 0.0
        self._defs_cache_lock = threading.Lock()
        self._defs_cache: tuple[tuple, list[dict], float] | None = None

    def invalidate_cache(self) -> None:
        with self._defs_cache_lock:
            self._defs_cache = None

    def _defs_cache_ttl_sec(self) -> float:
        raw = os.environ.get("DSH_OPEN_DEFS_CACHE_TTL_SEC")
        if raw is not None and str(raw).strip() != "":
            try:
                return max(0.0, float(str(raw).strip()))
            except ValueError:
                return 15.0
        return 15.0

    def _defs_cache_sig(self) -> tuple:
        env_vals = tuple(
            os.environ.get(str(spec.get("env_var") or ""), "")
            for spec in self.BUILTIN_SPECS
            if spec.get("env_var")
        )
        return (
            env_vals,
            os.environ.get("DSH_DECISION_ADAPTER", ""),
            os.environ.get("DSH_DECISION_UPSTREAM_MODEL", ""),
            int(getattr(self.engine, "_dsh_config_gen", 0)),
        )

    def ensure(self) -> None:
        self.conf.ensure()
        if getattr(self.engine, "_dsh_open_gw_ensured", False):
            return
        now = now_iso()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS open_service_categories ("
                    " category_id VARCHAR(64) PRIMARY KEY,"
                    " title VARCHAR(128) NOT NULL,"
                    " sort_order INTEGER NOT NULL DEFAULT 100,"
                    " updated_at VARCHAR(64) DEFAULT '')"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS agent_async_jobs ("
                    " job_id VARCHAR(64) PRIMARY KEY,"
                    " username VARCHAR(128) NOT NULL,"
                    " session_id VARCHAR(128) DEFAULT '',"
                    " preset_id VARCHAR(128) DEFAULT '',"
                    " status VARCHAR(32) NOT NULL,"
                    " reply TEXT DEFAULT '',"
                    " deliverables_json TEXT DEFAULT '[]',"
                    " error TEXT DEFAULT '',"
                    " created_at VARCHAR(64) NOT NULL,"
                    " finished_at VARCHAR(64) DEFAULT '')"
                )
            )
            for cid, ctitle, sorder in DEFAULT_OPEN_CATEGORIES:
                conn.execute(
                    text(
                        "INSERT INTO open_service_categories (category_id, title, sort_order, updated_at)"
                        " VALUES (:id, :t, :s, :at)"
                        " ON CONFLICT (category_id) DO NOTHING"
                    ),
                    {"id": cid, "t": ctitle, "s": sorder, "at": now},
                )
        try:
            self.engine._dsh_open_gw_ensured = True
        except Exception:
            pass

    def list_categories(self) -> list[dict]:
        self.ensure()
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT category_id, title, sort_order, updated_at"
                    " FROM open_service_categories ORDER BY sort_order ASC, category_id ASC"
                )
            ).all()
        defs = self._raw_definitions_without_cat_join()
        counts: dict[str, int] = {}
        for d in defs:
            cid = d.get("category_id") or ""
            ctitle = d.get("category") or ""
            for r in rows:
                if r.category_id == cid or r.title == ctitle:
                    counts[str(r.category_id)] = counts.get(str(r.category_id), 0) + 1
                    break
        return [
            {
                "category_id": str(r.category_id),
                "title": str(r.title),
                "sort_order": int(r.sort_order or 100),
                "updated_at": str(r.updated_at or ""),
                "service_count": counts.get(str(r.category_id), 0),
            }
            for r in rows
        ]

    def upsert_category(self, category_id: str, title: str, sort_order: int = 100) -> dict:
        self.ensure()
        cid = str(category_id or "").strip().lower()
        if not CATEGORY_ID_RE.match(cid):
            raise ValueError("分类标识须为 2~64 位小写字母、数字、下划线或连字符")
        clean_title = str(title or "").strip()[:120]
        if not clean_title:
            raise ValueError("分类名称不能为空")
        s_ord = max(0, min(9999, int(sort_order if sort_order is not None else 100)))
        now = now_iso()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO open_service_categories (category_id, title, sort_order, updated_at)"
                    " VALUES (:id, :t, :s, :at)"
                    " ON CONFLICT (category_id) DO UPDATE SET"
                    " title = EXCLUDED.title, sort_order = EXCLUDED.sort_order, updated_at = EXCLUDED.updated_at"
                ),
                {"id": cid, "t": clean_title, "s": s_ord, "at": now},
            )
        self.invalidate_cache()
        return next((c for c in self.list_categories() if c["category_id"] == cid), {"category_id": cid, "title": clean_title, "sort_order": s_ord})

    def delete_category(self, category_id: str) -> None:
        self.ensure()
        cid = str(category_id or "").strip().lower()
        cats = {c["category_id"]: c for c in self.list_categories()}
        if cid not in cats:
            raise LookupError("未找到对应的服务分类")
        if cats[cid]["service_count"] > 0:
            raise ValueError(f"分类「{cats[cid]['title']}」下仍挂载有 {cats[cid]['service_count']} 项服务，非空分类禁止删除")
        with self.engine.begin() as conn:
            conn.execute(
                text("DELETE FROM open_service_categories WHERE category_id = :id"),
                {"id": cid},
            )
        self.invalidate_cache()

    def _load_overrides(self) -> dict[str, dict]:
        self.conf.ensure()
        raw = self.conf.get_all().get(self.CONFIG_KEY) or "{}"
        try:
            data = json.loads(raw)
        except Exception:
            data = {}
        return data if isinstance(data, dict) else {}

    def _save_overrides(self, actor: str, overrides: dict[str, dict]) -> None:
        self.conf.ensure()
        self.conf.set(
            str(actor or "admin").strip()[:120],
            self.CONFIG_KEY,
            json.dumps(overrides, ensure_ascii=False),
        )
        self._health_snapshot_ts = 0.0
        self.invalidate_cache()

    ATOMIC_SERVICE_TEMPLATES: tuple[dict[str, str], ...] = (
        {
            "id": "asr",
            "short_title": "语音识别 (ASR)",
            "title": "语音识别服务（ASR）",
            "description": "单职责短语音转文字服务（如 voice-desk / Whisper），支持全量完整 URL 直发。",
            "category_id": "multimodal",
            "category": "视觉与语音多模态",
            "health_path": "/healthz",
            "default_adapter": "",
            "slot_id": "speech_asr",
            "url_placeholder": "http://10.x.x.x:8020/v1/audio/transcriptions",
        },
        {
            "id": "diarize",
            "short_title": "说话人分离 (Diarize)",
            "title": "会议说话人分离服务（Diarize）",
            "description": "单职责会议长音频分人转写服务（如 Nemotron / PyAnnote / voice-desk），支持全量完整 URL 直发。",
            "category_id": "multimodal",
            "category": "视觉与语音多模态",
            "health_path": "/healthz",
            "default_adapter": "",
            "slot_id": "speech_diarize",
            "url_placeholder": "http://10.x.x.x:8020/v1/audio/transcriptions",
        },
        {
            "id": "tts",
            "short_title": "语音合成 (TTS)",
            "title": "语音合成服务（TTS）",
            "description": "单职责文字转语音服务（如 CosyVoice / Kokoro / ChatTTS），支持全量完整 URL 直发。",
            "category_id": "multimodal",
            "category": "视觉与语音多模态",
            "health_path": "/healthz",
            "default_adapter": "",
            "slot_id": "speech_tts",
            "url_placeholder": "http://10.x.x.x:8022/v1/audio/speech",
        },
        {
            "id": "vision",
            "short_title": "视觉 OCR",
            "title": "视觉与票据 OCR 服务",
            "description": "单职责图片/扫描件文字识别服务（支持 REST OCR 或 Chat 图文协议如 PaddleOCR-VL）。",
            "category_id": "multimodal",
            "category": "视觉与语音多模态",
            "health_path": "/healthz",
            "default_adapter": "rest",
            "slot_id": "vision_ocr",
            "url_placeholder": "http://10.x.x.x:18064/llm/paddleocr",
        },
        {
            "id": "image",
            "short_title": "文生图",
            "title": "文生图服务（Text-to-Image）",
            "description": "单职责文生图服务（支持 OpenAI Images 或 Chat 生图协议如 qwen-image）。",
            "category_id": "multimodal",
            "category": "视觉与语音多模态",
            "health_path": "/healthz",
            "default_adapter": "openai_images",
            "slot_id": "image_gen",
            "url_placeholder": "http://10.x.x.x:18064/llm/image",
        },
        {
            "id": "image_edit",
            "short_title": "图生图",
            "title": "图生图与图像编辑服务（Image-to-Image）",
            "description": "单职责图生图/改图服务（独立于文生图，支持 OpenAI Edits 或 Chat 改图协议）。",
            "category_id": "multimodal",
            "category": "视觉与语音多模态",
            "health_path": "/healthz",
            "default_adapter": "openai_chat_image",
            "slot_id": "image_edit",
            "url_placeholder": "http://10.x.x.x:18064/llm/image",
        },
        {
            "id": "embedding",
            "short_title": "向量化 (Embedding)",
            "title": "文本向量化服务（Embedding）",
            "description": "单职责文本向量化服务（如 BGE-M3 / Qwen3-Embedding），支持全量完整 URL 直发。",
            "category_id": "llm",
            "category": "模型路由与快速决策",
            "health_path": "/healthz",
            "default_adapter": "",
            "slot_id": "embedding",
            "url_placeholder": "http://10.x.x.x:8080/v1/embeddings",
        },
        {
            "id": "rerank",
            "short_title": "语义重排 (Rerank)",
            "title": "语义重排服务（Rerank）",
            "description": "单职责检索结果语义重排序服务（如 BGE-Reranker / Qwen3-Reranker），支持全量完整 URL 直发。",
            "category_id": "llm",
            "category": "模型路由与快速决策",
            "health_path": "/healthz",
            "default_adapter": "",
            "slot_id": "rerank",
            "url_placeholder": "http://10.x.x.x:8080/v1/rerank",
        },
        {
            "id": "decision",
            "short_title": "快速决策 (Decision)",
            "title": "System-One 快速结构化决策服务",
            "description": "单职责 System-One (Jev) / OpenAI Structured 快速是非/分类决策服务。",
            "category_id": "llm",
            "category": "模型路由与快速决策",
            "health_path": "/healthz",
            "default_adapter": "system_one",
            "slot_id": "",
            "url_placeholder": "http://10.x.x.x:8080/v1/systemone",
        },
    )

    def list_preset_templates(self) -> list[dict]:
        """返回 9 项单职责原子服务快捷模板及当前安装状态（供「+ 接入 HTTP 服务」按需接入）。"""
        installed_ids = {d["id"] for d in self._raw_definitions_without_cat_join()}
        return [{**tpl, "installed": tpl["id"] in installed_ids} for tpl in self.ATOMIC_SERVICE_TEMPLATES]

    def _raw_definitions_without_cat_join(self) -> list[dict]:
        overrides = self._load_overrides()
        out: list[dict] = []
        builtin_ids = set()
        for spec in self.BUILTIN_SPECS:
            sid = spec["id"]
            builtin_ids.add(sid)
            ov = overrides.get(sid) if isinstance(overrides.get(sid), dict) else {}
            if sid in OPTIONAL_PRESET_SERVICE_IDS and ov.get("_removed") is True:
                continue
            if spec["mode"] == "upstream_pool":
                # 注意：只要 overrides 中显式保存了 urls 列表（包括空数组 []），严格以 overrides 为准，绝不偷偷回退旧环境变量！
                if "urls" in ov and isinstance(ov["urls"], list):
                    urls = [str(u).strip().rstrip("/") for u in ov["urls"] if str(u).strip()]
                    url_source = "ops"
                else:
                    urls = _parse_env_urls(spec["env_var"], spec["default_urls"])
                    url_source = "env"
                # 仅保留核心 doc 与真正已配置（环境变量非空或在 /ops 显式建过）的可选引擎；默认不预塞未配置的多合一空壳卡！
                if sid in OPTIONAL_PRESET_SERVICE_IDS and not ov and not urls:
                    continue
            else:
                urls = []
                url_source = "native"
            adapter_val = str(ov.get("adapter") or spec.get("default_adapter") or "").strip().lower()
            if sid == "decision":
                if adapter_val not in DECISION_ADAPTERS:
                    adapter_val = "system_one"
            elif sid == "vision":
                if adapter_val in ("openai_chat", "openai_vision"):
                    adapter_val = "openai_chat_vision"
                elif adapter_val == "rest_ocr":
                    adapter_val = "rest"
                elif adapter_val not in VISION_ADAPTERS:
                    adapter_val = ""
            elif sid == "image":
                if adapter_val == "openai_chat":
                    adapter_val = "openai_chat_image"
                elif adapter_val == "rest":
                    adapter_val = "openai_images"
                elif adapter_val not in IMAGE_ADAPTERS:
                    adapter_val = ""
            eff_hp = _effective_health_path(
                adapter_val,
                urls,
                str(ov.get("health_path") or ""),
                str(spec.get("health_path") or "/healthz"),
            )
            ov_eps = normalize_service_endpoints(ov.get("endpoints"))
            ov_expose = bool(ov.get("expose_as_plugin", False))
            ov_autobind = bool(ov.get("auto_bind_standard", True))
            ov_instances = _normalize_instances_from_record(ov, urls)
            eff_title = str(ov.get("title") or spec["title"]).strip()[:80] or spec["title"]
            eff_desc = str(ov.get("description") if "description" in ov else (spec.get("description") or "")).strip()[:300]
            compiled_ov_tools = (
                strip_internal_mcp_tool_fields(
                    compile_endpoints_to_mcp_tools(sid, eff_title, ov_eps, always_include_generic_if_empty=ov_expose and not spec.get("mcp_tools"))
                )
                if (ov_eps or ov_expose)
                else []
            )
            base_tools = list(spec.get("mcp_tools") or [])
            existing_tnames = {t["name"] for t in base_tools}
            merged_mcp_tools = base_tools + [t for t in compiled_ov_tools if t["name"] not in existing_tnames]
            is_core_req = spec["mode"] == "native" or sid in CORE_NON_DELETABLE_SERVICES
            out.append(
                {
                    **spec,
                    "title": eff_title,
                    "description": eff_desc,
                    "category_id": str(ov.get("category_id") or spec.get("category_id") or "custom"),
                    "category": str(ov.get("category") or spec.get("category") or "自定义扩展服务"),
                    "builtin": True,
                    "removable": not is_core_req,
                    "core_required": is_core_req,
                    "visibility_mode": "public",
                    "allowed_users": [],
                    "urls": urls,
                    "url_source": url_source,
                    "instances": ov_instances,
                    "adapter": adapter_val,
                    "health_path": eff_hp,
                    "upstream_model": str(ov.get("upstream_model") or ""),
                    "bound_pool_node": str(ov.get("bound_pool_node") or ""),
                    "auth_token": str(ov.get("auth_token") or ""),
                    "auth_mode": normalize_auth_mode(
                        ov.get("auth_mode"),
                        has_api_key=bool(ov.get("auth_token")),
                        has_headers=bool(ov.get("headers")),
                        has_query=bool(ov.get("query_params")),
                    ),
                    "headers": dict(ov["headers"]) if isinstance(ov.get("headers"), dict) else {},
                    "query_params": dict(ov["query_params"]) if isinstance(ov.get("query_params"), dict) else {},
                    "default_body": dict(ov["default_body"]) if isinstance(ov.get("default_body"), dict) else {},
                    "endpoints": ov_eps,
                    "expose_as_plugin": ov_expose,
                    "auto_bind_standard": ov_autobind,
                    "mcp_tools": merged_mcp_tools,
                }
            )

        for sid, custom in sorted(overrides.items()):
            if sid in builtin_ids or not isinstance(custom, dict) or not custom.get("custom"):
                continue
            urls = [str(u).strip().rstrip("/") for u in (custom.get("urls") or []) if str(u).strip()]
            vmode = str(custom.get("visibility_mode") or "public").strip().lower()
            if vmode not in ("public", "assigned"):
                vmode = "public"
            raw_au = custom.get("allowed_users")
            allowed_users = (
                list(dict.fromkeys(str(u).strip() for u in raw_au if str(u).strip()))
                if isinstance(raw_au, list)
                else []
            )
            cust_adp = str(custom.get("adapter") or "")
            cust_title = str(custom.get("title") or sid)
            cust_eps = normalize_service_endpoints(custom.get("endpoints"))
            cust_expose = bool(custom.get("expose_as_plugin", False))
            cust_autobind = bool(custom.get("auto_bind_standard", True))
            cust_mcp_tools = strip_internal_mcp_tool_fields(
                compile_endpoints_to_mcp_tools(
                    sid,
                    cust_title,
                    cust_eps,
                    always_include_generic_if_empty=cust_expose and not custom.get("upstream_mcp_path"),
                )
            )
            rest_ex = [f"/api/open/v1/{sid}{ep['path']}" for ep in cust_eps[:6]] or [f"/api/open/v1/{sid}/*"]
            out.append(
                {
                    "id": sid,
                    "title": cust_title,
                    "category_id": str(custom.get("category_id") or "custom"),
                    "category": str(custom.get("category") or "自定义扩展服务"),
                    "description": str(custom.get("description") or ""),
                    "mode": "upstream_pool",
                    "builtin": False,
                    "removable": True,
                    "core_required": False,
                    "visibility_mode": vmode,
                    "allowed_users": allowed_users,
                    "urls": urls,
                    "instances": _normalize_instances_from_record(custom, urls),
                    "url_source": "ops",
                    "adapter": cust_adp,
                    "upstream_model": str(custom.get("upstream_model") or ""),
                    "health_path": _effective_health_path(
                        cust_adp,
                        urls,
                        str(custom.get("health_path") or ""),
                        "/healthz",
                    ),
                    "upstream_mcp_path": str(custom.get("upstream_mcp_path") or ""),
                    "auth_token": str(custom.get("auth_token") or ""),
                    "auth_mode": normalize_auth_mode(
                        custom.get("auth_mode"),
                        has_api_key=bool(custom.get("auth_token")),
                        has_headers=bool(custom.get("headers")),
                        has_query=bool(custom.get("query_params")),
                    ),
                    "headers": dict(custom["headers"]) if isinstance(custom.get("headers"), dict) else {},
                    "query_params": dict(custom["query_params"]) if isinstance(custom.get("query_params"), dict) else {},
                    "default_body": dict(custom["default_body"]) if isinstance(custom.get("default_body"), dict) else {},
                    "endpoints": cust_eps,
                    "expose_as_plugin": cust_expose,
                    "auto_bind_standard": cust_autobind,
                    "rest_examples": rest_ex,
                    "mcp_tools": cust_mcp_tools,
                }
            )
        return out

    def list_definitions(self) -> list[dict]:
        self.ensure()
        ttl = self._defs_cache_ttl_sec()
        sig = self._defs_cache_sig() if ttl > 0.0 else None
        if ttl > 0.0:
            now_mono = time.monotonic()
            with self._defs_cache_lock:
                cached = self._defs_cache
                if cached is not None and cached[0] == sig and cached[2] > now_mono:
                    return copy.deepcopy(cached[1])
        raw_defs = self._raw_definitions_without_cat_join()
        with self.engine.connect() as conn:
            cat_rows = conn.execute(
                text("SELECT category_id, title, sort_order FROM open_service_categories")
            ).all()
        by_id = {str(r.category_id): (str(r.title), int(r.sort_order or 100)) for r in cat_rows}
        by_title = {str(r.title): (str(r.category_id), int(r.sort_order or 100)) for r in cat_rows}
        for d in raw_defs:
            cid = d.get("category_id") or ""
            ctitle = d.get("category") or ""
            if cid in by_id:
                d["category"] = by_id[cid][0]
                d["category_sort_order"] = by_id[cid][1]
            elif ctitle in by_title:
                d["category_id"] = by_title[ctitle][0]
                d["category_sort_order"] = by_title[ctitle][1]
            else:
                d["category_sort_order"] = 100
        if ttl > 0.0 and sig is not None:
            with self._defs_cache_lock:
                self._defs_cache = (sig, copy.deepcopy(raw_defs), time.monotonic() + ttl)
        return raw_defs

    def get_definition(self, service_id: str) -> dict | None:
        sid = str(service_id or "").strip().lower()
        for item in self.list_definitions():
            if item["id"] == sid:
                return item
        return None

    def _lookup_model_pool_node(self, node_id: str) -> dict | None:
        target = str(node_id or "").strip()
        if not target:
            return None
        from app.model_orchestrator import merge_env_and_stored_pool

        try:
            raw_pool = ConfigStore(self.engine).get_all().get("model_pool") or "[]"
        except Exception:
            raw_pool = "[]"
        merged = merge_env_and_stored_pool(os.environ.get("LLM_MODELS"), raw_pool)
        return merged.get(target)

    def upsert_service(self, actor: str, payload: dict) -> dict:
        sid = str(payload.get("id") or "").strip().lower()
        builtin_map = {s["id"]: s for s in self.BUILTIN_SPECS}
        if not SERVICE_ID_RE.match(sid) or sid in {"catalog", "mcp"}:
            raise ValueError("服务标识须为 2~32 位小写字母、数字、下划线或连字符（且不能为保留字 catalog/mcp）")
        if sid in RESERVED_SERVICE_IDS and sid not in builtin_map:
            raise ValueError(f"服务标识 '{sid}' 为平台内置保留服务 ID，禁止自定义覆盖")

        raw_urls = payload.get("urls")
        raw_instances = payload.get("instances") if isinstance(payload.get("instances"), list) else None
        overrides = self._load_overrides()
        prev_rec = overrides.get(sid) if isinstance(overrides.get(sid), dict) else {}
        prev_instances = _normalize_instances_from_record(prev_rec, prev_rec.get("urls") or [])
        if raw_instances is not None:
            clean_instances, validated_urls = _parse_service_instances_payload(raw_instances, prev_instances=prev_instances)
        else:
            if isinstance(raw_urls, str):
                url_list = [u.strip() for u in raw_urls.split(",") if u.strip()]
            elif isinstance(raw_urls, list):
                url_list = [str(u).strip() for u in raw_urls if str(u).strip()]
            else:
                url_list = []
            validated_urls = [validate_upstream_service_url(u) for u in url_list]
            clean_instances = _normalize_instances_from_record({"instances": prev_instances}, validated_urls)
        if sid in builtin_map:
            if builtin_map[sid]["mode"] != "upstream_pool":
                raise ValueError(f"内置原生服务 '{sid}' 无需配置外部节点池")
            entry = dict(overrides.get(sid) or {})
            entry.pop("_removed", None)
            if "title" in payload and str(payload.get("title") or "").strip():
                entry["title"] = str(payload["title"]).strip()[:80]
            if "description" in payload:
                entry["description"] = str(payload.get("description") or "").strip()[:300]
            bind_node_id = (
                str(payload.get("bind_pool_node") or payload.get("bound_pool_node") or "").strip()
                if sid == "decision"
                else ""
            )
            if sid == "decision" and bind_node_id:
                pool_node = self._lookup_model_pool_node(bind_node_id)
                if pool_node is None:
                    raise ValueError(f"已接入模型列表中不存在节点 '{bind_node_id}'")
                raw_ep = str(pool_node.get("endpoint_url") or pool_node.get("base_url") or "").strip().rstrip("/")
                if raw_ep:
                    resolved_urls = [validate_upstream_service_url(raw_ep)]
                    entry["urls"] = resolved_urls
                    entry["upstream_model"] = str(pool_node.get("upstream") or bind_node_id).strip()[:120]
                    entry["auth_token"] = str(pool_node.get("api_key") or "").strip()
                    raw_node_hdrs = pool_node.get("headers")
                    entry["headers"] = (
                        {str(k).strip(): str(v) for k, v in raw_node_hdrs.items() if str(k).strip()}
                        if isinstance(raw_node_hdrs, dict)
                        else {}
                    )
                else:
                    gw_base = (
                        os.environ.get("DSH_LLM_GATEWAY_URL")
                        or f"{(os.environ.get('DSH_MODEL_GATEWAY_URL') or 'http://model-gateway:4000').strip().rstrip('/')}/v1"
                    ).strip().rstrip("/")
                    resolved_urls = [validate_upstream_service_url(gw_base)]
                    entry["urls"] = resolved_urls
                    entry["upstream_model"] = str(pool_node.get("id") or bind_node_id).strip()[:120]
                    entry["auth_token"] = ""
                    entry["headers"] = {}
                entry["adapter"] = "openai_structured"
                entry["bound_pool_node"] = bind_node_id
                entry["health_path"] = _effective_health_path("openai_structured", resolved_urls, "/models", "/models")
            else:
                entry["urls"] = validated_urls
                entry["instances"] = clean_instances
                if sid == "decision":
                    entry["bound_pool_node"] = ""
                if "auth_token" in payload and payload["auth_token"] != "******":
                    entry["auth_token"] = str(payload.get("auth_token") or "").strip()
                if "headers" in payload:
                    entry["headers"] = _merge_upstream_headers(payload.get("headers"), entry.get("headers"))
                if "category_id" in payload and str(payload.get("category_id") or "").strip():
                    entry["category_id"] = str(payload["category_id"]).strip().lower()[:64]
                if "category" in payload and str(payload.get("category") or "").strip():
                    entry["category"] = str(payload["category"]).strip()[:64]
                if "adapter" in payload:
                    adp = str(payload.get("adapter") or "").strip().lower()
                    if sid == "decision":
                        adp = adp or "system_one"
                        if adp not in DECISION_ADAPTERS:
                            raise ValueError(f"decision 适配器仅支持 {', '.join(DECISION_ADAPTERS)}")
                        entry["adapter"] = adp
                    elif sid == "vision":
                        if adp in ("openai_chat", "openai_vision"):
                            adp = "openai_chat_vision"
                        elif adp == "rest_ocr":
                            adp = "rest"
                        if adp not in VISION_ADAPTERS:
                            raise ValueError(f"vision 适配器仅支持 {', '.join(a or 'rest' for a in VISION_ADAPTERS)}")
                        entry["adapter"] = adp
                    elif sid == "image":
                        if adp == "openai_chat":
                            adp = "openai_chat_image"
                        elif adp == "rest":
                            adp = "openai_images"
                        if adp not in IMAGE_ADAPTERS:
                            raise ValueError(f"image 适配器仅支持 {', '.join(a or 'openai_images' for a in IMAGE_ADAPTERS)}")
                        entry["adapter"] = adp
                    else:
                        entry["adapter"] = adp[:48]
                if "upstream_model" in payload:
                    entry["upstream_model"] = str(payload.get("upstream_model") or "").strip()[:120]
                eff_adp = str(entry.get("adapter") or builtin_map[sid].get("default_adapter") or "").strip().lower()
                raw_hp_in = (
                    str(payload.get("health_path") or "").strip()
                    if "health_path" in payload
                    else str(entry.get("health_path") or "").strip()
                )
                entry["health_path"] = _effective_health_path(
                    eff_adp,
                    validated_urls,
                    raw_hp_in,
                    str(builtin_map[sid].get("health_path") or "/healthz"),
                )
            if "auth_mode" in payload:
                entry["auth_mode"] = normalize_auth_mode(
                    payload.get("auth_mode"),
                    has_api_key=bool(entry.get("auth_token")),
                    has_headers=bool(entry.get("headers")),
                    has_query=bool(entry.get("query_params")),
                )
            if "query_params" in payload and isinstance(payload.get("query_params"), dict):
                entry["query_params"] = {str(k).strip(): str(v) for k, v in payload["query_params"].items() if str(k).strip()}
            if "default_body" in payload and isinstance(payload.get("default_body"), dict):
                entry["default_body"] = dict(payload["default_body"])
            if "endpoints" in payload:
                entry["endpoints"] = normalize_service_endpoints(payload.get("endpoints"))
            if "expose_as_plugin" in payload:
                entry["expose_as_plugin"] = bool(payload.get("expose_as_plugin"))
            if "auto_bind_standard" in payload:
                entry["auto_bind_standard"] = bool(payload.get("auto_bind_standard"))
            overrides[sid] = entry
        else:
            if not validated_urls:
                raise ValueError("新增自定义公共服务至少需要配置 1 个后端节点 URL")
            title = str(payload.get("title") or "").strip()[:80]
            if not title:
                raise ValueError("服务中文名称不能为空")
            prev = overrides.get(sid) if isinstance(overrides.get(sid), dict) else {}
            tok = prev.get("auth_token", "")
            if "auth_token" in payload and payload["auth_token"] != "******":
                tok = str(payload.get("auth_token") or "").strip()
            merged_hdrs = (
                _merge_upstream_headers(payload.get("headers"), prev.get("headers"))
                if "headers" in payload
                else (dict(prev.get("headers") or {}) if isinstance(prev.get("headers"), dict) else {})
            )
            raw_hp_val = (
                payload.get("health_path")
                if "health_path" in payload and str(payload.get("health_path") or "").strip()
                else (prev.get("health_path") or "/healthz")
            )
            health_path = str(raw_hp_val).strip()
            if not health_path.startswith("/"):
                health_path = "/" + health_path
            raw_mcp_val = (
                payload.get("upstream_mcp_path")
                if "upstream_mcp_path" in payload
                else (prev.get("upstream_mcp_path") or "")
            )
            mcp_path = str(raw_mcp_val or "").strip()
            if mcp_path and not mcp_path.startswith("/"):
                mcp_path = "/" + mcp_path
            cat_id = str(payload.get("category_id") or prev.get("category_id") or "custom").strip().lower()[:64]
            cat_title = str(payload.get("category") or prev.get("category") or "自定义扩展服务").strip()[:64]
            raw_vmode = (
                str(payload.get("visibility_mode") or "").strip().lower()
                if "visibility_mode" in payload
                else str(prev.get("visibility_mode") or "public").strip().lower()
            )
            if not raw_vmode:
                raw_vmode = "public"
            if raw_vmode not in ("public", "assigned"):
                raise ValueError("调用权限范围 visibility_mode 仅支持 public（全员公开）或 assigned（指定人员可用）")
            if "allowed_users" in payload:
                raw_au = payload.get("allowed_users")
                if raw_au is None:
                    au_list: list[str] = []
                elif isinstance(raw_au, str):
                    au_list = split_delimited_tokens(raw_au)
                elif isinstance(raw_au, list):
                    au_list = []
                    for item_u in raw_au:
                        if not isinstance(item_u, str):
                            raise ValueError("allowed_users 数组元素必须为字符串账号")
                        au_list.extend(split_delimited_tokens(item_u))
                else:
                    raise ValueError("allowed_users 必须为账号数组或分隔符文本")
            else:
                prev_au = prev.get("allowed_users")
                au_list = [str(u).strip() for u in prev_au if str(u).strip()] if isinstance(prev_au, list) else []
            clean_allowed_users = list(dict.fromkeys(au_list))
            max_allowed = max(1, int(os.environ.get("DSH_OPEN_SERVICE_MAX_ALLOWED_USERS", str(MAX_ALLOWED_USERS)) or MAX_ALLOWED_USERS))
            if len(clean_allowed_users) > max_allowed:
                raise ValueError(
                    f"授权人员数量超出上限（当前 {len(clean_allowed_users)} 人，上限 {max_allowed} 人），请精简名单后重试"
                )
            bad_users = [u for u in clean_allowed_users if not VALID_USERNAME_RE.match(u)]
            if bad_users:
                raise ValueError(f"存在非法的授权账号格式: {', '.join(bad_users[:10])}")
            eps = (
                normalize_service_endpoints(payload.get("endpoints"))
                if "endpoints" in payload
                else normalize_service_endpoints(prev.get("endpoints"))
            )
            expose_plugin = (
                bool(payload.get("expose_as_plugin"))
                if "expose_as_plugin" in payload
                else bool(prev.get("expose_as_plugin", False))
            )
            auto_bind_std = (
                bool(payload.get("auto_bind_standard"))
                if "auto_bind_standard" in payload
                else bool(prev.get("auto_bind_standard", True))
            )
            q_params = (
                {str(k).strip(): str(v) for k, v in payload["query_params"].items() if str(k).strip()}
                if "query_params" in payload and isinstance(payload.get("query_params"), dict)
                else (dict(prev.get("query_params") or {}) if isinstance(prev.get("query_params"), dict) else {})
            )
            def_body = (
                dict(payload["default_body"])
                if "default_body" in payload and isinstance(payload.get("default_body"), dict)
                else (dict(prev.get("default_body") or {}) if isinstance(prev.get("default_body"), dict) else {})
            )
            eff_auth_mode = normalize_auth_mode(
                payload.get("auth_mode") if "auth_mode" in payload else prev.get("auth_mode"),
                has_api_key=bool(tok),
                has_headers=bool(merged_hdrs),
                has_query=bool(q_params),
            )
            if eff_auth_mode == "none":
                tok = ""
            overrides[sid] = {
                "custom": True,
                "title": title,
                "category_id": cat_id,
                "category": cat_title,
                "description": str(payload.get("description") or prev.get("description") or "").strip()[:300],
                "visibility_mode": raw_vmode,
                "allowed_users": clean_allowed_users,
                "urls": validated_urls,
                "instances": clean_instances,
                "adapter": str(payload.get("adapter") if "adapter" in payload else (prev.get("adapter") or "")).strip().lower()[:48],
                "upstream_model": str(payload.get("upstream_model") if "upstream_model" in payload else (prev.get("upstream_model") or "")).strip()[:120],
                "health_path": health_path,
                "upstream_mcp_path": mcp_path,
                "auth_mode": eff_auth_mode,
                "auth_token": tok,
                "headers": merged_hdrs,
                "query_params": q_params,
                "default_body": def_body,
                "endpoints": eps,
                "expose_as_plugin": expose_plugin,
                "auto_bind_standard": auto_bind_std,
            }
        self._save_overrides(actor, overrides)
        res = self.get_definition(sid)
        assert res is not None
        self._sync_catalog_plugin_row(actor, res)
        return res

    def set_expose_as_plugin(self, actor: str, service_id: str, expose: bool) -> bool:
        """同步开关开放服务的目录 MCP 投影状态（不重刷目录以免下架时双向递归）。"""
        sid = str(service_id or "").strip().lower()
        if not sid:
            return False
        overrides = self._load_overrides()
        if sid not in overrides:
            return False
        overrides[sid]["expose_as_plugin"] = bool(expose)
        self._save_overrides(actor or "admin", overrides)
        return True

    def _sync_catalog_plugin_row(self, actor: str, defn: dict) -> None:
        """将勾选 expose_as_plugin 的开放服务自动投射为 CatalogStore 一等公民 MCP 连接器（open-svc-<id>）。"""
        sid = str(defn.get("id") or "").strip().lower()
        if not sid:
            return
        plugin_item = f"open-svc-{sid}"
        try:
            cat_store = CatalogStore(self.engine)
            cat_store.ensure()
            if defn.get("expose_as_plugin") and defn.get("urls"):
                tool_names = [t["name"] for t in (defn.get("mcp_tools") or [])]
                desc = str(defn.get("description") or "").strip()
                if tool_names:
                    desc = f"{desc}（含工具：{', '.join(tool_names[:6])}）".strip(" ")
                cat_store.upsert_item(
                    actor or "admin",
                    item=plugin_item,
                    category="mcp",
                    kind="mcp",
                    title=str(defn.get("title") or sid),
                    description=desc[:800] or f"开放服务网关自动投射连接器（{sid}）",
                    version="1.0.0",
                    visibility_mode=str(defn.get("visibility_mode") or "public"),
                    usernames=list(defn.get("allowed_users") or []),
                    default_enabled=bool(defn.get("auto_bind_standard", True)),
                    source="open-service",
                    replace_spec=True,
                    spec={
                        "mcp": {
                            "transport": "streamable-http",
                            "url": f"http://127.0.0.1:18935/api/open/v1/{sid}/mcp",
                        },
                        "service_id": sid,
                        "auto_bind_standard": bool(defn.get("auto_bind_standard", True)),
                        "tool_names": tool_names,
                    },
                )
            else:
                cat_store.remove_item(plugin_item)
        except Exception as exc:
            logger.warning("同步开放服务 MCP 目录项失败 (%s): %s", plugin_item, exc)

    def delete_or_reset_service(self, actor: str, service_id: str) -> bool:
        sid = str(service_id or "").strip().lower()
        builtin_map = {s["id"]: s for s in self.BUILTIN_SPECS}
        if sid in CORE_NON_DELETABLE_SERVICES or (sid in builtin_map and builtin_map[sid]["mode"] == "native"):
            if sid in CORE_NON_DELETABLE_SERVICES:
                # 核心底座 doc 仅支持重置覆盖配置回环境变量默认，不可从列表移除
                overrides = self._load_overrides()
                if sid in overrides:
                    overrides.pop(sid, None)
                    self._save_overrides(actor, overrides)
                    return True
            raise ValueError(f"核心底座服务 '{sid}' 为平台运行必需项，禁止移除")

        overrides = self._load_overrides()
        if sid in OPTIONAL_PRESET_SERVICE_IDS:
            overrides[sid] = {"_removed": True}
            self._save_overrides(actor, overrides)
            try:
                cat_store = CatalogStore(self.engine)
                cat_store.ensure()
                cat_store.remove_item(f"open-svc-{sid}")
            except Exception:
                pass
            return True

        if sid not in overrides:
            return False
        overrides.pop(sid, None)
        self._save_overrides(actor, overrides)
        try:
            cat_store = CatalogStore(self.engine)
            cat_store.ensure()
            cat_store.remove_item(f"open-svc-{sid}")
        except Exception:
            pass
        return True

    async def refresh_health_snapshot_async(self, default_internal_token: str = "") -> dict[tuple[str, str], dict]:
        defs = await asyncio.to_thread(self.list_definitions)
        jobs: list[tuple[str, str, str, str, dict[str, str]]] = []
        for d in defs:
            if d["mode"] == "upstream_pool":
                tok = d.get("auth_token") or (default_internal_token if d["id"] == "doc" else "")
                hdrs = d.get("headers") if isinstance(d.get("headers"), dict) else {}
                for u in d["urls"]:
                    jobs.append((d["id"], u, d.get("health_path") or "/healthz", tok, hdrs))
        if not jobs:
            self._health_snapshot = {}
            self._health_snapshot_ts = time.monotonic()
            return {}
        sem = asyncio.Semaphore(16)

        async def _one(sid: str, u: str, hp: str, tok: str, hdrs: dict[str, str]):
            async with sem:
                res = await _probe_node_async(u, hp, tok, hdrs)
                return (sid, u), res

        pairs = await asyncio.gather(*(_one(*j) for j in jobs))
        snap = {k: v for k, v in pairs}
        self._health_snapshot = snap
        self._health_snapshot_ts = time.monotonic()
        return snap

    async def health_probe_daemon(self, stop_event: asyncio.Event) -> None:
        """后台每 30s 并发刷新开放网关节点健康快照，使 /ops 页面 <100ms 秒开。"""
        default_tok = os.environ.get("DSH_PLATFORM_API_TOKEN", "")
        while not stop_event.is_set():
            try:
                await self.refresh_health_snapshot_async(default_internal_token=default_tok)
            except Exception:
                pass
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=30.0)
            except asyncio.TimeoutError:
                continue


def _diagnose_probe_status(status_code: int | None, err_msg: str = "") -> str:
    if status_code is not None:
        if 200 <= status_code < 400:
            return f"节点连通正常（HTTP {status_code}）"
        if status_code in (401, 403):
            return f"目标节点鉴权未通过（HTTP {status_code}），请核对上游认证令牌或自定义请求头"
        if status_code == 404:
            return "网络已连通，但健康检查路径返回 HTTP 404，请确认 health_path 是否正确"
        if status_code >= 500:
            return f"目标节点服务内部异常（HTTP {status_code}），请检查后端容器日志"
        return f"目标节点返回非预期状态码（HTTP {status_code}）"
    return f"网络连接失败或响应超时：{err_msg[:120] or '目标不可达'}"


def _build_probe_targets(url: str, health_path: str) -> list[str]:
    base = str(url or "").strip().rstrip("/")
    norm_hp = health_path if str(health_path or "").startswith("/") else f"/{str(health_path or 'healthz').lstrip('/')}"
    parsed = urllib.parse.urlsplit(base)
    path_clean = (parsed.path or "").rstrip("/")
    targets: list[str] = []
    if path_clean and not re.fullmatch(r"/(?:api/)?v\d+", path_clean, re.IGNORECASE) and parsed.scheme and parsed.netloc:
        targets.append(f"{parsed.scheme}://{parsed.netloc}{norm_hp}")
    targets.append(f"{base}{norm_hp}")
    if base.endswith("/v1") and norm_hp != "/models":
        # 当上游为 /v1 前缀（如 http://model-gateway:4000/v1）且 /health/liveliness 或 /healthz 返回 404 时，自动探测标准 /models
        targets.append(f"{base}/models")
    return list(dict.fromkeys(targets))


def _build_probe_headers(url: str, token: str = "", extra_headers: dict[str, str] | None = None) -> dict[str, str]:
    headers: dict[str, str] = dict(extra_headers or {})
    eff_tok = str(token or "").strip() or _internal_model_gateway_token_for_url(url)
    if eff_tok and not any(k.lower() == "authorization" for k in headers):
        headers["Authorization"] = f"Bearer {eff_tok}"
    return headers


def _format_probe_response(url: str, resp: httpx.Response, ms: int) -> dict:
    ok = 200 <= resp.status_code < 400
    inflight = None
    max_conc = None
    if resp.headers.get("content-type", "").startswith("application/json"):
        try:
            j = resp.json()
            if isinstance(j, dict):
                inflight = j.get("inflight")
                max_conc = j.get("max_concurrency")
        except Exception:
            pass
    return {
        "url": url,
        "ok": ok,
        "status_code": resp.status_code,
        "ms": ms,
        "detail": resp.status_code,
        "diagnosis_zh": _diagnose_probe_status(resp.status_code),
        "remote_inflight": inflight,
        "max_concurrency": max_conc,
    }


def _probe_node(url: str, health_path: str, token: str = "", extra_headers: dict[str, str] | None = None) -> dict:
    """节点健康探测：严格仅 200 <= status < 400 判定为健康（ok=True），/v1 前缀 404 时平滑回退探测 /models。"""
    targets = _build_probe_targets(url, health_path)
    headers = _build_probe_headers(url, token, extra_headers)
    t0 = time.monotonic()
    try:
        r = None
        for idx, target in enumerate(targets):
            r = httpx.get(target, headers=headers, timeout=2.5, trust_env=False)
            if r.status_code == 404 and idx + 1 < len(targets):
                continue
            break
        assert r is not None
        ms = int((time.monotonic() - t0) * 1000)
        return _format_probe_response(url, r, ms)
    except Exception as exc:
        ms = int((time.monotonic() - t0) * 1000)
        err_s = scrub_secrets(str(exc))[:120]
        return {
            "url": url,
            "ok": False,
            "status_code": None,
            "ms": ms,
            "detail": err_s[:80],
            "diagnosis_zh": _diagnose_probe_status(None, err_s),
        }


async def _probe_node_async(
    url: str,
    health_path: str,
    token: str = "",
    extra_headers: dict[str, str] | None = None,
) -> dict:
    targets = _build_probe_targets(url, health_path)
    headers = _build_probe_headers(url, token, extra_headers)
    t0 = time.monotonic()
    try:
        cli = get_shared_async_client()
        r = None
        for idx, target in enumerate(targets):
            r = await cli.get(target, headers=headers, timeout=3.0)
            if r.status_code == 404 and idx + 1 < len(targets):
                continue
            break
        assert r is not None
        ms = int((time.monotonic() - t0) * 1000)
        return _format_probe_response(url, r, ms)
    except Exception as exc:
        ms = int((time.monotonic() - t0) * 1000)
        err_s = scrub_secrets(str(exc))[:120]
        return {
            "url": url,
            "ok": False,
            "status_code": None,
            "ms": ms,
            "detail": err_s[:80],
            "diagnosis_zh": _diagnose_probe_status(None, err_s),
        }


async def build_catalog_snapshot_async(
    registry: OpenCapabilityRegistry,
    *,
    public_origin: str,
    include_node_details: bool = False,
    default_internal_token: str = "",
    force_refresh: bool = False,
) -> list[dict]:
    defs = await asyncio.to_thread(registry.list_definitions)
    now_m = time.monotonic()
    probed_map = dict(registry._health_snapshot)
    need_probe = force_refresh or (now_m - registry._health_snapshot_ts) > 45.0
    if not need_probe:
        for d in defs:
            if d["mode"] == "upstream_pool":
                for u in d["urls"]:
                    if (d["id"], u) not in probed_map:
                        need_probe = True
                        break
    if need_probe:
        probed_map = await registry.refresh_health_snapshot_async(default_internal_token=default_internal_token)

    return _assemble_catalog_snapshot(
        registry,
        defs,
        probed_map,
        public_origin=public_origin,
        include_node_details=include_node_details,
    )


def build_catalog_snapshot(
    registry: OpenCapabilityRegistry,
    *,
    public_origin: str,
    include_node_details: bool = False,
    default_internal_token: str = "",
) -> list[dict]:
    defs = registry.list_definitions()
    now_m = time.monotonic()
    probed_map = dict(registry._health_snapshot)
    if (now_m - registry._health_snapshot_ts) > 45.0 or any(
        (d["id"], u) not in probed_map
        for d in defs
        if d["mode"] == "upstream_pool"
        for u in d["urls"]
    ):
        from concurrent.futures import ThreadPoolExecutor

        probe_jobs = [
            (
                d["id"],
                u,
                d.get("health_path") or "/healthz",
                d.get("auth_token") or (default_internal_token if d["id"] == "doc" else ""),
                d.get("headers") if isinstance(d.get("headers"), dict) else {},
            )
            for d in defs
            if d["mode"] == "upstream_pool"
            for u in d["urls"]
        ]
        probed_map = {}
        if probe_jobs:
            with ThreadPoolExecutor(max_workers=min(8, len(probe_jobs))) as ex:
                futs = {ex.submit(_probe_node, u, hp, tok, hdrs): (sid, u) for sid, u, hp, tok, hdrs in probe_jobs}
                for fut, key in futs.items():
                    probed_map[key] = fut.result()
        registry._health_snapshot = dict(probed_map)
        registry._health_snapshot_ts = time.monotonic()

    return _assemble_catalog_snapshot(
        registry,
        defs,
        probed_map,
        public_origin=public_origin,
        include_node_details=include_node_details,
    )


def _assemble_catalog_snapshot(
    registry: OpenCapabilityRegistry,
    defs: list[dict],
    probed_map: dict[tuple[str, str], dict],
    *,
    public_origin: str,
    include_node_details: bool,
) -> list[dict]:
    origin = public_origin.rstrip("/")
    items: list[dict] = []
    for d in defs:
        sid = d["id"]
        rest_base = f"{origin}/services/platform/api/open/v1/{sid}"
        mcp_url = f"{origin}/services/platform/api/open/v1/{sid}/mcp"
        if d["mode"] == "native":
            status = "online"
            nodes_summary = []
            healthy_cnt = 1
            total_cnt = 1
        else:
            urls = d["urls"]
            total_cnt = len(urls)
            nodes_summary = []
            healthy_cnt = 0
            for u in urls:
                pr = probed_map.get((sid, u), {"url": u, "ok": False, "ms": 0, "detail": "unprobed"})
                if pr.get("ok"):
                    healthy_cnt += 1
                nodes_summary.append({**pr, "gateway_inflight": registry.pool.inflight_of(u)})
            if total_cnt == 0:
                status = "unconfigured"
            elif healthy_cnt > 0:
                status = "online"
            else:
                status = "offline"

        entry = {
            "id": sid,
            "title": d["title"],
            "category_id": d.get("category_id") or "custom",
            "category": d["category"],
            "category_sort_order": d.get("category_sort_order", 100),
            "description": d["description"],
            "mode": d["mode"],
            "builtin": d["builtin"],
            "removable": bool(d.get("removable", d["mode"] == "upstream_pool" and sid not in CORE_NON_DELETABLE_SERVICES)),
            "core_required": bool(d.get("core_required", d["mode"] == "native" or sid in CORE_NON_DELETABLE_SERVICES)),
            "visibility_mode": d.get("visibility_mode") or "public",
            "status": status,
            "healthy_nodes": healthy_cnt,
            "total_nodes": total_cnt,
            "rest_base_url": rest_base,
            "internal_rest_base_url": f"{get_platform_internal_url()}/api/open/v1/{sid}",
            "mcp_url": mcp_url,
            "rest_examples": d.get("rest_examples") or [],
            "mcp_tool_names": [t["name"] for t in (d.get("mcp_tools") or [])],
            "expose_as_plugin": bool(d.get("expose_as_plugin", False)),
            "auto_bind_standard": bool(d.get("auto_bind_standard", True)),
            "plugin_item_id": f"open-svc-{sid}" if (d.get("expose_as_plugin") and d.get("urls")) else "",
            "endpoint_count": len(d.get("endpoints") or []),
        }
        if d["mode"] == "upstream_pool":
            entry["adapter"] = d.get("adapter") or ("system_one" if sid == "decision" else "")
            entry["upstream_model"] = d.get("upstream_model") or ""
            if sid == "decision":
                entry["bound_pool_node"] = d.get("bound_pool_node") or ""
        if include_node_details:
            entry["urls"] = d.get("urls") or []
            entry["instances"] = _mask_service_instances(
                d.get("instances") or [{"url": u, "weight": 1} for u in (d.get("urls") or [])]
            )
            entry["url_source"] = d.get("url_source") or "env"
            entry["health_path"] = d.get("health_path") or "/healthz"
            entry["upstream_mcp_path"] = d.get("upstream_mcp_path") or ""
            entry["auth_mode"] = d.get("auth_mode") or "bearer"
            entry["has_auth_token"] = bool(d.get("auth_token"))
            entry["headers"] = _mask_upstream_headers(d.get("headers"))
            entry["query_params"] = dict(d.get("query_params") or {}) if isinstance(d.get("query_params"), dict) else {}
            entry["default_body"] = dict(d.get("default_body") or {}) if isinstance(d.get("default_body"), dict) else {}
            entry["allowed_users"] = list(d.get("allowed_users") or [])
            entry["allowed_user_count"] = len(entry["allowed_users"])
            entry["endpoints"] = list(d.get("endpoints") or [])
            entry["nodes"] = nodes_summary
        items.append(entry)
    return items


_PASSTHROUGH_RESP_HEADERS = (
    "content-range",
    "accept-ranges",
    "content-disposition",
    "cache-control",
)


_CANONICAL_OPEN_SUBPATHS = frozenset(
    {
        "v1/embeddings",
        "embeddings",
        "v1/rerank",
        "rerank",
        "v1/images/generations",
        "v1/images/edits",
        "generations",
        "edits",
        "v1/audio/transcriptions",
        "v1/audio/speech",
        "asr",
        "diarize",
        "tts",
        "v1/ocr",
        "ocr",
        "evaluate",
        "chat/completions",
        "v1/chat/completions",
    }
)


def _set_header_ci(hdrs: dict[str, str], key: str, value: str) -> None:
    """大小写无关覆盖 HTTP Header，杜绝同时发送 Authorization 与 authorization 重复头。"""
    kl = str(key).lower()
    for existing_k in [k for k in list(hdrs.keys()) if k.lower() == kl and k != key]:
        hdrs.pop(existing_k, None)
    hdrs[key] = value


def _build_pool_target_url(node_url: str, clean_sub: str) -> str:
    """拼接后端节点池 URL：当节点已声明完整非 /v1 自定义路径且子路径为标准默认别名时原样保留精确路径，避免 /v1/v1 重复。"""
    raw_node = str(node_url or "").strip()
    if "?" in raw_node:
        base_part, inline_q = raw_node.split("?", 1)
    else:
        base_part, inline_q = raw_node, ""
    base_part = base_part.rstrip("/")
    sub = str(clean_sub or "").strip().lstrip("/")
    if not sub:
        out = base_part
    else:
        parsed_path = (urllib.parse.urlsplit(base_part).path or "").rstrip("/")
        if parsed_path:
            if parsed_path == f"/{sub}" or parsed_path.endswith(f"/{sub}"):
                out = base_part
            elif sub.startswith("v1/") and parsed_path.endswith("/v1"):
                out = f"{base_part}/{sub[3:]}"
            elif sub in _CANONICAL_OPEN_SUBPATHS and not parsed_path.endswith("/v1"):
                out = base_part
            else:
                out = f"{base_part}/{sub}"
        else:
            out = f"{base_part}/{sub}"
    return f"{out}?{inline_q}" if inline_q else out


async def _forward_to_pool(
    registry: OpenCapabilityRegistry,
    defn: dict,
    subpath: str,
    request: Request | None,
    *,
    caller: dict | None = None,
    default_internal_token: str = "",
    override_json: dict | list | None = None,
    override_files: dict | None = None,
    override_data: dict | None = None,
    override_method: str | None = None,
    override_query: dict[str, str] | None = None,
    override_extra_headers: dict[str, str] | None = None,
    buffer_response: bool = False,
) -> Response:
    """使用共享连接池向后端节点发起双向流式转发（支持 SSE / TTS 音频流 / HTTP 206 Range）。"""
    candidates = registry.pool.order_candidates(defn.get("urls") or [])
    if not candidates:
        return JSONResponse(
            {
                "error": f"公共服务「{defn['title']}」（{defn['id']}）尚未配置后端运行节点，请联系管理员在运营管理台「公共服务与外部接入」挂载服务地址。",
                "code": "service_unconfigured",
            },
            status_code=503,
        )

    method = (override_method or (request.method if request is not None else "POST")).upper()
    fwd_headers: dict[str, str] = {}
    raw_body: bytes | None = None

    if override_files is not None:
        pass
    elif override_json is not None:
        raw_body = json.dumps(override_json, ensure_ascii=False).encode("utf-8")
        _set_header_ci(fwd_headers, "Content-Type", "application/json")
    elif request is not None:
        _skip_req_headers = {
            "host", "cookie", "authorization", "x-api-key", "content-length",
            "connection", "keep-alive", "transfer-encoding", "upgrade",
        }
        for hk, hv in request.headers.items():
            hkl = hk.lower()
            if hkl in _skip_req_headers or hkl.startswith("x-dsh-"):
                continue
            if hkl in ("content-type", "accept", "accept-language", "range") or hkl.startswith("x-"):
                _set_header_ci(fwd_headers, hk, hv)

    if caller:
        caller_actor = str(caller.get("actor") or "").strip()
        caller_source = str(caller.get("source") or "").strip()
        if caller_actor:
            _set_header_ci(
                fwd_headers,
                "X-DSH-Caller",
                caller_actor if caller_actor.isascii() else urllib.parse.quote(caller_actor, safe=":._-@"),
            )
        if caller_source:
            _set_header_ci(
                fwd_headers,
                "X-DSH-Source",
                caller_source if caller_source.isascii() else urllib.parse.quote(caller_source, safe=":._-@"),
            )

    pool_headers = defn.get("headers") if isinstance(defn.get("headers"), dict) else {}
    for pk, pv in pool_headers.items():
        if str(pk).strip():
            _set_header_ci(fwd_headers, str(pk).strip(), str(pv))
    if isinstance(override_extra_headers, dict):
        for ek, ev in override_extra_headers.items():
            if str(ek).strip() and str(ek).strip().lower() not in {"authorization", "cookie", "host"}:
                _set_header_ci(fwd_headers, str(ek).strip(), str(ev))

    tok = defn.get("auth_token") or (default_internal_token if defn["id"] == "doc" else "")
    svc_auth_mode = str(defn.get("auth_mode") or "").strip().lower()
    if svc_auth_mode in ("", "bearer") and tok and not any(k.lower() == "authorization" for k in fwd_headers):
        _set_header_ci(fwd_headers, "Authorization", f"Bearer {tok}")

    default_body = defn.get("default_body") if isinstance(defn.get("default_body"), dict) else {}
    if override_json is not None and isinstance(override_json, dict) and default_body:
        raw_body = json.dumps({**default_body, **override_json}, ensure_ascii=False).encode("utf-8")

    try:
        stream_threshold = int(os.environ.get("DSH_PROXY_STREAM_THRESHOLD_BYTES") or str(4 * 1024 * 1024))
    except ValueError:
        stream_threshold = 4 * 1024 * 1024
    req_cl = -1
    is_chunked = False
    if request is not None:
        raw_cl = (request.headers.get("content-length") or "").strip()
        try:
            req_cl = int(raw_cl) if raw_cl else -1
        except ValueError:
            req_cl = -1
        is_chunked = "chunked" in (request.headers.get("transfer-encoding") or "").lower()

    # 单候选节点或大文件（> 4MB / chunked）直接双向流式透传，严禁把百兆上传缓冲进 RAM；多候选小请求缓存以支持故障重试
    stream_req_body = (
        request is not None
        and override_json is None
        and override_files is None
        and not default_body
        and method not in ("GET", "HEAD")
        and (len(candidates) == 1 or req_cl > stream_threshold or is_chunked)
    )
    if not stream_req_body and raw_body is None and override_files is None:
        raw_body = await request.body() if request is not None else b""
    if default_body and raw_body is not None and override_json is None and method in ("POST", "PUT", "PATCH"):
        ctype_now = next((v for k, v in fwd_headers.items() if k.lower() == "content-type"), "").lower()
        if not raw_body or "application/json" in ctype_now:
            try:
                parsed_b = json.loads(raw_body.decode("utf-8")) if raw_body else {}
                if isinstance(parsed_b, dict):
                    raw_body = json.dumps({**default_body, **parsed_b}, ensure_ascii=False).encode("utf-8")
                    if not any(k.lower() == "content-type" for k in fwd_headers):
                        _set_header_ci(fwd_headers, "Content-Type", "application/json")
            except Exception:
                pass

    svc_q = defn.get("query_params") if isinstance(defn.get("query_params"), dict) else {}
    base_q_str = (
        urllib.parse.urlencode(override_query)
        if override_query
        else (request.url.query if request is not None else "")
    )
    if svc_q:
        svc_q_str = urllib.parse.urlencode(svc_q)
        query_str = f"{svc_q_str}&{base_q_str}" if base_q_str else svc_q_str
    else:
        query_str = base_q_str
    clean_sub = subpath.lstrip("/")
    cli = get_shared_async_client()
    should_buffer = buffer_response or (request is None)
    last_err = ""
    inst_key_map = {
        str(inst.get("url") or "").strip().rstrip("/"): str(inst.get("api_key") or "").strip()
        for inst in (defn.get("instances") or [])
        if isinstance(inst, dict) and str(inst.get("api_key") or "").strip()
    }

    for node_url in candidates:
        target = _build_pool_target_url(node_url, clean_sub)
        if query_str and (svc_q or override_query or (override_json is None and override_files is None)):
            sep = "&" if "?" in target else "?"
            target = f"{target}{sep}{query_str}"
        hop_headers = dict(fwd_headers)
        inst_key = inst_key_map.get(node_url.rstrip("/"), "")
        if inst_key and svc_auth_mode in ("", "bearer"):
            _set_header_ci(hop_headers, "Authorization", f"Bearer {inst_key}")
        registry.pool.acquire(node_url)
        released = False
        active_resp = None
        try:
            if override_files is not None:
                req_obj = cli.build_request(
                    method,
                    target,
                    files=override_files,
                    data=override_data or {},
                    headers=hop_headers,
                )
            elif stream_req_body and request is not None:
                req_obj = cli.build_request(
                    method,
                    target,
                    content=request.stream(),
                    headers=hop_headers,
                )
            else:
                req_obj = cli.build_request(
                    method,
                    target,
                    content=raw_body or b"",
                    headers=hop_headers,
                )

            resp = await cli.send(req_obj, stream=True)
            active_resp = resp
            if resp.status_code in (502, 503, 504) and len(candidates) > 1 and not stream_req_body:
                active_resp = None
                await resp.aclose()
                registry.pool.release(node_url, failed=True)
                released = True
                last_err = f"upstream {node_url} returned {resp.status_code}"
                continue

            out_headers = {}
            for hk in _PASSTHROUGH_RESP_HEADERS:
                if hk in resp.headers:
                    out_headers[hk] = resp.headers[hk]
            media_type = resp.headers.get("content-type", "application/json")
            if "event-stream" in media_type.lower():
                out_headers.setdefault("Cache-Control", "no-cache")
                out_headers.setdefault("X-Accel-Buffering", "no")

            if should_buffer:
                body_bytes = await resp.aread()
                active_resp = None
                await resp.aclose()
                registry.pool.release(node_url, failed=False)
                released = True
                return Response(
                    content=body_bytes,
                    status_code=resp.status_code,
                    media_type=media_type,
                    headers=out_headers,
                )

            chosen_node = node_url
            handed_resp = resp
            active_resp = None

            async def _stream_upstream(_resp=handed_resp, _chosen=chosen_node):
                stream_failed = False
                try:
                    async for chunk in _resp.aiter_bytes():
                        yield chunk
                except httpx.HTTPError:
                    stream_failed = True
                finally:
                    await _resp.aclose()
                    registry.pool.release(_chosen, failed=stream_failed)

            released = True  # 由 _stream_upstream.finally 负责释放
            return StreamingResponse(
                _stream_upstream(),
                status_code=handed_resp.status_code,
                media_type=media_type,
                headers=out_headers,
            )
        except httpx.HTTPError as exc:
            if active_resp is not None:
                try:
                    await active_resp.aclose()
                except Exception:
                    pass
                active_resp = None
            if not released:
                registry.pool.release(node_url, failed=True)
                released = True
            last_err = f"{node_url}: {exc}"
            if stream_req_body:
                break
            continue
        except BaseException:
            if active_resp is not None:
                try:
                    await active_resp.aclose()
                except Exception:
                    pass
            if not released:
                registry.pool.release(node_url, failed=True)
            raise

    return JSONResponse(
        {"error": f"公共服务「{defn['title']}」后端节点池暂不可达：{last_err}", "code": "upstream_unavailable"},
        status_code=502,
    )


def _validate_decision_questions(questions: Any) -> dict[str, dict]:
    if not isinstance(questions, dict) or not questions:
        raise ValueError("questions 必须为非空对象（{question_key: {type: 'noul'|'choice'|'score', ...}}）")
    cleaned: dict[str, dict] = {}
    for k, q in questions.items():
        q_key = str(k or "").strip()
        if not q_key or not isinstance(q, dict):
            raise ValueError(f"问题定义 '{k}' 格式非法")
        q_type = str(q.get("type") or "").strip().lower()
        if q_type not in ("noul", "choice", "score"):
            raise ValueError(f"问题 '{q_key}' 的 type 仅支持 noul、choice 或 score（当前：{q_type}）")
        q_copy = dict(q)
        if q_type == "choice":
            choices = q.get("choices")
            criteria = q.get("criteria")
            if isinstance(choices, list) and len(choices) >= 1:
                pass
            elif isinstance(criteria, dict) and len(criteria) >= 1:
                q_copy["choices"] = [str(ck) for ck in criteria.keys()]
            elif isinstance(criteria, list) and len(criteria) >= 1:
                q_copy["choices"] = [str(cv) for cv in criteria]
            else:
                raise ValueError(f"choice 类型问题 '{q_key}' 必须提供非空 criteria 字典或 choices 数组")
        cleaned[q_key] = q_copy
    return cleaned


async def _evaluate_decision_pool(
    registry: OpenCapabilityRegistry,
    defn: dict,
    *,
    state: Any,
    questions: dict[str, dict],
    timeout_sec: float = 30.0,
) -> tuple[int, dict]:
    """执行 System-One 快速决策：支持 system_one 原样转发与 openai_structured JSON Schema 自动编译。"""
    candidates = registry.pool.order_candidates(defn.get("urls") or [])
    if not candidates:
        return 503, {
            "error": f"公共服务「{defn['title']}」（decision）尚未配置后端运行节点，请联系管理员在运营管理台挂载服务地址。",
            "code": "service_unconfigured",
        }

    adapter = str(defn.get("adapter") or "system_one").strip().lower()
    svc_auth_mode = str(defn.get("auth_mode") or "").strip().lower()
    svc_q = defn.get("query_params") if isinstance(defn.get("query_params"), dict) else {}
    default_body = defn.get("default_body") if isinstance(defn.get("default_body"), dict) else {}
    headers: dict[str, str] = {"Content-Type": "application/json"}
    for pk, pv in (defn.get("headers") or {}).items():
        if str(pk).strip():
            _set_header_ci(headers, str(pk).strip(), str(pv))
    tok = str(defn.get("auth_token") or "").strip()
    if svc_auth_mode in ("", "bearer") and tok and not any(k.lower() == "authorization" for k in headers):
        _set_header_ci(headers, "Authorization", f"Bearer {tok}")

    cli = get_shared_async_client()
    last_err = ""
    inst_key_map = {
        str(inst.get("url") or "").strip().rstrip("/"): str(inst.get("api_key") or "").strip()
        for inst in (defn.get("instances") or [])
        if isinstance(inst, dict) and str(inst.get("api_key") or "").strip()
    }

    if adapter == "openai_structured":
        props: dict[str, Any] = {}
        req_keys: list[str] = []
        prompt_lines = ["请严格根据输入 state 对以下问题逐一给出快速结构化判断，仅输出合法 JSON："]
        for qk, qspec in questions.items():
            req_keys.append(qk)
            qt = str(qspec.get("type") or "").lower()
            inst = str(qspec.get("instructions") or qk)
            if qt == "noul":
                props[qk] = {"type": "number", "description": f"{inst} (0.0 到 1.0 之间的是概率)"}
                prompt_lines.append(f"- {qk} (noul 0.0~1.0): {inst}")
            elif qt == "choice":
                ch_list = [str(c) for c in (qspec.get("choices") or [])]
                props[qk] = {"type": "string", "enum": ch_list, "description": inst}
                prompt_lines.append(f"- {qk} (choice {ch_list}): {inst}")
            else:
                props[qk] = {"type": "number", "description": inst}
                prompt_lines.append(f"- {qk} (score): {inst}")

        schema_obj = {
            "type": "object",
            "properties": props,
            "required": req_keys,
            "additionalProperties": False,
        }
        state_str = state if isinstance(state, str) else json.dumps(state, ensure_ascii=False)
        oai_payload: dict[str, Any] = {
            "model": str(defn.get("upstream_model") or "default"),
            "temperature": 0.0,
            "messages": [
                {"role": "system", "content": "\n".join(prompt_lines)},
                {"role": "user", "content": f"state:\n{state_str}"},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "system_one_decision",
                    "strict": True,
                    "schema": schema_obj,
                },
            },
        }
        if default_body:
            for bk, bv in default_body.items():
                if bk not in ("model", "messages", "stream") and bk not in oai_payload:
                    oai_payload[bk] = bv
        for node_url in candidates:
            base = node_url.rstrip("/")
            node_headers = dict(headers)
            inst_key = inst_key_map.get(base, "")
            if inst_key and svc_auth_mode in ("", "bearer"):
                _set_header_ci(node_headers, "Authorization", f"Bearer {inst_key}")
            elif svc_auth_mode in ("", "bearer") and not any(k.lower() == "authorization" for k in node_headers):
                auto_tok = _internal_model_gateway_token_for_url(node_url)
                if auto_tok:
                    _set_header_ci(node_headers, "Authorization", f"Bearer {auto_tok}")
            base_path = (urllib.parse.urlsplit(base).path or "").rstrip("/")
            if is_exact_custom_llm_endpoint(base) or base_path.endswith("/chat/completions"):
                ep_urls = [base]
            elif base_path.endswith("/v1"):
                ep_urls = [f"{base}/chat/completions"]
            else:
                ep_urls = [f"{base}/v1/chat/completions", f"{base}/chat/completions"]
            if svc_q:
                ep_urls = [append_query_params(ep, svc_q) for ep in ep_urls]
            registry.pool.acquire(node_url)
            failed = False
            try:
                resp = None
                for idx, ep in enumerate(ep_urls):
                    attempt_body = dict(oai_payload)
                    resp = await cli.post(ep, json=attempt_body, headers=node_headers, timeout=timeout_sec)
                    if resp.status_code in (400, 422) and isinstance(attempt_body.get("response_format"), dict):
                        attempt_body["response_format"] = {"type": "json_object"}
                        resp = await cli.post(ep, json=attempt_body, headers=node_headers, timeout=timeout_sec)
                    if resp.status_code in (400, 422):
                        attempt_body.pop("response_format", None)
                        attempt_body.pop("reasoning_effort", None)
                        resp = await cli.post(ep, json=attempt_body, headers=node_headers, timeout=timeout_sec)
                    if resp.status_code == 404 and idx + 1 < len(ep_urls):
                        continue
                    break
                assert resp is not None
                if resp.status_code >= 500 and len(candidates) > 1:
                    failed = True
                    last_err = f"HTTP {resp.status_code}"
                    continue
                if resp.status_code >= 400:
                    return 502, {"error": f"决策模型返回异常（HTTP {resp.status_code}）：{resp.text[:200]}"}
                raw_content = (
                    ((resp.json().get("choices") or [{}])[0].get("message") or {}).get("content") or "{}"
                ).strip()
                raw_content = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_content, flags=re.IGNORECASE | re.DOTALL).strip()
                parsed_ans = json.loads(raw_content)
                if not isinstance(parsed_ans, dict):
                    raise ValueError("not dict")
                norm_answers: dict[str, Any] = {}
                for qk, qspec in questions.items():
                    qt = str(qspec.get("type") or "").lower()
                    val = parsed_ans.get(qk)
                    if qt == "noul":
                        fv = max(0.0, min(1.0, float(val if val is not None else 0.0)))
                        norm_answers[qk] = fv
                    elif qt == "choice":
                        ch_list = [str(c) for c in (qspec.get("choices") or [])]
                        sv = str(val or "")
                        norm_answers[qk] = sv if sv in ch_list else (ch_list[0] if ch_list else "")
                    else:
                        norm_answers[qk] = float(val if val is not None else 0.0)
                return 200, {"ok": True, "adapter": "openai_structured", "answers": norm_answers}
            except Exception as exc:
                failed = True
                last_err = f"{node_url}: {exc}"
                continue
            finally:
                registry.pool.release(node_url, failed=failed)
        return 502, {"error": f"decision 服务节点池不可达：{last_err}", "code": "upstream_unavailable"}

    # 默认 adapter == "system_one"：100% 遵循 Jev / Von 原生 /v1/systemone 结构化概率判别契约
    s1_body: dict[str, Any] = {"state": state, "questions": questions}
    if str(defn.get("upstream_model") or "").strip():
        s1_body["model"] = str(defn.get("upstream_model") or "").strip()
    if default_body:
        for bk, bv in default_body.items():
            if bk not in ("state", "questions") and bk not in s1_body:
                s1_body[bk] = bv
    for node_url in candidates:
        base = node_url.rstrip("/")
        parsed_path = (urllib.parse.urlsplit(base).path or "").rstrip("/")
        if parsed_path:
            # 管理员已填写完整接口路径（如 http://jev:8090/v1/systemone 或 /evaluate），严格原样 POST 不再拼接
            ep_urls = [base]
        else:
            ep_urls = [f"{base}/evaluate", f"{base}/v1/systemone"]
        if svc_q:
            ep_urls = [append_query_params(ep, svc_q) for ep in ep_urls]
        node_headers = dict(headers)
        inst_key = inst_key_map.get(base, "")
        if inst_key and svc_auth_mode in ("", "bearer"):
            _set_header_ci(node_headers, "Authorization", f"Bearer {inst_key}")
        registry.pool.acquire(node_url)
        failed = False
        t_eval0 = time.monotonic()
        try:
            resp = None
            hit_ep = ep_urls[0]
            for idx, ep in enumerate(ep_urls):
                hit_ep = ep
                resp = await cli.post(ep, json=s1_body, headers=node_headers, timeout=timeout_sec)
                if resp.status_code == 404 and idx + 1 < len(ep_urls):
                    continue
                break
            assert resp is not None
            ms_eval = int((time.monotonic() - t_eval0) * 1000)
            if resp.status_code in (502, 503, 504) and len(candidates) > 1:
                failed = True
                last_err = f"HTTP {resp.status_code}"
                continue
            if resp.status_code >= 400:
                return resp.status_code, {"error": f"System-One 决策上游返回 HTTP {resp.status_code}：{resp.text[:200]}"}
            data = resp.json()
            if isinstance(data, dict):
                if "answers" not in data:
                    data = {"ok": True, "adapter": "system_one", "hit_url": hit_ep, "ms": ms_eval, "answers": data}
                else:
                    data.setdefault("ok", True)
                    data.setdefault("adapter", "system_one")
                    data.setdefault("hit_url", hit_ep)
                    data.setdefault("ms", ms_eval)
                return 200, data
            return 200, {"ok": True, "adapter": "system_one", "hit_url": hit_ep, "ms": ms_eval, "answers": data}
        except Exception as exc:
            failed = True
            last_err = f"{node_url}: {exc}"
            continue
        finally:
            registry.pool.release(node_url, failed=failed)
    return 502, {"error": f"decision 服务节点池暂不可达：{last_err}", "code": "upstream_unavailable"}


def _validate_safe_library_path(raw_path: str | None, *, allow_empty: bool = True) -> tuple[str | None, JSONResponse | None]:
    """严格拦截个人资料库路径穿越及 .dsh / .sgcc-sso-state / .trash 等隐藏系统目录。"""
    s = str(raw_path or "").strip().replace("\\", "/").lstrip("/")
    if not s:
        if allow_empty:
            return "", None
        return None, JSONResponse({"error": "缺少文件路径参数 path"}, status_code=400)
    if "\x00" in s:
        return None, JSONResponse({"error": "非法的路径字符", "code": "invalid_path"}, status_code=400)
    parts = [p.strip() for p in s.split("/") if p.strip() and p.strip() != "."]
    for p in parts:
        low_p = p.lower()
        if p == ".." or low_p in (".dsh", ".sgcc-sso-state", ".trash") or p.startswith("."):
            return None, JSONResponse(
                {
                    "error": f"安全限制：禁止通过开放网关访问隐藏或受保护的系统目录（{p}）",
                    "code": "hidden_path_denied",
                },
                status_code=403,
            )
    return "/".join(parts), None


def register_open_gateway_routes(
    app: FastAPI,
    prefix: str,
    *,
    engine,
    registry: OpenCapabilityRegistry,
    automation_keys: AutomationKeyStore,
    services: ServiceStore,
    audit,
    identify: Callable[[Request], tuple[str | None, str | None]],
    require_admin: Callable[[Request], tuple[str | None, Any]],
    roles_of: Callable[[str], list[str]],
    service_token: str,
    public_origin: str,
    llm_gateway_url_fn: Callable[[], str],
    llm_gateway_key_fn: Callable[[], str] = lambda: os.environ.get("LITELLM_MASTER_KEY", ""),
    primary_model_fn: Callable[[], str] = lambda: "",
    model_tiers_snapshot_fn: Callable[[], dict] = lambda: {},
    resolve_exact_tier_nodes_fn: Callable[[str], list[dict]] | None = None,
    resolve_exact_model_node_fn: Callable[[str], dict | None] | None = None,
    automation_trigger_fn: Callable[[Request, dict, str], Any] = lambda *a: None,
    catalog=None,
    library=None,
    hub_api_url: str = "",
) -> None:
    """挂载 /api/open/v1/* 统一开放公共能力网关、分类管理与拨测路由。"""
    cap_bindings = CapabilityBindingStore(engine)
    _EXACT_LLM_ROUTER.reset()

    def _resolve_bound_service_target(slot_id: str, default_sid: str, default_path: str) -> tuple[dict | None, dict | None, str]:
        b = cap_bindings.get_binding(slot_id)
        if b and b.get("customized") and str(b.get("target_type") or "service") == "service":
            raw_sid = str(b.get("service_id") or "").strip().lower()
            target_defn = registry.get_definition(raw_sid) if raw_sid else None
        else:
            raw_sid = str((b or {}).get("service_id") or default_sid).strip().lower() or default_sid
            target_defn = registry.get_definition(raw_sid) or registry.get_definition(default_sid)
        if b and "path" in b:
            raw_p = str(b.get("path") or "").strip()
            if raw_p == "" and b.get("customized"):
                target_path = ""
            else:
                target_path = raw_p or default_path
        else:
            target_path = default_path
        if target_path and not target_path.startswith("/"):
            target_path = "/" + target_path
        return b, target_defn, target_path

    async def _build_exact_node_dispatch_fn(node_id: str) -> tuple[Any, dict | None]:
        nid = str(node_id or "").strip()
        if not nid:
            return None, None

        def _load_node_ctx():
            node_obj = None
            if resolve_exact_model_node_fn is not None:
                try:
                    node_obj = resolve_exact_model_node_fn(nid)
                except Exception:
                    node_obj = None
            if node_obj is None:
                raw_n = registry._lookup_model_pool_node(nid)
                if isinstance(raw_n, dict):
                    raw_ep = str(raw_n.get("endpoint_url") or raw_n.get("base_url") or "").strip()
                    eps = raw_n.get("endpoints") if isinstance(raw_n.get("endpoints"), list) else ([{"url": raw_ep, "weight": int(raw_n.get("weight") or 1)}] if raw_ep else [])
                    node_obj = {
                        "id": nid,
                        "name": str(raw_n.get("name") or nid),
                        "upstream": str(raw_n.get("upstream") or nid).strip(),
                        "protocol": str(raw_n.get("protocol") or "openai").strip().lower(),
                        "endpoints": [e for e in eps if isinstance(e, dict) and e.get("url")],
                        "headers": dict(raw_n.get("headers") or {}) if isinstance(raw_n.get("headers"), dict) else {},
                        "query_params": dict(raw_n.get("query_params") or {}) if isinstance(raw_n.get("query_params"), dict) else {},
                        "auth_mode": normalize_auth_mode(
                            raw_n.get("auth_mode"),
                            has_api_key=bool(raw_n.get("api_key")),
                            has_headers=bool(raw_n.get("headers")),
                            has_query=bool(raw_n.get("query_params")),
                        ),
                        "api_key": str(raw_n.get("api_key") or "").strip(),
                        "weight": int(raw_n.get("weight") or 1),
                        "default_body": dict(raw_n.get("default_body") or {}) if isinstance(raw_n.get("default_body"), dict) else {},
                    }
            if not isinstance(node_obj, dict) or not (node_obj.get("endpoints") or []):
                return None, None
            return node_obj, load_gateway_resilience(engine)

        node_obj, resilience_cfg = await asyncio.to_thread(_load_node_ctx)
        if not node_obj:
            return None, None

        async def _dispatch(payload_obj: dict[str, Any]) -> dict[str, Any]:
            return await dispatch_exact_tier_sync(
                tier_id=f"node:{nid}",
                base_req=payload_obj,
                tier_def=None,
                bound_nodes=[node_obj],
                resilience_cfg=resilience_cfg,
                has_fallback_tier=False,
                client=get_shared_async_client(),
                router=_EXACT_LLM_ROUTER,
            )

        return _dispatch, node_obj

    async def _build_direct_service_chat_dispatch_fn(defn: dict) -> tuple[Any, str]:
        """将配置了 openai_chat_vision / openai_chat_image 适配器的独立 HTTP 服务池封装为统一 Chat 精确直连调度器。"""
        instances = defn.get("instances") or [{"url": u, "weight": 1} for u in (defn.get("urls") or [])]
        eps = [
            {
                "url": str(inst.get("url") or "").strip(),
                "weight": max(1, int(inst.get("weight") or 1)),
                "api_key": str(inst.get("api_key") or "").strip(),
            }
            for inst in instances
            if isinstance(inst, dict) and str(inst.get("url") or "").strip()
        ]
        if not eps:
            return None, ""
        up_model = str(defn.get("upstream_model") or defn.get("id") or "default").strip()
        svc_node = {
            "id": f"svc:{defn['id']}",
            "upstream": up_model,
            "protocol": "openai",
            "endpoints": eps,
            "headers": dict(defn.get("headers") or {}) if isinstance(defn.get("headers"), dict) else {},
            "query_params": dict(defn.get("query_params") or {}) if isinstance(defn.get("query_params"), dict) else {},
            "auth_mode": normalize_auth_mode(
                defn.get("auth_mode"),
                has_api_key=bool(defn.get("auth_token") or any(e.get("api_key") for e in eps)),
                has_headers=bool(defn.get("headers")),
                has_query=bool(defn.get("query_params")),
            ),
            "api_key": str(defn.get("auth_token") or "").strip(),
            "weight": 1,
            "default_body": dict(defn.get("default_body") or {}) if isinstance(defn.get("default_body"), dict) else {},
        }
        resilience_cfg = await asyncio.to_thread(load_gateway_resilience, engine)

        async def _dispatch(payload_obj: dict[str, Any]) -> dict[str, Any]:
            return await dispatch_exact_tier_sync(
                tier_id=f"svc:{defn['id']}",
                base_req=payload_obj,
                tier_def=None,
                bound_nodes=[svc_node],
                resilience_cfg=resilience_cfg,
                has_fallback_tier=False,
                client=get_shared_async_client(),
                router=_EXACT_LLM_ROUTER,
            )

        return _dispatch, up_model

    async def _build_exact_vision_dispatch_fn(tier_id: str):
        if resolve_exact_tier_nodes_fn is None:
            return None

        def _load_vision_ctx():
            try:
                nodes = resolve_exact_tier_nodes_fn(tier_id) or []
            except Exception:
                return None, None, None
            if not tier_has_exact_custom_llm_endpoint(nodes):
                return None, None, None
            snap = model_tiers_snapshot_fn() or {}
            t_def = next(
                (t for t in (snap.get("tiers") or []) if isinstance(t, dict) and str(t.get("id") or "") == tier_id),
                None,
            )
            r_cfg = load_gateway_resilience(engine)
            return nodes, t_def, r_cfg

        raw_nodes, tier_def, resilience_cfg = await asyncio.to_thread(_load_vision_ctx)
        if not raw_nodes:
            return None

        async def _dispatch(payload_obj: dict[str, Any]) -> dict[str, Any]:
            return await dispatch_exact_tier_sync(
                tier_id=tier_id,
                base_req=payload_obj,
                tier_def=tier_def,
                bound_nodes=raw_nodes,
                resilience_cfg=resilience_cfg,
                has_fallback_tier=False,
                client=get_shared_async_client(),
                router=_EXACT_LLM_ROUTER,
            )

        return _dispatch

    def _authenticate_caller(request: Request, required_scope: str | None) -> tuple[dict | None, JSONResponse | None]:
        x_key = (request.headers.get("x-api-key") or "").strip()
        auth = (request.headers.get("authorization") or "").strip()
        auth_low = auth.lower()
        bearer = ""
        token_scheme_val = ""
        if x_key:
            bearer = x_key
        elif auth_low.startswith("bearer "):
            bearer = auth[7:].strip()
        elif auth_low.startswith("token "):
            token_scheme_val = auth[6:].strip()

        def _try_service_or_master(tok_val: str) -> tuple[dict | None, JSONResponse | None, bool]:
            if not tok_val:
                return None, None, False
            if service_token and hmac.compare_digest(tok_val, service_token):
                return {"actor": "service:platform", "source": "master_token", "scopes": ["*"], "privileged_idp": True, "is_admin": True}, None, True
            svc_name = services.verify_token(tok_val)
            if svc_name:
                dynamic_ids = {d["id"] for d in registry.list_definitions() if d["id"] != "automation"}
                allowed = {"agent", "idp", "doc", "vision", "speech", "image", "image_edit", "embedding", "rerank", "llm", "decision", "directory", "library", "collab"} | dynamic_ids
                if required_scope and required_scope not in allowed:
                    return None, JSONResponse(
                        {"error": f"场景服务令牌未授权访问 '{required_scope}' 能力域", "code": "scope_denied"},
                        status_code=403,
                    ), True
                return {"actor": f"service:{svc_name}", "source": "scenario_service", "scopes": sorted(allowed), "privileged_idp": True, "is_admin": False}, None, True
            return None, None, False

        if token_scheme_val:
            svc_caller, svc_err, matched_svc = _try_service_or_master(token_scheme_val)
            if matched_svc:
                return svc_caller, svc_err

        if bearer:
            svc_caller, svc_err, matched_svc = _try_service_or_master(bearer)
            if matched_svc:
                return svc_caller, svc_err

            matched = automation_keys.verify_and_touch(bearer, service_id=required_scope or "catalog")
            if matched is None:
                return None, JSONResponse({"error": "无效或已吊销的接入密钥（Bearer ak-...）"}, status_code=401)
            if matched.get("_rate_limited_reason"):
                return None, JSONResponse(
                    {"error": matched["_rate_limited_reason"], "code": "rate_limited"},
                    status_code=429,
                )
            if required_scope and not AutomationKeyStore.allows_scope(matched, required_scope):
                return None, JSONResponse(
                    {
                        "error": f"当前接入密钥「{matched['name']}」未开通 '{required_scope}' 服务权限（已授权：{','.join(matched.get('scopes') or [])}）",
                        "code": "scope_denied",
                    },
                    status_code=403,
                )
            return {
                "actor": f"key:{matched['name']}",
                "source": "api_key",
                "scopes": matched.get("scopes") or [],
                "subjects": matched.get("subjects") or ["*"],
                "api_key_view": matched,
                "privileged_idp": True,
                "is_admin": False,
            }, None

        user, src = identify(request)
        if user:
            is_adm = "platform-admin" in roles_of(user)
            dynamic_ids = {d["id"] for d in registry.list_definitions() if d["id"] != "automation"}
            allowed_user_scopes = {"agent", "doc", "vision", "speech", "image", "image_edit", "embedding", "rerank", "llm", "idp", "decision", "directory", "library", "collab"} | dynamic_ids
            if required_scope and required_scope not in allowed_user_scopes:
                return None, JSONResponse(
                    {"error": f"个人工作台会话不允许跨账号调用 '{required_scope}' 服务", "code": "scope_denied"},
                    status_code=403,
                )
            return {
                "actor": user,
                "source": src or "instance",
                "scopes": sorted(allowed_user_scopes),
                "privileged_idp": is_adm,
                "is_admin": is_adm,
            }, None

        return None, JSONResponse(
            {"error": "需要提供有效的接入密钥（Authorization: Bearer ak-...）或平台登录身份"},
            status_code=401,
        )

    def _is_llm_admin_caller(caller: dict) -> bool:
        if caller.get("kind") == "admin" or bool(caller.get("is_admin")):
            return True
        src = str(caller.get("source") or "")
        if src == "master_token":
            return True
        if src in ("browser", "instance"):
            return "platform-admin" in roles_of(str(caller.get("actor") or ""))
        return False

    def _public_llm_models_payload(snap: dict, *, is_admin: bool) -> dict:
        tiers = snap.get("tiers") if isinstance(snap.get("tiers"), list) else []
        visible_tiers = tiers if is_admin else [t for t in tiers if isinstance(t, dict) and t.get("enabled", True)]
        now_epoch = int(time.time())
        openai_models = [
            {
                "id": t.get("id"),
                "object": "model",
                "created": now_epoch,
                "owned_by": "dsh-model-gateway",
                "description": t.get("name", ""),
            }
            for t in visible_tiers
            if isinstance(t, dict) and t.get("id")
        ]
        if is_admin:
            return {
                "ok": True,
                "object": "list",
                "data": openai_models,
                "default_logic_model": snap.get("default_model") or "dsh-fast",
                "primary_logic_model": "dsh-default",
                "primary_pool_model": primary_model_fn(),
                "internal_openai_base_url": llm_gateway_url_fn(),
                **snap,
            }
        safe_tiers = [
            {
                k: v
                for k, v in t.items()
                if k not in ("nodes", "endpoints", "extra_body", "pool_ids", "pool_id")
            }
            for t in visible_tiers
            if isinstance(t, dict)
        ]
        return {
            "ok": True,
            "object": "list",
            "data": openai_models,
            "default_logic_model": snap.get("default_model") or "dsh-fast",
            "primary_logic_model": "dsh-default",
            "default_model": snap.get("default_model") or "dsh-fast",
            "fast_mode_ptc_default": snap.get("fast_mode_ptc_default"),
            "auto_thinking_upgrade": snap.get("auto_thinking_upgrade"),
            "tiers": safe_tiers,
        }

    def _check_service_user_acl(defn: dict, caller: dict) -> JSONResponse | None:
        if defn.get("builtin") or str(defn.get("visibility_mode") or "public") != "assigned":
            return None
        src = str(caller.get("source") or "")
        if src in ("master_token", "scenario_service"):
            return None
        allowed_set = set(defn.get("allowed_users") or [])
        if src == "api_key":
            subj = caller.get("subjects") or ["*"]
            if "*" in subj or any(s in allowed_set for s in subj):
                return None
            return JSONResponse(
                {
                    "error": f"当前接入密钥未被授权访问按人受限的外部服务「{defn['title']}」（{defn['id']}）",
                    "code": "service_access_denied",
                },
                status_code=403,
            )
        actor = str(caller.get("actor") or "").strip()
        if caller.get("kind") == "admin":
            return None
        if actor in allowed_set:
            return None
        return JSONResponse(
            {
                "error": f"当前账号 '{actor}' 未获外部服务「{defn['title']}」（{defn['id']}）的调用授权，请联系管理员在「运营管理台 → 服务与模型 → HTTP 服务与基础引擎」开通权限。",
                "code": "service_access_denied",
            },
            status_code=403,
        )

    def _record_open_audit(
        caller: dict,
        service_id: str,
        op: str,
        ok: bool = True,
        *,
        target_user: str = "",
    ) -> None:
        actor_str = str(caller.get("actor") or "anonymous")
        src_str = str(caller.get("source") or "")
        clean_target = str(target_user or "").strip()
        if audit is not None:
            try:
                audit.record(
                    actor_str,
                    "open_api_call",
                    f"{service_id}:{op}",
                    {
                        "source": src_str,
                        "service": service_id,
                        "operation": op,
                        "ok": ok,
                        **({"target_user": clean_target} if clean_target and clean_target != actor_str else {}),
                    },
                )
            except Exception:
                logger.exception(
                    "开放网关审计落库失败 (actor=%s, service=%s, op=%s)",
                    actor_str,
                    service_id,
                    op,
                )
                raise
        if ok:
            usage_user = ""
            if src_str in ("browser", "instance"):
                usage_user = actor_str
            elif src_str == "api_key" and clean_target:
                usage_user = clean_target
            if usage_user:
                try:
                    record_usage_daily(
                        engine,
                        item_kind="open_service",
                        item_id=service_id,
                        username=usage_user,
                    )
                except Exception:
                    logger.exception(
                        "开放网关 usage_daily 统计写入失败 (user=%s, service=%s, op=%s)",
                        usage_user,
                        service_id,
                        op,
                    )

    def _schedule_open_audit(
        caller: dict,
        service_id: str,
        op: str,
        ok: bool = True,
        *,
        target_user: str = "",
    ) -> None:
        """非阻塞后台审计落库：流式/代理路由绝不阻塞事件循环或 SSE 首包发送，有界队列防任务堆积。"""
        if len(_AUDIT_BG_TASKS) >= _AUDIT_BG_MAX_PENDING:
            logger.warning(
                "开放网关后台审计队列已达上限 (%d)，跳过落库 (service=%s, op=%s)",
                _AUDIT_BG_MAX_PENDING,
                service_id,
                op,
            )
            return

        async def _run_bg() -> None:
            try:
                await asyncio.to_thread(
                    _record_open_audit,
                    caller,
                    service_id,
                    op,
                    ok,
                    target_user=target_user,
                )
            except Exception:
                logger.exception(
                    "开放网关后台审计任务异常 (service=%s, op=%s)",
                    service_id,
                    op,
                )

        try:
            task = asyncio.create_task(_run_bg())
        except RuntimeError:
            try:
                _record_open_audit(caller, service_id, op, ok, target_user=target_user)
            except Exception:
                pass
            return
        _AUDIT_BG_TASKS.add(task)
        task.add_done_callback(_AUDIT_BG_TASKS.discard)

    async def _json_with_audit(
        content: Any,
        caller: dict,
        service_id: str,
        op: str,
        *,
        status_code: int = 200,
        ok: bool = True,
        target_user: str = "",
        headers: dict[str, str] | None = None,
    ) -> JSONResponse:
        """在工作线程完成审计落库后再返回 JSONResponse（零阻塞事件循环，且在 Starlette 0.41/1.x 全版本严格 Fail-Loud）。"""
        await asyncio.to_thread(
            _record_open_audit,
            caller,
            service_id,
            op,
            ok,
            target_user=target_user,
        )
        return JSONResponse(content, status_code=status_code, headers=headers)

    async def open_catalog(request: Request):
        caller, err = await asyncio.to_thread(_authenticate_caller, request, None)
        if err is not None:
            return err
        assert caller is not None
        snap = await build_catalog_snapshot_async(
            registry,
            public_origin=public_origin,
            include_node_details=False,
            default_internal_token=service_token,
        )
        all_defs = await asyncio.to_thread(registry.list_definitions)
        defs_by_id = {d["id"]: d for d in all_defs}
        caller_scopes = set(caller.get("scopes") or [])
        for item in snap:
            scope_ok = ("*" in caller_scopes) or (item["id"] in caller_scopes)
            defn_item = defs_by_id.get(item["id"])
            acl_ok = (await asyncio.to_thread(_check_service_user_acl, defn_item, caller)) is None if defn_item else True
            item["authorized"] = bool(scope_ok and acl_ok)
        cats = await asyncio.to_thread(registry.list_categories)
        return {
            "ok": True,
            "caller": {"actor": caller["actor"], "source": caller["source"], "scopes": sorted(caller_scopes)},
            "combo_mcp_url": f"{public_origin.rstrip('/')}/services/platform/api/open/v1/mcp?services=doc,idp,decision",
            "categories": cats,
            "services": snap,
        }

    def _idp_directory_payload(privileged: bool) -> dict:
        snap = directory_snapshot(engine)
        if privileged:
            return snap
        redacted_users = [
            {k: v for k, v in u.items() if k not in ("mobile", "email", "employ_no")}
            for u in (snap.get("users") or [])
        ]
        return {**snap, "users": redacted_users}

    def _resolve_target_user_with_subjects(
        caller: dict, requested_username: Any
    ) -> tuple[str, JSONResponse | None]:
        req_u = str(requested_username or "").strip()
        src = str(caller.get("source") or "")
        actor = str(caller.get("actor") or "")
        can_cross_user = src in ("master_token", "api_key", "scenario_service")
        if src in ("browser", "instance") and not req_u:
            return actor, None
        if not can_cross_user:
            if req_u and req_u != actor:
                return "", JSONResponse(
                    {
                        "error": "个人会话仅允许操作本人工作空间与会话；跨账号调用请使用授权的 ak-* 接入密钥",
                        "code": "cross_user_denied",
                    },
                    status_code=403,
                )
            return actor, None
        if not req_u:
            return "", JSONResponse(
                {"error": "使用外部密钥或服务令牌调用时必须指定目标员工账号 username"},
                status_code=400,
            )
        if src == "api_key":
            ak_view = caller.get("api_key_view")
            if not AutomationKeyStore.allows_subject(ak_view, req_u):
                return "", JSONResponse(
                    {
                        "error": f"当前接入密钥未被授权代理访问账号 '{req_u}'（超出 subjects 人员边界）",
                        "code": "subject_denied",
                    },
                    status_code=403,
                )
        return req_u, None

    async def _call_domain_mcp_tool(caller: dict, tool_name: str, args: dict) -> dict:
        if tool_name in {
            "doc_convert",
            "doc_extract",
            "doc_archive_list",
            "doc_archive_extract",
            "doc_pdf_watermark",
            "doc_pdf_manipulate",
            "doc_word_clean",
        }:
            defn = await asyncio.to_thread(registry.get_definition, "doc")
            assert defn is not None
            route_map = {
                "doc_convert": "/v1/convert",
                "doc_extract": "/v1/extract",
                "doc_archive_list": "/v1/archive/list",
                "doc_archive_extract": "/v1/archive/extract",
                "doc_pdf_watermark": "/v1/pdf/watermark",
                "doc_pdf_manipulate": "/v1/pdf/manipulate",
                "doc_word_clean": "/v1/word/clean",
            }
            payload = {**args, "response_mode": "json"}
            resp = await _forward_to_pool(
                registry,
                defn,
                route_map[tool_name],
                request=None,
                caller=caller,
                default_internal_token=service_token,
                override_json=payload,
                override_method="POST",
                buffer_response=True,
            )
            _schedule_open_audit(caller, "doc", f"mcp:{tool_name}", ok=resp.status_code < 400)
            txt = resp.body.decode("utf-8", errors="replace")
            return {"content": [{"type": "text", "text": txt}], "isError": resp.status_code >= 400}

        if tool_name == "decision_evaluate":
            defn = await asyncio.to_thread(registry.get_definition, "decision")
            assert defn is not None
            try:
                qs = _validate_decision_questions(args.get("questions"))
            except ValueError as exc:
                return {"content": [{"type": "text", "text": json.dumps({"error": str(exc)}, ensure_ascii=False)}], "isError": True}
            code, res_obj = await _evaluate_decision_pool(registry, defn, state=args.get("state"), questions=qs)
            _schedule_open_audit(caller, "decision", "mcp:decision_evaluate", ok=code < 400)
            return {"content": [{"type": "text", "text": json.dumps(res_obj, ensure_ascii=False)}], "isError": code >= 400}

        if tool_name == "idp_list_orgs":
            snap = await asyncio.to_thread(_idp_directory_payload, bool(caller.get("privileged_idp")))
            kw = str(args.get("keyword") or "").strip().lower()
            orgs = snap.get("orgs") or []
            if kw:
                orgs = [o for o in orgs if kw in json.dumps(o, ensure_ascii=False).lower()]
            _schedule_open_audit(caller, "idp", "mcp:idp_list_orgs")
            return {"content": [{"type": "text", "text": json.dumps({"orgs": orgs}, ensure_ascii=False)}], "isError": False}

        if tool_name == "idp_search_users":
            snap = await asyncio.to_thread(_idp_directory_payload, bool(caller.get("privileged_idp")))
            kw = str(args.get("keyword") or "").strip().lower()
            limit = max(1, min(200, int(args.get("limit") or 50)))
            users = snap.get("users") or []
            if kw:
                users = [u for u in users if kw in json.dumps(u, ensure_ascii=False).lower()]
            _schedule_open_audit(caller, "idp", "mcp:idp_search_users")
            return {"content": [{"type": "text", "text": json.dumps({"users": users[:limit]}, ensure_ascii=False)}], "isError": False}

        if tool_name == "llm_list_models":
            info = await asyncio.to_thread(model_tiers_snapshot_fn)
            is_adm_llm = await asyncio.to_thread(_is_llm_admin_caller, caller)
            pub_info = _public_llm_models_payload(info, is_admin=is_adm_llm)
            _schedule_open_audit(caller, "llm", "mcp:llm_list_models")
            return {"content": [{"type": "text", "text": json.dumps(pub_info, ensure_ascii=False)}], "isError": False}

        if tool_name in {"kb_list_spaces", "kb_search"}:
            from app.kb_bridge import list_merged_kb_spaces_for_user, search_merged_kb_for_user

            src = str(caller.get("source") or "")
            target_u = ""
            if src in ("browser", "instance") or args.get("username"):
                resolved_u, u_err = _resolve_target_user_with_subjects(caller, args.get("username"))
                if u_err is not None:
                    return {"content": [{"type": "text", "text": u_err.body.decode("utf-8", errors="replace")}], "isError": True}
                target_u = resolved_u
            if tool_name == "kb_list_spaces":
                sps = await asyncio.to_thread(
                    list_merged_kb_spaces_for_user,
                    engine,
                    target_u,
                    refresh=bool(args.get("refresh", False)),
                )
                _schedule_open_audit(caller, "kb", "mcp:kb_list_spaces", target_user=target_u)
                return {"content": [{"type": "text", "text": json.dumps({"ok": True, "spaces": sps}, ensure_ascii=False)}], "isError": False}
            q_kb = str(args.get("query") or "").strip()
            if not q_kb:
                return {"content": [{"type": "text", "text": json.dumps({"error": "query 不能为空"}, ensure_ascii=False)}], "isError": True}
            sp_ids = args.get("space_ids") if isinstance(args.get("space_ids"), list) else None
            hits_kb = await asyncio.to_thread(
                search_merged_kb_for_user,
                engine,
                target_u,
                q_kb,
                space_ids=sp_ids,
                top_k=int(args.get("top_k") or 10),
            )
            _schedule_open_audit(caller, "kb", "mcp:kb_search", target_user=target_u)
            return {"content": [{"type": "text", "text": json.dumps({"ok": True, "query": q_kb, "hits": hits_kb}, ensure_ascii=False)}], "isError": False}

        if tool_name == "agent_chat":
            res = await _execute_agent_chat(None, args, caller)
            if isinstance(res, JSONResponse):
                txt = res.body.decode("utf-8", errors="replace")
                return {"content": [{"type": "text", "text": txt}], "isError": res.status_code >= 400}
            return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}], "isError": False}

        if tool_name == "agent_list_sessions":
            target_u, u_err = _resolve_target_user_with_subjects(caller, args.get("username"))
            if u_err is not None:
                return {"content": [{"type": "text", "text": u_err.body.decode("utf-8", errors="replace")}], "isError": True}
            lim = max(1, min(100, int(args.get("limit") or 30)))
            pid = str(args.get("preset_id") or "").strip()
            sessions = await asyncio.to_thread(
                audit.list_sessions, actor=target_u, preset_id=pid, limit=lim
            )
            _schedule_open_audit(caller, "agent", "mcp:agent_list_sessions", target_user=target_u)
            return {"content": [{"type": "text", "text": json.dumps({"username": target_u, "sessions": sessions}, ensure_ascii=False)}], "isError": False}

        if tool_name == "agent_get_session_messages":
            target_u, u_err = _resolve_target_user_with_subjects(caller, args.get("username"))
            if u_err is not None:
                return {"content": [{"type": "text", "text": u_err.body.decode("utf-8", errors="replace")}], "isError": True}
            sid_arg = str(args.get("session_id") or "").strip()
            if not sid_arg:
                return {"content": [{"type": "text", "text": json.dumps({"error": "缺少 session_id"}, ensure_ascii=False)}], "isError": True}
            msg_payload = await asyncio.to_thread(_build_session_messages_payload, target_u, sid_arg)
            if not msg_payload.get("found", False):
                _schedule_open_audit(caller, "agent", "mcp:agent_get_session_messages", ok=False, target_user=target_u)
                return {
                    "content": [{"type": "text", "text": json.dumps({"error": "会话不存在或无权访问", "code": "session_not_found"}, ensure_ascii=False)}],
                    "isError": True,
                }
            msg_payload.pop("found", None)
            _schedule_open_audit(caller, "agent", "mcp:agent_get_session_messages", target_user=target_u)
            return {"content": [{"type": "text", "text": json.dumps(msg_payload, ensure_ascii=False)}], "isError": False}

        if tool_name == "automation_trigger":
            if caller.get("source") == "api_key":
                target_u = str(args.get("username") or "").strip()
                if target_u and not AutomationKeyStore.allows_subject(caller.get("api_key_view"), target_u):
                    return {
                        "content": [{"type": "text", "text": json.dumps({"error": f"超出密钥允许的人员边界: {target_u}", "code": "subject_denied"}, ensure_ascii=False)}],
                        "isError": True,
                    }
            res = await automation_trigger_fn(None, args, str(caller["actor"]))  # type: ignore[arg-type]
            if isinstance(res, JSONResponse):
                txt = res.body.decode("utf-8", errors="replace")
                return {"content": [{"type": "text", "text": txt}], "isError": res.status_code >= 400}
            return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}], "isError": False}

        if tool_name == "vision_ocr":
            fname = str(args.get("filename") or "image.png").strip() or "image.png"
            try:
                file_bytes = await asyncio.to_thread(base64.b64decode, str(args.get("content_base64") or ""), validate=False)
            except Exception as exc:
                return {"content": [{"type": "text", "text": f"content_base64 解码失败: {exc}"}], "isError": True}
            mime = mimetypes.guess_type(fname)[0] or "image/png"
            b, eff_defn, up_path = await asyncio.to_thread(
                _resolve_bound_service_target, "vision_ocr", "vision", "/v1/ocr"
            )
            ttype = str((b or {}).get("target_type") or "service").strip().lower()
            if ttype == "model_node":
                node_id = str((b or {}).get("model_node_id") or "").strip()
                node_dispatch_fn, node_obj = await _build_exact_node_dispatch_fn(node_id)
                if node_dispatch_fn is None or node_obj is None:
                    return {
                        "content": [{"type": "text", "text": json.dumps({"ok": False, "error": f"视觉 OCR 绑定的模型池节点 '{node_id}' 不存在或未配置地址"}, ensure_ascii=False)}],
                        "isError": True,
                    }
                up_model = str(node_obj.get("upstream") or node_id)
                code, res_payload = await execute_vision_ocr_via_model_tier(
                    client=get_shared_async_client(),
                    llm_gateway_url=llm_gateway_url_fn(),
                    llm_gateway_key=llm_gateway_key_fn(),
                    model_tier=up_model,
                    filename=fname,
                    file_bytes=file_bytes,
                    mime_type=mime,
                    prompt=str(args.get("prompt") or (b or {}).get("prompt") or ""),
                    exact_dispatch_fn=node_dispatch_fn,
                    provider_label=f"model_node:{node_id}",
                )
                _schedule_open_audit(caller, "vision", f"mcp:vision_ocr:model_node:{node_id}", ok=code < 400)
                return {
                    "content": [{"type": "text", "text": json.dumps(res_payload, ensure_ascii=False)}],
                    "isError": code >= 400,
                }
            if ttype == "model_tier":
                vision_tier_id = str((b or {}).get("model_tier") or "dsh-fast")
                exact_vis_fn = await _build_exact_vision_dispatch_fn(vision_tier_id)
                code, res_payload = await execute_vision_ocr_via_model_tier(
                    client=get_shared_async_client(),
                    llm_gateway_url=llm_gateway_url_fn(),
                    llm_gateway_key=llm_gateway_key_fn(),
                    model_tier=vision_tier_id,
                    filename=fname,
                    file_bytes=file_bytes,
                    mime_type=mime,
                    prompt=str(args.get("prompt") or (b or {}).get("prompt") or ""),
                    exact_dispatch_fn=exact_vis_fn,
                )
                _schedule_open_audit(caller, "vision", "mcp:vision_ocr:model_tier", ok=code < 400)
                return {
                    "content": [{"type": "text", "text": json.dumps(res_payload, ensure_ascii=False)}],
                    "isError": code >= 400,
                }
            if eff_defn is None:
                return {
                    "content": [{"type": "text", "text": json.dumps({"ok": False, "error": "视觉 OCR 服务尚未配置或未绑定", "code": "service_unconfigured"}, ensure_ascii=False)}],
                    "isError": True,
                }
            if str(eff_defn.get("adapter") or "").strip().lower() == "openai_chat_vision":
                svc_dispatch_fn, up_model = await _build_direct_service_chat_dispatch_fn(eff_defn)
                if svc_dispatch_fn is None:
                    return {
                        "content": [{"type": "text", "text": json.dumps({"ok": False, "error": f"视觉 OCR 服务「{eff_defn['title']}」未配置实例地址"}, ensure_ascii=False)}],
                        "isError": True,
                    }
                code, res_payload = await execute_vision_ocr_via_model_tier(
                    client=get_shared_async_client(),
                    llm_gateway_url=llm_gateway_url_fn(),
                    llm_gateway_key=llm_gateway_key_fn(),
                    model_tier=up_model,
                    filename=fname,
                    file_bytes=file_bytes,
                    mime_type=mime,
                    prompt=str(args.get("prompt") or (b or {}).get("prompt") or ""),
                    exact_dispatch_fn=svc_dispatch_fn,
                    provider_label=f"service:{eff_defn['id']}",
                )
                _schedule_open_audit(caller, eff_defn["id"], "mcp:vision_ocr:chat_adapter", ok=code < 400)
                return {
                    "content": [{"type": "text", "text": json.dumps(res_payload, ensure_ascii=False)}],
                    "isError": code >= 400,
                }
            resp = await _forward_to_pool(
                registry,
                eff_defn,
                up_path,
                request=None,
                caller=caller,
                override_files={"file": (fname, file_bytes, mime)},
                override_method=str((b or {}).get("method") or "POST"),
                buffer_response=True,
            )
            _schedule_open_audit(caller, eff_defn["id"], "mcp:vision_ocr", ok=resp.status_code < 400)
            body_txt = resp.body.decode("utf-8", errors="replace")
            if resp.status_code < 400 and b and b.get("response_text_field"):
                try:
                    parsed_obj = json.loads(body_txt)
                    extracted = extract_json_path(parsed_obj, b["response_text_field"])
                    if isinstance(parsed_obj, dict) and extracted != parsed_obj and "text" not in parsed_obj:
                        parsed_obj["text"] = extracted
                        body_txt = json.dumps(parsed_obj, ensure_ascii=False)
                except Exception:
                    pass
            return {"content": [{"type": "text", "text": body_txt}], "isError": resp.status_code >= 400}

        if tool_name == "image_gen":
            prompt_str = str(args.get("prompt") or "").strip()
            if not prompt_str:
                return {"content": [{"type": "text", "text": json.dumps({"ok": False, "error": "缺少绘图提示词 prompt"}, ensure_ascii=False)}], "isError": True}
            img_b64 = str(args.get("image_base64") or "").strip()
            img_bytes = b""
            if img_b64:
                try:
                    img_bytes = await asyncio.to_thread(base64.b64decode, img_b64, validate=False)
                except Exception as exc:
                    return {"content": [{"type": "text", "text": f"image_base64 解码失败: {exc}"}], "isError": True}
            img_url = str(args.get("image_url") or "").strip()
            img_mime = str(args.get("image_mime") or "image/png").strip() or "image/png"
            b_img, eff_img_defn, up_img_path = await asyncio.to_thread(
                _resolve_bound_service_target, "image_gen", "image", "/v1/images/generations"
            )
            img_ttype = str((b_img or {}).get("target_type") or "service").strip().lower()
            extra_opts = {
                k: args[k]
                for k in ("width", "height", "num_inference_steps", "guidance_scale")
                if args.get(k) is not None
            }
            if img_ttype in ("model_node", "model_tier") or (
                eff_img_defn is not None and str(eff_img_defn.get("adapter") or "").strip().lower() == "openai_chat_image"
            ):
                if img_ttype == "model_node":
                    nid = str((b_img or {}).get("model_node_id") or "").strip()
                    disp_fn, node_obj = await _build_exact_node_dispatch_fn(nid)
                    if disp_fn is None or node_obj is None:
                        return {
                            "content": [{"type": "text", "text": json.dumps({"ok": False, "error": f"生图绑定的模型池节点 '{nid}' 不存在或未配置地址"}, ensure_ascii=False)}],
                            "isError": True,
                        }
                    model_id = str(node_obj.get("upstream") or nid)
                    prov_lbl = f"model_node:{nid}"
                    merged_def_body = {**(node_obj.get("default_body") or {}), **((b_img or {}).get("default_body") or {})}
                elif img_ttype == "model_tier":
                    tid = str((b_img or {}).get("model_tier") or "dsh-fast")
                    disp_fn = await _build_exact_vision_dispatch_fn(tid)
                    model_id = tid
                    prov_lbl = f"model_tier:{tid}"
                    merged_def_body = dict((b_img or {}).get("default_body") or {})
                else:
                    assert eff_img_defn is not None
                    disp_fn, model_id = await _build_direct_service_chat_dispatch_fn(eff_img_defn)
                    if disp_fn is None:
                        return {
                            "content": [{"type": "text", "text": json.dumps({"ok": False, "error": f"生图服务「{eff_img_defn['title']}」未配置实例地址"}, ensure_ascii=False)}],
                            "isError": True,
                        }
                    prov_lbl = f"service:{eff_img_defn['id']}"
                    merged_def_body = {**(eff_img_defn.get("default_body") or {}), **((b_img or {}).get("default_body") or {})}
                code_i, payload_i = await execute_image_gen_via_chat_model(
                    client=get_shared_async_client(),
                    llm_gateway_url=llm_gateway_url_fn(),
                    llm_gateway_key=llm_gateway_key_fn(),
                    model_name=model_id,
                    prompt=prompt_str,
                    input_image_bytes=img_bytes or None,
                    input_image_mime=img_mime,
                    input_image_url=img_url,
                    extra_body_defaults=merged_def_body,
                    extra_body_overrides=extra_opts,
                    exact_dispatch_fn=disp_fn,
                    provider_label=prov_lbl,
                )
                _schedule_open_audit(caller, "image", f"mcp:image_gen:{prov_lbl}", ok=code_i < 400)
                return {"content": [{"type": "text", "text": json.dumps(payload_i, ensure_ascii=False)}], "isError": code_i >= 400}
            if eff_img_defn is None:
                return {
                    "content": [{"type": "text", "text": json.dumps({"ok": False, "error": "文生图/图生图服务尚未配置或未绑定", "code": "service_unconfigured"}, ensure_ascii=False)}],
                    "isError": True,
                }
            resp = await _forward_to_pool(
                registry,
                eff_img_defn,
                up_img_path,
                request=None,
                caller=caller,
                override_json=args,
                override_method="POST",
                buffer_response=True,
            )
            _schedule_open_audit(caller, eff_img_defn["id"], "mcp:image_gen", ok=resp.status_code < 400)
            return {"content": [{"type": "text", "text": resp.body.decode("utf-8", errors="replace")}], "isError": resp.status_code >= 400}

        if tool_name == "speech_asr":
            fname = str(args.get("filename") or "audio.wav").strip() or "audio.wav"
            try:
                audio_bytes = await asyncio.to_thread(base64.b64decode, str(args.get("content_base64") or ""), validate=False)
            except Exception as exc:
                return {"content": [{"type": "text", "text": f"content_base64 解码失败: {exc}"}], "isError": True}
            mime = mimetypes.guess_type(fname)[0] or "application/octet-stream"
            want_diarize = bool(args.get("diarize")) if args.get("diarize") is not None else False
            slot_key = "speech_diarize" if want_diarize else "speech_asr"
            b, eff_defn, up_path = await asyncio.to_thread(
                _resolve_bound_service_target, slot_key, "speech", "/v1/audio/transcriptions"
            )
            if eff_defn is None:
                return {
                    "content": [{"type": "text", "text": json.dumps({"ok": False, "error": "语音转写服务尚未配置或未绑定", "code": "service_unconfigured"}, ensure_ascii=False)}],
                    "isError": True,
                }
            form_data: dict[str, str] = {}
            if args.get("language"):
                form_data["language"] = str(args["language"])
            if args.get("diarize") is not None:
                form_data["diarize"] = "true" if want_diarize else "false"
            if args.get("response_format"):
                form_data["response_format"] = str(args["response_format"])
            resp = await _forward_to_pool(
                registry,
                eff_defn,
                up_path,
                request=None,
                caller=caller,
                override_files={"file": (fname, audio_bytes, mime)},
                override_data=form_data,
                override_method=str((b or {}).get("method") or "POST"),
                buffer_response=True,
            )
            _schedule_open_audit(caller, eff_defn["id"], "mcp:speech_asr", ok=resp.status_code < 400)
            return {"content": [{"type": "text", "text": resp.body.decode("utf-8", errors="replace")}], "isError": resp.status_code >= 400}

        if tool_name == "speech_tts":
            b_tts, eff_tts_defn, up_tts_path = await asyncio.to_thread(
                _resolve_bound_service_target, "speech_tts", "speech", "/v1/audio/speech"
            )
            if eff_tts_defn is None:
                return {
                    "content": [{"type": "text", "text": json.dumps({"ok": False, "error": "语音合成（TTS）服务尚未配置或未绑定", "code": "service_unconfigured"}, ensure_ascii=False)}],
                    "isError": True,
                }
            resp = await _forward_to_pool(
                registry,
                eff_tts_defn,
                up_tts_path,
                request=None,
                caller=caller,
                override_json=args,
                override_method=str((b_tts or {}).get("method") or "POST"),
                buffer_response=True,
            )
            _schedule_open_audit(caller, eff_tts_defn["id"], "mcp:speech_tts", ok=resp.status_code < 400)
            if resp.status_code < 400 and not (resp.headers.get("content-type") or "").startswith("application/json"):
                b64_audio = base64.b64encode(resp.body).decode("ascii")
                return {
                    "content": [{"type": "text", "text": json.dumps({"ok": True, "audio_base64": b64_audio, "content_type": resp.headers.get("content-type", "audio/mpeg")})}],
                    "isError": False,
                }
            return {"content": [{"type": "text", "text": resp.body.decode("utf-8", errors="replace")}], "isError": resp.status_code >= 400}

        if "__" in tool_name:
            sid_prefix = tool_name.split("__", 1)[0].strip().lower()
            all_defs = await asyncio.to_thread(registry.list_definitions)
            matched_defn = next(
                (d for d in all_defs if d["id"] == sid_prefix or sanitize_operation_id(d["id"]) == sid_prefix),
                None,
            )
            if matched_defn is not None:
                acl_err = await asyncio.to_thread(_check_service_user_acl, matched_defn, caller)
                if acl_err is not None:
                    return {
                        "content": [{"type": "text", "text": acl_err.body.decode("utf-8", errors="replace")}],
                        "isError": True,
                    }
                eps = matched_defn.get("endpoints") or []
                compiled_tools = compile_endpoints_to_mcp_tools(matched_defn["id"], matched_defn["title"], eps)
                ep_meta = next((t.get("_endpoint") for t in compiled_tools if t["name"] == tool_name), None)
                try:
                    inv_method, inv_path, inv_query, inv_hdrs, inv_json = build_endpoint_invocation_from_args(
                        matched_defn["id"],
                        eps,
                        tool_name,
                        args if isinstance(args, dict) else {},
                    )
                except LookupError as exc:
                    raise ValueError(str(exc)) from exc
                resp = await _forward_to_pool(
                    registry,
                    matched_defn,
                    inv_path,
                    request=None,
                    caller=caller,
                    override_method=inv_method,
                    override_query=inv_query,
                    override_extra_headers=inv_hdrs,
                    override_json=inv_json,
                    default_internal_token=service_token if matched_defn["id"] == "doc" else "",
                    buffer_response=True,
                )
                _schedule_open_audit(caller, matched_defn["id"], f"mcp:{tool_name}", ok=resp.status_code < 400)
                resp_txt = resp.body.decode("utf-8", errors="replace")
                if resp.status_code < 400 and isinstance(ep_meta, dict) and ep_meta.get("response_extract_path"):
                    try:
                        parsed_json = json.loads(resp_txt)
                        extracted_val = extract_json_path(parsed_json, ep_meta["response_extract_path"])
                        resp_txt = (
                            extracted_val
                            if isinstance(extracted_val, str)
                            else json.dumps(extracted_val, ensure_ascii=False)
                        )
                    except Exception:
                        pass
                return {"content": [{"type": "text", "text": resp_txt}], "isError": resp.status_code >= 400}

        raise ValueError(f"unsupported tool: {tool_name}")

    async def open_combo_mcp(request: Request):
        raw_svcs = str(request.query_params.get("services") or "doc").strip()
        req_ids = [s.strip().lower() for s in raw_svcs.split(",") if s.strip()]
        if not req_ids:
            req_ids = ["doc"]
        caller = None
        tools: list[dict] = []
        for sid in dict.fromkeys(req_ids):
            defn = await asyncio.to_thread(registry.get_definition, sid)
            if defn is None:
                return JSONResponse({"error": f"未知的公共能力服务：{sid}"}, status_code=404)
            c, err = await asyncio.to_thread(_authenticate_caller, request, sid)
            if err is not None:
                return err
            assert c is not None
            acl_err = await asyncio.to_thread(_check_service_user_acl, defn, c)
            if acl_err is not None:
                return acl_err
            caller = c
            tools.extend(defn.get("mcp_tools") or [])
        assert caller is not None
        return await dispatch_mcp_jsonrpc(
            request,
            server_name=f"dsh-open-{'-'.join(req_ids[:4])}",
            tools=tools,
            call_handler=lambda tname, targs: _call_domain_mcp_tool(caller, tname, targs),
        )

    async def open_service_mcp(service_id: str, request: Request):
        sid = str(service_id or "").strip().lower()
        defn = await asyncio.to_thread(registry.get_definition, sid)
        if defn is None:
            return JSONResponse({"error": f"未知的公共能力服务：{sid}"}, status_code=404)
        caller, err = await asyncio.to_thread(_authenticate_caller, request, sid)
        if err is not None:
            return err
        assert caller is not None
        acl_err = await asyncio.to_thread(_check_service_user_acl, defn, caller)
        if acl_err is not None:
            _schedule_open_audit(caller, sid, "mcp:proxy", ok=False)
            return acl_err
        if not defn["builtin"] and defn.get("upstream_mcp_path"):
            resp = await _forward_to_pool(registry, defn, defn["upstream_mcp_path"], request, caller=caller)
            _schedule_open_audit(caller, sid, "mcp:proxy", ok=resp.status_code < 400)
            return resp
        return await dispatch_mcp_jsonrpc(
            request,
            server_name=f"dsh-open-{sid}",
            tools=defn.get("mcp_tools") or [],
            call_handler=lambda tname, targs: _call_domain_mcp_tool(caller, tname, targs),
        )

    def _build_session_messages_payload(target_user: str, session_id: str) -> dict:
        events = audit.list(actor=target_user, session_id=session_id, order="asc", limit=500)
        messages: list[dict] = []
        deliverables: list[str] = []
        preset_id = ""
        for ev in events:
            if not preset_id and ev.get("preset_id"):
                preset_id = str(ev["preset_id"])
            act = str(ev.get("action") or "")
            det = ev.get("detail") if isinstance(ev.get("detail"), dict) else {}
            if act == "user_input":
                txt = str(det.get("text") or det.get("prompt") or ev.get("target") or "").strip()
                if txt:
                    messages.append(
                        {
                            "role": "user",
                            "content": txt,
                            "turn": ev.get("turn"),
                            "at": ev.get("at", ""),
                        }
                    )
            elif act == "assistant_step":
                txt = str(det.get("text") or det.get("reply") or ev.get("target") or "").strip()
                if txt:
                    messages.append(
                        {
                            "role": "assistant",
                            "content": txt,
                            "turn": ev.get("turn"),
                            "step": ev.get("step"),
                            "at": ev.get("at", ""),
                        }
                    )
            elif act in ("tool_call", "mcp_call", "command"):
                messages.append(
                    {
                        "role": "tool",
                        "tool_name": ev.get("tool_name") or act,
                        "target": ev.get("target", ""),
                        "duration_ms": ev.get("duration_ms"),
                        "is_error": bool(ev.get("is_error")),
                        "at": ev.get("at", ""),
                    }
                )
            if act == "file_write":
                fpath = str(ev.get("target") or det.get("path") or "").strip()
                if fpath and fpath not in deliverables:
                    deliverables.append(fpath)
        return {
            "ok": True,
            "found": bool(events),
            "username": target_user,
            "session_id": session_id,
            "preset_id": preset_id or "standard",
            "messages": messages,
            "deliverables": deliverables,
        }

    def _verify_user_preset_authorized(target_user: str, preset_id: str) -> JSONResponse | None:
        pid = str(preset_id or "").strip()
        if not pid or pid == "standard" or catalog is None:
            return None
        # 允许本人自建活跃工坊数字员工（custom-<slug>）
        if pid.startswith("custom-"):
            slug = pid[len("custom-") :]
            ws = catalog.get_workshop_by_slug(target_user, "preset", slug)
            if ws and ws.get("status") == "active":
                return None
        matched_row = None
        for crow in catalog.list_all(category="preset"):
            sp = crow.get("spec") or {}
            cand_pid = str(sp.get("presetId") or "").strip()
            if crow["item"] in (pid, f"preset-{pid}") or cand_pid == pid:
                matched_row = crow
                break
        if matched_row is not None and not catalog.is_user_authorized(matched_row, target_user):
            return JSONResponse(
                {
                    "error": f"目标账号 '{target_user}' 未获数字员工 '{pid}' 的使用授权",
                    "code": "preset_unauthorized",
                },
                status_code=403,
            )
        return None

    async def _execute_agent_chat(request: Request | None, body: dict, caller: dict):
        target_u, u_err = _resolve_target_user_with_subjects(caller, body.get("username"))
        if u_err is not None:
            return u_err
        raw_msg = str(body.get("message") if "message" in body else body.get("prompt") or "").strip()
        session_id = str(body.get("session_id") or "").strip()
        preset_id = str(body.get("preset_id") or "").strip()
        if not raw_msg and not session_id:
            return JSONResponse({"error": "请提供对话内容 message（或续跑会话标识 session_id）"}, status_code=400)

        p_err = await asyncio.to_thread(_verify_user_preset_authorized, target_u, preset_id)
        if p_err is not None:
            return p_err

        raw_files = body.get("files")
        safe_files: list[str] = []
        if isinstance(raw_files, list):
            for item in raw_files[:20]:
                rel, f_err = _validate_safe_library_path(str(item or ""), allow_empty=True)
                if f_err is None and rel:
                    safe_files.append(rel[:240])
        effective_prompt = raw_msg
        if safe_files:
            refs = "、".join(f"`{p}`" for p in safe_files)
            effective_prompt = f"{raw_msg}\n\n[关联个人工作空间文件：{refs}]".strip()

        raw_timeout = body.get("timeout_sec", 180)
        try:
            timeout_sec = max(15, min(600, int(180 if raw_timeout is None or raw_timeout == "" else raw_timeout)))
        except (TypeError, ValueError):
            return JSONResponse({"error": "timeout_sec 必须为 15~600 之间的整数"}, status_code=400)
        trig_body = {
            "username": target_u,
            "prompt": effective_prompt,
            "preset_id": preset_id,
            "session_id": session_id,
            "wait": True,
            "timeout_sec": timeout_sec,
        }
        trig_res = await automation_trigger_fn(request, trig_body, str(caller.get("actor") or "agent_api"))
        if isinstance(trig_res, JSONResponse):
            _schedule_open_audit(caller, "agent", "chat", ok=False, target_user=target_u)
            return trig_res
        resolved_sid = str((trig_res or {}).get("session_id") or session_id or "")
        task_info = (trig_res or {}).get("task") if isinstance((trig_res or {}).get("task"), dict) else {}
        raw_output = str((task_info or {}).get("output") or "").strip()
        lossless_reply = str((task_info or {}).get("reply") or "").strip()
        lossless_deliv = (task_info or {}).get("deliverables")

        hist = (
            await asyncio.to_thread(_build_session_messages_payload, target_u, resolved_sid)
            if resolved_sid and (not lossless_reply or not isinstance(lossless_deliv, list))
            else {"messages": [], "deliverables": []}
        )
        assistant_msgs = [m["content"] for m in (hist.get("messages") or []) if m.get("role") == "assistant" and m.get("content")]
        # 优先使用 guardian dsh headless --json 无损提取的完整 final 回复正文（零 2200 字截断）
        reply_text = lossless_reply or (assistant_msgs[-1] if assistant_msgs else raw_output)
        merged_deliverables: list[str] = []
        for dp in [*(lossless_deliv if isinstance(lossless_deliv, list) else []), *(hist.get("deliverables") or [])]:
            s_dp = str(dp or "").strip()
            if s_dp and s_dp not in merged_deliverables:
                merged_deliverables.append(s_dp)

        _schedule_open_audit(caller, "agent", "chat", ok=bool((trig_res or {}).get("ok", True)), target_user=target_u)
        return {
            "ok": bool((trig_res or {}).get("ok", True)) and (task_info.get("ok", True) is not False),
            "id": f"agentchat-{int(time.time() * 1000)}",
            "object": "agent.chat.completion",
            "username": target_u,
            "preset_id": preset_id or "standard",
            "session_id": resolved_sid or None,
            "spawned": bool((trig_res or {}).get("spawned", False)),
            "status": str((task_info or {}).get("status") or "completed"),
            "reply": reply_text,
            "deliverables": merged_deliverables,
            "raw_output": raw_output[-8000:] if raw_output else "",
        }

    def _create_async_job_row(job_id: str, username: str, preset_id: str, session_id: str) -> None:
        registry.ensure()
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO agent_async_jobs"
                    " (job_id, username, session_id, preset_id, status, reply, deliverables_json, error, created_at, finished_at)"
                    " VALUES (:jid, :u, :sid, :pid, 'running', '', '[]', '', :cat, '')"
                ),
                {
                    "jid": job_id,
                    "u": username[:128],
                    "sid": session_id[:128],
                    "pid": (preset_id or "standard")[:128],
                    "cat": now_iso(),
                },
            )

    def _finish_async_job_row(
        job_id: str,
        *,
        status: str,
        session_id: str = "",
        reply: str = "",
        deliverables: list[str] | None = None,
        error: str = "",
    ) -> None:
        registry.ensure()
        with engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE agent_async_jobs SET"
                    " status = :st,"
                    " session_id = CASE WHEN :sid <> '' THEN :sid ELSE session_id END,"
                    " reply = :rp,"
                    " deliverables_json = :dl,"
                    " error = :err,"
                    " finished_at = :fat"
                    " WHERE job_id = :jid"
                ),
                {
                    "jid": job_id,
                    "st": status,
                    "sid": str(session_id or "")[:128],
                    "rp": str(reply or ""),
                    "dl": json.dumps(deliverables or [], ensure_ascii=False),
                    "err": scrub_secrets(str(error or ""))[:2000],
                    "fat": now_iso(),
                },
            )

    def _get_async_job_row(job_id: str) -> dict | None:
        registry.ensure()
        with engine.connect() as conn:
            r = conn.execute(
                text("SELECT * FROM agent_async_jobs WHERE job_id = :jid LIMIT 1"),
                {"jid": str(job_id or "").strip()},
            ).first()
        if not r:
            return None
        try:
            deliv = json.loads(r.deliverables_json or "[]")
        except Exception:
            deliv = []
        return {
            "ok": str(r.status) != "failed",
            "job_id": str(r.job_id),
            "username": str(r.username),
            "session_id": str(r.session_id or "") or None,
            "preset_id": str(r.preset_id or "standard"),
            "status": str(r.status),
            "reply": str(r.reply or ""),
            "deliverables": deliv if isinstance(deliv, list) else [],
            "error": str(r.error or ""),
            "created_at": str(r.created_at or ""),
            "finished_at": str(r.finished_at or ""),
        }

    async def _handle_library_open_api(sub: str, request: Request, caller: dict):
        req_u = request.query_params.get("username")
        body_json: dict | None = None
        if request.method == "POST" and "application/json" in (request.headers.get("content-type") or "").lower():
            try:
                parsed = await request.json()
                if isinstance(parsed, dict):
                    body_json = parsed
                    if not req_u and parsed.get("username"):
                        req_u = str(parsed["username"])
            except Exception:
                return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)

        target_u, u_err = _resolve_target_user_with_subjects(caller, req_u)
        if u_err is not None:
            return u_err

        raw_path = (
            request.query_params.get("path")
            or request.query_params.get("rel_path")
            or request.query_params.get("dir")
            or ((body_json or {}).get("path") if body_json else None)
            or ((body_json or {}).get("rel_path") if body_json else None)
            or ((body_json or {}).get("dir") if body_json else None)
            or ""
        )
        safe_path, path_err = _validate_safe_library_path(
            str(raw_path), allow_empty=(sub != "download")
        )
        if path_err is not None:
            return path_err
        assert safe_path is not None

        effective_hub_api = (hub_api_url or os.environ.get("JUPYTERHUB_API_URL") or "").rstrip("/")
        hub_base = resolve_hub_proxy_base(effective_hub_api)
        q_u = urllib.parse.quote(target_u, safe="")

        instance_ready = False
        if effective_hub_api and service_token:
            try:
                cli = get_shared_async_client()
                ur = await cli.get(
                    f"{effective_hub_api}/users/{q_u}",
                    headers={"Authorization": f"token {service_token}"},
                    timeout=5.0,
                )
                if ur.status_code == 200:
                    servers = (ur.json() or {}).get("servers") or {}
                    instance_ready = any(s.get("ready") for s in servers.values())
            except httpx.HTTPError:
                instance_ready = False

        def _matches_lib_prefix(rel_val: Any) -> bool:
            p = str(rel_val or "")
            return p == safe_path or p.startswith(f"{safe_path}/")

        # 只读检索：当实例未运行或优先查库时可直接读取平台 LibraryStore
        if sub == "search" and request.method in ("GET", "POST"):
            q_kw = (
                request.query_params.get("q")
                or request.query_params.get("query")
                or ((body_json or {}).get("q") if body_json else "")
                or ((body_json or {}).get("query") if body_json else "")
                or ""
            ).strip()
            if not instance_ready and library is not None:
                hits = await asyncio.to_thread(library.search_personal, target_u, q_kw, limit=30)
                if safe_path:
                    hits = [h for h in hits if _matches_lib_prefix(h.get("rel_path"))]
                return await _json_with_audit(
                    {"ok": True, "username": target_u, "instance_running": False, "items": hits},
                    caller,
                    "library",
                    "search",
                    target_user=target_u,
                )

        if sub == "list" and request.method == "GET" and not instance_ready and library is not None:
            docs = await asyncio.to_thread(library.search_personal, target_u, "", limit=100)
            if safe_path:
                docs = [d for d in docs if _matches_lib_prefix(d.get("rel_path"))]
            return await _json_with_audit(
                {"ok": True, "username": target_u, "path": safe_path, "instance_running": False, "items": docs},
                caller,
                "library",
                "list",
                target_user=target_u,
            )

        if not instance_ready:
            want_wake = (
                str(request.query_params.get("wake") or ((body_json or {}).get("wake") if body_json else "") or "")
                .strip()
                .lower()
                in ("1", "true", "yes")
            )
            if want_wake:
                wake_res = await automation_trigger_fn(
                    request, {"username": target_u, "wait": False}, str(caller.get("actor") or "library_api")
                )
                if isinstance(wake_res, JSONResponse):
                    return wake_res
                instance_ready = bool((wake_res or {}).get("ready"))
            if not instance_ready:
                return JSONResponse(
                    {
                        "ok": False,
                        "code": "instance_sleeping",
                        "username": target_u,
                        "error": f"目标员工 '{target_u}' 的个人工作台实例当前处于休眠状态，可传 wake=1 按需唤醒后执行上传/下载。",
                    },
                    status_code=409,
                )

        # 同源流式转发至运行中的目标实例 /user/<u_enc>/api/dsh-web-library/*
        instance_map = {
            "list": ("GET", f"{hub_base}/user/{q_u}/api/dsh-web-library/tree"),
            "search": ("GET", f"{hub_base}/user/{q_u}/api/dsh-web-library/search"),
            "upload": ("POST", f"{hub_base}/user/{q_u}/api/dsh-web-library/upload"),
            "download": ("GET", f"{hub_base}/user/{q_u}/api/dsh-web-library/download"),
        }
        if sub not in instance_map:
            return JSONResponse({"error": f"未知的 library 动作：{sub}"}, status_code=404)
        exp_m, inst_url = instance_map[sub]
        if request.method != exp_m and not (sub == "search" and request.method in ("GET", "POST")):
            return JSONResponse({"error": f"动作 {sub} 不支持 {request.method}"}, status_code=405)

        params_dict = {
            k: v
            for k, v in request.query_params.items()
            if k not in ("username", "wake")
        }
        if safe_path and "path" not in params_dict:
            params_dict["path"] = safe_path

        if sub == "search" and body_json is not None:
            q_val = str(body_json.get("q") or body_json.get("query") or "").strip()
            if q_val and "q" not in params_dict:
                params_dict["q"] = q_val
            if body_json.get("limit") is not None and "limit" not in params_dict:
                params_dict["limit"] = str(body_json.get("limit"))

        fwd_hdrs = {"Authorization": f"token {service_token}"}
        for hk in ("content-type", "accept", "range"):
            if hk in request.headers and not (sub == "search" and request.method == "POST" and hk == "content-type"):
                fwd_hdrs[hk] = request.headers[hk]

        cli = get_shared_async_client()
        try:
            ctype_in = (request.headers.get("content-type") or "").lower()
            if sub == "search":
                req_obj = cli.build_request("GET", inst_url, params=params_dict, headers=fwd_hdrs)
            elif sub == "upload" and ctype_in.startswith("multipart/form-data"):
                form = await request.form()
                up_file = form.get("file")
                if up_file is None or not hasattr(up_file, "read"):
                    return JSONResponse({"error": "multipart/form-data 上传缺少 file 字段"}, status_code=400)
                up_name = str(
                    form.get("filename")
                    or params_dict.get("filename")
                    or getattr(up_file, "filename", "")
                    or ""
                ).strip()
                up_parent = str(
                    form.get("parentPath")
                    or form.get("parent_path")
                    or params_dict.get("parentPath")
                    or safe_path
                    or ""
                ).strip()
                if up_parent:
                    up_parent_clean, p_err = _validate_safe_library_path(up_parent, allow_empty=True)
                    if p_err is not None:
                        return p_err
                    assert up_parent_clean is not None
                    params_dict["parentPath"] = up_parent_clean
                if up_name:
                    params_dict["filename"] = up_name
                fwd_hdrs["content-type"] = "application/octet-stream"

                async def _iter_multipart_file():
                    try:
                        while True:
                            chunk = await up_file.read(65536)
                            if not chunk:
                                break
                            yield chunk
                    finally:
                        await up_file.close()

                req_obj = cli.build_request(
                    "POST",
                    inst_url,
                    params=params_dict,
                    content=_iter_multipart_file(),
                    headers=fwd_hdrs,
                )
            elif body_json is not None:
                req_obj = cli.build_request(
                    request.method,
                    inst_url,
                    params=params_dict,
                    json=body_json,
                    headers=fwd_hdrs,
                )
            elif request.method in ("GET", "HEAD"):
                req_obj = cli.build_request(request.method, inst_url, params=params_dict, headers=fwd_hdrs)
            else:
                req_obj = cli.build_request(
                    request.method,
                    inst_url,
                    params=params_dict,
                    content=request.stream(),
                    headers=fwd_hdrs,
                )
            resp = await cli.send(req_obj, stream=True)
        except httpx.HTTPError as exc:
            _schedule_open_audit(caller, "library", sub, ok=False, target_user=target_u)
            return JSONResponse({"error": f"连接目标个人资料库实例失败：{exc}"}, status_code=502)

        try:
            _schedule_open_audit(caller, "library", sub, ok=resp.status_code < 400, target_user=target_u)
            out_hdrs = {hk: resp.headers[hk] for hk in _PASSTHROUGH_RESP_HEADERS if hk in resp.headers}
            mtype = resp.headers.get("content-type", "application/json")

            async def _stream_lib():
                try:
                    async for chunk in resp.aiter_bytes():
                        yield chunk
                finally:
                    await resp.aclose()

            return StreamingResponse(_stream_lib(), status_code=resp.status_code, media_type=mtype, headers=out_hdrs)
        except BaseException:
            await resp.aclose()
            raise

    async def open_service_rest(service_id: str, action_path: str, request: Request):
        sid = str(service_id or "").strip().lower()
        sub = str(action_path or "").strip("/")
        defn = await asyncio.to_thread(registry.get_definition, sid)
        if defn is None and sid not in SLOT_ROUTED_VIRTUAL_SERVICE_IDS:
            return JSONResponse({"error": f"未知的公共能力服务：{sid}"}, status_code=404)
        caller, err = await asyncio.to_thread(_authenticate_caller, request, sid)
        if err is not None:
            return err
        assert caller is not None
        if defn is not None:
            acl_err = await asyncio.to_thread(_check_service_user_acl, defn, caller)
            if acl_err is not None:
                _schedule_open_audit(caller, sid, sub or "root", ok=False)
                return acl_err

        if sid == "agent":
            if sub == "chat":
                if request.method != "POST":
                    return JSONResponse({"error": "Method Not Allowed"}, status_code=405)
                try:
                    body = await request.json()
                except Exception:
                    return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
                if not isinstance(body, dict):
                    return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)

                target_check, u_err = _resolve_target_user_with_subjects(caller, body.get("username"))
                if u_err is not None:
                    return u_err
                p_err = await asyncio.to_thread(
                    _verify_user_preset_authorized, target_check, str(body.get("preset_id") or "")
                )
                if p_err is not None:
                    return p_err

                if bool(body.get("async", False)):
                    raw_msg_chk = str(body.get("message") if "message" in body else body.get("prompt") or "").strip()
                    sid_chk = str(body.get("session_id") or "").strip()
                    if not raw_msg_chk and not sid_chk:
                        return JSONResponse({"error": "请提供对话内容 message（或 session_id）"}, status_code=400)
                    job_id = f"job-{secrets.token_hex(8)}"
                    await asyncio.to_thread(
                        _create_async_job_row,
                        job_id,
                        target_check,
                        str(body.get("preset_id") or "standard"),
                        sid_chk,
                    )

                    async def _bg_run_job():
                        try:
                            outcome = await _execute_agent_chat(None, body, caller)
                            if isinstance(outcome, JSONResponse):
                                err_txt = outcome.body.decode("utf-8", errors="replace")
                                await asyncio.to_thread(
                                    _finish_async_job_row, job_id, status="failed", error=err_txt
                                )
                            else:
                                ok_flag = bool(outcome.get("ok", True))
                                await asyncio.to_thread(
                                    _finish_async_job_row,
                                    job_id,
                                    status="completed" if ok_flag else "failed",
                                    session_id=str(outcome.get("session_id") or ""),
                                    reply=str(outcome.get("reply") or ""),
                                    deliverables=outcome.get("deliverables") or [],
                                    error="" if ok_flag else str(outcome.get("raw_output") or "task_failed"),
                                )
                        except Exception as exc:
                            await asyncio.to_thread(
                                _finish_async_job_row, job_id, status="failed", error=str(exc)
                            )

                    bg_task = asyncio.create_task(_bg_run_job())
                    _BG_AGENT_TASKS.add(bg_task)
                    bg_task.add_done_callback(_BG_AGENT_TASKS.discard)
                    return JSONResponse(
                        {
                            "ok": True,
                            "job_id": job_id,
                            "status": "running",
                            "username": target_check,
                        },
                        status_code=202,
                    )

                if bool(body.get("stream", False)):
                    async def _agent_sse():
                        yield f"event: status\ndata: {json.dumps({'status': 'running', 'username': target_check}, ensure_ascii=False)}\n\n"
                        chat_task = asyncio.create_task(_execute_agent_chat(request, body, caller))
                        try:
                            while True:
                                done, _ = await asyncio.wait({chat_task}, timeout=15.0)
                                if done:
                                    break
                                yield ": keepalive\n\n"
                            outcome = chat_task.result()
                            if isinstance(outcome, JSONResponse):
                                err_txt = outcome.body.decode("utf-8", errors="replace")
                                yield f"event: error\ndata: {err_txt}\n\n"
                            else:
                                yield f"event: message\ndata: {json.dumps(outcome, ensure_ascii=False)}\n\n"
                            yield "event: done\ndata: [DONE]\n\n"
                        finally:
                            if not chat_task.done():
                                chat_task.cancel()

                    return StreamingResponse(
                        _agent_sse(),
                        media_type="text/event-stream",
                        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
                    )
                return await _execute_agent_chat(request, body, caller)

            if sub.startswith("jobs/") and request.method == "GET":
                job_id_val = sub[len("jobs/") :].strip("/")
                job_row = await asyncio.to_thread(_get_async_job_row, job_id_val)
                if job_row is None:
                    return JSONResponse({"error": "异步任务不存在", "code": "job_not_found"}, status_code=404)
                _, u_err = _resolve_target_user_with_subjects(caller, job_row["username"])
                if u_err is not None:
                    return u_err
                return await _json_with_audit(
                    job_row, caller, "agent", "job_status", target_user=job_row["username"]
                )

            if sub == "sessions" and request.method == "GET":
                target_u, u_err = _resolve_target_user_with_subjects(caller, request.query_params.get("username"))
                if u_err is not None:
                    return u_err
                try:
                    lim = max(1, min(100, int(request.query_params.get("limit") or "30")))
                except ValueError:
                    lim = 30
                pid = str(request.query_params.get("preset_id") or "").strip()
                q = str(request.query_params.get("q") or "").strip()
                sessions = await asyncio.to_thread(
                    audit.list_sessions, actor=target_u, preset_id=pid, limit=lim, q=q
                )
                return await _json_with_audit(
                    {"ok": True, "username": target_u, "sessions": sessions},
                    caller,
                    "agent",
                    "sessions",
                    target_user=target_u,
                )

            if sub.startswith("sessions/") and request.method == "GET":
                rest_parts = [p for p in sub.split("/")[1:] if p]
                if len(rest_parts) in (1, 2) and (len(rest_parts) == 1 or rest_parts[1] == "messages"):
                    target_u, u_err = _resolve_target_user_with_subjects(caller, request.query_params.get("username"))
                    if u_err is not None:
                        return u_err
                    sid_val = rest_parts[0]
                    payload = await asyncio.to_thread(_build_session_messages_payload, target_u, sid_val)
                    if not payload.get("found", False):
                        return await _json_with_audit(
                            {"error": "会话不存在或无权访问", "code": "session_not_found"},
                            caller,
                            "agent",
                            "session_messages",
                            status_code=404,
                            ok=False,
                            target_user=target_u,
                        )
                    payload.pop("found", None)
                    return await _json_with_audit(
                        payload,
                        caller,
                        "agent",
                        "session_messages",
                        target_user=target_u,
                    )

            return JSONResponse({"error": f"未知的 agent 接口路径：{sub}"}, status_code=404)

        if sid == "decision":
            if defn is None:
                return JSONResponse({"error": "快速决策服务尚未配置或已移除", "code": "service_unconfigured"}, status_code=503)
            if request.method != "POST" or sub != "evaluate":
                return JSONResponse({"error": f"未知的 decision 接口路径：{sub}（请调用 POST /api/open/v1/decision/evaluate）"}, status_code=404)
            try:
                body = await request.json()
            except Exception:
                return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
            if not isinstance(body, dict):
                return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)
            try:
                qs = _validate_decision_questions(body.get("questions"))
            except ValueError as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)
            code, res_obj = await _evaluate_decision_pool(
                registry, defn, state=body.get("state"), questions=qs
            )
            return await _json_with_audit(res_obj, caller, "decision", "evaluate", status_code=code, ok=code < 400)

        if sid == "kb":
            from app.kb_bridge import list_merged_kb_spaces_for_user, search_merged_kb_for_user

            ov_tok = str(request.headers.get("x-kb-token") or "").strip()
            src = str(caller.get("source") or "")
            if sub == "spaces" and request.method == "GET":
                req_u = request.query_params.get("username")
                target_u = ""
                if src in ("browser", "instance") or req_u:
                    resolved_u, u_err = _resolve_target_user_with_subjects(caller, req_u)
                    if u_err is not None:
                        return u_err
                    target_u = resolved_u
                refresh = str(request.query_params.get("refresh") or "").strip() in ("1", "true")
                spaces = await asyncio.to_thread(
                    list_merged_kb_spaces_for_user,
                    engine,
                    target_u,
                    refresh=refresh,
                    override_token=ov_tok,
                )
                return await _json_with_audit(
                    {"ok": True, "spaces": spaces},
                    caller,
                    "kb",
                    "spaces",
                    target_user=target_u,
                )
            if sub == "search" and request.method == "POST":
                try:
                    body = await request.json()
                except Exception:
                    return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
                if not isinstance(body, dict):
                    return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)
                req_u = body.get("username") or request.query_params.get("username")
                target_u = ""
                if src in ("browser", "instance") or req_u:
                    resolved_u, u_err = _resolve_target_user_with_subjects(caller, req_u)
                    if u_err is not None:
                        return u_err
                    target_u = resolved_u
                q_str = str(body.get("query") or "").strip()
                if not q_str:
                    return JSONResponse({"error": "请提供检索词 query"}, status_code=400)
                sp_ids = body.get("space_ids") if isinstance(body.get("space_ids"), list) else None
                top_k = max(1, min(30, int(body.get("top_k") or 10)))
                hits = await asyncio.to_thread(
                    search_merged_kb_for_user,
                    engine,
                    target_u,
                    q_str,
                    space_ids=sp_ids,
                    top_k=top_k,
                    override_token=ov_tok,
                )
                return await _json_with_audit(
                    {"ok": True, "query": q_str, "hits": hits},
                    caller,
                    "kb",
                    "search",
                    target_user=target_u,
                )
            return JSONResponse({"error": f"未知的 kb 接口路径：{sub}（支持 GET spaces / POST search）"}, status_code=404)

        if sid == "directory":
            if request.method != "GET" or sub not in ("presets", "skills"):
                return JSONResponse({"error": f"未知的 directory 接口路径：{sub}（支持 GET presets / skills）"}, status_code=404)
            cat_filter = "preset" if sub == "presets" else "skill"
            if catalog is None:
                return {"ok": True, "items": []}
            req_u = request.query_params.get("username")
            src = str(caller.get("source") or "")
            resolved_dir_user = ""
            if src in ("browser", "instance") or req_u:
                target_u, u_err = _resolve_target_user_with_subjects(caller, req_u)
                if u_err is not None:
                    return u_err
                resolved_dir_user = target_u
                items = await asyncio.to_thread(catalog.list_authorized_for_user, target_u)
                filtered = [
                    {
                        "item": x["item"],
                        "title": x["title"],
                        "description": x["description"],
                        "version": x["version"],
                        "visibility_mode": x["visibility_mode"],
                        "default_enabled": x["default_enabled"],
                        "enabled": x.get("enabled", True),
                        "ptc_enabled": bool(x.get("ptc_enabled")),
                        "owner_dept": x.get("owner_dept") or "",
                        **({"presetId": (x.get("spec") or {}).get("presetId") or x["item"].removeprefix("preset-")} if cat_filter == "preset" else {}),
                    }
                    for x in items
                    if x["category"] == cat_filter
                ]
            else:
                all_rows = await asyncio.to_thread(catalog.list_all, category=cat_filter)
                filtered = [
                    {
                        "item": x["item"],
                        "title": x["title"],
                        "description": x["description"],
                        "version": x["version"],
                        "visibility_mode": x["visibility_mode"],
                        "default_enabled": x["default_enabled"],
                        "ptc_enabled": bool(x.get("ptc_enabled")),
                        "owner_dept": x.get("owner_dept") or "",
                        **({"presetId": (x.get("spec") or {}).get("presetId") or x["item"].removeprefix("preset-")} if cat_filter == "preset" else {}),
                    }
                    for x in all_rows
                    if x["visibility_mode"] == "public"
                ]
            return await _json_with_audit(
                {"ok": True, "category": cat_filter, "items": filtered},
                caller,
                "directory",
                sub,
                target_user=resolved_dir_user,
            )

        if sid == "library":
            return await _handle_library_open_api(sub, request, caller)

        if sid == "idp":
            if request.method != "GET":
                return JSONResponse({"error": "Method Not Allowed"}, status_code=405)
            if sub == "directory":
                data = await asyncio.to_thread(_idp_directory_payload, bool(caller.get("privileged_idp")))
                return await _json_with_audit(data, caller, "idp", "directory")
            if sub == "user_groups":
                def _load_groups():
                    rs = RoleStore(engine)
                    rs.ensure()
                    return rs.all_groups()

                groups = await asyncio.to_thread(_load_groups)
                return await _json_with_audit({"groups": groups}, caller, "idp", "user_groups")
            return JSONResponse({"error": f"未知的 idp 接口路径：{sub}"}, status_code=404)

        if sid == "llm":
            if request.method == "GET" and sub in ("models", "v1/models"):
                snap = await asyncio.to_thread(model_tiers_snapshot_fn)
                is_adm_llm = await asyncio.to_thread(_is_llm_admin_caller, caller)
                payload_out = _public_llm_models_payload(snap, is_admin=is_adm_llm)
                return await _json_with_audit(payload_out, caller, "llm", sub)
            if request.method == "POST" and sub in ("chat/completions", "v1/chat/completions"):
                raw_body = await request.body()
                try:
                    parsed_req = json.loads(raw_body.decode("utf-8")) if raw_body else {}
                except Exception:
                    return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
                if not isinstance(parsed_req, dict):
                    return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)

                snap = await asyncio.to_thread(model_tiers_snapshot_fn)
                tiers_list = snap.get("tiers") if isinstance(snap.get("tiers"), list) else []
                pool_list = snap.get("pool") if isinstance(snap.get("pool"), list) else []
                pool_map = {str(p["id"]): p for p in pool_list if isinstance(p, dict) and p.get("id")}
                mapping = snap.get("mapping") if isinstance(snap.get("mapping"), dict) else {}

                if not parsed_req.get("model"):
                    parsed_req["model"] = str(snap.get("default_model") or "dsh-fast")

                is_adm_llm = await asyncio.to_thread(_is_llm_admin_caller, caller)
                req_model_pre = str(parsed_req.get("model") or "").strip()
                pre_tier_def = next(
                    (t for t in tiers_list if isinstance(t, dict) and t.get("id") == req_model_pre),
                    None,
                )
                if not is_adm_llm:
                    if pre_tier_def is not None and not pre_tier_def.get("enabled", True):
                        _schedule_open_audit(caller, "llm", "chat/completions:tier_disabled", ok=False)
                        return JSONResponse(
                            {"error": f"逻辑模型档位 '{req_model_pre}' 当前已停用", "code": "tier_disabled"},
                            status_code=403,
                        )
                    if pre_tier_def is None and (req_model_pre in pool_map or bool(tiers_list)):
                        _schedule_open_audit(caller, "llm", "chat/completions:physical_denied", ok=False)
                        return JSONResponse(
                            {
                                "error": f"仅允许调用已发布的逻辑模型档位，禁止直连底层物理模型 '{req_model_pre}'",
                                "code": "physical_model_denied",
                            },
                            status_code=403,
                        )

                router_cfg = (
                    snap["system_one_router"]
                    if isinstance(snap.get("system_one_router"), dict)
                    else await asyncio.to_thread(load_system_one_router_config, engine, tiers_list)
                )
                upgraded_target = ""
                if router_cfg.get("enabled"):
                    msgs = parsed_req.get("messages") if isinstance(parsed_req.get("messages"), list) else []
                    last_user_txt = ""
                    for m_item in reversed(msgs):
                        if isinstance(m_item, dict) and m_item.get("role") == "user":
                            c_val = m_item.get("content")
                            if isinstance(c_val, str):
                                last_user_txt = c_val
                            elif isinstance(c_val, list):
                                last_user_txt = "\n".join(
                                    str(blk.get("text") or "")
                                    for blk in c_val
                                    if isinstance(blk, dict) and blk.get("type") == "text"
                                )
                            else:
                                last_user_txt = json.dumps(c_val, ensure_ascii=False)
                            break
                    if last_user_txt:
                        # 获取含真实密钥的内部节点字典供 pool_node 前置快判调用
                        full_pool_node = None
                        if router_cfg.get("provider_mode") == "pool_node" and router_cfg.get("bound_pool_node"):
                            full_pool_node = await asyncio.to_thread(
                                registry._lookup_model_pool_node, str(router_cfg["bound_pool_node"])
                            )
                        eval_pool_map = dict(pool_map)
                        if isinstance(full_pool_node, dict) and full_pool_node.get("id"):
                            eval_pool_map[str(full_pool_node["id"])] = full_pool_node
                        route_res = await evaluate_system_one_route(
                            router_cfg=router_cfg,
                            requested_tier=str(parsed_req.get("model") or ""),
                            user_text=last_user_txt,
                            registry=registry,
                            evaluate_decision_pool_fn=_evaluate_decision_pool,
                            pool_map=eval_pool_map,
                            normalize_api_base_fn=normalize_model_api_base,
                            llm_gateway_url=llm_gateway_url_fn(),
                            llm_gateway_key=llm_gateway_key_fn(),
                        )
                        if route_res.get("triggered") and route_res.get("resolved_tier"):
                            parsed_req["model"] = str(route_res["resolved_tier"])
                            upgraded_target = str(route_res["resolved_tier"])

                base_req = dict(parsed_req)
                target_tier = str(base_req.get("model") or "")
                tier_def = next((t for t in tiers_list if isinstance(t, dict) and t.get("id") == target_tier), None)

                fallback_tier_id = str((tier_def or {}).get("fallbackTier") or "").strip()
                if fallback_tier_id == target_tier:
                    fallback_tier_id = ""

                resilience_cfg = await asyncio.to_thread(load_gateway_resilience, engine)
                gw_timeout_sec = float(resilience_cfg.get("timeout_sec") or 180)
                gw_timeout = httpx.Timeout(gw_timeout_sec, connect=min(10.0, gw_timeout_sec))

                if "stream" in base_req:
                    base_req["stream"] = coerce_bool_strict(base_req["stream"])
                is_stream = bool(base_req.get("stream", False))
                gw_base = str(llm_gateway_url_fn() or "http://model-gateway:4000/v1").rstrip("/")
                if not gw_base.endswith("/v1"):
                    gw_base = f"{gw_base}/v1"
                target_url = f"{gw_base}/chat/completions"
                gw_key = str(llm_gateway_key_fn() or "").strip()
                up_headers = {"Content-Type": "application/json"}
                if gw_key:
                    up_headers["Authorization"] = f"Bearer {gw_key}"
                cli = get_shared_async_client()
                extra_resp_hdrs = {"X-DSH-Upgraded-Model": upgraded_target} if upgraded_target else {}

                def _resolve_tier_nodes(tid: str) -> list[dict]:
                    if resolve_exact_tier_nodes_fn is None:
                        return []
                    raw_nodes = resolve_exact_tier_nodes_fn(tid)
                    return list(raw_nodes) if isinstance(raw_nodes, list) else []

                def _should_use_direct_router(bound_nodes: list[dict], tdef: dict | None) -> bool:
                    return should_use_direct_llm_router(bound_nodes, tdef)

                def _affinity_for_tier(tdef: dict | None) -> str:
                    strat = str((tdef or {}).get("routing_strategy") or "simple-shuffle")
                    return compute_llm_session_affinity_key(
                        base_req, caller=caller, headers=request.headers, strategy=strat
                    )

                def _prepare_litellm_req(tid: str, tdef: dict | None) -> tuple[dict[str, Any], frozenset[str], dict | None, str, str]:
                    req_for_tier = {**base_req, "model": tid}
                    primary_nid = ""
                    if isinstance(tdef, dict) and isinstance(tdef.get("nodes"), list) and tdef["nodes"]:
                        n0 = tdef["nodes"][0]
                        primary_nid = str(n0["id"] if isinstance(n0, dict) else n0)
                    if not primary_nid:
                        primary_nid = str(mapping.get(tid) or "")
                    node_info = pool_map.get(primary_nid)
                    eff_effort = _resolve_effective_effort_for_cascade(base_req, tdef, node_info, tier_id=tid)
                    cache_key = _build_node_cache_key(f"litellm|{primary_nid}", tier_id=tid, effort=eff_effort)
                    if tdef is not None:
                        p_req, p_inj = apply_tier_request_overrides(
                            req_for_tier, tdef, node_info, skip_fields=get_node_rejected_fields(cache_key)
                        )
                        return p_req, p_inj, node_info, cache_key, eff_effort
                    return req_for_tier, frozenset(), node_info, cache_key, eff_effort

                async def _dispatch_tier_sync(tid: str, tdef: dict | None, *, has_fb: bool) -> dict[str, Any]:
                    bound_nodes = await asyncio.to_thread(_resolve_tier_nodes, tid)
                    if _should_use_direct_router(bound_nodes, tdef):
                        return await dispatch_exact_tier_sync(
                            tier_id=tid,
                            base_req=base_req,
                            tier_def=tdef,
                            bound_nodes=bound_nodes,
                            resilience_cfg=resilience_cfg,
                            has_fallback_tier=has_fb,
                            affinity_key=_affinity_for_tier(tdef),
                            client=cli,
                            router=_EXACT_LLM_ROUTER,
                        )
                    cur_req, cur_inj, node_info, cache_key, eff_effort = _prepare_litellm_req(tid, tdef)
                    is_qwen = is_qwen_model_node(node_info)
                    t_proto = normalize_thinking_protocol((node_info or {}).get("thinking_protocol"))
                    tried_fields: set[str] = set(get_node_rejected_fields(cache_key)) | set(cur_inj)
                    dropped_accum: set[str] = set()
                    send_bytes = json.dumps(cur_req, ensure_ascii=False).encode("utf-8")
                    try:
                        resp = await cli.post(target_url, content=send_bytes, headers=up_headers, timeout=gw_timeout)
                        cascade_steps = 0
                        while resp.status_code in (400, 422) and cur_inj and cascade_steps < 4:
                            err_txt = (getattr(resp, "content", b"") or b"").decode("utf-8", errors="ignore")
                            step_out = advance_fallback_cascade_step(
                                cascade_steps=cascade_steps,
                                cur_body=cur_req,
                                cur_inj=cur_inj,
                                err_txt=err_txt,
                                tried_fields=tried_fields,
                                dropped_accum=dropped_accum,
                                is_qwen_family=is_qwen,
                                thinking_protocol=t_proto,
                                effort=eff_effort,
                                cache_key=cache_key,
                                write_cache=True,
                            )
                            if step_out is None:
                                break
                            cur_req, cur_inj, _ = step_out
                            cascade_steps += 1
                            retry_bytes = json.dumps(cur_req, ensure_ascii=False).encode("utf-8")
                            resp = await cli.post(target_url, content=retry_bytes, headers=up_headers, timeout=gw_timeout)
                        finalize_cascade_cache(
                            status_code=resp.status_code,
                            dropped_accum=dropped_accum,
                            cache_key=cache_key,
                            write_cache=True,
                        )
                        resp, cur_req, _ = await _maybe_recover_thinking_empty_response(
                            cli,
                            resp=resp,
                            cur_body=cur_req,
                            target_url=target_url,
                            headers=up_headers,
                            timeout=gw_timeout,
                            node_obj=node_info,
                            tier_def=tdef,
                            node_label=f"litellm:{tid}",
                            secrets_list=[str(up_headers.get("Authorization") or "")],
                        )
                    except httpx.HTTPError as exc:
                        return {"ok": False, "failed_retryable": True, "response": None, "error": scrub_secrets(str(exc))}
                    raw_resp_b = getattr(resp, "content", b"") or b""
                    retryable = resp.status_code in (429, 502, 503, 504, 529) or (
                        resp.status_code == 500 and not detect_gateway_wrapped_auth_error(resp.status_code, raw_resp_b)
                    )
                    return {
                        "ok": not retryable,
                        "failed_retryable": retryable,
                        "response": resp,
                        "error": "",
                        "node_info": node_info,
                    }

                async def _dispatch_tier_stream(tid: str, tdef: dict | None, *, has_fb: bool) -> dict[str, Any]:
                    bound_nodes = await asyncio.to_thread(_resolve_tier_nodes, tid)
                    if _should_use_direct_router(bound_nodes, tdef):
                        return await dispatch_exact_tier_stream(
                            tier_id=tid,
                            base_req=base_req,
                            tier_def=tdef,
                            bound_nodes=bound_nodes,
                            resilience_cfg=resilience_cfg,
                            has_fallback_tier=has_fb,
                            affinity_key=_affinity_for_tier(tdef),
                            client=cli,
                            router=_EXACT_LLM_ROUTER,
                        )
                    cur_req, cur_inj, node_info, cache_key, eff_effort = _prepare_litellm_req(tid, tdef)
                    is_qwen = is_qwen_model_node(node_info)
                    t_proto = normalize_thinking_protocol((node_info or {}).get("thinking_protocol"))
                    tried_fields: set[str] = set(get_node_rejected_fields(cache_key)) | set(cur_inj)
                    dropped_accum: set[str] = set()
                    send_bytes = json.dumps(cur_req, ensure_ascii=False).encode("utf-8")

                    async def _enter_gw_stream(payload_bytes: bytes):
                        cm = cli.stream("POST", target_url, content=payload_bytes, headers=up_headers, timeout=gw_timeout)
                        try:
                            sresp = await cm.__aenter__()
                        except httpx.HTTPError as exc:
                            return None, None, scrub_secrets(str(exc))
                        return cm, sresp, ""

                    cm, sresp, err_s = await _enter_gw_stream(send_bytes)
                    if err_s or cm is None or sresp is None:
                        return {
                            "ok": False,
                            "failed_retryable": True,
                            "cm": None,
                            "aiter": None,
                            "first_chunk": None,
                            "status_code": 0,
                            "body": b"",
                            "media_type": "application/json",
                            "error": err_s,
                        }
                    active_cm = cm
                    try:
                        cascade_steps = 0
                        cached_err_body: bytes | None = None
                        cached_err_media: str = "application/json"
                        while sresp.status_code in (400, 422) and cur_inj and cascade_steps < 4:
                            raw_gw_err, raw_gw_media = await _read_stream_error_body(sresp)
                            err_txt = raw_gw_err.decode("utf-8", errors="ignore")
                            step_out = advance_fallback_cascade_step(
                                cascade_steps=cascade_steps,
                                cur_body=cur_req,
                                cur_inj=cur_inj,
                                err_txt=err_txt,
                                tried_fields=tried_fields,
                                dropped_accum=dropped_accum,
                                is_qwen_family=is_qwen,
                                thinking_protocol=t_proto,
                                effort=eff_effort,
                                cache_key=cache_key,
                                write_cache=True,
                            )
                            if step_out is None:
                                cached_err_body = raw_gw_err
                                cached_err_media = raw_gw_media
                                break
                            cur_req, cur_inj, _ = step_out
                            cm_to_close = active_cm
                            active_cm = None
                            try:
                                await cm_to_close.__aexit__(None, None, None)
                            except Exception:
                                pass
                            cascade_steps += 1
                            retry_bytes = json.dumps(cur_req, ensure_ascii=False).encode("utf-8")
                            cm, sresp, err_s = await _enter_gw_stream(retry_bytes)
                            if err_s or cm is None or sresp is None:
                                return {
                                    "ok": False,
                                    "failed_retryable": True,
                                    "cm": None,
                                    "aiter": None,
                                    "first_chunk": None,
                                    "status_code": 0,
                                    "body": b"",
                                    "media_type": "application/json",
                                    "error": err_s,
                                }
                            active_cm = cm
                        finalize_cascade_cache(
                            status_code=sresp.status_code,
                            dropped_accum=dropped_accum,
                            cache_key=cache_key,
                            write_cache=True,
                        )
                        if sresp.status_code >= 400:
                            sc = sresp.status_code
                            if cached_err_body is not None:
                                err_body, err_media = cached_err_body, cached_err_media
                            else:
                                err_body, err_media = await _read_stream_error_body(sresp)
                            cm_to_close = active_cm
                            active_cm = None
                            try:
                                await cm_to_close.__aexit__(None, None, None)
                            except Exception:
                                pass
                            retryable_s = sc in (429, 502, 503, 504, 529) or (
                                sc == 500 and not detect_gateway_wrapped_auth_error(sc, err_body)
                            )
                            return {
                                "ok": not retryable_s,
                                "failed_retryable": retryable_s,
                                "cm": None,
                                "aiter": None,
                                "first_chunk": None,
                                "status_code": sc,
                                "body": err_body,
                                "media_type": err_media,
                                "error": "",
                                "node_info": node_info,
                            }
                        aiter = sresp.aiter_bytes()
                        first_chunk: bytes | None = None
                        try:
                            first_chunk = await aiter.__anext__()
                        except StopAsyncIteration:
                            first_chunk = None
                        except httpx.HTTPError as exc:
                            cm_to_close = active_cm
                            active_cm = None
                            try:
                                await cm_to_close.__aexit__(None, None, None)
                            except Exception:
                                pass
                            return {
                                "ok": False,
                                "failed_retryable": True,
                                "cm": None,
                                "aiter": None,
                                "first_chunk": None,
                                "status_code": 0,
                                "body": b"",
                                "media_type": "application/json",
                                "error": scrub_secrets(str(exc)),
                            }
                        handed_cm = active_cm
                        active_cm = None
                        return {
                            "ok": True,
                            "failed_retryable": False,
                            "cm": handed_cm,
                            "aiter": aiter,
                            "first_chunk": first_chunk,
                            "status_code": sresp.status_code,
                            "body": b"",
                            "media_type": "text/event-stream",
                            "error": "",
                            "node_info": node_info,
                            "recovery_ctx": {
                                "target_url": target_url,
                                "headers": up_headers,
                                "cur_body": cur_req,
                                "node_obj": node_info,
                                "tier_def": tdef,
                                "timeout": gw_timeout,
                                "secrets_list": [str(up_headers.get("Authorization") or "")],
                                "node_label": f"litellm:{tid}",
                            },
                        }
                    except BaseException:
                        if active_cm is not None:
                            try:
                                await active_cm.__aexit__(*sys.exc_info())
                            except Exception:
                                pass
                        raise

                def _resolve_norm_meta(res_obj: dict[str, Any]) -> tuple[str, str]:
                    cand = res_obj.get("candidate") if isinstance(res_obj.get("candidate"), dict) else None
                    n_obj = (
                        cand.get("node")
                        if cand and isinstance(cand.get("node"), dict)
                        else (res_obj.get("node_info") if isinstance(res_obj.get("node_info"), dict) else None)
                    )
                    if not isinstance(n_obj, dict):
                        return "", ""
                    nid = str(n_obj.get("id") or (cand.get("node_id") if cand else "") or "")
                    prof = normalize_protocol_profile(n_obj.get("protocol_profile"))
                    return nid, str(prof.get("system_fingerprint") or "")

                def _build_tier_fallback_chain(start_tid: str, start_tdef: dict | None) -> list[tuple[str, dict | None]]:
                    chain: list[tuple[str, dict | None]] = [(start_tid, start_tdef)]
                    seen_tids: set[str] = {start_tid}
                    cur_def = start_tdef
                    for _ in range(4):
                        fb_id = str((cur_def or {}).get("fallbackTier") or "").strip()
                        if not fb_id or fb_id in seen_tids:
                            break
                        seen_tids.add(fb_id)
                        fb_def = next(
                            (t for t in tiers_list if isinstance(t, dict) and t.get("id") == fb_id),
                            None,
                        )
                        chain.append((fb_id, fb_def))
                        cur_def = fb_def
                    return chain

                def _tier_node_signature(tid: str) -> tuple[tuple[str, str, str], ...]:
                    nodes = _resolve_tier_nodes(tid)
                    sig = sorted(
                        (
                            str(n.get("id") or ""),
                            str(n.get("api_base") or ""),
                            str(n.get("upstream_model") or n.get("model") or ""),
                        )
                        for n in nodes
                        if isinstance(n, dict)
                    )
                    return tuple(sig)

                tier_chain = _build_tier_fallback_chain(target_tier, tier_def)

                if is_stream:
                    s_res: dict[str, Any] = {}
                    tried_node_sigs: set[tuple[tuple[str, str, str], ...]] = set()
                    for hop_idx, (hop_tid, hop_tdef) in enumerate(tier_chain):
                        hop_sig = await asyncio.to_thread(_tier_node_signature, hop_tid)
                        if hop_idx > 0 and hop_sig and hop_sig in tried_node_sigs:
                            continue
                        if hop_sig:
                            tried_node_sigs.add(hop_sig)
                        has_more_fb = hop_idx + 1 < len(tier_chain)
                        cand_res = await _dispatch_tier_stream(hop_tid, hop_tdef, has_fb=has_more_fb)
                        if hop_idx == 0:
                            s_res = cand_res
                        elif cand_res.get("ok"):
                            s_res = cand_res
                            extra_resp_hdrs["X-DSH-Fallback-Model"] = hop_tid
                        elif cand_res.get("status_code") or cand_res.get("error"):
                            s_res = cand_res
                        if not cand_res.get("failed_retryable"):
                            break

                    if s_res.get("ok") and s_res.get("cm") is not None:
                        cm_live = s_res["cm"]
                        aiter_live = s_res["aiter"]
                        first_live = s_res["first_chunk"]
                        router_release = s_res.get("router_release")
                        stream_started_at = float(s_res.get("stream_started_at") or time.monotonic())
                        rec_ctx = s_res.get("recovery_ctx") if isinstance(s_res.get("recovery_ctx"), dict) else None
                        norm_nid, norm_fp = _resolve_norm_meta(s_res)
                        sse_norm = LlmSseNormalizer(
                            node_id=norm_nid,
                            expected_fingerprint=norm_fp,
                            hold_done=bool(rec_ctx),
                        )

                        async def _llm_sse_stream():
                            primary_closed = False
                            stream_ok = True
                            try:
                                if first_live is not None:
                                    out0 = sse_norm.feed(first_live)
                                    if out0:
                                        yield out0
                                async for chunk in aiter_live:
                                    out_c = sse_norm.feed(chunk)
                                    if out_c:
                                        yield out_c
                                tail = sse_norm.flush()
                                if tail:
                                    yield tail

                                if sse_norm.needs_thinking_recovery() and rec_ctx is not None:
                                    rec_body = build_thinking_recovery_retry_request(
                                        rec_ctx["cur_body"],
                                        node_obj=rec_ctx.get("node_obj"),
                                        tier_def=rec_ctx.get("tier_def"),
                                        diag={
                                            "prompt_tokens": sse_norm.prompt_tokens,
                                            "completion_tokens": sse_norm.completion_tokens,
                                            "finish_reason": sse_norm.finish_reason,
                                        },
                                        allow_stream=True,
                                    )
                                    emitted_recovery = False
                                    if rec_body is not None:
                                        try:
                                            await cm_live.__aexit__(None, None, None)
                                        except Exception:
                                            pass
                                        primary_closed = True
                                        try:
                                            rec_bytes = json.dumps(rec_body, ensure_ascii=False).encode("utf-8")
                                            async with cli.stream(
                                                "POST",
                                                rec_ctx["target_url"],
                                                content=rec_bytes,
                                                headers=rec_ctx["headers"],
                                                timeout=rec_ctx["timeout"],
                                            ) as rec_sresp:
                                                if rec_sresp.status_code == 200:
                                                    rec_norm = LlmSseNormalizer(
                                                        node_id=norm_nid,
                                                        expected_fingerprint=norm_fp,
                                                        hold_done=False,
                                                    )
                                                    cur_mt = rec_ctx["cur_body"].get("max_completion_tokens") or rec_ctx["cur_body"].get("max_tokens")
                                                    rec_mt = rec_body.get("max_completion_tokens") or rec_body.get("max_tokens")
                                                    print(
                                                        f"[open-gateway] stream thinking empty-content recovery: node={rec_ctx.get('node_label')} "
                                                        f"finish_reason={sse_norm.finish_reason} max_tokens={cur_mt}->{rec_mt}",
                                                        file=sys.stderr,
                                                    )
                                                    async for rchunk in rec_sresp.aiter_bytes():
                                                        rout = rec_norm.feed(rchunk)
                                                        if rout:
                                                            emitted_recovery = True
                                                            yield rout
                                                    rtail = rec_norm.flush()
                                                    if rtail:
                                                        emitted_recovery = True
                                                        yield rtail
                                        except httpx.HTTPError as rec_exc:
                                            redacted = _redact_exact_error(
                                                str(rec_exc), rec_ctx.get("secrets_list") or []
                                            )
                                            print(
                                                f"[open-gateway] stream thinking recovery retry failed: node={rec_ctx.get('node_label')} err={redacted}",
                                                file=sys.stderr,
                                            )
                                            if emitted_recovery:
                                                stream_ok = False
                                                err_chunk = json.dumps(
                                                    {"error": {"message": f"模型网关流式重试中断: {redacted}"}},
                                                    ensure_ascii=False,
                                                )
                                                yield f"data: {err_chunk}\n\ndata: [DONE]\n\n".encode("utf-8")
                                    if not emitted_recovery:
                                        held = sse_norm.release_held()
                                        if held:
                                            yield held
                                else:
                                    held = sse_norm.release_held()
                                    if held:
                                        yield held
                            except httpx.HTTPError as exc:
                                stream_ok = False
                                err_chunk = json.dumps(
                                    {"error": {"message": f"模型网关连接失败: {scrub_secrets(str(exc))}"}},
                                    ensure_ascii=False,
                                )
                                yield f"data: {err_chunk}\n\ndata: [DONE]\n\n".encode("utf-8")
                            finally:
                                if not primary_closed:
                                    try:
                                        await cm_live.__aexit__(None, None, None)
                                    except Exception:
                                        pass
                                if callable(router_release):
                                    try:
                                        elapsed_ms = (time.monotonic() - stream_started_at) * 1000.0
                                        router_release(elapsed_ms if stream_ok else None)
                                    except Exception:
                                        pass

                        _schedule_open_audit(caller, "llm", "chat/completions:stream")
                        return StreamingResponse(
                            _llm_sse_stream(),
                            media_type="text/event-stream",
                            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", **extra_resp_hdrs},
                        )

                    _schedule_open_audit(caller, "llm", "chat/completions:stream", ok=False)
                    if s_res.get("status_code"):
                        err_sc, err_b, err_mt = normalize_llm_error_response(
                            int(s_res["status_code"]),
                            s_res.get("body", b""),
                            str(s_res.get("media_type") or "application/json"),
                        )
                        return Response(
                            content=err_b,
                            status_code=err_sc,
                            media_type=err_mt,
                            headers=extra_resp_hdrs,
                        )
                    return JSONResponse(
                        {"error": {"message": f"模型网关连接失败: {s_res.get('error') or '上游不可达'}"}},
                        status_code=502,
                        headers=extra_resp_hdrs,
                    )

                sync_res: dict[str, Any] = {}
                tried_sync_sigs: set[tuple[tuple[str, str, str], ...]] = set()
                for hop_idx, (hop_tid, hop_tdef) in enumerate(tier_chain):
                    hop_sig = await asyncio.to_thread(_tier_node_signature, hop_tid)
                    if hop_idx > 0 and hop_sig and hop_sig in tried_sync_sigs:
                        continue
                    if hop_sig:
                        tried_sync_sigs.add(hop_sig)
                    has_more_fb = hop_idx + 1 < len(tier_chain)
                    cand_sync = await _dispatch_tier_sync(hop_tid, hop_tdef, has_fb=has_more_fb)
                    if hop_idx == 0:
                        sync_res = cand_sync
                    else:
                        fb_resp = cand_sync.get("response")
                        if fb_resp is not None and (sync_res.get("response") is None or fb_resp.status_code < 500):
                            sync_res = cand_sync
                            extra_resp_hdrs["X-DSH-Fallback-Model"] = hop_tid
                        elif cand_sync.get("error") and sync_res.get("response") is None:
                            sync_res = cand_sync
                    if not cand_sync.get("failed_retryable"):
                        break

                resp = sync_res.get("response")
                if resp is None:
                    _schedule_open_audit(caller, "llm", "chat/completions", ok=False)
                    return JSONResponse(
                        {"error": f"连接逻辑模型网关失败：{sync_res.get('error') or '上游不可达'}"},
                        status_code=502,
                        headers=extra_resp_hdrs,
                    )
                raw_content = getattr(resp, "content", None)
                if raw_content is None:
                    raw_content = str(getattr(resp, "text", "") or "").encode("utf-8")
                resp_hdrs = getattr(resp, "headers", None) or {}
                ctype = resp_hdrs.get("content-type", "application/json") if hasattr(resp_hdrs, "get") else "application/json"
                if resp.status_code >= 400:
                    out_sc, out_b, out_mt = normalize_llm_error_response(resp.status_code, raw_content, str(ctype))
                    _schedule_open_audit(caller, "llm", "chat/completions", ok=False)
                    return Response(
                        content=out_b,
                        status_code=out_sc,
                        media_type=out_mt,
                        headers=extra_resp_hdrs,
                    )
                norm_nid, norm_fp = _resolve_norm_meta(sync_res)
                out_content = normalize_llm_json_response(
                    raw_content, node_id=norm_nid, expected_fingerprint=norm_fp
                )
                _schedule_open_audit(caller, "llm", "chat/completions", ok=True)
                return Response(
                    content=out_content,
                    status_code=resp.status_code,
                    media_type=ctype,
                    headers=extra_resp_hdrs,
                )
            return JSONResponse({"error": f"未知的 llm 接口路径：{sub}"}, status_code=404)

        if sid == "automation":
            if request.method != "POST" or sub != "trigger":
                return JSONResponse({"error": f"未知的 automation 接口路径：{sub}"}, status_code=404)
            try:
                body = await request.json()
            except Exception:
                return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
            if not isinstance(body, dict):
                return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)
            if caller.get("source") == "api_key":
                target_u = str(body.get("username") or "").strip()
                if target_u and not AutomationKeyStore.allows_subject(caller.get("api_key_view"), target_u):
                    return JSONResponse(
                        {"error": f"当前接入密钥未被授权代理访问账号 '{target_u}'（subjects 受限）", "code": "subject_denied"},
                        status_code=403,
                    )
            return await automation_trigger_fn(request, body, str(caller["actor"]))

        if sid == "doc":
            doc_routes = {
                "convert": ("POST", "/v1/convert"),
                "extract": ("POST", "/v1/extract"),
                "archive/list": ("POST", "/v1/archive/list"),
                "archive/extract": ("POST", "/v1/archive/extract"),
                "pdf/watermark": ("POST", "/v1/pdf/watermark"),
                "pdf/manipulate": ("POST", "/v1/pdf/manipulate"),
                "word/clean": ("POST", "/v1/word/clean"),
                "healthz": ("GET", "/healthz"),
            }
            if sub not in doc_routes:
                return JSONResponse({"error": f"未知的公共文档服务动作：{sub}"}, status_code=404)
            exp_method, up_path = doc_routes[sub]
            if request.method != exp_method:
                return JSONResponse({"error": f"动作 {sub} 仅支持 {exp_method}"}, status_code=405)
            b_doc, eff_doc_defn, bound_doc_path = await asyncio.to_thread(
                _resolve_bound_service_target, "doc_engine", "doc", up_path
            )
            if eff_doc_defn is None:
                return JSONResponse({"error": "公共文档引擎尚未配置或未绑定", "code": "service_unconfigured"}, status_code=503)
            eff_path = bound_doc_path if (sub == "convert" and b_doc and b_doc.get("customized")) else up_path
            resp = await _forward_to_pool(
                registry,
                eff_doc_defn,
                eff_path,
                request,
                caller=caller,
                default_internal_token=service_token if eff_doc_defn["id"] == "doc" else "",
            )
            _schedule_open_audit(caller, eff_doc_defn["id"], sub, ok=resp.status_code < 400)
            return resp

        if sid == "vision":
            if sub in ("", "ocr", "v1/ocr"):
                b_vis, eff_vis_defn, bound_vis_path = await asyncio.to_thread(
                    _resolve_bound_service_target, "vision_ocr", "vision", "/v1/ocr"
                )
                vis_ttype = str((b_vis or {}).get("target_type") or "service").strip().lower()
                use_chat_vis = vis_ttype in ("model_node", "model_tier") or (
                    eff_vis_defn is not None and str(eff_vis_defn.get("adapter") or "").strip().lower() == "openai_chat_vision"
                )
                if use_chat_vis:
                    if request.method != "POST":
                        return JSONResponse({"error": "动作 ocr 仅支持 POST"}, status_code=405)
                    ctype_v = (request.headers.get("content-type") or "").lower()
                    req_prompt = ""
                    if "multipart/form-data" in ctype_v:
                        form = await request.form()
                        up_img = form.get("file") or form.get("image")
                        if up_img is None or not hasattr(up_img, "read"):
                            return JSONResponse({"error": "缺少图片文件字段 file"}, status_code=400)
                        fname_v = str(getattr(up_img, "filename", "") or "image.png")
                        raw_img = await up_img.read()
                        mime_v = getattr(up_img, "content_type", None) or mimetypes.guess_type(fname_v)[0] or "image/png"
                        req_prompt = str(form.get("prompt") or "")
                    else:
                        try:
                            body_v = await request.json()
                        except Exception:
                            return JSONResponse({"error": "请上传 multipart/form-data 图片或提交 JSON Base64"}, status_code=400)
                        fname_v = str((body_v or {}).get("filename") or "image.png")
                        b64_src = str((body_v or {}).get("content_base64") or (body_v or {}).get("image_base64") or "")
                        try:
                            raw_img = await asyncio.to_thread(base64.b64decode, b64_src, validate=False)
                        except Exception:
                            return JSONResponse({"error": "content_base64 解码失败"}, status_code=400)
                        mime_v = str((body_v or {}).get("mime_type") or mimetypes.guess_type(fname_v)[0] or "image/png")
                        req_prompt = str((body_v or {}).get("prompt") or "")
                    if vis_ttype == "model_node":
                        nid = str((b_vis or {}).get("model_node_id") or "").strip()
                        disp_fn, node_obj = await _build_exact_node_dispatch_fn(nid)
                        if disp_fn is None or node_obj is None:
                            return JSONResponse(
                                {"ok": False, "error": f"视觉 OCR 绑定的模型池节点 '{nid}' 不存在或未配置地址", "code": "service_unconfigured"},
                                status_code=503,
                            )
                        model_id_v = str(node_obj.get("upstream") or nid)
                        prov_v = f"model_node:{nid}"
                    elif vis_ttype == "model_tier":
                        model_id_v = str((b_vis or {}).get("model_tier") or "dsh-fast")
                        disp_fn = await _build_exact_vision_dispatch_fn(model_id_v)
                        prov_v = f"model_tier:{model_id_v}"
                    else:
                        assert eff_vis_defn is not None
                        disp_fn, model_id_v = await _build_direct_service_chat_dispatch_fn(eff_vis_defn)
                        if disp_fn is None:
                            return JSONResponse(
                                {"ok": False, "error": f"视觉 OCR 服务「{eff_vis_defn['title']}」未配置实例地址", "code": "service_unconfigured"},
                                status_code=503,
                            )
                        prov_v = f"service:{eff_vis_defn['id']}"
                    code_v, payload_v = await execute_vision_ocr_via_model_tier(
                        client=get_shared_async_client(),
                        llm_gateway_url=llm_gateway_url_fn(),
                        llm_gateway_key=llm_gateway_key_fn(),
                        model_tier=model_id_v,
                        filename=fname_v,
                        file_bytes=raw_img,
                        mime_type=mime_v,
                        prompt=req_prompt or str((b_vis or {}).get("prompt") or ""),
                        exact_dispatch_fn=disp_fn,
                        provider_label=prov_v,
                    )
                    _schedule_open_audit(caller, "vision", f"ocr:{prov_v}", ok=code_v < 400)
                    return JSONResponse(payload_v, status_code=code_v)
                if eff_vis_defn is None:
                    return JSONResponse({"error": "视觉 OCR 服务尚未配置或未绑定", "code": "service_unconfigured"}, status_code=503)
                resp = await _forward_to_pool(registry, eff_vis_defn, bound_vis_path, request, caller=caller)
                _schedule_open_audit(caller, eff_vis_defn["id"], sub or "ocr", ok=resp.status_code < 400)
                return resp
            if defn is None:
                return JSONResponse({"error": "视觉 OCR 服务尚未配置或已移除", "code": "service_unconfigured"}, status_code=503)
            up_path = f"/{sub}"
            resp = await _forward_to_pool(registry, defn, up_path, request, caller=caller)
            _schedule_open_audit(caller, "vision", sub or "root", ok=resp.status_code < 400)
            return resp

        if sid == "speech":
            if sub == "diarize":
                if request.method != "POST":
                    return JSONResponse({"error": "动作 diarize 仅支持 POST"}, status_code=405)
                _, eff_diar_defn, eff_diar_path = await asyncio.to_thread(
                    _resolve_bound_service_target, "speech_diarize", "speech", "/v1/audio/transcriptions"
                )
                if eff_diar_defn is None:
                    return JSONResponse({"error": "会议录音说话人分离服务尚未配置或未绑定", "code": "service_unconfigured"}, status_code=503)
                ctype = (request.headers.get("content-type") or "").lower()
                if "multipart/form-data" in ctype:
                    form = await request.form()
                    up = form.get("file")
                    if up is None or not hasattr(up, "read"):
                        return JSONResponse({"error": "缺少音频文件字段 file"}, status_code=400)
                    fname = str(getattr(up, "filename", "") or "audio.wav")
                    raw_audio = await up.read()
                    mime = getattr(up, "content_type", None) or mimetypes.guess_type(fname)[0] or "application/octet-stream"
                    fdata = {
                        str(k): str(v)
                        for k, v in form.items()
                        if k != "file" and not hasattr(v, "read")
                    }
                    fdata["diarize"] = "true"
                    fdata.setdefault("response_format", "diarized_json")
                    resp = await _forward_to_pool(
                        registry,
                        eff_diar_defn,
                        eff_diar_path,
                        request=request,
                        caller=caller,
                        override_files={"file": (fname, raw_audio, mime)},
                        override_data=fdata,
                        override_method="POST",
                    )
                else:
                    try:
                        body = await request.json()
                    except Exception:
                        return JSONResponse({"error": "请通过 multipart/form-data 上传音频或提交 JSON Base64"}, status_code=400)
                    fname = str((body or {}).get("filename") or "audio.wav")
                    try:
                        raw_audio = await asyncio.to_thread(base64.b64decode, str((body or {}).get("content_base64") or ""), validate=False)
                    except Exception:
                        return JSONResponse({"error": "content_base64 解码失败"}, status_code=400)
                    mime = mimetypes.guess_type(fname)[0] or "application/octet-stream"
                    fdata = {"diarize": "true", "response_format": str((body or {}).get("response_format") or "diarized_json")}
                    if (body or {}).get("language"):
                        fdata["language"] = str(body["language"])
                    resp = await _forward_to_pool(
                        registry,
                        eff_diar_defn,
                        eff_diar_path,
                        request=request,
                        caller=caller,
                        override_files={"file": (fname, raw_audio, mime)},
                        override_data=fdata,
                        override_method="POST",
                    )
                _schedule_open_audit(caller, eff_diar_defn["id"], "diarize", ok=resp.status_code < 400)
                return resp

            if sub in ("asr", "v1/audio/transcriptions"):
                _, eff_asr_defn, eff_asr_path = await asyncio.to_thread(
                    _resolve_bound_service_target, "speech_asr", "speech", "/v1/audio/transcriptions"
                )
                if eff_asr_defn is None:
                    return JSONResponse({"error": "对话语音识别（ASR）服务尚未配置或未绑定", "code": "service_unconfigured"}, status_code=503)
                resp = await _forward_to_pool(registry, eff_asr_defn, eff_asr_path, request, caller=caller)
                _schedule_open_audit(caller, eff_asr_defn["id"], sub, ok=resp.status_code < 400)
                return resp

            if sub in ("tts", "v1/audio/speech"):
                _, eff_tts_defn, eff_tts_path = await asyncio.to_thread(
                    _resolve_bound_service_target, "speech_tts", "speech", "/v1/audio/speech"
                )
                if eff_tts_defn is None:
                    return JSONResponse({"error": "语音合成（TTS）服务尚未配置或未绑定", "code": "service_unconfigured"}, status_code=503)
                resp = await _forward_to_pool(registry, eff_tts_defn, eff_tts_path, request, caller=caller)
                _schedule_open_audit(caller, eff_tts_defn["id"], sub, ok=resp.status_code < 400)
                return resp

            if defn is None:
                return JSONResponse({"error": "语音服务尚未配置或已移除", "code": "service_unconfigured"}, status_code=503)
            resp = await _forward_to_pool(registry, defn, f"/{sub}", request, caller=caller)
            _schedule_open_audit(caller, "speech", sub or "root", ok=resp.status_code < 400)
            return resp

        if sid in ("image", "image_edit"):
            is_edit_action = sid == "image_edit" or sub in ("edits", "v1/images/edits")
            if is_edit_action:
                b_img, eff_img_defn, bound_img_path = await asyncio.to_thread(
                    _resolve_bound_service_target, "image_edit", "image_edit", "/v1/images/edits"
                )
                # 若未显式配置独立图生图映射且未新建 image_edit 服务，则平滑回退复用文生图映射（兼容 qwen-image 一体端点）
                if not (b_img and b_img.get("customized")) and eff_img_defn is None:
                    b_img, eff_img_defn, bound_img_path = await asyncio.to_thread(
                        _resolve_bound_service_target, "image_gen", "image", "/v1/images/edits"
                    )
            else:
                b_img, eff_img_defn, bound_img_path = await asyncio.to_thread(
                    _resolve_bound_service_target, "image_gen", "image", "/v1/images/generations"
                )
            img_ttype = str((b_img or {}).get("target_type") or "service").strip().lower()
            is_std_img_action = sub in ("", "generations", "v1/images/generations", "edits", "v1/images/edits")
            use_chat_img = is_std_img_action and (
                img_ttype in ("model_node", "model_tier")
                or (eff_img_defn is not None and str(eff_img_defn.get("adapter") or "").strip().lower() == "openai_chat_image")
            )
            if use_chat_img:
                if request.method != "POST":
                    return JSONResponse({"error": "文生图/图生图动作仅支持 POST"}, status_code=405)
                ctype_i = (request.headers.get("content-type") or "").lower()
                img_bytes = b""
                img_mime = "image/png"
                img_url = ""
                prompt_i = ""
                extra_i: dict[str, Any] = {}
                if "multipart/form-data" in ctype_i:
                    form_i = await request.form()
                    prompt_i = str(form_i.get("prompt") or "").strip()
                    up_src = form_i.get("image") or form_i.get("file")
                    if up_src is not None and hasattr(up_src, "read"):
                        src_name = str(getattr(up_src, "filename", "") or "input.png")
                        img_bytes = await up_src.read()
                        img_mime = getattr(up_src, "content_type", None) or mimetypes.guess_type(src_name)[0] or "image/png"
                    img_url = str(form_i.get("image_url") or "").strip()
                    for k_int in ("width", "height", "num_inference_steps"):
                        v_raw = str(form_i.get(k_int) or "").strip()
                        if v_raw:
                            try:
                                extra_i[k_int] = int(v_raw)
                            except ValueError:
                                pass
                    gs_raw = str(form_i.get("guidance_scale") or "").strip()
                    if gs_raw:
                        try:
                            extra_i["guidance_scale"] = float(gs_raw)
                        except ValueError:
                            pass
                    size_raw = str(form_i.get("size") or "").strip().lower()
                    if "x" in size_raw and "width" not in extra_i:
                        parts_sz = size_raw.split("x", 1)
                        try:
                            extra_i["width"] = int(parts_sz[0])
                            extra_i["height"] = int(parts_sz[1])
                        except ValueError:
                            pass
                else:
                    try:
                        body_i = await request.json()
                    except Exception:
                        return JSONResponse({"error": "请求体必须是合法 JSON 或 multipart/form-data"}, status_code=400)
                    if not isinstance(body_i, dict):
                        return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)
                    prompt_i = str(body_i.get("prompt") or "").strip()
                    b64_in = str(body_i.get("image_base64") or body_i.get("content_base64") or "").strip()
                    if b64_in:
                        try:
                            img_bytes = await asyncio.to_thread(base64.b64decode, b64_in, validate=False)
                        except Exception:
                            return JSONResponse({"error": "image_base64 解码失败"}, status_code=400)
                    img_mime = str(body_i.get("image_mime") or body_i.get("mime_type") or "image/png").strip() or "image/png"
                    img_url = str(body_i.get("image_url") or "").strip()
                    if isinstance(body_i.get("extra_body"), dict):
                        extra_i.update(body_i["extra_body"])
                    for k_opt in ("width", "height", "num_inference_steps", "guidance_scale"):
                        if body_i.get(k_opt) is not None:
                            extra_i[k_opt] = body_i[k_opt]
                    size_raw = str(body_i.get("size") or "").strip().lower()
                    if "x" in size_raw and "width" not in extra_i:
                        parts_sz = size_raw.split("x", 1)
                        try:
                            extra_i["width"] = int(parts_sz[0])
                            extra_i["height"] = int(parts_sz[1])
                        except ValueError:
                            pass
                if not prompt_i:
                    return JSONResponse({"error": "缺少绘图提示词 prompt"}, status_code=400)
                if img_ttype == "model_node":
                    nid = str((b_img or {}).get("model_node_id") or "").strip()
                    disp_fn, node_obj = await _build_exact_node_dispatch_fn(nid)
                    if disp_fn is None or node_obj is None:
                        return JSONResponse(
                            {"ok": False, "error": f"生图绑定的模型池节点 '{nid}' 不存在或未配置地址", "code": "service_unconfigured"},
                            status_code=503,
                        )
                    model_id_i = str(node_obj.get("upstream") or nid)
                    prov_i = f"model_node:{nid}"
                    merged_def_body = {**(node_obj.get("default_body") or {}), **((b_img or {}).get("default_body") or {})}
                elif img_ttype == "model_tier":
                    model_id_i = str((b_img or {}).get("model_tier") or "dsh-fast")
                    disp_fn = await _build_exact_vision_dispatch_fn(model_id_i)
                    prov_i = f"model_tier:{model_id_i}"
                    merged_def_body = dict((b_img or {}).get("default_body") or {})
                else:
                    assert eff_img_defn is not None
                    disp_fn, model_id_i = await _build_direct_service_chat_dispatch_fn(eff_img_defn)
                    if disp_fn is None:
                        return JSONResponse(
                            {"ok": False, "error": f"生图服务「{eff_img_defn['title']}」未配置实例地址", "code": "service_unconfigured"},
                            status_code=503,
                        )
                    prov_i = f"service:{eff_img_defn['id']}"
                    merged_def_body = {**(eff_img_defn.get("default_body") or {}), **((b_img or {}).get("default_body") or {})}
                code_i, payload_i = await execute_image_gen_via_chat_model(
                    client=get_shared_async_client(),
                    llm_gateway_url=llm_gateway_url_fn(),
                    llm_gateway_key=llm_gateway_key_fn(),
                    model_name=model_id_i,
                    prompt=prompt_i,
                    input_image_bytes=img_bytes or None,
                    input_image_mime=img_mime,
                    input_image_url=img_url,
                    extra_body_defaults=merged_def_body,
                    extra_body_overrides=extra_i,
                    exact_dispatch_fn=disp_fn,
                    provider_label=prov_i,
                )
                _schedule_open_audit(caller, "image", f"{sub or 'generations'}:{prov_i}", ok=code_i < 400)
                return JSONResponse(payload_i, status_code=code_i)
            if eff_img_defn is None:
                err_lbl = "图生图服务" if is_edit_action else "文生图服务"
                return JSONResponse({"error": f"{err_lbl}尚未配置或未绑定", "code": "service_unconfigured"}, status_code=503)
            if is_edit_action:
                eff_p_img = bound_img_path if (sub in ("", "edits", "v1/images/edits") and (sub == "" or (b_img and b_img.get("customized")))) else "/v1/images/edits"
            elif sub in ("", "generations", "v1/images/generations"):
                eff_p_img = bound_img_path if (sub == "" or (b_img and b_img.get("customized"))) else "/v1/images/generations"
            else:
                eff_p_img = f"/{sub}"
            resp = await _forward_to_pool(registry, eff_img_defn, eff_p_img, request, caller=caller)
            _schedule_open_audit(caller, eff_img_defn["id"], sub or "root", ok=resp.status_code < 400)
            return resp

        if sid == "embedding":
            if sub in ("rerank", "v1/rerank"):
                b_rr, eff_rr_defn, bound_rr_path = await asyncio.to_thread(
                    _resolve_bound_service_target, "rerank", "rerank", "/v1/rerank"
                )
                if eff_rr_defn is not None:
                    eff_rr_p = bound_rr_path if (b_rr and b_rr.get("customized")) else "/v1/rerank"
                    resp = await _forward_to_pool(registry, eff_rr_defn, eff_rr_p, request, caller=caller)
                    _schedule_open_audit(caller, eff_rr_defn["id"], sub, ok=resp.status_code < 400)
                    return resp
            b_ie, eff_ie_defn, bound_ie_path = await asyncio.to_thread(
                _resolve_bound_service_target, "embedding", "embedding", "/v1/embeddings"
            )
            if eff_ie_defn is None:
                return JSONResponse({"error": "文本向量化服务尚未配置或未绑定", "code": "service_unconfigured"}, status_code=503)
            if str(eff_ie_defn.get("adapter") or "").strip().lower() == "sgcc_bdc":
                from app.kb_bridge import SgccKbClient

                try:
                    req_j = await request.json()
                except Exception:
                    return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
                raw_in = (req_j or {}).get("input") if isinstance(req_j, dict) else []
                docs_in = [raw_in] if isinstance(raw_in, str) else list(raw_in or [])
                model_id = str((req_j or {}).get("model") or eff_ie_defn.get("upstream_model") or "").strip()
                base_u = (eff_ie_defn.get("urls") or [""])[0]
                cli_kb = SgccKbClient(base_u, str(eff_ie_defn.get("auth_token") or ""))
                try:
                    vecs = await asyncio.to_thread(cli_kb.embedding_chunks, model_id, docs_in, user=str(caller.get("actor") or "dsh"))
                except Exception as exc:
                    _schedule_open_audit(caller, eff_ie_defn["id"], sub or "sgcc_bdc", ok=False)
                    return JSONResponse({"error": f"知识底座 EmbeddingChunk 转发失败：{exc}"}, status_code=502)
                _schedule_open_audit(caller, eff_ie_defn["id"], sub or "sgcc_bdc", ok=True)
                return JSONResponse(
                    {
                        "object": "list",
                        "model": model_id,
                        "data": [{"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vecs)],
                    }
                )
            eff_p = (
                bound_ie_path
                if sub in ("", "embeddings", "v1/embeddings")
                and (sub == "" or (b_ie and b_ie.get("customized")))
                else f"/{sub}"
            )
            resp = await _forward_to_pool(registry, eff_ie_defn, eff_p, request, caller=caller)
            _schedule_open_audit(caller, eff_ie_defn["id"], sub or "root", ok=resp.status_code < 400)
            return resp

        if sid == "rerank":
            b_rr, eff_rr_defn, bound_rr_path = await asyncio.to_thread(
                _resolve_bound_service_target, "rerank", "rerank", "/v1/rerank"
            )
            if eff_rr_defn is None:
                return JSONResponse({"error": "语义重排（Rerank）服务尚未配置或未绑定", "code": "service_unconfigured"}, status_code=503)
            if str(eff_rr_defn.get("adapter") or "").strip().lower() == "sgcc_bdc":
                from app.kb_bridge import SgccKbClient

                try:
                    req_j = await request.json()
                except Exception:
                    return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
                q_str = str((req_j or {}).get("query") or "").strip()
                docs_in = list((req_j or {}).get("documents") or []) if isinstance(req_j, dict) else []
                model_id = str((req_j or {}).get("model") or eff_rr_defn.get("upstream_model") or "").strip()
                base_u = (eff_rr_defn.get("urls") or [""])[0]
                cli_kb = SgccKbClient(base_u, str(eff_rr_defn.get("auth_token") or ""))
                try:
                    ranked = await asyncio.to_thread(cli_kb.rerank_chunks, model_id, q_str, docs_in, user=str(caller.get("actor") or "dsh"))
                except Exception as exc:
                    _schedule_open_audit(caller, eff_rr_defn["id"], sub or "sgcc_bdc", ok=False)
                    return JSONResponse({"error": f"知识底座 RerankChunk 转发失败：{exc}"}, status_code=502)
                _schedule_open_audit(caller, eff_rr_defn["id"], sub or "sgcc_bdc", ok=True)
                return JSONResponse({"model": model_id, "results": ranked})
            eff_p_rr = (
                bound_rr_path
                if sub in ("", "rerank", "v1/rerank")
                and (sub == "" or (b_rr and b_rr.get("customized")))
                else f"/{sub}"
            )
            resp = await _forward_to_pool(registry, eff_rr_defn, eff_p_rr, request, caller=caller)
            _schedule_open_audit(caller, eff_rr_defn["id"], sub or "root", ok=resp.status_code < 400)
            return resp

        # 动态自定义注册服务透传池
        resp = await _forward_to_pool(registry, defn, f"/{sub}", request, caller=caller)
        _schedule_open_audit(caller, sid, sub or "root", ok=resp.status_code < 400)
        return resp

    app.state.open_gateway_unexpose_mcp = lambda sid, actor="admin": registry.set_expose_as_plugin(actor, sid, False)

    def _collect_linked_catalog_items() -> dict[str, list[dict[str, str]]]:
        linked: dict[str, list[dict[str, str]]] = {}
        try:
            cat_store = CatalogStore(engine)
            cat_store.ensure()
            all_rows = cat_store.list_all()
        except Exception:
            all_rows = []
        seen: set[tuple[str, str]] = set()
        for it in all_rows:
            item_id = str(it.get("item") or "").strip()
            if not item_id:
                continue
            reqs = list(it.get("required_services") or [])
            for sid in reqs:
                clean_sid = str(sid or "").strip().lower()
                if not clean_sid or (clean_sid, item_id) in seen:
                    continue
                seen.add((clean_sid, item_id))
                linked.setdefault(clean_sid, []).append(
                    {
                        "item": item_id,
                        "title": str(it.get("title") or item_id),
                        "category": str(it.get("category") or "skill"),
                    }
                )
        return linked

    def _compute_service_refs(
        linked_by_svc: dict[str, list[dict[str, str]]] | None = None,
    ) -> dict[str, list[dict[str, str]]]:
        snap_t = model_tiers_snapshot_fn()
        sys1_c = (
            snap_t.get("system_one_router")
            if isinstance(snap_t.get("system_one_router"), dict)
            else load_system_one_router_config(engine, snap_t.get("tiers") or [])
        )
        bindings_list = cap_bindings.list_bindings()
        defs = registry.list_definitions()
        _, s_refs = compute_resource_references(
            pool_map={},
            tier_defs=[],
            sys1_cfg=sys1_c,
            slot_bindings=bindings_list,
            open_services=defs,
        )
        linked_map = linked_by_svc if linked_by_svc is not None else _collect_linked_catalog_items()
        for defn in defs:
            sid = str(defn.get("id") or "").strip().lower()
            if not sid or defn.get("builtin"):
                continue
            for c_item in linked_map.get(sid, []):
                if c_item["item"] == f"open-svc-{sid}":
                    continue
                s_refs.setdefault(sid, []).append(
                    {
                        "kind": "catalog_item",
                        "id": c_item["item"],
                        "label": f"能力目录「{c_item['title']}」",
                    }
                )
        return s_refs

    async def ops_list_open_services(request: Request):
        _, err = await asyncio.to_thread(require_admin, request)
        if err is not None:
            return err
        force_ref = str(request.query_params.get("refresh") or "").lower() in ("1", "true", "yes")
        snap = await build_catalog_snapshot_async(
            registry,
            public_origin=public_origin,
            include_node_details=True,
            default_internal_token=service_token,
            force_refresh=force_ref,
        )
        cats, bindings, linked_map, preset_templates = await asyncio.gather(
            asyncio.to_thread(registry.list_categories),
            asyncio.to_thread(cap_bindings.list_bindings),
            asyncio.to_thread(_collect_linked_catalog_items),
            asyncio.to_thread(registry.list_preset_templates),
        )
        s_refs = await asyncio.to_thread(_compute_service_refs, linked_map)
        for item in snap:
            sid = item["id"]
            item["referenced_by"] = s_refs.get(sid, [])
            item["linked_capabilities"] = linked_map.get(sid, [])
        return {
            "ok": True,
            "public_origin": public_origin,
            "catalog_url": f"{public_origin.rstrip('/')}/services/platform/api/open/v1/catalog",
            "combo_mcp_url": f"{public_origin.rstrip('/')}/services/platform/api/open/v1/mcp?services=doc,idp,decision",
            "categories": cats,
            "capability_bindings": bindings,
            "preset_templates": preset_templates,
            "services": snap,
        }

    async def ops_parse_open_service_spec(request: Request):
        _, err = await asyncio.to_thread(require_admin, request)
        if err is not None:
            return err
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)
        try:
            draft = parse_api_import_spec(
                str(body.get("raw") if "raw" in body else (body.get("spec") or "")),
                str(body.get("format_hint") or ""),
            )
        except ValueError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        return {"ok": True, "draft": draft}

    async def ops_get_capability_bindings(request: Request):
        _, err = await asyncio.to_thread(require_admin, request)
        if err is not None:
            return err
        bindings = await asyncio.to_thread(cap_bindings.list_bindings)
        return {"ok": True, "bindings": bindings}

    async def ops_put_capability_bindings(request: Request):
        actor, err = await asyncio.to_thread(require_admin, request)
        if err is not None:
            return err
        assert actor is not None
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)
        updates = body.get("bindings") if isinstance(body.get("bindings"), dict) else body
        try:
            saved = await asyncio.to_thread(cap_bindings.save_bindings, actor, updates)
        except ValueError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        await asyncio.to_thread(audit.record, actor, "open_capability_bindings_update", "slots", {"count": len(saved)})
        return {"ok": True, "bindings": saved}

    async def ops_api_client_proxy(request: Request):
        """管理员专属 Scalar API Client 在线调试 SSRF 安全代理（兼容 ?scalar_url= 直通协议与 JSON 封装协议）。"""
        actor, err = await asyncio.to_thread(require_admin, request)
        if err is not None:
            return err
        assert actor is not None

        def _origin_key(raw_u: str) -> tuple[str, str, int] | None:
            try:
                p = urllib.parse.urlsplit(str(raw_u or "").strip())
                sch = (p.scheme or "").lower()
                host = (p.hostname or "").lower()
                if sch not in ("http", "https") or not host:
                    return None
                port = p.port or (443 if sch == "https" else 80)
                return (sch, host, int(port))
            except Exception:
                return None

        def _resolve_stored_credentials(
            debug_sid: str, debug_nid: str, target_url: str
        ) -> tuple[str, dict[str, str]]:
            target_orig = _origin_key(target_url)
            if target_orig is None:
                return "", {}
            s_tok = ""
            s_hdrs: dict[str, str] = {}
            allowed_origins: set[tuple[str, str, int]] = set()
            if debug_sid:
                d = registry.get_definition(debug_sid)
                if d:
                    cand_urls: list[str] = []
                    for key in ("url", "base_url", "upstream_url"):
                        if d.get(key):
                            cand_urls.append(str(d[key]))
                    if isinstance(d.get("urls"), list):
                        cand_urls.extend(str(u) for u in d["urls"] if u)
                    if isinstance(d.get("nodes"), list):
                        for node in d["nodes"]:
                            if isinstance(node, dict) and node.get("url"):
                                cand_urls.append(str(node["url"]))
                            elif isinstance(node, str) and node.strip():
                                cand_urls.append(node.strip())
                    for cu in cand_urls:
                        ok = _origin_key(cu)
                        if ok is not None:
                            allowed_origins.add(ok)
                    if target_orig in allowed_origins:
                        s_tok = str(d.get("auth_token") or (service_token if debug_sid == "doc" else "")).strip()
                        if isinstance(d.get("headers"), dict):
                            s_hdrs = {str(k): str(v) for k, v in d["headers"].items() if str(k).strip()}
            elif debug_nid:
                n = registry._lookup_model_pool_node(debug_nid)
                if n:
                    cand_urls = []
                    if n.get("api_base"):
                        cand_urls.append(str(n["api_base"]))
                    if isinstance(n.get("instances"), list):
                        for inst in n["instances"]:
                            if isinstance(inst, dict) and inst.get("api_base"):
                                cand_urls.append(str(inst["api_base"]))
                    for cu in cand_urls:
                        ok = _origin_key(cu)
                        if ok is not None:
                            allowed_origins.add(ok)
                    if target_orig in allowed_origins:
                        s_tok = str(n.get("api_key") or "").strip()
                        if isinstance(n.get("headers"), dict):
                            s_hdrs = {str(k): str(v) for k, v in n["headers"].items() if str(k).strip()}
            return s_tok, s_hdrs

        scalar_url = str(request.query_params.get("scalar_url") or "").strip()
        if scalar_url:
            debug_sid = str(
                request.headers.get("x-dsh-debug-service-id") or request.query_params.get("_dsh_service_id") or ""
            ).strip().lower()
            debug_nid = str(
                request.headers.get("x-dsh-debug-model-node-id") or request.query_params.get("_dsh_model_node_id") or ""
            ).strip()
            s_tok, s_hdrs = await asyncio.to_thread(_resolve_stored_credentials, debug_sid, debug_nid, scalar_url)
            skip_hdrs = {
                "host",
                "cookie",
                "origin",
                "referer",
                "content-length",
                "connection",
                "x-dsh-debug-service-id",
                "x-dsh-debug-model-node-id",
            }
            fwd_headers = {
                k: v
                for k, v in request.headers.items()
                if k.lower() not in skip_hdrs and not k.lower().startswith("sec-")
            }
            req_bytes = await request.body()
            try:
                res = await execute_admin_api_client_proxy(
                    client=get_shared_async_client(),
                    method=request.method,
                    target_url=scalar_url,
                    headers=fwd_headers,
                    query=None,
                    body_bytes=req_bytes,
                    validate_url_fn=validate_upstream_service_url,
                    stored_auth_token=s_tok,
                    stored_headers=s_hdrs,
                )
            except ValueError as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)
            await asyncio.to_thread(
                audit.record,
                actor,
                "admin_api_client_debug",
                debug_sid or debug_nid or scalar_url[:120],
                {"method": request.method, "status_code": res["status_code"], "ms": res["ms"]},
            )
            return Response(
                content=res["body_bytes"],
                status_code=res["status_code"],
                media_type=res["content_type"],
                headers={**res["headers"], "X-DSH-Proxy-Duration-Ms": str(res["ms"])},
            )

        if request.method != "POST":
            return JSONResponse({"error": "请提供 ?scalar_url= 参数或通过 POST 提交 JSON 调试请求"}, status_code=400)
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)

        debug_sid = str(body.get("service_id") or "").strip().lower()
        debug_nid = str(body.get("model_node_id") or "").strip()
        s_tok, s_hdrs = await asyncio.to_thread(
            _resolve_stored_credentials, debug_sid, debug_nid, str(body.get("url") or "")
        )

        raw_b = body.get("body")
        body_bytes: bytes | None = None
        req_hdrs = dict(body.get("headers") or {}) if isinstance(body.get("headers"), dict) else {}
        if body.get("body_base64"):
            try:
                body_bytes = base64.b64decode(str(body["body_base64"]), validate=False)
            except Exception:
                return JSONResponse({"error": "body_base64 解码失败"}, status_code=400)
        elif isinstance(raw_b, (dict, list)):
            body_bytes = json.dumps(raw_b, ensure_ascii=False).encode("utf-8")
            if not any(k.lower() == "content-type" for k in req_hdrs):
                req_hdrs["Content-Type"] = "application/json"
        elif isinstance(raw_b, str) and raw_b != "":
            body_bytes = raw_b.encode("utf-8")

        try:
            res = await execute_admin_api_client_proxy(
                client=get_shared_async_client(),
                method=str(body.get("method") or "GET"),
                target_url=str(body.get("url") or ""),
                headers=req_hdrs,
                query=body.get("query") if isinstance(body.get("query"), dict) else None,
                body_bytes=body_bytes,
                validate_url_fn=validate_upstream_service_url,
                stored_auth_token=s_tok,
                stored_headers=s_hdrs,
                timeout_sec=float(body.get("timeout_sec") or 30.0),
            )
        except ValueError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

        await asyncio.to_thread(
            audit.record,
            actor,
            "admin_api_client_debug",
            debug_sid or debug_nid or str(res.get("url") or "")[:120],
            {"method": res["method"], "status_code": res["status_code"], "ms": res["ms"]},
        )
        out_view = {k: v for k, v in res.items() if k != "body_bytes"}
        return out_view

    async def ops_probe_open_service(request: Request):
        """保存前草稿 URL 一键拨测（强制经 validate_upstream_service_url 防 SSRF，返回状态码、耗时与中文诊断）。"""
        _, err = await asyncio.to_thread(require_admin, request)
        if err is not None:
            return err
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)

        raw_url = str(body.get("url") or "").strip()
        if not raw_url and isinstance(body.get("urls"), list) and body["urls"]:
            raw_url = str(body["urls"][0] or "").strip()
        try:
            clean_url = validate_upstream_service_url(raw_url)
        except ValueError as exc:
            return JSONResponse({"ok": False, "error": str(exc), "diagnosis_zh": str(exc)}, status_code=400)

        sid = str(body.get("id") or body.get("service_id") or "").strip().lower()
        existing = await asyncio.to_thread(registry.get_definition, sid) if sid else None
        probe_adapter = str(body.get("adapter") or (existing or {}).get("adapter") or "").strip().lower()
        health_path = _effective_health_path(
            probe_adapter,
            [clean_url],
            str(body.get("health_path") or ""),
            str((existing or {}).get("health_path") or "/healthz"),
        )
        tok = str(body.get("auth_token") or "").strip()
        if tok == "******" and existing:
            tok = str(existing.get("auth_token") or "")
        elif not tok and sid == "doc":
            tok = service_token
        hdrs = _merge_upstream_headers(body.get("headers"), (existing or {}).get("headers"))

        if sid == "decision" and probe_adapter in ("", "system_one"):
            parsed_p = (urllib.parse.urlsplit(clean_url).path or "").rstrip("/")
            jev_targets = [clean_url] if parsed_p else [f"{clean_url}/v1/systemone", f"{clean_url}/evaluate"]
            jev_headers = _build_probe_headers(clean_url, tok, hdrs)
            jev_body = {"state": "ping", "questions": {"ok": {"type": "noul", "instructions": "health ping"}}}
            t0 = time.monotonic()
            cli = get_shared_async_client()
            try:
                resp_j = None
                for idx, jt in enumerate(jev_targets):
                    resp_j = await cli.post(jt, json=jev_body, headers=jev_headers, timeout=4.0)
                    if resp_j.status_code in (404, 405) and idx + 1 < len(jev_targets):
                        continue
                    break
                if resp_j is not None and 200 <= resp_j.status_code < 400:
                    return {
                        "ok": True,
                        "url": clean_url,
                        "health_path": parsed_p or "/v1/systemone",
                        "status_code": resp_j.status_code,
                        "ms": int((time.monotonic() - t0) * 1000),
                        "diagnosis_zh": f"Jev / System-One 接口连通正常（HTTP {resp_j.status_code}）",
                    }
            except Exception:
                pass

        res = await _probe_node_async(clean_url, health_path, tok, hdrs)
        return {
            "ok": bool(res.get("ok")),
            "url": clean_url,
            "health_path": health_path,
            "status_code": res.get("status_code"),
            "ms": res.get("ms", 0),
            "diagnosis_zh": res.get("diagnosis_zh") or "",
        }

    async def ops_upsert_open_service(request: Request):
        actor, err = await asyncio.to_thread(require_admin, request)
        if err is not None:
            return err
        assert actor is not None
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)
        try:
            saved = await asyncio.to_thread(registry.upsert_service, actor, body)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        await asyncio.to_thread(
            audit.record,
            actor,
            "open_service_upsert",
            saved["id"],
            {
                "title": saved["title"],
                "urls_cnt": len(saved.get("urls") or []),
                "builtin": saved["builtin"],
                "adapter": saved.get("adapter") or "",
            },
        )
        safe_saved = {k: v for k, v in saved.items() if k != "auth_token"}
        safe_saved["has_auth_token"] = bool(saved.get("auth_token"))
        safe_saved["headers"] = _mask_upstream_headers(saved.get("headers"))
        safe_saved["instances"] = _mask_service_instances(saved.get("instances"))
        return {"ok": True, "service": safe_saved}

    async def ops_delete_open_service(service_id: str, request: Request):
        actor, err = await asyncio.to_thread(require_admin, request)
        if err is not None:
            return err
        assert actor is not None
        sid = str(service_id or "").strip().lower()
        s_refs = await asyncio.to_thread(_compute_service_refs)
        refs = s_refs.get(sid) or []
        if refs:
            labels = "、".join(r["label"] for r in refs)
            return JSONResponse(
                {
                    "error": f"服务 '{sid}' 正被 {labels} 引用，请先解绑后再删除或重置",
                    "referenced_by": refs,
                },
                status_code=409,
            )
        try:
            ok = await asyncio.to_thread(registry.delete_or_reset_service, actor, service_id)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        if not ok:
            return JSONResponse({"error": "未找到对应的自定义服务或节点覆盖配置"}, status_code=404)
        await asyncio.to_thread(audit.record, actor, "open_service_delete", service_id, {})
        return {"ok": True, "id": service_id}

    async def ops_list_open_categories(request: Request):
        _, err = await asyncio.to_thread(require_admin, request)
        if err is not None:
            return err
        cats = await asyncio.to_thread(registry.list_categories)
        return {"ok": True, "categories": cats}

    async def ops_create_open_category(request: Request):
        actor, err = await asyncio.to_thread(require_admin, request)
        if err is not None:
            return err
        assert actor is not None
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)
        try:
            saved = await asyncio.to_thread(
                registry.upsert_category,
                str(body.get("category_id") or body.get("id") or ""),
                str(body.get("title") or ""),
                int(body.get("sort_order") if body.get("sort_order") is not None else 100),
            )
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        await asyncio.to_thread(audit.record, actor, "open_category_upsert", saved["category_id"], {"title": saved["title"], "sort_order": saved["sort_order"]})
        return {"ok": True, "category": saved}

    async def ops_update_open_category(category_id: str, request: Request):
        actor, err = await asyncio.to_thread(require_admin, request)
        if err is not None:
            return err
        assert actor is not None
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)
        try:
            saved = await asyncio.to_thread(
                registry.upsert_category,
                category_id,
                str(body.get("title") or ""),
                int(body.get("sort_order") if body.get("sort_order") is not None else 100),
            )
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        await asyncio.to_thread(audit.record, actor, "open_category_upsert", saved["category_id"], {"title": saved["title"], "sort_order": saved["sort_order"]})
        return {"ok": True, "category": saved}

    async def ops_delete_open_category(category_id: str, request: Request):
        actor, err = await asyncio.to_thread(require_admin, request)
        if err is not None:
            return err
        assert actor is not None
        try:
            await asyncio.to_thread(registry.delete_category, category_id)
        except LookupError as exc:
            return JSONResponse({"error": str(exc)}, status_code=404)
        except ValueError as exc:
            return JSONResponse({"error": str(exc), "code": "category_not_empty"}, status_code=409)
        await asyncio.to_thread(audit.record, actor, "open_category_delete", category_id, {})
        return {"ok": True, "category_id": category_id}

    async def _debug_service_mcp(
        service_id: str,
        *,
        actor: str,
        call_tool: dict | None = None,
        read_resource: dict | None = None,
        get_prompt: dict | None = None,
    ) -> dict | None:
        sid_clean = str(service_id or "").strip().lower()
        defn = await asyncio.to_thread(registry.get_definition, sid_clean)
        if defn is None:
            return None
        if not defn.get("builtin") and defn.get("upstream_mcp_path"):
            from app.mcp_probe import probe_mcp_http

            candidates = registry.pool.order_candidates(defn.get("urls") or [])
            if not candidates:
                return {
                    "ok": False,
                    "ms": 0,
                    "error": f"公共服务「{defn.get('title') or sid_clean}」尚未配置后端节点地址",
                    "tools": [],
                    "resources": [],
                    "prompts": [],
                }
            target_mcp_url = f"{candidates[0].rstrip('/')}/{str(defn['upstream_mcp_path']).lstrip('/')}"
            up_hdrs: dict[str, str] = {}
            for pk, pv in (defn.get("headers") or {}).items():
                if str(pk).strip():
                    up_hdrs[str(pk).strip()] = str(pv)
            tok = str(defn.get("auth_token") or "").strip()
            auth_mode = str(defn.get("auth_mode") or "").strip().lower()
            if auth_mode in ("", "bearer") and tok and not any(k.lower() == "authorization" for k in up_hdrs):
                up_hdrs["Authorization"] = f"Bearer {tok}"
            try:
                return await probe_mcp_http(
                    url=target_mcp_url,
                    headers=up_hdrs,
                    transport="streamable-http",
                    call_tool=call_tool,
                    read_resource=read_resource,
                    get_prompt=get_prompt,
                    timeout_sec=25.0,
                )
            except Exception as exc:
                return {
                    "ok": False,
                    "ms": 0,
                    "error": f"上游原生 MCP 探测失败：{exc}",
                    "tools": [],
                    "resources": [],
                    "prompts": [],
                }
        t0 = time.monotonic()
        tools_out = [
            {
                "name": str(t.get("name") or "")[:80],
                "description": str(t.get("description") or "")[:200],
                "inputSchema": (
                    t.get("inputSchema")
                    if isinstance(t.get("inputSchema"), dict)
                    else {"type": "object", "properties": {}}
                ),
            }
            for t in (defn.get("mcp_tools") or [])[:60]
            if isinstance(t, dict) and t.get("name")
        ]
        server_info = {
            "name": f"dsh-open-{sid_clean}",
            "version": "1.0.0",
            "title": str(defn.get("title") or sid_clean),
        }
        if isinstance(call_tool, dict) and str(call_tool.get("name") or "").strip():
            call_name = str(call_tool["name"]).strip()
            call_args = call_tool.get("arguments") if isinstance(call_tool.get("arguments"), dict) else {}
            caller = {
                "kind": "admin",
                "actor": actor,
                "key_id": "ops-admin",
                "name": "Ops MCP Debugger",
                "privileged_idp": True,
                "username": actor,
                "subjects": [],
            }
            try:
                call_res = await _call_domain_mcp_tool(caller, call_name, call_args)
            except ValueError as exc:
                call_res = {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                }
            except Exception as exc:
                call_res = {
                    "content": [{"type": "text", "text": f"调用上游服务异常：{exc}"}],
                    "isError": True,
                }
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            return {
                "ok": not bool(call_res.get("isError")),
                "ms": elapsed_ms,
                "transport": "streamable-http",
                "protocol_version": "2025-03-26",
                "server_info": server_info,
                "tool_count": len(tools_out),
                "tools": tools_out,
                "resources": [],
                "prompts": [],
                "call_result": call_res,
            }
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        return {
            "ok": True,
            "ms": elapsed_ms,
            "transport": "streamable-http",
            "protocol_version": "2025-03-26",
            "server_info": server_info,
            "tool_count": len(tools_out),
            "tools": tools_out,
            "resources": [],
            "prompts": [],
        }

    app.state.open_gateway_debug_mcp = _debug_service_mcp

    async def open_service_root(service_id: str, request: Request):
        return await open_service_rest(service_id, "", request)

    app.add_api_route(prefix + "/api/open/v1/catalog", open_catalog, methods=["GET"])
    app.add_api_route(prefix + "/api/open/v1/mcp", open_combo_mcp, methods=["POST"])
    app.add_api_route(prefix + "/api/open/v1/{service_id}/mcp", open_service_mcp, methods=["POST"])
    app.add_api_route(
        prefix + "/api/open/v1/{service_id}",
        open_service_root,
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
    )
    app.add_api_route(
        prefix + "/api/open/v1/{service_id}/{action_path:path}",
        open_service_rest,
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
    )
    app.add_api_route(prefix + "/api/admin/open-services", ops_list_open_services, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/open-services/probe", ops_probe_open_service, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/open-services/parse-spec", ops_parse_open_service_spec, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/open-services", ops_upsert_open_service, methods=["POST"])
    app.add_api_route(
        prefix + "/api/admin/open-services/{service_id}",
        ops_delete_open_service,
        methods=["DELETE"],
    )
    app.add_api_route(prefix + "/api/admin/open-capability-bindings", ops_get_capability_bindings, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/open-capability-bindings", ops_put_capability_bindings, methods=["PUT"])
    app.add_api_route(
        prefix + "/api/admin/api-client/proxy",
        ops_api_client_proxy,
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
    )
    app.add_api_route(prefix + "/api/admin/open-categories", ops_list_open_categories, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/open-categories", ops_create_open_category, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/open-categories/{category_id}", ops_update_open_category, methods=["PUT"])
    app.add_api_route(prefix + "/api/admin/open-categories/{category_id}", ops_delete_open_category, methods=["DELETE"])
