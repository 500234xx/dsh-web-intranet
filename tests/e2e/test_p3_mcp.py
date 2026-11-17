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


def test_platform_tool_auto_registered_and_whoami(stack):
    """对话里让智能体调平台工具：工具自动在列表里、返回当前用户名。"""
    sa, _ = login(ADMIN, ADMIN_PW)
    assert create_via_admin_page(sa, USER, USER_PW).status_code == 200
    wait_spawned(sa, ADMIN)
    r = _dsh_headless(ADMIN, "MCP:请用工具查当前用户")
    assert r.returncode == 0, (
        f"headless 失败:\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}"
    )
    # 假模型第二轮把工具结果回声进回复——admin 是平台认出的用户名
    assert ADMIN in r.stdout, f"工具结果不是当前用户: {r.stdout[-800:]}"
    tools = _seen_tools()
    assert "mcp__platform__whoami" in tools, f"工具列表缺平台工具: {tools}"


def test_second_user_gets_own_name(stack):
    """另一个实例调用，得到的是它自己的名字，不是别人的。"""
    su, _ = login(USER, USER_PW)
    wait_spawned(su, USER)
    r = _dsh_headless(USER, "MCP:请用工具查当前用户")
    assert r.returncode == 0, (
        f"headless 失败:\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}"
    )
    assert USER in r.stdout
    assert f"收到工具结果 {ADMIN}" not in r.stdout, "拿到了别人的名字"


def test_platform_records_instance_source(stack):
    """平台侧把这类调用记成 instance 来源（P1 的区分成立）。"""
    out = docker(
        "exec", "dsh-web-platform-db-1",
        "psql", "-U", "platform", "-d", "platform", "-tAc",
        "select distinct source from seen_users",
    )
    assert "instance" in out.split()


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


def test_no_user_mcp_entry_point(stack):
    """用户侧没有自配 MCP 服务的口子：profile 配置里没有用户可改的
    servers 项，平台的注册来自管理员插件通道（dsh-web-mcp 插件文件
    烤在镜像里、经管理员补丁挂载）。"""
    sa, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(sa, ADMIN)
    # 实例里的 mcp 插件是部署侧文件，用户改不到镜像内容
    out = docker(
        "exec", f"dsh-web-{ADMIN}",
        "cat", "/opt/dsh-web/dsh-web-mcp.mjs",
    )
    assert "mcpManager.register" in out
    # 用户 settings 里没有 mcp servers 配置项（自检）
    out = docker(
        "exec", f"dsh-web-{ADMIN}", "sh", "-c",
        "grep -rl 'servers' /home/dsh/.dsh/settings/ 2>/dev/null; true",
    )
    assert "mcp" not in out.lower()
