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

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import (
    JSONResponse, RedirectResponse, Response)
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import create_engine, text

from app.doc_extract import (
    NoTextExtracted, extract_text, is_doc_name,
)
from app.foundation_http import register_foundation
from app.market_index import build_market_index
from app.xlsx_norm import normalize_xlsx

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
    {
        "name": "sup_tasks",
        "description": "督办：返回调用者可见范围内的任务列表"
        "（牵头/分管/负责人/执行人/专责/申报线），"
        "只含可见任务，不含别人的任务。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "sup_task_detail",
        "description": "督办：返回某条任务的详情和历次进展填报"
        "（含草稿），仅限调用者可见的任务。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "integer"},
            },
            "required": ["task_id"],
        },
    },
    {
        "name": "sup_todos",
        "description": "督办：返回调用者本人当前的待办"
        "（落实/填报/审批/知晓领导要求）。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "sup_report_draft",
        "description": "督办：把起草的进展写进某条填报的草稿"
        "（仅调用者是该部门线执行人的填报）。草稿不是提交，"
        "提交仍需执行人在页面操作。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "report_id": {"type": "integer"},
                "report_status": {"type": "string"},
                "progress_note": {"type": "string"},
                "progress_pct": {"type": "number"},
                "delay_note": {"type": "string"},
            },
            "required": ["report_id"],
        },
    },
    {
        "name": "sup_mreport_draft",
        "description": "督办月报：把起草的各章正文写进某份部门月报"
        "（mreport_id），仅限调用者可编辑的部门月报（部门"
        "管理员/负责人）。首章统计句由平台直算，不受草稿"
        "影响；提交仍需负责人在页面确认。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mreport_id": {"type": "integer"},
                "sections": {"type": "object"},
            },
            "required": ["mreport_id", "sections"],
        },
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
        tool = params.get("name")
        args = params.get("arguments")
        if not isinstance(args, dict):
            args = {}
        if tool == "whoami":
            return _result(
                {
                    "content": [{"type": "text", "text": name}],
                    "isError": False,
                }
            )
        if tool == "sup_tasks":
            return _result(_mcp_text(_sup_tasks_payload(name)))
        if tool == "sup_task_detail":
            tid = args.get("task_id")
            if not isinstance(tid, int) or tid <= 0:
                return _error(-32602, "task_id must be a positive int")
            payload = _sup_task_payload(name, tid)
            if payload is None:
                return _error(-32004, "task not found or not visible")
            return _result(_mcp_text(payload))
        if tool == "sup_todos":
            return _result(_mcp_text(_my_todos(name)))
        if tool == "sup_report_draft":
            rid = args.get("report_id")
            if not isinstance(rid, int) or rid <= 0:
                return _error(-32602, "report_id must be a positive int")
            draft = {k: args.get(k) for k in _DRAFT_KEYS if k in args}
            err = _sup_report_draft_write(name, rid, draft)
            if err is not None:
                return _error(err[0], err[1])
            return _result(_mcp_text({"ok": True}))
        if tool == "sup_mreport_draft":
            rid = args.get("mreport_id")
            if not isinstance(rid, int) or rid <= 0:
                return _error(
                    -32602, "mreport_id must be a positive int")
            secs = args.get("sections")
            if not isinstance(secs, dict):
                return _error(-32602, "sections must be an object")
            err = _sup_mreport_draft_write(name, rid, secs)
            if err is not None:
                return _error(err[0], err[1])
            return _result(_mcp_text({"ok": True}))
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


def _rule_groups() -> list:
    """IdP 里的规则分组；不可达时预装只看这个人自己的 plugin| 分组。"""
    from app import identity

    return identity.rule_groups()


def _isc_role_map() -> dict:
    """ISC 业务角色名 → 内部分组名的映射（DSH_ISC_ROLE_MAP JSON）。"""
    try:
        return json.loads(os.environ.get("DSH_ISC_ROLE_MAP", "{}"))
    except ValueError:
        return {}


def _groups_of(username: str) -> list:
    """hub 分组（Casdoor 登录时镜像）+ ISC 同步落地表翻译的组名。

    组名契约 dept|、company|、level| 不变——Casdoor 时代同步表
    是空的；ISC 时代 hub 没分组、全靠同步表。"""
    from app.foundation import IscSyncStore

    from app.foundation import RoleStore

    user = _hub_user(username)
    groups = list(user.get("groups") or []) if user else []
    try:
        groups += IscSyncStore(engine).groups_of(
            username, _isc_role_map()
        )
        # 我们自己的授权：用户名→内部角色名，直接当组名吐出去
        groups += RoleStore(engine).roles_of(username)
    except Exception:
        pass
    return groups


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
    if not ({"intranet-admin", "preset-admin", "audit-reader"} & roles):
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
    name, source = _identify(request)
    if not name:
        return JSONResponse({"error": "login required"}, status_code=401)
    if source != "browser" or "intranet-admin" not in _roles_of(name):
        return JSONResponse({"error": "forbidden"}, status_code=403)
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


def org_page(request: Request):
    """督办场景的组织名单页，从管理控制台拆出，不占平台治理入口。"""
    name, source = _identify(request)
    if not name:
        return RedirectResponse(
            f"{SERVICE_PATH}/oauth_login?next={SERVICE_PATH}/admin/org"
        )
    if source != "browser" or "intranet-admin" not in _roles_of(name):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    with open(
        os.path.join(os.path.dirname(__file__), "org.html"),
        encoding="utf-8",
    ) as f:
        html = f.read()
    from fastapi.responses import HTMLResponse

    return HTMLResponse(html)


# ---------- S1：督办（类别配置 + 任务 + 可见范围） ----------

SUP_FIELDS = (
    "id", "category_id", "seq", "code", "assign_date", "title",
    "lead_leader", "dept_id", "dept_admin", "dept_head", "issue_leader",
    "principal", "executor", "deadline", "progress", "status", "remark",
    "created_by", "created_at",
    "stage", "accept_criteria", "feedback_freq", "score",
    "self_declared", "included",
)


def _require_user(request: Request):
    """业务端点入口：browser 或 instance 任一已识别身份即可。"""
    name, source = _identify(request)
    if not name:
        return None, JSONResponse(
            {
                "error": "login required",
                "login_url": f"{SERVICE_PATH}/oauth_login",
            },
            401,
        )
    return name, None


def _inspectors() -> set[str]:
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT username FROM platform_roles WHERE role='inspector'")
        ).all()
    return {r.username for r in rows}


def _is_inspector(username: str) -> bool:
    return username in _inspectors()


def _my_dept_roles(username: str) -> set[int]:
    """我是哪些部门的部门管理员/部门负责人（看本部门任务的依据）。"""
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT dept_id FROM dept_roles WHERE username = :u"
                " AND role IN ('admin','head')"
            ),
            {"u": username},
        ).all()
    return {r.dept_id for r in rows}


def _my_head_depts(username: str) -> set[int]:
    """我是哪些部门的部门负责人（S19 月报提交入口判定）。"""
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT dept_id FROM dept_roles WHERE username = :u"
                " AND role = 'head'"
            ),
            {"u": username},
        ).all()
    return {r.dept_id for r in rows}


def _my_admin_depts(username: str) -> set[int]:
    """我是哪些部门的部门管理员（可落实的口径；负责人不算）。"""
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT dept_id FROM dept_roles WHERE username = :u"
                " AND role = 'admin'"
            ),
            {"u": username},
        ).all()
    return {r.dept_id for r in rows}
def _task_lines(conn, task_id: int) -> list:
    """任务的部门线（责任 resp + 配合 assist）。"""
    return conn.execute(
        text(
            "SELECT * FROM sup_task_depts WHERE task_id = :i"
            " ORDER BY id"
        ),
        {"i": task_id},
    ).mappings().all()


def _resp_lines(lines) -> list:
    return [l for l in lines if l["kind"] == "resp"]


def _dept_ctx(conn, task, line) -> dict:
    """部门线维度的角色解析上下文：dept_* / lead_leader / executor
    取线上的；线上空缺的部门角色查该部门自己的 dept_roles——不
    回落任务级字段（那是牵头线的人）；任务级角色
    （issue_leader/principal）才回落任务。"""
    ctx = dict(task)
    dept_role = {
        "dept_admin": "admin", "dept_head": "head",
        "lead_leader": "leader",
    }
    found = {}
    if any(line[k] is None for k in dept_role):
        rows = conn.execute(
            text(
                "SELECT role, username FROM dept_roles"
                " WHERE dept_id = :d"
            ),
            {"d": line["dept_id"]},
        ).mappings().all()
        found = {r["role"]: r["username"] for r in rows}
    for k, role in dept_role.items():
        ctx[k] = (
            line[k] if line[k] is not None else found.get(role)
        )
    ctx["dept_id"] = line["dept_id"]
    ctx["executor"] = line["executor"]
    return ctx


def _task_visible(task, username: str, inspectors: set[str],
                 dept_admin_of: set[int],
                 involved: set[int] | None = None,
                 people: set[str] | None = None) -> bool:
    """可见范围（spec）：督办专责全见；任一责任/配合部门的管理员和
    负责人看本部门任务；执行人看自己的；牵头领导/下达领导/主要
    负责人看任务上写着自己的。involved 是任务的全部部门线 id 集；
    people 是各线上的人（执行人/管理员/负责人/牵头领导）。"""
    if username in inspectors:
        return True
    depts = involved if involved is not None else (
        {task.dept_id} if task.dept_id else set())
    if depts & dept_admin_of:
        return True
    if people and username in people:
        return True
    return username in (
        task.executor, task.lead_leader, task.issue_leader, task.principal,
    )


def _line_people(line) -> set[str]:
    return {p for p in (
        line["executor"], line["dept_admin"],
        line["dept_head"], line["lead_leader"],
    ) if p}


def _refresh_task_stage(conn, task_id: int):
    """任务环节从责任线的汇聚推导：有部门线待落实→accept_fill；
    都在审批→accept_flow；全部生效→active。归档不动。"""
    t = conn.execute(
        text("SELECT stage FROM sup_tasks WHERE id = :i"),
        {"i": task_id},
    ).mappings().first()
    if not t or t["stage"] == "archived":
        return
    lines = _resp_lines(_task_lines(conn, task_id))
    statuses = {l["status"] for l in lines}
    if statuses and statuses <= {"active", "done"}:
        stage = "active"
    elif statuses & {"flow", "active", "done"}:
        stage = "accept_flow"
    else:
        stage = "accept_fill"
    if stage != t["stage"]:
        conn.execute(
            text("UPDATE sup_tasks SET stage = :s WHERE id = :i"),
            {"s": stage, "i": task_id},
        )


def _task_out(task, cat_names: dict) -> dict:
    row = {f: getattr(task, f) for f in SUP_FIELDS}
    row["category_name"] = cat_names.get(task.category_id)
    # 分类层级值/自定义字段值以 JSON 存列里
    row["classify"] = json.loads(getattr(task, "classify", None) or "[]")
    row["extra"] = json.loads(getattr(task, "extra", None) or "{}")
    return row


def sup_categories(request: Request):
    """类别列表：所有已识别用户（页面渲染需要）。"""
    name, err = _require_user(request)
    if err:
        return err
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT id, name, code, enabled, config FROM sup_categories"
                " ORDER BY id"
            )
        ).mappings().all()
    return {
        "categories": [
            {**dict(r), "config": json.loads(r["config"])} for r in rows
        ]
    }


# ---------- S5：类别配置（专责自建，不改代码） ----------

# 内置字段清单（spec ③"字段"节）；FLOW_REQUIRED 是流程必需不能关
BUILTIN_FIELDS = (
    "交办时间", "任务内容", "完成标准", "牵头领导", "责任部门",
    "配合部门", "完成时限", "完成情况", "完成状态", "备注",
)
FLOW_REQUIRED = ("任务内容", "责任部门", "完成时限", "完成状态")
TASK_SOURCES = ("upload", "sheet", "manual", "dept")
PERIOD_KINDS = ("weekly", "monthly", "quarterly")
# 自定义字段六型（S6）；人员=用户名、部门=部门名
CUSTOM_FIELD_TYPES = ("text", "number", "date", "select", "user", "dept")
# 特殊层级：值由内置字段带出，不自填（如"按责任部门分组"）
LEVEL_FIELDS = ("dept",)
# 字段名 → 建任务表单字段
FIELD_FORM = {
    "交办时间": "assign_date", "任务内容": "title",
    "完成标准": "accept_criteria", "牵头领导": "lead_leader",
    "责任部门": "dept_id", "配合部门": "assist_dept_ids",
    "完成时限": "deadline", "完成情况": "progress",
    "完成状态": "status", "备注": "remark",
}


def _steps_valid(steps) -> str | None:
    if not isinstance(steps, list):
        return "steps must be a list"
    for s in steps:
        if not isinstance(s, dict):
            return "steps: step must be an object"
        if s.get("role") not in STEP_ROLES:
            return f"unknown step role: {s.get('role')}"
        if s.get("kind", "approve") not in ("approve", "read"):
            return f"unknown step kind: {s.get('kind')}"
    return None


def _levels_valid(levels) -> str | None:
    if not isinstance(levels, list) or len(levels) > 3:
        return "levels: 0 到 3 级"
    for lv in levels:
        if not isinstance(lv, dict) or not (
                (lv.get("name") or "").strip()):
            return "levels: 每级要有名称"
        if lv.get("field") is not None \
                and lv["field"] not in LEVEL_FIELDS:
            return f"levels: unknown field {lv.get('field')}"
    return None


def _custom_fields_valid(fields) -> str | None:
    if not isinstance(fields, list):
        return "custom_fields must be a list"
    keys = set()
    for f in fields:
        if not isinstance(f, dict):
            return "custom_fields: field must be an object"
        key = f.get("key") or ""
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", key):
            return f"custom_fields: bad key {key!r}"
        if key in keys:
            return f"custom_fields: duplicate key {key}"
        keys.add(key)
        if f.get("type") not in CUSTOM_FIELD_TYPES:
            return f"custom_fields: bad type {f.get('type')}"
        if not (f.get("label") or "").strip():
            return f"custom_fields: {key} needs label"
        if f["type"] == "select":
            opts = f.get("options")
            if not isinstance(opts, list) \
                    or not all(isinstance(o, str) and o for o in opts):
                return f"custom_fields: {key} select needs options"
    return None


def _cat_config_valid(cfg) -> str | None:
    """类别配置校验：字段/必填/来源/各环节步骤/周期合法才收。"""
    if not isinstance(cfg, dict):
        return "config must be an object"
    cols = cfg.get("columns") or []
    if not isinstance(cols, list) or any(
            c not in BUILTIN_FIELDS for c in cols):
        return "columns: unknown field"
    if any(f not in cols for f in FLOW_REQUIRED):
        return f"columns: {FLOW_REQUIRED} are required by the flow"
    req = cfg.get("required") or []
    if any(f not in cols for f in req):
        return "required: must be a subset of columns"
    src = cfg.get("sources") or []
    if any(s not in TASK_SOURCES for s in src):
        return f"sources: allowed are {TASK_SOURCES}"
    for stage in ("accept", "completion", "change", "assess"):
        sec = cfg.get(stage) or {}
        if not isinstance(sec, dict):
            return f"{stage} must be an object"
        err = _steps_valid(sec.get("steps") or [])
        if err:
            return f"{stage}.{err}"
    comp = cfg.get("completion") or {}
    if isinstance(comp, dict) and comp.get("score") and not any(
            isinstance(s, dict) and
            s.get("kind", "approve") == "approve"
            for s in (comp.get("steps") or [])):
        return "completion.score requires an approve step"
    rep = cfg.get("report") or {}
    if not isinstance(rep, dict):
        return "report must be an object"
    periods = rep.get("periods") or []
    if not periods:
        return "report.periods: at least one period required"
    seen = set()
    for p in periods:
        if not isinstance(p, dict):
            return "report.periods: period must be an object"
        if p.get("period") not in PERIOD_KINDS:
            return f"report.periods: unknown period {p.get('period')}"
        if p["period"] in seen:
            return f"report.periods: duplicate period {p['period']}"
        seen.add(p["period"])
        hi = 7 if p["period"] == "weekly" else 31
        for k in ("gen_day", "due_day"):
            if not isinstance(p.get(k), int) or not (1 <= p[k] <= hi):
                return f"report.periods: {k} out of range 1..{hi}"
        if p["due_day"] < p["gen_day"]:
            return "report.periods: due_day before gen_day"
        err = _steps_valid(p.get("steps") or [])
        if err:
            return f"report.periods.{err}"
    err = _levels_valid(cfg.get("levels") or [])
    if err:
        return err
    err = _custom_fields_valid(cfg.get("custom_fields") or [])
    if err:
        return err
    return None


def _step(role, kind="approve"):
    return {"role": role, "kind": kind}


# ---------- S8：出厂预置六类别 ----------
# spec ③"预置的六个类别"+"各预置类别的分类层级和特有字段"两张表。
# 周/月/季的生成日/截止日：周一=1 周五=5；月/季 25 号生成、
# 月末（31 自动截到当月最后一天）截止——专责可在配置面板改。
_REQ = list(FLOW_REQUIRED)
_COLS_ZH = [
    "交办时间", "任务内容", "牵头领导", "责任部门",
    "完成时限", "完成情况", "完成状态", "备注",
]
# ZYH（周月会部署任务）不在此列：迁移 0003 初装时总是先建它，
# 这里再写一份永远是跳过的死配置且两份会漂移——ZYH 的唯一
# 事实源是迁移。其余五个类别由本表幂等落库。
PRESET_CATEGORIES = [
    {
        "name": "年度目标任务", "code": "NDMB",
        "config": {
            "columns": [
                "交办时间", "任务内容", "牵头领导", "责任部门",
                "配合部门", "完成时限", "完成情况", "完成状态",
            ],
            "required": _REQ,
            "sources": ["upload", "sheet"],
            "classify": [],
            "levels": [{"name": "任务名称"},
                       {"name": "分项指标"},
                       {"name": "工作要求"}],
            "custom_fields": [],
            "accept": {"steps": [_step("lead_leader"),
                               _step("principal")]},
            "report": {"periods": [
                {"period": "monthly", "gen_day": 25, "due_day": 31,
                 "steps": [_step("dept_head"),
                           _step("lead_leader", "read")]},
                {"period": "quarterly", "gen_day": 25, "due_day": 31,
                 "steps": [_step("dept_head"),
                           _step("lead_leader")]},
            ]},
            "completion": {"steps": [_step("principal")],
                           "score": True},
            "change": {"steps": [_step("dept_head"),
                               _step("lead_leader"),
                               _step("principal")]},
        },
    },
] + [
    {
        "name": name, "code": code,
        "config": {
            "columns": [
                "任务内容", "责任部门", "完成时限",
                "完成情况", "完成状态",
            ],
            "required": _REQ,
            "sources": ["sheet", "manual"],
            "classify": [],
            "levels": [{"name": "板块"},
                       {"name": "工作要求"},
                       {"name": "子项"}],
            "custom_fields": [],
            "accept": {"steps": [_step("lead_leader"),
                               _step("principal")]},
            "report": {"periods": [
                {"period": "quarterly", "gen_day": 25, "due_day": 31,
                 "steps": [_step("dept_head"),
                           _step("lead_leader")]},
            ]},
            "completion": {"steps": [_step("principal")],
                           "score": True},
            "change": {"steps": [_step("dept_head"),
                               _step("lead_leader"),
                               _step("principal")]},
        },
    }
    for name, code in (('"1388"落地举措', "A1388"),
                       ('"235"落地举措', "A235"))
] + [
    {
        "name": "月度目标任务", "code": "YDMB",
        "config": {
            "columns": [
                "任务内容", "完成标准", "责任部门", "完成时限",
                "完成情况", "完成状态",
            ],
            "required": _REQ,
            "sources": ["upload", "dept"],
            "classify": [],
            "levels": [{"name": "部门", "field": "dept"}],
            "custom_fields": [
                {"key": "reflect", "label": "思考与提升",
                 "type": "text"},
            ],
            "accept": {"steps": [_step("lead_leader"),
                               _step("principal")]},
            "report": {"periods": [
                {"period": "monthly", "gen_day": 25, "due_day": 31,
                 "steps": [_step("dept_head"),
                           _step("lead_leader")]},
            ]},
            "completion": {"steps": [_step("lead_leader")],
                           "score": False},
            "change": {"steps": [_step("dept_head"),
                               _step("lead_leader")]},
        },
    },
    {
        "name": "领导指示批示任务", "code": "LDZS",
        "config": {
            "columns": _COLS_ZH,
            "required": [*_REQ, "交办时间"],
            "sources": ["upload", "manual"],
            "classify": [], "levels": [], "custom_fields": [],
            "accept": {"steps": []},
            "report": {"periods": [
                {"period": "weekly", "gen_day": 1, "due_day": 5,
                 "steps": [_step("dept_head"),
                           _step("lead_leader", "read")]},
            ]},
            "completion": {"steps": [_step("dept_head"),
                                   _step("lead_leader", "read")],
                           "score": False},
            "change": {"steps": [_step("dept_head"),
                               _step("lead_leader")]},
        },
    },
]


def _seed_presets() -> int:
    """出厂类别落库：code 或 name 已存在就跳过——重装/重启
    不重复、不覆盖专责改过的配置。返回本次新增条数。"""
    created = 0
    with engine.begin() as conn:
        for p in PRESET_CATEGORIES:
            res = conn.execute(
                text(
                    "INSERT INTO sup_categories"
                    " (name, code, enabled, config, created_at)"
                    " SELECT :n, :c, true, :cfg, now()"
                    " WHERE NOT EXISTS ("
                    "   SELECT 1 FROM sup_categories"
                    "   WHERE code = :c OR name = :n)"
                ),
                {"n": p["name"], "c": p["code"],
                 "cfg": json.dumps(p["config"],
                                   ensure_ascii=False)},
            )
            created += res.rowcount or 0
    return created


def _require_inspector(request: Request):
    """类别/建单等专责动作：browser 会话 + inspector。"""
    name, err = _require_browser(request)
    if err:
        return None, err
    if not _is_inspector(name):
        return None, JSONResponse({"error": "inspector only"}, 403)
    return name, None


async def sup_create_category(request: Request):
    """新建类别：名称 + 编号前缀 + 配置（缺省给一套可跑通的默认）。
    督专责专属；配置先过 _cat_config_valid。"""
    name, err = _require_inspector(request)
    if err:
        return err
    body = await request.json()
    cat_name = (body.get("name") or "").strip()
    code = (body.get("code") or "").strip()
    if not cat_name or not code:
        return JSONResponse({"error": "name/code required"}, 400)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,16}", code):
        return JSONResponse(
            {"error": "code: [A-Za-z0-9_-]{1,16}"}, 400)
    cfg = body.get("config") or {
        "columns": list(BUILTIN_FIELDS),
        "required": list(FLOW_REQUIRED),
        "sources": ["manual"],
        "classify": [],
        "levels": [],
        "custom_fields": [],
        "accept": {"steps": []},
        "report": {"periods": [
            {"period": "weekly", "gen_day": 1, "due_day": 5,
             "steps": []},
        ]},
        "completion": {"steps": [], "score": False},
        "change": {"steps": []},
    }
    bad = _cat_config_valid(cfg)
    if bad:
        return JSONResponse({"error": bad}, 400)
    with engine.begin() as conn:
        dup = conn.execute(
            text(
                "SELECT 1 FROM sup_categories WHERE name = :n"
                " OR code = :c"
            ),
            {"n": cat_name, "c": code},
        ).first()
        if dup:
            return JSONResponse({"error": "duplicate name/code"}, 409)
        row = conn.execute(
            text(
                "INSERT INTO sup_categories (name, code, enabled,"
                " config, created_at) VALUES (:n, :c, true, :cfg,"
                " now()) RETURNING id"
            ),
            {"n": cat_name, "c": code,
             "cfg": json.dumps(cfg, ensure_ascii=False)},
        ).first()
    return JSONResponse(
        {"id": row.id, "name": cat_name, "code": code,
         "enabled": True, "config": cfg}, 201)


async def sup_update_category(category_id: int, request: Request):
    """改类别：name/enabled/config 局部更新。配置改动只影响之后
    开始的环节——在途步骤已物化在 sup_steps。"""
    _, err = _require_inspector(request)
    if err:
        return err
    body = await request.json()
    with engine.begin() as conn:
        cat = conn.execute(
            text(
                "SELECT * FROM sup_categories WHERE id = :i"
            ),
            {"i": category_id},
        ).mappings().first()
        if not cat:
            return JSONResponse({"error": "not found"}, 404)
        if "name" in body:
            nm = (body["name"] or "").strip()
            if not nm:
                return JSONResponse({"error": "name empty"}, 400)
            dup = conn.execute(
                text(
                    "SELECT 1 FROM sup_categories"
                    " WHERE name = :n AND id != :i"
                ),
                {"n": nm, "i": category_id},
            ).first()
            if dup:
                return JSONResponse(
                    {"error": "duplicate name"}, 409)
            conn.execute(
                text(
                    "UPDATE sup_categories SET name = :n WHERE id = :i"
                ),
                {"n": nm, "i": category_id},
            )
        if "enabled" in body:
            conn.execute(
                text(
                    "UPDATE sup_categories SET enabled = :e"
                    " WHERE id = :i"
                ),
                {"e": bool(body["enabled"]), "i": category_id},
            )
        if "config" in body:
            bad = _cat_config_valid(body["config"])
            if bad:
                return JSONResponse({"error": bad}, 400)
            conn.execute(
                text(
                    "UPDATE sup_categories SET config = :cfg"
                    " WHERE id = :i"
                ),
                {"cfg": json.dumps(body["config"],
                                   ensure_ascii=False),
                 "i": category_id},
            )
    return {"ok": True}


def sup_me(request: Request):
    """页面判断要不要显示"新建/落实"入口（权限仍由后端判）。"""
    name, err = _require_user(request)
    if err:
        return err
    return {
        "username": name,
        "inspector": _is_inspector(name),
        "dept_admin_of": sorted(_my_admin_depts(name)),
        "dept_head_of": sorted(_my_head_depts(name)),
    }


def sup_depts(request: Request):
    """建任务的部门下拉和自动带出：只有督办专责能取。"""
    name, err = _require_user(request)
    if err:
        return err
    if not _is_inspector(name):
        return JSONResponse({"error": "inspector only"}, 403)
    org = _org_map()
    return {
        "departments": [
            {
                "id": d["id"],
                "name": d["name"],
                "enabled": d["enabled"],
                "roles": d["roles"],
            }
            for d in org["departments"]
        ],
        "principal": org["principal"],
    }


def sup_tasks(request: Request):
    """任务列表：按当前用户可见范围过滤。"""
    name, err = _require_user(request)
    if err:
        return err
    inspectors = _inspectors()
    dept_admin_of = _my_dept_roles(name)
    cat_id = request.query_params.get("category_id")
    sql = "SELECT * FROM sup_tasks"
    params = {}
    where = []
    if cat_id:
        where.append("category_id = :c")
        params["c"] = int(cat_id)
    inc = request.query_params.get("included")
    if inc in ("0", "1"):
        where.append("included = :inc")
        params["inc"] = inc == "1"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id"
    with engine.connect() as conn:
        rows = conn.execute(text(sql), params).mappings().all()
        cats = conn.execute(
            text("SELECT id, name FROM sup_categories")
        ).all()
        # 部门线一次取回：可见性判断 + 列表的多部门展示
        line_rows = conn.execute(
            text(
                "SELECT task_id, dept_id, kind, executor, dept_admin,"
                " dept_head, lead_leader FROM sup_task_depts"
            )
        ).mappings().all()
    cat_names = {c.id: c.name for c in cats}
    involved: dict[int, set[int]] = {}
    resp_ids: dict[int, set[int]] = {}
    assist_ids: dict[int, set[int]] = {}
    line_ppl: dict[int, set[str]] = {}
    for lr in line_rows:
        involved.setdefault(lr.task_id, set()).add(lr.dept_id)
        if lr.kind == "assist":
            assist_ids.setdefault(lr.task_id, set()).add(lr.dept_id)
        else:
            resp_ids.setdefault(lr.task_id, set()).add(lr.dept_id)
        line_ppl.setdefault(lr.task_id, set()).update(
            _line_people(lr))
    out = []
    for r in rows:
        if not _task_visible(r, name, inspectors, dept_admin_of,
                             involved.get(r.id),
                             line_ppl.get(r.id)):
            continue
        row = _task_out(r, cat_names)
        row["dept_ids"] = sorted(resp_ids.get(r.id) or [])
        row["assist_ids"] = sorted(assist_ids.get(r.id) or [])
        out.append(row)
    return {"tasks": out}


def sup_task_detail(task_id: int, request: Request):
    name, err = _require_user(request)
    if err:
        return err
    with engine.connect() as conn:
        r = conn.execute(
            text("SELECT * FROM sup_tasks WHERE id = :i"), {"i": task_id}
        ).mappings().first()
        if not r:
            return JSONResponse({"error": "not found"}, 404)
        lines = _task_lines(conn, task_id)
        if not _task_visible(
            r, name, _inspectors(), _my_dept_roles(name),
            {l["dept_id"] for l in lines},
            set().union(*(_line_people(l) for l in lines))
            if lines else None,
        ):
            return JSONResponse({"error": "not found"}, 404)
        steps = conn.execute(
            text(
                "SELECT * FROM sup_steps WHERE task_id = :i"
                " ORDER BY stage, report_id, round, step_no"
            ),
            {"i": task_id},
        ).mappings().all()
        # 未结填报：open/flow 的全部期次（多期并存可各自补填/
        # 补批）；current_report 仍指最新一期供旧端兼容
        reps = conn.execute(
            text(
                "SELECT * FROM sup_reports WHERE task_id = :i"
                " ORDER BY id"
            ),
            {"i": task_id},
        ).mappings().all()

    def _rep_out(rep):
        held_by = None
        line = next(
            (l for l in lines
             if l["dept_id"] == rep["dept_id"]),
            None,
        )
        if rep["status"] == "open":
            held_by = (
                line["executor"] if line else r["executor"])
        else:
            active = next(
                (
                    s
                    for s in steps
                    if s["stage"] == "report"
                    and s["report_id"] == rep["id"]
                    and s["status"] == "active"
                ),
                None,
            )
            held_by = active["approver"] if active else None
        return {
            "id": rep["id"], "task_id": rep["task_id"],
            "period_kind": rep["period_kind"],
            "period_start": rep["period_start"],
            "period_end": rep["period_end"], "status": rep["status"],
            "late": rep["late"], "held_by": held_by,
            "report_status": rep["report_status"],
            "progress_note": rep["progress_note"],
            "progress_pct": rep["progress_pct"],
            "delay_note": rep["delay_note"],
            "submitted_by": rep["submitted_by"],
            "submitted_at": rep["submitted_at"],
            # 草稿是执行人的预填内容，只回给该线执行人本人
            "draft": (
                rep["draft"]
                if name == ((line or {}).get("executor")
                            or r["executor"])
                else None
            ),
        }

    open_reports = [
        _rep_out(rp) for rp in reps if rp["status"] in ("open", "flow")
    ]
    current = _rep_out(reps[-1]) if reps else None
    # 任务层面"卡在谁手里"：待落实在部门管理员；有待批步骤在
    # 审批人；填报待填在执行人（查阅步不算卡流程）
    held = None
    active_step = next(
        (
            s for s in steps
            if s["status"] == "active" and s["kind"] == "approve"
        ),
        None,
    )
    if active_step:
        held = active_step["approver"]
    elif current and current["held_by"]:
        held = current["held_by"]
    elif r["stage"] == "accept_fill":
        held = next(
            (l["dept_admin"] for l in _resp_lines(lines)
             if l["status"] == "fill"),
            r["dept_admin"],
        )
    with engine.connect() as conn:
        cat = conn.execute(
            text("SELECT config FROM sup_categories WHERE id = :c"),
            {"c": r["category_id"]},
        ).mappings().first()
        # 在途销项按开单时的 comp_cfgs 快照判断评分必填，
        # 与 sup_step_act 的快照校验同口径（配置中途改动
        # 不翻在途）；没有在途销项回落当前配置
        comp_step = next(
            (
                s for s in steps
                if s["stage"] == "completion"
                and s["report_id"] is not None
                and s["status"] in ("pending", "active")
            ),
            None,
        )
        snap = (
            conn.execute(
                text(
                    "SELECT comp_cfgs FROM sup_reports"
                    " WHERE id = :i"
                ),
                {"i": comp_step["report_id"]},
            ).scalar()
            if comp_step
            else None
        )
    if snap:
        comp = json.loads(snap)
    else:
        comp = (json.loads(cat["config"]).get("completion") or {}) \
            if cat else {}
    # 部门线明细：每条线的状态/执行人/各自审批步骤/各自最新填报；
    # 操作权限由后端在写接口校验，这里带 mine 供界面提示
    dept_roles_me = _my_dept_roles(name)
    dept_names = {
        d["id"]: d["name"] for d in _org_map()["departments"]
    }
    line_reports = {}
    with engine.connect() as conn:
        for rp in conn.execute(
            text(
                "SELECT * FROM sup_reports WHERE task_id = :i"
                " ORDER BY id"
            ),
            {"i": task_id},
        ).mappings().all():
            line_reports.setdefault(rp["dept_id"], []).append(rp)
    dept_lines = []
    for l in lines:
        reps = line_reports.get(l["dept_id"], [])
        cur = reps[-1] if reps else None
        dept_lines.append({
            "dept_id": l["dept_id"], "dept_name": dept_names.get(l["dept_id"]),
            "kind": l["kind"], "status": l["status"],
            "dept_admin": l["dept_admin"], "dept_head": l["dept_head"],
            "lead_leader": l["lead_leader"], "executor": l["executor"],
            "accept_criteria": l["accept_criteria"],
            "deadline": l["deadline"],
            "feedback_freq": l["feedback_freq"],
            "notes": l["notes"] or [],
            "current_report": (
                {
                    "id": cur["id"],
                    "period_start": cur["period_start"],
                    "period_end": cur["period_end"],
                    "status": cur["status"], "late": cur["late"],
                }
                if cur else None
            ),
            # 该线全部未结填报（多周期并存时不止最新一期）
            "open_reports": [
                {
                    "id": rp["id"], "task_id": rp["task_id"],
                    "period_kind": rp["period_kind"],
                    "period_start": rp["period_start"],
                    "period_end": rp["period_end"],
                    "status": rp["status"], "late": rp["late"],
                    # 草稿只给该线执行人本人
                    "draft": (
                        rp["draft"]
                        if name == l["executor"] else None
                    ),
                }
                for rp in reps if rp["status"] in ("open", "flow")
            ],
            "mine": l["dept_id"] in dept_roles_me,
        })
    with engine.connect() as conn:
        changes = conn.execute(
            text(
                "SELECT * FROM sup_changes WHERE task_id = :i"
                " ORDER BY id"
            ),
            {"i": task_id},
        ).mappings().all()
        directives = conn.execute(
            text(
                "SELECT * FROM sup_directives WHERE task_id = :i"
                " ORDER BY id"
            ),
            {"i": task_id},
        ).mappings().all()
        checks = conn.execute(
            text(
                "SELECT * FROM sup_report_checks WHERE task_id = :i"
                " ORDER BY id"
            ),
            {"i": task_id},
        ).mappings().all()
        assessments = conn.execute(
            text(
                "SELECT * FROM sup_assessments WHERE task_id = :i"
                " ORDER BY id"
            ),
            {"i": task_id},
        ).mappings().all()
        sims = conn.execute(
            text(
                "SELECT * FROM sup_similar WHERE"
                " task_id = :i OR other_id = :i ORDER BY id"
            ),
            {"i": task_id},
        ).mappings().all()
        other_ids = {
            x["other_id"] if x["task_id"] == task_id
            else x["task_id"]
            for x in sims
        }
        oid_code = {}
        for oid in other_ids:
            oc = conn.execute(
                text("SELECT code FROM sup_tasks WHERE id = :i"),
                {"i": oid}).scalar()
            if oc:
                oid_code[oid] = oc
        link_ids = [
            x["other_id"] if x["task_id"] == task_id
            else x["task_id"]
            for x in sims if x["status"] == "confirmed"
        ]
        links = []
        for oid in link_ids:
            ot = conn.execute(
                text("SELECT id, title, code FROM sup_tasks"
                     " WHERE id = :i"),
                {"i": oid},
            ).mappings().first()
            if not ot:
                continue
            last = conn.execute(
                text(
                    "SELECT progress_note, progress_pct,"
                    " report_status, period_end FROM sup_reports"
                    " WHERE task_id = :i"
                    " AND submitted_at IS NOT NULL"
                    " ORDER BY id DESC LIMIT 1"
                ),
                {"i": oid},
            ).mappings().first()
            links.append({
                "task_id": oid, "title": ot["title"],
                "code": ot["code"],
                "latest": dict(last) if last else None,
            })
    return {
        **_task_out(r, {}),
        "steps": [dict(s) for s in steps],
        "current_report": current,
        "open_reports": open_reports,
        "dept_lines": dept_lines,
        "directives": [dict(d) for d in directives],
        "changes": [dict(c) for c in changes],
        "assessments": [
            {k: a[k] for k in (
                "id", "note", "file_name", "status",
                "created_by", "created_at")}
            for a in assessments
        ],
        "links": links,
        # 质检结果 + 待确认相似候选只给督办专责
        **({
            "checks": [dict(c) for c in checks],
            "similar_candidates": [
                {
                    "id": x["id"],
                    "other_id": x["other_id"]
                    if x["task_id"] == task_id else x["task_id"],
                    "other_code": (
                        oid_code.get(
                            x["other_id"]
                            if x["task_id"] == task_id
                            else x["task_id"])),
                    "reason": x["reason"],
                    "status": x["status"],
                }
                for x in sims if x["status"] == "pending"
            ],
        } if _is_inspector(name) else {}),
        "held_by": held,
        "completion_score_required": bool(comp.get("score")),
    }


def _extra_value_bad(fd, v, dept_names) -> str | None:
    """自定义字段值校验；user 型返回 "user" 由调用方查名单。"""
    t = fd["type"]
    if t == "text":
        return None if isinstance(v, str) else "not a string"
    if t == "number":
        if isinstance(v, bool):
            return "not a number"
        try:
            f = float(v)
        except (TypeError, ValueError):
            return "not a number"
        return None if math.isfinite(f) else "not a number"
    if t == "date":
        try:
            datetime.date.fromisoformat(str(v))
        except ValueError:
            return "not a date"
        return None
    if t == "select":
        return (
            None if v in (fd.get("options") or []) else "not in options"
        )
    if t == "dept":
        return None if v in dept_names else "unknown dept"
    if t == "user":
        return "user"
    return "bad type"


def sup_create_task(request: Request, body: dict):
    """新建任务两条通道（都只认 browser 会话）：
    - 督办专责：manual 来源类别，多责任部门/配合部门/各部门皆可；
    - 部门管理员：dept 来源类别"部门自行申报"，只能申报本部门
      为唯一责任部门，任务记 self_declared，由主要负责人在
      落实审批时定是否纳入督办。
    选定部门后其管理员/负责人/分管领导自动带出；编号和流水号
    由系统生成。"""
    name, err = _require_browser(request)
    if err:
        return err
    category_id = body.get("category_id")
    title = (body.get("title") or "").strip()
    assign_date = (body.get("assign_date") or "").strip()
    deadline = (body.get("deadline") or "").strip()
    org = _org_map()
    depts = {d["id"]: d for d in org["departments"]}
    # 责任部门集合：all_depts 展开全部启用部门；否则 dept_ids 或
    # 单部门 dept_id（旧调用兼容）
    raw_assist = body.get("assist_dept_ids") or []
    if not isinstance(raw_assist, list):
        return JSONResponse({"error": "assist_dept_ids must be a list"},
                            400)
    try:
        assist_ids = [int(x) for x in raw_assist]
        if body.get("all_depts"):
            resp_ids = [
                d["id"] for d in org["departments"] if d["enabled"]]
        else:
            raw = body.get("dept_ids")
            if raw is None:
                raw = ([body.get("dept_id")]
                       if body.get("dept_id") else [])
            if not isinstance(raw, list):
                return JSONResponse(
                    {"error": "dept_ids must be a list"}, 400)
            resp_ids = list(dict.fromkeys(int(x) for x in raw))
    except (TypeError, ValueError):
        return JSONResponse({"error": "bad dept id"}, 400)
    assist_ids = [x for x in assist_ids if x not in resp_ids]
    if not (category_id and title and resp_ids and deadline):
        return JSONResponse(
            {"error": "category_id/title/dept_id(s)/deadline"
                      " required"},
            400,
        )
    if any(i not in depts for i in resp_ids + assist_ids):
        return JSONResponse({"error": "no such department"}, 400)
    dept_id = resp_ids[0]  # 主责任部门（列表展示/旧字段冗余）
    dept = depts[dept_id]
    roles = dept["roles"]

    def _pick(field, default=None):
        v = (body.get(field) or "").strip()
        return v or default

    fields = {
        "category_id": category_id,
        "assign_date": assign_date,
        "title": title,
        "dept_id": dept_id,
        "lead_leader": _pick("lead_leader", roles.get("leader")),
        "dept_admin": _pick("dept_admin", roles.get("admin")),
        "dept_head": _pick("dept_head", roles.get("head")),
        "issue_leader": _pick("issue_leader"),
        "principal": _pick("principal", org["principal"]),
        "executor": _pick("executor"),
        "accept_criteria": _pick("accept_criteria", ""),
        "deadline": deadline,
        "progress": _pick("progress", ""),
        "status": _pick("status", "推进中"),
        "remark": _pick("remark", ""),
        "created_by": name,
    }
    with engine.begin() as conn:
        cat = conn.execute(
            text(
                "SELECT id, name, code, enabled, config"
                " FROM sup_categories WHERE id = :c"
            ),
            {"c": category_id},
        ).mappings().first()
        if not cat or not cat.enabled:
            return JSONResponse(
                {"error": "no such (enabled) category"}, 400
            )
        cat_cfg = json.loads(cat["config"])
        declaring = not _is_inspector(name)
        if declaring:
            # 部门自行申报：dept 来源类别 + 唯一责任部门是本人
            # 管理的部门 + 不带配合部门
            if (
                "dept" not in (cat_cfg.get("sources") or [])
                or body.get("all_depts")
                or len(resp_ids) != 1
                or resp_ids[0] not in _my_admin_depts(name)
                or assist_ids
            ):
                return JSONResponse(
                    {"error": "self-declare: dept source, own "
                              "single dept, no assist required"},
                    403,
                )
            # 主要负责人只能取部门配置——申报人不得覆盖成
            # 自己再自批 included=false
            fields["principal"] = org["principal"]
            fields["self_declared"] = True
        elif "manual" not in (cat_cfg.get("sources") or []):
            return JSONResponse(
                {"error": "manual source not enabled for category"},
                400,
            )
        # 类别配置的必填字段在建单时强制
        for f in (cat_cfg.get("required") or []):
            k = FIELD_FORM.get(f)
            v = assist_ids if k == "assist_dept_ids" \
                else fields.get(k)
            if k and not v:
                return JSONResponse(
                    {"error": f"required by category: {f}"}, 400)
        # 快照落实审批链：配置改动不影响在途任务
        fields["accept_steps"] = json.dumps(
            _stage_step_cfgs(cat_cfg, "accept"))
        # 分类层级：值与 config.levels 位置对齐；field:"dept" 级
        # 由责任部门自动带出（S6）
        levels_cfg = cat_cfg.get("levels") or []
        raw_cl = body.get("classify") or []
        if not isinstance(raw_cl, list) \
                or len(raw_cl) > len(levels_cfg):
            return JSONResponse(
                {"error": "classify: 超出类别层级数"}, 400)
        classify = ["" if v is None else str(v) for v in raw_cl]
        classify += [""] * (len(levels_cfg) - len(classify))
        for i, lv in enumerate(levels_cfg):
            if lv.get("field") == "dept":
                classify[i] = dept["name"]
        fields["classify"] = json.dumps(classify, ensure_ascii=False)
        # 自定义字段：只收声明过的 key，按类型校验值（S6）
        cf_defs = {
            f["key"]: f
            for f in (cat_cfg.get("custom_fields") or [])
        }
        extra_in = body.get("extra") or {}
        if not isinstance(extra_in, dict):
            return JSONResponse({"error": "extra must be an object"}, 400)
        extra = {}
        directory = None
        dept_names = {d["name"] for d in org["departments"]}
        for k, v in extra_in.items():
            fd = cf_defs.get(k)
            if not fd:
                return JSONResponse(
                    {"error": f"extra: unknown field {k}"}, 400)
            if v is None or v == "":
                continue
            bad = _extra_value_bad(fd, v, dept_names)
            if bad == "user":
                if directory is None:
                    directory = _users_directory() or {}
                if not directory.get(v):
                    return JSONResponse(
                        {"error": f"extra: unknown user {v}"}, 400)
            elif bad:
                return JSONResponse(
                    {"error": f"extra: {k} {bad}"}, 400)
            extra[k] = v
        for k, fd in cf_defs.items():
            if fd.get("required") and k not in extra:
                return JSONResponse(
                    {"error": f"extra: {k} required"}, 400)
        fields["extra"] = json.dumps(extra, ensure_ascii=False)
        task_id, code, seq = _insert_task_rows(
            conn, cat["id"], cat["code"], depts, fields,
            resp_ids, assist_ids)
    # S18：相似比对在事务提交后跑——模型慢/挂不拖垮建单
    _find_similar(task_id, fields.get("title", ""))
    return {"ok": True, "code": code, "seq": seq}


def _insert_task_rows(conn, cat_id, cat_code, depts, fields,
                      resp_ids, assist_ids):
    """编号/流水号 + 写任务行 + 建部门线（责任线待落实、配合线
    即生效）。S11 台账确认入库复用。"""
    seq = (
        conn.execute(
            text(
                "SELECT COALESCE(MAX(seq), 0) + 1 AS s FROM sup_tasks"
                " WHERE category_id = :c"
            ),
            {"c": cat_id},
        ).scalar()
    )
    fields["seq"] = seq
    fields["code"] = (
        f"{cat_code}-{datetime.date.today().year}-{seq:04d}"
    )
    task_id = conn.execute(
        text(
            "INSERT INTO sup_tasks ("
            + ", ".join(fields.keys())
            + ", created_at) VALUES ("
            + ", ".join(f":{k}" for k in fields.keys())
            + ", now()) RETURNING id"
        ),
        fields,
    ).scalar()
    for did in resp_ids:
        r = depts[did]["roles"]
        conn.execute(
            text(
                "INSERT INTO sup_task_depts (task_id, dept_id,"
                " kind, dept_admin, dept_head, lead_leader)"
                " VALUES (:t, :d, 'resp', :a, :h, :l)"
            ),
            {"t": task_id, "d": did, "a": r.get("admin"),
             "h": r.get("head"), "l": r.get("leader")},
        )
    for did in assist_ids:
        r = depts[did]["roles"]
        conn.execute(
            text(
                "INSERT INTO sup_task_depts (task_id, dept_id,"
                " kind, dept_admin, dept_head, lead_leader, status)"
                " VALUES (:t, :d, 'assist', :a, :h, :l, 'active')"
            ),
            {"t": task_id, "d": did, "a": r.get("admin"),
             "h": r.get("head"), "l": r.get("leader")},
        )
    return task_id, fields["code"], seq


# ---------- S2：落实生效（通用环节审批机制） ----------
#
# 环节步骤解析是通用机制：类别的 config.<stage>.approvers 给出
# 审批角色列表，落实提交时按任务上的角色字段解析成人、相邻同一人
# 合并成一步；之后的填报、完成、变更环节复用同一套 sup_steps 流转。

# 审批人可选角色 = 任务上的同名字段（spec：部门负责人/牵头领导/
# 下达领导/主要负责人；部门管理员是落实提交人不在审批链里）
STEP_ROLES = ("dept_head", "lead_leader", "issue_leader", "principal")

# 任务 stage 流转：accept_fill（待部门管理员落实）→
# accept_flow（逐级审批中）→ active（生效）→ archived（归档）


def _resolve_steps(task, step_cfgs):
    """把 [{role, kind}] 配置解析成人：approve 步相邻同人合并；
    read 步同人只留一条、不卡流程。
    返回 (approve_pairs, read_pairs, missing)——missing 是
    approve 步配了但任务上没填人的角色。"""
    approve, read, missing = [], [], []
    for sc in step_cfgs or []:
        role = sc.get("role")
        kind = sc.get("kind", "approve")
        person = task[role] if role in STEP_ROLES else None
        if not person:
            if kind != "read":
                missing.append(role)
            continue
        if kind == "read":
            if person not in [p for _, p in read]:
                read.append((role, person))
            continue
        if approve and approve[-1][1] == person:
            continue  # 相邻同一人只批一次
        approve.append((role, person))
    return approve, read, missing


def _stage_step_cfgs(cat_config: dict, stage: str,
                     report_kind: str = ""):
    """某环节的步骤配置：accept/completion/change 直接取 steps；
    report 按 period_kind 找对应周期。"""
    if stage == "report":
        periods = (cat_config.get("report") or {}).get("periods") or []
        for p in periods:
            if p.get("period") == report_kind:
                return p.get("steps") or []
        return []
    return ((cat_config.get(stage) or {}).get("steps")) or []


def _cat_config(conn, category_id) -> dict:
    cat = conn.execute(
        text("SELECT config FROM sup_categories WHERE id = :c"),
        {"c": category_id},
    ).mappings().first()
    return json.loads(cat["config"]) if cat else {}


def _require_browser(request: Request):
    """写操作只认"人在页面"：实例通道一律 403（S2/S16 语义）。"""
    name, source = _identify(request)
    if not name:
        return None, JSONResponse({"error": "login required"}, 401)
    if source != "browser":
        return None, JSONResponse(
            {"error": "human action requires browser session"}, 403
        )
    return name, None


def _line_fillable(conn, line, name: str) -> bool:
    """落实提交人：该部门线上记的部门管理员，或 dept_roles 里该
    部门的 admin（建任务后角色又换人时仍认现任）。"""
    if line["dept_admin"] == name:
        return True
    row = conn.execute(
        text(
            "SELECT 1 FROM dept_roles"
            " WHERE dept_id = :d AND role = 'admin'"
            " AND username = :u"
        ),
        {"d": line["dept_id"], "u": name},
    ).first()
    return row is not None


def _accept_chain(conn, task) -> list[dict]:
    return _stage_step_cfgs(_cat_config(conn, task["category_id"]),
                            "accept")


async def sup_accept(task_id: int, request: Request):
    """部门管理员落实本部门线：填执行人/完成标准/完成时限/反馈频率
    后提交，按类别配置生成本部门线的审批步骤；全部部门线生效
    后任务生效（S7：body.dept_id 指定部门线，单部门省略）。"""
    name, err = _require_browser(request)
    if err:
        return err
    body = await request.json()
    executor = (body.get("executor") or "").strip()
    criteria = (body.get("accept_criteria") or "").strip()
    deadline = (body.get("deadline") or "").strip()
    freq = (body.get("feedback_freq") or "").strip()
    if not (executor and criteria and deadline and freq):
        return JSONResponse(
            {"error": "executor/accept_criteria/deadline"
                      "/feedback_freq required"},
            400,
        )
    with engine.begin() as conn:
        task = conn.execute(
            text("SELECT * FROM sup_tasks WHERE id = :i"), {"i": task_id}
        ).mappings().first()
        if not task:
            return JSONResponse({"error": "not found"}, 404)
        lines = _task_lines(conn, task_id)
        if not _task_visible(
            task, name, _inspectors(), _my_dept_roles(name),
            {l["dept_id"] for l in lines},
            set().union(*(_line_people(l) for l in lines))
            if lines else None,
        ):
            return JSONResponse({"error": "not found"}, 404)
        want = body.get("dept_id") or task["dept_id"]
        line = next(
            (l for l in _resp_lines(lines) if l["dept_id"] == want),
            None,
        )
        if not line:
            return JSONResponse({"error": "no such dept line"}, 404)
        if line["status"] != "fill":
            return JSONResponse(
                {"error": "dept line not awaiting acceptance"}, 409
            )
        if not _line_fillable(conn, line, name):
            return JSONResponse(
                {"error": "not the responsible dept admin"}, 403
            )
        steps_cfg = (
            json.loads(task["accept_steps"])
            if task.get("accept_steps") else _accept_chain(conn, task)
        )
        ctx = _dept_ctx(conn, task, line)
        approve, reads, missing = _resolve_steps(ctx, steps_cfg)
        if missing:
            return JSONResponse(
                {"error": "approver roles unresolved: "
                          + ", ".join(missing)},
                400,
            )
        last_round = conn.execute(
            text(
                "SELECT COALESCE(MAX(round), 0) AS r FROM sup_steps"
                " WHERE task_id = :i AND stage = 'accept'"
                " AND dept_id = :d"
            ),
            {"i": task_id, "d": line["dept_id"]},
        ).scalar()
        new_status = "active" if not approve else "flow"
        conn.execute(
            text(
                "UPDATE sup_task_depts SET executor = :e,"
                " accept_criteria = :c, deadline = :d,"
                " feedback_freq = :f, status = :s"
                " WHERE id = :i"
            ),
            {
                "e": executor, "c": criteria, "d": deadline,
                "f": freq, "s": new_status, "i": line["id"],
            },
        )
        # 主责任部门线落实时把任务级冗余字段同步（单部门任务
        # 与旧行为一致）
        if line["dept_id"] == task["dept_id"]:
            conn.execute(
                text(
                    "UPDATE sup_tasks SET executor = :e,"
                    " accept_criteria = :c, deadline = :d,"
                    " feedback_freq = :f WHERE id = :i"
                ),
                {
                    "e": executor, "c": criteria, "d": deadline,
                    "f": freq, "i": task_id,
                },
            )
        _insert_steps(conn, task_id, "accept", None,
                      last_round + 1, approve, "approve",
                      dept_id=line["dept_id"])
        _insert_steps(conn, task_id, "accept", None,
                      last_round + 1, reads, "read",
                      start_no=len(approve) + 1,
                      dept_id=line["dept_id"])
        _refresh_task_stage(conn, task_id)
    return {"ok": True, "status": new_status,
            "steps": len(approve)}


async def sup_dept_note(task_id: int, request: Request):
    """配合部门补充进展（S7）：assist 线的部门管理员/负责人在本
    部门线上追加一条进展记录，不走审批、非必填。"""
    name, err = _require_browser(request)
    if err:
        return err
    body = await request.json()
    note = (body.get("note") or "").strip()
    if not note:
        return JSONResponse({"error": "note required"}, 400)
    with engine.begin() as conn:
        task = conn.execute(
            text("SELECT * FROM sup_tasks WHERE id = :i"),
            {"i": task_id},
        ).mappings().first()
        if not task:
            return JSONResponse({"error": "not found"}, 404)
        lines = _task_lines(conn, task_id)
        my_depts = _my_dept_roles(name)
        if not _task_visible(
            task, name, _inspectors(), my_depts,
            {l["dept_id"] for l in lines},
            set().union(*(_line_people(l) for l in lines))
            if lines else None,
        ):
            return JSONResponse({"error": "not found"}, 404)
        want = body.get("dept_id")
        line = next(
            (l for l in lines
             if l["kind"] == "assist" and l["dept_id"] in my_depts
             and (want is None or l["dept_id"] == want)),
            None,
        )
        if not line:
            return JSONResponse(
                {"error": "not an assist dept admin/head"}, 403,
            )
        notes = list(line["notes"] or [])
        notes.append({
            "author": name, "note": note,
            "at": datetime.datetime.now(
                datetime.timezone.utc).isoformat(),
        })
        conn.execute(
            text(
                "UPDATE sup_task_depts SET notes = CAST(:n AS JSONB)"
                " WHERE id = :i"
            ),
            {"n": json.dumps(notes, ensure_ascii=False),
             "i": line["id"]},
        )
    return {"ok": True}


async def sup_change_create(task_id: int, request: Request):
    """变更/延期申请（S9）：部门线执行人提交新完成标准或新完成
    时限+理由，按类别 change.steps 审批；批过生效，退回终止。
    审批期间周期填报与超期计算照旧。"""
    name, err = _require_browser(request)
    if err:
        return err
    body = await request.json()
    new_criteria = (body.get("new_criteria") or "").strip()
    new_deadline = (body.get("new_deadline") or "").strip()
    reason = (body.get("reason") or "").strip()
    if not (new_criteria or new_deadline):
        return JSONResponse(
            {"error": "new_criteria or new_deadline required"}, 400)
    try:
        if new_deadline:
            datetime.date.fromisoformat(new_deadline)
    except ValueError:
        return JSONResponse({"error": "new_deadline: YYYY-MM-DD"}, 400)
    if not reason:
        return JSONResponse({"error": "reason required"}, 400)
    with engine.begin() as conn:
        task = conn.execute(
            text("SELECT * FROM sup_tasks WHERE id = :i"), {"i": task_id}
        ).mappings().first()
        if not task:
            return JSONResponse({"error": "not found"}, 404)
        lines = _task_lines(conn, task_id)
        if not _task_visible(
            task, name, _inspectors(), _my_dept_roles(name),
            {l["dept_id"] for l in lines},
            set().union(*(_line_people(l) for l in lines))
            if lines else None,
        ):
            return JSONResponse({"error": "not found"}, 404)
        want = body.get("dept_id") or task["dept_id"]
        line = next(
            (l for l in _resp_lines(lines) if l["dept_id"] == want),
            None,
        )
        if not line:
            return JSONResponse({"error": "no such dept line"}, 404)
        if line["executor"] != name:
            return JSONResponse(
                {"error": "only the line executor"}, 403)
        # 任务生效（线在办、未归档）才允许申请
        if line["status"] != "active" or task["stage"] == "archived":
            return JSONResponse(
                {"error": "line not active"}, 409)
        # 同线同时只准一个在途申请
        pending = conn.execute(
            text(
                "SELECT 1 FROM sup_changes WHERE task_id = :t"
                " AND dept_id = :d AND status = 'flow'"
            ),
            {"t": task_id, "d": line["dept_id"]},
        ).first()
        if pending:
            return JSONResponse(
                {"error": "change already pending"}, 409)
        # 先解析审批链再落库——缺审批人时不留无步骤的死申请
        cfgs = _stage_step_cfgs(
            _cat_config(conn, task["category_id"]), "change")
        approve, reads, missing = _resolve_steps(
            _dept_ctx(conn, task, line), cfgs)
        if missing:
            return JSONResponse(
                {"error": "approver roles unresolved: "
                          + ", ".join(missing)},
                400,
            )
        ch_id = conn.execute(
            text(
                "INSERT INTO sup_changes (task_id, dept_id,"
                " new_criteria, new_deadline, reason, status,"
                " submitted_by, submitted_at) VALUES"
                " (:t, :d, :c, :dl, :r, 'flow', :u, now())"
                " RETURNING id"
            ),
            {
                "t": task_id, "d": line["dept_id"],
                "c": new_criteria or None,
                "dl": new_deadline or None, "r": reason, "u": name,
            },
        ).scalar()
        _insert_steps(conn, task_id, "change", ch_id, 1,
                      approve, "approve", dept_id=line["dept_id"])
        _insert_steps(conn, task_id, "change", ch_id, 1,
                      reads, "read", start_no=len(approve) + 1,
                      dept_id=line["dept_id"])
        if not approve:
            _finish_change(conn, ch_id)  # 无审批链直接生效
    return {"ok": True, "change_id": ch_id}


def _completion_cfg(conn, task) -> dict:
    """类别销项配置：steps 是 [{role,kind}]，score 是否必评。"""
    cfg = (_cat_config(conn, task["category_id"])
           .get("completion") or {})
    return {
        "steps": cfg.get("steps") or [],
        "score": bool(cfg.get("score")),
    }


def _insert_steps(conn, task_id, stage, report_id, round_,
                  pairs, kind, start_no=1, dept_id=None):
    """落一轮步骤：approve 第一步 active 其余 pending；
    read 全部 active（不卡流程，阅后即 read）。dept_id 标识
    所属部门线（S7），任务级步骤为空。"""
    for i, (role, person) in enumerate(pairs, start=start_no):
        status = (
            "active"
            if kind == "read" or i == start_no
            else "pending"
        )
        conn.execute(
            text(
                "INSERT INTO sup_steps (task_id, stage, report_id,"
                " dept_id, round, step_no, role, approver, kind,"
                " status, comment, created_at) VALUES (:t, :s, :rid,"
                " :d, :r, :n, :ro, :a, :k, :st, '', now())"
            ),
            {
                "t": task_id, "s": stage, "rid": report_id,
                "d": dept_id,
                "r": round_, "n": i, "ro": role, "a": person,
                "k": kind, "st": status,
            },
        )


def _finish_report(conn, report_id):
    """填报审批链批完：填报 done；填报状态是"已完成"则该部门线
    标 done，全部责任线完成才开销项环节（S7）。"""
    conn.execute(
        text("UPDATE sup_reports SET status = 'done' WHERE id = :i"),
        {"i": report_id},
    )
    rep = conn.execute(
        text("SELECT * FROM sup_reports WHERE id = :i"),
        {"i": report_id},
    ).mappings().first()
    task = conn.execute(
        text("SELECT * FROM sup_tasks WHERE id = :i"),
        {"i": rep["task_id"]},
    ).mappings().first()
    if rep["report_status"] != "已完成":
        return
    # 该部门线完成——只标这条线，不依赖任务级 stage（别的线
    # 还在落实/填报时任务未必 active，不能把这条线卡住）
    if rep["dept_id"]:
        conn.execute(
            text(
                "UPDATE sup_task_depts SET status = 'done'"
                " WHERE task_id = :t AND dept_id = :d"
            ),
            {"t": rep["task_id"], "d": rep["dept_id"]},
        )
    lines = _resp_lines(_task_lines(conn, rep["task_id"]))
    if task["stage"] != "active" or (
            lines and any(l["status"] != "done" for l in lines)):
        return
    cfg = _completion_cfg(conn, task)
    conn.execute(
        text(
            "UPDATE sup_reports SET comp_cfgs = :c WHERE id = :i"
        ),
        {"c": json.dumps(cfg), "i": report_id},
    )
    approvers, reads, _ = _resolve_steps(task, cfg["steps"])
    round_ = conn.execute(
        text(
            "SELECT COALESCE(MAX(round), 0) + 1 AS r FROM sup_steps"
            " WHERE task_id = :t AND stage = 'completion'"
        ),
        {"t": task["id"]},
    ).scalar()
    _insert_steps(
        conn, task["id"], "completion", report_id, round_,
        approvers, "approve",
    )
    _insert_steps(
        conn, task["id"], "completion", report_id, round_,
        reads, "read", start_no=len(approvers) + 1,
    )
    if not approvers:
        _finish_completion(conn, task["id"], "")


def _finish_completion(conn, task_id, score):
    """销项最后一步批完：评为"未完成"回推进中继续填报；
    其余评分（或类别不评分）归档——不再生成新填报期。"""
    if score == "未完成":
        conn.execute(
            text(
                "UPDATE sup_tasks SET status = '推进中',"
                " score = :s WHERE id = :i"
            ),
            {"s": score, "i": task_id},
        )
        # 回推进中：已完成的部门线重新激活，下周期继续填报
        conn.execute(
            text(
                "UPDATE sup_task_depts SET status = 'active'"
                " WHERE task_id = :i AND status = 'done'"
            ),
            {"i": task_id},
        )
    else:
        conn.execute(
            text(
                "UPDATE sup_tasks SET stage = 'archived',"
                " status = '已完成', score = :s WHERE id = :i"
            ),
            {"s": score or None, "i": task_id},
        )


def _finish_change(conn, change_id: int):
    """变更申请末步批过：新标准/时限落到该部门线（主责任线
    同步任务级冗余字段），申请记 approved。"""
    ch = conn.execute(
        text("SELECT * FROM sup_changes WHERE id = :i"),
        {"i": change_id},
    ).mappings().first()
    conn.execute(
        text(
            "UPDATE sup_changes SET status = 'approved',"
            " decided_at = now() WHERE id = :i"
        ),
        {"i": change_id},
    )
    sets, params = [], {}
    if ch["new_criteria"]:
        sets.append("accept_criteria = :nc")
        params["nc"] = ch["new_criteria"]
    if ch["new_deadline"]:
        sets.append("deadline = :nd")
        params["nd"] = ch["new_deadline"]
    if not sets:
        return
    conn.execute(
        text(
            f"UPDATE sup_task_depts SET {', '.join(sets)}"
            " WHERE task_id = :t AND dept_id = :d"
        ),
        {**params, "t": ch["task_id"], "d": ch["dept_id"]},
    )
    task = conn.execute(
        text("SELECT dept_id FROM sup_tasks WHERE id = :i"),
        {"i": ch["task_id"]},
    ).mappings().first()
    if task and task["dept_id"] == ch["dept_id"]:
        conn.execute(
            text(
                f"UPDATE sup_tasks SET {', '.join(sets)}"
                " WHERE id = :i"
            ),
            {**params, "i": ch["task_id"]},
        )


async def sup_step_act(step_id: int, request: Request):
    """审批一步：{action: approve|reject, comment}。
    approve 推进到下一步，最后一步通过后任务生效；
    reject（须填意见）退回落实人，可改后重新提交开新一轮。"""
    name, err = _require_browser(request)
    if err:
        return err
    body = await request.json()
    action = body.get("action")
    comment = (body.get("comment") or "").strip()
    if action == "reject" and not comment:
        return JSONResponse(
            {"error": "comment required for reject"}, 400
        )
    with engine.begin() as conn:
        step = conn.execute(
            text("SELECT * FROM sup_steps WHERE id = :i"), {"i": step_id}
        ).mappings().first()
        if not step:
            return JSONResponse({"error": "not found"}, 404)
        task = conn.execute(
            text("SELECT * FROM sup_tasks WHERE id = :i"),
            {"i": step["task_id"]},
        ).mappings().first()
        if step["approver"] != name:
            return JSONResponse(
                {"error": "not the current approver"}, 403
            )
        if step["status"] != "active":
            return JSONResponse(
                {"error": "step not awaiting action"}, 409
            )
        if step["kind"] == "read":
            # 查阅步骤：只能标记已阅，不卡流程
            if action != "read":
                return JSONResponse(
                    {"error": "read step accepts action 'read' only"},
                    400,
                )
            conn.execute(
                text(
                    "UPDATE sup_steps SET status = 'read',"
                    " acted_at = now() WHERE id = :i"
                ),
                {"i": step_id},
            )
            return {"ok": True}
        if action == "approve":
            score = (body.get("score") or "").strip()
            if step["stage"] == "completion":
                # 销项审批：类别配置了评分则必须给档；
                # 这步是不是最后一步决定要不要立刻要分
                nxt_exists = conn.execute(
                    text(
                        "SELECT 1 FROM sup_steps WHERE task_id = :t"
                        " AND stage = 'completion' AND round = :r"
                        " AND step_no > :n AND kind = 'approve'"
                        " AND status = 'pending'"
                    ),
                    {
                        "t": step["task_id"], "r": step["round"],
                        "n": step["step_no"],
                    },
                ).first()
                # 评分开关按开销项时的快照读——在途不随配置改动
                snap = conn.execute(
                    text(
                        "SELECT comp_cfgs FROM sup_reports"
                        " WHERE id = :i"
                    ),
                    {"i": step["report_id"]},
                ).scalar()
                cfg = (
                    json.loads(snap) if snap
                    else _completion_cfg(conn, task)
                )
                if score and not cfg["score"]:
                    return JSONResponse(
                        {"error": "score not enabled "
                                  "for this category"}, 400,
                    )
                if not cfg["score"] or nxt_exists:
                    score = ""
                elif score not in ("优秀", "良好", "合格", "未完成"):
                    return JSONResponse(
                        {"error": "score required: "
                                  "优秀/良好/合格/未完成"},
                        400,
                    )
            else:
                score = ""
            conn.execute(
                text(
                    "UPDATE sup_steps SET status = 'approved',"
                    " comment = :c, acted_at = now() WHERE id = :i"
                ),
                {"c": comment, "i": step_id},
            )
            # 主要负责人在落实链批时可指定不纳入督办（默认
            # 纳入；仍可填报，只是不进统计）。同人合并步时
            # 按实际审批人==主要负责人识别
            if (step["stage"] == "accept"
                    and (step["role"] == "principal"
                         or step["approver"] == task["principal"])
                    and body.get("included") is False):
                conn.execute(
                    text(
                        "UPDATE sup_tasks SET included = false"
                        " WHERE id = :i"
                    ),
                    {"i": step["task_id"]},
                )
            nxt = conn.execute(
                text(
                    "UPDATE sup_steps SET status = 'active'"
                    " WHERE task_id = :t AND stage = :s"
                    " AND report_id IS NOT DISTINCT FROM :rid"
                    " AND round = :r AND step_no = :n"
                    " AND status = 'pending' AND kind = 'approve'"
                    " AND dept_id IS NOT DISTINCT FROM :d"
                ),
                {
                    "t": step["task_id"], "s": step["stage"],
                    "rid": step["report_id"],
                    "r": step["round"], "n": step["step_no"] + 1,
                    "d": step["dept_id"],
                },
            )
            if nxt.rowcount == 0:
                # 最后一步批完：按环节推进主体状态
                if step["stage"] == "accept":
                    if step["dept_id"]:
                        conn.execute(
                            text(
                                "UPDATE sup_task_depts"
                                " SET status = 'active'"
                                " WHERE task_id = :t AND dept_id = :d"
                            ),
                            {"t": step["task_id"],
                             "d": step["dept_id"]},
                        )
                        _refresh_task_stage(conn, step["task_id"])
                    else:
                        conn.execute(
                            text(
                                "UPDATE sup_tasks SET stage = 'active'"
                                " WHERE id = :i"
                            ),
                            {"i": step["task_id"]},
                        )
                elif step["stage"] == "report" and step["report_id"]:
                    _finish_report(conn, step["report_id"])
                elif step["stage"] == "completion":
                    _finish_completion(conn, step["task_id"], score)
                elif step["stage"] == "change" and step["report_id"]:
                    _finish_change(conn, step["report_id"])
                elif step["stage"] == "assess" and step["report_id"]:
                    conn.execute(
                        text(
                            "UPDATE sup_assessments"
                            " SET status = 'archived',"
                            " decided_at = now() WHERE id = :i"
                        ),
                        {"i": step["report_id"]},
                    )
        elif action == "reject":
            conn.execute(
                text(
                    "UPDATE sup_steps SET status = 'rejected',"
                    " comment = :c, acted_at = now() WHERE id = :i"
                ),
                {"c": comment, "i": step_id},
            )
            # 退回：回到该环节该部门线的提交人手里，不影响其他线
            if step["stage"] == "accept":
                if step["dept_id"]:
                    conn.execute(
                        text(
                            "UPDATE sup_task_depts SET status = 'fill'"
                            " WHERE task_id = :t AND dept_id = :d"
                        ),
                        {"t": step["task_id"], "d": step["dept_id"]},
                    )
                    _refresh_task_stage(conn, step["task_id"])
                else:
                    conn.execute(
                        text(
                            "UPDATE sup_tasks SET stage = 'accept_fill'"
                            " WHERE id = :i"
                        ),
                        {"i": step["task_id"]},
                    )
            elif step["stage"] in ("report", "completion") \
                    and step["report_id"]:
                conn.execute(
                    text(
                        "UPDATE sup_reports SET status = 'open'"
                        " WHERE id = :i"
                    ),
                    {"i": step["report_id"]},
                )
                # 退回作废同轮剩余 pending 步——否则 generation 的
                # "有 pending 销项不生成"检查会让任务永远不出新期
                conn.execute(
                    text(
                        "UPDATE sup_steps SET status = 'voided'"
                        " WHERE task_id = :t AND stage = :s"
                        " AND report_id = :r AND round = :d"
                        " AND status = 'pending'"
                    ),
                    {
                        "t": step["task_id"], "s": step["stage"],
                        "r": step["report_id"], "d": step["round"],
                    },
                )
            elif step["stage"] == "change" and step["report_id"]:
                conn.execute(
                    text(
                        "UPDATE sup_changes SET status = 'rejected',"
                        " decided_at = now() WHERE id = :i"
                    ),
                    {"i": step["report_id"]},
                )
                # 与填报/销项退回一致：作废同轮剩余 pending 步
                conn.execute(
                    text(
                        "UPDATE sup_steps SET status = 'voided'"
                        " WHERE task_id = :t AND stage = 'change'"
                        " AND report_id = :r AND round = :d"
                        " AND status = 'pending'"
                    ),
                    {
                        "t": step["task_id"], "r": step["report_id"],
                        "d": step["round"],
                    },
                )
            elif step["stage"] == "assess" and step["report_id"]:
                conn.execute(
                    text(
                        "UPDATE sup_assessments"
                        " SET status = 'rejected',"
                        " decided_at = now() WHERE id = :i"
                    ),
                    {"i": step["report_id"]},
                )
        else:
            return JSONResponse({"error": "unknown action"}, 400)
    return {"ok": True}


def _my_todos(name: str) -> list[dict]:
    """我的待办清单：待落实 + 待填报 + 待审批/待阅步骤。"""
    dept_admin_of = _my_admin_depts(name)
    with engine.connect() as conn:
        fills = conn.execute(
            text(
                "SELECT t.id, t.title, t.code, d.dept_id"
                " FROM sup_task_depts d"
                " JOIN sup_tasks t ON t.id = d.task_id"
                " WHERE d.kind = 'resp' AND d.status = 'fill'"
                " AND (d.dept_admin = :u OR d.dept_id = ANY(:ids))"
            ),
            {"u": name, "ids": list(dept_admin_of)},
        ).mappings().all()
        steps = conn.execute(
            text(
                "SELECT s.*, t.title, t.code FROM sup_steps s"
                " JOIN sup_tasks t ON t.id = s.task_id"
                " WHERE s.approver = :u AND s.status = 'active'"
                " AND s.round = ("
                "   SELECT MAX(round) FROM sup_steps s2"
                "   WHERE s2.task_id = s.task_id AND s2.stage = s.stage"
                "   AND s2.report_id IS NOT DISTINCT FROM s.report_id"
                "   AND s2.dept_id IS NOT DISTINCT FROM s.dept_id"
                " ) ORDER BY s.id"
            ),
            {"u": name},
        ).mappings().all()
        # 待填报：我是该部门线执行人且本期 open 的填报
        reports = conn.execute(
            text(
                "SELECT r.*, t.title, t.code FROM sup_reports r"
                " JOIN sup_tasks t ON t.id = r.task_id"
                " JOIN sup_task_depts d ON d.task_id = r.task_id"
                " AND d.dept_id = r.dept_id"
                " WHERE d.executor = :u AND r.status = 'open'"
                " ORDER BY r.id"
            ),
            {"u": name},
        ).mappings().all()
    todos = [
        {
            "kind": "accept_fill",
            "task_id": t["id"], "title": t["title"], "code": t["code"],
            "dept_id": t["dept_id"],
        }
        for t in fills
    ] + [
        {
            "kind": "report_fill",
            "task_id": r["task_id"], "title": r["title"],
            "code": r["code"], "report_id": r["id"],
            "period_end": r["period_end"], "late": r["late"],
            "dept_id": r["dept_id"],
        }
        for r in reports
    ] + [
        {
            "kind": (
                "read" if s["kind"] == "read" else
                "accept_approve" if s["stage"] == "accept" else
                "completion_approve" if s["stage"] == "completion" else
                "change_approve" if s["stage"] == "change" else
                "assess_approve" if s["stage"] == "assess"
                else "report_approve"
            ),
            "task_id": s["task_id"], "title": s["title"],
            "code": s["code"], "step_id": s["id"], "role": s["role"],
            "stage": s["stage"], "dept_id": s["dept_id"],
        }
        for s in steps
    ]
    # 销项末步且开评分的待办标 score_required——批量通过
    # 会 400，前端不给勾选（连接已随 with 归还，这里单开）
    if any(td.get("kind") == "completion_approve" for td in todos):
        with engine.connect() as conn2:
            for td in todos:
                if td.get("kind") != "completion_approve":
                    continue
                st = next(x for x in steps
                          if x["id"] == td["step_id"])
                snap = conn2.execute(
                    text(
                        "SELECT comp_cfgs FROM sup_reports"
                        " WHERE id = :i"),
                    {"i": st["report_id"]},
                ).scalar()
                later = conn2.execute(
                    text(
                        "SELECT 1 FROM sup_steps WHERE task_id = :t"
                        " AND stage = 'completion'"
                        " AND report_id IS NOT DISTINCT FROM :r"
                        " AND round = :ro AND kind = 'approve'"
                        " AND step_no > :n"
                        " AND status IN ('pending', 'active')"),
                    {"t": st["task_id"], "r": st["report_id"],
                     "ro": st["round"], "n": st["step_no"]},
                ).first()
                td["score_required"] = bool(
                    (json.loads(snap) if snap else {}).get("score")
                ) and not later
    # S15：未知晓的最新要求挂专责待办（点"知晓"即消）
    if _is_inspector(name):
        with engine.connect() as conn:
            dirs = conn.execute(
                text(
                    "SELECT d.*, t.title, t.code FROM sup_directives d"
                    " JOIN sup_tasks t ON t.id = d.task_id"
                    " WHERE d.acked_at IS NULL ORDER BY d.id"
                )
            ).mappings().all()
        todos += [
            {
                "kind": "directive", "task_id": d["task_id"],
                "title": d["title"], "code": d["code"],
                "directive_id": d["id"], "author": d["author"],
                "text": d["text"],
            }
            for d in dirs
        ]
    return todos


def sup_todos(request: Request):
    """我的待办：待我落实的任务 + 当前轮到我审批的步骤。"""
    name, err = _require_user(request)
    if err:
        return err
    return {"todos": _my_todos(name)}



# ---------- S13：顶部总览数字 ----------


def _safe_date(v):
    try:
        return datetime.date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def sup_stats(request: Request):
    """顶部数字（S13）：当前用户可见范围统计，未纳入督办
    （included=false）一律不计。计数由后端算，筛选 id 集返回
    给前端做点击过滤；各启用类别给本期上报率。"""
    name, err = _require_user(request)
    if err:
        return err
    today = datetime.date.today()
    week_start = today - datetime.timedelta(days=today.weekday())
    week_end = week_start + datetime.timedelta(days=6)
    month_end = today.replace(day=_cal.monthrange(
        today.year, today.month)[1])
    inspectors = _inspectors()
    dept_admin_of = _my_dept_roles(name)
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT * FROM sup_tasks WHERE included")
        ).mappings().all()
        line_rows = conn.execute(
            text(
                "SELECT task_id, dept_id, kind, executor, dept_admin,"
                " dept_head, lead_leader FROM sup_task_depts"
            )
        ).mappings().all()
        reps = conn.execute(
            text(
                "SELECT task_id, dept_id, status, period_kind,"
                " period_start, period_end, submitted_at"
                " FROM sup_reports"
            )
        ).mappings().all()
    involved, line_ppl = {}, {}
    for lr in line_rows:
        involved.setdefault(lr["task_id"], set()).add(lr["dept_id"])
        line_ppl.setdefault(lr["task_id"], set()).update(
            _line_people(lr))
    vis = {
        r["id"] for r in rows
        if _task_visible(r, name, inspectors, dept_admin_of,
                         involved.get(r["id"]), line_ppl.get(r["id"]))
    }
    active = due_week = due_month = overdue = 0
    for r in rows:
        if r["id"] not in vis or r["stage"] == "archived":
            continue
        active += 1
        dl = _safe_date(r["deadline"])
        if not dl:
            continue
        if dl < today:
            overdue += 1
        else:
            if dl <= week_end:
                due_week += 1
            # 到期（本月）：含本周，只排超期（不与 overdue 重复计）
            if dl <= month_end:
                due_month += 1
    # 本周应办（已报上来 / 应报）：本期截止日落本周的非
    # import 填报；period_end 一律 ISO 日期，季度类别也认
    due_ids = set()
    due_total = due_reported = 0
    for rp in reps:
        if rp["task_id"] not in vis or rp["period_kind"] == "import":
            continue
        pe = _safe_date(rp["period_end"])
        if not pe or not (week_start <= pe <= week_end):
            continue
        due_total += 1
        if rp["status"] in ("flow", "done") or rp["submitted_at"]:
            due_reported += 1
        else:
            due_ids.add(rp["task_id"])
    # 待办/待阅：与 sup_todos 同一口径（不计 included=false 任务）
    todos = _my_todos(name)
    todo_ids, read_ids = set(), set()
    for td in todos:
        if td["task_id"] not in vis:
            continue
        (read_ids if td["kind"] == "read" else todo_ids).add(
            td["task_id"])
    # 本期上报率：各责任线最新一期填报（非 import），
    # 已提交(flow/done)/全部
    latest, rates = {}, {}
    for rp in reps:
        if rp["task_id"] not in vis or rp["period_kind"] == "import":
            continue
        k = (rp["task_id"], rp["dept_id"])
        if k not in latest or rp["period_start"] > latest[k][0]:
            latest[k] = (rp["period_start"], rp["status"],
                         rp["task_id"])
    cat_of = {r["id"]: r["category_id"] for r in rows}
    for _k, (_ps, st, tid) in latest.items():
        c = rates.setdefault(cat_of.get(tid), [0, 0])
        c[1] += 1
        if st in ("flow", "done"):
            c[0] += 1
    return {
        "counts": {
            "active": active, "due_week": due_week,
            "due_month": due_month, "overdue": overdue,
            "due": due_total, "due_reported": due_reported,
            "todo": len(todo_ids), "read": len(read_ids),
        },
        "ids": {
            "due": sorted(due_ids), "todo": sorted(todo_ids),
            "read": sorted(read_ids),
        },
        "rates": {
            str(k): {"reported": v[0], "total": v[1]}
            for k, v in rates.items() if k is not None
        },
        # 本周/本月边界由服务端给（UTC），前端筛选不猜时区
        "bounds": {
            "today": today.isoformat(),
            "week_end": week_end.isoformat(),
            "month_end": month_end.isoformat(),
        },
    }


def sup_charts(request: Request):
    """图表区数据（S14）：当前用户可见范围、未纳入督办不计。
    部门承办数/办结率、类别占比、近 12 周应办结/按时办结趋势、
    本月到期日历。"""
    name, err = _require_user(request)
    if err:
        return err
    today = datetime.date.today()
    inspectors = _inspectors()
    dept_admin_of = _my_dept_roles(name)
    month_start = today.replace(day=1)
    month_end = today.replace(day=_cal.monthrange(
        today.year, today.month)[1])
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT * FROM sup_tasks WHERE included")
        ).mappings().all()
        line_rows = conn.execute(
            text(
                "SELECT task_id, dept_id, kind, executor, dept_admin,"
                " dept_head, lead_leader FROM sup_task_depts"
            )
        ).mappings().all()
        # 办结时刻 = 归档触发的最后事件：最后一条已批步骤的
        # acted_at 或最后一次填报提交（销项链为空时归档跟随
        # 填报批完/提交发生，无独立时间戳列）。被退回（评分
        # 未完成）的已批步骤不算——届时任务已非归档也进不了
        # archived 判定，但时刻取全任务最后已批步与归档真实
        # 时刻吻合
        done_steps = conn.execute(
            text(
                "SELECT task_id, MAX(acted_at) AS at"
                " FROM sup_steps WHERE status = 'approved'"
                " GROUP BY task_id"
            )
        ).mappings().all()
        last_sub = conn.execute(
            text(
                "SELECT task_id, MAX(submitted_at) AS at"
                " FROM sup_reports WHERE submitted_at IS NOT NULL"
                " GROUP BY task_id"
            )
        ).mappings().all()
        cats = conn.execute(
            text("SELECT id, name FROM sup_categories")
        ).mappings().all()
    involved, resp_involved, line_ppl = {}, {}, {}
    for lr in line_rows:
        involved.setdefault(lr["task_id"], set()).add(lr["dept_id"])
        if lr["kind"] == "resp":
            resp_involved.setdefault(
                lr["task_id"], set()).add(lr["dept_id"])
        line_ppl.setdefault(lr["task_id"], set()).update(
            _line_people(lr))
    vis = {
        r["id"]: r for r in rows
        if _task_visible(r, name, inspectors, dept_admin_of,
                         involved.get(r["id"]), line_ppl.get(r["id"]))
    }
    dept_stats, cat_stats = {}, {}
    for r in vis.values():
        c = cat_stats.setdefault(r["category_id"], 0)
        cat_stats[r["category_id"]] = c + 1
        # 承办只算责任部门线；配合部门与"责任部门"筛选同口径
        dids = resp_involved.get(r["id"]) or {r["dept_id"]}
        for did in dids:
            d = dept_stats.setdefault(did, {"total": 0, "done": 0})
            d["total"] += 1
            if r["stage"] == "archived":
                d["done"] += 1
    dept_names = {
        d["id"]: d["name"] for d in _org_map()["departments"]
    }
    cat_names = {c["id"]: c["name"] for c in cats}
    # 近 12 周趋势：deadline 落在该周 = 应办结；销项最后一批
    # acted_at 落在该周且 <= deadline = 按时办结
    monday = today - datetime.timedelta(days=today.weekday())
    done_at = {}
    for ds in list(done_steps) + list(last_sub):
        if ds["task_id"] not in vis or not ds["at"]:
            continue
        prev = done_at.get(ds["task_id"])
        done_at[ds["task_id"]] = (
            max(prev, ds["at"]) if prev else ds["at"])
    trend = []
    for i in range(11, -1, -1):
        ws = monday - datetime.timedelta(days=7 * i)
        we = ws + datetime.timedelta(days=6)
        due = done = 0
        for tid, r in vis.items():
            dl = _safe_date(r["deadline"])
            if dl and ws <= dl <= we:
                due += 1
            last = done_at.get(tid)
            # 按时办结只认已归档任务：评分退回的任务虽有已批
            # 销项步但未办结；空销项链的归档取最后事件时刻
            if r["stage"] == "archived" and last and dl:
                try:
                    at_d = datetime.date.fromisoformat(
                        str(last)[:10])
                except ValueError:
                    continue
                if ws <= at_d <= we and at_d <= dl:
                    done += 1
        trend.append({
            "week": ws.isoformat(), "due": due, "done": done})
    # 本月到期日历
    due_days = {}
    for tid, r in vis.items():
        dl = _safe_date(r["deadline"])
        if dl and month_start <= dl <= month_end:
            due_days.setdefault(dl.isoformat(), []).append(tid)
    return {
        "departments": [
            {"dept_id": k, "name": dept_names.get(k, str(k)),
             "total": v["total"], "done": v["done"],
             "rate": round(v["done"] / v["total"] * 100, 1)
             if v["total"] else 0}
            for k, v in sorted(dept_stats.items())
        ],
        "categories": [
            {"category_id": k, "name": cat_names.get(k, str(k)),
             "total": v}
            for k, v in sorted(cat_stats.items())
        ],
        "trend": trend,
        "due_days": [
            {"date": d, "task_ids": ids}
            for d, ids in sorted(due_days.items())
        ],
    }


# ---------- S20：导出 Word 月报和 Excel 台账 ----------

def sup_mreport_export(report_id: int, request: Request):
    """部门月报导出公文 Word：可编辑人（部门角色/专责）。"""
    name, err = _require_user(request)
    if err:
        return err
    with engine.connect() as conn:
        mr = conn.execute(
            text(
                "SELECT m.*, i.month, i.template_id, d.name AS dept_name"
                " FROM sup_mreports m"
                " JOIN sup_mreport_issues i ON i.id = m.issue_id"
                " JOIN departments d ON d.id = m.dept_id"
                " WHERE m.id = :i"
            ),
            {"i": report_id},
        ).mappings().first()
        if not mr:
            return JSONResponse({"error": "not found"}, 404)
        if not (_is_inspector(name)
                or mr["dept_id"] in _my_dept_roles(name)):
            return JSONResponse({"error": "not found"}, 404)
        sections = json.loads(mr["sections"] or "{}")
        tables = json.loads(mr["tables"] or "[]")
        tpl = conn.execute(
            text(
                "SELECT config FROM sup_mreport_templates"
                " WHERE id = :t"
            ),
            {"t": mr["template_id"]},
        ).scalar()
        # 未填章节也按模板顺序占位导出
        names = (json.loads(tpl or "{}").get("sections")
                 or list(sections))
        sections = {n: sections.get(n, "") for n in names}
    from app.xexport import export_mreport_docx
    from fastapi.responses import Response

    data = export_mreport_docx(
        f"{mr['dept_name']}{mr['month']}月报", sections, tables)
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument"
                   ".wordprocessingml.document",
        headers={"content-disposition":
                 f"attachment; filename=mreport-{report_id}.docx"},
    )


def sup_export_tasks(request: Request):
    """专责导某类别台账 Excel（列含分类层级；汇总行直算）。"""
    name, err = _require_inspector(request)
    if err:
        return err
    cat_id = request.query_params.get("category_id")
    if not cat_id:
        return JSONResponse({"error": "category_id required"}, 400)
    with engine.connect() as conn:
        cat = conn.execute(
            text("SELECT * FROM sup_categories WHERE id = :i"),
            {"i": int(cat_id)},
        ).mappings().first()
        if not cat:
            return JSONResponse({"error": "not found"}, 404)
        cfg = json.loads(cat["config"])
        tasks = conn.execute(
            text(
                "SELECT * FROM sup_tasks WHERE category_id = :c"
                " AND included ORDER BY id"
            ),
            {"c": int(cat_id)},
        ).mappings().all()
        recent = conn.execute(
            text(
                "SELECT DISTINCT task_id FROM sup_reports"
                " WHERE submitted_at IS NOT NULL"
                " AND submitted_at::date"
                " >= CURRENT_DATE - INTERVAL '7 days'"
            ),
        ).scalars().all()
        # 责任/配合部门取任务全部部门线（责任线可多部门、
        # 配合线单列）
        line_rows = conn.execute(
            text(
                "SELECT task_id, dept_id, kind FROM sup_task_depts"
                " WHERE task_id = ANY(:ids) ORDER BY id"
            ),
            {"ids": [t["id"] for t in tasks] or [-1]},
        ).mappings().all()
    recent = set(recent)
    dept_names = {d["id"]: d["name"]
                  for d in _org_map()["departments"]}
    line_map = {}
    for lr in line_rows:
        line_map.setdefault(lr["task_id"], {"resp": [],
                                            "assist": []})
        line_map[lr["task_id"]][lr["kind"]].append(
            dept_names.get(lr["dept_id"], ""))
    colmap = {
        "交办时间": "assign_date", "任务内容": "title",
        "完成标准": "accept_criteria", "牵头领导": "lead_leader",
        "完成时限": "deadline", "完成情况": "progress",
        "完成状态": "status", "备注": "remark",
        "下达领导": "issue_leader", "主要负责人": "principal",
        "编号": "code",
    }
    levels = cfg.get("classify_levels") or cfg.get("levels") or []
    level_names = [
        lv["name"] if isinstance(lv, dict) else str(lv)
        for lv in levels
    ]
    columns = cfg.get("columns") or []
    rows = []
    doing = 0
    for t in tasks:
        classify = json.loads(t["classify"] or "[]")
        cvals = [
            str(classify[i]) if i < len(classify) else ""
            for i in range(len(level_names))
        ]
        dept = dept_names.get(t["dept_id"], "")
        lm = line_map.get(t["id"], {"resp": [], "assist": []})
        row = list(cvals)
        for c in columns:
            if c == "责任部门":
                row.append("、".join(lm["resp"]) or dept)
            elif c == "配合部门":
                row.append("、".join(lm["assist"]))
            else:
                row.append(t[colmap.get(c, "title")] or "")
        rows.append(row)
        if t["status"] == "推进中":
            doing += 1
    updated = sum(1 for t in tasks if t["id"] in recent)
    summary = (
        f"{cat['name']}督办任务有 {doing} 项推进中，"
        f"本周更新进度 {updated} 项"
    )
    from app.xexport import export_tasks_xlsx
    from fastapi.responses import Response

    data = export_tasks_xlsx(
        cat["name"], columns, level_names, rows, summary)
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument"
                   ".spreadsheetml.sheet",
        headers={"content-disposition":
                 f"attachment; filename=tasks-{cat_id}.xlsx"},
    )


# ---------- S19：月报生成、修改、提交 ----------

_MR_DEFAULT_TEMPLATE = {
    "sections": ["上月工作开展情况", "本月工作计划",
                 "工作提醒", "存在问题及建议"],
    "tables": [{
        "name": "年度重点工作开展情况表",
        "categories": None,
        "columns": ["任务内容", "牵头领导", "责任部门",
                    "工作进展", "完成时限", "完成状态"],
    }],
}


def _mr_template_cfg(conn, template_id) -> dict:
    row = conn.execute(
        text("SELECT config FROM sup_mreport_templates"
             " WHERE id = :i"),
        {"i": template_id},
    ).mappings().first()
    return json.loads(row["config"]) if row         else _MR_DEFAULT_TEMPLATE


def _mr_dept_tasks(conn, dept_id: int):
    """部门的责任线任务（统计口径：配合线不算"布置"）。"""
    return conn.execute(
        text(
            "SELECT DISTINCT t.* FROM sup_tasks t"
            " JOIN sup_task_depts d ON d.task_id = t.id"
            " WHERE d.dept_id = :d AND d.kind = 'resp'"
            " AND t.stage != 'archived' ORDER BY t.id"
        ),
        {"d": dept_id},
    ).mappings().all()


def _mr_latest_progress(conn, task_id: int, dept_id: int,
                        month: str):
    """该线当月最新已提交进展；没有则取该线最近一次历史提交。"""
    rows = conn.execute(
        text(
            "SELECT progress_note, progress_pct, submitted_at"
            " FROM sup_reports WHERE task_id = :t AND dept_id = :d"
            " AND submitted_at IS NOT NULL ORDER BY id DESC"
        ),
        {"t": task_id, "d": dept_id},
    ).mappings().all()
    if not rows:
        return None
    for r in rows:
        if str(r["submitted_at"])[:7] == month:
            return r
    return rows[0]


def _mr_fill_tables(conn, cfg, dept_id: int, month: str,
                    dept_name: str) -> list:
    """按部门线生成附表行：责任线取该线当月最新填报，配合线
    取该线的配合进展 notes，责任部门列显示真正的责任部门；
    层级列取值任务分类并按父组合并。"""
    lines = conn.execute(
        text(
            "SELECT d.kind AS line_kind, d.notes AS line_notes,"
            " t.* FROM sup_task_depts d"
            " JOIN sup_tasks t ON t.id = d.task_id"
            " WHERE d.dept_id = :d AND t.stage != 'archived'"
            " ORDER BY t.id"
        ),
        {"d": dept_id},
    ).mappings().all()
    resp_names = {}
    for r in conn.execute(
        text(
            "SELECT l.task_id, d.name FROM sup_task_depts l"
            " JOIN departments d ON d.id = l.dept_id"
            " WHERE l.kind = 'resp'"
        ),
    ).all():
        resp_names.setdefault(r.task_id, []).append(r.name)
    # 每个类别的分类层级定义/名称，供附表 "类别"/层级列取值
    cat_lv = {}
    cat_nm = {}
    for l in lines:
        cid = l["category_id"]
        if cid not in cat_lv:
            row = conn.execute(
                text(
                    "SELECT name, config FROM sup_categories"
                    " WHERE id = :i"),
                {"i": cid}).mappings().first()
            if not row:
                cat_lv[cid], cat_nm[cid] = [], ""
                continue
            cc = json.loads(row["config"])
            cat_lv[cid] = [
                lv["name"] if isinstance(lv, dict) else str(lv)
                for lv in (cc.get("levels") or [])
            ]
            cat_nm[cid] = row["name"]
    out = []
    for tbl in cfg.get("tables") or []:
        cats = tbl.get("categories")
        tcols = tbl.get("columns") or []
        rows = []
        group_cols = []
        for l in lines:
            if cats and l["category_id"] not in cats:
                continue
            if l["line_kind"] == "assist":
                notes = l["line_notes"] or []
                cur = [n for n in notes
                       if str(n.get("at") or "")[:7] == month]
                pick = (cur or notes)[-1] if (cur or notes) else None
                note = (pick or {}).get("note") or ""
                resp = "/".join(resp_names.get(l["id"]) or [])
            else:
                prog = _mr_latest_progress(
                    conn, l["id"], dept_id, month)
                note = (prog["progress_note"] if prog else "") or ""
                resp = dept_name
            lv_names = cat_lv.get(l["category_id"], [])
            cvals = json.loads(l["classify"] or "[]")
            rowmap = {
                "任务内容": l["title"],
                "牵头领导": l["lead_leader"] or "",
                "责任部门": resp,
                "工作进展": note,
                "完成时限": l["deadline"] or "",
                "完成状态": l["status"],
                "类别": cat_nm.get(l["category_id"], ""),
            }
            for i, ln in enumerate(lv_names):
                rowmap[ln] = (
                    str(cvals[i]) if i < len(cvals) else "")
                if ln in tcols and ln not in group_cols:
                    group_cols.append(ln)
            rows.append({c: rowmap.get(c, "") for c in tcols})
        # 层级列相邻才能合并——按组值排序行
        if group_cols:
            rows.sort(key=lambda r: tuple(
                str(r.get(g) or "") for g in group_cols))
        out.append({"name": tbl["name"],
                    "columns": tcols,
                    "group_cols": group_cols,
                    "rows": rows})
    return out


def _mr_stats_sentence(conn, dept_id: int, month: str) -> str:
    """"上月工作开展情况"开头统计句：平台按数据直算，不过模型。
    月度会布置 = 当月 assign_date 的责任线任务；年度重点 =
    年度类类别（出厂 NDMB 或名含"年度"）的责任线任务。"""
    tasks = _mr_dept_tasks(conn, dept_id)
    assigned = [t for t in tasks
                if str(t["assign_date"])[:7] == month]
    def _lag(t):
        return bool(t["deadline"]
                    and str(t["deadline"]) < f"{month}-31"
                    and t["status"] not in ("已完成",))
    a = len(assigned)
    a_ok = a - sum(1 for t in assigned if _lag(t))
    cat_map = {
        r.id: (r.name or "", r.code or "") for r in conn.execute(
            text("SELECT id, name, code FROM sup_categories")).all()}
    def _annual(t):
        nm, cd = cat_map.get(t["category_id"], ("", ""))
        return cd == "NDMB" or "年度" in nm
    annual = [t for t in tasks if _annual(t)]
    c = len(annual)
    c_lag = sum(1 for t in annual if _lag(t))
    return (
        f"上月月度会布置{a}项、正常推进{a_ok}项；"
        f"承担年度重点工作{c}项、正常推进{c - c_lag}项、"
        f"滞后{c_lag}项。"
    )


_STATS_RE = re.compile(
    r"^上月月度会布置\d+项、正常推进\d+项；"
    r"承担年度重点工作\d+项、正常推进\d+项、滞后\d+项。\n*")


def _mr_guard_stats(sections, stats: str, first: str | None) -> dict:
    """写 sections 时保住首章统计句：剥掉旧统计句（号码可能
    已变），重拼平台直算句——草稿/保存都不能覆盖。"""
    out = dict(sections)
    if first and first in out:
        body = _STATS_RE.sub("", str(out[first] or ""))
        out[first] = stats + ("\n" + body if body.strip() else "")
    return out


def _mr_issue_ctx(conn, mr):
    """月报行的期次上下文：(month, 模板章节序)。"""
    issue = conn.execute(
        text("SELECT month, template_id FROM sup_mreport_issues"
             " WHERE id = :i"),
        {"i": mr["issue_id"]},
    ).mappings().first()
    cfg = _mr_template_cfg(conn, issue["template_id"])
    return issue["month"], (cfg.get("sections") or [])


def _mr_mine(conn, name: str):
    """我（部门管理员/负责人）可编辑的部门 id 集合。"""
    return _my_dept_roles(name)


def sup_mreport_templates(request: Request):
    """模板列表（识别用户可读——编辑页要按模板渲染）。"""
    name, err = _require_user(request)
    if err:
        return err
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT * FROM sup_mreport_templates ORDER BY id"),
        ).mappings().all()
    return {"templates": [
        {**dict(r), "config": json.loads(r["config"])}
        for r in rows
    ]}


def _mr_cfg_err(cfg):
    """模板 config 校验：sections/tables 必须是 list；table 需
    name+columns。"""
    if (not isinstance(cfg, dict)
            or not isinstance(cfg.get("sections"), list)
            or not isinstance(cfg.get("tables"), list)):
        return "config.sections/tables must be lists"
    for t in cfg["tables"]:
        if (not isinstance(t, dict) or not t.get("name")
                or not isinstance(t.get("columns"), list)
                or not t["columns"]):
            return "each table needs name + columns list"
    return None


async def sup_mreport_template_create(request: Request):
    """专责维护模板。"""
    name, err = _require_inspector(request)
    if err:
        return err
    body = await request.json()
    bad = _mr_cfg_err(body.get("config"))
    if bad:
        return JSONResponse({"error": bad}, 400)
    tname = (body.get("name") or "").strip()
    if not tname:
        return JSONResponse({"error": "name required"}, 400)
    with engine.begin() as conn:
        tid = conn.execute(
            text(
                "INSERT INTO sup_mreport_templates"
                " (name, config, created_by, created_at) VALUES"
                " (:n, :c, :u, now()) RETURNING id"
            ),
            {"n": tname,
             "c": json.dumps(body["config"], ensure_ascii=False),
             "u": name},
        ).scalar()
    return {"ok": True, "id": tid}


async def sup_mreport_template_update(template_id: int,
                                      request: Request):
    """改模板：name/config/enabled 可单独改。"""
    name, err = _require_inspector(request)
    if err:
        return err
    body = await request.json()
    sets, params = [], {"i": template_id}
    if "name" in body:
        tname = (body.get("name") or "").strip()
        if not tname:
            return JSONResponse({"error": "name required"}, 400)
        sets.append("name = :n")
        params["n"] = tname
    if "config" in body:
        bad = _mr_cfg_err(body.get("config"))
        if bad:
            return JSONResponse({"error": bad}, 400)
        sets.append("config = :c")
        params["c"] = json.dumps(body["config"], ensure_ascii=False)
    if "enabled" in body:
        sets.append("enabled = :e")
        params["e"] = bool(body.get("enabled"))
    if not sets:
        return JSONResponse({"error": "nothing to update"}, 400)
    with engine.begin() as conn:
        n = conn.execute(
            text(
                f"UPDATE sup_mreport_templates SET {', '.join(sets)}"
                " WHERE id = :i"
            ),
            params,
        ).rowcount
    if not n:
        return JSONResponse({"error": "not found"}, 404)
    return {"ok": True}


async def sup_mreport_template_delete(template_id: int,
                                      request: Request):
    """删模板：已被期次引用的模板停用而不是删除。"""
    name, err = _require_inspector(request)
    if err:
        return err
    with engine.begin() as conn:
        used = conn.execute(
            text(
                "SELECT 1 FROM sup_mreport_issues"
                " WHERE template_id = :i LIMIT 1"
            ),
            {"i": template_id},
        ).first()
        if used:
            conn.execute(
                text(
                    "UPDATE sup_mreport_templates"
                    " SET enabled = false WHERE id = :i"
                ),
                {"i": template_id},
            )
            return {"ok": True, "disabled": True}
        n = conn.execute(
            text("DELETE FROM sup_mreport_templates WHERE id = :i"),
            {"i": template_id},
        ).rowcount
    if not n:
        return JSONResponse({"error": "not found"}, 404)
    return {"ok": True}


async def sup_mreport_issue_create(request: Request):
    """专责为某月发起一期：每个部门一份，附表自动填 +
    统计句直算写进首章。"""
    name, err = _require_inspector(request)
    if err:
        return err
    body = await request.json()
    month = (body.get("month") or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        return JSONResponse({"error": "month: YYYY-MM"}, 400)
    with engine.begin() as conn:
        tpl = body.get("template_id") or conn.execute(
            text(
                "SELECT id FROM sup_mreport_templates"
                " WHERE enabled ORDER BY id LIMIT 1"
            ),
        ).scalar()
        if not tpl:
            # 无模板时种默认四章+年度重点工作开展情况表
            tpl = conn.execute(
                text(
                    "INSERT INTO sup_mreport_templates"
                    " (name, config, created_by, created_at)"
                    " VALUES ('默认月报模板', :c, :u, now())"
                    " RETURNING id"
                ),
                {"c": json.dumps(_MR_DEFAULT_TEMPLATE,
                                 ensure_ascii=False),
                 "u": name},
            ).scalar()
        cfg = _mr_template_cfg(conn, tpl)
        depts = conn.execute(
            text("SELECT id, name FROM departments ORDER BY id"),
        ).mappings().all()
        try:
            issue = conn.execute(
                text(
                    "INSERT INTO sup_mreport_issues"
                    " (month, template_id, created_by, created_at)"
                    " VALUES (:m, :t, :u, now()) RETURNING id"
                ),
                {"m": month, "t": tpl, "u": name},
            ).scalar()
        except Exception:
            return JSONResponse(
                {"error": "issue for month exists"}, 409)
        for d in depts:
            tables = _mr_fill_tables(
                conn, cfg, d["id"], month, d["name"])
            secs = cfg.get("sections") or []
            sections = {s: "" for s in secs}
            if secs:
                sections[secs[0]] = _mr_stats_sentence(
                    conn, d["id"], month)
            conn.execute(
                text(
                    "INSERT INTO sup_mreports (issue_id, dept_id,"
                    " sections, tables, status, created_at) VALUES"
                    " (:i, :d, :s, :t, 'draft', now())"
                ),
                {"i": issue, "d": d["id"],
                 "s": json.dumps(sections, ensure_ascii=False),
                 "t": json.dumps(tables, ensure_ascii=False)},
            )
    return {"ok": True, "issue_id": issue}


def _mr_editable(request, mr) -> str | None:
    """返回可编辑者用户名或 None：该部门管理员/负责人、专责。"""
    name, _src = _identify(request)
    if not name:
        return None
    if _is_inspector(name):
        return name
    if mr["dept_id"] in _my_dept_roles(name):
        return name
    return None


def sup_mreports_list(request: Request):
    """本期各部门状态：专责全见；部门角色只见本部门。"""
    name, err = _require_user(request)
    if err:
        return err
    month = request.query_params.get("month")
    with engine.connect() as conn:
        sql = (
            "SELECT m.*, i.month, i.template_id, d.name AS dept_name"
            " FROM sup_mreports m"
            " JOIN sup_mreport_issues i ON i.id = m.issue_id"
            " JOIN departments d ON d.id = m.dept_id"
        )
        params = {}
        where = []
        if month:
            where.append("i.month = :m")
            params["m"] = month
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY m.dept_id"
        rows = conn.execute(text(sql), params).mappings().all()
        my_depts = _my_dept_roles(name)
        insp = _is_inspector(name)
        out = [
            dict(r) for r in rows
            if insp or r["dept_id"] in my_depts
        ]
    return {"items": out}


def sup_mreport_detail(report_id: int, request: Request):
    name, err = _require_user(request)
    if err:
        return err
    with engine.connect() as conn:
        mr = conn.execute(
            text(
                "SELECT m.*, i.month, i.template_id,"
                " d.name AS dept_name"
                " FROM sup_mreports m"
                " JOIN sup_mreport_issues i ON i.id = m.issue_id"
                " JOIN departments d ON d.id = m.dept_id"
                " WHERE m.id = :i"
            ),
            {"i": report_id},
        ).mappings().first()
        if not mr:
            return JSONResponse({"error": "not found"}, 404)
        if not (_is_inspector(name)
                or mr["dept_id"] in _my_dept_roles(name)):
            return JSONResponse({"error": "not found"}, 404)
        out = dict(mr)
        out["sections"] = json.loads(mr["sections"] or "{}")
        out["tables"] = json.loads(mr["tables"] or "[]")
        cfg = _mr_template_cfg(conn, mr["template_id"])
        out["section_order"] = cfg.get("sections") or []
        out["stats"] = _mr_stats_sentence(
            conn, mr["dept_id"], mr["month"])
    return out


async def sup_mreport_lock(report_id: int, request: Request):
    """编辑锁：同一时间只一人；别人拿到 409 + 谁在编。"""
    name, err = _require_browser(request)
    if err:
        return err
    with engine.begin() as conn:
        mr = conn.execute(
            text("SELECT * FROM sup_mreports WHERE id = :i"),
            {"i": report_id},
        ).mappings().first()
        if not mr:
            return JSONResponse({"error": "not found"}, 404)
        if not _mr_editable(request, mr):
            return JSONResponse({"error": "not editable"}, 403)
        if mr["editor"] and mr["editor"] != name:
            return JSONResponse(
                {"error": f"{mr['editor']} 正在编辑",
                 "editor": mr["editor"]}, 409)
        conn.execute(
            text(
                "UPDATE sup_mreports SET editor = :u,"
                " editor_at = now() WHERE id = :i"
            ),
            {"u": name, "i": report_id},
        )
    return {"ok": True, "editor": name}


async def sup_mreport_save(report_id: int, request: Request):
    """在线修改正文各章节 + 附表工作进展栏：当前编辑人。"""
    name, err = _require_browser(request)
    if err:
        return err
    body = await request.json()
    sections = body.get("sections")
    tables = body.get("tables")
    if not isinstance(sections, dict)             or not isinstance(tables, list):
        return JSONResponse(
            {"error": "sections dict / tables list required"}, 400)
    with engine.begin() as conn:
        mr = conn.execute(
            text("SELECT * FROM sup_mreports WHERE id = :i"),
            {"i": report_id},
        ).mappings().first()
        if not mr:
            return JSONResponse({"error": "not found"}, 404)
        if not _mr_editable(request, mr):
            return JSONResponse({"error": "not editable"}, 403)
        if mr["editor"] != name:
            return JSONResponse(
                {"error": "not the current editor"}, 409)
        month, secs = _mr_issue_ctx(conn, mr)
        stats = _mr_stats_sentence(conn, mr["dept_id"], month)
        sections = _mr_guard_stats(
            sections, stats, secs[0] if secs else None)
        conn.execute(
            text(
                "UPDATE sup_mreports SET sections = :s,"
                " tables = :t WHERE id = :i"
            ),
            {"s": json.dumps(sections, ensure_ascii=False),
             "t": json.dumps(tables, ensure_ascii=False),
             "i": report_id},
        )
    return {"ok": True}


def _sup_mreport_draft_write(name, report_id, sections):
    """草稿写 sections：返回 None 成功，或 (code, message)。
    部门可编辑者/专责可写；统计句不被覆盖。"""
    with engine.begin() as conn:
        mr = conn.execute(
            text("SELECT * FROM sup_mreports WHERE id = :i"),
            {"i": report_id},
        ).mappings().first()
        if not mr:
            return (-32004, "mreport not found")
        if not (_is_inspector(name)
                or mr["dept_id"] in _my_dept_roles(name)):
            return (-32003, "not editable")
        month, secs = _mr_issue_ctx(conn, mr)
        stats = _mr_stats_sentence(conn, mr["dept_id"], month)
        cur = json.loads(mr["sections"] or "{}")
        cur.update({k: str(v) for k, v in sections.items()})
        cur = _mr_guard_stats(cur, stats, secs[0] if secs else None)
        conn.execute(
            text(
                "UPDATE sup_mreports SET sections = :s WHERE id = :i"
            ),
            {"s": json.dumps(cur, ensure_ascii=False),
             "i": report_id},
        )
    return None


async def sup_mreport_draft(report_id: int, request: Request):
    """智能体起草正文：实例身份=该部门管理员/负责人才可写；
    写 sections（各章文本）。提交仍是页面动作。"""
    name, _src = _identify(request)
    if not name:
        return JSONResponse({"error": "login required"}, 401)
    body = await request.json()
    sections = body.get("sections")
    if not isinstance(sections, dict):
        return JSONResponse(
            {"error": "sections dict required"}, 400)
    err = _sup_mreport_draft_write(name, report_id, sections)
    if err is not None:
        code = {32004: 404, 32003: 403}.get(-err[0], 400)
        return JSONResponse({"error": err[1]}, code)
    return {"ok": True}


async def sup_mreport_submit(report_id: int, request: Request):
    """部门负责人确认提交；专责可退回（body.action=reject）。"""
    name, err = _require_browser(request)
    if err:
        return err
    body = await request.json()
    action = (body.get("action") or "submit").strip()
    with engine.begin() as conn:
        mr = conn.execute(
            text(
                "SELECT m.*, d.id AS did FROM sup_mreports m"
                " JOIN departments d ON d.id = m.dept_id"
                " WHERE m.id = :i"
            ),
            {"i": report_id},
        ).mappings().first()
        if not mr:
            return JSONResponse({"error": "not found"}, 404)
        if action == "reject":
            if not _is_inspector(name):
                return JSONResponse(
                    {"error": "inspectors only"}, 403)
            conn.execute(
                text(
                    "UPDATE sup_mreports SET status = 'rejected',"
                    " editor = NULL, submitted_at = NULL"
                    " WHERE id = :i"
                ),
                {"i": report_id},
            )
            return {"ok": True}
        # 提交 = 部门负责人在页面上确认
        head = conn.execute(
            text(
                "SELECT username FROM dept_roles"
                " WHERE dept_id = :d AND role = 'head'"
            ),
            {"d": mr["dept_id"]},
        ).scalar()
        if name != head and not _is_inspector(name):
            return JSONResponse(
                {"error": "dept head or inspector only"}, 403)
        conn.execute(
            text(
                "UPDATE sup_mreports SET status = 'submitted',"
                " submitted_by = :u, submitted_at = now(),"
                " editor = NULL WHERE id = :i"
            ),
            {"u": name, "i": report_id},
        )
    return {"ok": True}


async def sup_mreport_plan_to_task(report_id: int, request: Request):
    """"本月工作计划"条目转下月任务候选：走 dept 申报源
    （进 S10 申报流程，不直接生效）。专责和该部门可编辑
    的填写人（管理员/负责人）都能转。"""
    name, err = _require_browser(request)
    if err:
        return err
    body = await request.json()
    items = body.get("items")
    if not isinstance(items, list) or not items:
        return JSONResponse({"error": "items required"}, 400)
    with engine.begin() as conn:
        mr = conn.execute(
            text(
                "SELECT m.*, i.month FROM sup_mreports m"
                " JOIN sup_mreport_issues i ON i.id = m.issue_id"
                " WHERE m.id = :i"
            ),
            {"i": report_id},
        ).mappings().first()
        if not mr:
            return JSONResponse({"error": "not found"}, 404)
        if not _mr_editable(request, mr):
            return JSONResponse({"error": "not editable"}, 403)
        # 候选进申报流程：dept 来源类别（未指定则第一个开申报的）
        cat_id = body.get("category_id")
        if cat_id:
            cat = conn.execute(
                text("SELECT * FROM sup_categories WHERE id = :i"),
                {"i": cat_id},
            ).mappings().first()
        else:
            cat = next(
                (c for c in conn.execute(
                    text("SELECT * FROM sup_categories"
                         " WHERE enabled ORDER BY id")
                ).mappings().all()
                 if "dept" in (json.loads(c["config"])
                               .get("sources") or [])),
                None,
            )
        if not cat:
            return JSONResponse(
                {"error": "no dept-source category"}, 400)
        depts = {d["id"]: d
                 for d in _org_map()["departments"]}
        y, m = map(int, mr["month"].split("-"))
        m += 1
        if m > 12:
            y, m = y + 1, 1
        assign = f"{y:04d}-{m:02d}-01"
        creator = next(
            (d["roles"].get("admin") or name
             for d in depts.values() if d["id"] == mr["dept_id"]),
            name)
        created = []
        for title in items:
            t = str(title).strip()
            if not t:
                continue
            _tid, code, _seq = _insert_task_rows(
                conn, cat["id"], cat["code"], depts, {
                    "category_id": cat["id"],
                    "title": t, "assign_date": assign,
                    "dept_id": mr["dept_id"],
                    "deadline": f"{y:04d}-{m:02d}-28",
                    "created_by": creator,
                    "self_declared": True,
                },
                {mr["dept_id"]}, set())
            created.append(code)
    return {"ok": True, "codes": created}


# ---------- S18：相似任务关联 ----------

def _llm_similar(new_text: str, candidates: list[dict]) -> list:
    """模型比对相似任务：返回 [{id, reason}]；任何异常回 []。"""
    url = os.environ.get("DSH_LLM_GATEWAY_URL", "").rstrip("/")
    key = os.environ.get("LITELLM_MASTER_KEY", "")
    model = os.environ.get("DSH_PLATFORM_MODEL", "intranet-chat")
    if not url or not key or not candidates:
        return []
    cand = "\n".join(
        f"{c['id']}|{c['title']}|{c.get('deadline') or ''}"
        for c in candidates)
    try:
        r = httpx.post(
            f"{url}/chat/completions",
            headers={"authorization": f"Bearer {key}"},
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content":
                     "你是任务相似比对员。从新任务和候选清单里找出"
                     "实质相同的任务（同一件事换个说法/换个部门）。"
                     "只回 JSON 数组：[{\"id\":候选id,\"reason\":\"理由\"}]，"
                     "没有就回 []"},
                    {"role": "user", "content":
                     f"新任务：{new_text}\n候选（id|标题|时限）：\n{cand}"},
                ],
                "temperature": 0,
            },
            timeout=30,
        )
        if r.status_code != 200:
            return []
        content = (
            r.json().get("choices") or [{}]
        )[0].get("message", {}).get("content") or ""
        hit = re.search(r"\[.*\]", content, re.S)
        if not hit:
            return []
        out = json.loads(hit.group(0))
        if not isinstance(out, list):
            return []
        valid = {c["id"] for c in candidates}
        return [
            {"id": int(o["id"]), "reason": str(o.get("reason") or "")}
            for o in out
            if isinstance(o, dict) and o.get("id") in valid
        ]
    except Exception:
        return []


def _find_similar(task_id: int, title: str) -> None:
    """新任务入库后比相似（限定在办、最近 100 条控规模），
    命中写 pending 候选待专责确认。模型调用耗时不可控
    （30s 超时），全程不持有建单事务——模型失败/超时
    只是没有候选，任务已落库不受影响。"""
    try:
        with engine.connect() as conn:
            cands = conn.execute(
                text(
                    "SELECT id, title, deadline FROM sup_tasks"
                    " WHERE id != :i AND stage != 'archived'"
                    " ORDER BY id DESC LIMIT 100"
                ),
                {"i": task_id},
            ).mappings().all()
        hits = _llm_similar(title, [dict(c) for c in cands])
        if not hits:
            return
        with engine.begin() as conn:
            for h in hits:
                # 归一化方向（小 id 在前）——与手工绑定同
                # 一对 (a,b) 不会因插入顺序产生重复行
                a, b = sorted((task_id, int(h["id"])))
                conn.execute(
                    text(
                        "INSERT INTO sup_similar"
                        " (task_id, other_id, reason, status,"
                        " origin, created_at) VALUES"
                        " (:t, :o, :r, 'pending', 'model', now())"
                        " ON CONFLICT (task_id, other_id)"
                        " DO NOTHING"
                    ),
                    {"t": a, "o": b, "r": h["reason"]},
                )
    except Exception:
        pass


def _similar_row(conn, task_id: int, other_id: int):
    return conn.execute(
        text(
            "SELECT * FROM sup_similar WHERE"
            " (task_id = :t AND other_id = :o)"
            " OR (task_id = :o AND other_id = :t)"
        ),
        {"t": task_id, "o": other_id},
    ).mappings().first()


def _similar_status(conn, task_id: int, other_id: int,
                    status: str, name: str):
    row = _similar_row(conn, task_id, other_id)
    if not row:
        return JSONResponse({"error": "not found"}, 404)
    conn.execute(
        text("UPDATE sup_similar SET status = :s WHERE id = :i"),
        {"s": status, "i": row["id"]},
    )
    return {"ok": True}


async def sup_similar_act(task_id: int, other_id: int,
                          request: Request):
    """专责确认/解除相似候选；动作 body.action=confirm|dismiss。"""
    name, err = _require_inspector(request)
    if err:
        return err
    body = await request.json()
    action = (body.get("action") or "").strip()
    if action not in ("confirm", "dismiss"):
        return JSONResponse(
            {"error": "action must be confirm|dismiss"}, 400)
    with engine.begin() as conn:
        return _similar_status(
            conn, task_id, other_id,
            "confirmed" if action == "confirm" else "dismissed",
            name)


async def sup_link_create(task_id: int, request: Request):
    """专责手工绑定两条任务。"""
    name, err = _require_inspector(request)
    if err:
        return err
    body = await request.json()
    other = body.get("other_id")
    other_code = (body.get("other_code") or "").strip()
    with engine.begin() as conn:
        if other_code:
            other = conn.execute(
                text("SELECT id FROM sup_tasks WHERE code = :c"),
                {"c": other_code}).scalar()
            if other is None:
                return JSONResponse(
                    {"error": "other not found"}, 404)
        if not isinstance(other, int) or other <= 0:
            return JSONResponse(
                {"error": "other_id invalid"}, 400)
        if other == task_id:
            return JSONResponse(
                {"error": "other_id invalid"}, 400)
        if not conn.execute(
                text("SELECT 1 FROM sup_tasks WHERE id = :i"),
                {"i": other}).first():
            return JSONResponse({"error": "other not found"}, 404)
        a, b = sorted((task_id, other))
        conn.execute(
            text(
                "INSERT INTO sup_similar (task_id, other_id, reason,"
                " status, origin, created_by, created_at) VALUES"
                " (:t, :o, 'manual', 'confirmed', 'manual', :u,"
                " now())"
                " ON CONFLICT (task_id, other_id)"
                " DO UPDATE SET status = 'confirmed'"
            ),
            {"t": a, "o": b, "u": name},
        )
    return {"ok": True}


async def sup_link_delete(task_id: int, other_id: int,
                          request: Request):
    """专责解除绑定。"""
    name, err = _require_inspector(request)
    if err:
        return err
    with engine.begin() as conn:
        conn.execute(
            text(
                "DELETE FROM sup_similar WHERE"
                " (task_id = :t AND other_id = :o)"
                " OR (task_id = :o AND other_id = :t)"
            ),
            {"t": task_id, "o": other_id},
        )
    return {"ok": True}


# ---------- S17：填报质量检测和考核 ----------

def _llm_check(payload_text: str) -> dict | None:
    """平台后端经模型网关做质检判断；任何异常返回 None——
    检测失败不影响提交。"""
    url = os.environ.get("DSH_LLM_GATEWAY_URL", "").rstrip("/")
    key = os.environ.get("LITELLM_MASTER_KEY", "")
    model = os.environ.get("DSH_PLATFORM_MODEL", "intranet-chat")
    if not url or not key:
        return None
    try:
        r = httpx.post(
            f"{url}/chat/completions",
            headers={"authorization": f"Bearer {key}"},
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content":
                     "你是督办填报质检员。只回 JSON："
                     '{"has_issue":true/false,"category":'
                     '"空话套话|进度滞后|回避新要求|无",'
                     '"opinion":"一段诊断意见"}'},
                    {"role": "user", "content": payload_text},
                ],
                "temperature": 0,
            },
            timeout=30,
        )
        if r.status_code != 200:
            return None
        content = (
            r.json().get("choices") or [{}]
        )[0].get("message", {}).get("content") or ""
        hit = re.search(r"\{.*\}", content, re.S)
        if not hit:
            return None
        out = json.loads(hit.group(0))
        return {
            "has_issue": bool(out.get("has_issue")),
            "category": out.get("category"),
            "opinion": str(out.get("opinion") or "")[:2000],
        }
    except Exception:
        return None


def _run_quality_check(conn, task, rep) -> None:
    """组织质检输入并写 sup_report_checks；失败什么都不写。"""
    dirs = conn.execute(
        text(
            "SELECT text FROM sup_directives WHERE task_id = :t"
            " ORDER BY id"
        ),
        {"t": task["id"]},
    ).scalars().all()
    priors = conn.execute(
        text(
            "SELECT period_end, progress_note, progress_pct"
            " FROM sup_reports WHERE task_id = :t AND id < :i"
            " AND submitted_at IS NOT NULL ORDER BY id"
        ),
        {"t": task["id"], "i": rep["id"]},
    ).mappings().all()
    payload = "\n".join(
        [
            f"任务内容：{task['title']}",
            f"完成标准：{task['accept_criteria'] or '-'}",
            f"完成时限：{task['deadline']}",
            "最新要求：" + ("；".join(dirs) if dirs else "-"),
            "历次进展：" + (
                "；".join(
                    f"{p['period_end']}:{p['progress_note']}"
                    f"({p['progress_pct']}%)"
                    for p in priors)
                or "-"),
            f"本次填报：{rep['report_status']}，"
            f"进展：{rep['progress_note']}，"
            f"进度：{rep['progress_pct']}%，"
            f"延期说明：{rep['delay_note'] or '-'}",
        ]
    )
    verdict = _llm_check(payload)
    if verdict is None:
        return
    conn.execute(
        text(
            "INSERT INTO sup_report_checks"
            " (report_id, task_id, has_issue, category, opinion,"
            " created_at) VALUES (:r, :t, :h, :c, :o, now())"
        ),
        {
            "r": rep["id"], "t": task["id"],
            "h": verdict["has_issue"], "c": verdict["category"],
            "o": verdict["opinion"],
        },
    )


def sup_attention(request: Request):
    """需要关注：质检有问题的填报（仅督办专责）。"""
    name, err = _require_inspector(request)
    if err:
        return err
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT c.*, t.title, t.code, r.period_end,"
                " r.progress_note, r.progress_pct FROM"
                " sup_report_checks c"
                " JOIN sup_tasks t ON t.id = c.task_id"
                " JOIN sup_reports r ON r.id = c.report_id"
                " WHERE c.has_issue ORDER BY c.id DESC"
            ),
        ).mappings().all()
    return {"items": [dict(r) for r in rows]}


async def sup_assess_create(task_id: int, request: Request):
    """督办专责发起考核：说明 + 可选佐证文件（base64）。
    类别 assess.steps 为空 → 录入直接归档（预置口径）。"""
    name, err = _require_browser(request)
    if err:
        return err
    if not _is_inspector(name):
        return JSONResponse({"error": "inspectors only"}, 403)
    body = await request.json()
    note = (body.get("note") or "").strip()
    if not note:
        return JSONResponse({"error": "note required"}, 400)
    file_name = (body.get("file_name") or "").strip() or None
    file_data = body.get("file_data") or None
    with engine.begin() as conn:
        task = conn.execute(
            text("SELECT * FROM sup_tasks WHERE id = :i"),
            {"i": task_id},
        ).mappings().first()
        if not task:
            return JSONResponse({"error": "not found"}, 404)
        # 任务级环节：角色解析上下文用第一条责任线（部门角色
        # 落到该线部门；任务级角色本就回落任务）。校验先于
        # INSERT——校验不过不能留下已提交的考核行
        line = next(
            (l for l in _resp_lines(_task_lines(conn, task_id))),
            None,
        )
        if not line:
            return JSONResponse(
                {"error": "no dept line"}, 400)
        cfgs = _stage_step_cfgs(
            _cat_config(conn, task["category_id"]), "assess")
        approve, reads, missing = _resolve_steps(
            _dept_ctx(conn, task, line), cfgs)
        if missing:
            return JSONResponse(
                {"error": "approver roles unresolved: "
                          + ", ".join(missing)},
                400,
            )
        aid = conn.execute(
            text(
                "INSERT INTO sup_assessments (task_id, note,"
                " file_name, file_data, status, created_by,"
                " created_at) VALUES (:t, :n, :fn, :fd, 'flow',"
                " :u, now()) RETURNING id"
            ),
            {"t": task_id, "n": note, "fn": file_name,
             "fd": file_data, "u": name},
        ).scalar()
        _insert_steps(conn, task_id, "assess", aid, 1,
                      approve, "approve")
        _insert_steps(conn, task_id, "assess", aid, 1,
                      reads, "read", start_no=len(approve) + 1)
        if not approve:
            conn.execute(
                text(
                    "UPDATE sup_assessments SET status = 'archived',"
                    " decided_at = now() WHERE id = :i"
                ),
                {"i": aid},
            )
    return {"ok": True, "assessment_id": aid}


def sup_assessment_file(assessment_id: int, request: Request):
    """下载考核佐证文件：任务可见者可取。"""
    name, err = _require_user(request)
    if err:
        return err
    with engine.connect() as conn:
        a = conn.execute(
            text(
                "SELECT * FROM sup_assessments WHERE id = :i"
            ),
            {"i": assessment_id},
        ).mappings().first()
        if not a or not a["file_data"]:
            return JSONResponse({"error": "not found"}, 404)
        task = conn.execute(
            text("SELECT * FROM sup_tasks WHERE id = :i"),
            {"i": a["task_id"]},
        ).mappings().first()
        lines = _task_lines(conn, a["task_id"])
        if not _task_visible(
            task, name, _inspectors(), _my_dept_roles(name),
            {l["dept_id"] for l in lines},
            set().union(*(_line_people(l) for l in lines))
            if lines else None,
        ):
            return JSONResponse({"error": "not found"}, 404)
    fname = urllib.parse.quote(a["file_name"] or "file")
    return Response(
        base64.b64decode(a["file_data"]),
        media_type="application/octet-stream",
        headers={
            "content-disposition":
            f"attachment; filename*=UTF-8''{fname}"},
    )


# ---------- S16：智能体起草进展 ----------

_DRAFT_KEYS = ("report_status", "progress_note",
               "progress_pct", "delay_note")


def _sup_report_draft_write(name, report_id, draft):
    """MCP 草稿写入：返回 None 成功，或 (code, message)。"""
    with engine.begin() as conn:
        rep = conn.execute(
            text("SELECT * FROM sup_reports WHERE id = :i"),
            {"i": report_id},
        ).mappings().first()
        if not rep:
            return (-32004, "report not found")
        line = conn.execute(
            text(
                "SELECT executor FROM sup_task_depts"
                " WHERE task_id = :t AND dept_id = :d"
            ),
            {"t": rep["task_id"], "d": rep["dept_id"]},
        ).mappings().first()
        if not line or line["executor"] != name:
            return (-32003, "only the line executor")
        if rep["status"] != "open":
            return (-32003, "report not open")
        conn.execute(
            text(
                "UPDATE sup_reports SET draft = :d WHERE id = :i"
            ),
            {"d": json.dumps(draft, ensure_ascii=False),
             "i": report_id},
        )
    return None


def _mcp_text(payload):
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(payload, ensure_ascii=False,
                                 default=str),
            }
        ],
        "isError": False,
    }


def _sup_tasks_payload(name):
    """调用者可见任务列表（MCP sup_tasks）——与 REST 列表
    同一口径。"""
    inspectors = _inspectors()
    dept_admin_of = _my_dept_roles(name)
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT * FROM sup_tasks ORDER BY id"),
        ).mappings().all()
        cats = conn.execute(
            text("SELECT id, name FROM sup_categories")
        ).all()
        line_rows = conn.execute(
            text(
                "SELECT task_id, dept_id, kind, executor, dept_admin,"
                " dept_head, lead_leader FROM sup_task_depts"
            )
        ).mappings().all()
    cat_names = {c.id: c.name for c in cats}
    involved: dict[int, set[int]] = {}
    line_ppl: dict[int, set[str]] = {}
    for lr in line_rows:
        involved.setdefault(lr.task_id, set()).add(lr.dept_id)
        line_ppl.setdefault(lr.task_id, set()).update(
            _line_people(lr))
    out = []
    for r in rows:
        if not _task_visible(r, name, inspectors, dept_admin_of,
                             involved.get(r.id),
                             line_ppl.get(r.id)):
            continue
        out.append(_task_out(r, cat_names))
    return {"tasks": out}


def _sup_task_payload(name, task_id):
    with engine.connect() as conn:
        task = conn.execute(
            text("SELECT * FROM sup_tasks WHERE id = :i"),
            {"i": task_id},
        ).mappings().first()
        lines = _task_lines(conn, task_id)
        if not task or not _task_visible(
            task, name, _inspectors(), _my_dept_roles(name),
            {l["dept_id"] for l in lines},
            set().union(*(_line_people(l) for l in lines))
            if lines else None,
        ):
            return None
        reps = conn.execute(
            text(
                "SELECT * FROM sup_reports WHERE task_id = :t"
                " ORDER BY id"
            ),
            {"t": task_id},
        ).mappings().all()
        task = dict(task)
        exec_of = {l["dept_id"]: l["executor"] for l in lines}
        task["assign_date"] = str(task["assign_date"])
        if task.get("deadline") is not None:
            task["deadline"] = str(task["deadline"])
        task["reports"] = [
            {
                "id": r["id"], "dept_id": r["dept_id"],
                "period_kind": r["period_kind"],
                "period_start": r["period_start"],
                "period_end": r["period_end"],
                "status": r["status"], "late": r["late"],
                "report_status": r["report_status"],
                "progress_note": r["progress_note"],
                "progress_pct": r["progress_pct"],
                "delay_note": r["delay_note"],
                "submitted_by": r["submitted_by"],
                "submitted_at": str(r["submitted_at"]),
                # 草稿只给该线执行人本人
                "draft": (
                    r["draft"]
                    if name == (
                        exec_of.get(r["dept_id"])
                        or task["executor"])
                    else None
                ),
            }
            for r in reps
        ]
        return task


# ---------- S15：领导追加最新要求 ----------

DIRECTIVE_ROLES = ("lead_leader", "issue_leader", "principal")


async def sup_directive_create(task_id: int, request: Request):
    """追加最新要求：本人须是任务上的牵头领导/下达领导/主要
    负责人（含部门线的牵头领导）且对该任务有可见权。"""
    name, err = _require_browser(request)
    if err:
        return err
    body = await request.json()
    txt = (body.get("text") or "").strip()
    if not txt:
        return JSONResponse({"error": "text required"}, 400)
    with engine.begin() as conn:
        task = conn.execute(
            text("SELECT * FROM sup_tasks WHERE id = :i"),
            {"i": task_id},
        ).mappings().first()
        if not task:
            return JSONResponse({"error": "not found"}, 404)
        lines = _task_lines(conn, task_id)
        role = next(
            (r for r in DIRECTIVE_ROLES if task[r] == name), None)
        if not role and any(
                l["lead_leader"] == name for l in lines):
            role = "lead_leader"
        visible = _task_visible(
            task, name, _inspectors(), _my_dept_roles(name),
            {l["dept_id"] for l in lines},
            set().union(*(_line_people(l) for l in lines))
            if lines else None,
        )
        if not role or not visible:
            return JSONResponse({"error": "not allowed"}, 403)
        did = conn.execute(
            text(
                "INSERT INTO sup_directives (task_id, author, role,"
                " text, created_at) VALUES (:t, :a, :r, :x, now())"
                " RETURNING id"
            ),
            {"t": task_id, "a": name, "r": role, "x": txt},
        ).scalar()
    return {"ok": True, "id": did}


def sup_directive_ack(directive_id: int, request: Request):
    """督办专责"知晓"：从待办消失，记录留在详情。"""
    name, err = _require_inspector(request)
    if err:
        return err
    with engine.begin() as conn:
        r = conn.execute(
            text(
                "UPDATE sup_directives SET acked_by = :u,"
                " acked_at = now() WHERE id = :i"
                " AND acked_at IS NULL"
            ),
            {"u": name, "i": directive_id},
        )
        if r.rowcount == 0:
            # 已知晓或不存在——重复点击幂等放行；确实不存在
            # 的 id 由下面存在性检查兜底
            exists = conn.execute(
                text(
                    "SELECT 1 FROM sup_directives WHERE id = :i"),
                {"i": directive_id},
            ).first()
            if not exists:
                return JSONResponse({"error": "not found"}, 404)
    return {"ok": True}


# ---------- S11：台账导入（规整→智能体候选→确认入库） ----------
#
# 流程：专责在 sheet 来源类别上上传 Excel → 平台规整
# （xlsx_norm：合并回填/跳标题行/去隐藏列/数字日期/小数百分比）
# 存 normalized → 专责实例里的智能体经插件代理读规整结果、
# 交回候选任务表存 candidates → 专责页面增删改后 confirm
# 才真正建任务（台账已有完成情况补一条 kind='import' 的
# 已完成填报当最近一期进展）。确认前不产生任何任务。


def _import_row(r) -> dict:
    normalized = json.loads(r["normalized"])
    return {
        "id": r["id"], "category_id": r["category_id"],
        "filename": r["filename"], "status": r["status"],
        "kind": "doc" if isinstance(normalized, dict) else "sheet",
        "normalized": normalized,
        "candidates": json.loads(r["candidates"] or "[]"),
        "created_at": r["created_at"],
    }


def _get_import(conn, iid, name):
    return conn.execute(
        text(
            "SELECT * FROM sup_imports WHERE id = :i"
            " AND created_by = :u"
        ),
        {"i": iid, "u": name},
    ).mappings().first()


def _import_user(request: Request):
    """导入读/候选：专责本人，browser 或其实例会话皆可。"""
    name, err = _require_user(request)
    if err:
        return None, err
    if not _is_inspector(name):
        return None, JSONResponse(
            {"error": "inspector only"}, 403)
    return name, None


async def sup_import_create(request: Request):
    """上传台账 Excel（browser 专责）：规整后存 normalized。"""
    name, err = _require_inspector(request)
    if err:
        return err
    form = await request.form()
    f = form.get("file")
    try:
        cat_id = int(form.get("category_id"))
    except (TypeError, ValueError):
        return JSONResponse({"error": "category_id required"}, 400)
    if f is None or not getattr(f, "filename", ""):
        return JSONResponse({"error": "file required"}, 400)
    data = await f.read()
    fname = f.filename
    # sheet=Excel 台账规整；upload=Word/PDF 文件转文本（S12）。
    # 先按扩展名验来源门控，再花成本抽取/规整
    if is_doc_name(fname):
        kind, source = "doc", "upload"
    elif fname.lower().endswith((".doc", ".ppt", ".pptx")):
        return JSONResponse(
            {"error": "unsupported format; upload .docx/.pdf "
                      "or .xlsx"}, 400)
    else:
        kind, source = "sheet", "sheet"
    with engine.begin() as conn:
        cat = conn.execute(
            text(
                "SELECT id, enabled, config FROM sup_categories"
                " WHERE id = :c"
            ),
            {"c": cat_id},
        ).mappings().first()
        if not cat or not cat["enabled"] \
                or source not in (
                    json.loads(cat["config"]).get("sources") or []):
            return JSONResponse(
                {"error": f"{source} source not enabled for "
                          "category"},
                403,
            )
        if kind == "doc":
            try:
                text_body = extract_text(fname, data)
            except NoTextExtracted:
                return JSONResponse(
                    {"error": "file has no extractable text "
                              "(scanned/image-only)"},
                    422,
                )
            except Exception:
                return JSONResponse(
                    {"error": "not a readable document"}, 400)
            normalized = {"kind": "doc", "text": text_body}
        else:
            try:
                sheets = normalize_xlsx(data)
            except Exception:
                return JSONResponse(
                    {"error": "not a readable xlsx"}, 400)
            if not sheets:
                return JSONResponse(
                    {"error": "no usable sheet"}, 400)
            normalized = sheets
        iid = conn.execute(
            text(
                "INSERT INTO sup_imports (category_id, created_by,"
                " filename, normalized, status, created_at)"
                " VALUES (:c, :u, :f, :n, 'pending', now())"
                " RETURNING id"
            ),
            {"c": cat_id, "u": name, "f": fname,
             "n": json.dumps(normalized, ensure_ascii=False)},
        ).scalar()
    out = {"id": iid, "kind": kind}
    if kind == "doc":
        out["text"] = normalized["text"]
    else:
        out["sheets"] = normalized
    return out


def sup_import_list(request: Request):
    """我的导入会话列表（专责；实例同身份可读）。"""
    name, err = _import_user(request)
    if err:
        return err
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT id, category_id, filename, status, created_at"
                " FROM sup_imports WHERE created_by = :u ORDER BY id"
            ),
            {"u": name},
        ).mappings().all()
    return {"imports": [dict(r) for r in rows]}


def sup_import_detail(import_id: int, request: Request):
    """规整结果 + 候选表：专责本人或其实例会话（智能体）可读。"""
    name, err = _import_user(request)
    if err:
        return err
    with engine.connect() as conn:
        r = _get_import(conn, import_id, name)
    if not r:
        return JSONResponse({"error": "not found"}, 404)
    return _import_row(r)


async def sup_import_candidates(import_id: int, request: Request):
    """提交/替换候选任务表：实例会话（智能体读规整结果后提交）
    或专责页面改完直传。"""
    name, err = _import_user(request)
    if err:
        return err
    body = await request.json()
    cands = body.get("candidates")
    if not isinstance(cands, list) \
            or not all(isinstance(c, dict) for c in cands):
        return JSONResponse(
            {"error": "candidates: list of objects required"}, 400)
    with engine.begin() as conn:
        r = _get_import(conn, import_id, name)
        if not r:
            return JSONResponse({"error": "not found"}, 404)
        if r["status"] not in ("pending", "candidates"):
            return JSONResponse(
                {"error": f"import already {r['status']}"}, 409)
        conn.execute(
            text(
                "UPDATE sup_imports SET candidates = :c,"
                " status = 'candidates' WHERE id = :i"
            ),
            {"c": json.dumps(cands, ensure_ascii=False),
             "i": import_id},
        )
    return {"ok": True, "count": len(cands)}


def sup_import_confirm(import_id: int, request: Request):
    """确认入库（browser 专责）：先全量校验（标题/时限/部门名
    可解析），逐条候选建任务建部门线；带 progress 的补一条
    kind='import' 已完成填报当最近一期进展。"""
    name, err = _require_inspector(request)
    if err:
        return err
    org = _org_map()
    depts = {d["id"]: d for d in org["departments"]}
    dept_by_name = {d["name"]: d["id"] for d in org["departments"]}
    today = datetime.date.today().isoformat()
    created = []
    with engine.begin() as conn:
        r = _get_import(conn, import_id, name)
        if not r:
            return JSONResponse({"error": "not found"}, 404)
        if r["status"] == "confirmed":
            return JSONResponse(
                {"error": "already confirmed"}, 409)
        if r["status"] == "discarded":
            return JSONResponse(
                {"error": "already discarded"}, 409)
        cands = json.loads(r["candidates"] or "[]")
        if not cands:
            return JSONResponse({"error": "no candidates"}, 400)
        cat = conn.execute(
            text(
                "SELECT id, code, config FROM sup_categories"
                " WHERE id = :c"
            ),
            {"c": r["category_id"]},
        ).mappings().first()
        cat_cfg = json.loads(cat["config"])
        levels_cfg = cat_cfg.get("levels") or []
        cf_defs = {
            f["key"]: f
            for f in (cat_cfg.get("custom_fields") or [])
        }
        # 先全量校验，任何一条不过关整个不入库
        prepared = []
        for i, cand in enumerate(cands):
            title = (cand.get("title") or "").strip()
            deadline = (cand.get("deadline") or "").strip()
            ids = []
            bad_names = []
            for n in (cand.get("dept_names") or []):
                did = dept_by_name.get(str(n).strip())
                if did is None:
                    bad_names.append(str(n))
                else:
                    ids.append(did)
            assist_ids = []
            for n in (cand.get("assist_names") or []):
                did = dept_by_name.get(str(n).strip())
                if did is None:
                    bad_names.append(str(n))
                elif did not in ids:
                    assist_ids.append(did)
            if bad_names:
                return JSONResponse(
                    {"error": f"candidate #{i + 1}: unknown "
                              "departments: " + ", ".join(bad_names)},
                    400,
                )
            resp_ids = list(dict.fromkeys(ids))
            assist_ids = list(dict.fromkeys(assist_ids))
            if not (title and deadline and resp_ids):
                return JSONResponse(
                    {"error": f"candidate #{i + 1}: "
                              "title/deadline/dept_names required"},
                    400,
                )
            prepared.append(
                (cand, title, deadline, resp_ids, assist_ids))
        for cand, title, deadline, resp_ids, assist_ids in prepared:
            roles = depts[resp_ids[0]]["roles"]

            def _pick(k, default=None):
                v = cand.get(k)
                return str(v).strip() if v not in (None, "") \
                    else default

            classify = [""] * len(levels_cfg)
            for i_, v in enumerate(cand.get("classify") or []):
                if i_ < len(classify):
                    classify[i_] = str(v)
            for i_, lv in enumerate(levels_cfg):
                if lv.get("field") == "dept":
                    classify[i_] = depts[resp_ids[0]]["name"]
            extra = {
                k: v for k, v in (cand.get("extra") or {}).items()
                if k in cf_defs and v not in (None, "")
            }
            fields = {
                "category_id": cat["id"],
                "assign_date": _pick("assign_date", today),
                "title": title,
                "dept_id": resp_ids[0],
                "lead_leader": _pick(
                    "lead_leader", roles.get("leader")),
                "dept_admin": _pick(
                    "dept_admin", roles.get("admin")),
                "dept_head": _pick(
                    "dept_head", roles.get("head")),
                "issue_leader": _pick("issue_leader"),
                "principal": _pick("principal", org["principal"]),
                "executor": _pick("executor"),
                "accept_criteria": _pick("accept_criteria", ""),
                "deadline": deadline,
                # 台账进展只进 import 期 sup_reports；任务
                # progress 列是文本，不塞字典字符串
                "progress": "",
                "status": _pick("status", "推进中"),
                "remark": _pick("remark", ""),
                "created_by": name,
                "accept_steps": json.dumps(
                    _stage_step_cfgs(cat_cfg, "accept")),
                "classify": json.dumps(classify, ensure_ascii=False),
                "extra": json.dumps(extra, ensure_ascii=False),
            }
            task_id, code, _ = _insert_task_rows(
                conn, cat["id"], cat["code"], depts, fields,
                resp_ids, assist_ids)
            # 台账已有的完成情况 → import 期已完成填报
            prog = cand.get("progress")
            if isinstance(prog, dict) and any(
                    v not in (None, "") for v in prog.values()):
                conn.execute(
                    text(
                        "INSERT INTO sup_reports (task_id, dept_id,"
                        " period_kind, period_start, period_end,"
                        " status, late, report_status,"
                        " progress_note, progress_pct, delay_note,"
                        " submitted_by, submitted_at, created_at)"
                        " VALUES (:t, :d, 'import', :ps, :pe,"
                        " 'done', false, :rs, :n, :p, :dn,"
                        " :u, now(), now())"
                    ),
                    {"t": task_id, "d": resp_ids[0],
                     "ps": today, "pe": deadline,
                     "rs": prog.get("report_status") or "推进中",
                     "n": prog.get("progress_note") or "",
                     "p": prog.get("progress_pct"),
                     "dn": prog.get("delay_note") or "",
                     "u": name},
                )
            created.append(
                {"id": task_id, "code": code, "title": title})
        conn.execute(
            text(
                "UPDATE sup_imports SET status = 'confirmed'"
                " WHERE id = :i"
            ),
            {"i": import_id},
        )
    # S18：台账确认入库的任务同样过相似比对（事务外，
    # 模型慢/挂不影响已入库任务）
    for c in created:
        _find_similar(c["id"], c["title"])
    return {"ok": True, "created": created}


def sup_import_discard(import_id: int, request: Request):
    """放弃本次导入：不建任何任务。"""
    name, err = _require_inspector(request)
    if err:
        return err
    with engine.begin() as conn:
        r = _get_import(conn, import_id, name)
        if not r:
            return JSONResponse({"error": "not found"}, 404)
        if r["status"] == "confirmed":
            return JSONResponse(
                {"error": "already confirmed"}, 409)
        conn.execute(
            text(
                "UPDATE sup_imports SET status = 'discarded'"
                " WHERE id = :i"
            ),
            {"i": import_id},
        )
    return {"ok": True}

# ---------- S3：周期填报 ----------
#
# 周期生成由平台定时跑（APScheduler 日任务），不依赖实例在线；
# (task_id, period_start) 唯一约束保证重启/重跑不重复生成。
# 填报审批复用 sup_steps（stage='report'）。

REPORT_FIELDS = (
    "id", "task_id", "dept_id", "period_kind", "period_start",
    "period_end", "status", "late",
    "report_status", "progress_note", "progress_pct", "delay_note",
    "submitted_by", "submitted_at", "created_at",
)


def _report_chain(conn, task, period_kind) -> list[dict]:
    cfg = _cat_config(conn, task["category_id"])
    return _stage_step_cfgs(cfg, "report", period_kind)


def _period_current(kind: str, gen: int, due: int,
                    today: datetime.date) -> tuple[str, str]:
    """当前生效期（period_start, period_end）：最近的已过生成日
    所在那一期。weekly：生成日/截止日都是星期几；monthly：每月
    几号生成、同月几号截止；quarterly：季末月几号生成/截止
    （spec"按季的季度最后一周"）。错过生成日补跑仍得到同一期
    ——幂等靠 (task_id, period_kind, period_start) 唯一约束。"""
    if kind == "monthly":
        last = _cal.monthrange(today.year, today.month)[1]
        g = today.replace(day=min(gen, last))
        if today < g:
            m = today.replace(day=1) - datetime.timedelta(days=1)
            g = m.replace(day=min(gen, _cal.monthrange(m.year,
                                                     m.month)[1]))
        start = g.replace(day=1).isoformat()
        end = g.replace(day=min(
            due, _cal.monthrange(g.year, g.month)[1])).isoformat()
    elif kind == "quarterly":
        q = (today.month - 1) // 3 + 1
        g = datetime.date(today.year, q * 3, 1)
        g = g.replace(day=min(gen, _cal.monthrange(g.year,
                                                 g.month)[1]))
        if today < g:
            q = q - 1 or 4
            y = today.year if q < 4 else today.year - 1
            g = datetime.date(y, q * 3, min(
                gen, _cal.monthrange(y, q * 3)[1]))
        start = f"{g.year}-Q{(g.month - 1) // 3 + 1}"
        end = g.replace(day=min(
            due, _cal.monthrange(g.year, g.month)[1])).isoformat()
    else:  # weekly
        g = today - datetime.timedelta(
            days=(today.isoweekday() - gen) % 7)
        start = g.isoformat()
        end = (g + datetime.timedelta(
            days=(due - gen) % 7 or 7)).isoformat()
    return start, end


def _report_cfg() -> list[dict]:
    """各类别的全部填报周期（生成日/截止日/审批链）。停用只挡
    新建任务，在办任务继续按周期跑直到销项。"""
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT id, config FROM sup_categories")
        ).mappings().all()
    out = []
    for r in rows:
        for p in (json.loads(r["config"]).get("report") or {}) \
                .get("periods") or []:
            if p.get("gen_day") and p.get("due_day"):
                out.append({"id": r["id"], **p})
    return out


def _run_report_cycle(today: datetime.date) -> dict:
    """周期任务本体（日跑）：各类别每个周期给生效任务开本期
    填报——本期生成日已过且还没有本期填报就补上（停机/重启错过
    当天也补）；过了截止日还没提交过的标 late（提交过又被退回
    不算逾期）。重跑/重启都幂等。"""
    created = marked = 0
    with engine.begin() as conn:
        for cfg in _report_cfg():
            kind = cfg.get("period", "weekly")
            start, end = _period_current(
                kind, cfg["gen_day"], cfg["due_day"], today)
            # 每条生效的责任部门线各出一期填报（S7）
            lines = conn.execute(
                text(
                    "SELECT d.task_id, d.dept_id FROM sup_task_depts d"
                    " JOIN sup_tasks t ON t.id = d.task_id"
                    " WHERE t.category_id = :c AND d.kind = 'resp'"
                    " AND d.status = 'active'"
                    " AND NOT EXISTS ("
                    "   SELECT 1 FROM sup_steps s"
                    "   WHERE s.task_id = t.id"
                    "   AND s.stage = 'completion' AND s.kind = 'approve'"
                    "   AND s.status IN ('active', 'pending')"
                    " )"
                ),
                {"c": cfg["id"]},
            ).all()
            for l in lines:
                r = conn.execute(
                    text(
                        "INSERT INTO sup_reports (task_id, dept_id,"
                        " period_kind, period_start, period_end,"
                        " status, step_cfgs, created_at)"
                        " VALUES (:t, :d, :k, :s, :e, 'open', :sc,"
                        " now())"
                        " ON CONFLICT (task_id, dept_id, period_kind,"
                        " period_start) DO NOTHING"
                    ),
                    {
                        "t": l.task_id, "d": l.dept_id,
                        "k": kind, "s": start, "e": end,
                        "sc": json.dumps(cfg.get("steps") or []),
                    },
                )
                created += r.rowcount
        marked = conn.execute(
            text(
                "UPDATE sup_reports SET late = true"
                " WHERE status = 'open' AND period_end < :d"
                " AND submitted_at IS NULL"
            ),
            {"d": today.isoformat()},
        ).rowcount
    return {"generated": created, "marked_late": marked}


async def _cycle_hook(request: Request):
    """测试钩子：拨动时间跑周期（DSH_PLATFORM_TEST_HOOKS 开启才挂，
    且只有浏览器里的平台管理员能调）。线上靠 APScheduler 日任务
    跑同一函数。"""
    _, err = _require_admin(request)
    if err:
        return err
    body = await request.json()
    today = datetime.date.fromisoformat(body["date"])
    return _run_report_cycle(today)


async def _seed_hook(request: Request):
    """测试钩子：重跑出厂类别种子（DSH_PLATFORM_TEST_HOOKS，
    平台管理员）。验证"重复初装不重复不覆盖"用。"""
    _, err = _require_admin(request)
    if err:
        return err
    return {"created": _seed_presets()}


def _report_visible(task, name, inspectors, dept_admin_of,
                    involved=None, people=None) -> bool:
    return _task_visible(task, name, inspectors, dept_admin_of,
                         involved, people)


def _task_involved(conn, task_ids) -> tuple[dict, dict]:
    """task_id → (部门线 id 集, 线上人名集)，用于可见性判断。"""
    if not task_ids:
        return {}, {}
    depts: dict[int, set[int]] = {}
    people: dict[int, set[str]] = {}
    for lr in conn.execute(
        text(
            "SELECT task_id, dept_id, executor, dept_admin,"
            " dept_head, lead_leader FROM sup_task_depts"
            " WHERE task_id = ANY(:ids)"
        ),
        {"ids": list(task_ids)},
    ).mappings().all():
        depts.setdefault(lr["task_id"], set()).add(lr["dept_id"])
        people.setdefault(lr["task_id"], set()).update(
            _line_people(lr))
    return depts, people


def _report_out(r, task) -> dict:
    row = {f: r[f] for f in REPORT_FIELDS}
    row["task_code"] = task["code"] if task else None
    row["task_title"] = task["title"] if task else None
    return row


def sup_reports(request: Request):
    """填报列表：按任务可见范围过滤；可用 task_id/late 过滤。"""
    name, err = _require_user(request)
    if err:
        return err
    inspectors = _inspectors()
    dept_admin_of = _my_dept_roles(name)
    task_id = request.query_params.get("task_id")
    late = request.query_params.get("late")
    sql = (
        "SELECT r.*, t.code, t.title, t.category_id,"
        " t.executor, t.lead_leader, t.issue_leader, t.principal"
        " FROM sup_reports r JOIN sup_tasks t ON t.id = r.task_id"
    )
    cond, params = [], {}
    if task_id:
        cond.append("r.task_id = :t")
        params["t"] = int(task_id)
    if late in ("1", "true"):
        cond.append("r.late = true")
    if cond:
        sql += " WHERE " + " AND ".join(cond)
    sql += " ORDER BY r.id"
    out = []
    with engine.connect() as conn:
        rows = conn.execute(text(sql), params).mappings().all()
        depts, people = _task_involved(
            conn, {r["task_id"] for r in rows})
        for r in rows:
            if _report_visible(
                r, name, inspectors, dept_admin_of,
                depts.get(r["task_id"]), people.get(r["task_id"]),
            ):
                out.append(_report_out(r, r))
    return {"reports": out}


def sup_report_detail(report_id: int, request: Request):
    name, err = _require_user(request)
    if err:
        return err
    with engine.connect() as conn:
        r = conn.execute(
            text("SELECT * FROM sup_reports WHERE id = :i"),
            {"i": report_id},
        ).mappings().first()
        if not r:
            return JSONResponse({"error": "not found"}, 404)
        task = conn.execute(
            text("SELECT * FROM sup_tasks WHERE id = :i"),
            {"i": r["task_id"]},
        ).mappings().first()
        depts, people = _task_involved(conn, {r["task_id"]})
        if not _task_visible(
            task, name, _inspectors(), _my_dept_roles(name),
            depts.get(r["task_id"]), people.get(r["task_id"]),
        ):
            return JSONResponse({"error": "not found"}, 404)
        steps = conn.execute(
            text(
                "SELECT * FROM sup_steps WHERE report_id = :r"
                " AND stage = 'report'"
                " ORDER BY round, step_no"
            ),
            {"r": report_id},
        ).mappings().all()
    return {**_report_out(r, task), "steps": [dict(s) for s in steps]}


async def sup_report_submit(report_id: int, request: Request):
    """执行人填报：完成状态/完成情况/形象进度（延期必填延期情况），
    提交后按类别配置开新一轮审批步骤（退回后回到 open 可重提交）。"""
    name, err = _require_browser(request)
    if err:
        return err
    body = await request.json()
    status = (body.get("report_status") or "").strip()
    note = (body.get("progress_note") or "").strip()
    pct = body.get("progress_pct")
    delay = (body.get("delay_note") or "").strip()
    if not status:
        return JSONResponse({"error": "report_status required"}, 400)
    if status == "延期" and not delay:
        return JSONResponse(
            {"error": "delay_note required when 延期"}, 400
        )
    if pct is not None and pct != "":
        try:
            pct = float(pct)
        except (TypeError, ValueError):
            return JSONResponse(
                {"error": "progress_pct must be a number"}, 400)
    else:
        pct = None
    with engine.begin() as conn:
        r = conn.execute(
            text("SELECT * FROM sup_reports WHERE id = :i"),
            {"i": report_id},
        ).mappings().first()
        if not r:
            return JSONResponse({"error": "not found"}, 404)
        task = conn.execute(
            text("SELECT * FROM sup_tasks WHERE id = :i"),
            {"i": r["task_id"]},
        ).mappings().first()
        line = conn.execute(
            text(
                "SELECT * FROM sup_task_depts"
                " WHERE task_id = :t AND dept_id = :d"
            ),
            {"t": r["task_id"], "d": r["dept_id"]},
        ).mappings().first()
        depts, people = _task_involved(conn, {r["task_id"]})
        if not _task_visible(
            task, name, _inspectors(), _my_dept_roles(name),
            depts.get(r["task_id"]), people.get(r["task_id"]),
        ):
            return JSONResponse({"error": "not found"}, 404)
        if r["status"] != "open":
            return JSONResponse({"error": "report not open"}, 409)
        # 该部门线的执行人才可填（其他部门线只看不填）
        if not line or line["executor"] != name:
            return JSONResponse({"error": "not the executor"}, 403)
        steps_cfg = (
            json.loads(r["step_cfgs"])
            if r["step_cfgs"]
            else _report_chain(conn, task, r["period_kind"])
        )
        approve, reads, missing = _resolve_steps(
            _dept_ctx(conn, task, line), steps_cfg)
        if missing:
            return JSONResponse(
                {"error": "approver roles unresolved: "
                          + ", ".join(missing)},
                400,
            )
        last_round = conn.execute(
            text(
                "SELECT COALESCE(MAX(round), 0) AS r FROM sup_steps"
                " WHERE report_id = :i AND stage = 'report'"
            ),
            {"i": report_id},
        ).scalar()
        new_status = "done" if not approve else "flow"
        # late 只看首次提交是否过截止——按时交过被退回重提不误标；
        # 条件 UPDATE 兜并发重复提交（第二个请求 rowcount=0）
        upd = conn.execute(
            text(
                "UPDATE sup_reports SET report_status = :rs,"
                " progress_note = :n, progress_pct = :p,"
                " delay_note = :d, status = :s,"
                " submitted_by = :u, submitted_at = now(),"
                " draft = NULL,"
                " late = (late OR (submitted_at IS NULL"
                " AND period_end < CURRENT_DATE::text))"
                " WHERE id = :i AND status = 'open'"
            ),
            {
                "rs": status, "n": note, "p": pct, "d": delay,
                "s": new_status, "u": name, "i": report_id,
            },
        )
        if upd.rowcount == 0:
            return JSONResponse({"error": "report not open"}, 409)
        _insert_steps(conn, r["task_id"], "report", report_id,
                      last_round + 1, approve, "approve",
                      dept_id=r["dept_id"])
        _insert_steps(conn, r["task_id"], "report", report_id,
                      last_round + 1, reads, "read",
                      start_no=len(approve) + 1,
                      dept_id=r["dept_id"])
        if not approve:
            # 无审批链直接办结："已完成"照常开销项环节
            _finish_report(conn, report_id)
        _run_quality_check(conn, task, {
            **dict(r), "report_status": status,
            "progress_note": note, "progress_pct": pct,
            "delay_note": delay,
        })
    return {"ok": True, "status": new_status, "steps": len(approve)}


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
        rule_groups_of=_rule_groups,
    )
    app.add_api_route(prefix + "/api/whoami", whoami, methods=["GET"])
    app.add_api_route(prefix + "/oauth_login", oauth_login, methods=["GET"])
    app.add_api_route(
        prefix + "/oauth_callback", oauth_callback, methods=["GET"]
    )
    app.add_api_route(prefix + "/healthz", healthz, methods=["GET"])
    app.add_api_route(prefix + "/plugin-index.json", plugin_index, methods=["GET"])
    # P3 MCP 通道（streamable-http）：实例直连，浏览器用不上
    app.add_api_route(prefix + "/mcp", mcp, methods=["POST"])
    # P2 查询端点：任何已识别身份（browser 或 instance）都可查
    app.add_api_route(prefix + "/api/org", org_overview, methods=["GET"])
    app.add_api_route(
        prefix + "/api/users/{username}/org", user_org, methods=["GET"]
    )
    # P2 管理端点：必须是浏览器里的平台管理员
    app.add_api_route(prefix + "/ops", ops_page, methods=["GET"])
    app.add_api_route(prefix + "/admin", admin_page, methods=["GET"])
    app.add_api_route(prefix + "/admin/org", org_page, methods=["GET"])
    app.add_api_route(
        prefix + "/api/ops/instances", ops_instances, methods=["GET"]
    )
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
    # S1 督办：已识别身份按可见范围查；建任务/部门带出仅督办专责
    app.add_api_route(
        prefix + "/api/supervision/categories",
        sup_categories,
        methods=["GET"],
    )
    # S5 类别配置：专责新建/修改/停用（browser only）
    app.add_api_route(
        prefix + "/api/supervision/categories",
        sup_create_category,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/supervision/categories/{category_id}",
        sup_update_category,
        methods=["PATCH"],
    )
    app.add_api_route(
        prefix + "/api/supervision/me", sup_me, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/supervision/depts", sup_depts, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/supervision/tasks", sup_tasks, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/supervision/tasks",
        sup_create_task,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/supervision/tasks/{task_id}",
        sup_task_detail,
        methods=["GET"],
    )
    # S2 落实生效：待办查询两种身份都可；落实/审批必须 browser
    app.add_api_route(
        prefix + "/api/supervision/todos", sup_todos, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/supervision/stats", sup_stats, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/supervision/charts", sup_charts,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/supervision/tasks/{task_id}/accept",
        sup_accept,
        methods=["POST"],
    )
    # S7 配合部门进展补充（browser only）
    app.add_api_route(
        prefix + "/api/supervision/tasks/{task_id}/changes",
        sup_change_create,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/supervision/tasks/{task_id}/notes",
        sup_dept_note,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/supervision/tasks/{task_id}/directives",
        sup_directive_create,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/supervision/mreports/{report_id}/export",
        sup_mreport_export,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/supervision/export/tasks",
        sup_export_tasks,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/supervision/mreport/templates",
        sup_mreport_templates,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/supervision/mreport/templates",
        sup_mreport_template_create,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/supervision/mreport/templates/{template_id}",
        sup_mreport_template_update,
        methods=["PUT"],
    )
    app.add_api_route(
        prefix + "/api/supervision/mreport/templates/{template_id}",
        sup_mreport_template_delete,
        methods=["DELETE"],
    )
    app.add_api_route(
        prefix + "/api/supervision/mreport/issues",
        sup_mreport_issue_create,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/supervision/mreports",
        sup_mreports_list,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/supervision/mreports/{report_id}",
        sup_mreport_detail,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/supervision/mreports/{report_id}/lock",
        sup_mreport_lock,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/supervision/mreports/{report_id}",
        sup_mreport_save,
        methods=["PUT"],
    )
    app.add_api_route(
        prefix + "/api/supervision/mreports/{report_id}/draft",
        sup_mreport_draft,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/supervision/mreports/{report_id}/submit",
        sup_mreport_submit,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/supervision/mreports/{report_id}/plan-tasks",
        sup_mreport_plan_to_task,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/supervision/tasks/{task_id}/similar/{other_id}",
        sup_similar_act,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/supervision/tasks/{task_id}/links",
        sup_link_create,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/supervision/tasks/{task_id}/links/{other_id}",
        sup_link_delete,
        methods=["DELETE"],
    )
    app.add_api_route(
        prefix + "/api/supervision/attention",
        sup_attention,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/supervision/tasks/{task_id}/assess",
        sup_assess_create,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/supervision/assessments/{assessment_id}/file",
        sup_assessment_file,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/supervision/directives/{directive_id}/ack",
        sup_directive_ack,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/supervision/steps/{step_id}",
        sup_step_act,
        methods=["POST"],
    )
    # S3 周期填报：查询任一身份；提交只认 browser
    app.add_api_route(
        prefix + "/api/supervision/reports",
        sup_reports,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/supervision/reports/{report_id}",
        sup_report_detail,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/supervision/reports/{report_id}/submit",
        sup_report_submit,
        methods=["POST"],
    )
    # S11 台账导入：上传/确认/作废 browser 专责；列表/详情/候选
    # 专责本人或其实例会话（智能体读表交候选）
    app.add_api_route(
        prefix + "/api/supervision/imports",
        sup_import_create,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/supervision/imports",
        sup_import_list,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/supervision/imports/{import_id}",
        sup_import_detail,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/supervision/imports/{import_id}",
        sup_import_candidates,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/supervision/imports/{import_id}/confirm",
        sup_import_confirm,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/supervision/imports/{import_id}/discard",
        sup_import_discard,
        methods=["POST"],
    )
    # 测试钩子：拨动时间跑周期（compose 里 DSH_PLATFORM_TEST_HOOKS=1
    # 才挂；生产不设这个变量就没有该路由）
    if os.environ.get("DSH_PLATFORM_TEST_HOOKS"):
        app.add_api_route(
            prefix + "/api/supervision/_cycle",
            _cycle_hook,
            methods=["POST"],
        )
        app.add_api_route(
            prefix + "/api/supervision/_seed",
            _seed_hook,
            methods=["POST"],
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


@app.on_event("startup")
def _seed_preset_categories():
    """初装/升级启动时补齐出厂类别（S8）。已有同名/同码
    类别一律跳过，不覆盖专责修改。"""
    _seed_presets()


@app.on_event("startup")
def _start_scheduler():
    """周期生成的真实驱动：每天跑一次 _run_report_cycle。
    重启后当天会再跑一次——(task_id, period_start) 唯一约束
    保证不重复、不重生成。"""
    if os.environ.get("DSH_PLATFORM_SCHEDULER", "1") != "1":
        return
    try:
        from apscheduler.schedulers.background import (
            BackgroundScheduler,
        )
    except ImportError:
        return
    sch = BackgroundScheduler()
    sch.add_job(
        lambda: _run_report_cycle(datetime.date.today()),
        "cron",
        hour=0,
        minute=5,
        id="report-cycle",
        replace_existing=True,
    )
    sch.start()
    # 启动即补跑一遍：停机跨过 00:05 的缺口当场补齐
    try:
        _run_report_cycle(datetime.date.today())
    except Exception:
        pass