#!/bin/bash
# 从环境渲染 litellm config 再启动代理。
# 模型列表来自 LLM_MODELS（JSON 数组：[{id, upstream, contextWindow}]），
# 上游地址/密钥/主密钥都只在网关一侧。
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
entries = []
pool = {}
for m in models:
    if not isinstance(m, dict) or not m.get("id") or not m.get("upstream"):
        sys.exit(f"LLM_MODELS 条目缺 id/upstream: {m!r}")
    pool[m["id"]] = m


def params_for(upstream):
    # openai/<id> 走 OpenAI 兼容协议；上游可以是任意 OpenAI 兼容服务
    p = {
        "model": f"openai/{upstream}",
        "api_base": "os.environ/LLM_UPSTREAM_BASE_URL",
        "api_key": "os.environ/LLM_UPSTREAM_API_KEY",
    }
    # 部分上游要求额外请求头（如 OpenCode Go 的 x-opencode-session）
    extra = os.environ.get("LLM_UPSTREAM_EXTRA_HEADERS")
    if extra:
        p["extra_headers"] = json.loads(extra)
    return p


# 池模型按原名注册：运营后台测试与用量日志认原名
for m in models:
    entries.append(
        {"model_name": m["id"], "litellm_params": params_for(m["upstream"])})

# 档位：实例只调 dsh-deep/std/fast，默认指向池里第一个/指定项；
# 运营后台改档经管理 API 热更新（platform 启动也会按配置中心重放）
first = models[0]["id"]
for t in json.loads(os.environ.get("DSH_MODEL_TIERS") or "[]"):
    if not isinstance(t, dict) or not t.get("id"):
        continue
    target = pool.get(t.get("default") or "", pool.get(first, {}))
    if not target:
        continue
    entries.append(
        {"model_name": t["id"],
         "litellm_params": params_for(target["upstream"])})

config = {
    "model_list": entries,
    "general_settings": {"master_key": "os.environ/LITELLM_MASTER_KEY"},
    "litellm_settings": {"drop_params": True},
}
with open("/app/litellm-config.yaml", "w") as f:
    json.dump(config, f)
PY

exec litellm --config /app/litellm-config.yaml --port 4000 --host 0.0.0.0
