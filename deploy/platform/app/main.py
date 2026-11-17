"""平台后端：知识库、督办等共用服务的宿主。

身份只认 JupyterHub 证明过的两种来源：
- browser：浏览器完成 hub OAuth 后拿到的平台会话 cookie；
- instance：实例容器里拿 JUPYTERHUB_API_TOKEN 直接调用，平台用
  该令牌回查 hub /api/user 得到令牌属主——伪造不了别人的名字。
"""

import os
import secrets
import urllib.parse

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import create_engine, text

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
engine = create_engine(DATABASE_URL, pool_pre_ping=True)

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
    }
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
    # 任何 /mcp 调用都是实例在说话：统一记来源，新增工具不会漏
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
        from fastapi.responses import Response

        return Response(status_code=202)
    if method == "tools/list":
        return _result({"tools": _MCP_TOOLS})
    if method == "tools/call":
        params = body.get("params")
        if not isinstance(params, dict):
            params = {}
        if params.get("name") == "whoami":
            return _result(
                {
                    "content": [{"type": "text", "text": name}],
                    "isError": False,
                }
            )
        return _error(-32601, f"unknown tool: {params.get('name')}")
    return _error(-32601, f"method not found: {method}")


# ---------- P2：部门名单和角色 ----------

# hub 里管账号的角色名（A4 定的）；平台管理员 = 有这些角色的人
HUB_ADMIN_ROLE = "intranet-admin"
# 部门内三类角色：部门管理员 / 部门负责人 / 分管领导
DEPT_ROLES = ("admin", "head", "leader")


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


def _is_admin(username: str) -> bool:
    """平台管理员 = hub 里有 intranet-admin 角色的用户。"""
    try:
        r = _hub_get("/users/" + urllib.parse.quote(username, safe=""))
    except httpx.HTTPError:
        return False
    if r.status_code != 200:
        return False
    return HUB_ADMIN_ROLE in (r.json().get("roles") or [])


def _users_directory() -> dict | None:
    """hub 的全量账号表：{username: authorized}（含未登录过的）。
    查询失败返回 None——调用方要区分"查不到"和"全部停用"。"""
    try:
        r = httpx.get(
            f"{HUB_BASE}/api-ext/users",
            headers={"Authorization": f"token {SERVICE_TOKEN}"},
            timeout=10,
        )
    except httpx.HTTPError:
        return None
    if r.status_code != 200:
        return None
    return {
        u["username"]: bool(u["authorized"]) for u in r.json()["users"]
    }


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


def _org_map():
    with engine.connect() as conn:
        depts = (
            conn.execute(
                text(
                    "SELECT id, name, enabled FROM departments ORDER BY id"
                )
            )
            .mappings()
            .all()
        )
        members = conn.execute(
            text("SELECT username, dept_id FROM user_departments")
        ).all()
        droles = conn.execute(
            text("SELECT dept_id, role, username FROM dept_roles")
        ).all()
        proles = conn.execute(
            text("SELECT role, username FROM platform_roles")
        ).all()
    by_dept = {d["id"]: dict(d) for d in depts}
    for d in by_dept.values():
        d["members"] = []
        d["roles"] = {}
    for m in members:
        if m.dept_id in by_dept:
            by_dept[m.dept_id]["members"].append(m.username)
    for r in droles:
        if r.dept_id in by_dept:
            by_dept[r.dept_id]["roles"][r.role] = r.username
    principal = [r.username for r in proles if r.role == "principal"]
    inspectors = sorted(r.username for r in proles if r.role == "inspector")
    return {
        "departments": list(by_dept.values()),
        "principal": principal[0] if principal else None,
        "inspectors": inspectors,
    }


def org_overview(request: Request):
    """其他模块的组织查询入口：部门/角色/主要负责人/督办专责。"""
    name, _ = _identify(request)
    if not name:
        return JSONResponse({"error": "login required"}, 401)
    return _org_map()


def user_org(username: str, request: Request):
    """某用户属于哪个部门、在公司级/部门级角色里的位置。"""
    name, _ = _identify(request)
    if not name:
        return JSONResponse({"error": "login required"}, 401)
    with engine.connect() as conn:
        dept = (
            conn.execute(
                text(
                    "SELECT d.id, d.name FROM departments d"
                    " JOIN user_departments u ON u.dept_id = d.id"
                    " WHERE u.username = :u"
                ),
                {"u": username},
            )
            .mappings()
            .first()
        )
        roles = conn.execute(
            text(
                "SELECT role, dept_id FROM dept_roles WHERE username = :u"
            ),
            {"u": username},
        ).all()
        proles = conn.execute(
            text("SELECT role FROM platform_roles WHERE username = :u"),
            {"u": username},
        ).all()
    return {
        "username": username,
        "department": dict(dept) if dept else None,
        "dept_roles": [
            {"role": r.role, "dept_id": r.dept_id} for r in roles
        ],
        "principal": any(r.role == "principal" for r in proles),
        "inspector": any(r.role == "inspector" for r in proles),
    }


def admin_create_dept(request: Request, body: dict):
    _, err = _require_admin(request)
    if err:
        return err
    name = (body.get("name") or "").strip()
    if not name:
        return JSONResponse({"error": "name required"}, 400)
    with engine.begin() as conn:
        dup = conn.execute(
            text("SELECT 1 FROM departments WHERE name = :n"), {"n": name}
        ).first()
        if dup:
            return JSONResponse({"error": "duplicate name"}, 409)
        row = conn.execute(
            text(
                "INSERT INTO departments (name) VALUES (:n) RETURNING id"
            ),
            {"n": name},
        ).first()
    return JSONResponse({"id": row.id, "name": name, "enabled": True}, 201)


def _dept_name_taken(conn, name: str, exclude_id: int) -> bool:
    return (
        conn.execute(
            text(
                "SELECT 1 FROM departments"
                " WHERE name = :n AND id != :i"
            ),
            {"n": name, "i": exclude_id},
        ).first()
        is not None
    )


def admin_update_dept(dept_id: int, request: Request, body: dict):
    """改名 / 停用。停用是软删除：历史数据保留，名单里标 enabled=false。"""
    _, err = _require_admin(request)
    if err:
        return err
    with engine.begin() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM departments WHERE id = :i"), {"i": dept_id}
        ).first()
        if not exists:
            return JSONResponse({"error": "no such department"}, 404)
        if "name" in body:
            name = (body["name"] or "").strip()
            if not name:
                return JSONResponse({"error": "name required"}, 400)
            if _dept_name_taken(conn, name, dept_id):
                return JSONResponse({"error": "duplicate name"}, 409)
            conn.execute(
                text("UPDATE departments SET name = :n WHERE id = :i"),
                {"n": name, "i": dept_id},
            )
        if "enabled" in body:
            conn.execute(
                text(
                    "UPDATE departments SET enabled = :e WHERE id = :i"
                ),
                {"e": bool(body["enabled"]), "i": dept_id},
            )
    return {"ok": True}


def admin_set_user_dept(username: str, request: Request, body: dict):
    _, err = _require_admin(request)
    if err:
        return err
    err = _check_selectable(username)
    if err:
        return err
    dept_id = body.get("dept_id")
    with engine.begin() as conn:
        if dept_id is None:
            conn.execute(
                text(
                    "DELETE FROM user_departments WHERE username = :u"
                ),
                {"u": username},
            )
            return {"ok": True, "department": None}
        dept = (
            conn.execute(
                text(
                    "SELECT enabled FROM departments WHERE id = :i"
                ),
                {"i": int(dept_id)},
            )
            .mappings()
            .first()
        )
        if not dept:
            return JSONResponse({"error": "no such department"}, 404)
        if not dept["enabled"]:
            return JSONResponse(
                {"error": "department disabled"}, status_code=409
            )
        conn.execute(
            text(
                "INSERT INTO user_departments (username, dept_id)"
                " VALUES (:u, :d) ON CONFLICT (username)"
                " DO UPDATE SET dept_id = :d"
            ),
            {"u": username, "d": int(dept_id)},
        )
    return {"ok": True, "department": int(dept_id)}


def admin_set_dept_roles(dept_id: int, request: Request, body: dict):
    """登记部门三类角色：{admin, head, leader} → 用户名或 null。"""
    _, err = _require_admin(request)
    if err:
        return err
    with engine.connect() as conn:
        dept = (
            conn.execute(
                text("SELECT enabled FROM departments WHERE id = :i"),
                {"i": dept_id},
            )
            .mappings()
            .first()
        )
    if not dept:
        return JSONResponse({"error": "no such department"}, 404)
    # 先校验完所有角色再开事务写，避免部分提交
    for role in DEPT_ROLES:
        if role not in body or body[role] is None:
            continue
        if not dept["enabled"]:
            return JSONResponse(
                {"error": "department disabled"}, status_code=409
            )
        err = _check_selectable(body[role])
        if err:
            return err
    with engine.begin() as conn:
        for role in DEPT_ROLES:
            if role not in body:
                continue
            if body[role] is None:
                conn.execute(
                    text(
                        "DELETE FROM dept_roles"
                        " WHERE dept_id = :d AND role = :r"
                    ),
                    {"d": dept_id, "r": role},
                )
                continue
            conn.execute(
                text(
                    "INSERT INTO dept_roles (dept_id, role, username)"
                    " VALUES (:d, :r, :u) ON CONFLICT (dept_id, role)"
                    " DO UPDATE SET username = :u"
                ),
                {"d": dept_id, "r": role, "u": body[role]},
            )
    return {"ok": True}


def admin_set_principal(request: Request, body: dict):
    _, err = _require_admin(request)
    if err:
        return err
    username = (body.get("username") or "").strip()
    if not username:
        return JSONResponse({"error": "username required"}, 400)
    err = _check_selectable(username)
    if err:
        return err
    with engine.begin() as conn:
        conn.execute(
            text("DELETE FROM platform_roles WHERE role = 'principal'")
        )
        conn.execute(
            text(
                "INSERT INTO platform_roles (role, username)"
                " VALUES ('principal', :u)"
            ),
            {"u": username},
        )
    return {"ok": True, "principal": username}


def admin_set_inspectors(request: Request, body: dict):
    _, err = _require_admin(request)
    if err:
        return err
    usernames = body.get("usernames")
    if not isinstance(usernames, list):
        return JSONResponse({"error": "usernames must be a list"}, 400)
    usernames = sorted(set(usernames))
    for u in usernames:
        err = _check_selectable(u)
        if err:
            return err
    with engine.begin() as conn:
        conn.execute(
            text("DELETE FROM platform_roles WHERE role = 'inspector'")
        )
        for u in usernames:
            conn.execute(
                text(
                    "INSERT INTO platform_roles (role, username)"
                    " VALUES ('inspector', :u)"
                ),
                {"u": u},
            )
    return {"ok": True, "inspectors": sorted(usernames)}


def admin_directory(request: Request):
    """管理页的用户名单：hub 全量账号 + 授权状态（停用不可再选角色）。"""
    _, err = _require_admin(request)
    if err:
        return err
    directory = _users_directory()
    if directory is None:
        return JSONResponse(
            {"error": "cannot verify account status"}, status_code=503
        )
    return {
        "users": [
            {"username": u, "authorized": a}
            for u, a in sorted(directory.items())
        ]
    }


def admin_page(request: Request):
    """平台管理员界面：部门名单 + 角色登记（一个页面搞定）。"""
    _, err = _require_admin(request)
    if err:
        if err.status_code == 401:
            # 页面端点未登录时送去 OAuth，而不是吐 401 JSON
            return RedirectResponse(
                f"{SERVICE_PATH}/oauth_login?next={SERVICE_PATH}/admin"
            )
        return err
    with open(
        os.path.join(os.path.dirname(__file__), "admin.html"),
        encoding="utf-8",
    ) as f:
        html = f.read()
    from fastapi.responses import HTMLResponse

    return HTMLResponse(html)


# 同一套路由挂两份：浏览器经 hub 代理走 /services/platform 前缀，
# 实例直接打容器 http://platform:8000 不带前缀
for prefix in ("", SERVICE_PATH):
    app.add_api_route(prefix + "/api/whoami", whoami, methods=["GET"])
    app.add_api_route(prefix + "/oauth_login", oauth_login, methods=["GET"])
    app.add_api_route(
        prefix + "/oauth_callback", oauth_callback, methods=["GET"]
    )
    app.add_api_route(prefix + "/healthz", healthz, methods=["GET"])
    # P3 MCP 通道（streamable-http）：实例直连，浏览器用不上
    app.add_api_route(prefix + "/mcp", mcp, methods=["POST"])
    # P2 查询端点：任何已识别身份（browser 或 instance）都可查
    app.add_api_route(prefix + "/api/org", org_overview, methods=["GET"])
    app.add_api_route(
        prefix + "/api/users/{username}/org", user_org, methods=["GET"]
    )
    # P2 管理端点：必须是浏览器里的平台管理员
    app.add_api_route(prefix + "/admin", admin_page, methods=["GET"])
    app.add_api_route(
        prefix + "/api/admin/directory",
        admin_directory,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/departments",
        admin_create_dept,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/departments/{dept_id}",
        admin_update_dept,
        methods=["PATCH"],
    )
    app.add_api_route(
        prefix + "/api/admin/users/{username}/department",
        admin_set_user_dept,
        methods=["PUT"],
    )
    app.add_api_route(
        prefix + "/api/admin/departments/{dept_id}/roles",
        admin_set_dept_roles,
        methods=["PUT"],
    )
    app.add_api_route(
        prefix + "/api/admin/org/principal",
        admin_set_principal,
        methods=["PUT"],
    )
    app.add_api_route(
        prefix + "/api/admin/org/inspectors",
        admin_set_inspectors,
        methods=["PUT"],
    )
