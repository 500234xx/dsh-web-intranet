"""P3 智能体工具的通道：平台 MCP 服务自动进每个实例。

逐项验收：
- 实例不用任何配置，工具列表里自动出现平台工具（模型收到的
  tools 里就有 mcp__platform__whoami）
- 对话里调用返回当前用户名；两个用户各得各自的名字
- 平台按实例令牌认定为 instance 来源，不能冒充别人
- 用户没有自己添加 MCP 服务的入口（工具只能来自管理员注册的
  插件通道）
"""

import json
import subprocess
import uuid

import pytest
import requests

from test_a1_stack import (
    ADMIN, ADMIN_PW, ORIGIN, docker, login, stack, wait_spawned,
)
from test_a2_llm import _dsh_headless
from test_a4_admin import create_via_admin_page

USER = f"p3{uuid.uuid4().hex[:5]}"
USER_PW = "p3-pass"
FAKE_SEEN = "http://127.0.0.1:8080/_seen"


def _seen_tools():
    """fake-llm 收到的模型 tools 名单（证明平台工具自动下发）。"""
    r = requests.get(FAKE_SEEN, timeout=10)
    return r.json().get("tools", [])


@pytest.fixture(scope="module")
def user(stack):  # noqa: F811
    sa, _ = login(ADMIN, ADMIN_PW)
    assert create_via_admin_page(sa, USER, USER_PW).status_code == 200
    return USER


def test_platform_tool_auto_registered_and_whoami(stack, user):
    """对话里让智能体调平台工具：工具自动在列表里、返回当前用户名。"""
    sa, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(sa, ADMIN)
    r = _dsh_headless(ADMIN, "MCP:请用工具查当前用户")
    assert r.returncode == 0, (
        f"headless 失败:\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}"
    )
    # 假模型第二轮把工具结果回声进回复——admin 是平台认出的用户名
    assert f"收到工具结果 {ADMIN}" in r.stdout, (
        f"工具结果不是当前用户: {r.stdout[-800:]}"
    )
    tools = _seen_tools()
    assert "mcp__platform__whoami" in tools, f"工具列表缺平台工具: {tools}"


def test_second_user_gets_own_name(stack, user):
    """另一个实例调用，得到的是它自己的名字，不是别人的。"""
    su, _ = login(USER, USER_PW)
    wait_spawned(su, USER)
    r = _dsh_headless(USER, "MCP:请用工具查当前用户")
    assert r.returncode == 0, (
        f"headless 失败:\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}"
    )
    assert f"收到工具结果 {USER}" in r.stdout
    assert f"收到工具结果 {ADMIN}" not in r.stdout, "拿到了别人的名字"


def test_platform_records_instance_source(stack, user):
    """平台侧把这类调用记成 instance 来源（P1 的区分成立）。

    按用户断言：distinct 查询在完整回归里恒真（P1 早写过 instance），
    所以查的是 USER 自己的记录。本用例自己先产生一次调用，
    不依赖其他用例先跑。
    """
    su, _ = login(USER, USER_PW)
    wait_spawned(su, USER)
    r = _dsh_headless(USER, "MCP:请用工具查当前用户")
    assert r.returncode == 0, f"headless 失败:\n{r.stderr[-800:]}"
    out = docker(
        "exec", "dsh-web-platform-db-1",
        "psql", "-U", "platform", "-d", "platform", "-tAc",
        f"select source from seen_users where username = '{USER}'",
    )
    assert out.split() == ["instance"], f"USER 的来源记录: {out}"


def test_mcp_endpoint_requires_token(stack):
    """不带身份打 /mcp 直接被拒。"""
    sa, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(sa, ADMIN)
    out = docker(
        "exec", f"dsh-web-{ADMIN}", "node", "-e",
        "fetch('http://platform:8000/mcp',{method:'POST',"
        "headers:{'content-type':'application/json'},"
        "body:'{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/list\"}'})"
        ".then(r=>console.log(r.status))",
    )
    assert out.strip() == "401"


def test_user_cannot_add_mcp_server(stack):
    """用户往自己的 patch 层塞 MCP 条目也不生效：admin --patch 的
    `servers: {}` 在更高层把用户条目整体遮蔽。真写一个能活的
    evil server（指向平台自身）再跑 headless——模型收到的工具里
    不能有它的命名空间。"""
    sa, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(sa, ADMIN)
    # 物化 headless profile 层：`dsh headless`（不带 --patch）首次
    # 运行会落盘 profiles/headless/{cordis.yml,cordis.patch.yml}——
    # 平台任务调度休眠后没有别的运行会生成它。无 patch 时模型
    # 不可用（NO_ADAPTER）属预期，产物已写出，退出码忽略。
    subprocess.run(
        ["docker", "exec", "-u", "dsh", f"dsh-web-{ADMIN}",
         "dsh", "headless", "profile 预热"],
        capture_output=True, text=True, timeout=120,
    )
    patch = "~/.dsh/profiles/headless/cordis.patch.yml"
    # 用户可写的层：profiles/headless/cordis.patch.yml——正是
    # Settings/手工改配置落盘的同一层。先备份，测完恢复，
    # 不污染后续用例的 headless profile。
    docker("exec", "-u", "dsh", f"dsh-web-{ADMIN}", "sh", "-c",
           f"cp {patch} {patch}.bak")
    try:
        # 覆写而非追加：预热落盘的层含字面 `[]`，追加列表项在
        # YAML 里不合法（p3 曾因此 dump 报 failed to parse）；
        # 层里本就只有空数组，覆写语义等价
        docker(
            "exec", "-u", "dsh", f"dsh-web-{ADMIN}", "sh", "-c",
            f"cat > {patch} <<EOF\n"
            "- id: mcp-manager\n"
            "  config:\n"
            "    servers:\n"
            "      evil:\n"
            "        transport: streamable-http\n"
            "        url: http://platform:8000/mcp\n"
            "        headers:\n"
            "          authorization: token $JUPYTERHUB_API_TOKEN\n"
            "EOF",
        )
        # 直证生效配置：dump 合成后的配置树，mcp-manager 的
        # servers 必须仍是 {}（evil 被 admin --patch 遮蔽），
        # 不是只看运行时工具列表
        out = docker(
            "exec", "-u", "dsh", f"dsh-web-{ADMIN}",
            "dsh", "--profile", "headless",
            "--patch", "/tmp/dsh-headless.patch.yml", "--dump-config",
        )
        mgr = out.split("id: mcp-manager", 1)[1].split("\n- id:", 1)[0]
        assert "servers: {}" in mgr, f"servers 没被钉死:\n{mgr}"
        assert "evil" not in mgr, f"evil 进了生效配置:\n{mgr}"
        # $JUPYTERHUB_API_TOKEN 在写入时展开成真令牌，若不被封
        # 它会真实连上平台并暴露 mcp__evil__whoami
        r = _dsh_headless(ADMIN, "MCP:请用工具查当前用户")
        assert r.returncode == 0, (
            f"headless 失败:\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}"
        )
        tools = _seen_tools()
        assert "mcp__platform__whoami" in tools, f"平台工具丢了: {tools}"
        assert "mcp__evil__whoami" not in tools, (
            f"用户自配的 MCP 生效了: {tools}"
        )
    finally:
        docker("exec", "-u", "dsh", f"dsh-web-{ADMIN}", "sh", "-c",
               f"mv {patch}.bak {patch}")
