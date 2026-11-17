"""A2 端到端测试：模型网关 + 每用户虚拟密钥。

fake-llm 假模型服务挂在 internal 网（见 docker-compose.test.yml），
网关上游指向它。断言的都是外部可见行为：实例环境、网关应答、
到达上游的 Authorization。
"""
import json
import subprocess

import pytest  # noqa: F401
from test_a1_stack import (
    ADMIN,
    ADMIN_PW,
    USER_B,
    USER_B_PW,
    compose,
    create_native_user,
    docker,
    dsh_api,
    login,
    open_dsh,
    stack,  # noqa: F401 — 复用同一个会话级栈 fixture
    wait_spawned,
)

GATEWAY = "http://model-gateway:4000"


def instance_env(username, name):
    out = docker("exec", f"dsh-web-{username}", "printenv", name)
    return out.strip()


def hub_request(path, key, body=None, stream=False):
    """在 hub 容器里（internal 网）向网关发请求，返回 stdout。"""
    script = (
        "import json,urllib.request,sys;"
        f"req=urllib.request.Request('{GATEWAY}{path}',"
        f"data=json.dumps({body!r}).encode() if {body is not None} else None,"
        f"headers={{'Authorization':'Bearer {key}','Content-Type':'application/json'}});"
        "print(urllib.request.urlopen(req,timeout=30).read().decode())"
    )
    return compose("exec", "-T", "hub", "python", "-c", script).stdout


def test_instance_gets_virtual_key_only():
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)
    key = instance_env(ADMIN, "PLATFORM_LLM_KEY")
    assert key.startswith("sk-"), f"虚拟密钥没签发到实例: {key!r}"
    # 实例里没有真实上游密钥（环境和文件都查）
    env_dump = docker("exec", f"dsh-web-{ADMIN}", "env")
    assert "fake-upstream-key" not in env_dump
    assert "LITELLM_MASTER_KEY" not in env_dump
    found = subprocess.run(
        ["docker", "exec", f"dsh-web-{ADMIN}", "grep", "-r", "fake-upstream-key",
         "/home/dsh/.dsh"], capture_output=True, text=True,
    )
    assert "fake-upstream-key" not in found.stdout


def test_streaming_reply_via_gateway():
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)
    key = instance_env(ADMIN, "PLATFORM_LLM_KEY")
    out = hub_request("/v1/chat/completions", key, {
        "model": "intranet-chat",
        "messages": [{"role": "user", "content": "你好"}],
        "stream": True,
    })
    assert "chat.completion.chunk" in out
    assert "data: [DONE]" in out
    # 流式按字符切片，拼回正文再断言
    text = "".join(
        c.get("delta", {}).get("content") or ""
        for c in (
            json.loads(l[5:])["choices"][0]
            for l in out.splitlines()
            if l.startswith("data: {")
        )
    )
    assert "假模型" in text


def test_tool_call_via_gateway():
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    key = instance_env(ADMIN, "PLATFORM_LLM_KEY")
    out = hub_request("/v1/chat/completions", key, {
        "model": "intranet-chat",
        "messages": [{"role": "user", "content": "跑个命令"}],
        "tools": [{
            "type": "function",
            "function": {"name": "bash", "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
            }},
        }],
        "stream": True,
    })
    assert '"tool_calls"' in out
    assert "call_fake_bash" in out


def test_models_listed_in_dsh_settings():
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)
    resp = dsh_api(s, ADMIN)
    assert resp.status_code == 200
    text = resp.text
    assert "intranet-chat" in text, f"模型列表里没有内网模型: {text[:500]}"


def test_two_users_different_keys_at_upstream():
    create_native_user(USER_B, USER_B_PW)
    sa, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(sa, ADMIN)
    sb, _ = login(USER_B, USER_B_PW)
    wait_spawned(sb, USER_B)
    ka = instance_env(ADMIN, "PLATFORM_LLM_KEY")
    kb = instance_env(USER_B, "PLATFORM_LLM_KEY")
    assert ka != kb, "两个用户拿到了同一把虚拟密钥"
    hub_request("/v1/chat/completions", ka, {
        "model": "intranet-chat",
        "messages": [{"role": "user", "content": "hi"}],
    })
    hub_request("/v1/chat/completions", kb, {
        "model": "intranet-chat",
        "messages": [{"role": "user", "content": "hi"}],
    })
    # 上游只见到真实密钥（网关把虚拟密钥换成了它），两个用户的虚拟密钥不同
    script = (
        "import urllib.request;"
        "print(urllib.request.urlopen('http://fake-llm:8080/_seen',timeout=10)"
        ".read().decode())"
    )
    seen = compose("exec", "-T", "hub", "python", "-c", script).stdout
    auths = json.loads(seen)["auth_headers"]
    assert auths and all(a == "Bearer fake-upstream-key-for-tests" for a in auths)
