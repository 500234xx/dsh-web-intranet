"""F6 受控无头浏览器（Controlled Headless Playwright）：按需拉起、零远程交互桌面、无任务闲置自动回收。

验收点（对应 Platform 2.0 / ADR 0003）：
- 实例刚拉起时无头 Chromium 不常驻，且 Xvfb / x11vnc / websockify 远程交互桌面组件已彻底退役；
- 历史 /browser/view.html 交互画面入口返回 410 Gone（未授权返回 403）；
- 首个受控 CDP / Playwright MCP 请求把无头 Chromium（--headless=new --remote-debugging-port=9223）拉起；
- 测试栈 DSH_BROWSER_IDLE_MS=15s：无任务闲置后无头 Chromium 自动回收，playwright-mcp 常驻保留，再次请求可复活。
"""

import subprocess
import time

import requests

from test_a1_stack import (
    ADMIN,
    ADMIN_PW,
    ORIGIN,
    login,
    open_dsh,
    stack,
    wait_spawned,
)

CONTAINER = f"dsh-web-{ADMIN}"
CHROME = "remote-debugging-port=922[3]"


def _pgrep(pattern):
    out = subprocess.run(
        [
            "docker",
            "exec",
            CONTAINER,
            "sh",
            "-c",
            f"ps -eo stat,args | awk '$1 !~ /^Z/ && /{pattern}/ {{f=1}} END{{exit !f}}'",
        ],
        capture_output=True,
        text=True,
    )
    return out.returncode == 0


def _probe_cdp():
    return subprocess.run(
        [
            "docker",
            "exec",
            CONTAINER,
            "curl",
            "-fsS",
            "--max-time",
            "30",
            "http://127.0.0.1:9222/json/version",
        ],
        capture_output=True,
        text=True,
    )


def test_headless_browser_is_lazy_and_retired_vnc(stack):
    """无头 Chromium 不随实例常驻；远程交互画面路由已退役（410）。"""
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)
    assert _pgrep("browser-gate.mj[s]"), "browser gate 没起"
    assert not _pgrep(CHROME), "无头 Chromium 不该随实例常驻"

    # 未登录请求 /browser/view.html 仍 403，已登录会话返回 410 Gone
    bare = requests.Session()
    bare.trust_env = False
    assert bare.get(f"{ORIGIN}/user/{ADMIN}/browser/view.html", allow_redirects=False, timeout=10).status_code in (302, 403)
    assert s.get(f"{ORIGIN}/user/{ADMIN}/browser/view.html", timeout=10).status_code == 410


def test_first_use_boots_headless_and_idle_stops(stack):
    """首个受控请求拉起无头 Chromium；闲置后自动回收、再次调用可重新拉起。"""
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)

    r = _probe_cdp()
    assert r.returncode == 0 and "webSocketDebuggerUrl" in r.stdout, r.stderr
    assert _pgrep(CHROME), "无头 Chromium 没拉起"

    deadline = time.time() + 90
    while time.time() < deadline:
        s.get(f"{ORIGIN}/user/{ADMIN}/", timeout=30)
        if not _pgrep(CHROME):
            break
        time.sleep(6)
    else:
        raise AssertionError("闲置后无头 Chromium 没被回收")

    r2 = _probe_cdp()
    assert r2.returncode == 0 and _pgrep(CHROME), "回收后再访问没重新拉起"
