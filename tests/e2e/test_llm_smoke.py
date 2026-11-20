"""真实模型冒烟测试：直连部署配置里的上游做一次流式对话。

没配密钥时自动跳过（e2e 栈里上游是假模型，这条是给真实部署冒烟用的）：

    DSH_SMOKE_LLM_BASE_URL=http://real-llm/v1 \
    DSH_SMOKE_LLM_API_KEY=sk-real \
    DSH_SMOKE_LLM_MODEL=some-chat \
    pytest tests/e2e/test_llm_smoke.py
"""
import json
import os
import urllib.request

import pytest

BASE_URL = os.environ.get("DSH_SMOKE_LLM_BASE_URL")
API_KEY = os.environ.get("DSH_SMOKE_LLM_API_KEY")
MODEL = os.environ.get("DSH_SMOKE_LLM_MODEL")

pytestmark = pytest.mark.skipif(
    not (BASE_URL and API_KEY and MODEL),
    reason="未配置真实模型（DSH_SMOKE_LLM_*），自动跳过",
)


def test_real_model_streams():
    req = urllib.request.Request(
        f"{BASE_URL.rstrip('/')}/chat/completions",
        data=json.dumps({
            "model": MODEL,
            "messages": [{"role": "user", "content": "用一句话回答：1+1=?"}],
            "stream": True,
        }).encode(),
        headers={
            "Authorization": f"Bearer {API_KEY}",
            "Content-Type": "application/json",
        },
    )
    body = urllib.request.urlopen(req, timeout=60).read().decode()
    assert "data:" in body
    assert "[DONE]" in body or '"finish_reason"' in body


def test_real_model_tool_call():
    req = urllib.request.Request(
        f"{BASE_URL.rstrip('/')}/chat/completions",
        data=json.dumps({
            "model": MODEL,
            "messages": [{"role": "user", "content": "执行 echo hi"}],
            "tools": [{
                "type": "function",
                "function": {"name": "bash", "parameters": {
                    "type": "object",
                    "properties": {"command": {"type": "string"}},
                }},
            }],
        }).encode(),
        headers={
            "Authorization": f"Bearer {API_KEY}",
            "Content-Type": "application/json",
        },
    )
    resp = json.loads(urllib.request.urlopen(req, timeout=60).read())
    assert resp["choices"], f"真实模型返回空: {resp}"
