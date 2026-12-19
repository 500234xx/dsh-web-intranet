"""统一服务与模型资源编排器（资源池 -> 动态逻辑模型档位 CRUD/排序 -> 可选 System-One 前置路由 -> 全局韧性与影响面分析）。

设计原则：
1. 出厂默认提供 dsh-fast（极速，reasoning_effort=none）与 dsh-default（思考，reasoning_effort=medium）两个种子模板，
   不单独预设多模态视觉模型池（对话档位原生声明 text + image 输入）；管理员可在 /ops 自由增删改排任意逻辑档位；
2. 思考控制完全走协议层机制（严禁 Prompt 提示词 hack）：档位配置业界标准 reasoning_effort + 可选 thinking_budget，
   模型节点按需声明 thinking_protocol（auto / openai_effort / qwen_chat_template / qwen_enable_thinking / ark_thinking / none），
   网关对上游 400/422 执行逐字段有序降级与节点能力缓存；厂商特定扩充参数统一走结构化 extra_body；
3. 统一处理多协议前缀（openai / anthropic / deepseek / dashscope / volcengine / ollama_chat）、
   四种显式鉴权模式（bearer / custom_headers / query / none，无 api_key 时绝不注入伪造 Bearer 头）与多节点端点权重；
4. System-One 前置路由支持独立启停、绑定资源库任一模型节点或外部决策服务、在线单句试路由；
5. 提供网关全局韧性配置（timeout_sec / num_retries / allowed_fails / cooldown_sec）与资源被引用影响面清单。
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import os
import re
import threading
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
MODEL_TIER_SEED_TOMBSTONES_KEY = "model_tier_seed_tombstones"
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
THINKING_PROTOCOLS = (
    "auto",
    "openai_effort",
    "qwen_chat_template",
    "qwen_enable_thinking",
    "ark_thinking",
    "none",
)
THINKING_CONTROL_KEYS = (
    "reasoning_effort",
    "chat_template_kwargs",
    "enable_thinking",
    "thinking",
    "thinking_budget",
)
PROTOCOL_THINKING_INTENTS = ("off", "low", "medium", "high")
_FORBIDDEN_PROFILE_PATCH_KEYS = frozenset({"model", "messages", "stream", "tools"})
_REASONING_RESPONSE_FIELDS = frozenset({"reasoning", "reasoning_content", "think_tag", "thinking", "none"})
_VALID_EFFORT_ENUMS = frozenset({"none", "minimal", "low", "medium", "high", "xhigh", "max"})
LLM_PROTOCOLS = ("openai", "anthropic", "deepseek", "dashscope", "volcengine", "ollama_chat")
AUTH_MODES = ("bearer", "custom_headers", "query", "none")
NO_BEARER_SENTINEL = "__dsh_no_bearer__"

DEFAULT_SYSTEM_ONE_RULE_PROMPT = (
    "该请求是否涉及复杂多步逻辑推理、数学财务核算、跨文档综合分析或深度架构方案设计，因而需要升档至深度思考模型处理？"
)

DEFAULT_GATEWAY_RESILIENCE: dict[str, Any] = {
    "timeout_sec": 180,
    "num_retries": 2,
    "allowed_fails": 2,
    "cooldown_sec": 15,
    "ptc_timeout_sec": 300,
    "compact_threshold_pct": 82,
    "compact_retain_pct": 8,
    "compact_summary_tier": "",
    "spill_max_inline_tokens": 0,
}

_COMPACT_SUMMARY_TIER_RE = re.compile(r"^[a-zA-Z0-9._-]{1,64}$")


def normalize_protocol(raw_proto: Any) -> str:
    clean = str(raw_proto or "openai").strip().lower()
    return clean if clean in LLM_PROTOCOLS else "openai"


def normalize_thinking_protocol(raw_val: Any) -> str:
    """规整物理模型节点的思考控制协议方言（默认 auto，支持按节点显式锁定上游推理引擎协议）。"""
    clean = str(raw_val or "auto").strip().lower()
    return clean if clean in THINKING_PROTOCOLS else "auto"


def normalize_thinking_budget(raw_val: Any) -> int:
    """规整逻辑档位或节点的可选协议级思考 Token 预算（0 表示不限，非零规整到 128~65536）。"""
    if raw_val in (None, "", False):
        return 0
    try:
        n = int(raw_val)
    except (TypeError, ValueError):
        return 0
    if n <= 0:
        return 0
    return max(128, min(65536, n))


_NODE_REJECTED_LOCK = threading.Lock()
_NODE_REJECTED_FIELDS_CACHE: dict[str, set[str]] = {}
_MAX_NODE_REJECTED_CACHE = 512


def get_node_rejected_fields(cache_key: str) -> frozenset[str]:
    k = str(cache_key or "").strip()
    if not k:
        return frozenset()
    with _NODE_REJECTED_LOCK:
        return frozenset(_NODE_REJECTED_FIELDS_CACHE.get(k, ()))


def record_node_rejected_fields(cache_key: str, fields: set[str] | frozenset[str]) -> None:
    k = str(cache_key or "").strip()
    clean = {str(f).strip() for f in (fields or ()) if str(f).strip()}
    if not k or not clean:
        return
    with _NODE_REJECTED_LOCK:
        if k not in _NODE_REJECTED_FIELDS_CACHE and len(_NODE_REJECTED_FIELDS_CACHE) >= _MAX_NODE_REJECTED_CACHE:
            _NODE_REJECTED_FIELDS_CACHE.pop(next(iter(_NODE_REJECTED_FIELDS_CACHE)), None)
        _NODE_REJECTED_FIELDS_CACHE.setdefault(k, set()).update(clean)


def clear_node_rejected_fields(cache_key: str | None = None) -> None:
    with _NODE_REJECTED_LOCK:
        if cache_key:
            _NODE_REJECTED_FIELDS_CACHE.pop(str(cache_key).strip(), None)
        else:
            _NODE_REJECTED_FIELDS_CACHE.clear()
    if not cache_key:
        clear_node_fingerprint_drift()


_NODE_FP_DRIFT_LOCK = threading.Lock()
_NODE_FP_DRIFT: dict[str, dict[str, str]] = {}


def record_node_fingerprint_drift(node_id: str, expected_fp: str, observed_fp: str) -> None:
    nid = str(node_id or "").strip()
    exp = str(expected_fp or "").strip()
    obs = str(observed_fp or "").strip()
    if not nid or not exp or not obs or exp == obs:
        return
    with _NODE_FP_DRIFT_LOCK:
        _NODE_FP_DRIFT[nid] = {
            "expected": exp[:120],
            "observed": obs[:120],
            "detected_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }


def get_node_fingerprint_drift(node_id: str) -> dict[str, str] | None:
    nid = str(node_id or "").strip()
    if not nid:
        return None
    with _NODE_FP_DRIFT_LOCK:
        item = _NODE_FP_DRIFT.get(nid)
        return dict(item) if item else None


def clear_node_fingerprint_drift(node_id: str | None = None) -> None:
    with _NODE_FP_DRIFT_LOCK:
        if node_id:
            _NODE_FP_DRIFT.pop(str(node_id).strip(), None)
        else:
            _NODE_FP_DRIFT.clear()


def canonical_thinking_intent(effort: Any) -> str:
    """将 reasoning_effort 规整为平台内部统一思考意图（off / low / medium / high，空串表示跟随默认）。"""
    clean = str(effort or "").strip().lower()
    if not clean:
        return ""
    if clean == "none":
        return "off"
    if clean in ("minimal", "low"):
        return "low"
    if clean == "medium":
        return "medium"
    if clean in ("high", "xhigh", "max"):
        return "high"
    return ""


def normalize_protocol_profile(raw: Any) -> dict[str, Any]:
    """校验并规整单节点协议适配画像（由主动行为实证探测自动生成，亦支持管理员微调或清除）。"""
    if not isinstance(raw, dict) or not raw:
        return {}
    out: dict[str, Any] = {"version": 1}
    has_signal = False
    probed_at = str(raw.get("probed_at") or "").strip()[:40]
    if probed_at:
        out["probed_at"] = probed_at
        has_signal = True
    fp = str(raw.get("system_fingerprint") or "").strip()[:120]
    if fp:
        out["system_fingerprint"] = fp
        has_signal = True
    if "reasoning_default_on" in raw:
        out["reasoning_default_on"] = bool(raw.get("reasoning_default_on"))
        has_signal = True
    r_field = str(raw.get("reasoning_response_field") or "").strip().lower()
    if r_field in _REASONING_RESPONSE_FIELDS:
        out["reasoning_response_field"] = r_field
        has_signal = True
    raw_tmap = raw.get("thinking_map")
    if isinstance(raw_tmap, dict):
        clean_tmap: dict[str, dict[str, Any]] = {}
        for intent in PROTOCOL_THINKING_INTENTS:
            if intent in raw_tmap and isinstance(raw_tmap[intent], dict):
                patch = {
                    str(k): v
                    for k, v in raw_tmap[intent].items()
                    if str(k).strip() and str(k).strip() not in _FORBIDDEN_PROFILE_PATCH_KEYS
                }
                clean_tmap[intent] = patch
        if clean_tmap:
            out["thinking_map"] = clean_tmap
            has_signal = True
    raw_rej = raw.get("rejected_efforts")
    if isinstance(raw_rej, (list, tuple, set)):
        rej_list = sorted(
            {str(x).strip().lower() for x in raw_rej if str(x).strip().lower() in _VALID_EFFORT_ENUMS}
        )
        if rej_list:
            out["rejected_efforts"] = rej_list
            has_signal = True
    if "supports_stream_usage" in raw and raw.get("supports_stream_usage") is not None:
        out["supports_stream_usage"] = bool(raw.get("supports_stream_usage"))
        has_signal = True
    strict_types = bool(raw.get("strict_types", True))
    if "strict_types" in raw and not strict_types:
        has_signal = True
    out["strict_types"] = strict_types
    try:
        max_stop = int(raw.get("max_stop_sequences", 4))
    except (TypeError, ValueError):
        max_stop = 4
    max_stop = max(0, min(32, max_stop))
    if "max_stop_sequences" in raw and max_stop != 4:
        has_signal = True
    out["max_stop_sequences"] = max_stop
    try:
        min_mt = int(raw.get("min_thinking_max_tokens", 0))
    except (TypeError, ValueError):
        min_mt = 0
    if min_mt > 0:
        out["min_thinking_max_tokens"] = max(128, min(16384, min_mt))
        has_signal = True
    else:
        out["min_thinking_max_tokens"] = 0
    summary = str(raw.get("probe_summary") or "").strip()[:240]
    if summary:
        out["probe_summary"] = summary
        has_signal = True
    if not has_signal:
        return {}
    return out


def extract_sent_thinking_params(req_body: dict[str, Any] | None) -> dict[str, Any]:
    """提取本次实际发往上游的思考控制协议参数（供 /ops 拨测与 A/B 沙箱透明展示）。"""
    if not isinstance(req_body, dict):
        return {}
    return {k: req_body[k] for k in THINKING_CONTROL_KEYS if k in req_body}


_INLINE_THINK_RE = re.compile(r"<think>([\s\S]*?)</think>", re.IGNORECASE)


def detect_thinking_output(
    reply_text: str,
    reasoning_text: str,
    *,
    usage: dict[str, Any] | None = None,
) -> tuple[bool, int]:
    """检测上游响应是否产出思考链（识别结构化 reasoning/reasoning_content、正文内联 <think> 与 usage.reasoning_tokens；
    对 Qwen3 关思考后常见的空块 <think>\\n\\n</think> 不误报）。
    """
    r_clean = str(reasoning_text or "").strip()
    r_chars = len(r_clean)
    rep = str(reply_text or "")
    for m in _INLINE_THINK_RE.finditer(rep):
        seg = m.group(1).strip()
        if seg:
            r_chars += len(seg)
    if r_chars == 0:
        stripped = _INLINE_THINK_RE.sub("", rep)
        low_stripped = stripped.lower()
        if "<think>" in low_stripped:
            tail = stripped[low_stripped.find("<think>") + len("<think>") :].strip()
            r_chars = len(tail)
    if r_chars == 0 and isinstance(usage, dict):
        details = usage.get("completion_tokens_details")
        if isinstance(details, dict):
            try:
                rtok = int(details.get("reasoning_tokens") or 0)
            except (TypeError, ValueError):
                rtok = 0
            if rtok > 0:
                return True, rtok
    return (r_chars > 0), r_chars


def coerce_bool_strict(val: Any) -> Any:
    if isinstance(val, bool):
        return val
    if isinstance(val, int) and val in (0, 1):
        return bool(val)
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ("true", "1", "yes", "on"):
            return True
        if low in ("false", "0", "no", "off"):
            return False
    return val


def _coerce_float_strict(val: Any) -> Any:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    if isinstance(val, str):
        try:
            return float(val.strip())
        except ValueError:
            return val
    return val


def _coerce_int_strict(val: Any) -> Any:
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    if isinstance(val, float) and val.is_integer():
        return int(val)
    if isinstance(val, str):
        try:
            return int(val.strip())
        except ValueError:
            return val
    return val


def sanitize_outbound_llm_request(
    parsed_req: dict[str, Any],
    *,
    protocol: str = "openai",
    profile: dict[str, Any] | None = None,
    thinking_active: bool = False,
    max_out_cap: int = 0,
    explicit_max_keys: frozenset[str] | set[str] = frozenset(),
) -> None:
    """出站前统一强类型清洗与 OpenAI/vLLM 协议护栏：
    - 强制 stream/temperature/top_p/max_tokens/seed/n 等为严格 JSON 原生类型（杜绝 vLLM 0.32 422 text/plain）；
    - stop 数组按上限裁剪（OpenAI/vLLM 最大 4 项，设 0 不裁剪）；无 tools 时自动剥离 tool_choice；temperature=0 时收敛 n=1；
    - 开思考态按画像 min_thinking_max_tokens 保底 max_tokens（排除 max_tokens=1 健康探针），防止思考吃满预算导致 content=null。
    """
    prof = profile if isinstance(profile, dict) else {}
    if prof.get("strict_types", True):
        if "stream" in parsed_req:
            parsed_req["stream"] = coerce_bool_strict(parsed_req["stream"])
        for fk in ("temperature", "top_p", "presence_penalty", "frequency_penalty"):
            if fk in parsed_req and parsed_req[fk] is not None:
                parsed_req[fk] = _coerce_float_strict(parsed_req[fk])
        for ik in ("max_tokens", "max_completion_tokens", "seed", "n", "top_logprobs"):
            if ik in parsed_req and parsed_req[ik] is not None:
                parsed_req[ik] = _coerce_int_strict(parsed_req[ik])

    if protocol != "anthropic":
        raw_max_stop = prof.get("max_stop_sequences")
        try:
            max_stop = 4 if raw_max_stop is None else int(raw_max_stop)
        except (TypeError, ValueError):
            max_stop = 4
        if max_stop > 0 and isinstance(parsed_req.get("stop"), list) and len(parsed_req["stop"]) > max_stop:
            parsed_req["stop"] = parsed_req["stop"][:max_stop]
        if "tool_choice" in parsed_req and not parsed_req.get("tools"):
            parsed_req.pop("tool_choice", None)
        temp_v = parsed_req.get("temperature")
        n_v = parsed_req.get("n")
        if (
            isinstance(temp_v, (int, float))
            and not isinstance(temp_v, bool)
            and float(temp_v) == 0.0
            and isinstance(n_v, int)
            and not isinstance(n_v, bool)
            and n_v > 1
        ):
            parsed_req["n"] = 1

    min_thinking_mt = int(prof.get("min_thinking_max_tokens") or 0)
    if (
        thinking_active
        and min_thinking_mt > 0
        and "max_tokens" in parsed_req
        and "max_tokens" not in explicit_max_keys
    ):
        cur_mt = parsed_req.get("max_tokens")
        if isinstance(cur_mt, int) and not isinstance(cur_mt, bool) and 1 < cur_mt < min_thinking_mt:
            floor_mt = min(min_thinking_mt, max_out_cap) if max_out_cap > 0 else min_thinking_mt
            if floor_mt > cur_mt:
                parsed_req["max_tokens"] = floor_mt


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
        if tier_id in ("dsh-fast", "dsh-memory"):
            return "none"
        if tier_id == "dsh-default":
            return "medium"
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


def should_use_direct_llm_router(bound_nodes: list[dict[str, Any]] | None, tier_def: dict[str, Any] | None) -> bool:
    """统一判定逻辑档位走网关精确直连路由器还是 LiteLLM（供 open_gateway 与 ops_model_test 100% 同源复用）：
    1) 含非标精确路径端点（如 /llm/glm、/llm/qwen38/flash）必走直连；
    2) 标准 /v1 端点默认经 LiteLLM 转发守住 LLM_UPSTREAM_API_KEY 隔离；仅当全部端点与凭据均为非 os.environ/ 自包含配置，
       且满足多实例 prefix-affinity 或节点带实证 protocol_profile / 显式非 auto 方言时启用直连，避免 LiteLLM drop_params 静默丢参。
    """
    if tier_has_exact_custom_llm_endpoint(bound_nodes):
        return True
    if not isinstance(bound_nodes, list) or not bound_nodes:
        return False
    strat = str((tier_def or {}).get("routing_strategy") or "simple-shuffle")
    has_protocol_adapt = any(
        isinstance(n, dict)
        and (
            bool(normalize_protocol_profile(n.get("protocol_profile")).get("thinking_map"))
            or normalize_thinking_protocol(n.get("thinking_protocol"))
            in ("qwen_chat_template", "qwen_enable_thinking", "ark_thinking")
        )
        for n in bound_nodes
    )
    if strat != "prefix-affinity" and not has_protocol_adapt:
        return False
    cands = expand_exact_llm_candidates(bound_nodes)
    if not cands or (not has_protocol_adapt and len(cands) < 2):
        return False
    total_raw_eps = 0
    for n in bound_nodes:
        if not isinstance(n, dict):
            return False
        raw_eps = n.get("endpoints") if isinstance(n.get("endpoints"), list) and n.get("endpoints") else None
        if raw_eps:
            total_raw_eps += len(raw_eps)
        else:
            single_u = str(n.get("endpoint_url") or n.get("base_url") or "").strip()
            total_raw_eps += 1 if single_u else 0
    if len(cands) != total_raw_eps:
        return False
    for c in cands:
        if c.get("protocol") == "anthropic":
            return False
        eff_k = str(c.get("api_key") or c.get("default_api_key") or "").strip()
        if eff_k.startswith("os.environ/"):
            return False
        if c.get("auth_mode") == "bearer" and not eff_k and not c.get("headers"):
            return False
    return True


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
                    "thinking_protocol": normalize_thinking_protocol(node.get("thinking_protocol")),
                    "thinking_budget": normalize_thinking_budget(node.get("thinking_budget")),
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
    if tier_id == "dsh-memory":
        return "记忆"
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
            "reasoning_effort": "medium",
            "ptc_enabled": False,
            "routing_strategy": "prefix-affinity",
        }
    if tier_id == "dsh-memory":
        return {
            "short_name": "记忆",
            "description": "后台异步跨会话记忆提取与整合专用档位（不出现在员工对话开关，未单独绑定节点时自动复用极速模式）",
            "sort_order": 25,
            "enabled": True,
            "visible_in_chat": False,
            "is_default": False,
            "reasoning_effort": "none",
            "ptc_enabled": False,
            "routing_strategy": "simple-shuffle",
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
    thinking_budget = normalize_thinking_budget(raw.get("thinking_budget"))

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
        "thinking_budget": thinking_budget,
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
            if fb.get("enabled", True) and fb.get("nodes") and int(fb.get("contextWindow") or 0) >= 4096:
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

    raw_tombstones = conf_all.get(MODEL_TIER_SEED_TOMBSTONES_KEY)
    tombstones: set[str] = set()
    if raw_tombstones:
        try:
            parsed_ts = json.loads(raw_tombstones)
            if isinstance(parsed_ts, list):
                tombstones = {str(x).strip().lower() for x in parsed_ts if str(x).strip()}
        except Exception:
            tombstones = set()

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
                    # 存量升级平滑补种后台专用内置档位（如 dsh-memory）：仅当未显式删除墓碑时自动补齐
                    for idx_s, bt in enumerate(default_seed_tiers or ()):
                        bt_id = str(bt.get("id") or "").strip().lower()
                        if not bt_id or bt_id in seen or bt_id in tombstones:
                            continue
                        if bt.get("visible_in_chat") is False:
                            meta = _seed_tier_metadata(bt_id, fast_ptc_default, default_env_model, idx_s)
                            merged_bt = {**meta, **bt, "nodes": []}
                            out.append(
                                normalize_tier_def_entry(
                                    merged_bt,
                                    prod_name=prod,
                                    pool_map=pool_map,
                                    fallback_sort=meta["sort_order"],
                                )
                            )
                            seen.add(bt_id)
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


def load_gateway_resilience(engine) -> dict[str, Any]:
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
        ("ptc_timeout_sec", 60, 600),
        ("compact_threshold_pct", 50, 92),
        ("compact_retain_pct", 5, 35),
    ):
        if k in saved and saved[k] is not None:
            try:
                out[k] = max(lo, min(hi, int(saved[k])))
            except (TypeError, ValueError):
                pass
    if "spill_max_inline_tokens" in saved and saved["spill_max_inline_tokens"] is not None:
        try:
            sv = int(saved["spill_max_inline_tokens"])
            out["spill_max_inline_tokens"] = 0 if sv <= 0 else max(500, min(25000, sv))
        except (TypeError, ValueError):
            pass
    raw_summary_tier = str(saved.get("compact_summary_tier") or "").strip()
    out["compact_summary_tier"] = (
        raw_summary_tier if raw_summary_tier and _COMPACT_SUMMARY_TIER_RE.match(raw_summary_tier) else ""
    )
    if out["compact_retain_pct"] >= out["compact_threshold_pct"]:
        out["compact_retain_pct"] = max(5, min(35, out["compact_threshold_pct"] // 2))
    return out


def save_gateway_resilience(
    engine,
    actor: str,
    payload: dict[str, Any],
    *,
    valid_tier_ids: set[str] | None = None,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("网关韧性配置必须是 JSON 对象")
    cur = load_gateway_resilience(engine)
    merged = {**cur, **payload}
    clean: dict[str, Any] = {}
    bounds = {
        "timeout_sec": (5, 600, "请求超时"),
        "num_retries": (0, 5, "失败重试次数"),
        "allowed_fails": (1, 20, "熔断失败阈值"),
        "cooldown_sec": (0, 300, "熔断冷却秒数"),
        "ptc_timeout_sec": (60, 600, "PTC 单次执行超时"),
        "compact_threshold_pct": (50, 92, "自动压缩触发阈值"),
        "compact_retain_pct": (5, 35, "压缩保留最近占比"),
    }
    for k, (lo, hi, label) in bounds.items():
        try:
            v = int(merged.get(k))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{label}（{k}）必须是整数") from exc
        if v < lo or v > hi:
            raise ValueError(f"{label}（{k}）须在 {lo}~{hi} 之间")
        clean[k] = v
    try:
        spill_v = int(merged.get("spill_max_inline_tokens") or 0)
    except (TypeError, ValueError) as exc:
        raise ValueError("单次工具回传溢出阈值（spill_max_inline_tokens）必须是整数") from exc
    if spill_v != 0 and (spill_v < 500 or spill_v > 25000):
        raise ValueError("单次工具回传溢出阈值（spill_max_inline_tokens）须为 0（按窗口 2% 自动推导）或 500~25000 之间")
    clean["spill_max_inline_tokens"] = spill_v
    raw_summary_tier = merged.get("compact_summary_tier")
    if raw_summary_tier is None:
        summary_tier = ""
    elif isinstance(raw_summary_tier, str):
        summary_tier = raw_summary_tier.strip()
    else:
        raise ValueError("压缩摘要模型档位（compact_summary_tier）必须是字符串")
    if summary_tier:
        if not _COMPACT_SUMMARY_TIER_RE.match(summary_tier):
            raise ValueError("压缩摘要模型档位（compact_summary_tier）格式无效")
        if valid_tier_ids is not None and summary_tier not in valid_tier_ids:
            raise ValueError(f"压缩摘要模型档位不存在: {summary_tier}")
    clean["compact_summary_tier"] = summary_tier
    if clean["compact_retain_pct"] >= clean["compact_threshold_pct"]:
        raise ValueError("压缩保留最近占比须小于自动压缩触发阈值")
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


def is_qwen_model_node(primary_node: dict[str, Any] | None) -> bool:
    if not isinstance(primary_node, dict):
        return False
    hint = " ".join(str(primary_node.get(k) or "") for k in ("upstream", "id", "name")).lower()
    return any(tok in hint for tok in ("qwen", "qwq"))


def _is_ark_style_model_node(primary_node: dict[str, Any] | None) -> bool:
    if not isinstance(primary_node, dict):
        return False
    hint = " ".join(str(primary_node.get(k) or "") for k in ("upstream", "id", "name")).lower()
    return any(
        tok in hint
        for tok in ("glm-4.5", "glm-4.6", "glm-4.7", "glm-5", "doubao", "kimi-k2.5", "deepseek-v3.2")
    )


def apply_tier_request_overrides(
    parsed_req: dict[str, Any],
    tier_def: dict[str, Any] | None,
    primary_node: dict[str, Any] | None = None,
    *,
    skip_fields: frozenset[str] | set[str] | None = None,
) -> tuple[dict[str, Any], frozenset[str]]:
    """按目标逻辑档位标准 reasoning_effort + thinking_budget、节点 thinking_protocol / default_body、档位 extra_body
    动态注入协议级请求参数（零 Prompt 注入 hack），并按 contextWindow 比例上限裁剪超限 max_tokens。

    返回 (请求字典, 本次自动注入的可剥离扩展字段集合 frozenset[str]，非空即真值，供上游 400/422 时逐字段无损降级重试)。
    """
    if not isinstance(tier_def, dict) and not isinstance(primary_node, dict):
        return parsed_req, frozenset()

    injected_fields: set[str] = set()
    skip = frozenset(skip_fields) if skip_fields else frozenset()
    proto = normalize_protocol((primary_node or {}).get("protocol")) if isinstance(primary_node, dict) else "openai"
    t_proto = (
        normalize_thinking_protocol((primary_node or {}).get("thinking_protocol"))
        if isinstance(primary_node, dict)
        else "auto"
    )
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
    eff_budget = normalize_thinking_budget((tier_def or {}).get("thinking_budget"))
    if eff_budget <= 0 and isinstance(primary_node, dict):
        eff_budget = normalize_thinking_budget(primary_node.get("thinking_budget"))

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
    profile = (
        normalize_protocol_profile(primary_node.get("protocol_profile"))
        if isinstance(primary_node, dict)
        else {}
    )
    thinking_map = profile.get("thinking_map") if isinstance(profile.get("thinking_map"), dict) else {}
    rejected_efforts = set(profile.get("rejected_efforts") or ())
    intent = canonical_thinking_intent(eff_effort)

    def _safe_effort_value(raw_eff: str) -> str:
        val = str(raw_eff or "").strip().lower()
        if not val or val not in rejected_efforts:
            return val
        if val == "high":
            if "xhigh" not in rejected_efforts:
                return "xhigh"
            if "medium" not in rejected_efforts:
                return "medium"
        if val == "xhigh" and "medium" not in rejected_efforts:
            return "medium"
        if val == "minimal" and "low" not in rejected_efforts:
            return "low"
        return ""

    # 若调用方显式传入了标准 reasoning_effort，先按已探测画像翻译（或对已知被拒枚举做安全替换）
    caller_explicit_effort = "reasoning_effort" in parsed_req
    if caller_explicit_effort and isinstance(parsed_req.get("reasoning_effort"), str):
        cur_explicit = normalize_reasoning_effort(parsed_req.get("reasoning_effort"))
        if t_proto == "auto" and intent and intent in thinking_map:
            # 将标准 OpenAI reasoning_effort 翻译为该节点实证生效参数（如 GLM none->low、Qwen3.8 high->xhigh）
            parsed_req.pop("reasoning_effort", None)
            caller_explicit_effort = False
        elif cur_explicit in rejected_efforts:
            safe_repl = _safe_effort_value(cur_explicit)
            if safe_repl:
                parsed_req["reasoning_effort"] = safe_repl
                injected_fields.add("reasoning_effort")
            else:
                parsed_req.pop("reasoning_effort", None)

    is_qwen_family = is_qwen_model_node(primary_node)
    is_ark_family = _is_ark_style_model_node(primary_node)

    # 协议级思考控制注入（优先命中单节点实证协议画像 thinking_map，其次按显式 thinking_protocol / auto 适配，严禁 Prompt hack）
    if t_proto == "none":
        pass
    elif t_proto == "auto" and intent and intent in thinking_map:
        mapped_patch = thinking_map[intent]
        if isinstance(mapped_patch, dict):
            for pk, pv in mapped_patch.items():
                if pk in _FORBIDDEN_PROFILE_PATCH_KEYS or pk in parsed_req or pk in skip:
                    continue
                if pk == "reasoning_effort" and isinstance(pv, str):
                    safe_v = _safe_effort_value(pv)
                    if not safe_v:
                        continue
                    parsed_req[pk] = safe_v
                else:
                    parsed_req[pk] = pv
                injected_fields.add(pk)
        if (
            eff_budget > 0
            and intent != "off"
            and proto != "anthropic"
            and "thinking_budget" not in parsed_req
            and "thinking_budget" not in skip
        ):
            parsed_req["thinking_budget"] = eff_budget
            injected_fields.add("thinking_budget")
    elif t_proto == "openai_effort":
        mapped_eff = _safe_effort_value(eff_effort)
        if (
            mapped_eff
            and proto != "anthropic"
            and "reasoning_effort" not in parsed_req
            and "thinking" not in parsed_req
            and "reasoning_effort" not in skip
        ):
            parsed_req["reasoning_effort"] = mapped_eff
            injected_fields.add("reasoning_effort")
    elif t_proto == "qwen_chat_template":
        if (
            eff_effort
            and "chat_template_kwargs" not in parsed_req
            and "chat_template_kwargs" not in skip
        ):
            parsed_req["chat_template_kwargs"] = {"enable_thinking": eff_effort != "none"}
            injected_fields.add("chat_template_kwargs")
        if (
            eff_budget > 0
            and eff_effort != "none"
            and "thinking_budget" not in parsed_req
            and "thinking_budget" not in skip
        ):
            parsed_req["thinking_budget"] = eff_budget
            injected_fields.add("thinking_budget")
    elif t_proto == "qwen_enable_thinking":
        if (
            eff_effort
            and "enable_thinking" not in parsed_req
            and "enable_thinking" not in skip
        ):
            parsed_req["enable_thinking"] = eff_effort != "none"
            injected_fields.add("enable_thinking")
        if (
            eff_budget > 0
            and eff_effort != "none"
            and "thinking_budget" not in parsed_req
            and "thinking_budget" not in skip
        ):
            parsed_req["thinking_budget"] = eff_budget
            injected_fields.add("thinking_budget")
    elif t_proto == "ark_thinking":
        if eff_effort and "thinking" not in parsed_req and "thinking" not in skip:
            # 火山方舟 / GLM / DeepSeek 仅认 thinking.type（不混入 Anthropic budget_tokens）
            parsed_req["thinking"] = {"type": "disabled" if eff_effort == "none" else "enabled"}
            injected_fields.add("thinking")
    else:
        # auto 未探测节点：按上游协议类型与模型族智能适配，并在 400/422 时逐字段降级缓存
        if proto == "anthropic":
            if "thinking" not in parsed_req and "thinking" not in skip:
                if eff_effort == "none":
                    parsed_req["thinking"] = {"type": "disabled"}
                    injected_fields.add("thinking")
                elif eff_budget > 0 and eff_effort:
                    anth_budget = max(1024, eff_budget)
                    req_mt = _coerce_int_strict(parsed_req.get("max_tokens"))
                    if not isinstance(req_mt, int) or req_mt > anth_budget:
                        parsed_req["thinking"] = {"type": "enabled", "budget_tokens": anth_budget}
                        injected_fields.add("thinking")
        elif proto == "dashscope":
            if (
                eff_effort
                and "enable_thinking" not in parsed_req
                and "enable_thinking" not in skip
            ):
                parsed_req["enable_thinking"] = eff_effort != "none"
                injected_fields.add("enable_thinking")
            if (
                eff_budget > 0
                and eff_effort != "none"
                and "thinking_budget" not in parsed_req
                and "thinking_budget" not in skip
            ):
                parsed_req["thinking_budget"] = eff_budget
                injected_fields.add("thinking_budget")
        elif proto == "volcengine":
            if eff_effort and "thinking" not in parsed_req and "thinking" not in skip:
                parsed_req["thinking"] = {"type": "disabled" if eff_effort == "none" else "enabled"}
                injected_fields.add("thinking")
        else:
            mapped_eff = _safe_effort_value(eff_effort)
            if (
                mapped_eff
                and "reasoning_effort" not in parsed_req
                and "thinking" not in parsed_req
                and "reasoning_effort" not in skip
            ):
                parsed_req["reasoning_effort"] = mapped_eff
                injected_fields.add("reasoning_effort")
            if (
                eff_effort == "none"
                and "thinking" not in parsed_req
                and "chat_template_kwargs" not in parsed_req
                and "enable_thinking" not in parsed_req
            ):
                if is_qwen_family:
                    if "chat_template_kwargs" not in skip:
                        parsed_req["chat_template_kwargs"] = {"enable_thinking": False}
                        injected_fields.add("chat_template_kwargs")
                    elif "enable_thinking" not in skip:
                        parsed_req["enable_thinking"] = False
                        injected_fields.add("enable_thinking")
                elif is_ark_family and "thinking" not in skip:
                    parsed_req["thinking"] = {"type": "disabled"}
                    injected_fields.add("thinking")
            if (
                eff_budget > 0
                and eff_effort != "none"
                and "thinking_budget" not in parsed_req
                and "thinking_budget" not in skip
            ):
                parsed_req["thinking_budget"] = eff_budget
                injected_fields.add("thinking_budget")

    # 出站强类型与协议护栏（必须在 stream_options 注入前规范 stream 布尔类型）
    max_out_cap_for_guard = derive_model_max_tokens(eff_ctx_w) if eff_ctx_w >= 4096 else 0
    thinking_active = (intent != "off" and bool(intent)) or (
        not intent and bool(profile.get("reasoning_default_on"))
    )
    sanitize_outbound_llm_request(
        parsed_req,
        protocol=proto,
        profile=profile,
        thinking_active=thinking_active,
        max_out_cap=max_out_cap_for_guard,
        explicit_max_keys=explicit_max_keys,
    )

    if (
        bool(parsed_req.get("stream"))
        and proto != "anthropic"
        and profile.get("supports_stream_usage") is not False
        and "stream_options" not in parsed_req
        and "stream_options" not in skip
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


_CASCADE_DROP_ORDER = (
    "stream_options",
    "thinking_budget",
    "reasoning_effort",
    "chat_template_kwargs",
    "enable_thinking",
    "thinking",
)
_NON_PARAM_400_HINTS = (
    "context_length_exceeded",
    "maximum context length",
    "context window",
    "too many tokens",
    "content_filter",
    "content_policy",
    "data_inspection_failed",
    "invalid_api_key",
    "model_not_found",
    "rate_limit",
    "quota",
)
_EFFORT_SUBSTITUTION_CHAIN: dict[str, tuple[str, ...]] = {
    "high": ("xhigh", "medium"),
    "xhigh": ("medium",),
    "minimal": ("low",),
}


def is_non_param_400_error(error_text: str) -> bool:
    err_low = str(error_text or "").lower()
    return bool(err_low and any(h in err_low for h in _NON_PARAM_400_HINTS))


def next_fallback_request_overrides(
    req_body: dict[str, Any],
    injected_fields: frozenset[str] | set[str],
    error_text: str = "",
    *,
    already_tried_fields: set[str] | frozenset[str] | None = None,
    is_qwen_family: bool = False,
    thinking_protocol: str = "auto",
    effort: str = "",
) -> tuple[dict[str, Any], frozenset[str], frozenset[str], bool] | None:
    """面向 400/422 的单步有序降级：
    - 若错误正文明确拒绝某个 reasoning_effort 枚举值（如 qwen38 拒收 high、要求 xhigh/medium），优先平滑切档再考虑剥离键；
    - 若错误正文明确指明某扩展字段，则仅剥离被点名字段（is_named=True，立即写入节点能力缓存）；
    - 若错误正文未点名字段，则按 _CASCADE_DROP_ORDER（stream_options 遥测字段优先于思考开关）每次仅剥离 1 个字段；
    - 在 auto + Qwen 关闭思考场景下，若 chat_template_kwargs 被上游拒绝，则自动切试顶层 enable_thinking=False。
    返回 (next_body, next_injected, dropped_fields, is_named)；无可降级字段或非参数错误时返回 None。
    """
    inj = set(injected_fields or ())
    if not inj or is_non_param_400_error(error_text):
        return None
    tried = set(already_tried_fields or ())
    err_low = str(error_text or "").lower()

    # 优先处理 reasoning_effort 枚举值被业务层拒绝（例如 Unexpected reasoning effort high -> 尝试 xhigh -> medium）
    if (
        "reasoning_effort" in inj
        and isinstance(req_body.get("reasoning_effort"), str)
        and ("reasoning effort" in err_low or "reasoning_effort" in err_low)
    ):
        cur_eff = str(req_body.get("reasoning_effort") or "").strip().lower()
        for alt_eff in _EFFORT_SUBSTITUTION_CHAIN.get(cur_eff, ()):
            marker = f"reasoning_effort={alt_eff}"
            if marker not in tried and (
                not ("supported" in err_low and alt_eff not in err_low and "literal_error" not in err_low)
            ):
                next_body = dict(req_body)
                next_body["reasoning_effort"] = alt_eff
                # 用 marker 标记已尝试的枚举值（不污染字段名集合，也不将 reasoning_effort 整个拉黑）
                return next_body, frozenset(inj), frozenset({marker}), False

    named = {f for f in inj if f.lower() in err_low} if err_low else set()
    is_named = bool(named)
    if named:
        drop = frozenset(named)
    else:
        picked = ""
        for cand in _CASCADE_DROP_ORDER:
            if cand in inj:
                picked = cand
                break
        if not picked:
            picked = sorted(inj)[0]
        drop = frozenset({picked})

    next_body = {k: v for k, v in req_body.items() if k not in drop}
    next_inj = set(inj) - set(drop)

    if (
        normalize_thinking_protocol(thinking_protocol) == "auto"
        and is_qwen_family
        and effort == "none"
        and "chat_template_kwargs" in drop
        and "enable_thinking" not in next_body
        and "enable_thinking" not in tried
        and "enable_thinking" not in drop
    ):
        next_body["enable_thinking"] = False
        next_inj.add("enable_thinking")

    return next_body, frozenset(next_inj), drop, is_named


def advance_fallback_cascade_step(
    *,
    cascade_steps: int,
    cur_body: dict[str, Any],
    cur_inj: frozenset[str],
    err_txt: str,
    tried_fields: set[str],
    dropped_accum: set[str],
    is_qwen_family: bool,
    thinking_protocol: str,
    effort: str,
    cache_key: str = "",
    write_cache: bool = True,
) -> tuple[dict[str, Any], frozenset[str], bool] | None:
    """共享单步 400/422 有序降级推进器（供 open_gateway 4 处分发与 main.py 2 处拨测统一复用，杜绝重复实现）。"""
    if not cur_inj or cascade_steps >= 4 or is_non_param_400_error(err_txt):
        return None
    if cascade_steps == 3 and len(cur_inj) > 1:
        next_body = strip_injected_request_overrides(cur_body, cur_inj, err_txt)
        dropped = frozenset(k for k in cur_inj if k not in next_body)
        next_inj: frozenset[str] = frozenset(cur_inj) - dropped
        is_named = False
    else:
        step_res = next_fallback_request_overrides(
            cur_body,
            cur_inj,
            err_txt,
            already_tried_fields=tried_fields,
            is_qwen_family=is_qwen_family,
            thinking_protocol=thinking_protocol,
            effort=effort,
        )
        if step_res is None:
            return None
        next_body, next_inj, dropped, is_named = step_res
    real_dropped = {d for d in dropped if "=" not in d}
    if real_dropped:
        dropped_accum.update(real_dropped)
    tried_fields.update(dropped)
    tried_fields.update(next_inj)
    if write_cache and is_named and cache_key and real_dropped:
        record_node_rejected_fields(cache_key, real_dropped)
    return next_body, next_inj, is_named


def finalize_cascade_cache(
    *,
    status_code: int,
    dropped_accum: set[str],
    cache_key: str,
    write_cache: bool = True,
) -> None:
    """将使 400/422 恢复 200 的拒收字段写入节点意图缓存：
    因 stream_options 排在降级首位，若多步降级中丢弃了 stream_options 后仍报错，则剔除 stream_options 仅缓存真正导致失败的字段。
    """
    if not (write_cache and status_code < 400 and cache_key and dropped_accum):
        return
    if "stream_options" in dropped_accum and len(dropped_accum) > 1:
        to_cache = {d for d in dropped_accum if d != "stream_options"}
    else:
        to_cache = set(dropped_accum)
    if to_cache:
        record_node_rejected_fields(cache_key, to_cache)


def detect_gateway_wrapped_auth_error(status_code: int, raw_body: bytes | str) -> str | None:
    """识别将上游 401 包装为 HTTP 500 JSON（如 {"code":"100000","success":false,"message":"401:在线服务鉴权失败"}）的网关错误。"""
    if status_code != 500:
        return None
    txt = raw_body.decode("utf-8", errors="ignore") if isinstance(raw_body, (bytes, bytearray)) else str(raw_body or "")
    if not txt or "{" not in txt:
        return None
    try:
        parsed = json.loads(txt)
    except ValueError:
        return None
    if not isinstance(parsed, dict) or parsed.get("success") is not False:
        return None
    msg = str(parsed.get("message") or parsed.get("msg") or "").strip()
    low = msg.lower()
    if any(tok in low for tok in ("401", "鉴权失败", "鉴权key", "unauthorized", "invalid api key", "invalid token")):
        return msg or "上游网关鉴权失败 (401)"
    return None


def normalize_llm_error_response(
    status_code: int,
    raw_body: bytes,
    media_type: str = "application/json",
) -> tuple[int, bytes, str]:
    """统一归一上游异构错误响应：
    1. HTTP 500 包装的 401 鉴权失败 -> 标准 HTTP 401 OpenAI JSON 错误（不再触发无效重试或误熔断）；
    2. HTTP 400/422 纯文本错体（如 vLLM 0.32 text/plain 反序列化错误）-> 标准 OpenAI JSON 错误结构，防止 SDK JSON.parse 崩溃。
    """
    wrapped_auth = detect_gateway_wrapped_auth_error(status_code, raw_body)
    if wrapped_auth:
        payload = {
            "error": {
                "message": scrub_secrets(wrapped_auth),
                "type": "authentication_error",
                "code": "upstream_auth_failed",
            }
        }
        return 401, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json"

    if status_code in (400, 422):
        txt = raw_body.decode("utf-8", errors="replace").strip()
        if txt and not txt.startswith("{"):
            payload = {
                "error": {
                    "message": scrub_secrets(txt[:1200]),
                    "type": "invalid_request_error",
                    "code": status_code,
                }
            }
            return status_code, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json"

    return status_code, raw_body, media_type or "application/json"


def detect_thinking_exhausted_empty_response(raw_body: bytes) -> dict[str, Any] | None:
    """检测非流式 HTTP 200 响应是否因思考链耗尽输出预算导致正文 content 为 null/空串（排除正常 tool_calls）。"""
    if not raw_body:
        return None
    try:
        parsed = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(parsed, dict):
        return None
    choices = parsed.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return None
    ch0 = choices[0]
    msg = ch0.get("message")
    if not isinstance(msg, dict):
        return None
    if msg.get("tool_calls") or msg.get("function_call") or msg.get("images"):
        return None
    content = msg.get("content")
    if isinstance(content, str) and content.strip():
        return None
    if isinstance(content, list) and any(
        isinstance(b, dict)
        and (
            str(b.get("text") or "").strip()
            or str(b.get("type") or "").strip().lower() in ("image_url", "image", "audio", "input_audio")
        )
        for b in content
    ):
        return None
    finish_reason = str(ch0.get("finish_reason") or "").strip().lower()
    has_reasoning = bool(str(msg.get("reasoning_content") or msg.get("reasoning") or "").strip())
    usage = parsed.get("usage") if isinstance(parsed.get("usage"), dict) else {}
    details = usage.get("completion_tokens_details") if isinstance(usage.get("completion_tokens_details"), dict) else {}
    try:
        reasoning_tokens = int(details.get("reasoning_tokens") or 0)
    except (TypeError, ValueError):
        reasoning_tokens = 0
    if finish_reason != "length" and not has_reasoning and reasoning_tokens <= 0:
        return None
    try:
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
    except (TypeError, ValueError):
        prompt_tokens = 0
    try:
        completion_tokens = int(usage.get("completion_tokens") or 0)
    except (TypeError, ValueError):
        completion_tokens = 0
    return {
        "finish_reason": finish_reason or "unknown",
        "has_reasoning": has_reasoning,
        "reasoning_tokens": reasoning_tokens,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
    }


def build_thinking_recovery_retry_request(
    cur_body: dict[str, Any],
    *,
    node_obj: dict[str, Any] | None = None,
    tier_def: dict[str, Any] | None = None,
    diag: dict[str, Any] | None = None,
    allow_stream: bool = False,
) -> dict[str, Any] | None:
    """当上游返回思考耗尽空正文（finish_reason=length 且无 content/tool_calls）时，构造 1 次透明自愈重试请求：
    1) 翻倍/抬高 max_tokens 至安全上限（排除 max_tokens=1 健康探针）；
    2) 同步将思考强度降一档（优先复用节点实证协议画像 thinking_map，确保重试产出有效正文）。
    """
    if not isinstance(cur_body, dict) or (cur_body.get("stream") and not allow_stream):
        return None
    mt_key = (
        "max_completion_tokens"
        if (
            "max_completion_tokens" in cur_body
            and isinstance(cur_body.get("max_completion_tokens"), int)
            and not isinstance(cur_body.get("max_completion_tokens"), bool)
        )
        else "max_tokens"
    )
    raw_mt = cur_body.get(mt_key)
    cur_mt = raw_mt if (isinstance(raw_mt, int) and not isinstance(raw_mt, bool)) else 0
    if cur_mt == 1:
        return None

    retry_body = dict(cur_body)
    eff_ctx_w = 0
    for src_obj in (node_obj, tier_def):
        if isinstance(src_obj, dict):
            try:
                cand_w = int(src_obj.get("contextWindow") or src_obj.get("context_window") or 0)
            except (TypeError, ValueError):
                cand_w = 0
            if cand_w >= 4096:
                eff_ctx_w = cand_w
                break
    if eff_ctx_w < 4096:
        eff_ctx_w = 128000

    prompt_tokens = int((diag or {}).get("prompt_tokens") or 0)
    base_cap = derive_model_max_tokens(eff_ctx_w)
    if prompt_tokens > 0:
        remaining = eff_ctx_w - prompt_tokens - 512
        if remaining < 256:
            return None
        max_safe_out = min(32768, remaining)
    else:
        max_safe_out = max(base_cap, 16384)
    target_mt = min(max(cur_mt * 2, 8192), max_safe_out) if cur_mt > 0 else min(16384, max_safe_out)
    if target_mt > cur_mt:
        retry_body[mt_key] = target_mt

    profile = (
        normalize_protocol_profile(node_obj.get("protocol_profile"))
        if isinstance(node_obj, dict)
        else {}
    )
    thinking_map = profile.get("thinking_map") if isinstance(profile.get("thinking_map"), dict) else {}
    rejected_efforts = set(profile.get("rejected_efforts") or ())
    t_proto = (
        normalize_thinking_protocol(node_obj.get("thinking_protocol"))
        if isinstance(node_obj, dict)
        else "auto"
    )
    cur_effort = normalize_reasoning_effort(
        cur_body.get("reasoning_effort")
        or (tier_def or {}).get("reasoning_effort")
        or "",
        tier_id=str((tier_def or {}).get("id") or ""),
    )
    cur_intent = canonical_thinking_intent(cur_effort)
    already_off = (
        cur_intent == "off"
        or cur_body.get("enable_thinking") is False
        or (
            isinstance(cur_body.get("chat_template_kwargs"), dict)
            and cur_body["chat_template_kwargs"].get("enable_thinking") is False
        )
        or (
            isinstance(cur_body.get("thinking"), dict)
            and str(cur_body["thinking"].get("type") or "").lower() == "disabled"
        )
    )
    if not already_off and t_proto != "none":
        next_intent = "off" if cur_intent in ("low", "") else ("low" if cur_intent in ("medium", "high") else "off")
        for tk in THINKING_CONTROL_KEYS:
            retry_body.pop(tk, None)
        if next_intent in thinking_map and isinstance(thinking_map[next_intent], dict):
            for pk, pv in thinking_map[next_intent].items():
                if pk not in _FORBIDDEN_PROFILE_PATCH_KEYS:
                    retry_body[pk] = dict(pv) if isinstance(pv, dict) else pv
        elif "off" in thinking_map and isinstance(thinking_map["off"], dict):
            for pk, pv in thinking_map["off"].items():
                if pk not in _FORBIDDEN_PROFILE_PATCH_KEYS:
                    retry_body[pk] = dict(pv) if isinstance(pv, dict) else pv
        elif "low" in thinking_map and isinstance(thinking_map["low"], dict):
            for pk, pv in thinking_map["low"].items():
                if pk not in _FORBIDDEN_PROFILE_PATCH_KEYS:
                    retry_body[pk] = dict(pv) if isinstance(pv, dict) else pv
        elif t_proto == "qwen_chat_template" or is_qwen_model_node(node_obj):
            retry_body["chat_template_kwargs"] = {"enable_thinking": False}
        elif t_proto == "qwen_enable_thinking":
            retry_body["enable_thinking"] = False
        elif t_proto == "ark_thinking":
            retry_body["thinking"] = {"type": "disabled"}
        else:
            fallback_eff = "low" if "low" not in rejected_efforts else ("none" if "none" not in rejected_efforts else "")
            if fallback_eff:
                retry_body["reasoning_effort"] = fallback_eff

    return retry_body if retry_body != cur_body else None


def normalize_llm_json_response(
    raw_body: bytes,
    *,
    node_id: str = "",
    expected_fingerprint: str = "",
) -> bytes:
    """非流式 JSON 响应归一：将 vLLM/OpenAI-next 的 message.reasoning 自动补齐到标准 message.reasoning_content，并监测引擎指纹漂移。"""
    if not raw_body or (b'"reasoning"' not in raw_body and not expected_fingerprint):
        return raw_body
    try:
        parsed = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return raw_body
    if not isinstance(parsed, dict):
        return raw_body
    if node_id and expected_fingerprint and parsed.get("system_fingerprint"):
        record_node_fingerprint_drift(node_id, expected_fingerprint, str(parsed["system_fingerprint"]))
    changed = False
    choices = parsed.get("choices")
    if isinstance(choices, list):
        for ch in choices:
            if not isinstance(ch, dict):
                continue
            msg = ch.get("message")
            if isinstance(msg, dict) and msg.get("reasoning") and not msg.get("reasoning_content"):
                msg["reasoning_content"] = msg["reasoning"]
                changed = True
    if not changed:
        return raw_body
    return json.dumps(parsed, ensure_ascii=False).encode("utf-8")


class LlmSseNormalizer:
    """流式 SSE 响应零延迟行缓冲归一器：
    - 将 delta.reasoning 自动补齐到标准 delta.reasoning_content（完整兼容单帧同时混发 content 与 reasoning）；
    - 已产出有效正文后常规帧走零 JSON 解析快路径原样透传；
    - 监测末帧 system_fingerprint 与已探测画像的漂移；
    - 可选启用 hold_done=True，在思考耗尽且全程零正文/零工具调用时暂存末帧 finish_reason=length 与 [DONE] 供流式透明自愈重试。
    """

    def __init__(
        self,
        *,
        node_id: str = "",
        expected_fingerprint: str = "",
        hold_done: bool = False,
    ) -> None:
        self._buf = bytearray()
        self._node_id = str(node_id or "").strip()
        self._expected_fp = str(expected_fingerprint or "").strip()
        self._hold_done = bool(hold_done)
        self.saw_content = False
        self.saw_tool_calls = False
        self.saw_reasoning = False
        self.finish_reason = ""
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self._held_tail: list[bytes] = []

    def needs_thinking_recovery(self) -> bool:
        return (
            self._hold_done
            and self.finish_reason == "length"
            and not self.saw_content
            and not self.saw_tool_calls
            and self.saw_reasoning
        )

    def release_held(self) -> bytes:
        if not self._held_tail:
            return b""
        out = b"".join(self._held_tail)
        self._held_tail.clear()
        return out

    def _transform_line(self, raw_line: bytes) -> bytes:
        if not raw_line.startswith(b"data:"):
            if self._held_tail and raw_line in (b"\n", b"\r\n"):
                self._held_tail.append(raw_line)
                return b""
            return raw_line
        line_ending = b"\r\n" if raw_line.endswith(b"\r\n") else (b"\n" if raw_line.endswith(b"\n") else b"")
        body = raw_line[5 : len(raw_line) - len(line_ending)].strip()
        if body == b"[DONE]":
            if self._hold_done and not self.saw_content and not self.saw_tool_calls:
                self._held_tail.append(raw_line)
                return b""
            return raw_line
        need_parse = (
            b'"reasoning"' in raw_line
            or b'"reasoning_content"' in raw_line
            or (self._expected_fp and b'"system_fingerprint"' in raw_line)
            or (
                self._hold_done
                and not self.saw_content
                and not self.saw_tool_calls
                and (
                    b'"content"' in raw_line
                    or b'"tool_calls"' in raw_line
                    or b'"finish_reason"' in raw_line
                    or b'"usage"' in raw_line
                )
            )
        )
        if not need_parse or not body or not body.startswith(b"{"):
            return raw_line
        try:
            obj = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return raw_line
        if not isinstance(obj, dict):
            return raw_line
        if self._node_id and self._expected_fp and obj.get("system_fingerprint"):
            record_node_fingerprint_drift(self._node_id, self._expected_fp, str(obj["system_fingerprint"]))
        usage = obj.get("usage")
        if isinstance(usage, dict):
            try:
                pt = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
                if pt > 0:
                    self.prompt_tokens = pt
            except (TypeError, ValueError):
                pass
            try:
                ct = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
                if ct > 0:
                    self.completion_tokens = ct
            except (TypeError, ValueError):
                pass
        changed = False
        is_length_finish_chunk = False
        choices = obj.get("choices")
        if isinstance(choices, list):
            for ch in choices:
                if not isinstance(ch, dict):
                    continue
                delta = ch.get("delta")
                if isinstance(delta, dict):
                    if delta.get("reasoning") and not delta.get("reasoning_content"):
                        delta["reasoning_content"] = delta["reasoning"]
                        changed = True
                    if delta.get("reasoning_content") or delta.get("reasoning"):
                        self.saw_reasoning = True
                    c_val = delta.get("content")
                    if isinstance(c_val, str) and c_val != "":
                        self.saw_content = True
                    elif isinstance(c_val, list) and len(c_val) > 0:
                        self.saw_content = True
                    if delta.get("tool_calls") or delta.get("function_call"):
                        self.saw_tool_calls = True
                fr = str(ch.get("finish_reason") or "").strip().lower()
                if fr:
                    self.finish_reason = fr
                    if fr == "length":
                        is_length_finish_chunk = True
        out_line = (
            (b"data: " + json.dumps(obj, ensure_ascii=False).encode("utf-8") + line_ending)
            if changed
            else raw_line
        )
        if self._hold_done and is_length_finish_chunk and not self.saw_content and not self.saw_tool_calls:
            self._held_tail.append(out_line)
            return b""
        if self._held_tail and (self.saw_content or self.saw_tool_calls):
            prefix = self.release_held()
            return prefix + out_line
        return out_line

    def feed(self, chunk: bytes) -> bytes:
        if not chunk:
            return b""
        self._buf.extend(chunk)
        nl_idx = self._buf.rfind(b"\n")
        if nl_idx < 0:
            return b""
        complete = bytes(self._buf[: nl_idx + 1])
        del self._buf[: nl_idx + 1]
        if (
            not (self._hold_done and not self.saw_content and not self.saw_tool_calls)
            and b'"reasoning"' not in complete
            and not (self._expected_fp and b'"system_fingerprint"' in complete)
        ):
            return complete
        out_parts = [self._transform_line(line) for line in complete.splitlines(keepends=True)]
        return b"".join(out_parts)

    def flush(self) -> bytes:
        if not self._buf:
            return b""
        rem = bytes(self._buf)
        self._buf.clear()
        return self._transform_line(rem)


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


def _extract_probe_response_metrics(r_json: dict[str, Any]) -> dict[str, Any]:
    reply_text = ""
    reasoning_text = ""
    reasoning_field = "none"
    finish_reason = ""
    usage = r_json.get("usage") if isinstance(r_json.get("usage"), dict) else None
    fingerprint = str(r_json.get("system_fingerprint") or "").strip()[:120]
    choices = r_json.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        ch0 = choices[0]
        finish_reason = str(ch0.get("finish_reason") or "")
        msg = ch0.get("message") if isinstance(ch0.get("message"), dict) else {}
        reply_text = str(msg.get("content") or "")
        if msg.get("reasoning_content"):
            reasoning_text = str(msg["reasoning_content"])
            reasoning_field = "reasoning_content"
        elif msg.get("reasoning"):
            reasoning_text = str(msg["reasoning"])
            reasoning_field = "reasoning"
    elif isinstance(r_json.get("content"), list):
        r_parts: list[str] = []
        t_parts: list[str] = []
        for blk in r_json["content"]:
            if not isinstance(blk, dict):
                continue
            if blk.get("type") == "thinking" and blk.get("thinking"):
                t_parts.append(str(blk["thinking"]))
                reasoning_field = "thinking"
            elif blk.get("type") == "text" and blk.get("text"):
                r_parts.append(str(blk["text"]))
        reply_text = "".join(r_parts)
        reasoning_text = "\n".join(t_parts)
    if reasoning_field == "none" and _INLINE_THINK_RE.search(reply_text):
        for m in _INLINE_THINK_RE.finditer(reply_text):
            if m.group(1).strip():
                reasoning_field = "think_tag"
                break
    thinking_detected, reasoning_chars = detect_thinking_output(reply_text, reasoning_text, usage=usage)
    reasoning_tokens = 0
    if isinstance(usage, dict) and isinstance(usage.get("completion_tokens_details"), dict):
        try:
            reasoning_tokens = int(usage["completion_tokens_details"].get("reasoning_tokens") or 0)
        except (TypeError, ValueError):
            reasoning_tokens = 0
    return {
        "reply": reply_text,
        "reasoning": reasoning_text,
        "reasoning_field": reasoning_field if reasoning_field in _REASONING_RESPONSE_FIELDS else "none",
        "thinking_detected": thinking_detected,
        "reasoning_chars": reasoning_chars,
        "reasoning_tokens": reasoning_tokens,
        "finish_reason": finish_reason,
        "fingerprint": fingerprint,
        "usage": usage,
    }


_OFF_SWITCH_PROBE_CANDIDATES: tuple[tuple[str, dict[str, Any]], ...] = (
    ("chat_template_kwargs", {"chat_template_kwargs": {"enable_thinking": False}}),
    ("reasoning_effort=none", {"reasoning_effort": "none"}),
    ("reasoning_effort=low", {"reasoning_effort": "low"}),
    ("enable_thinking=false", {"enable_thinking": False}),
    ("thinking.disabled", {"thinking": {"type": "disabled"}}),
)


async def probe_llm_protocol_profile(
    client: httpx.AsyncClient,
    *,
    target_url: str,
    req_headers: dict[str, str],
    upstream: str,
    protocol: str = "openai",
    default_body: dict[str, Any] | None = None,
    secret_vals: list[str] | None = None,
) -> dict[str, Any]:
    """主动行为实证探测单个模型节点的真实请求/响应协议画像（解决无 /openapi.json 与静默吞参 200 问题）。"""
    proto = normalize_protocol(protocol)
    model_id = strip_litellm_protocol_prefix(upstream)
    base_extra = {
        k: v
        for k, v in (default_body or {}).items()
        if k not in _FORBIDDEN_PROFILE_PATCH_KEYS and k not in THINKING_CONTROL_KEYS
    }
    secrets = [str(s).strip() for s in (secret_vals or []) if str(s).strip() and len(str(s).strip()) >= 4]

    def _redact(txt: str) -> str:
        c = scrub_secrets(str(txt or ""))
        for s in secrets:
            c = c.replace(s, "[REDACTED]")
        return c[:220]

    traces: list[dict[str, Any]] = []
    t_all = time.monotonic()

    async def _send_shot(
        step_name: str,
        *,
        prompt_text: str,
        max_tokens: int,
        patch: dict[str, Any] | None = None,
        stream: bool = False,
    ) -> tuple[int, dict[str, Any] | None, str, int]:
        payload: dict[str, Any] = {
            **base_extra,
            "model": model_id,
            "messages": [{"role": "user", "content": prompt_text}],
            "max_tokens": max_tokens,
            "stream": stream,
        }
        if patch:
            payload.update(patch)
        t0 = time.monotonic()
        try:
            if stream:
                chunks: list[bytes] = []
                async with client.stream("POST", target_url, headers=req_headers, json=payload) as sresp:
                    sc = sresp.status_code
                    if sc >= 400:
                        raw_b = await sresp.aread()
                        ms = int((time.monotonic() - t0) * 1000)
                        return sc, None, _redact(raw_b.decode("utf-8", errors="ignore")), ms
                    async for ch in sresp.aiter_bytes():
                        chunks.append(ch)
                        if sum(len(x) for x in chunks) > 65536:
                            break
                ms = int((time.monotonic() - t0) * 1000)
                raw_sse = b"".join(chunks).decode("utf-8", errors="ignore")
                has_usage = False
                sse_r_field = "none"
                sse_fp = ""
                for line in raw_sse.splitlines():
                    if not line.startswith("data:"):
                        continue
                    body_s = line[5:].strip()
                    if not body_s or body_s == "[DONE]" or not body_s.startswith("{"):
                        continue
                    try:
                        ev = json.loads(body_s)
                    except ValueError:
                        continue
                    if not isinstance(ev, dict):
                        continue
                    if isinstance(ev.get("usage"), dict) and ev["usage"]:
                        has_usage = True
                    if ev.get("system_fingerprint") and not sse_fp:
                        sse_fp = str(ev["system_fingerprint"]).strip()[:120]
                    for ch0 in ev.get("choices") or []:
                        if not isinstance(ch0, dict):
                            continue
                        delta = ch0.get("delta") if isinstance(ch0.get("delta"), dict) else {}
                        if delta.get("reasoning_content"):
                            sse_r_field = "reasoning_content"
                        elif delta.get("reasoning") and sse_r_field == "none":
                            sse_r_field = "reasoning"
                return sc, {"has_usage": has_usage, "reasoning_field": sse_r_field, "fingerprint": sse_fp}, "", ms

            resp = await client.post(target_url, headers=req_headers, json=payload)
            ms = int((time.monotonic() - t0) * 1000)
            raw_b = getattr(resp, "content", b"") or b""
            wrapped_auth = detect_gateway_wrapped_auth_error(resp.status_code, raw_b)
            if wrapped_auth:
                return 401, None, f"HTTP 500 包装鉴权失败: {_redact(wrapped_auth)}", ms
            if resp.status_code != 200:
                return resp.status_code, None, _redact(raw_b.decode("utf-8", errors="ignore")), ms
            try:
                rj = resp.json()
            except ValueError:
                return resp.status_code, None, "上游返回非 JSON 响应", ms
            if not isinstance(rj, dict):
                return resp.status_code, None, "上游返回非对象 JSON", ms
            return 200, _extract_probe_response_metrics(rj), "", ms
        except httpx.HTTPError as exc:
            ms = int((time.monotonic() - t0) * 1000)
            return 0, None, _redact(str(exc)), ms

    # Step 0: 基线探测（不传任何思考参数）
    probe_prompt = "用一句话解释什么是变压器。"
    sc0, m0, err0, ms0 = await _send_shot("baseline", prompt_text=probe_prompt, max_tokens=192)
    traces.append({
        "step": "baseline",
        "label": "基线（默认无思考参数）",
        "params": {},
        "status": sc0,
        "ms": ms0,
        **({"thinking_detected": m0["thinking_detected"], "reasoning_chars": m0["reasoning_chars"], "reasoning_tokens": m0["reasoning_tokens"], "reasoning_field": m0["reasoning_field"]} if m0 else {"error": err0}),
    })
    if sc0 != 200 or m0 is None:
        return {
            "ok": False,
            "ms": int((time.monotonic() - t_all) * 1000),
            "error": err0 or f"基线探测失败（HTTP {sc0}）",
            "traces": traces,
        }

    fingerprint = m0["fingerprint"]
    r_field = m0["reasoning_field"]
    default_on = bool(m0["thinking_detected"])
    min_thinking_mt = 0
    if default_on:
        min_thinking_mt = 1024 if (m0["finish_reason"] == "length" and not m0["reply"].strip()) else 512

    thinking_map: dict[str, dict[str, Any]] = {}
    rejected_efforts: list[str] = []
    off_label = ""
    off_patch: dict[str, Any] = {}

    # Step 1: 关思考实证矩阵（默认开思考时实测真正归零开关；默认非思考模型显式记 thinking_map["off"]={} 避免回退注入多余参数）
    if not default_on:
        thinking_map["off"] = {}
    else:
        cands = (
            (("thinking.disabled", {"thinking": {"type": "disabled"}}),)
            if proto == "anthropic"
            else _OFF_SWITCH_PROBE_CANDIDATES
        )
        for cand_label, cand_patch in cands:
            sc_c, m_c, err_c, ms_c = await _send_shot(
                f"off:{cand_label}",
                prompt_text=probe_prompt,
                max_tokens=160,
                patch=cand_patch,
            )
            effective = bool(sc_c == 200 and m_c is not None and not m_c["thinking_detected"] and m_c["reply"].strip())
            traces.append({
                "step": f"off:{cand_label}",
                "label": f"关思考试探 · {cand_label}",
                "params": cand_patch,
                "status": sc_c,
                "ms": ms_c,
                "effective": effective,
                **({"thinking_detected": m_c["thinking_detected"], "reasoning_chars": m_c["reasoning_chars"], "reasoning_tokens": m_c["reasoning_tokens"]} if m_c else {"error": err_c}),
            })
            if sc_c in (400, 422) and "reasoning_effort" in cand_patch:
                ev = str(cand_patch["reasoning_effort"]).lower()
                if ev not in rejected_efforts:
                    rejected_efforts.append(ev)
            if effective:
                off_label = cand_label
                off_patch = dict(cand_patch)
                thinking_map["off"] = dict(cand_patch)
                break

    # Step 2: 思考强度枚举探测（仅 OpenAI 兼容协议）
    if proto != "anthropic":
        # 2a. medium
        sc_m, m_m, err_m, ms_m = await _send_shot(
            "effort:medium", prompt_text="ok", max_tokens=16, patch={"reasoning_effort": "medium"}
        )
        traces.append({
            "step": "effort:medium",
            "label": "中思考试探 · reasoning_effort=medium",
            "params": {"reasoning_effort": "medium"},
            "status": sc_m,
            "ms": ms_m,
            "effective": sc_m == 200,
            **({"error": err_m} if sc_m != 200 else {}),
        })
        if sc_m == 200:
            thinking_map["medium"] = {"reasoning_effort": "medium"}
        elif sc_m in (400, 422):
            rejected_efforts.append("medium")
            thinking_map["medium"] = {}

        # 2b. high -> 若被 400/422 拒收自动续探 xhigh（如 qwen38/flash 拒 high 认 xhigh）
        sc_h, m_h, err_h, ms_h = await _send_shot(
            "effort:high", prompt_text="ok", max_tokens=16, patch={"reasoning_effort": "high"}
        )
        traces.append({
            "step": "effort:high",
            "label": "强思考试探 · reasoning_effort=high",
            "params": {"reasoning_effort": "high"},
            "status": sc_h,
            "ms": ms_h,
            "effective": sc_h == 200,
            **({"error": err_h} if sc_h != 200 else {}),
        })
        if sc_h == 200:
            thinking_map["high"] = {"reasoning_effort": "high"}
        elif sc_h in (400, 422):
            rejected_efforts.append("high")
            sc_xh, _m_xh, err_xh, ms_xh = await _send_shot(
                "effort:xhigh", prompt_text="ok", max_tokens=16, patch={"reasoning_effort": "xhigh"}
            )
            traces.append({
                "step": "effort:xhigh",
                "label": "强思考备选 · reasoning_effort=xhigh",
                "params": {"reasoning_effort": "xhigh"},
                "status": sc_xh,
                "ms": ms_xh,
                "effective": sc_xh == 200,
                **({"error": err_xh} if sc_xh != 200 else {}),
            })
            if sc_xh == 200:
                thinking_map["high"] = {"reasoning_effort": "xhigh"}
            else:
                if sc_xh in (400, 422):
                    rejected_efforts.append("xhigh")
                thinking_map["high"] = dict(thinking_map.get("medium") or {})

        # 2c. low（若 low 已被关思考占用如 GLM 或 Step 1 已拒收，则直接映射 medium/默认不重复试探）
        if off_patch == {"reasoning_effort": "low"} or "low" in rejected_efforts:
            thinking_map["low"] = dict(thinking_map.get("medium") or {})
        else:
            sc_l, _m_l, err_l, ms_l = await _send_shot(
                "effort:low", prompt_text="ok", max_tokens=16, patch={"reasoning_effort": "low"}
            )
            traces.append({
                "step": "effort:low",
                "label": "轻思考试探 · reasoning_effort=low",
                "params": {"reasoning_effort": "low"},
                "status": sc_l,
                "ms": ms_l,
                "effective": sc_l == 200,
                **({"error": err_l} if sc_l != 200 else {}),
            })
            if sc_l == 200:
                thinking_map["low"] = {"reasoning_effort": "low"}
            elif sc_l in (400, 422):
                rejected_efforts.append("low")
                thinking_map["low"] = dict(thinking_map.get("medium") or {})

    # Step 3: 流式 SSE 用量尾帧与 delta 思考字段探测
    supports_stream_usage: bool | None = None
    if proto != "anthropic":
        sc_s, m_s, err_s, ms_s = await _send_shot(
            "stream_usage",
            prompt_text="回复ok",
            max_tokens=32,
            patch={"stream_options": {"include_usage": True}},
            stream=True,
        )
        if sc_s == 200 and m_s is not None:
            supports_stream_usage = bool(m_s.get("has_usage"))
            if not fingerprint and m_s.get("fingerprint"):
                fingerprint = str(m_s["fingerprint"])
            if r_field == "none" and m_s.get("reasoning_field") in _REASONING_RESPONSE_FIELDS:
                r_field = str(m_s["reasoning_field"])
            traces.append({
                "step": "stream_usage",
                "label": "流式 SSE 与尾帧用量探测",
                "params": {"stream": True, "stream_options": {"include_usage": True}},
                "status": sc_s,
                "ms": ms_s,
                "effective": supports_stream_usage,
                "reasoning_field": m_s.get("reasoning_field"),
            })
        else:
            supports_stream_usage = False
            traces.append({
                "step": "stream_usage",
                "label": "流式 SSE 与尾帧用量探测",
                "params": {"stream": True, "stream_options": {"include_usage": True}},
                "status": sc_s,
                "ms": ms_s,
                "effective": False,
                "error": err_s,
            })

    summary_parts: list[str] = []
    if fingerprint:
        summary_parts.append(fingerprint[:36])
    if default_on:
        summary_parts.append(f"关思考={off_label}" if off_label else "默认开思考(未检出关思考开关)")
    else:
        summary_parts.append("默认非思考模型")
    if r_field != "none":
        summary_parts.append(f"思考字段={r_field}")
    high_eff = (thinking_map.get("high") or {}).get("reasoning_effort")
    if high_eff and high_eff != "high":
        summary_parts.append(f"强思考={high_eff}")
    if supports_stream_usage is True:
        summary_parts.append("流式用量=支持")
    elif supports_stream_usage is False:
        summary_parts.append("流式用量=不支持")
    if min_thinking_mt >= 1024:
        summary_parts.append(f"思考保底={min_thinking_mt}")

    profile = normalize_protocol_profile({
        "version": 1,
        "probed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "system_fingerprint": fingerprint,
        "reasoning_default_on": default_on,
        "reasoning_response_field": r_field,
        "thinking_map": thinking_map,
        "rejected_efforts": rejected_efforts,
        **({"supports_stream_usage": supports_stream_usage} if supports_stream_usage is not None else {}),
        "strict_types": True,
        "max_stop_sequences": 4,
        "min_thinking_max_tokens": min_thinking_mt,
        "probe_summary": " · ".join(summary_parts),
    })
    return {
        "ok": True,
        "ms": int((time.monotonic() - t_all) * 1000),
        "protocol_profile": profile,
        "traces": traces,
    }
