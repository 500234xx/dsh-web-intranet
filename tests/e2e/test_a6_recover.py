"""A6 实例停了，页面自己恢复：开着页面时实例被回收/删除，
注入的看门狗检测 hub 接管后导航过去，not_running 页 implicit spawn
自动拉起，spawn-pending 就绪后回到 DSH，全程不用用户手动刷新。

测试复刻页面看门狗的判定逻辑（fetch /hub/user/<u>/ 看最终落点），
再按浏览器会做的事导航（GET not_running → 按 implicit_spawn 的
spawn_url 拉起 → 等 /user/<u>/ 回 200）。
"""

import os
import re
import subprocess
import time
from pathlib import Path

import pytest
import requests

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, docker, login, stack, wait_spawned
from test_a2_llm import _dsh_headless

E2E_DIR = Path(__file__).resolve().parent


def _open_dsh(s, username):
    """浏览器打开 DSH 并等到页面可取（含看门狗注入）。"""
    wait_spawned(s, username)
    deadline = time.time() + 240
    last = None
    while time.time() < deadline:
        try:
            r = s.get(f"{ORIGIN}/user/{username}/", timeout=15)
            last = f"{r.status_code} {r.url}"
        except requests.RequestException as e:
            last = repr(e)
        else:
            if r.status_code == 200 and "__DSH_BOOT__" in r.text:
                assert "dsh-recover-overlay" in r.text, "index 没注入恢复看门狗"
                return
        time.sleep(3)
    raise AssertionError(f"DSH 页面没有就绪: {last}")


def _watchdog_tick(s, username):
    """复刻注入看门狗的一次轮询：GET /hub/user/<u>/ 看最终落点。
    'hub' = 响应落在 hub 页面（not_running/spawn-pending/login，可导航）
    'user' = 请求仍被送到实例（活着，或陈旧路由还没被 hub 收回）
    'down' = 超时/连接失败（陈旧路由到已死容器）"""
    try:
        r = s.get(f"{ORIGIN}/hub/user/{username}/", timeout=8)
    except requests.RequestException:
        return "down"
    if requests.utils.urlparse(r.url).path.startswith("/hub/"):
        return "hub"
    return "user"


def _recover_via_hub(s, username):
    """看门狗等到 hub 接管 → 浏览器导航 → implicit spawn → spawn-pending → DSH。"""
    deadline = time.time() + 120
    while _watchdog_tick(s, username) != "hub":
        assert time.time() < deadline, "hub 始终没有接管实例地址"
        time.sleep(4)
    # 浏览器导航到落点：not_running 页（424）内含 implicit_spawn 自动 Launch
    r = s.get(f"{ORIGIN}/hub/user/{username}/", timeout=15)
    m = re.search(r'window.location = "([^"]+)"', r.text)
    assert m, f"没有 implicit spawn 的 not_running 页: {r.status_code} {r.url}"
    # implicit_spawn_seconds 到期后页面自动请求 spawn_url
    r = s.get(ORIGIN + m.group(1), timeout=15)
    assert r.status_code == 200 and "spawn-pending" in r.url, \
        f"点 Launch 后没进 spawn-pending: {r.status_code} {r.url}"
    # spawn-pending 的 ready 事件触发页面 reload，回到 /user/<u>/
    _open_dsh(s, username)


def _session_files(username):
    return docker(
        "exec", f"dsh-web-{username}", "sh", "-c",
        "find /home/dsh/.dsh/sessions -name 'session.v4.jsonl.zstd' | sort",
    )


def test_watchdog_js_behaviors():
    """注入的看门狗 JS 在 fake DOM/fetch 下执行：活着不打扰、
    落 hub 显示提示并导航、超时继续等、无 AbortController 有兜底、非用户页不轮询。"""
    r = subprocess.run(
        ["docker", "run", "--rm", "--entrypoint", "node",
         "-v", f"{E2E_DIR}:/t:ro",
         os.environ.get("DSH_INSTANCE_IMAGE", "dsh-web-instance:0.2.2-rc.2"),
         "/t/watchdog_cases.mjs"],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, f"看门狗脚本场景测试失败:\n{r.stdout}{r.stderr}"


def test_index_injects_watchdog(stack):
    """DSH index 注入恢复看门狗；hub 的 not_running 页带 implicit spawn。"""
    s, _ = login(ADMIN, ADMIN_PW)
    _open_dsh(s, ADMIN)


def test_page_recovers_after_container_removed(stack):
    """容器被意外删除：页面无需手动刷新即可回到 DSH，会话文件保留。"""
    s, _ = login(ADMIN, ADMIN_PW)
    _open_dsh(s, ADMIN)
    r = _dsh_headless(ADMIN, "用一句话打个招呼")
    assert r.returncode == 0, f"headless 建会话失败:\n{r.stdout[-1500:]}"
    before = _session_files(ADMIN)
    assert before, "headless 没有留下会话文件"
    docker("rm", "-f", f"dsh-web-{ADMIN}")
    _recover_via_hub(s, ADMIN)
    after = _session_files(ADMIN)
    assert after == before and before, \
        f"恢复后会话文件不一致: {before!r} -> {after!r}"


def test_page_recovers_after_culled(stack):
    """实例被空闲回收（hub 删 server）：同上，页面自动恢复。"""
    s, _ = login(ADMIN, ADMIN_PW)
    _open_dsh(s, ADMIN)
    xsrf = next(
        (c.value for c in s.cookies if c.name == "_xsrf" and c.path == "/hub/"), "")
    r = s.delete(f"{ORIGIN}/hub/api/users/{ADMIN}/server",
                 headers={"X-Xsrftoken": xsrf}, timeout=15)
    assert r.status_code in (200, 202, 204), f"删 server 失败: {r.status_code}"
    _recover_via_hub(s, ADMIN)


def test_expired_login_returns_to_login_then_dsh(stack):
    """登录已过期：看门狗落到登录页，重新登录后按 next 回到 DSH。"""
    s, _ = login(ADMIN, ADMIN_PW)
    _open_dsh(s, ADMIN)
    docker("rm", "-f", f"dsh-web-{ADMIN}")
    deadline = time.time() + 120
    while _watchdog_tick(s, ADMIN) != "hub":
        assert time.time() < deadline, "hub 始终没有接管实例地址"
        time.sleep(4)
    # 换一个没有登录态的会话，等价于浏览器端登录已过期
    s2 = requests.Session()
    r = s2.get(f"{ORIGIN}/hub/user/{ADMIN}/", timeout=15)
    assert "/hub/login" in r.url, f"过期会话没被带去登录页: {r.url}"
    # 重新登录（next 指回 /hub/user/<u>/）
    m = re.search(r'name="_xsrf"[^>]*value="([^"]+)"', r.text) or \
        re.search(r'value="([^"]+)"[^>]*name="_xsrf"', r.text)
    r = s2.post(f"{ORIGIN}/hub/login",
                data={"_xsrf": m.group(1), "username": ADMIN,
                      "password": ADMIN_PW},
                timeout=15, allow_redirects=True)
    # 登录后落在 not_running（含 implicit spawn）或 spawn-pending
    deadline = time.time() + 240
    while True:
        m = re.search(r'window.location = "([^"]+)"', r.text)
        if m:
            r = s2.get(ORIGIN + m.group(1), timeout=15)
        if r.status_code == 200 and "__DSH_BOOT__" in r.text:
            break
        assert time.time() < deadline, f"登录后没回到 DSH: {r.status_code} {r.url}"
        time.sleep(5)
        r = s2.get(f"{ORIGIN}/user/{ADMIN}/", timeout=15)
    assert "dsh-recover-overlay" in r.text
