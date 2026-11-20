"""F6 人和智能体共用的浏览器：画面栈按需拉起、无连接闲置自动停。

验收点（对应 issue F6）：
- 实例刚拉起时没有 Chrome/Xvfb/websockify——gate 只占门面端口，
  dsh 启动探测 MCP 只起 playwright-mcp
- 首个浏览器请求（/browser/go -> gate:9222）把全套拉起，CDP 可取
- 测试栈 DSH_BROWSER_IDLE_MS=15s：连接全断后画面栈被停，
  playwright-mcp 常驻单元不受影响；再访问能重新拉起
"""

import subprocess
import time

import pytest

from test_a1_stack import (ADMIN, ADMIN_PW, ORIGIN, login, open_dsh,
                           stack, wait_spawned)

CONTAINER = f"dsh-web-{ADMIN}"
# pgrep -f 的模式也会出现在外层 `sh -c` 自己的命令行里，末位加 [x] 让
# 模式能匹配目标进程、又匹配不到自己的字面量
CHROME = "remote-debugging-port=922[3]"


def _pgrep(pattern):
    # pgrep 会匹配僵尸进程（停掉的画面栈留 <defunct>），改用 ps+awk
    # 只看活的；pattern 用 [x] 技巧防 sh -c 自身命令行误配
    out = subprocess.run(
        ["docker", "exec", CONTAINER, "sh", "-c",
         f"ps -eo stat,args | awk '$1 !~ /^Z/ && /{pattern}/ {{f=1}} "
         "END{exit !f}'"],
        capture_output=True, text=True)
    return out.returncode == 0


def _go(s):
    return s.post(f"{ORIGIN}/user/{ADMIN}/browser/go",
                  data="https://example.com/",
                  headers={"content-type": "text/plain"}, timeout=90)


def test_browser_stack_is_lazy(stack):
    """画面栈不随实例常驻：gate 在跑，Chrome/Xvfb/websockify 都不在。"""
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)
    assert _pgrep("browser-gate.mj[s]"), "browser gate 没起"
    for pat in (CHROME, "Xvfb :9[9]", "websockif[y]"):
        assert not _pgrep(pat), f"{pat} 不该常驻"


def test_first_use_boots_and_idle_stops(stack):
    """首个请求拉起全套；闲置后画面栈回收、MCP 保留、再访问能复活。"""
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)

    r = _go(s)
    assert r.status_code == 200 and r.text == "ok", (r.status_code, r.text)
    for pat in (CHROME, "Xvfb :9[9]", "websockif[y]"):
        assert _pgrep(pat), f"{pat} 没拉起"

    # 无连接闲置（测试栈 15s）后画面栈应被停。轮询期间打工作区首页
    # 防实例本身被 60s 闲置回收；/browser/* 一概不碰，gate 才算无连接。
    deadline = time.time() + 90
    while time.time() < deadline:
        s.get(f"{ORIGIN}/user/{ADMIN}/", timeout=30)
        if not _pgrep(CHROME):
            break
        time.sleep(8)
    else:
        raise AssertionError("闲置后 Chrome 没被回收")
    assert not _pgrep("Xvfb :9[9]") and not _pgrep("websockif[y]")
    assert _pgrep("--port 893[2]"), "playwright-mcp 不该被一起停"

    r = _go(s)
    assert r.status_code == 200 and r.text == "ok", (r.status_code, r.text)
    assert _pgrep(CHROME), "回收后再访问没重新拉起"
