"""A8 预装插件：镜像自带示例插件，实例启动即装好。

逐项验收：
- 实例 profile 里登记了插件依赖（dsh plugin add 落到 profiles/web）
- 宿主侧路由需登录：未登录 401，登录会话拿到 {ok:true}
- 浏览器侧入口图：__DSH_BOOT__ 入口含 dsh-web-sample，面板点开
  时请求的就是上面那条路由（client.js 与 host.js 同包下发）
- 实例重建后插件仍在（profile 在持久卷上，启动脚本幂等不重复装）
"""

import json
import re
import time

import pytest
import requests

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, docker, login, stack, wait_spawned

PING_PATH = "api/dsh-web-sample/ping"


def _open_dsh(s, username):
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
                return r.text
        time.sleep(3)
    raise AssertionError(f"DSH 页面没有就绪: {last}")


def _instance_profile_pkg():
    """实例 profile 的 package.json；容器/profile 还没就位时返回 None。"""
    try:
        return docker(
            "exec", f"dsh-web-{ADMIN}",
            "cat", "/home/dsh/.dsh/profiles/web/package.json",
        )
    except Exception:
        return None


def test_plugin_installed_in_profile(stack):
    """profile package.json 依赖含 dsh-web-sample，指向镜像目录。"""
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    deadline = time.time() + 120
    last = None
    while time.time() < deadline:
        pkg = _instance_profile_pkg()
        if pkg:
            deps = json.loads(pkg).get("dependencies", {})
            if "dsh-web-sample" in deps:
                assert deps["dsh-web-sample"].startswith("file:")
                return
            last = pkg
        time.sleep(3)
    raise AssertionError(f"profile 里没有插件依赖: {last}")


def test_authed_backend_route(stack):
    """未登录 401；登录会话 GET ping 返回插件 JSON。"""
    s, _ = login(ADMIN, ADMIN_PW)
    _open_dsh(s, ADMIN)
    # 未登录：hub 把请求导向登录页（302），够不到实例路由
    r = requests.get(f"{ORIGIN}/user/{ADMIN}/{PING_PATH}",
                     timeout=10, allow_redirects=False)
    assert r.status_code in (302, 401, 403), f"未登录应被拒: {r.status_code}"
    r = s.get(f"{ORIGIN}/user/{ADMIN}/{PING_PATH}", timeout=10)
    assert r.status_code == 200, f"登录请求被拒: {r.status_code} {r.text[:200]}"
    body = r.json()
    assert body["ok"] is True and body["plugin"] == "dsh-web-sample"


def test_client_entry_in_boot_graph(stack):
    """入口图含插件 client 模块，且 client.js 可经 web 通道取回。"""
    s, _ = login(ADMIN, ADMIN_PW)
    html = _open_dsh(s, ADMIN)
    assert "dsh-web-sample" in html, "入口图没有 dsh-web-sample"
    # 入口图里的资源地址形如 plugins/??dsh-web-sample/client.js&rev=…，
    # 相对页面基路径 /user/<name>/ 解析
    m = re.search(r'"url":"([^"]*dsh-web-sample/client\.js[^"]*)"', html)
    assert m, "入口图里没有 client.js 资源地址"
    url = m.group(1)
    if url.startswith("http"):
        pass
    elif url.startswith("/"):
        url = ORIGIN + url
    else:
        url = f"{ORIGIN}/user/{ADMIN}/" + url
    r = s.get(url, timeout=15)
    assert r.status_code == 200, f"client.js 取不回: {r.status_code}"
    assert "sidebar.panellist" in r.text, "client.js 没注册侧栏入口"
    assert PING_PATH in r.text, "client.js 没指向后端路由"


def test_plugin_survives_instance_recreate(stack):
    """删容器重建：profile 持久，插件仍在且路由仍可用。"""
    s, _ = login(ADMIN, ADMIN_PW)
    _open_dsh(s, ADMIN)
    docker("rm", "-f", f"dsh-web-{ADMIN}")
    _open_dsh(s, ADMIN)
    deadline = time.time() + 120
    while time.time() < deadline:
        pkg = _instance_profile_pkg()
        if pkg and "dsh-web-sample" in json.loads(pkg).get("dependencies", {}):
            break
        time.sleep(3)
    else:
        raise AssertionError("重建后插件依赖丢失")
    r = s.get(f"{ORIGIN}/user/{ADMIN}/{PING_PATH}", timeout=10)
    assert r.status_code == 200, f"重建后路由不可用: {r.status_code}"
