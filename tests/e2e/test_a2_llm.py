"""A2 端到端测试：模型网关 + 每用户虚拟密钥。

mock-llm 假模型服务只挂在 egress 网（见 docker-compose.test.yml），
复刻生产里"上游在 internal 网外"的边界；网关经 egress 出站到达它。
断言的都是外部可见行为：实例环境、网关应答、到达上游的 Authorization，
以及 DSH 真实对话/工具执行的端到端链路。
"""
import json
import subprocess

import pytest  # noqa: F401
from test_a1_stack import (
    ADMIN,
    ADMIN_PW,
    ORIGIN,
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


def test_hub_env_has_no_upstream_secrets():
    """hub 只拿它需要的变量：真实上游密钥和 DB 密码不进对外暴露的 hub。"""
    out = compose("exec", "-T", "hub", "printenv").stdout
    for name in (
        "LLM_UPSTREAM_API_KEY", "LLM_UPSTREAM_BASE_URL",
        "LITELLM_DB_PASSWORD", "LITELLM_DB_DSN",
    ):
        assert name not in out, f"hub 环境里不该有 {name}"
    assert "fake-upstream-key" not in out


def test_instance_gets_virtual_key_only():
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)
    key = instance_env(ADMIN, "DSH_MODEL_API_KEY")
    assert key.startswith("sk-"), f"虚拟密钥没签发到实例: {key!r}"
    # 实例里没有真实上游密钥（环境和整个工作区都查）
    env_dump = docker("exec", f"dsh-web-{ADMIN}", "env")
    assert "fake-upstream-key" not in env_dump
    assert "LITELLM_MASTER_KEY" not in env_dump
    found = subprocess.run(
        ["docker", "exec", f"dsh-web-{ADMIN}", "grep", "-r", "fake-upstream-key",
         "/home/dsh"], capture_output=True, text=True,
    )
    assert "fake-upstream-key" not in found.stdout


def test_streaming_reply_via_gateway():
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)
    key = instance_env(ADMIN, "DSH_MODEL_API_KEY")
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
    key = instance_env(ADMIN, "DSH_MODEL_API_KEY")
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
    # 分档模型列表（O3 起）：实例展示三档，档位默认模型由网关侧
    # 映射到真实上游（intranet-chat 是 e2e 栈的档位默认值）
    for tier in ("dsh-deep", "dsh-std", "dsh-fast"):
        assert tier in text, f"模型列表里没有档位 {tier}: {text[:500]}"


def test_two_users_different_keys_at_upstream():
    create_native_user(USER_B, USER_B_PW)
    sa, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(sa, ADMIN)
    sb, _ = login(USER_B, USER_B_PW)
    wait_spawned(sb, USER_B)
    ka = instance_env(ADMIN, "DSH_MODEL_API_KEY")
    kb = instance_env(USER_B, "DSH_MODEL_API_KEY")
    assert ka != kb, "两个用户拿到了同一把虚拟密钥"
    hub_request("/v1/chat/completions", ka, {
        "model": "intranet-chat",
        "messages": [{"role": "user", "content": "hi"}],
    })
    hub_request("/v1/chat/completions", kb, {
        "model": "intranet-chat",
        "messages": [{"role": "user", "content": "hi"}],
    })
    # 上游只见到真实密钥（网关把虚拟密钥换成了它），两个用户的虚拟密钥不同。
    # mock-llm 只挂 egress 网，/_seen 从它容器里读
    script = (
        "import urllib.request;"
        "print(urllib.request.urlopen('http://127.0.0.1:8080/_seen',timeout=10)"
        ".read().decode())"
    )
    seen = compose("exec", "-T", "mock-llm", "python", "-c", script).stdout
    auths = json.loads(seen)["auth_headers"]
    assert auths and all(a == "Bearer fake-upstream-key-for-tests" for a in auths)


def _dsh_headless(username, prompt, timeout=300):
    """在实例容器里用真实 DSH 跑一次任务（dsh headless），
    走与 web 同一套 home + 管理员补丁 → 虚拟密钥 → 网关 → 上游。

    以 dsh 用户跑：root exec 的 HOME=/root，会话会落 /root/.dsh，
    卷持久断言（A6）与用户可见路径都对不上。"""
    r = subprocess.run(
        ["docker", "exec", "--user", "dsh", f"dsh-web-{username}",
         "dsh", "headless",
         "--patch", "/tmp/dsh-headless.patch.yml", prompt],
        capture_output=True, text=True, timeout=timeout,
    )
    return r


def test_dsh_conversation_via_gateway():
    """验收路径本身：DSH 用虚拟密钥经网关完成一轮对话（含流式）。"""
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)
    r = _dsh_headless(ADMIN, "用一句话打个招呼")
    assert r.returncode == 0, f"headless 失败:\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}"
    assert "假模型" in r.stdout, f"回复不是上游假模型的内容:\n{r.stdout[-2000:]}"


def test_dsh_tool_call_via_gateway():
    """智能体执行命令：mock-llm 回 bash 工具调用，DSH 在实例里执行后
    把结果送回上游；假模型第二轮把工具输出回声进回复，据此断言整链。"""
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)
    r = _dsh_headless(ADMIN, "用 bash 工具执行一条命令")
    assert r.returncode == 0, f"headless 失败:\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}"
    # echo mock-llm-tool-ran 的输出必须真的在实例里跑出来并到达上游
    assert "mock-llm-tool-ran" in r.stdout, \
        f"工具输出没回到回复里:\n{r.stdout[-2000:]}"


def test_user_patch_file_survives_recreate():
    """用户自己的 cordis.patch.yml 跨容器重建保留——管理员补丁走
    --patch 叠加，不再回写这个文件。"""
    import time

    import requests

    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)
    cname = f"dsh-web-{ADMIN}"
    # 合法的用户 patch（DSH 启动时按 patch 列表解析，非法文件会让实例起不来）
    marker = (
        "- id: agent-default-model\n"
        "  config:\n"
        "    provider: user-choice\n"
        "    model: user-model-marker\n"
    )
    docker("exec", cname, "sh", "-c",
           "mkdir -p /home/dsh/.dsh && printf '%s\\n' "
           "'- id: agent-default-model' '  config:' '    provider: user-choice' "
           "'    model: user-model-marker' > /home/dsh/.dsh/cordis.patch.yml")
    # 重建容器（同数据卷），重新登录拉起；start.sh 每次都会跑
    docker("rm", "-f", cname)
    for _ in range(60):
        try:
            r = requests.get(f"{ORIGIN}/user/{ADMIN}/", timeout=5,
                             allow_redirects=False)
            if r.status_code in (301, 302, 303, 502):
                break
        except requests.exceptions.RequestException:
            pass
        time.sleep(1)
    s2, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s2, ADMIN)
    open_dsh(s2, ADMIN)
    out = docker("exec", cname, "cat", "/home/dsh/.dsh/cordis.patch.yml")
    assert out.strip() == marker.strip(), f"用户 patch 被覆盖: {out!r}"
    # 管理员补丁照常生成并生效
    assert "intranet" in docker("exec", cname, "cat", "/tmp/dsh-admin.patch.yml")


def test_gateway_fails_fast_on_bad_models():
    """LLM_MODELS 配置坏了要在启动时报出可读错误，不是静默起不来。"""
    bad = subprocess.run(
        ["docker", "run", "--rm",
         "-e", "LITELLM_MASTER_KEY=sk-x",
         "-e", "LLM_UPSTREAM_BASE_URL=http://x/v1",
         "-e", "LLM_UPSTREAM_API_KEY=k",
         "-e", "LITELLM_DB_PASSWORD=pw",
         "-e", "LITELLM_DB_DSN=postgresql://litellm@db:5432/litellm",
         "-e", "LLM_MODELS=not-json",
         "dsh-web-model-gateway:local"],
        capture_output=True, text=True, timeout=30,
    )
    assert bad.returncode != 0
    assert "LLM_MODELS" in bad.stderr + bad.stdout


def test_instance_fails_fast_on_bad_models():
    """实例侧同样的校验：DSH_MODEL_LIST 坏了，start.sh 报可读错误退出。"""
    bad = subprocess.run(
        ["docker", "run", "--rm", "--user", "dsh",
         "-e", "DSH_PUBLIC_ORIGIN=http://127.0.0.1:8000",
         "-e", "DSH_MODEL_BASE_URL=http://x/v1",
         "-e", "DSH_MODEL_API_KEY=sk-x",
         "-e", "DSH_MODEL_LIST=not-json",
         "dsh-web-instance:0.2.2-rc.2"],
        capture_output=True, text=True, timeout=60,
    )
    assert bad.returncode != 0
    assert "DSH_MODEL_LIST" in bad.stderr + bad.stdout
