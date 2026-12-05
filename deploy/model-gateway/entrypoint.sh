#!/bin/bash
# 从环境渲染 litellm config 再启动透明模型路由池网关。
# 基底模型列表来自 LLM_MODELS（JSON 数组：[{id, upstream, base_url?, endpoint_url?, api_key?, headers?, weight?, contextWindow?}]），
# 上游地址/密钥/自定义鉴权 Header/主密钥都只在网关一侧。
set -euo pipefail

: "${LITELLM_MASTER_KEY:?LITELLM_MASTER_KEY 未配置（见 deploy/.env.example）}"
: "${LLM_UPSTREAM_BASE_URL:?LLM_UPSTREAM_BASE_URL 未配置}"
: "${LLM_UPSTREAM_API_KEY:?LLM_UPSTREAM_API_KEY 未配置}"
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
    clean = str(raw_url or "").strip().rstrip("/")
    if clean.endswith("/chat/completions"):
        clean = clean[: -len("/chat/completions")].rstrip("/")
    return clean


def params_for(item: dict) -> dict:
    upstream = str(item["upstream"]).strip()
    raw_url = str(item.get("endpoint_url") or item.get("base_url") or "").strip()
    api_base = normalize_api_base(raw_url) if raw_url else "os.environ/LLM_UPSTREAM_BASE_URL"
    node_headers = item.get("headers") if isinstance(item.get("headers"), dict) else {}
    merged_headers = {
        **env_extra_headers,
        **{str(k).strip(): str(v) for k, v in node_headers.items() if str(k).strip()},
    }
    raw_key = str(item.get("api_key") or "").strip()
    if raw_key:
        api_key = raw_key
    elif merged_headers:
        api_key = "custom-header-auth"
    else:
        api_key = "os.environ/LLM_UPSTREAM_API_KEY"

    p = {
        "model": f"openai/{upstream}",
        "api_base": api_base,
        "api_key": api_key,
    }
    if merged_headers:
        p["extra_headers"] = merged_headers
    try:
        weight = int(item.get("weight") or 1)
    except (TypeError, ValueError):
        weight = 1
    if weight > 1:
        p["weight"] = min(weight, 100)
    return p


entries = []
for m in models:
    if not isinstance(m, dict) or not m.get("id") or not m.get("upstream"):
        sys.exit(f"LLM_MODELS 条目缺 id/upstream: {m!r}")
    entries.append({"model_name": m["id"], "litellm_params": params_for(m)})

# 逻辑模型池部署（dsh-default / dsh-fast / dsh-vl）不进静态 config：
# 统一由 platform 经 LiteLLM 管理 API 落 DB（STORE_MODEL_IN_DB），支持多节点负载均衡热增删与回退。
config = {
    "model_list": entries,
    "router_settings": {
        "routing_strategy": "simple-shuffle",
        "num_retries": 2,
        "allowed_fails": 2,
        "cooldown_time": 15,
    },
    "general_settings": {"master_key": "os.environ/LITELLM_MASTER_KEY"},
    "litellm_settings": {"drop_params": True},
}
with open("/app/litellm-config.yaml", "w") as f:
    json.dump(config, f)
PY

exec litellm --config /app/litellm-config.yaml --port 4000 --host 0.0.0.0
