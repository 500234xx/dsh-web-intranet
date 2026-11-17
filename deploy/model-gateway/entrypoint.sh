#!/bin/bash
# 从环境渲染 litellm config 再启动代理。
# 模型列表来自 LLM_MODELS（JSON 数组：[{id, upstream, contextWindow}]），
# 上游地址/密钥/主密钥都只在网关一侧。
set -euo pipefail

: "${LITELLM_MASTER_KEY:?LITELLM_MASTER_KEY 未配置（见 deploy/.env.example）}"
: "${LLM_UPSTREAM_BASE_URL:?LLM_UPSTREAM_BASE_URL 未配置}"
: "${LLM_UPSTREAM_API_KEY:?LLM_UPSTREAM_API_KEY 未配置}"
: "${LLM_MODELS:?LLM_MODELS 未配置（JSON 数组）}"

python3 - <<'PY'
import json, os

models = json.loads(os.environ["LLM_MODELS"])
entries = []
for m in models:
    # openai/<id> 走 OpenAI 兼容协议；上游可以是任意 OpenAI 兼容服务
    entries.append({
        "model_name": m["id"],
        "litellm_params": {
            "model": f"openai/{m['upstream']}",
            "api_base": "os.environ/LLM_UPSTREAM_BASE_URL",
            "api_key": "os.environ/LLM_UPSTREAM_API_KEY",
        },
    })

config = {
    "model_list": entries,
    "general_settings": {"master_key": "os.environ/LITELLM_MASTER_KEY"},
    "litellm_settings": {"drop_params": True},
}
with open("/app/litellm-config.yaml", "w") as f:
    json.dump(config, f)
PY

exec litellm --config /app/litellm-config.yaml --port 4000 --host 0.0.0.0
