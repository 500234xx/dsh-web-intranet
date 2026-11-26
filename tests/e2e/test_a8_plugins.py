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
import tempfile
import threading
import time
from pathlib import Path

import pytest
import requests

from test_a1_stack import ADMIN, ADMIN_PW, ORIGIN, docker, login, stack, wait_spawned

PING_PATH = "api/dsh-web-sample/ping"
E2E_DIR = Path(__file__).resolve().parent
# 面板实际请求的后端路由（P1 起面板改成展示平台身份）
PANEL_API_PATH = "api/dsh-web-sample/whoami-instance"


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
    # 容器内直连 DSH 端口、不带任何凭据：路由自己的鉴权必须拒绝——
    # hub 拦不到这层，是路由丢鉴权时唯一会响的报警
    r = docker(
        "exec", f"dsh-web-{ADMIN}",
        "node", "-e",
        "fetch('http://127.0.0.1:3080/api/dsh-web-sample/ping')"
        ".then(r=>console.log(r.status))",
    )
    assert r.strip() == "401", f"容器内无凭据直连应 401: {r!r}"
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
    assert PANEL_API_PATH in r.text, "client.js 没指向后端路由"
    # 服务端下发的模块必须按 __ModuleLoader__.load 工厂协议打包——
    # 在 fake loader/ctx 下执行真实下发字节，断言入口和面板真正注册
    # （原始 CJS 会被原样下发但浏览器执行即抛错，文本断言查不出来）。
    # 在实例容器内跑（镜像自带 node），不给 e2e 加宿主机前置条件
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(r.text)
        served = f.name
    try:
        docker("cp", str(E2E_DIR / "client_module_cases.mjs"),
               f"dsh-web-{ADMIN}:/tmp/cases.mjs")
        docker("cp", served, f"dsh-web-{ADMIN}:/tmp/served.js")
        docker("exec", f"dsh-web-{ADMIN}", "node",
               "/tmp/cases.mjs", "/tmp/served.js")
    finally:
        Path(served).unlink(missing_ok=True)
        docker("exec", f"dsh-web-{ADMIN}", "rm", "-f",
               "/tmp/cases.mjs", "/tmp/served.js")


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


def test_plugin_content_change_reinstalls(stack):
    """镜像侧插件内容变了要重装：pnpm file: 是安装时拷贝，diff 触发
    重装后新内容下发——防止持久卷里永远留着旧拷贝。"""
    s, _ = login(ADMIN, ADMIN_PW)
    _open_dsh(s, ADMIN)   # 先确保实例起来且插件已装
    marker = "REINSTALL-MARKER-A8"
    try:
        docker(
            "exec", f"dsh-web-{ADMIN}", "sh", "-c",
            f"echo '/* {marker} */' >>"
            " /opt/dsh-plugins/dsh-web-sample/lib/client.js",
        )
        docker("restart", f"dsh-web-{ADMIN}")
        # 重装后 combo 的 rev 变化：重新从入口图取模块地址
        html = _open_dsh(s, ADMIN)
        m = re.search(r'"url":"([^"]*dsh-web-sample/client\.js[^"]*)"', html)
        assert m
        url = m.group(1)
        if not url.startswith("http"):
            url = f"{ORIGIN}/user/{ADMIN}/" + url.lstrip("/")
        r = s.get(url, timeout=15)
        assert marker in r.text, "镜像侧插件内容变化没有触发重装"
    finally:
        # 恢复镜像层一致状态（顺手清掉标记）并等重启完成再交棒后续用例
        docker(
            "exec", f"dsh-web-{ADMIN}", "sh", "-c",
            "sed -i '/REINSTALL-MARKER-A8/d'"
            " /opt/dsh-plugins/dsh-web-sample/lib/client.js",
        )
        docker("restart", f"dsh-web-{ADMIN}")
        _open_dsh(s, ADMIN)


def _keepalive(s, username, stop):
    """长 exec 期间轮询实例页顶住闲置回收——代理流量算 last_activity。"""
    while not stop.is_set():
        try:
            s.get(f"{ORIGIN}/user/{username}/", timeout=10)
        except requests.RequestException:
            pass
        stop.wait(20)


def test_empty_plugin_list_uninstalls(stack):
    """名单显式置空（DSH_PLUGINS=）= 不预装且按记录卸载全部——
    默认值只在未设置时生效，空名单不能回退成样例默认。"""
    s, _ = login(ADMIN, ADMIN_PW)
    _open_dsh(s, ADMIN)
    # 四个插件逐个 dsh plugin remove 超过闲置回收窗（60s），
    # exec 期间要轮询实例页防容器被 culler 收走
    stop = threading.Event()
    ka = threading.Thread(
        target=_keepalive, args=(s, ADMIN, stop), daemon=True)
    ka.start()
    try:
        # 在容器内以空名单直接跑预装脚本（等价于下次启动的效果；
        # exec 环境没有 start.sh 的 DSH_HOME/HOME，显式带上——pnpm
        # store 路径按 HOME 解析，HOME 错了 remove 会失败）
        docker("exec", "-u", "dsh", f"dsh-web-{ADMIN}", "env",
               "DSH_PLUGINS=", "DSH_HOME=/home/dsh/.dsh",
               "HOME=/home/dsh",
               "sh", "/opt/dsh-web/preinstall-plugins.sh")
        pkg = _instance_profile_pkg()
        assert pkg is not None
        assert "dsh-web-sample" not in json.loads(pkg).get("dependencies", {}), \
            "空名单没有卸载样例插件"
        out = docker("exec", f"dsh-web-{ADMIN}",
                     "cat", "/home/dsh/.dsh/.deploy-plugins")
        assert "dsh-web-sample" not in out, "安装记录没清掉"
    finally:
        # 恢复：按默认名单重装并重启实例使 dsh web 重新装载全部预装件，避免影响同栈后续用例
        try:
            docker("exec", "-u", "dsh", f"dsh-web-{ADMIN}", "env",
                   "DSH_PLUGINS=dsh-web-sample dsh-web-nav dsh-web-library dsh-web-market dsh-web-browser-sidebar dsh-web-entry-menu dsh-web-default-model",
                   "DSH_HOME=/home/dsh/.dsh",
                   "HOME=/home/dsh",
                   "sh", "/opt/dsh-web/preinstall-plugins.sh")
            docker("restart", f"dsh-web-{ADMIN}")
            _open_dsh(s, ADMIN)
        finally:
            stop.set()
            ka.join(timeout=5)
