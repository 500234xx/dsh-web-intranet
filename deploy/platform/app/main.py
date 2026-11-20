"""平台后端：知识库、督办等共用服务的宿主。

身份只认 JupyterHub 证明过的两种来源：
- browser：浏览器完成 hub OAuth 后拿到的平台会话 cookie；
- instance：实例容器里拿 JUPYTERHUB_API_TOKEN 直接调用，平台用
  该令牌回查 hub /api/user 得到令牌属主——伪造不了别人的名字。
"""

import base64
import calendar as _cal
import datetime
import json
import math
import os
import re
import secrets
import urllib.parse
import threading
import time

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import (
    JSONResponse, RedirectResponse, Response)
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import create_engine, text

from app.foundation_http import register_foundation
from app.market_index import build_market_index



HUB_API = os.environ["JUPYTERHUB_API_URL"].rstrip("/")
# /api-ext 挂在 hub 根路径下（认证器注册的页面级路由），不在 /hub/api 下
HUB_BASE = HUB_API.removesuffix("/api")
PUBLIC_ORIGIN = os.environ["DSH_PUBLIC_ORIGIN"].rstrip("/")
SERVICE_TOKEN = os.environ["DSH_PLATFORM_API_TOKEN"]
DATABASE_URL = os.environ["DATABASE_URL"]

SERVICE_PATH = "/services/platform"
CLIENT_ID = "service-platform"
SESSION_COOKIE = "dsh-platform-session"
OAUTH_STATE_COOKIE = "dsh-platform-oauth"

signer = URLSafeTimedSerializer(
    os.environ["DSH_PLATFORM_SECRET"], salt="dsh-platform"
)
# lock_timeout 防"某事务 idle 占着行锁"拖死整个服务；
# idle_in_transaction_session_timeout 清掉客户端断开留下的事务
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    connect_args={
        "options": "-c lock_timeout=10s"
                   " -c idle_in_transaction_session_timeout=30s"
    },
)

app = FastAPI(title="dsh-web platform")


def _seen_user(username: str, source: str) -> None:
    """记下访问过的用户（兼作库读写通路的最小用例）。"""
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO seen_users (username, source) VALUES (:u, :s)"
                " ON CONFLICT (username) DO UPDATE SET"
                " source = :s, last_seen = now()"
            ),
            {"u": username, "s": source},
        )


def _user_for_token(token: str) -> str | None:
    """用调用方的令牌问 hub 它是谁的；无效返回 None。"""
    try:
        r = httpx.get(
            f"{HUB_API}/user",
            headers={"Authorization": f"token {token}"},
            timeout=10,
        )
    except httpx.HTTPError:
        return None
    if r.status_code != 200:
        return None
    return r.json().get("name")


def _browser_user(request: Request) -> str | None:
    raw = request.cookies.get(SESSION_COOKIE)
    if not raw:
        return None
    try:
        return signer.loads(raw, max_age=86400).get("u")
    except BadSignature:
        return None


def whoami(request: Request):
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("token "):
        # 实例侧：令牌属主就是用户名，头部/参数里报谁都不算数
        name = _user_for_token(auth.split(None, 1)[1])
        if not name:
            return JSONResponse({"error": "invalid token"}, status_code=401)
        _seen_user(name, "instance")
        return {"username": name, "source": "instance"}
    name = _browser_user(request)
    if name:
        _check_enabled(name)
        _seen_user(name, "browser")
        return {"username": name, "source": "browser"}
    return JSONResponse(
        {
            "error": "login required",
            "login_url": f"{SERVICE_PATH}/oauth_login",
        },
        status_code=401,
    )


async def oauth_login(request: Request):
    state = secrets.token_urlsafe(16)
    next_url = request.query_params.get("next", "/")
    if not next_url.startswith("/") or next_url.startswith("//"):
        next_url = "/"  # 只允许同源路径，不做开放跳转
    query = urllib.parse.urlencode(
        {
            "client_id": CLIENT_ID,
            "redirect_uri": f"{PUBLIC_ORIGIN}{SERVICE_PATH}/oauth_callback",
            "response_type": "code",
            "state": state,
        }
    )
    resp = RedirectResponse(f"{PUBLIC_ORIGIN}/hub/api/oauth2/authorize?{query}")
    resp.set_cookie(
        OAUTH_STATE_COOKIE,
        signer.dumps({"s": state, "next": next_url}),
        httponly=True,
        samesite="lax",
        max_age=600,
        path="/",
    )
    return resp


def oauth_callback(request: Request, code: str = "", state: str = ""):
    raw = request.cookies.get(OAUTH_STATE_COOKIE)
    try:
        saved = signer.loads(raw, max_age=600)
    except BadSignature:
        saved = None
    if not code or not saved or saved.get("s") != state:
        return JSONResponse({"error": "bad oauth state"}, status_code=400)
    r = httpx.post(
        f"{HUB_API}/oauth2/token",
        data={
            "client_id": CLIENT_ID,
            "client_secret": SERVICE_TOKEN,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": f"{PUBLIC_ORIGIN}{SERVICE_PATH}/oauth_callback",
        },
        timeout=15,
    )
    if r.status_code != 200:
        return JSONResponse({"error": "token exchange failed"}, status_code=502)
    name = _user_for_token(r.json()["access_token"])
    if not name:
        return JSONResponse({"error": "identify failed"}, status_code=502)
    resp = RedirectResponse(saved.get("next") or "/")
    resp.set_cookie(
        SESSION_COOKIE,
        signer.dumps({"u": name}),
        httponly=True,
        samesite="lax",
        max_age=86400,
        path="/",
    )
    resp.delete_cookie(OAUTH_STATE_COOKIE, path="/")
    return resp


async def healthz():
    return {"ok": True}



# ---------- P3：智能体工具的 MCP 通道 ----------

_MCP_TOOLS = [
    {
        "name": "whoami",
        "description": "返回当前调用者的用户名（平台按实例令牌认定，"
        "实例不能冒充别的用户）",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


async def mcp(request: Request):
    """平台 MCP 服务（streamable-http）：所有实例的工具都加在这里。

    身份 = Authorization: token <实例的 JUPYTERHUB_API_TOKEN>，
    回查 hub 得到令牌属主——谁调用就是谁，报不出别人的名字。
    """
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("token "):
        return JSONResponse({"error": "login required"}, status_code=401)
    parts = auth.split(None, 1)
    if len(parts) != 2 or not parts[1].strip():
        return JSONResponse({"error": "invalid token"}, status_code=401)
    name = _user_for_token(parts[1].strip())
    if not name:
        return JSONResponse({"error": "invalid token"}, status_code=401)
    _seen_user(name, "instance")
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid JSON body"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "invalid JSON body"}, status_code=400)
    method = body.get("method", "")
    mid = body.get("id")

    def _result(res):
        return {"jsonrpc": "2.0", "id": mid, "result": res}

    def _error(code, msg):
        return {
            "jsonrpc": "2.0",
            "id": mid,
            "error": {"code": code, "message": msg},
        }

    if method == "initialize":
        return _result(
            {
                "protocolVersion": body.get("params", {}).get(
                    "protocolVersion", "2024-11-05"
                ),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {
                    "name": "dsh-web-platform",
                    "version": "0.1.0",
                },
            }
        )
    if method == "ping":
        return _result({})
    if method.startswith("notifications/"):
        return Response(status_code=202)
    if method == "tools/list":
        return _result({"tools": _MCP_TOOLS})
    if method == "tools/call":
        params = body.get("params")
        if not isinstance(params, dict):
            params = {}
        tool = params.get("name")
        if tool == "whoami":
            return _result(
                {
                    "content": [{"type": "text", "text": name}],
                    "isError": False,
                }
            )
        return _error(-32601, f"unknown tool: {tool}")
    return _error(-32601, f"method not found: {method}")




# ---------- P2：部门名单和角色 ----------

# hub 里管账号的角色名（A4 定的）；平台管理员 = 有这些角色的人
HUB_ADMIN_ROLE = "platform-admin"
# 部门内三类角色：部门管理员 / 部门负责人 / 分管领导

class _AuthDenied(Exception):
    """已识别的浏览器身份被平台拒绝（停用/状态不可核验）。"""

    def __init__(self, message: str, status: int):
        self.message = message
        self.status = status


@app.exception_handler(_AuthDenied)
async def _auth_denied(request: Request, exc: _AuthDenied):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


def _check_enabled(username: str):
    """停用账号的浏览器会话立即失效；查不到状态时按平台故障拒绝
    （不能把 hub 抖动误判成"全员停用"）。"""
    directory = _users_directory()
    if directory is None:
        raise _AuthDenied("cannot verify account status", 503)
    if not directory.get(username, False):
        raise _AuthDenied("account disabled", 401)


def _identify(request: Request):
    """返回 (username, source)；未认出时 (None, None)。

    browser 来源会被停用检查（_check_enabled 抛 _AuthDenied）。
    """
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("token "):
        name = _user_for_token(auth.split(None, 1)[1])
        return (name, "instance") if name else (None, None)
    name = _browser_user(request)
    if name:
        _check_enabled(name)
        return (name, "browser")
    return (None, None)


def _hub_get(path: str) -> httpx.Response:
    return httpx.get(
        f"{HUB_API}{path}",
        headers={"Authorization": f"token {SERVICE_TOKEN}"},
        timeout=10,
    )


def _hub_post(path: str) -> httpx.Response:
    return httpx.post(
        f"{HUB_API}{path}",
        headers={"Authorization": f"token {SERVICE_TOKEN}"},
        timeout=30,
    )


def _hub_delete(path: str) -> httpx.Response:
    return httpx.delete(
        f"{HUB_API}{path}",
        headers={"Authorization": f"token {SERVICE_TOKEN}"},
        timeout=15,
    )


def _hub_user(username: str) -> dict | None:
    try:
        r = _hub_get("/users/" + urllib.parse.quote(username, safe=""))
    except httpx.HTTPError:
        return None
    if r.status_code != 200:
        return None
    return r.json()


def _roles_of(username: str) -> set:
    user = _hub_user(username)
    if not user:
        return set()
    return set(user.get("roles") or [])


def plugin_index():
    """发现页读的索引。源是内网 Verdaccio，打不开时给一份空索引。"""
    registry = os.environ.get("DSH_NPM_REGISTRY", "http://verdaccio:4873").rstrip("/")
    documents = []
    try:
        listing = httpx.get(f"{registry}/-/verdaccio/data/packages", timeout=5)
        names = []
        if listing.status_code == 200 and isinstance(listing.json(), list):
            names = [
                item.get("name")
                for item in listing.json()
                if isinstance(item, dict) and item.get("name")
            ]
        for name in names:
            detail = httpx.get(f"{registry}/{name}", timeout=5)
            if detail.status_code == 200:
                documents.append(detail.json())
    except httpx.HTTPError:
        documents = []
    return build_market_index(documents, registry)



def _groups_of(username: str) -> list:
    """hub 分组 + ISC 同步落地表翻译的组名 + 自有授权表。

    组名契约 dept|、company|、level| 不变；ISC 模式 hub 没分组，
    组织全靠同步表、角色全靠 platform_user_roles。"""
    from app.foundation import IscSyncStore

    from app.foundation import RoleStore

    user = _hub_user(username)
    groups = list(user.get("groups") or []) if user else []
    try:
        groups += IscSyncStore(engine).groups_of(username)
        # 我们自己的授权：用户名→内部角色名，直接当组名吐出去
        groups += RoleStore(engine).roles_of(username)
    except Exception:
        pass
    return groups


def _is_admin(username: str) -> bool:
    """平台管理员 = hub 里有 platform-admin 角色的用户。"""
    try:
        r = _hub_get("/users/" + urllib.parse.quote(username, safe=""))
    except httpx.HTTPError:
        return False
    if r.status_code != 200:
        return False
    return HUB_ADMIN_ROLE in (r.json().get("roles") or [])


def _users_directory() -> dict | None:
    """账号是否还能用。本地账号看授权表；门户账号不在那张表里，
    只要 hub 里有这个人就按启用。查询失败返回 None。"""
    native = None
    try:
        r = httpx.get(
            f"{HUB_BASE}/api-ext/users",
            headers={"Authorization": f"token {SERVICE_TOKEN}"},
            timeout=10,
        )
    except httpx.HTTPError:
        r = None
    if r is not None and r.status_code == 200:
        native = {
            u["username"]: bool(u["authorized"]) for u in r.json()["users"]
        }
    elif r is not None and r.status_code != 404:
        return None
    else:
        native = {}
    try:
        listed = _hub_get("/users")
    except httpx.HTTPError:
        return native or None
    if listed.status_code != 200:
        return native or None
    for user in listed.json():
        name = user.get("name")
        if name and name not in native:
            native[name] = True
    return native


def _require_admin(request: Request):
    """管理端点：必须是"人在页面"的登录 + hub 管理员角色。"""
    name, source = _identify(request)
    if not name:
        return None, JSONResponse({"error": "login required"}, 401)
    if source != "browser":
        return None, JSONResponse(
            {"error": "admin actions require browser session"}, 403
        )
    if not _is_admin(name):
        return None, JSONResponse({"error": "not a platform admin"}, 403)
    return name, None


def _check_selectable(username: str):
    """被选为角色的人：必须在 hub 账号表里、且没被停用。"""
    directory = _users_directory()
    if directory is None:
        return JSONResponse(
            {"error": "cannot verify account status"}, status_code=503
        )
    if username not in directory:
        return JSONResponse({"error": f"no such user: {username}"}, 404)
    if not directory[username]:
        return JSONResponse(
            {"error": f"user disabled: {username}"}, status_code=409
        )
    return None


def ops_page(request: Request):
    """运维门户：账号体系入口 + 实例状态 + 预装 + 审计，各区块按权限显隐。"""
    name, source = _identify(request)
    if not name:
        return RedirectResponse(
            f"{SERVICE_PATH}/oauth_login?next={SERVICE_PATH}/ops"
        )
    if source != "browser":
        return JSONResponse({"error": "forbidden"}, status_code=403)
    roles = _roles_of(name)
    if "platform-admin" not in roles:
        return JSONResponse({"error": "forbidden"}, status_code=403)
    with open(
        os.path.join(os.path.dirname(__file__), "ops.html"),
        encoding="utf-8",
    ) as f:
        html = f.read()
    from fastapi.responses import HTMLResponse

    return HTMLResponse(html)


def admin_page(request: Request):
    """旧入口，运维门户在 /ops。"""
    return RedirectResponse(f"{SERVICE_PATH}/ops")


def ops_instances(request: Request):
    """hub 里的用户实例状态。仅平台管理员。"""
    name, err = _require_admin(request)
    if err:
        return err
    try:
        r = _hub_get("/users")
    except httpx.HTTPError:
        return JSONResponse(
            {"error": "cannot reach hub"}, status_code=503
        )
    if r.status_code != 200:
        return JSONResponse({"error": "hub error"}, status_code=502)
    out = []
    for user in r.json():
        servers = user.get("servers") or {}
        running = [
            {"url": f"/user/{user['name']}/" + ("" if sname == "" else sname + "/")}
            for sname, srv in servers.items()
            if srv.get("ready")
        ]
        out.append({
            "username": user.get("name"),
            "running": bool(running),
            "url": running[0]["url"] if running else "",
        })
    return {"instances": sorted(out, key=lambda x: x["username"])}


def root_page(request: Request):
    """服务根路径：直接送去运维门户，不裸 404。"""
    return RedirectResponse(f"{SERVICE_PATH}/ops")


def ops_stop_instance(username: str, request: Request):
    """停掉某用户的全部运行实例（强制下线）。仅平台管理员。"""
    name, err = _require_admin(request)
    if err:
        return err
    user = _hub_user(username)
    if not user:
        return JSONResponse({"error": "no such user"}, status_code=404)
    servers = user.get("servers") or {}
    stopped = []
    for sname in servers:
        try:
            r = _hub_delete(
                "/users/" + urllib.parse.quote(username, safe="")
                + "/servers/" + sname
            )
        except httpx.HTTPError:
            continue
        if r.status_code in (200, 202, 204):
            stopped.append(sname)
    if stopped:
        from app.foundation import AuditLog

        AuditLog(engine).record(
            name, "instance_stop", username, {"count": len(stopped)}
        )
    return {"stopped": stopped}


def _probe(url: str, timeout: float = 3.0):
    """健康探测：能拿到 <500 的 HTTP 响应就算活着。"""
    import time as _time

    start = _time.monotonic()
    try:
        r = httpx.get(url, timeout=timeout)
        ms = int((_time.monotonic() - start) * 1000)
        return {"ok": r.status_code < 500, "ms": ms, "detail": r.status_code}
    except httpx.HTTPError as exc:
        ms = int((_time.monotonic() - start) * 1000)
        return {"ok": False, "ms": ms, "detail": str(exc)[:80]}


def ops_health(request: Request):
    """集成状态健康墙：底座各服务的可达性聚合。仅平台管理员。"""
    name, err = _require_admin(request)
    if err:
        return err
    checks = [("platform", "self"), ("platform-db", None)]
    checks.append(("hub", f"{HUB_API}/"))
    # 已注册的场景服务从接入表探测；基础设施（网关/源）写死
    from app.foundation import ServiceStore

    for svc in ServiceStore(engine).list():
        checks.append((svc["name"], svc["url"].rstrip("/") + svc["healthz"]))
    checks.append((
        "model-gateway",
        os.environ.get("DSH_MODEL_GATEWAY_URL", "http://model-gateway:4000")
        .rstrip("/") + "/health/liveliness",
    ))
    checks.append((
        "verdaccio",
        os.environ.get("DSH_NPM_REGISTRY", "http://verdaccio:4873")
        .rstrip("/") + "/-/verdaccio/data/packages",
    ))
    if os.environ.get("DSH_IDP", "").strip().lower() == "isc":
        checks.append((
            "isc",
            os.environ.get("DSH_ISC_BASE", "").rstrip("/") or None,
        ))

    services = []
    for svc, url in checks:
        if svc == "platform":
            # 能跑到这里说明进程活着：自检行做健康墙的基准对照
            services.append({"name": svc, "ok": True, "ms": 0,
                             "detail": "self"})
        elif svc == "platform-db":
            import time as _time

            start = _time.monotonic()
            try:
                with engine.connect() as conn:
                    conn.execute(text("SELECT 1"))
                services.append({
                    "name": svc, "ok": True,
                    "ms": int((_time.monotonic() - start) * 1000),
                    "detail": 200,
                })
            except Exception as exc:
                services.append({
                    "name": svc, "ok": False,
                    "ms": int((_time.monotonic() - start) * 1000),
                    "detail": str(exc)[:80],
                })
        elif not url:
            services.append({"name": svc, "ok": False, "ms": 0,
                             "detail": "未配置"})
        else:
            services.append({"name": svc, **_probe(url)})
    return {"services": services}


# 同一套路由挂两份：浏览器经 hub 代理走 /services/platform 前缀，
# 实例直接打容器 http://platform:8000 不带前缀
for prefix in ("", SERVICE_PATH):
    register_foundation(
        app,
        prefix,
        engine,
        _identify,
        _roles_of,
        _groups_of,
        SERVICE_TOKEN,
    )
    app.add_api_route(prefix + "/", root_page, methods=["GET"])
    app.add_api_route(prefix + "/api/whoami", whoami, methods=["GET"])
    app.add_api_route(prefix + "/oauth_login", oauth_login, methods=["GET"])
    app.add_api_route(
        prefix + "/oauth_callback", oauth_callback, methods=["GET"]
    )
    app.add_api_route(prefix + "/healthz", healthz, methods=["GET"])
    app.add_api_route(prefix + "/plugin-index.json", plugin_index, methods=["GET"])
    # P3 MCP 通道（streamable-http）：实例直连，浏览器用不上
    app.add_api_route(prefix + "/mcp", mcp, methods=["POST"])
    app.add_api_route(prefix + "/ops", ops_page, methods=["GET"])
    app.add_api_route(prefix + "/admin", admin_page, methods=["GET"])
    app.add_api_route(
        prefix + "/api/admin/instances", ops_instances, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/instances/{username}/stop",
        ops_stop_instance,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/health", ops_health, methods=["GET"]
    )


@app.on_event("startup")
def _seed_internal_roles():
    """种子管理员：DSH_PLATFORM_ADMINS（逗号分隔用户名）挂上
    platform-admin，保证至少一个人能进 /ops 分配角色。"""
    from app.foundation import RoleStore

    names = [
        n.strip()
        for n in os.environ.get("DSH_PLATFORM_ADMINS", "").split(",")
        if n.strip()
    ]
    if names:
        store = RoleStore(engine)
        store.ensure()
        store.seed(names)
    # 配置中心：建表 + 补默认值（幂等，管理员改过的值不动）
    from app.foundation import ConfigStore, ServiceStore

    conf = ConfigStore(engine)
    conf.ensure()
    # 服务接入表：监督办是第一个注册户，静态 env 令牌搬进表里
    svc = ServiceStore(engine)
    svc.ensure()
    svc.seed(
        "supervision",
        os.environ.get("DSH_SUPERVISION_URL", "http://supervision:8000"),
        os.environ.get("DSH_SUPERVISION_API_TOKEN", ""),
    )
    # agent 任务表 + 调度线程
    from app.foundation import TaskStore

    TaskStore(engine).ensure()
    threading.Thread(target=_task_scheduler, daemon=True).start()

# ---- agent 任务调度：到点拉实例 → guardian 跑 headless dsh ----
# 借鉴社区版（dsh-admin）的定时 agent：任务在 platform-db，执行经
# hub 容器里的 guardian（它有 docker sock）。同一用户串行。

from app.foundation import AuditLog, TaskStore

RUNNER_URL = os.environ.get("DSH_RUNNER_URL", "http://hub:8091")
_running_users = set()
_sched_lock = threading.Lock()


def _ensure_server(username: str, wait: int = 300) -> bool:
    """实例没在跑就拉起，等 ready。"""
    user = _hub_user(username)
    if user is None:
        try:
            _hub_post("/users/" + urllib.parse.quote(username, safe=""))
        except httpx.HTTPError:
            return False
    srv = (user or {}).get("servers") or {}
    if not any(s.get("ready") for s in srv.values()):
        try:
            _hub_post("/users/" + urllib.parse.quote(username, safe="")
                      + "/server")
        except httpx.HTTPError:
            return False
    deadline = time.time() + wait
    while time.time() < deadline:
        user = _hub_user(username) or {}
        if any(s.get("ready") for s in (user.get("servers") or {}).values()):
            return True
        time.sleep(3)
    return False


def _run_agent_task(task: dict) -> None:
    started = datetime.datetime.now(datetime.timezone.utc).isoformat()
    status, output = "spawn_failed", ""
    if _ensure_server(task["username"]):
        try:
            r = httpx.post(
                f"{RUNNER_URL}/run",
                headers={
                    "Authorization": f"Bearer {SERVICE_TOKEN}"},
                json={"username": task["username"],
                      "prompt": task["prompt"], "timeout": 600},
                timeout=700)
            body = r.json() if r.status_code == 200 else {}
            status = body.get("status") or f"http_{r.status_code}"
            output = body.get("output", "")
        except httpx.HTTPError as exc:
            status = f"runner_error"
            output = str(exc)[:500]
    TaskStore(engine).after_run(task, status, output, started)
    AuditLog(engine).record(
        "scheduler", "agent_run", task["username"],
        {"task": task["id"], "status": status})


def _task_scheduler() -> None:
    while True:
        time.sleep(30)
        try:
            due = TaskStore(engine).due(
                datetime.datetime.now(datetime.timezone.utc).isoformat())
            for task in due:
                u = task["username"]
                with _sched_lock:
                    if u in _running_users:
                        continue
                    _running_users.add(u)
                try:
                    _run_agent_task(task)
                except Exception as exc:
                    print(f"[scheduler] task {task['id']} 失败: {exc}",
                          flush=True)
                finally:
                    with _sched_lock:
                        _running_users.discard(u)
        except Exception as exc:
            print(f"[scheduler] 轮询失败: {exc}", flush=True)
