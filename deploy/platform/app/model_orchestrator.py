"""统一服务与模型资源编排器（资源池 -> 动态逻辑模型档位 CRUD/排序 -> 可选 System-One 前置路由 -> 全局韧性与影响面分析）。

设计原则：
1. 出厂默认提供 dsh-fast（极速，reasoning_effort=none）与 dsh-default（思考，reasoning_effort=high）两个种子模板，
   不单独预设多模态视觉模型池（对话档位原生声明 text + image 输入）；管理员可在 /ops 自由增删改排任意逻辑档位；
2. 思考强度统一采用业界通用标准参数 reasoning_effort（"" 跟随模型默认 / none / minimal / low / medium / high / xhigh），
   清退自造方言映射；厂商特定扩充参数统一走结构化 extra_body；
3. 统一处理多协议前缀（openai / anthropic / deepseek / dashscope / volcengine / ollama_chat）、
   四种显式鉴权模式（bearer / custom_headers / query / none，无 api_key 时绝不注入伪造 Bearer 头）与多节点端点权重；
4. System-One 前置路由支持独立启停、绑定资源库任一模型节点或外部决策服务、在线单句试路由；
5. 提供网关全局韧性配置（timeout_sec / num_retries / allowed_fails / cooldown_sec）与资源被引用影响面清单。
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import urllib.parse
from typing import Any

import httpx

from app.foundation import (
    ConfigStore,
    get_product_name,
    parse_fast_mode_ptc_default,
    scrub_secrets,
)

MODEL_TIER_DEFS_KEY = "model_tier_defs"
SYSTEM_ONE_ROUTER_KEY = "system_one_router"
GATEWAY_RESILIENCE_KEY = "gateway_resilience"

TIER_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,47}$")
ROUTING_STRATEGIES = (
    "prefix-affinity",
    "simple-shuffle",
    "least-busy",
    "latency-based-routing",
    "priority-failover",
)
REASONING_EFFORTS = ("", "none", "minimal", "low", "medium", "high", "xhigh")
LLM_PROTOCOLS = ("openai", "anthropic", "deepseek", "dashscope", "volcengine", "ollama_chat")
AUTH_MODES = ("bearer", "custom_headers", "query", "none")
NO_BEARER_SENTINEL = "__dsh_no_bearer__"

DEFAULT_SYSTEM_ONE_RULE_PROMPT = (
    "该请求是否涉及复杂多步逻辑推理、数学财务核算、跨文档综合分析或深度架构方案设计，因而需要升档至深度思考模型处理？"
)

DEFAULT_GATEWAY_RESILIENCE: dict[str, int] = {
    "timeout_sec": 120,
    "num_retries": 2,
    "allowed_fails": 2,
    "cooldown_sec": 15,
}


def normalize_protocol(raw_proto: Any) -> str:
    clean = str(raw_proto or "openai").strip().lower()
    return clean if clean in LLM_PROTOCOLS else "openai"


def parse_pool_records(raw_val: Any) -> list[dict]:
    """解析环境变量或 ConfigStore 中的模型节点 JSON 列表。"""
    if isinstance(raw_val, list):
        items = raw_val
    else:
        try:
            items = json.loads(raw_val or "[]")
        except (TypeError, ValueError):
            items = []
    if not isinstance(items, list):
        return []
    return [x for x in items if isinstance(x, dict) and x.get("id")]


def merge_env_and_stored_pool(env_models_raw: Any, stored_records_raw: Any) -> dict[str, dict]:
    """同源合并环境变量初始种子与平台库覆盖/新增记录（含 _deleted 墓碑剔除）。"""
    stored = parse_pool_records(stored_records_raw)
    deleted_ids = {str(x["id"]).strip() for x in stored if x.get("_deleted")}
    merged: dict[str, dict] = {}
    for m in parse_pool_records(env_models_raw):
        mid = str(m["id"]).strip()
        if mid and mid not in deleted_ids:
            merged[mid] = dict(m)
    for m in stored:
        if m.get("_deleted"):
            continue
        mid = str(m["id"]).strip()
        if mid:
            merged[mid] = dict(m)
    return merged


def format_litellm_model(upstream: str, protocol: Any = "openai") -> str:
    u = str(upstream or "").strip()
    if not u:
        return "openai/"
    if "/" in u:
        head = u.split("/", 1)[0].strip().lower()
        if head in LLM_PROTOCOLS:
            return u
    return f"{normalize_protocol(protocol)}/{u}"


def strip_litellm_protocol_prefix(upstream: str) -> str:
    """剥离 LiteLLM 协议前缀（如 openai/qwen38-flash -> qwen38-flash），保留真实上游模型 ID。"""
    u = str(upstream or "").strip()
    if "/" in u:
        head, tail = u.split("/", 1)
        if head.strip().lower() in LLM_PROTOCOLS and tail.strip():
            return tail.strip()
    return u


def normalize_auth_mode(raw_mode: Any, *, has_api_key: bool = False, has_headers: bool = False, has_query: bool = False) -> str:
    clean = str(raw_mode or "").strip().lower()
    if clean in AUTH_MODES:
        return clean
    if has_api_key:
        return "bearer"
    if has_headers:
        return "custom_headers"
    if has_query:
        return "query"
    return "bearer"


def normalize_reasoning_effort(raw_val: Any, *, tier_id: str = "", legacy_thinking_mode: Any = "") -> str:
    """将思考强度统一规整为标准 OpenAI / LiteLLM `reasoning_effort` 取值（空串表示跟随模型默认不传参）。"""
    clean = str(raw_val).strip().lower() if raw_val is not None else ""
    if raw_val is not None and clean != "":
        if clean in REASONING_EFFORTS:
            return clean
        if clean in ("off", "force_off"):
            return "none"
        if clean in ("on", "force_on"):
            return "high"
        if clean in ("auto", "passthrough"):
            return ""
    legacy = str(legacy_thinking_mode or "").strip().lower()
    if legacy in ("off", "force_off"):
        return "none"
    if legacy in ("on", "force_on"):
        return "high"
    if legacy in ("auto", "passthrough"):
        return ""
    if raw_val is None and not legacy:
        if tier_id == "dsh-fast":
            return "none"
        if tier_id == "dsh-default":
            return "high"
    return ""


def normalize_model_api_base(raw_url: str) -> str:
    """将完整端点（如 .../chat/completions、.../messages 或 .../models）或根路径规整为 api_base（保留 query 参数）。"""
    clean = str(raw_url or "").strip()
    if not clean:
        return ""
    if "?" in clean:
        path_part, q_part = clean.split("?", 1)
    else:
        path_part, q_part = clean, ""
    path_part = path_part.rstrip("/")
    for suffix in ("/v1/messages", "/messages", "/chat/completions", "/models"):
        if path_part.endswith(suffix):
            path_part = path_part[: -len(suffix)].rstrip("/")
            break
    return f"{path_part}?{q_part}" if q_part else path_part


def is_exact_custom_llm_endpoint(raw_url: str, protocol: str = "openai") -> bool:
    """判断是否为非标完整推理端点（例如 /llm/qwen38/flash），交由 LiteLLM SDK 追加 /chat/completions 或 /messages 会导致 404。"""
    clean = str(raw_url or "").strip()
    if not clean or clean.startswith("os.environ/"):
        return False
    parsed = urllib.parse.urlsplit(clean)
    if not parsed.scheme or not parsed.netloc:
        return False
    path = parsed.path.rstrip("/")
    if not path:
        return False
    path_low = path.lower()
    proto = normalize_protocol(protocol)
    if proto == "anthropic":
        return not (
            path_low.endswith("/v1")
            or path_low.endswith("/v1/messages")
            or path_low.endswith("/messages")
        )
    return not (
        path_low.endswith("/v1")
        or path_low.endswith("/chat/completions")
        or path_low.endswith("/models")
    )


def resolve_exact_llm_target_url(raw_url: str, protocol: str = "openai") -> str:
    """解析模型探测与直接调用的目标完整 URL：已填完整接口路径时 100% 原样直连不拼接，仅对裸根域名或 /v1 兼容补全后缀。"""
    clean = str(raw_url or "").strip()
    if not clean:
        return ""
    parsed = urllib.parse.urlsplit(clean)
    path = parsed.path.rstrip("/")
    path_low = path.lower()
    proto = normalize_protocol(protocol)

    def _rebuild(new_path: str) -> str:
        return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, new_path, parsed.query, parsed.fragment))

    if proto == "anthropic":
        if path_low.endswith("/messages"):
            return _rebuild(path)
        if not path:
            return _rebuild("/v1/messages")
        if re.fullmatch(r"/(?:api/)?v\d+", path, re.IGNORECASE) or path_low.endswith("/v1"):
            return _rebuild(f"{path}/messages")
        return clean

    if path_low.endswith("/chat/completions"):
        return _rebuild(path)
    if not path:
        return _rebuild("/v1/chat/completions")
    if re.fullmatch(r"/(?:api/)?v\d+", path, re.IGNORECASE) or path_low.endswith("/v1"):
        return _rebuild(f"{path}/chat/completions")
    if path_low.endswith("/models"):
        return _rebuild(f"{path[: -len('/models')]}/chat/completions")
    return clean


def append_query_params(url: str, query_params: dict[str, str] | None) -> str:
    """将结构化 query_params 非破坏性地拼入 URL（保留原始端点与既有 query）。"""
    base = str(url or "").strip()
    if not base or base.startswith("os.environ/") or not isinstance(query_params, dict) or not query_params:
        return base
    cleaned = {str(k).strip(): str(v) for k, v in query_params.items() if str(k).strip()}
    if not cleaned:
        return base
    parsed = urllib.parse.urlsplit(base)
    existing = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    merged = dict(existing)
    merged.update(cleaned)
    new_q = urllib.parse.urlencode(list(merged.items()))
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, new_q, parsed.fragment))


def parse_env_extra_headers(raw_env: str | None = None) -> dict[str, str]:
    """解析 LLM_UPSTREAM_EXTRA_HEADERS 环境变量中的 JSON 请求头字典。"""
    src = (os.environ.get("LLM_UPSTREAM_EXTRA_HEADERS") if raw_env is None else raw_env) or ""
    raw = str(src).strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {str(k).strip(): str(v) for k, v in parsed.items() if str(k).strip()}


def build_direct_llm_headers(
    *,
    protocol: str = "openai",
    auth_mode: str = "bearer",
    node_headers: dict[str, str] | None = None,
    default_api_key: str = "",
    endpoint_api_key: str = "",
    env_extra_headers: dict[str, str] | None = None,
    include_content_type: bool = True,
) -> dict[str, str]:
    """构建直连上游模型端点的标准请求头（与模型接口调试 100% 同源，绝不泄漏伪造 Bearer 哨兵值）。"""
    proto = normalize_protocol(protocol)
    headers: dict[str, str] = {}
    if include_content_type:
        headers["Content-Type"] = "application/json"
    if isinstance(env_extra_headers, dict):
        for k, v in env_extra_headers.items():
            ck = str(k or "").strip()
            if ck:
                headers[ck] = str(v)
    if isinstance(node_headers, dict):
        for k, v in node_headers.items():
            ck = str(k or "").strip()
            if ck:
                headers[ck] = str(v)

    ep_key = str(endpoint_api_key or "").strip()
    def_key = str(default_api_key or "").strip()
    if ep_key in (NO_BEARER_SENTINEL, "dsh-no-bearer"):
        ep_key = ""
    if def_key in (NO_BEARER_SENTINEL, "dsh-no-bearer"):
        def_key = ""

    mode = normalize_auth_mode(
        auth_mode,
        has_api_key=bool(ep_key or def_key),
        has_headers=bool(node_headers or env_extra_headers),
    )
    eff_key = (ep_key or def_key) if mode == "bearer" else ""
    if eff_key:
        if proto == "anthropic":
            if not any(k.lower() in ("x-api-key", "authorization") for k in headers):
                headers["x-api-key"] = eff_key
        elif not any(k.lower() == "authorization" for k in headers):
            headers["Authorization"] = f"Bearer {eff_key}"
    if proto == "anthropic":
        headers.setdefault("anthropic-version", "2023-06-01")
    return headers


def _extract_raw_node_endpoints(node: dict[str, Any]) -> list[dict[str, Any]]:
    """提取模型节点的全部原始端点条目（支持 endpoints 数组与单 endpoint_url/base_url）。"""
    raw_eps = node.get("endpoints") if isinstance(node.get("endpoints"), list) else []
    try:
        fallback_w = max(1, min(100, int(node.get("weight") or 1)))
    except (TypeError, ValueError):
        fallback_w = 1
    out: list[dict[str, Any]] = []
    for ep in raw_eps:
        if isinstance(ep, dict):
            u = str(ep.get("url") or ep.get("endpoint_url") or "").strip().rstrip("/")
            if not u:
                continue
            try:
                w = max(1, min(100, int(ep.get("weight") or fallback_w)))
            except (TypeError, ValueError):
                w = fallback_w
            item: dict[str, Any] = {"url": u, "weight": w}
            ep_key = str(ep.get("api_key") or "").strip()
            if ep_key:
                item["api_key"] = ep_key
            out.append(item)
        elif isinstance(ep, str) and ep.strip():
            out.append({"url": ep.strip().rstrip("/"), "weight": fallback_w})
    if out:
        return out
    single = str(node.get("endpoint_url") or node.get("base_url") or "").strip().rstrip("/")
    if single:
        return [{"url": single, "weight": fallback_w}]
    return []


def tier_has_exact_custom_llm_endpoint(bound_nodes: list[dict[str, Any]] | None) -> bool:
    """检查逻辑档位绑定的任一模型节点是否包含非标精确端点 URL（如 /llm/qwen38/flash）。"""
    if not isinstance(bound_nodes, list):
        return False
    for node in bound_nodes:
        if not isinstance(node, dict):
            continue
        proto = normalize_protocol(node.get("protocol"))
        for ep in _extract_raw_node_endpoints(node):
            if is_exact_custom_llm_endpoint(str(ep.get("url") or ""), proto):
                return True
    return False


def expand_exact_llm_candidates(bound_nodes: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """将逻辑档位绑定的全部模型节点及多实例端点展开为直连负载均衡候选列表（兼容非标与标准端点混编）。"""
    if not isinstance(bound_nodes, list):
        return []
    candidates: list[dict[str, Any]] = []
    for idx, node in enumerate(bound_nodes):
        if not isinstance(node, dict):
            continue
        node_id = str(node.get("id") or f"node-{idx}").strip()
        proto = normalize_protocol(node.get("protocol"))
        upstream = strip_litellm_protocol_prefix(str(node.get("upstream") or node_id).strip())
        q_params = (
            {str(k).strip(): str(v) for k, v in node["query_params"].items() if str(k).strip()}
            if isinstance(node.get("query_params"), dict)
            else {}
        )
        hdrs = (
            {str(k).strip(): str(v) for k, v in node["headers"].items() if str(k).strip()}
            if isinstance(node.get("headers"), dict)
            else {}
        )
        def_key = str(node.get("api_key") or "").strip()
        default_body = dict(node["default_body"]) if isinstance(node.get("default_body"), dict) else {}
        eps = _extract_raw_node_endpoints(node)
        if not eps:
            continue
        try:
            node_w = max(1, min(100, int(node.get("weight") or 1)))
        except (TypeError, ValueError):
            node_w = 1
        raw_tier_w = node.get("tier_weight")
        tier_w: int | None = None
        if raw_tier_w is not None:
            try:
                tier_w = max(1, min(100, int(raw_tier_w)))
            except (TypeError, ValueError):
                tier_w = None

        auth_mode = normalize_auth_mode(
            node.get("auth_mode"),
            has_api_key=bool(def_key or any(ep.get("api_key") for ep in eps)),
            has_headers=bool(hdrs),
            has_query=bool(q_params),
        )
        for ep_idx, ep in enumerate(eps):
            ep_url = str(ep.get("url") or "").strip()
            if not ep_url or ep_url.startswith("os.environ/"):
                continue
            target_url = append_query_params(resolve_exact_llm_target_url(ep_url, proto), q_params)
            if not target_url:
                continue
            try:
                ep_w = max(1, min(100, int(ep.get("weight") or node_w)))
            except (TypeError, ValueError):
                ep_w = node_w
            if len(eps) == 1:
                eff_w = tier_w if (tier_w is not None and tier_w != node_w) else ep_w
            elif tier_w is not None and tier_w != node_w:
                eff_w = max(1, min(10000, ep_w * tier_w))
            else:
                eff_w = ep_w

            candidates.append(
                {
                    "key": f"{node_id}|{ep_idx}|{target_url}",
                    "node_id": node_id,
                    "node": node,
                    "endpoint_url": ep_url,
                    "target_url": target_url,
                    "protocol": proto,
                    "upstream": upstream,
                    "weight": max(1, int(eff_w)),
                    "api_key": str(ep.get("api_key") or "").strip(),
                    "default_api_key": def_key,
                    "headers": hdrs,
                    "query_params": q_params,
                    "auth_mode": auth_mode,
                    "default_body": default_body,
                    "reasoning_effort": str(node.get("reasoning_effort") or "").strip(),
                    "thinking_mode": str(node.get("thinking_mode") or "").strip(),
                }
            )
    return candidates


def _derive_short_name(tier_id: str, full_name: str, explicit_short: str = "") -> str:
    s = str(explicit_short or "").strip()
    if s:
        return s[:24]
    fn = str(full_name or "").strip()
    if "·" in fn:
        fn = fn.split("·")[-1].strip()
    for suffix in ("模式", "对话池", "理解池", "模型池"):
        if len(fn) > len(suffix) + 1 and fn.endswith(suffix):
            fn = fn[: -len(suffix)].strip()
            break
    if fn:
        return fn[:24]
    if tier_id == "dsh-fast":
        return "极速"
    if tier_id == "dsh-default":
        return "思考"
    return tier_id[:24]


def _seed_tier_metadata(tier_id: str, fast_ptc_default: bool, default_env_model: str, idx: int) -> dict[str, Any]:
    if tier_id == "dsh-fast":
        return {
            "short_name": "极速",
            "description": "快速响应日常办公问答、资料检索与多工具并发执行（支持图文输入）",
            "sort_order": 10,
            "enabled": True,
            "visible_in_chat": True,
            "is_default": default_env_model == "dsh-fast",
            "reasoning_effort": "none",
            "ptc_enabled": bool(fast_ptc_default),
            "routing_strategy": "prefix-affinity",
        }
    if tier_id == "dsh-default":
        return {
            "short_name": "思考",
            "description": "深度思考推理、复杂材料综合分析与长文架构（支持图文输入）",
            "sort_order": 20,
            "enabled": True,
            "visible_in_chat": True,
            "is_default": default_env_model == "dsh-default",
            "reasoning_effort": "high",
            "ptc_enabled": False,
            "routing_strategy": "prefix-affinity",
        }
    return {
        "short_name": "",
        "description": "自定义逻辑模型路由池",
        "sort_order": 30 + idx * 10,
        "enabled": True,
        "visible_in_chat": True,
        "is_default": default_env_model == tier_id,
        "reasoning_effort": "",
        "ptc_enabled": False,
        "routing_strategy": "simple-shuffle",
    }


def normalize_tier_def_entry(
    raw: dict[str, Any],
    *,
    prod_name: str,
    pool_map: dict[str, dict[str, Any]],
    fallback_sort: int = 100,
) -> dict[str, Any]:
    tid = str(raw.get("id") or "").strip().lower()
    if not TIER_ID_RE.match(tid):
        raise ValueError(f"逻辑档位标识 '{tid}' 不合法（须以小写字母开头，仅含小写字母、数字、连字符或下划线，长度 2~48）")

    raw_name = str(raw.get("name") or tid).strip()[:80]
    if prod_name and prod_name != "渝电小信" and "渝电小信" in raw_name:
        raw_name = raw_name.replace("渝电小信", prod_name)

    short_name = _derive_short_name(tid, raw_name, str(raw.get("short_name") or ""))
    desc = str(raw.get("description") or "").strip()[:200]
    try:
        sort_order = max(0, min(9999, int(raw.get("sort_order") if raw.get("sort_order") is not None else fallback_sort)))
    except (TypeError, ValueError):
        sort_order = fallback_sort

    enabled = bool(raw.get("enabled", True))
    visible_in_chat = bool(raw.get("visible_in_chat", True))
    is_default = bool(raw.get("is_default", False))

    r_strat = str(raw.get("routing_strategy") or "simple-shuffle").strip().lower()
    if r_strat not in ROUTING_STRATEGIES:
        r_strat = "simple-shuffle"

    r_effort = normalize_reasoning_effort(
        raw.get("reasoning_effort") if "reasoning_effort" in raw else None,
        tier_id=tid,
        legacy_thinking_mode=raw.get("thinking_mode"),
    )

    raw_extra = raw.get("extra_body")
    if raw_extra in (None, ""):
        extra_body: dict[str, Any] = {}
    elif isinstance(raw_extra, str):
        try:
            parsed_eb = json.loads(raw_extra)
        except ValueError as exc:
            raise ValueError(f"档位 '{tid}' 的 extra_body 必须是合法 JSON 对象：{exc}") from exc
        if not isinstance(parsed_eb, dict):
            raise ValueError(f"档位 '{tid}' 的 extra_body 顶层必须是 JSON 对象")
        extra_body = parsed_eb
    elif isinstance(raw_extra, dict):
        extra_body = dict(raw_extra)
    else:
        raise ValueError(f"档位 '{tid}' 的 extra_body 必须是 JSON 对象")

    raw_nodes = raw.get("nodes")
    norm_nodes: list[dict[str, Any]] = []
    seen_nids: set[str] = set()
    if isinstance(raw_nodes, list):
        for n_entry in raw_nodes:
            if isinstance(n_entry, str):
                nid = n_entry.strip()
                w = int((pool_map.get(nid) or {}).get("weight") or 1)
            elif isinstance(n_entry, dict):
                nid = str(n_entry.get("id") or n_entry.get("node_id") or "").strip()
                try:
                    w = int(n_entry.get("weight") or (pool_map.get(nid) or {}).get("weight") or 1)
                except (TypeError, ValueError):
                    w = 1
            else:
                continue
            if not nid or nid in seen_nids:
                continue
            if pool_map and nid not in pool_map:
                continue
            seen_nids.add(nid)
            norm_nodes.append({"id": nid, "weight": max(1, min(100, w))})

    fb_tier = str(raw.get("fallbackTier") if "fallbackTier" in raw else (raw.get("fallback_tier") or "")).strip().lower()
    if fb_tier == tid:
        fb_tier = ""

    try:
        ctx_win = int(raw.get("contextWindow") or 128000)
    except (TypeError, ValueError):
        ctx_win = 128000
    node_windows: list[int] = []
    for n in norm_nodes:
        p_entry = (pool_map or {}).get(n["id"]) or {}
        try:
            nw = int(p_entry.get("contextWindow") or 0)
            if nw >= 4096:
                node_windows.append(nw)
        except (TypeError, ValueError):
            pass
    if node_windows:
        ctx_win = min(node_windows)

    return {
        "id": tid,
        "name": raw_name,
        "short_name": short_name,
        "description": desc,
        "sort_order": sort_order,
        "enabled": enabled,
        "visible_in_chat": visible_in_chat,
        "is_default": is_default,
        "nodes": norm_nodes,
        "routing_strategy": r_strat,
        "fallbackTier": fb_tier,
        "reasoning_effort": r_effort,
        "extra_body": extra_body,
        "ptc_enabled": bool(raw.get("ptc_enabled", False)),
        "contextWindow": ctx_win,
        **({"default": raw["default"]} if raw.get("default") else {}),
    }


def _inherit_fallback_context_windows(tiers: list[dict[str, Any]]) -> None:
    """未直绑算力节点的逻辑档位沿 fallbackTier 多跳无环回溯（或主默认有节点档位）对齐真实上下文窗口。"""
    by_id = {t["id"]: t for t in tiers if isinstance(t, dict) and t.get("id")}
    primary_bound_win = 0
    for cand in tiers:
        if cand.get("is_default") and cand.get("nodes") and int(cand.get("contextWindow") or 0) >= 4096:
            primary_bound_win = int(cand["contextWindow"])
            break
    if not primary_bound_win:
        for cand in tiers:
            if cand.get("enabled", True) and cand.get("nodes") and int(cand.get("contextWindow") or 0) >= 4096:
                primary_bound_win = int(cand["contextWindow"])
                break

    for t in tiers:
        if t.get("nodes"):
            continue
        visited = {t["id"]}
        cur_fb_id = str(t.get("fallbackTier") or "").strip()
        resolved_win = 0
        while cur_fb_id and cur_fb_id not in visited:
            visited.add(cur_fb_id)
            fb = by_id.get(cur_fb_id)
            if not fb:
                break
            if fb.get("nodes") and int(fb.get("contextWindow") or 0) >= 4096:
                resolved_win = int(fb["contextWindow"])
                break
            cur_fb_id = str(fb.get("fallbackTier") or "").strip()
        if not resolved_win and primary_bound_win >= 4096:
            resolved_win = primary_bound_win
        if resolved_win >= 4096:
            t["contextWindow"] = resolved_win


def load_dynamic_tier_defs(
    engine,
    *,
    default_seed_tiers: list[dict[str, Any]],
    env_tiers_json: str,
    default_env_model: str,
    pool_map: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """加载完整逻辑模型档位定义列表（若尚未保存自定义列表则从种子与存量路由平滑水合）。"""
    prod = get_product_name(engine)
    conf_all = ConfigStore(engine).get_all()
    fast_ptc_default = parse_fast_mode_ptc_default(conf_all.get("fast_mode_ptc_default"))

    raw_saved = conf_all.get(MODEL_TIER_DEFS_KEY)
    if raw_saved:
        try:
            parsed_list = json.loads(raw_saved)
            if isinstance(parsed_list, list) and parsed_list:
                out: list[dict[str, Any]] = []
                seen: set[str] = set()
                for idx, item in enumerate(parsed_list):
                    if not isinstance(item, dict) or not item.get("id"):
                        continue
                    norm = normalize_tier_def_entry(
                        item, prod_name=prod, pool_map=pool_map, fallback_sort=(idx + 1) * 10
                    )
                    if norm["id"] not in seen:
                        seen.add(norm["id"])
                        out.append(norm)
                if out:
                    out.sort(key=lambda x: (x["sort_order"], x["id"]))
                    _inherit_fallback_context_windows(out)
                    _ensure_single_default_chat_tier(out, default_env_model)
                    return out
        except Exception:
            pass

    try:
        saved_routes = json.loads(conf_all.get("model_pool_routes") or "{}")
    except ValueError:
        saved_routes = {}
    try:
        saved_single = json.loads(conf_all.get("model_tiers") or "{}")
    except ValueError:
        saved_single = {}

    seed_items: list[dict[str, Any]] = []
    try:
        env_list = json.loads(env_tiers_json or "[]")
        if isinstance(env_list, list):
            seed_items.extend(dict(x) for x in env_list if isinstance(x, dict) and x.get("id"))
    except ValueError:
        pass
    seen_seed = {str(x["id"]).strip() for x in seed_items}
    for bt in default_seed_tiers:
        if bt["id"] not in seen_seed:
            seed_items.append(dict(bt))
            seen_seed.add(bt["id"])

    first_pool = next(iter(pool_map), "")
    hydrated: list[dict[str, Any]] = []
    for idx, st in enumerate(seed_items):
        tid = str(st["id"]).strip()
        meta = _seed_tier_metadata(tid, fast_ptc_default, default_env_model, idx)
        raw_r = saved_routes.get(tid) if isinstance(saved_routes, dict) else None
        node_ids: list[str] = []
        if isinstance(raw_r, list):
            node_ids = [str(x).strip() for x in raw_r if str(x).strip() in pool_map]
        elif isinstance(saved_single, dict) and tid in saved_single and str(saved_single[tid]).strip() in pool_map:
            node_ids = [str(saved_single[tid]).strip()]
        elif st.get("default") and str(st["default"]).strip() in pool_map:
            node_ids = [str(st["default"]).strip()]
        elif not st.get("fallbackTier") and first_pool:
            node_ids = [first_pool]

        merged_raw = {
            **meta,
            **st,
            "short_name": st.get("short_name") or meta["short_name"],
            "description": st.get("description") or meta["description"],
            "nodes": [
                {"id": nid, "weight": int((pool_map.get(nid) or {}).get("weight") or 1)}
                for nid in dict.fromkeys(node_ids)
            ],
        }
        hydrated.append(
            normalize_tier_def_entry(merged_raw, prod_name=prod, pool_map=pool_map, fallback_sort=meta["sort_order"])
        )

    hydrated.sort(key=lambda x: (x["sort_order"], x["id"]))
    _inherit_fallback_context_windows(hydrated)
    _ensure_single_default_chat_tier(hydrated, default_env_model)
    return hydrated


def _ensure_single_default_chat_tier(tiers: list[dict[str, Any]], preferred_id: str = "") -> None:
    chat_enabled = [t for t in tiers if t.get("enabled", True) and t.get("visible_in_chat", True)]
    if not chat_enabled:
        chat_enabled = [t for t in tiers if t.get("enabled", True)]
    if not chat_enabled and tiers:
        tiers[0]["enabled"] = True
        tiers[0]["visible_in_chat"] = True
        chat_enabled = [tiers[0]]

    chosen_id = ""
    for t in chat_enabled:
        if t.get("is_default"):
            chosen_id = t["id"]
            break
    if not chosen_id and preferred_id:
        for t in chat_enabled:
            if t["id"] == preferred_id:
                chosen_id = t["id"]
                break
    if not chosen_id and chat_enabled:
        chosen_id = chat_enabled[0]["id"]

    for t in tiers:
        t["is_default"] = t["id"] == chosen_id


def validate_and_prepare_tier_defs(
    raw_list: list[Any],
    *,
    prod_name: str,
    pool_map: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """校验管理员提交的动态逻辑模型档位列表，强制保证至少 1 个启用且绑定有效节点的默认对话档位。"""
    if not isinstance(raw_list, list) or not raw_list:
        raise ValueError("至少需要保留 1 个逻辑模型档位")

    normalized: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw_list):
        if not isinstance(item, dict):
            raise ValueError("逻辑档位条目必须是 JSON 对象")
        raw_nodes = item.get("nodes")
        if isinstance(raw_nodes, list):
            for ne in raw_nodes:
                nid = ne.strip() if isinstance(ne, str) else str((ne or {}).get("id") or (ne or {}).get("node_id") or "").strip()
                if nid and nid not in pool_map:
                    raise ValueError(f"模型资源池中不存在模型 '{nid}'")
        norm = normalize_tier_def_entry(item, prod_name=prod_name, pool_map=pool_map, fallback_sort=(idx + 1) * 10)
        if norm["id"] in seen_ids:
            raise ValueError(f"逻辑档位标识 '{norm['id']}' 重复")
        if norm["id"] in pool_map:
            raise ValueError(f"逻辑档位标识 '{norm['id']}' 不能与物理模型资源 ID 重名")
        seen_ids.add(norm["id"])
        normalized.append(norm)

    normalized.sort(key=lambda x: (x["sort_order"], x["id"]))
    enabled_chat = [t for t in normalized if t["enabled"] and t["visible_in_chat"]]
    if not enabled_chat:
        raise ValueError("至少需要保留 1 个「已启用」且「在工作台对话可见」的默认对话模型档位")

    _ensure_single_default_chat_tier(normalized)
    by_id = {t["id"]: t for t in normalized}
    for t in normalized:
        fb = t.get("fallbackTier") or ""
        if fb and fb not in by_id:
            t["fallbackTier"] = ""
    _inherit_fallback_context_windows(normalized)

    if pool_map:
        default_tier = next((t for t in normalized if t.get("is_default")), enabled_chat[0])
        visited_chain: set[str] = set()
        cur_check: dict[str, Any] | None = default_tier
        has_bound = False
        while cur_check and cur_check["id"] not in visited_chain:
            visited_chain.add(cur_check["id"])
            if cur_check.get("nodes"):
                has_bound = True
                break
            nxt_id = str(cur_check.get("fallbackTier") or "").strip()
            cur_check = by_id.get(nxt_id) if nxt_id else None
        if not has_bound:
            raise ValueError(f"默认对话档位「{default_tier['name']}」（{default_tier['id']}）至少需要绑定 1 个模型节点")

    return normalized


def build_public_chat_model_tiers(tiers: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]], list[str]]:
    """生成下发给 /api/public/config 与工作台前端的安全公开模型档位摘要（零物理节点地址或密钥泄漏）。"""
    enabled_all = [t for t in tiers if t.get("enabled", True)]
    chat_visible = [t for t in enabled_all if t.get("visible_in_chat", True)]
    if not chat_visible and enabled_all:
        chat_visible = [enabled_all[0]]
    default_id = next(
        (t["id"] for t in chat_visible if t.get("is_default")),
        chat_visible[0]["id"] if chat_visible else "dsh-fast",
    )
    chat_payload = [
        {
            "id": t["id"],
            "name": t.get("short_name") or _derive_short_name(t["id"], t.get("name") or t["id"]),
            "full_name": t.get("name") or t["id"],
            "short_name": t.get("short_name") or _derive_short_name(t["id"], t.get("name") or t["id"]),
            "description": t.get("description") or "",
            "ptc_enabled": bool(t.get("ptc_enabled", False)),
            "is_default": t["id"] == default_id,
            "reasoning_effort": normalize_reasoning_effort(t.get("reasoning_effort"), tier_id=t["id"]),
            "sort_order": int(t.get("sort_order") or 100),
            "contextWindow": int(t.get("contextWindow") or 128000),
            "input": ["text", "image"],
        }
        for t in chat_visible
    ]
    all_enabled_ids = [t["id"] for t in enabled_all]
    return default_id, chat_payload, all_enabled_ids


def load_gateway_resilience(engine) -> dict[str, int]:
    """读取网关全局超时、重试与熔断韧性参数。"""
    conf_all = ConfigStore(engine).get_all()
    raw = conf_all.get(GATEWAY_RESILIENCE_KEY) or "{}"
    try:
        saved = json.loads(raw) if raw else {}
    except ValueError:
        saved = {}
    if not isinstance(saved, dict):
        saved = {}
    out = dict(DEFAULT_GATEWAY_RESILIENCE)
    for k, lo, hi in (
        ("timeout_sec", 5, 600),
        ("num_retries", 0, 5),
        ("allowed_fails", 1, 20),
        ("cooldown_sec", 0, 300),
    ):
        if k in saved and saved[k] is not None:
            try:
                out[k] = max(lo, min(hi, int(saved[k])))
            except (TypeError, ValueError):
                pass
    return out


def save_gateway_resilience(engine, actor: str, payload: dict[str, Any]) -> dict[str, int]:
    if not isinstance(payload, dict):
        raise ValueError("网关韧性配置必须是 JSON 对象")
    cur = load_gateway_resilience(engine)
    merged = {**cur, **payload}
    clean = {}
    bounds = {
        "timeout_sec": (5, 600, "请求超时"),
        "num_retries": (0, 5, "失败重试次数"),
        "allowed_fails": (1, 20, "熔断失败阈值"),
        "cooldown_sec": (0, 300, "熔断冷却秒数"),
    }
    for k, (lo, hi, label) in bounds.items():
        try:
            v = int(merged.get(k))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{label}（{k}）必须是整数") from exc
        if v < lo or v > hi:
            raise ValueError(f"{label}（{k}）须在 {lo}~{hi} 之间")
        clean[k] = v
    ConfigStore(engine).set(str(actor or "admin")[:120], GATEWAY_RESILIENCE_KEY, json.dumps(clean, ensure_ascii=False))
    return clean


def compute_resource_references(
    *,
    pool_map: dict[str, dict[str, Any]],
    tier_defs: list[dict[str, Any]],
    sys1_cfg: dict[str, Any],
    slot_bindings: list[dict[str, Any]] | dict[str, dict[str, Any]] | None,
    open_services: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, list[dict[str, str]]], dict[str, list[dict[str, str]]]]:
    """计算全部大模型资源与专用/业务 API 服务的上游引用关系（供详情展示与删除 409 拦截）。"""
    llm_refs: dict[str, list[dict[str, str]]] = {nid: [] for nid in pool_map}
    svc_refs: dict[str, list[dict[str, str]]] = {str(s.get("id") or ""): [] for s in (open_services or []) if s.get("id")}

    for t in tier_defs:
        tid = str(t.get("id") or "")
        tname = str(t.get("name") or t.get("short_name") or tid)
        for n in t.get("nodes") or []:
            nid = str(n.get("id") or "")
            if nid in llm_refs:
                llm_refs[nid].append({"kind": "tier", "id": tid, "label": f"逻辑档位「{tname}」({tid})"})

    if sys1_cfg.get("provider_mode") == "pool_node":
        bnode = str(sys1_cfg.get("bound_pool_node") or "").strip()
        if bnode in llm_refs:
            llm_refs[bnode].append({"kind": "system_one", "id": "system_one_router", "label": "前置快判路由 (System-One)"})
    elif sys1_cfg.get("enabled"):
        bsvc = str(sys1_cfg.get("service_id") or "decision").strip().lower()
        if bsvc in svc_refs:
            svc_refs[bsvc].append({"kind": "system_one", "id": "system_one_router", "label": "前置快判路由 (System-One)"})

    binding_items: list[dict[str, Any]] = []
    if isinstance(slot_bindings, list):
        binding_items = [b for b in slot_bindings if isinstance(b, dict)]
    elif isinstance(slot_bindings, dict):
        binding_items = [{"slot_id": k, **v} for k, v in slot_bindings.items() if isinstance(v, dict)]

    default_slot_services = {
        "speech_asr": "speech",
        "speech_diarize": "speech",
        "speech_tts": "speech",
        "vision_ocr": "vision",
        "doc_engine": "doc",
        "image_gen": "image",
        "image_edit": "image_edit",
        "embedding": "embedding",
        "rerank": "rerank",
    }
    for sb in binding_items:
        slot_id = str(sb.get("slot_id") or "").strip().lower()
        target_svc = str(sb.get("service_id") or "").strip().lower()
        target_node = str(sb.get("model_node_id") or "").strip()
        ttype = str(sb.get("target_type") or sb.get("mode") or "service").strip().lower()
        label_s = str(sb.get("title") or sb.get("label") or slot_id)
        if ttype == "model_node" and target_node and target_node in llm_refs:
            llm_refs[target_node].append({"kind": "capability_slot", "id": slot_id, "label": f"引擎映射 ({label_s})"})
        elif ttype == "service" and target_svc and target_svc in svc_refs and target_svc != default_slot_services.get(slot_id):
            svc_refs[target_svc].append({"kind": "capability_slot", "id": slot_id, "label": f"引擎映射 ({label_s})"})

    return llm_refs, svc_refs


def load_system_one_router_config(engine, tiers: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """读取可编排 System-One 前置路由配置（平滑兼容旧 auto_thinking_upgrade 开关）。"""
    conf_all = ConfigStore(engine).get_all()
    legacy_enabled = str(conf_all.get("auto_thinking_upgrade") or "0").strip().lower() in ("1", "true", "yes")
    raw = conf_all.get(SYSTEM_ONE_ROUTER_KEY) or "{}"
    try:
        saved = json.loads(raw) if raw else {}
    except ValueError:
        saved = {}
    if not isinstance(saved, dict):
        saved = {}

    tier_ids = [t["id"] for t in (tiers or []) if t.get("enabled", True)]
    default_sources = ["dsh-fast"] if (not tier_ids or "dsh-fast" in tier_ids) else [tier_ids[0]]
    raw_sources = saved.get("source_tiers")
    if isinstance(raw_sources, list):
        sources = [str(s).strip().lower() for s in raw_sources if str(s).strip()]
    else:
        sources = default_sources

    default_target = (
        "dsh-default"
        if (not tier_ids or "dsh-default" in tier_ids)
        else (tier_ids[-1] if tier_ids else "dsh-default")
    )
    target_tier = str(saved.get("target_tier") or default_target).strip().lower()

    pmode = str(saved.get("provider_mode") or "open_service").strip().lower()
    if pmode not in ("open_service", "pool_node"):
        pmode = "open_service"

    try:
        timeout_ms = max(50, min(5000, int(saved.get("timeout_ms") or 250)))
    except (TypeError, ValueError):
        timeout_ms = 250

    try:
        threshold = max(0.05, min(0.99, float(saved.get("threshold") if saved.get("threshold") is not None else 0.80)))
    except (TypeError, ValueError):
        threshold = 0.80

    return {
        "enabled": bool(saved["enabled"]) if "enabled" in saved else legacy_enabled,
        "provider_mode": pmode,
        "service_id": str(saved.get("service_id") or "decision").strip().lower() or "decision",
        "bound_pool_node": str(saved.get("bound_pool_node") or "").strip(),
        "source_tiers": sources,
        "target_tier": target_tier,
        "timeout_ms": timeout_ms,
        "threshold": round(threshold, 3),
        "rule_prompt": str(saved.get("rule_prompt") or DEFAULT_SYSTEM_ONE_RULE_PROMPT).strip()[:1000]
        or DEFAULT_SYSTEM_ONE_RULE_PROMPT,
    }


def save_system_one_router_config(
    engine,
    actor: str,
    payload: dict[str, Any],
    *,
    tiers: list[dict[str, Any]],
    pool_map: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("前置路由配置必须是 JSON 对象")
    cur = load_system_one_router_config(engine, tiers)
    merged = {**cur, **payload}
    pmode = str(merged.get("provider_mode") or "open_service").strip().lower()
    if pmode not in ("open_service", "pool_node"):
        raise ValueError("provider_mode 仅支持 open_service 或 pool_node")

    bound_node = str(merged.get("bound_pool_node") or "").strip()
    if pmode == "pool_node" and bound_node and bound_node not in pool_map:
        raise ValueError(f"模型资源池中不存在前置决策节点 '{bound_node}'")

    valid_tier_ids = {t["id"] for t in tiers}
    raw_sources = merged.get("source_tiers")
    sources = (
        [str(x).strip().lower() for x in raw_sources if str(x).strip()]
        if isinstance(raw_sources, list)
        else list(cur["source_tiers"])
    )
    if valid_tier_ids:
        bad_src = [s for s in sources if s not in valid_tier_ids]
        if bad_src:
            raise ValueError(f"前置路由源档位不存在: {', '.join(bad_src)}")

    target_tier = str(merged.get("target_tier") or cur["target_tier"]).strip().lower()
    if valid_tier_ids and target_tier and target_tier not in valid_tier_ids:
        raise ValueError(f"前置路由目标档位不存在: {target_tier}")

    try:
        timeout_ms = max(50, min(5000, int(merged.get("timeout_ms") or 250)))
    except (TypeError, ValueError) as exc:
        raise ValueError("timeout_ms 必须是 50~5000 之间的整数毫秒") from exc

    try:
        threshold = max(0.05, min(0.99, float(merged.get("threshold") if merged.get("threshold") is not None else 0.80)))
    except (TypeError, ValueError) as exc:
        raise ValueError("threshold 必须是 0.05~0.99 之间的概率阈值") from exc

    clean_cfg = {
        "enabled": bool(merged.get("enabled", False)),
        "provider_mode": pmode,
        "service_id": str(merged.get("service_id") or "decision").strip().lower()[:32] or "decision",
        "bound_pool_node": bound_node,
        "source_tiers": list(dict.fromkeys(sources)),
        "target_tier": target_tier,
        "timeout_ms": timeout_ms,
        "threshold": round(threshold, 3),
        "rule_prompt": str(merged.get("rule_prompt") or DEFAULT_SYSTEM_ONE_RULE_PROMPT).strip()[:1000]
        or DEFAULT_SYSTEM_ONE_RULE_PROMPT,
    }
    conf = ConfigStore(engine)
    conf.set(str(actor or "admin")[:120], SYSTEM_ONE_ROUTER_KEY, json.dumps(clean_cfg, ensure_ascii=False))
    conf.set(str(actor or "admin")[:120], "auto_thinking_upgrade", "1" if clean_cfg["enabled"] else "0")
    return clean_cfg


DEFAULT_MODEL_MAX_OUTPUT_RATIO = 0.125


def resolve_model_max_output_ratio() -> float:
    raw = str(os.environ.get("DSH_MODEL_MAX_OUTPUT_RATIO") or "").strip()
    if raw:
        try:
            val = float(raw)
            if 0.02 < val <= 0.5:
                return val
        except ValueError:
            pass
    return DEFAULT_MODEL_MAX_OUTPUT_RATIO


def derive_model_max_tokens(context_window: Any) -> int:
    try:
        w = int(context_window)
    except (TypeError, ValueError):
        w = 128000
    eff_w = w if w >= 4096 else 128000
    return max(512, int(eff_w * resolve_model_max_output_ratio()))


def apply_tier_request_overrides(
    parsed_req: dict[str, Any],
    tier_def: dict[str, Any] | None,
    primary_node: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], frozenset[str]]:
    """按目标逻辑档位标准 reasoning_effort、节点 default_body、档位 extra_body 动态注入请求参数，
    并按命中节点/档位 contextWindow 比例上限（DSH_MODEL_MAX_OUTPUT_RATIO，默认 12.5%）自动裁剪超限 max_tokens。

    返回 (请求字典, 本次自动注入的可剥离扩展字段集合 frozenset[str]，非空即真值，供上游 400/422 时无损剥离重试)。
    """
    if not isinstance(tier_def, dict) and not isinstance(primary_node, dict):
        return parsed_req, frozenset()

    injected_fields: set[str] = set()
    proto = normalize_protocol((primary_node or {}).get("protocol")) if isinstance(primary_node, dict) else "openai"
    r_effort = ""
    if isinstance(tier_def, dict):
        r_effort = normalize_reasoning_effort(
            tier_def.get("reasoning_effort"),
            tier_id=str(tier_def.get("id") or ""),
            legacy_thinking_mode=tier_def.get("thinking_mode"),
        )
    if not r_effort and isinstance(primary_node, dict):
        r_effort = normalize_reasoning_effort(
            primary_node.get("reasoning_effort"),
            legacy_thinking_mode=primary_node.get("thinking_mode"),
        )
    if (
        r_effort
        and proto != "anthropic"
        and "reasoning_effort" not in parsed_req
        and "thinking" not in parsed_req
    ):
        parsed_req["reasoning_effort"] = r_effort
        injected_fields.add("reasoning_effort")

    explicit_max_keys: set[str] = set()
    if isinstance(tier_def, dict):
        extra_body = tier_def.get("extra_body")
        if isinstance(extra_body, dict):
            for ek, ev in extra_body.items():
                if ek in ("max_tokens", "max_completion_tokens"):
                    explicit_max_keys.add(ek)
                if ek not in ("model", "messages", "stream") and ek not in parsed_req:
                    parsed_req[ek] = ev

    if isinstance(primary_node, dict):
        node_body = primary_node.get("default_body")
        if isinstance(node_body, dict):
            for nk, nv in node_body.items():
                if nk in ("max_tokens", "max_completion_tokens"):
                    explicit_max_keys.add(nk)
                if nk not in ("model", "messages", "stream") and nk not in parsed_req:
                    parsed_req[nk] = nv

    # 平台网关单次输出上限裁剪护栏：以命中节点或档位的 contextWindow 按比例自动兜底，
    # 防止旧容器或外部调用方传入超大 max_tokens（如 128000）触发上游 400 CONTEXT_WINDOW_EXCEEDED；
    # 若管理员在节点 default_body 或档位 extra_body 中显式指定了对应字段，则尊重显式配置不裁剪。
    eff_ctx_w = 0
    for src_obj in (primary_node, tier_def):
        if isinstance(src_obj, dict):
            try:
                cand_w = int(src_obj.get("contextWindow") or src_obj.get("context_window") or 0)
            except (TypeError, ValueError):
                cand_w = 0
            if cand_w >= 4096:
                eff_ctx_w = cand_w
                break
    if eff_ctx_w >= 4096:
        max_out_cap = derive_model_max_tokens(eff_ctx_w)
        for mk in ("max_tokens", "max_completion_tokens"):
            if mk in explicit_max_keys or mk not in parsed_req:
                continue
            raw_v = parsed_req.get(mk)
            if isinstance(raw_v, bool):
                continue
            try:
                req_v = int(raw_v)
            except (TypeError, ValueError):
                continue
            if req_v > max_out_cap:
                parsed_req[mk] = max_out_cap

    eff_effort = (
        normalize_reasoning_effort(parsed_req.get("reasoning_effort"))
        if "reasoning_effort" in parsed_req
        else r_effort
    )
    upstream_hint = " ".join(
        str((primary_node or {}).get(k) or "")
        for k in ("upstream", "id", "name")
    ).lower()
    is_qwen_family = any(tok in upstream_hint for tok in ("qwen", "qwq"))
    if (
        eff_effort == "none"
        and proto != "anthropic"
        and is_qwen_family
        and "thinking" not in parsed_req
        and "chat_template_kwargs" not in parsed_req
        and "enable_thinking" not in parsed_req
    ):
        parsed_req["chat_template_kwargs"] = {"enable_thinking": False}
        injected_fields.add("chat_template_kwargs")

    if (
        bool(parsed_req.get("stream"))
        and proto != "anthropic"
        and "stream_options" not in parsed_req
    ):
        parsed_req["stream_options"] = {"include_usage": True}
        injected_fields.add("stream_options")

    return parsed_req, frozenset(injected_fields)


def strip_injected_request_overrides(
    req_body: dict[str, Any],
    injected_fields: frozenset[str] | set[str],
    error_text: str = "",
) -> dict[str, Any]:
    """按上游 400/422 错误详情精准剥离被拒绝的自动附加扩展参数（若错误未指明字段则回退全量剥离，绝不误删调用方显式传参）。"""
    if not injected_fields:
        return dict(req_body)
    err_low = str(error_text or "").lower()
    named_rejections = frozenset(f for f in injected_fields if f.lower() in err_low) if err_low else frozenset()
    drop = named_rejections if named_rejections else frozenset(injected_fields)
    return {k: v for k, v in req_body.items() if k not in drop}


async def evaluate_system_one_route(
    *,
    router_cfg: dict[str, Any],
    requested_tier: str,
    user_text: str,
    registry,
    evaluate_decision_pool_fn,
    pool_map: dict[str, dict[str, Any]],
    normalize_api_base_fn,
    llm_gateway_url: str,
    llm_gateway_key: str,
    force_evaluate: bool = False,
) -> dict[str, Any]:
    """执行单次 System-One 前置路由判定（同时供在线实时对话无损分流与 /ops 单句试路由测算复用）。"""
    req_t = str(requested_tier or "").strip()
    target_t = str(router_cfg.get("target_tier") or "dsh-default").strip()
    sources = [str(s).strip() for s in (router_cfg.get("source_tiers") or []) if str(s).strip()]
    threshold = float(router_cfg.get("threshold") or 0.80)
    timeout_sec = max(0.05, min(5.0, float(router_cfg.get("timeout_ms") or 250) / 1000.0))
    rule_prompt = str(router_cfg.get("rule_prompt") or DEFAULT_SYSTEM_ONE_RULE_PROMPT).strip()
    pmode = str(router_cfg.get("provider_mode") or "open_service").strip().lower()

    if not force_evaluate:
        if not router_cfg.get("enabled"):
            return {
                "ok": True,
                "triggered": False,
                "score": 0.0,
                "threshold": threshold,
                "ms": 0,
                "source_tier": req_t,
                "target_tier": target_t,
                "resolved_tier": req_t,
                "reason": "router_disabled",
            }
        if req_t not in sources or req_t == target_t:
            return {
                "ok": True,
                "triggered": False,
                "score": 0.0,
                "threshold": threshold,
                "ms": 0,
                "source_tier": req_t,
                "target_tier": target_t,
                "resolved_tier": req_t,
                "reason": "tier_not_in_sources",
            }

    clean_txt = str(user_text or "").strip()[:2000]
    if not clean_txt:
        return {
            "ok": False,
            "triggered": False,
            "score": 0.0,
            "threshold": threshold,
            "ms": 0,
            "source_tier": req_t,
            "target_tier": target_t,
            "resolved_tier": req_t,
            "reason": "empty_input",
        }

    t0 = time.monotonic()
    try:
        if pmode == "pool_node" and router_cfg.get("bound_pool_node"):
            node_id = str(router_cfg["bound_pool_node"]).strip()
            node = pool_map.get(node_id)
            if not node:
                return {
                    "ok": False,
                    "triggered": False,
                    "score": 0.0,
                    "threshold": threshold,
                    "ms": 0,
                    "source_tier": req_t,
                    "target_tier": target_t,
                    "resolved_tier": req_t,
                    "reason": f"未找到绑定的前置决策节点: {node_id}",
                }
            score = await asyncio.wait_for(
                _eval_via_pool_node(
                    node=node,
                    user_text=clean_txt,
                    rule_prompt=rule_prompt,
                    normalize_api_base_fn=normalize_api_base_fn,
                    llm_gateway_url=llm_gateway_url,
                    llm_gateway_key=llm_gateway_key,
                    timeout_sec=timeout_sec,
                ),
                timeout=timeout_sec + 0.05,
            )
        else:
            svc_id = str(router_cfg.get("service_id") or "decision").strip().lower() or "decision"
            dec_defn = registry.get_definition(svc_id) if registry else None
            if not dec_defn or not dec_defn.get("urls"):
                return {
                    "ok": False,
                    "triggered": False,
                    "score": 0.0,
                    "threshold": threshold,
                    "ms": 0,
                    "source_tier": req_t,
                    "target_tier": target_t,
                    "resolved_tier": req_t,
                    "reason": f"前置决策服务 '{svc_id}' 尚未配置后端节点 URL",
                }
            d_code, d_res = await asyncio.wait_for(
                evaluate_decision_pool_fn(
                    registry,
                    dec_defn,
                    state=clean_txt,
                    questions={"need_thinking": {"type": "noul", "instructions": rule_prompt}},
                    timeout_sec=timeout_sec,
                ),
                timeout=timeout_sec + 0.05,
            )
            if d_code != 200 or not isinstance(d_res.get("answers"), dict):
                ms = int((time.monotonic() - t0) * 1000)
                return {
                    "ok": False,
                    "triggered": False,
                    "score": 0.0,
                    "threshold": threshold,
                    "ms": ms,
                    "source_tier": req_t,
                    "target_tier": target_t,
                    "resolved_tier": req_t,
                    "reason": f"决策服务返回 HTTP {d_code}",
                }
            ans_dict = d_res["answers"]
            raw_ans = ans_dict.get("need_upgrade")
            if raw_ans is None:
                raw_ans = ans_dict.get("need_thinking")
            if isinstance(raw_ans, dict):
                raw_val = raw_ans.get("noul")
                if raw_val is None:
                    raw_val = raw_ans.get("probability", raw_ans.get("score", 0.0))
                score = float(raw_val or 0.0)
            else:
                score = float(raw_ans or 0.0)
    except asyncio.TimeoutError:
        ms = int((time.monotonic() - t0) * 1000)
        return {
            "ok": False,
            "triggered": False,
            "score": 0.0,
            "threshold": threshold,
            "ms": ms,
            "source_tier": req_t,
            "target_tier": target_t,
            "resolved_tier": req_t,
            "reason": f"前置判定超时（>{router_cfg.get('timeout_ms', 250)}ms），已无阻塞回退原档位",
        }
    except Exception as exc:
        ms = int((time.monotonic() - t0) * 1000)
        return {
            "ok": False,
            "triggered": False,
            "score": 0.0,
            "threshold": threshold,
            "ms": ms,
            "source_tier": req_t,
            "target_tier": target_t,
            "resolved_tier": req_t,
            "reason": f"前置判定异常（已无损放行）：{scrub_secrets(str(exc))[:160]}",
        }

    ms = int((time.monotonic() - t0) * 1000)
    triggered = score >= threshold
    resolved = target_t if triggered else req_t
    return {
        "ok": True,
        "triggered": triggered,
        "score": round(score, 4),
        "threshold": threshold,
        "ms": ms,
        "source_tier": req_t,
        "target_tier": target_t,
        "resolved_tier": resolved,
        "provider_mode": pmode,
        "reason": (
            f"得分 {score:.2f} >= 阈值 {threshold:.2f}，自动升档至 {target_t}"
            if triggered
            else f"得分 {score:.2f} < 阈值 {threshold:.2f}，保持原档位 {req_t}"
        ),
    }


async def _eval_via_pool_node(
    *,
    node: dict[str, Any],
    user_text: str,
    rule_prompt: str,
    normalize_api_base_fn,
    llm_gateway_url: str,
    llm_gateway_key: str,
    timeout_sec: float,
) -> float:
    from app.open_gateway import get_shared_async_client

    _ = normalize_api_base_fn
    eps = _extract_raw_node_endpoints(node)
    proto = normalize_protocol(node.get("protocol"))
    q_params = node.get("query_params") if isinstance(node.get("query_params"), dict) else None
    env_hdrs = parse_env_extra_headers()
    node_hdrs = node.get("headers") if isinstance(node.get("headers"), dict) else None
    targets: list[tuple[str, dict[str, str], str]] = []
    if eps:
        model_name = strip_litellm_protocol_prefix(str(node.get("upstream") or node.get("id") or ""))
        for ep in eps:
            ep_url = str(ep.get("url") or "").strip()
            if not ep_url:
                continue
            chat_url = append_query_params(resolve_exact_llm_target_url(ep_url, proto), q_params)
            hdrs = build_direct_llm_headers(
                protocol=proto,
                auth_mode=str(node.get("auth_mode") or ""),
                node_headers=node_hdrs,
                default_api_key=str(node.get("api_key") or ""),
                endpoint_api_key=str(ep.get("api_key") or ""),
                env_extra_headers=env_hdrs,
            )
            targets.append((chat_url, hdrs, model_name))
    else:
        raw_ep = str(node.get("endpoint_url") or node.get("base_url") or "").strip()
        if raw_ep:
            model_name = strip_litellm_protocol_prefix(str(node.get("upstream") or node.get("id") or ""))
            chat_url = append_query_params(resolve_exact_llm_target_url(raw_ep, proto), q_params)
            hdrs = build_direct_llm_headers(
                protocol=proto,
                auth_mode=str(node.get("auth_mode") or ""),
                node_headers=node_hdrs,
                default_api_key=str(node.get("api_key") or ""),
                endpoint_api_key="",
                env_extra_headers=env_hdrs,
            )
            targets.append((chat_url, hdrs, model_name))
        else:
            api_base = str(llm_gateway_url or "http://model-gateway:4000/v1").rstrip("/")
            if not api_base.endswith("/v1"):
                api_base = f"{api_base}/v1"
            model_name = str(node.get("id") or node.get("upstream") or "")
            chat_url = f"{api_base}/chat/completions"
            hdrs = {"Content-Type": "application/json"}
            if llm_gateway_key:
                hdrs["Authorization"] = f"Bearer {llm_gateway_key}"
            targets.append((chat_url, hdrs, model_name))

    sys_msg = (
        "你是毫秒级前置路由分类器。请根据规则对用户请求打分，严格只输出 JSON 对象 "
        '{"score": 0.0~1.0}，不要输出任何其他文字。'
    )
    base_payload: dict[str, Any] = {
        "temperature": 0.0,
        "max_tokens": 32,
        "reasoning_effort": "none",
        "messages": [
            {"role": "system", "content": f"{sys_msg}\n判定规则：{rule_prompt}"},
            {"role": "user", "content": user_text},
        ],
        "response_format": {"type": "json_object"},
    }
    if isinstance(node.get("default_body"), dict):
        for bk, bv in node["default_body"].items():
            if bk not in ("model", "messages", "stream") and bk not in base_payload:
                base_payload[bk] = bv

    cli = get_shared_async_client()

    async def _post_once(url: str, body: dict[str, Any], headers: dict[str, str]):
        try:
            return await cli.post(url, json=body, headers=headers, timeout=timeout_sec)
        except TypeError:
            return await cli.post(url, json=body, headers=headers)

    last_exc: Exception | None = None
    last_resp = None
    for idx, (chat_url, hdrs, model_name) in enumerate(targets):
        req_payload = {"model": model_name, **base_payload}
        try:
            resp = await _post_once(chat_url, req_payload, hdrs)
            if resp.status_code in (400, 422) and (
                "response_format" in req_payload or "reasoning_effort" in req_payload
            ):
                req_payload.pop("response_format", None)
                req_payload.pop("reasoning_effort", None)
                resp = await _post_once(chat_url, req_payload, hdrs)
        except httpx.HTTPError as exc:
            last_exc = exc
            if idx + 1 < len(targets):
                continue
            raise
        if resp.status_code in (502, 503, 504) and idx + 1 < len(targets):
            last_resp = resp
            continue
        resp.raise_for_status()
        data = resp.json()
        txt = str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
        m = re.search(r"\{[\s\S]*\}", txt)
        if m:
            obj = json.loads(m.group(0))
            return max(0.0, min(1.0, float(obj.get("score") or 0.0)))
        num_m = re.search(r"(0(?:\.\d+)?|1(?:\.0+)?)", txt)
        return float(num_m.group(1)) if num_m else 0.0

    if last_resp is not None:
        last_resp.raise_for_status()
    if last_exc is not None:
        raise last_exc
    return 0.0
