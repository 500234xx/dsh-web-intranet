#!/bin/bash
# 从环境渲染 litellm config 再启动透明模型路由池网关。
# 基底模型列表来自 LLM_MODELS（JSON 数组：[{id, upstream, base_url?, endpoint_url?, api_key?, headers?, weight?, contextWindow?}]），
# 上游地址/密钥/自定义鉴权 Header/主密钥都只在网关一侧。
set -euo pipefail

: "${LITELLM_MASTER_KEY:?LITELLM_MASTER_KEY 未配置（见 deploy/.env.example）}"
: "${LLM_UPSTREAM_BASE_URL:?LLM_UPSTREAM_BASE_URL 未配置}"
# 允许纯自定义 Header / Query 鉴权场景留空 LLM_UPSTREAM_API_KEY，缺省回退无 Bearer 哨兵
if [ -z "${LLM_UPSTREAM_API_KEY:-}" ]; then
    export LLM_UPSTREAM_API_KEY="__dsh_no_bearer__"
fi
: "${LLM_MODELS:?LLM_MODELS 未配置（JSON 数组）}"
: "${LITELLM_DB_PASSWORD:?LITELLM_DB_PASSWORD 未配置}"
: "${LITELLM_DB_DSN:?LITELLM_DB_DSN 未配置}"

# DB 密码可能含 @ # / : % 等字符，转义后再拼进 URI
export DATABASE_URL="$(python3 - <<'PY'
import os, urllib.parse
dsn = os.environ["LITELLM_DB_DSN"]
pw = urllib.parse.quote(os.environ["LITELLM_DB_PASSWORD"], safe="")
print(dsn.replace("litellm@", f"litellm:{pw}@", 1))
PY
)"

python3 - <<'PY'
import json, os, sys

try:
    models = json.loads(os.environ["LLM_MODELS"])
except ValueError as e:
    sys.exit(f"LLM_MODELS 不是合法 JSON: {e}")
if not isinstance(models, list) or not models:
    sys.exit("LLM_MODELS 必须是非空 JSON 数组（[{id, upstream, ...}]）")

env_extra_headers = {}
raw_extra = (os.environ.get("LLM_UPSTREAM_EXTRA_HEADERS") or "").strip()
if raw_extra:
    parsed_extra = json.loads(raw_extra)
    if isinstance(parsed_extra, dict):
        env_extra_headers = {str(k): str(v) for k, v in parsed_extra.items() if str(k).strip()}


def normalize_api_base(raw_url: str) -> str:
    clean = str(raw_url or "").strip()
    if not clean:
        return ""
    if "?" in clean:
        path_part, q_part = clean.split("?", 1)
    else:
        path_part, q_part = clean, ""
    path_part = path_part.rstrip("/")
    for suffix in ("/chat/completions", "/models"):
        if path_part.endswith(suffix):
            path_part = path_part[: -len(suffix)].rstrip("/")
    return f"{path_part}?{q_part}" if q_part else path_part


PROTOCOL_PREFIXES = ("openai", "anthropic", "deepseek", "dashscope", "volcengine", "ollama_chat")


def format_litellm_model(upstream: str, protocol: str = "openai") -> str:
    u = str(upstream or "").strip()
    if not u:
        return "openai/"
    if "/" in u:
        head = u.split("/", 1)[0].strip().lower()
        if head in PROTOCOL_PREFIXES:
            return u
    proto = str(protocol or "openai").strip().lower()
    if proto not in PROTOCOL_PREFIXES:
        proto = "openai"
    return f"{proto}/{u}"


def _build_node_entries(item: dict) -> list[dict]:
    upstream = str(item["upstream"]).strip()
    protocol = str(item.get("protocol") or "openai").strip().lower()
    model_str = format_litellm_model(upstream, protocol)
    env_headers = env_extra_headers
    node_headers = item.get("headers") if isinstance(item.get("headers"), dict) else {}
    merged_headers = {
        **env_headers,
        **{str(k).strip(): str(v) for k, v in node_headers.items() if str(k).strip()},
    }
    raw_query = item.get("query_params") if isinstance(item.get("query_params"), dict) else {}
    query_params = {str(k).strip(): str(v) for k, v in raw_query.items() if str(k).strip()}
    auth_mode = str(item.get("auth_mode") or "").strip().lower()
    raw_key = str(item.get("api_key") or "").strip()
    if auth_mode in ("none", "custom_headers", "query"):
        api_key = "__dsh_no_bearer__"
    elif raw_key:
        api_key = raw_key
    elif merged_headers or query_params:
        api_key = "__dsh_no_bearer__"
    else:
        api_key = "os.environ/LLM_UPSTREAM_API_KEY"

    endpoints = item.get("endpoints") if isinstance(item.get("endpoints"), list) else []
    ep_rows = []
    for ep in endpoints:
        if isinstance(ep, dict):
            u = str(ep.get("url") or ep.get("endpoint_url") or "").strip()
            w = ep.get("weight")
            k = str(ep.get("api_key") or "").strip()
        else:
            u = str(ep or "").strip()
            w = None
            k = ""
        if u:
            ep_rows.append((u, w, k))
    if not ep_rows:
        raw_url = str(item.get("endpoint_url") or item.get("base_url") or "").strip()
        ep_rows.append((raw_url, item.get("weight"), ""))

    out = []
    for ep_url, ep_w, ep_key in ep_rows:
        api_base = normalize_api_base(ep_url) if ep_url else "os.environ/LLM_UPSTREAM_BASE_URL"
        merged_query = dict(query_params)
        if api_base and not api_base.startswith("os.environ/") and "?" in api_base:
            import urllib.parse as _up
            _base_part, _q_part = api_base.split("?", 1)
            _inline_q = dict(_up.parse_qsl(_q_part, keep_blank_values=True))
            # 统一将 query 参数收口至 extra_query，避免 api_base 与 extra_query 重复拼接同一键
            merged_query = {**_inline_q, **merged_query}
            api_base = _base_part
        eff_api_key = ep_key if ep_key and auth_mode not in ("none", "custom_headers", "query") else api_key
        p = {
            "model": model_str,
            "api_base": api_base,
            "api_key": eff_api_key,
        }
        if merged_headers:
            p["extra_headers"] = merged_headers
        if merged_query:
            p["extra_query"] = merged_query
        default_body = item.get("default_body") if isinstance(item.get("default_body"), dict) else {}
        if default_body:
            p["extra_body"] = dict(default_body)
        try:
            weight = int(ep_w if ep_w is not None else (item.get("weight") or 1))
        except (TypeError, ValueError):
            weight = 1
        if weight > 1:
            p["weight"] = min(weight, 100)
        out.append({"model_name": item["id"], "litellm_params": p})
    return out


entries = []
for m in models:
    if not isinstance(m, dict) or not m.get("id") or not m.get("upstream"):
        sys.exit(f"LLM_MODELS 条目缺 id/upstream: {m!r}")
    entries.extend(_build_node_entries(m))


def _env_int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(os.environ.get(name) or default)))
    except (TypeError, ValueError):
        return default


request_timeout = _env_int("LITELLM_REQUEST_TIMEOUT", 180, 5, 600)
stream_timeout = _env_int("LITELLM_STREAM_TIMEOUT", 180, 5, 600)
num_retries = _env_int("LITELLM_NUM_RETRIES", 2, 0, 5)
allowed_fails = _env_int("LITELLM_ALLOWED_FAILS", 2, 1, 20)
cooldown_time = _env_int("LITELLM_COOLDOWN_TIME", 15, 0, 300)
routing_strategy = (os.environ.get("LITELLM_ROUTING_STRATEGY") or "simple-shuffle").strip() or "simple-shuffle"

# 逻辑模型池部署（dsh-default / dsh-fast 等）不进静态 config：
# 统一由 platform 经 LiteLLM 管理 API 落 DB（STORE_MODEL_IN_DB），支持多节点负载均衡热增删与回退。
config = {
    "model_list": entries,
    "router_settings": {
        "routing_strategy": routing_strategy,
        "num_retries": num_retries,
        "allowed_fails": allowed_fails,
        "cooldown_time": cooldown_time,
        "timeout": request_timeout,
    },
    "general_settings": {"master_key": "os.environ/LITELLM_MASTER_KEY"},
    "litellm_settings": {
        "drop_params": True,
        "request_timeout": request_timeout,
        "stream_timeout": stream_timeout,
    },
}
with open("/app/litellm-config.yaml", "w") as f:
    json.dump(config, f)

with open("/app/sitecustomize.py", "w", encoding="utf-8") as sf:
    sf.write('''import urllib.parse as _up
import openai as _openai

_SENTINEL = "__dsh_no_bearer__"

def _patch_openai_client():
    _orig_sync_auth = _openai.OpenAI.auth_headers.fget
    _orig_async_auth = _openai.AsyncOpenAI.auth_headers.fget
    _openai.OpenAI.auth_headers = property(
        lambda self: {} if getattr(self, "api_key", None) == _SENTINEL else _orig_sync_auth(self)
    )
    _openai.AsyncOpenAI.auth_headers = property(
        lambda self: {} if getattr(self, "api_key", None) == _SENTINEL else _orig_async_auth(self)
    )

    _orig_sync_init = _openai.OpenAI.__init__
    _orig_async_init = _openai.AsyncOpenAI.__init__

    def _split_base_query(kwargs):
        bu = kwargs.get("base_url")
        bu_str = str(bu) if bu is not None else ""
        if bu_str and "?" in bu_str:
            base_part, q_part = bu_str.split("?", 1)
            q_dict = dict(_up.parse_qsl(q_part, keep_blank_values=True))
            if q_dict:
                existing_q = kwargs.get("default_query") or {}
                merged_q = {**q_dict, **(existing_q if isinstance(existing_q, dict) else {})}
                kwargs["base_url"] = base_part
                kwargs["default_query"] = merged_q

    def _wrapped_sync_init(self, *args, **kwargs):
        _split_base_query(kwargs)
        return _orig_sync_init(self, *args, **kwargs)

    def _wrapped_async_init(self, *args, **kwargs):
        _split_base_query(kwargs)
        return _orig_async_init(self, *args, **kwargs)

    _openai.OpenAI.__init__ = _wrapped_sync_init
    _openai.AsyncOpenAI.__init__ = _wrapped_async_init

    # 兼容 anthropic 协议节点：同样剥离 base_url query 至 default_query 并禁用哨兵 Bearer
    try:
        import anthropic as _anthropic
        for _cls in (_anthropic.Anthropic, _anthropic.AsyncAnthropic):
            _orig_init = _cls.__init__
            def _make_init(orig):
                def _wrapped(self, *args, **kwargs):
                    _split_base_query(kwargs)
                    return orig(self, *args, **kwargs)
                return _wrapped
            _cls.__init__ = _make_init(_orig_init)
            if hasattr(_cls, "auth_headers") and hasattr(_cls.auth_headers, "fget"):
                _orig_ah = _cls.auth_headers.fget
                _cls.auth_headers = property(
                    lambda self, _f=_orig_ah: {} if getattr(self, "api_key", None) == _SENTINEL else _f(self)
                )
    except Exception:
        pass

try:
    _patch_openai_client()
except Exception:
    pass
''')
PY

export PYTHONPATH="/app${PYTHONPATH:+:$PYTHONPATH}"
_NUM_WORKERS="${LITELLM_NUM_WORKERS:-2}"
if ! [[ "$_NUM_WORKERS" =~ ^[1-9][0-9]*$ ]]; then
    _NUM_WORKERS="2"
fi
exec litellm --config /app/litellm-config.yaml --port 4000 --host 0.0.0.0 --num_workers "${_NUM_WORKERS}"
