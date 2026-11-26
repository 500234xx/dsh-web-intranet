"""A1 端到端测试：真实 Docker + 真实 DSH 镜像 + JupyterHub。

跑法（仓库根目录）：
    pip install pytest requests websocket-client playwright
    # 浏览器级断言用本机 Chrome（channel="chrome"），无需 playwright install
    cp deploy/.env.example deploy/.env   # 改管理员密码等
    pytest tests/e2e -x

测试行为全部是外部可见的：HTTP 响应、容器是否运行、数据是否还在。
"""
import json
import os
import re
import subprocess
import time
import urllib.parse
import uuid
from pathlib import Path

import pytest
import requests
import websocket

# 回环测试流量不走本机代理：开发机若设了 HTTP_PROXY，requests 会把
# 127.0.0.1 也送进代理，整条 e2e 在第一道门就假阳性 502
os.environ.setdefault("NO_PROXY", "127.0.0.1,localhost")
os.environ.setdefault("no_proxy", os.environ["NO_PROXY"])

REPO = Path(__file__).resolve().parents[2]
DEPLOY = REPO / "deploy"
ORIGIN = "http://127.0.0.1:8000"
ADMIN = "admin"
ADMIN_PW = "e2e-admin-pw-1"

USER_B = f"user{uuid.uuid4().hex[:6]}"
USER_B_PW = "e2e-user-pw-2"


def compose(*args, check=True, **kwargs):
    # 测试编排：叠加 mock-llm 假模型服务并把网关上游指向它
    return subprocess.run(
        ["docker", "compose", "-f", "docker-compose.yml",
         "-f", "../tests/e2e/docker-compose.test.yml", *args],
        cwd=DEPLOY, check=check, capture_output=True, text=True, **kwargs,
    )


def docker(*args):
    return subprocess.run(
        ["docker", *args], check=True, capture_output=True, text=True,
    ).stdout.strip()


def wait_http(url, timeout=120, expect=200):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            r = requests.get(url, timeout=5, allow_redirects=False)
            if r.status_code == expect:
                return r
            last = f"HTTP {r.status_code}"
        except Exception as e:
            last = str(e)
        time.sleep(1)
    raise AssertionError(f"{url} 没就绪: {last}")


def login(username, password, expect_ok=True):
    """走真实登录表单（含 _xsrf），返回带会话 cookie 的 Session。

    GET 自动重试 502/503/504：hub 的 /services/* 代理在高并发容器
    churn 下偶发 ECONNRESET/socket hang up（平台本身全程健康，
    历史全套里 s2/s9/s19 的单发 GET 撞上过）。GET 重试无副作用；
    POST 不重试，写路径保持单发。"""
    s = requests.Session()
    retry = requests.adapters.Retry(
        total=3, backoff_factor=1,
        status_forcelist=(502, 503, 504),
        allowed_methods=frozenset(["GET"]),
    )
    adapter = requests.adapters.HTTPAdapter(max_retries=retry)
    s.mount("http://", adapter)
    s.mount("https://", adapter)
    r = s.get(f"{ORIGIN}/hub/login", timeout=30)
    m = re.search(r'name="_xsrf"[^>]*value="([^"]+)"', r.text) or \
        re.search(r'value="([^"]+)"[^>]*name="_xsrf"', r.text)
    assert m, "登录页没有 _xsrf"
    try:
        r = s.post(f"{ORIGIN}/hub/login",
                   data={"_xsrf": m.group(1), "username": username, "password": password},
                   timeout=30, allow_redirects=True)
    except requests.RequestException:
        # 若用户实例正在重启，登录成功 302 到 /user/<name>/ 可能暂回 502；
        # 此时 hub 登录 cookie 已入袋，改取 /hub/home 刷新会话与 _xsrf
        r = s.get(f"{ORIGIN}/hub/home", timeout=30)
    if expect_ok:
        assert "Invalid username or password" not in r.text and \
               "login_error" not in r.url, f"登录失败: {r.url}"
        # 登录前的匿名 _xsrf 对登录后的会话无效；浏览器进页面时自然刷新，
        # requests 要补一次 GET，否则紧跟着的 POST 会撞 xsrf 校验
        s.get(f"{ORIGIN}/hub/home", timeout=30)
    return s, r


def wait_spawned(s, username, timeout=None):
    """容器被拉起且 standaloneproxy 就绪（DSH 页面可取）。

    只看容器 Up 不够：hub 侧 spawn 到「Server ready」还有一段
    （重 SPA + 高并发下实测 ~3 分钟），期间 /user/* 落回 hub 页面
    处理器——POST 撞 XSRF 403、GET 撞 302→424，s1 代理用例
    两轮都栽在这。就绪口径 = 跟随 OAuth 往返后落回 /user/<name>/。"""
    # 预算跟 hub 的 DSH_SPAWN_HTTP_TIMEOUT 同源（加轮询余量）：
    # hub 等不到会连容器一起回收，测试再等也等不到
    if timeout is None:
        timeout = int(os.environ.get("DSH_SPAWN_HTTP_TIMEOUT", "180")) + 60
    # 浏览器里这一步由 spawn-pending 页的 JS 发起，requests 要显式触发
    xsrf = next((c.value for c in s.cookies if c.name == "_xsrf" and c.path == "/hub/"), "")
    r = s.post(f"{ORIGIN}/hub/api/users/{username}/servers/",
               headers={"X-Xsrftoken": xsrf}, timeout=60)
    deadline = time.time() + timeout
    while time.time() < deadline:
        out = docker("ps", "--filter", f"name=dsh-web-{username}",
                     "--format", "{{.Names}} {{.Status}}")
        if f"dsh-web-{username} " in out and "Up" in out:
            try:
                # 跟随 OAuth 往返：就绪的 /user/<name>/ 会先跳
                # 单用户服务器握手再落回 200；spawn 期间落点是
                # spawn-pending 页（也是 200，靠 URL 区分）
                r = s.get(f"{ORIGIN}/user/{username}/", timeout=30)
                if r.status_code == 200 and f"/user/{username}/" in r.url:
                    return True
            except requests.RequestException:
                pass  # 代理/网络瞬断：继续等
        time.sleep(2)
    # 超时先把现场全 dump 进断言：spawn 响应、容器全列表（含已退出）、
    # 实例与 hub 日志尾部——不然红 CI 只有「没起来」三个字，无从下手
    scene = [f"spawn POST -> {r.status_code} {r.text[:400]}"]
    scene.append("docker ps -a:\n" + docker(
        "ps", "-a", "--filter", f"name=dsh-web-{username}",
        "--format", "{{.Names}} {{.Status}}"))
    clog = subprocess.run(["docker", "logs", "--tail", "50", f"dsh-web-{username}"],
                           capture_output=True, text=True)
    if clog.returncode == 0:
        scene.append("instance logs:\n" + clog.stdout + clog.stderr)
    hub = compose("logs", "--tail", "100", "hub", check=False)
    scene.append("hub logs:\n" + hub.stdout[-6000:] + hub.stderr[-2000:])
    raise AssertionError(f"{username} 的容器没起来\n" + "\n".join(scene))


def open_dsh(s, username, timeout=None):
    """访问 /user/<name>/，跟随 spawn-pending/oauth 跳转，直到拿到 DSH 页面。"""
    if timeout is None:
        timeout = int(os.environ.get("DSH_SPAWN_HTTP_TIMEOUT", "180")) + 120
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        r = s.get(f"{ORIGIN}/user/{username}/", timeout=30)
        last = f"{r.status_code} {r.url}"
        if r.status_code == 200 and r.url.startswith(f"{ORIGIN}/user/{username}/") \
           and ("token=" not in r.url) and "spawn" not in r.url:
            return r
        if r.status_code in (502, 503) or "starting up" in r.text.lower():
            time.sleep(2)
            continue
        time.sleep(2)
    # 与 wait_spawned 同款：超时带出 hub 日志尾，500 类页面错误
    # 的 traceback 才能从 CI 里看得见
    hub = compose("logs", "--tail", "100", "hub", check=False)
    raise AssertionError(
        f"DSH 页面没就绪: {last}\nhub logs:\n"
        + hub.stdout[-6000:] + hub.stderr[-2000:])


def dsh_api(s, username):
    """POST DSH 的 /api/settings/describe —— 证明令牌换 cookie、注入转发都通了。"""
    body = json.dumps({
        "type": "client-request", "rpcId": "e2e",
        "method": "settings/describe", "payload": {"args": {}},
    })
    return s.post(f"{ORIGIN}/user/{username}/api/settings/describe",
                  data=body,
                  headers={"content-type": "application/json"}, timeout=15)


def create_native_user(username, password):
    """直接向 hub 库写 NativeAuthenticator 的用户行（等价管理员建号）。"""
    script = (
        "import sqlite3, bcrypt; "
        "c = sqlite3.connect('/srv/jupyterhub/jupyterhub.sqlite'); "
        f"h = bcrypt.hashpw('{password}'.encode(), bcrypt.gensalt()); "
        f"c.execute(\"insert into users_info (username,password,is_authorized) "
        f"values ('{username}', ?, 1)\", (h,)); c.commit(); c.close()"
    )
    compose("exec", "-T", "hub", "python", "-c", script)


@pytest.fixture(scope="session", autouse=True)
def stack():
    env = DEPLOY / ".env"
    # 测试编排要往 .env 写测试配置；先存住开发用的，收尾还原，
    # 不然跑完 e2e 开发栈会被测试配置顶掉
    saved_env = env.read_bytes() if env.exists() else None
    # setup 段任何一步失败都要还原 .env——之前 yield 前崩溃把开发 .env
    # 留在了测试配置上，污染了整栈
    vols_before: set[str] = set()
    try:
        env.write_text(
            "DSH_PUBLIC_ORIGIN=http://127.0.0.1:8000\n"
            "DSH_PUBLIC_PORT=8000\n"
            f"DSH_ADMIN_USER={ADMIN}\nDSH_ADMIN_PASSWORD={ADMIN_PW}\n"
            "DSH_INSTANCE_IMAGE=dsh-web-instance:0.2.2-rc.2\n"
            # 故意用非默认值：测试断言绑这些值，证明上限真从部署配置传入
            "DSH_INSTANCE_CPU_LIMIT=1.5\nDSH_INSTANCE_MEM_LIMIT=3g\n"
            # CI 冷机上实例应用就绪远慢于真机（A9 实测 20 并发 180s 够用），
            # 给测试栈放大等待预算；hub 与测试两侧同源
            "DSH_SPAWN_HTTP_TIMEOUT=600\n"
            # 运行配置随部署定死（配置中心机制退役）：公开配置断言绑定它
            "DSH_PRODUCT_NAME=测试品牌\n"
            "DSH_LLM_GATEWAY_URL=http://model-gateway:4000/v1\n"
            "DSH_PLATFORM_API_TOKEN=e2e-platform-token\n"

            "DSH_PLATFORM_SECRET=e2e-platform-secret\n"
            "DSH_PLATFORM_DB_PASSWORD=e2e-platform-db\n"
            "LITELLM_MASTER_KEY=sk-e2e-master\n"
            # 含 @ : / % 的密码：转义若坏，网关连不上 DB、整条栈起不来——顺带覆盖
            "LITELLM_DB_PASSWORD=e2e-p@ss:w/rd%\n"
            "LLM_UPSTREAM_BASE_URL=http://mock-llm:8080/v1\n"
            "LLM_UPSTREAM_API_KEY=fake-upstream-key-for-tests\n"
            'LLM_MODELS=[{"id":"intranet-chat","name":"内网对话模型",'
            '"upstream":"fake-chat","contextWindow":200000}]\n'
            'DSH_MODEL_TIERS=[{"id":"dsh-default","name":"信通千问",'
            '"default":"intranet-chat","contextWindow":200000}]\n'
            "DSH_DEFAULT_MODEL=dsh-default\n"
        )
        # --profile dev-mock：mock-llm 挂在 dev-mock profile 上（up 指名
        # 启动会自动激活，但 build 不带名不构建 profile 服务——曾因此
        # mock_llm.py 的修改静默不进测试栈，工具调用断言假失败）
        compose("--profile", "dev-mock", "build")
        # verdaccio/mock-isc 必须在册：实例放行名单解析它们，缺了
        # 实例启动就死在 getent（本地开发栈曾长期续命掩盖此断点）
        compose("up", "-d", "hub", "model-gateway", "litellm-db", "mock-llm",
                "platform", "platform-db", "verdaccio",
                "mock-isc")
        wait_http(f"{ORIGIN}/hub/login", timeout=180)
        # 平台也要就绪：迁移+uvicorn 起慢，未就绪时代理回 502/503 而非 401
        wait_http(f"{ORIGIN}/services/platform/healthz", timeout=180)
        # 测试会拉起大量临时用户实例，每个实例一个卷；记下基线，收尾只删
        # 本轮新增的，避免 e2e 跑完留一堆孤儿卷（基础设施卷 dsh-web_* 不在
        # 这个前缀下，不会误删）
        vols_before = set(docker(
            "volume", "ls", "-q", "--filter", "name=dsh-web-").split())
        yield
    finally:
        if saved_env is None:
            env.unlink(missing_ok=True)
        else:
            env.write_bytes(saved_env)
        if vols_before:
            new_vols = set(docker(
                "volume", "ls", "-q", "--filter", "name=dsh-web-").split()) - vols_before
            if new_vols:
                # 还挂在使用中的卷（实例在跑）删不动是正常收尾态，跳过即可；
                # 之前 check=True 会把整场会话标成 error——测试全过也炸红
                subprocess.run(
                    ["docker", "volume", "rm", "-f", *sorted(new_vols)],
                    capture_output=True, text=True)
    # 留下现场供人工查；人工清理用 docker compose down -v && docker volume rm ...


def test_unauthenticated_sees_login_only():
    r = requests.get(ORIGIN, timeout=10)
    assert urllib.parse.urlparse(r.url).path == "/hub/login"
    r = requests.get(f"{ORIGIN}/user/{ADMIN}/", timeout=10, allow_redirects=True)
    assert "/hub/login" in r.url or "oauth2/authorize" in r.url


def test_bad_login_shows_error():
    _, r = login(ADMIN, "wrong-password", expect_ok=False)
    assert "Invalid username or password" in r.text or "password" in r.text.lower()


def test_login_lands_on_own_dsh():
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    r = open_dsh(s, ADMIN)
    # 令牌不出现在地址栏
    assert "token=" not in r.url
    assert r.url.startswith(f"{ORIGIN}/user/{ADMIN}/")
    resp = dsh_api(s, ADMIN)
    assert resp.status_code == 200
    assert json.loads(resp.text)["type"] == "server-response"


def test_websocket_remote_mux(s=None):
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)
    cookies = "; ".join(f"{c.name}={c.value}" for c in s.cookies)
    ws = websocket.create_connection(
        f"ws://127.0.0.1:8000/user/{ADMIN}/api/remote.mux",
        header={"Cookie": cookies}, timeout=15,
    )
    ws.close()


def test_second_browser_same_instance():
    s1, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s1, ADMIN)
    open_dsh(s1, ADMIN)
    cid1 = docker("ps", "-q", "--filter", f"name=dsh-web-{ADMIN}")
    s2, _ = login(ADMIN, ADMIN_PW)
    open_dsh(s2, ADMIN)
    cid2 = docker("ps", "-q", "--filter", f"name=dsh-web-{ADMIN}")
    assert cid1 == cid2


def test_fresh_user_isolated_and_denied_cross_user():
    create_native_user(USER_B, USER_B_PW)
    sb, _ = login(USER_B, USER_B_PW)
    wait_spawned(sb, USER_B)          # 空数据卷首次启动
    open_dsh(sb, USER_B)
    assert dsh_api(sb, USER_B).status_code == 200
    # B 改地址去 admin：被拒
    r = sb.get(f"{ORIGIN}/user/{ADMIN}/", timeout=15)
    assert r.status_code in (403, 404)
    resp = sb.post(f"{ORIGIN}/user/{ADMIN}/api/settings/describe",
                   data="{}", timeout=15)
    assert resp.status_code in (403, 404)


def test_data_survives_container_recreate():
    s, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s, ADMIN)
    open_dsh(s, ADMIN)
    docker("exec", f"dsh-web-{ADMIN}", "touch", "/home/dsh/e2e-marker")
    docker("rm", "-f", f"dsh-web-{ADMIN}")
    # 等 hub 探测到容器消失并拆掉 CHP 路由，否则登录跳转会挂死
    for _ in range(60):
        try:
            r = requests.get(f"{ORIGIN}/user/{ADMIN}/", timeout=5,
                             allow_redirects=False)
            if r.status_code in (301, 302, 303, 502):
                break
        except requests.exceptions.RequestException:
            pass
        time.sleep(1)
    # 重新登录拉起
    s2, _ = login(ADMIN, ADMIN_PW)
    wait_spawned(s2, ADMIN)
    open_dsh(s2, ADMIN)
    assert docker("exec", f"dsh-web-{ADMIN}", "cat", "/home/dsh/e2e-marker") == ""


def test_logout_and_login_records_on_host():
    s, _ = login(ADMIN, ADMIN_PW)
    s.get(f"{ORIGIN}/hub/logout", timeout=10)
    r2 = s.get(f"{ORIGIN}/", timeout=10)
    assert "/hub/login" in r2.url
    hub = docker("ps", "--format", "{{.Names}}",
                 "--filter", "name=dsh-web-hub")
    assert hub, "hub 容器不在"
    out = docker("exec", hub.split()[0], "test", "-f",
                 "/srv/jupyterhub/logs/hub.log")  # 退出码非 0 会抛
    # 文件存在且有登录/拉起记录
    content = subprocess.run(
        ["docker", "exec", hub.split()[0], "cat", "/srv/jupyterhub/logs/hub.log"],
        capture_output=True, text=True).stdout
    assert re.search(r"(?:login|spawn|Spawn)", content), "hub.log 里没有登录/拉起记录"
