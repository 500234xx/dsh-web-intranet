"""平台后端：场景服务的宿主与治理方（场景仓库经服务接入

身份只认 JupyterHub 证明过的两种来源：
- browser：浏览器完成 hub OAuth 后拿到的平台会话 cookie；
- instance：实例容器里拿 JUPYTERHUB_API_TOKEN 直接调用，平台用
  该令牌回查 hub /api/user 得到令牌属主——伪造不了别人的名字。
"""

from contextlib import asynccontextmanager
import datetime
import json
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

from app.catalog import CatalogStore, register_catalog_routes
from app.foundation import AuditLog, PlatformAccessStore, ServiceStore, UserStatusStore
from app.foundation_http import register_foundation
from app.mirrors import register_mirrors_routes
from app.library import (
    LIBRARY_MCP_TOOLS,
    LibraryStore,
    handle_library_mcp_call,
    register_library_routes,
)
from app.security import (
    BrowserFrameStore,
    EgressWhitelistStore,
    VaultStore,
    register_security_routes,
)
from app.toolkit_mcp import register_toolkit_mcp_routes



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
    connect_args=(
        {
            "options": "-c lock_timeout=10s"
                       " -c idle_in_transaction_session_timeout=30s"
        }
        if DATABASE_URL.startswith("postgresql")
        else {}
    ),
)

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    _seed_internal_roles()
    yield


app = FastAPI(title="dsh-web platform", lifespan=_lifespan)

audit_store = AuditLog(engine)
service_store = ServiceStore(engine)
user_status_store = UserStatusStore(engine)
access_store = PlatformAccessStore(engine, is_admin_fn=lambda u: _is_admin(u))
catalog_store = CatalogStore(engine)
library_store = LibraryStore(engine)
egress_store = EgressWhitelistStore(engine)
vault_store = VaultStore(engine, os.environ["DSH_PLATFORM_SECRET"])
frame_store = BrowserFrameStore(engine)


def _seen_user(username: str, source: str) -> None:
    """记下访问过的用户（兼作库读写通路的最小用例）。"""
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO seen_users (username, source) VALUES (:u, :s)"
                " ON CONFLICT (username) DO UPDATE SET"
                " source = :s, last_seen = CURRENT_TIMESTAMP"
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


def _user_profile(username: str) -> dict:
    """读取本人 ISC 名录资料（姓名、工号、单位、部门路径、岗位、职务），供身份卡与设置页展示。"""
    from app.foundation import directory_snapshot

    try:
        snap = directory_snapshot(engine)
        for u in snap.get("users") or []:
            if u.get("username") == username:
                return {
                    "display_name": u.get("real_name") or "",
                    "employ_no": u.get("employ_no") or "",
                    "company_name": u.get("company_name") or "",
                    "dept": u.get("dept_path") or "",
                    "position": u.get("position_name") or "",
                    "duty": u.get("duty") or "",
                }
    except Exception:
        pass
    return {
        "display_name": "",
        "employ_no": "",
        "company_name": "",
        "dept": "",
        "position": "",
        "duty": "",
    }


def _display_name(username: str) -> str:
    return _user_profile(username).get("display_name") or ""


def _is_instance_account_disabled(username: str) -> bool:
    if not username:
        return True
    if user_status_store.is_disabled(username):
        return True
    try:
        from app.foundation import directory_snapshot

        snap = directory_snapshot(engine)
        for u in snap.get("users") or []:
            if u.get("username") == username:
                return not bool(u.get("enabled", True))
    except Exception:
        pass
    return False


def whoami(request: Request):
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("token "):
        # 实例侧：令牌属主就是用户名，头部/参数里报谁都不算数
        name = _user_for_token(auth.split(None, 1)[1])
        if not name:
            return JSONResponse({"error": "invalid token"}, status_code=401)
        if _is_instance_account_disabled(name):
            return JSONResponse({"error": "account disabled"}, status_code=401)
        if not access_store.is_platform_access_allowed(name):
            return JSONResponse(
                {
                    "error": "当前账号暂未开通「信通千问」平台使用权限，请联系管理员在运营管理台开通授权",
                    "code": "not_authorized",
                },
                status_code=403,
            )
        _seen_user(name, "instance")
        prof = _user_profile(name)
        return {"username": name, "source": "instance", **prof}
    name = _browser_user(request)
    if name:
        _check_enabled(name)
        _check_platform_access(name)
        _seen_user(name, "browser")
        prof = _user_profile(name)
        return {
            "username": name,
            "source": "browser",
            **prof,
            "is_admin": _is_admin(name),
        }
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
    if not raw:
        return JSONResponse({"error": "bad oauth state"}, status_code=400)
    try:
        saved = signer.loads(raw, max_age=600)
    except (BadSignature, TypeError, ValueError):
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
    if user_status_store.is_disabled(name):
        return JSONResponse({"error": "account disabled"}, status_code=403)
    if os.environ.get("DSH_IDP", "").strip().lower() == "isc":
        from app.foundation import directory_snapshot

        snap = directory_snapshot(engine)
        umap = {u["username"]: u for u in (snap.get("users") or []) if u.get("username")}
        if name in umap and not umap[name].get("enabled", True):
            return JSONResponse({"error": "account disabled"}, status_code=403)
    else:
        directory = _users_directory()
        if directory is not None and not directory.get(name, True):
            return JSONResponse({"error": "account disabled"}, status_code=403)
    if not access_store.is_platform_access_allowed(name):
        accept = (request.headers.get("accept") or "").lower()
        msg = "当前账号暂未开通「信通千问」平台使用权限，请联系管理员在运营管理台开通授权"
        if "text/html" in accept and "application/json" not in accept:
            from fastapi.responses import HTMLResponse

            return HTMLResponse(
                _render_access_denied_html(name, _display_name(name), msg),
                status_code=403,
                headers={"Cache-Control": "no-store"},
            )
        return JSONResponse({"error": msg, "code": "not_authorized"}, status_code=403)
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



# ---------- P3：智能体工具与企业资料库的内置 MCP 通道 ----------

_MCP_TOOLS = [
    {
        "name": "whoami",
        "description": "返回当前调用者的用户名（平台按实例令牌认定，"
        "实例不能冒充别的用户）",
        "inputSchema": {"type": "object", "properties": {}},
    },
    *LIBRARY_MCP_TOOLS,
]
_LIBRARY_TOOL_NAMES = {t["name"] for t in LIBRARY_MCP_TOOLS}


async def mcp(request: Request):
    """平台内置 MCP 服务（streamable-http）：身份核验 + 资料库分块检索与母版读取。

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
    if not name or _is_instance_account_disabled(name):
        return JSONResponse({"error": "invalid token"}, status_code=401)
    if not access_store.is_platform_access_allowed(name):
        return JSONResponse({"error": "platform access not authorized"}, status_code=403)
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
                    "version": "2.0.0",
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
        if tool in _LIBRARY_TOOL_NAMES:
            args = params.get("arguments")
            if not isinstance(args, dict):
                args = {}
            return _result(
                handle_library_mcp_call(
                    library_store,
                    audit_store,
                    name,
                    tool,
                    args,
                    is_admin=False,
                )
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
    if exc.status == 403:
        accept = (request.headers.get("accept") or "").lower()
        if "text/html" in accept and "application/json" not in accept:
            from fastapi.responses import HTMLResponse

            uname = _browser_user(request) or ""
            return HTMLResponse(
                _render_access_denied_html(uname, _display_name(uname) if uname else "", exc.message),
                status_code=403,
                headers={"Cache-Control": "no-store"},
            )
        return JSONResponse({"error": exc.message, "code": "not_authorized"}, status_code=403)
    return JSONResponse({"error": exc.message}, status_code=exc.status)


def _check_enabled(username: str):
    """停用账号的浏览器会话立即失效；查不到状态时按平台故障拒绝
    （不能把 hub 抖动误判成"全员停用"）。"""
    directory = _users_directory()
    if directory is None:
        raise _AuthDenied("cannot verify account status", 503)
    if not directory.get(username, False):
        raise _AuthDenied("account disabled", 401)


def _check_platform_access(username: str):
    """平台准入范围硬拦截：未纳入准入范围的账号拒绝访问任何平台页面与 API（403）。"""
    if not access_store.is_platform_access_allowed(username):
        raise _AuthDenied(
            "当前账号暂未开通「信通千问」平台使用权限，请联系管理员在运营管理台开通授权",
            403,
        )


def _identify(request: Request):
    """返回 (username, source)；未认出时 (None, None)。

    browser 来源会被停用与平台准入检查（抛 _AuthDenied）；instance 来源若已被停用或未获准入同样拒绝。
    """
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("token "):
        name = _user_for_token(auth.split(None, 1)[1])
        if (
            not name
            or _is_instance_account_disabled(name)
            or not access_store.is_platform_access_allowed(name)
        ):
            return (None, None)
        return (name, "instance")
    name = _browser_user(request)
    if name:
        _check_enabled(name)
        _check_platform_access(name)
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
    """平台内部角色以 platform_user_roles（RoleStore）为唯一事实源，
    保证 /ops 设撤管理员与 DSH_PLATFORM_ADMINS 立即生效；仅当库表无记录时回退 Hub。"""
    from app.foundation import RoleStore

    try:
        db_roles = set(RoleStore(engine).roles_of(username))
        if db_roles:
            return db_roles
        # 若表里已有任意管理员配置，则以库表为准（撤销后立即失权）
        if RoleStore(engine).list():
            return set()
    except Exception:
        pass
    user = _hub_user(username)
    if not user:
        return set()
    return set(user.get("roles") or [])


def _is_admin(username: str) -> bool:
    """平台管理员 = RoleStore（platform_user_roles）中拥有 platform-admin 角色。"""
    return HUB_ADMIN_ROLE in _roles_of(username)


def _users_directory() -> dict | None:
    """账号是否还能用。本地认证模式查授权表；ISC 模式直接以 Hub 与 isc_users 为准（避免无效请求 /api-ext/users 刷 404）。"""
    native = {}
    is_isc = os.environ.get("DSH_IDP", "").strip().lower() == "isc"
    if not is_isc:
        r = None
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
    listed = None
    try:
        listed = _hub_get("/users")
    except httpx.HTTPError:
        if not is_isc:
            return native or None
    if listed is not None and listed.status_code == 200:
        for user in listed.json():
            name = user.get("name")
            if name and name not in native:
                native[name] = True
    elif not is_isc:
        return native or None
    try:
        with engine.connect() as conn:
            # 按 update_date 升序覆盖：同 LOGIN_NAME 重建新 USER_ID 时以最新行定启停，
            # 防止历史 is_deleted=1 行永久锁死新账号
            for row in conn.execute(text(
                "SELECT login_name, is_deleted, user_status, update_date"
                " FROM isc_users ORDER BY update_date ASC, is_deleted DESC"
            )):
                ln = (row.login_name or "").strip()
                if not ln:
                    continue
                st = str(row.user_status or "").strip().lower()
                inactive = (int(row.is_deleted or 0) == 1) or st in (
                    "0", "2", "disabled", "inactive", "停用", "冻结"
                )
                native[ln] = not inactive
    except Exception:
        if is_isc and not native:
            return None
    for disabled_u in user_status_store.disabled_usernames():
        native[disabled_u] = False
    return native or None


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


def _render_access_denied_html(username: str, display_name: str = "", message: str = "") -> str:
    import html as _html

    who = _html.escape(f"{display_name}（{username}）" if display_name else username)
    prod = _html.escape(os.environ.get("DSH_PRODUCT_NAME", "信通千问"))
    msg = _html.escape(
        message or f"当前账号暂未开通「{os.environ.get('DSH_PRODUCT_NAME', '信通千问')}」平台使用权限，请联系管理员在运营管理台开通授权"
    )
    who_line = f'当前登录账号为 <span class="who">{who}</span>。<br>' if who else ""
    return f"""<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{prod} · 暂未开通访问权限</title>
<link rel="stylesheet" href="{SERVICE_PATH}/ops-assets/qingheng.css">
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; min-height: 100vh; display: flex;
    align-items: center; justify-content: center;
    font: 14px/1.6 var(--q-font-sans);
    background: var(--q-canvas); color: var(--q-text-1);
  }}
  .card {{
    width: 460px; max-width: calc(100vw - 32px);
    background: var(--q-surface-0); border: 1px solid var(--q-line);
    border-radius: var(--q-r-lg); padding: 32px;
    text-align: center; box-shadow: var(--q-shadow-card);
  }}
  .brand {{
    font-size: 20px; line-height: 28px; font-weight: 600;
    color: var(--q-text-1); margin-bottom: 16px;
  }}
  h1 {{ font-size: 16px; font-weight: 600; margin: 0 0 8px; color: var(--q-text-1); }}
  .desc {{ color: var(--q-text-2); font-size: 13px; margin: 0 0 24px; line-height: 1.65; }}
  .who {{
    display: inline-block; padding: 2px 8px; border-radius: var(--q-r-sm);
    background: var(--q-surface-2); color: var(--q-text-1); font-weight: 500; font-size: 13px;
  }}
  .actions {{ display: flex; gap: 10px; justify-content: center; flex-wrap: wrap; }}
  .btn {{
    display: inline-flex; align-items: center; justify-content: center;
    height: 36px; padding: 0 18px; border-radius: var(--q-r-md);
    font-size: 13px; font-weight: 500; text-decoration: none;
    border: 1px solid var(--q-line-strong); background: var(--q-surface-0); color: var(--q-text-1);
  }}
  .btn.primary {{ background: var(--q-brand); border-color: var(--q-brand); color: var(--q-brand-ink); }}
</style>
</head>
<body class="q-root" data-theme="light">
<div class="card">
  <div class="brand">{prod}</div>
  <h1>暂未开通平台使用权限</h1>
  <p class="desc">{who_line}{msg}</p>
  <div class="actions">
    <a class="btn primary" href="/hub/logout">切换其他账号重新登录</a>
    <a class="btn" href="/hub/oauth_login">重新发起认证</a>
  </div>
</div>
</body>
</html>"""


def _render_forbidden_html(username: str, display_name: str = "") -> str:
    import html as _html

    who = _html.escape(f"{display_name}（{username}）" if display_name else username)
    user_href = f"/user/{urllib.parse.quote(username, safe='')}/" if username else "/hub/home"
    prod = _html.escape(os.environ.get("DSH_PRODUCT_NAME", "信通千问"))
    return f"""<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{prod} · 访问受限</title>
<link rel="stylesheet" href="{SERVICE_PATH}/ops-assets/qingheng.css">
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; min-height: 100vh; display: flex;
    align-items: center; justify-content: center;
    font: 14px/1.6 var(--q-font-sans);
    background: var(--q-canvas); color: var(--q-text-1);
  }}
  .card {{
    width: 440px; max-width: calc(100vw - 32px);
    background: var(--q-surface-0); border: 1px solid var(--q-line);
    border-radius: var(--q-r-lg); padding: 32px;
    text-align: center; box-shadow: var(--q-shadow-card);
  }}
  .brand {{
    font-size: 20px; line-height: 28px; font-weight: 600;
    color: var(--q-text-1); margin-bottom: 16px;
  }}
  h1 {{ font-size: 16px; font-weight: 600; margin: 0 0 8px; color: var(--q-text-1); }}
  .desc {{ color: var(--q-text-2); font-size: 13px; margin: 0 0 24px; line-height: 1.65; }}
  .who {{
    display: inline-block; padding: 2px 8px; border-radius: var(--q-r-sm);
    background: var(--q-surface-2); color: var(--q-text-1); font-weight: 500; font-size: 13px;
  }}
  .actions {{ display: flex; gap: 10px; justify-content: center; flex-wrap: wrap; }}
  .btn {{
    display: inline-flex; align-items: center; justify-content: center;
    height: 36px; padding: 0 18px; border-radius: var(--q-r-md);
    font-size: 13px; font-weight: 500; text-decoration: none;
    border: 1px solid var(--q-line-strong); background: var(--q-surface-0); color: var(--q-text-1);
  }}
  .btn.primary {{ background: var(--q-brand); border-color: var(--q-brand); color: var(--q-brand-ink); }}
</style>
</head>
<body class="q-root" data-theme="light">
<div class="card">
  <div class="brand">{prod}</div>
  <h1>无权访问运营管理台</h1>
  <p class="desc">
    当前登录身份为 <span class="who">{who}</span>。<br>
    运营管理台仅向具备平台管理员权限的账号开放。
  </p>
  <div class="actions">
    <a class="btn primary" href="{user_href}">返回我的工作台</a>
    <a class="btn" href="/hub/logout">切换管理员账号登录</a>
  </div>
</div>
</body>
</html>"""


_OPS_UI_DIR = os.path.realpath(os.path.join(os.path.dirname(__file__), "ops_ui"))


def ops_page(request: Request):
    """运营管理台：账号与实例、能力与授权、网络与凭据、行为审计、模型与网关。"""
    from fastapi.responses import HTMLResponse

    name, source = _identify(request)
    if not name:
        return RedirectResponse(
            f"{SERVICE_PATH}/oauth_login?next={SERVICE_PATH}/ops"
        )
    accept = (request.headers.get("accept") or "").lower()
    wants_json = "application/json" in accept and "text/html" not in accept
    if source != "browser":
        return JSONResponse({"error": "forbidden", "code": "forbidden"}, status_code=403)
    roles = _roles_of(name)
    if "platform-admin" not in roles:
        if wants_json:
            return JSONResponse({"error": "forbidden", "code": "forbidden"}, status_code=403)
        return HTMLResponse(
            _render_forbidden_html(name, _display_name(name)),
            status_code=403,
            headers={"Cache-Control": "no-store"},
        )
    index_path = os.path.join(_OPS_UI_DIR, "index.html")
    with open(index_path, encoding="utf-8") as f:
        html = f.read()
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


def ops_assets(asset_path: str, request: Request):
    """托管运营管理台模块化静态资源（CSS 供受限/等待页共用，JS 模块仅向已登录管理员开放）。"""
    from fastapi.responses import Response

    rel = str(asset_path or "").strip().lstrip("/")
    if not rel or ".." in rel.split("/"):
        return JSONResponse({"error": "not found", "code": "not_found"}, status_code=404)
    full = os.path.realpath(os.path.join(_OPS_UI_DIR, rel))
    if not full.startswith(_OPS_UI_DIR + os.sep) or not os.path.isfile(full):
        return JSONResponse({"error": "not found", "code": "not_found"}, status_code=404)
    ext = os.path.splitext(full)[1].lower()
    if ext == ".js":
        _, err = _require_admin(request)
        if err:
            return err
        media_type = "application/javascript; charset=utf-8"
    elif ext == ".css":
        media_type = "text/css; charset=utf-8"
    else:
        return JSONResponse({"error": "unsupported asset", "code": "bad_asset"}, status_code=404)
    with open(full, "rb") as f:
        content = f.read()
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


GUARDIAN_URL = (
    os.environ.get("DSH_GUARDIAN_URL")
    or os.environ.get("DSH_RUNNER_URL")
    or "http://hub:8091"
).rstrip("/")


def _instance_live_stats() -> dict:
    """经 guardian /stats 采集用户实例容器实时 CPU/内存/PIDs。"""
    try:
        r = httpx.get(
            f"{GUARDIAN_URL}/stats",
            headers={"Authorization": f"Bearer {SERVICE_TOKEN}"},
            timeout=5,
        )
        if r.status_code == 200:
            return r.json().get("stats") or {}
    except Exception:
        pass
    return {}


def ops_instances(request: Request):
    """hub 里的用户实例状态 + 实时容器资源监控。仅平台管理员。"""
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
    live_stats = _instance_live_stats()
    out = []
    for user in r.json():
        uname = user.get("name") or ""
        servers = user.get("servers") or {}
        running = [
            {"url": f"/user/{uname}/" + ("" if sname == "" else sname + "/")}
            for sname, srv in servers.items()
            if srv.get("ready")
        ]
        st = live_stats.get(uname) or {}
        out.append({
            "username": uname,
            "running": bool(running),
            "url": running[0]["url"] if running else "",
            "cpu_pct": st.get("cpu_pct"),
            "mem_mb": st.get("mem_mb"),
            "mem_limit_mb": st.get("mem_limit_mb"),
            "mem_pct": st.get("mem_pct"),
            "pids": st.get("pids"),
            "started_at": st.get("started_at", ""),
        })
    return {"instances": sorted(out, key=lambda x: (not x["running"], x["username"]))}


def root_page(request: Request):
    """服务根路径：直接送去运维门户，不裸 404。"""
    return RedirectResponse(f"{SERVICE_PATH}/ops")


def instance_restart(request: Request):
    """用户自助重启本人实例（工具箱装卸需重启生效项或账户页调用）：
    先完整停掉本人旧实例，再立即发起新实例拉起，前端直落 spawn 进度页。"""
    name, source = _identify(request)
    if not name or source != "browser":
        return JSONResponse({"error": "login required"}, status_code=403)
    qname = urllib.parse.quote(name, safe="")
    user = _hub_user(name)
    if not user:
        return JSONResponse({"error": "no such user"}, status_code=404)
    servers = user.get("servers") or {}
    stopped = []
    for sname in list(servers.keys()):
        del_path = (
            f"/users/{qname}/server"
            if sname in ("", "default")
            else f"/users/{qname}/servers/{urllib.parse.quote(sname, safe='')}"
        )
        try:
            r = _hub_delete(del_path)
        except httpx.HTTPError:
            continue
        if r.status_code in (200, 202, 204):
            stopped.append(sname)
    # 等待旧容器彻底退出后再触发新 spawn，消除 stop_pending 竞态
    deadline = time.time() + 20
    while time.time() < deadline:
        cur = _hub_user(name) or {}
        if not (cur.get("servers") or {}):
            break
        time.sleep(0.5)
    try:
        sp_res = _hub_post(f"/users/{qname}/server")
        if sp_res.status_code in (404, 405):
            _hub_post(f"/users/{qname}/servers/")
    except httpx.HTTPError:
        pass
    audit_store.record(
        name, "instance_stop", "self-restart", {"count": len(stopped)}
    )
    return {"ok": True, "stopped": stopped, "spawn_url": f"/hub/spawn/{qname}"}


def ops_stop_instance(username: str, request: Request):
    """停掉某用户的全部运行实例（强制下线）。仅平台管理员。"""
    name, err = _require_admin(request)
    if err:
        return err
    user = _hub_user(username)
    if not user:
        return JSONResponse({"error": "no such user"}, status_code=404)
    q_user = urllib.parse.quote(username, safe="")
    servers = user.get("servers") or {}
    stopped = []
    for sname in servers:
        del_path = (
            f"/users/{q_user}/server"
            if sname in ("", "default")
            else f"/users/{q_user}/servers/{urllib.parse.quote(sname, safe='')}"
        )
        try:
            r = _hub_delete(del_path)
        except httpx.HTTPError:
            continue
        if r.status_code in (200, 202, 204):
            stopped.append(sname)
    if stopped:
        audit_store.record(
            name, "instance_stop", username, {"count": len(stopped)}
        )
    return {"stopped": stopped}


def ops_start_instance(username: str, request: Request):
    """管理员为指定成员启动/唤醒个人工作台实例。"""
    name, err = _require_admin(request)
    if err:
        return err
    chk = _check_selectable(username)
    if chk is not None:
        return chk
    if not access_store.is_platform_access_allowed(username):
        return JSONResponse(
            {"error": f"账号 {username} 当前未开通平台准入权限，请先加入准入范围或个人白名单"},
            status_code=403,
        )
    q_user = urllib.parse.quote(username, safe="")
    try:
        r = _hub_post(f"/users/{q_user}/server")
        if r.status_code in (404, 405):
            r = _hub_post(f"/users/{q_user}/servers/")
    except httpx.HTTPError:
        return JSONResponse({"error": "无法连接工作台调度服务"}, status_code=503)
    if r.status_code not in (200, 201, 202, 400):
        return JSONResponse({"error": f"启动工作台失败（HTTP {r.status_code}）"}, status_code=502)
    audit_store.record(name, "instance_start", username, {})
    return {"ok": True, "username": username}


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
    checks: list[tuple[str, str | None, bool]] = [
        ("platform", "self", False),
        ("platform-db", None, False),
        ("hub", f"{HUB_API}/", False),
    ]
    from app.foundation import ServiceStore

    for svc in ServiceStore(engine).list():
        checks.append((svc["name"], svc["url"].rstrip("/") + svc["healthz"], False))
    checks.append((
        "model-gateway",
        os.environ.get("DSH_MODEL_GATEWAY_URL", "http://model-gateway:4000")
        .rstrip("/") + "/health/liveliness",
        False,
    ))
    checks.append((
        "verdaccio",
        os.environ.get("DSH_NPM_REGISTRY", "http://verdaccio:4873")
        .rstrip("/") + "/-/verdaccio/data/packages",
        False,
    ))
    checks.append((
        "pypi",
        os.environ.get("DSH_PYPI_PUBLIC_URL", "http://pypi:8080")
        .rstrip("/") + "/healthz",
        False,
    ))
    checks.append((
        "egress-proxy",
        os.environ.get("DSH_EGRESS_PROXY_HEALTH_URL", "http://egress-proxy:3128/healthz"),
        True,
    ))
    checks.append((
        "onlyoffice",
        os.environ.get("DSH_ONLYOFFICE_HEALTH_URL", "http://onlyoffice:80/healthcheck"),
        True,
    ))
    if os.environ.get("DSH_IDP", "").strip().lower() == "isc":
        checks.append((
            "isc",
            os.environ.get("DSH_ISC_BASE", "").rstrip("/") or None,
            False,
        ))

    from concurrent.futures import ThreadPoolExecutor

    services: list[dict | None] = [None] * len(checks)
    http_tasks: list[tuple[int, str, str, bool]] = []
    for idx, (svc, url, is_opt) in enumerate(checks):
        if svc == "platform":
            services[idx] = {"name": svc, "ok": True, "ms": 0, "detail": "self", "optional": False}
        elif svc == "platform-db":
            import time as _time

            start = _time.monotonic()
            try:
                with engine.connect() as conn:
                    conn.execute(text("SELECT 1"))
                services[idx] = {
                    "name": svc, "ok": True,
                    "ms": int((_time.monotonic() - start) * 1000),
                    "detail": 200,
                    "optional": False,
                }
            except Exception as exc:
                services[idx] = {
                    "name": svc, "ok": False,
                    "ms": int((_time.monotonic() - start) * 1000),
                    "detail": str(exc)[:80],
                    "optional": False,
                }
        elif not url:
            services[idx] = {"name": svc, "ok": False, "ms": 0, "detail": "未配置", "optional": is_opt}
        else:
            http_tasks.append((idx, svc, url, is_opt))

    if http_tasks:
        def _run_probe(item: tuple[int, str, str, bool]):
            i, s_name, u_str, opt_flag = item
            probed = _probe(u_str, timeout=1.5 if opt_flag else 3.0)
            return i, {"name": s_name, **probed, "optional": opt_flag}

        with ThreadPoolExecutor(max_workers=min(8, len(http_tasks))) as pool:
            for i, res_item in pool.map(_run_probe, http_tasks):
                services[i] = res_item

    out_services = [s for s in services if s is not None]
    builtin_titles = {
        "platform": "平台治理服务",
        "platform-db": "平台数据库",
        "hub": "工作台调度中心",
        "model-gateway": "大模型网关",
        "verdaccio": "内部能力制品库",
        "pypi": "内网软件源",
        "egress-proxy": "联网受控代理",
        "onlyoffice": "在线协同文档服务",
        "isc": "统一身份认证",
    }
    titles = {
        **builtin_titles,
        **{s["name"]: s.get("title") or "" for s in ServiceStore(engine).list() if s.get("title")},
    }
    for s in out_services:
        s["title"] = titles.get(s["name"], "")
    return {"services": out_services}


# ---- 唯一模型网关运营：员工端收敛为唯一逻辑模型（dsh-default / 信通千问），后台维护主备池与热切换 ----

_LITELLM = os.environ.get(
    "DSH_MODEL_GATEWAY_URL", "http://model-gateway:4000").rstrip("/")
_LITELLM_KEY = os.environ.get("LITELLM_MASTER_KEY", "")


def _tier_defs() -> list:
    try:
        tiers = json.loads(os.environ.get("DSH_MODEL_TIERS") or "[]")
    except ValueError:
        tiers = []
    valid = [t for t in tiers if isinstance(t, dict) and t.get("id")]
    if not valid:
        return [
            {
                "id": "dsh-default",
                "name": "信通千问",
                "default": "intranet-chat",
                "contextWindow": 200000,
            }
        ]
    return valid


def _primary_model_id() -> str:
    defs = _tier_defs()
    for t in defs:
        if t["id"] == "dsh-default":
            return "dsh-default"
    return defs[0]["id"]


def _pool() -> dict:
    """池 = 部署侧 LLM_MODELS 播种 + 运营台加的模型（存平台库）。
    env 是基底不可删；台加的可删（主用/热备引用时拒删）。"""
    pool = {}
    try:
        models = json.loads(os.environ.get("LLM_MODELS") or "[]")
    except ValueError:
        models = []
    from app.foundation import ConfigStore

    try:
        extra = json.loads(
            ConfigStore(engine).get_all().get("model_pool") or "[]")
    except ValueError:
        extra = []
    for m in list(models) + [x for x in extra if isinstance(x, dict)]:
        if isinstance(m, dict) and m.get("id"):
            pool[m["id"]] = m
    return pool


def _tier_map() -> dict:
    from app.foundation import ConfigStore

    try:
        saved = json.loads(
            ConfigStore(engine).get_all().get("model_tiers") or "{}")
    except ValueError:
        saved = {}
    first = next(iter(_pool()), "")
    return {t["id"]: saved.get(t["id"]) or t.get("default") or first
            for t in _tier_defs()}


def _backup_pool_id() -> str:
    from app.foundation import ConfigStore

    val = (ConfigStore(engine).get_all().get("model_backup") or "").strip()
    return val if val in _pool() else ""


def _litellm(method: str, path: str, body=None) -> httpx.Response:
    return httpx.request(
        method, f"{_LITELLM}{path}",
        headers={"Authorization": f"Bearer {_LITELLM_KEY}"},
        json=body, timeout=15)


def _apply_tier(tier_id: str, pool_id: str) -> str | None:
    """逻辑模型重指向池模型：先撤该 model_name 的旧部署再新建，
    避免同名多部署被负载均摊。返回错误串或 None。"""
    m = _pool().get(pool_id)
    if not m:
        return f"模型池里没有 {pool_id}"
    params = {
        "model": f"openai/{m['upstream']}",
        "api_base": m.get("base_url") or "os.environ/LLM_UPSTREAM_BASE_URL",
        "api_key": m.get("api_key") or "os.environ/LLM_UPSTREAM_API_KEY",
    }
    if os.environ.get("LLM_UPSTREAM_EXTRA_HEADERS"):
        params["extra_headers"] = "os.environ/LLM_UPSTREAM_EXTRA_HEADERS"
    try:
        info = _litellm("GET", "/model/info")
        if info.status_code == 200:
            for d in info.json().get("data") or []:
                if d.get("model_name") == tier_id:
                    _litellm("POST", "/model/delete",
                             {"id": (d.get("model_info") or {}).get("id")})
        r = _litellm("POST", "/model/new",
                     {"model_name": tier_id, "litellm_params": params})
        if r.status_code != 200:
            return f"model/new HTTP {r.status_code}: {r.text[:150]}"
    except httpx.HTTPError as exc:
        return str(exc)[:200]
    return None


def _apply_tiers() -> None:
    tmap = _tier_map()
    primary_id = _primary_model_id()
    primary_pool = tmap.get(primary_id) or next(iter(_pool()), "")
    for tier_id, pool_id in tmap.items():
        err = _apply_tier(tier_id, pool_id)
        if err:
            print(f"[model-gateway] {tier_id}→{pool_id} 应用失败: {err}",
                  flush=True)
    if primary_pool and "dsh-default" not in tmap:
        _apply_tier("dsh-default", primary_pool)


def _apply_tiers_with_retry(attempts: int = 12) -> None:
    """启动时网关可能还没就绪，重放到通为止。"""
    for _ in range(attempts):
        try:
            if _litellm("GET", "/health/liveliness").status_code == 200:
                _apply_tiers()
                return
        except httpx.HTTPError:
            pass
        time.sleep(10)


def ops_model_tiers(request: Request):
    name, err = _require_admin(request)
    if err:
        return err
    live = []
    try:
        info = _litellm("GET", "/model/info")
        if info.status_code == 200:
            live = sorted(
                {d.get("model_name") for d in info.json().get("data") or []
                 if d.get("model_name")})
    except httpx.HTTPError:
        pass
    try:
        env_ids = {m["id"] for m in json.loads(
            os.environ.get("LLM_MODELS") or "[]")
            if isinstance(m, dict) and m.get("id")}
    except ValueError:
        env_ids = set()
    tmap = _tier_map()
    primary_id = _primary_model_id()
    return {
        "primary_id": primary_id,
        "backup_pool": _backup_pool_id(),
        "tiers": [{"id": t["id"], "name": t.get("name", t["id"]),
                   "contextWindow": t.get("contextWindow")}
                  for t in _tier_defs()],
        # api_key 永不出端点——回显只带接口地址与窗口
        "pool": [
            {"id": k, "name": m.get("name", k), "upstream": m["upstream"],
             "source": "env" if k in env_ids else "console",
             "base_url": m.get("base_url", ""),
             "contextWindow": m.get("contextWindow", "")}
            for k, m in _pool().items()],
        "mapping": tmap,
        "live": live,
    }


def _pool_stored() -> list:
    from app.foundation import ConfigStore

    try:
        extra = json.loads(
            ConfigStore(engine).get_all().get("model_pool") or "[]")
    except ValueError:
        extra = []
    return [x for x in extra if isinstance(x, dict) and x.get("id")]


async def ops_add_pool_model(request: Request):
    """加池模型（多上游）：接口地址/密钥留空回落部署 env 的上游。"""
    name, err = _require_admin(request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, 400)
    mid = str(body.get("id") or "").strip()
    upstream = str(body.get("upstream") or "").strip()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,60}", mid):
        return JSONResponse({"error": "模型 id 只能小写字母数字与连字符"}, 400)
    if not upstream or len(upstream) > 200:
        return JSONResponse({"error": "要填真实上游模型名"}, 400)
    if mid in _pool():
        return JSONResponse({"error": f"池里已有 {mid}"}, 409)
    base_url = str(body.get("base_url") or "").strip()
    if base_url and not base_url.startswith(("http://", "https://")):
        return JSONResponse({"error": "接口地址要以 http(s):// 开头"}, 400)
    entry = {"id": mid, "name": str(body.get("name") or mid)[:80],
             "upstream": upstream}
    for key in ("base_url", "api_key"):
        if str(body.get(key) or "").strip():
            entry[key] = str(body[key]).strip()
    if body.get("contextWindow"):
        entry["contextWindow"] = body["contextWindow"]
    if body.get("maxOutput"):
        entry["maxOutput"] = body["maxOutput"]
    from app.foundation import ConfigStore

    stored = _pool_stored()
    stored.append(entry)
    ConfigStore(engine).set(name, "model_pool", json.dumps(stored))
    audit_store.record(name, "model_pool_add", mid,
                       {"upstream": upstream, "own_upstream": bool(base_url)})
    safe_model = {k: v for k, v in entry.items() if k != "api_key"}
    safe_model["has_api_key"] = bool(entry.get("api_key"))
    return {"ok": True, "model": safe_model}


async def ops_remove_pool_model(model_id: str, request: Request):
    name, err = _require_admin(request)
    if err:
        return err
    from app.foundation import ConfigStore

    stored = _pool_stored()
    rest = [x for x in stored if x["id"] != model_id]
    if len(rest) == len(stored):
        return JSONResponse({"error": "没有这个台加模型（部署侧基底不可删）"},
                            404)
    if model_id in _tier_map().values() or model_id == _backup_pool_id():
        return JSONResponse(
            {"error": f"{model_id} 正被主用或热备映射引用，请先调整映射后再移除"}, 409)
    ConfigStore(engine).set(name, "model_pool", json.dumps(rest))
    audit_store.record(name, "model_pool_remove", model_id, {})
    return {"ok": True}


async def ops_model_test(tier_id: str, request: Request):
    """在线拨测：支持按逻辑模型 ID 或池模型 ID 真发一条对话，回显耗时/上游/结果。"""
    name, err = _require_admin(request)
    if err:
        return err
    tmap = _tier_map()
    valid_tiers = {t["id"] for t in _tier_defs()}
    if tier_id in valid_tiers:
        pool_id = tmap.get(tier_id) or tmap.get(_primary_model_id())
        target_model = tier_id
    elif tier_id in _pool():
        pool_id = tier_id
        target_model = _primary_model_id()
    else:
        return JSONResponse({"error": f"未知逻辑模型: {tier_id}"}, 400)
    m = _pool().get(pool_id) or {}
    out = {"tier": tier_id, "pool": pool_id,
           "upstream": m.get("upstream", "")}
    started = time.time()
    base_payload = {
        "model": target_model,
        "max_tokens": 16,
        "messages": [{"role": "user", "content": "回复一个字：ok"}],
    }
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                f"{_LITELLM}/chat/completions",
                headers={"Authorization": f"Bearer {_LITELLM_KEY}"},
                json={**base_payload, "reasoning_effort": "minimal"},
            )
            if r.status_code == 400 and "reasoning_effort" in (r.text or ""):
                r = await client.post(
                    f"{_LITELLM}/chat/completions",
                    headers={"Authorization": f"Bearer {_LITELLM_KEY}"},
                    json=base_payload,
                )
    except httpx.HTTPError as exc:
        out.update(ok=False, error=str(exc)[:200])
        return out
    out["ms"] = int((time.time() - started) * 1000)
    if r.status_code != 200:
        out.update(ok=False,
                   error=f"HTTP {r.status_code}: {r.text[:200]}")
        return out
    try:
        snippet = ((r.json().get("choices") or [{}])[0]
                   .get("message", {}).get("content", ""))[:120]
    except ValueError:
        snippet = ""
    out.update(ok=True, snippet=snippet)
    return out


async def ops_set_tier(request: Request):
    name, err = _require_admin(request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, 400)
    from app.foundation import ConfigStore

    wanted = body.get("mapping")
    if not wanted and body.get("primary_pool"):
        wanted = {_primary_model_id(): str(body["primary_pool"]).strip()}
    if not (isinstance(wanted, dict) and wanted):
        return JSONResponse(
            {"error": "mapping: {tier: pool} required", "code": "invalid_mapping"}, 400)
    valid_tiers = {t["id"] for t in _tier_defs()}
    bad_tier = [t for t in wanted if t not in valid_tiers]
    if bad_tier:
        return JSONResponse(
            {"error": f"未知逻辑模型: {', '.join(bad_tier)}"}, 400)
    bad_pool = [p for p in wanted.values() if p not in _pool()]
    if bad_pool:
        return JSONResponse(
            {"error": f"池里没有: {', '.join(bad_pool)}"}, 400)
    if "backup_pool" in body:
        bp = str(body.get("backup_pool") or "").strip()
        if bp and bp not in _pool():
            return JSONResponse({"error": f"模型池里没有热备模型: {bp}"}, 400)
        ConfigStore(engine).set(name, "model_backup", bp)
        audit_store.record(name, "model_backup", _primary_model_id(), {"backup": bp})

    mapping = _tier_map()
    mapping.update(wanted)
    ConfigStore(engine).set(name, "model_tiers", json.dumps(mapping))
    errors = {}
    for tier, pool in wanted.items():
        err = _apply_tier(tier, pool)
        audit_store.record(
            name, "model_tier", tier, {"pool": pool, "err": err or ""})
        if err:
            errors[tier] = err
    if errors:
        return JSONResponse(
            {"ok": False, "error": f"已存映射但网关应用失败: {errors}"},
            502)
    return {"ok": True, "applied": wanted, "backup_pool": _backup_pool_id()}


async def ops_swap_backup(request: Request):
    """一键主备热切换：将唯一逻辑模型的主用池与热备池对调并即时热更新 LiteLLM，员工侧零感知。"""
    name, err = _require_admin(request)
    if err:
        return err
    from app.foundation import ConfigStore

    primary_id = _primary_model_id()
    mapping = _tier_map()
    cur_primary = mapping.get(primary_id) or ""
    cur_backup = _backup_pool_id()
    if not cur_backup:
        return JSONResponse({"error": "尚未配置热备模型，请先在下拉框选择热备池模型并保存"}, 400)
    if cur_backup == cur_primary:
        return JSONResponse({"error": "当前热备模型与主用模型相同，无需切换"}, 400)

    mapping[primary_id] = cur_backup
    ConfigStore(engine).set(name, "model_tiers", json.dumps(mapping))
    ConfigStore(engine).set(name, "model_backup", cur_primary)
    err_msg = _apply_tier(primary_id, cur_backup)
    audit_store.record(
        name,
        "model_backup",
        primary_id,
        {"swapped_from": cur_primary, "swapped_to": cur_backup, "err": err_msg or ""},
    )
    if err_msg:
        return JSONResponse({"ok": False, "error": f"主备对调已保存但网关热更新失败: {err_msg}"}, 502)
    return {"ok": True, "primary_pool": cur_backup, "backup_pool": cur_primary}


# ---- 工作台：/ops 首屏一屏看全 ----

def ops_overview(request: Request):
    name, err = _require_admin(request)
    if err:
        return err
    users = _hub_get("/users")
    total, running = 0, 0
    idle_names: list[str] = []
    idle_secs = _runtime_quotas()["idle_timeout_minutes"] * 60
    idle_after = datetime.datetime.now(datetime.timezone.utc) \
        - datetime.timedelta(seconds=idle_secs)
    if users.status_code == 200:
        for u in users.json():
            total += 1
            servers = (u.get("servers") or {}).values()
            if not any(s.get("ready") for s in servers):
                continue
            running += 1
            last = u.get("last_activity")
            try:
                seen = datetime.datetime.fromisoformat(
                    str(last).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                continue
            if seen < idle_after:
                idle_names.append(u.get("name") or "")
    from zoneinfo import ZoneInfo

    sh_tz = ZoneInfo("Asia/Shanghai")
    sh_now = datetime.datetime.now(sh_tz)
    sh_day_start = sh_now.replace(hour=0, minute=0, second=0, microsecond=0)
    sh_day_end = sh_day_start + datetime.timedelta(days=1)
    utc_start_dt = sh_day_start.astimezone(datetime.timezone.utc)
    utc_end_dt = sh_day_end.astimezone(datetime.timezone.utc)
    seen_start = (
        utc_start_dt
        if engine.dialect.name == "postgresql"
        else utc_start_dt.strftime("%Y-%m-%d %H:%M:%S")
    )
    seen_end = (
        utc_end_dt
        if engine.dialect.name == "postgresql"
        else utc_end_dt.strftime("%Y-%m-%d %H:%M:%S")
    )
    with engine.connect() as conn:
        active_today = conn.execute(
            text("SELECT COUNT(*) FROM seen_users"
                 " WHERE last_seen >= :s AND last_seen < :e"),
            {"s": seen_start, "e": seen_end},
        ).scalar() or 0
        sessions_today = conn.execute(
            text("SELECT COUNT(DISTINCT session_id) FROM action_log"
                 " WHERE session_id <> '' AND at >= :s AND at < :e"),
            {"s": utc_start_dt.isoformat(), "e": utc_end_dt.isoformat()},
        ).scalar() or 0
    health = ops_health(request)["services"]
    unhealthy = [s["name"] for s in health if not s.get("ok") and not s.get("optional")]
    _sync_noise = {
        "isc_syncUser", "isc_syncBizOrganization", "isc_syncBizRole",
        "isc_syncBizRoleGroup", "isc_syncBizOrgRole",
        "isc_syncBizRoleOfUser", "isc_syncBizOrgRoleOfUser",
    }
    pending_reqs = len(catalog_store.list_publish_requests(status="pending"))
    catalog_total = len(catalog_store.list_all())
    egress_count = len(egress_store.list_rules(only_enabled=True))
    egress_mode = egress_store.get_mode() if hasattr(egress_store, "get_mode") else "open"

    library_docs_total = 0
    try:
        with engine.connect() as conn:
            doc_cols = set(conn.execute(text("SELECT * FROM library_docs LIMIT 0")).keys())
            del_clause = (
                " AND COALESCE(is_deleted, 0) = 0"
                if "is_deleted" in doc_cols
                else (" AND COALESCE(deleted, 0) = 0" if "deleted" in doc_cols else "")
            )
            library_docs_total = int(
                conn.execute(
                    text(f"SELECT COUNT(DISTINCT id) FROM library_docs WHERE COALESCE(is_folder, 0) = 0{del_clause}")
                ).scalar()
                or 0
            )
    except Exception:
        library_docs_total = 0

    top_presets = []
    try:
        preset_titles = {"standard": "通用助手"}
        for crow in catalog_store.list_all(category="preset"):
            pid = (crow.get("spec") or {}).get("presetId") or crow["item"]
            preset_titles[pid] = crow["title"]
            preset_titles[crow["item"]] = crow["title"]
        with engine.connect() as conn:
            tp_rows = conn.execute(
                text(
                    "SELECT preset_id, COUNT(*) AS cnt, COUNT(DISTINCT session_id) AS sess_cnt"
                    " FROM action_log"
                    " WHERE preset_id IS NOT NULL AND preset_id <> ''"
                    " GROUP BY preset_id"
                    " ORDER BY cnt DESC"
                    " LIMIT 6"
                )
            ).all()
        for r_tp in tp_rows:
            pid = str(r_tp.preset_id)
            top_presets.append({
                "preset_id": pid,
                "title": preset_titles.get(pid) or pid,
                "count": int(r_tp.cnt or 0),
                "sessions": int(r_tp.sess_cnt or 0),
            })
    except Exception:
        top_presets = []

    return {
        "users_total": total, "users_active_today": active_today,
        "instances_running": running,
        "instances_idle": idle_names,
        "sessions_today": int(sessions_today),
        "pending_publish_requests": pending_reqs,
        "catalog_total": catalog_total,
        "egress_rules_count": egress_count,
        "egress_mode": egress_mode,
        "library_docs_total": library_docs_total,
        "top_presets": top_presets,
        "health": health,
        "unhealthy": unhealthy,
        "ops_last": audit_store.list(12, exclude_actions=_sync_noise),
    }


_MEM_SPEC_RE = re.compile(r"^\d+(?:\.\d+)?[mMgG]$")


def _default_runtime_quotas() -> dict:
    try:
        cpu = float(os.environ.get("DSH_INSTANCE_CPU_LIMIT", "2") or 2)
    except ValueError:
        cpu = 2.0
    mem = (os.environ.get("DSH_INSTANCE_MEM_LIMIT", "4g") or "4g").strip().lower()
    if not _MEM_SPEC_RE.match(mem):
        mem = "4g"
    try:
        pids = int(os.environ.get("DSH_INSTANCE_PIDS_LIMIT", "512") or 512)
    except ValueError:
        pids = 512
    try:
        max_conc = int(os.environ.get("DSH_MAX_CONCURRENT_INSTANCES", "0") or 0)
    except ValueError:
        max_conc = 0
    try:
        idle_m = max(6, int(os.environ.get("DSH_IDLE_TIMEOUT", "1800") or 1800) // 60)
    except ValueError:
        idle_m = 30
    try:
        browser_ms = os.environ.get("DSH_BROWSER_IDLE_MS", "")
        browser_m = int(browser_ms) // 60000 if browser_ms.strip() != "" else 2
    except ValueError:
        browser_m = 2
    try:
        spawn_t = int(os.environ.get("DSH_SPAWN_HTTP_TIMEOUT", "180") or 180)
    except ValueError:
        spawn_t = 180
    return {
        "instance_cpu_limit": cpu,
        "instance_mem_limit": mem,
        "instance_pids_limit": pids,
        "max_concurrent_instances": max_conc,
        "idle_timeout_minutes": idle_m,
        "browser_idle_minutes": max(0, browser_m),
        "spawn_http_timeout": spawn_t,
        "default_model_tier": os.environ.get("DSH_DEFAULT_MODEL", "dsh-default").strip() or "dsh-default",
    }


def _explicit_runtime_quotas() -> dict:
    from app.foundation import ConfigStore

    try:
        raw = ConfigStore(engine).get_all().get("runtime_quotas") or ""
        if not raw.strip():
            return {}
        ov = json.loads(raw)
        if isinstance(ov, dict):
            return {k: v for k, v in ov.items() if v is not None and v != ""}
    except Exception:
        pass
    return {}


def _runtime_quotas() -> dict:
    base = _default_runtime_quotas()
    ov = _explicit_runtime_quotas()
    for k in base:
        if k in ov:
            base[k] = ov[k]
    return base


def api_runtime_quotas(request: Request):
    """Hub pre_spawn_hook 内部拉取管理员在 /ops 显式设定的配额覆盖（未设时回空字典，保留部署 env 默认值）。"""
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("token ") or not secrets.compare_digest(
        auth.split(None, 1)[1].strip(), SERVICE_TOKEN
    ):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    return {"quotas": _explicit_runtime_quotas()}


def ops_get_runtime_quotas(request: Request):
    name, err = _require_admin(request)
    if err:
        return err
    return {
        "quotas": _runtime_quotas(),
        "defaults": _default_runtime_quotas(),
        "tiers": _tier_defs(),
    }


async def ops_set_runtime_quotas(request: Request):
    name, err = _require_admin(request)
    if err:
        return err
    body = await request.json()
    if not isinstance(body, dict):
        return JSONResponse({"error": "body 必须为 JSON 对象"}, status_code=400)
    cur = _runtime_quotas()
    try:
        cpu = round(float(body.get("instance_cpu_limit", cur["instance_cpu_limit"])), 2)
        if not (0.5 <= cpu <= 32):
            return JSONResponse({"error": "CPU 上限需在 0.5 ~ 32 核之间"}, status_code=400)
        mem = str(body.get("instance_mem_limit", cur["instance_mem_limit"])).strip().lower()
        if not _MEM_SPEC_RE.match(mem):
            return JSONResponse({"error": "内存上限格式需如 2g、2.5g、3072m"}, status_code=400)
        pids = int(body.get("instance_pids_limit", cur["instance_pids_limit"]))
        if not (64 <= pids <= 4096):
            return JSONResponse({"error": "单实例最大进程数需在 64 ~ 4096 之间"}, status_code=400)
        max_conc = int(body.get("max_concurrent_instances", cur["max_concurrent_instances"]))
        if not (0 <= max_conc <= 500):
            return JSONResponse({"error": "最大并发实例数需在 0 ~ 500 之间（0 表示不限）", "code": "invalid_quota"}, status_code=400)
        if "idle_timeout_seconds" in body or "idle_timeout" in body:
            raw_secs = int(body.get("idle_timeout_seconds", body.get("idle_timeout")))
            if raw_secs < 60:
                return JSONResponse(
                    {"error": "实例空闲回收时长不能低于 60 秒（1 分钟）", "code": "invalid_quota"},
                    status_code=400,
                )
            idle_m = max(1, raw_secs // 60)
        else:
            idle_m = int(body.get("idle_timeout_minutes", cur["idle_timeout_minutes"]))
        if idle_m < 1:
            return JSONResponse(
                {"error": "实例空闲回收时长不能低于 60 秒（1 分钟）", "code": "invalid_quota"},
                status_code=400,
            )
        if idle_m > 1440:
            return JSONResponse({"error": "实例空闲回收时长不能超过 1440 分钟（24 小时）", "code": "invalid_quota"}, status_code=400)
        browser_m = int(body.get("browser_idle_minutes", cur["browser_idle_minutes"]))
        if not (0 <= browser_m <= 240):
            return JSONResponse({"error": "浏览器空闲回收时长需在 0 ~ 240 分钟之间（0 表示不回收）"}, status_code=400)
        spawn_t = int(body.get("spawn_http_timeout", cur["spawn_http_timeout"]))
        if not (30 <= spawn_t <= 600):
            return JSONResponse({"error": "实例启动超时需在 30 ~ 600 秒之间"}, status_code=400)
        default_tier = str(body.get("default_model_tier", cur["default_model_tier"]) or "").strip()
    except (TypeError, ValueError):
        return JSONResponse({"error": "参数格式不正确，请检查数值字段"}, status_code=400)

    saved = {
        "instance_cpu_limit": cpu,
        "instance_mem_limit": mem,
        "instance_pids_limit": pids,
        "max_concurrent_instances": max_conc,
        "idle_timeout_minutes": idle_m,
        "browser_idle_minutes": browser_m,
        "spawn_http_timeout": spawn_t,
        "default_model_tier": default_tier,
    }
    from app.foundation import AuditLog, ConfigStore

    ConfigStore(engine).set(name, "runtime_quotas", json.dumps(saved, ensure_ascii=False))
    AuditLog(engine).record(name, "runtime_quota", "instances", saved)
    return {"ok": True, "quotas": saved}


def ops_recycle(request: Request):
    """一键回收：停掉所有闲置超时的用户实例（和 idle-culler 同口径）。"""
    name, err = _require_admin(request)
    if err:
        return err
    stopped = []
    idle_secs = _runtime_quotas()["idle_timeout_minutes"] * 60
    idle_after = datetime.datetime.now(datetime.timezone.utc) \
        - datetime.timedelta(seconds=idle_secs)
    users = _hub_get("/users")
    if users.status_code != 200:
        return JSONResponse({"error": "hub 不可达"}, status_code=502)
    for u in users.json():
        uname = u.get("name") or ""
        servers = u.get("servers") or {}
        if not any(s.get("ready") for s in servers.values()):
            continue
        try:
            seen = datetime.datetime.fromisoformat(
                str(u.get("last_activity")).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            continue
        if seen >= idle_after:
            continue
        for sname in servers:
            path = "/users/" + urllib.parse.quote(uname, safe="") \
                + "/server" if sname in ("", "default") else \
                "/users/" + urllib.parse.quote(uname, safe="") \
                + "/servers/" + urllib.parse.quote(sname, safe="")
            r = _hub_delete(path)
            if r.status_code in (200, 202, 204):
                stopped.append(uname + (f"/{sname}" if sname else ""))
    from app.foundation import AuditLog
    AuditLog(engine).record(
        name, "ops_recycle", "instances", {"stopped": stopped})
    return {"stopped": stopped, "idle_timeout": idle_secs}


def ops_ai_usage(request: Request):
    """AI 调用日志：按人/按档的用量聚合 + 最近调用流水。
    归属取每行自带的 user_api_key_alias（dsh-web-<用户>，签发时
    写入）——/key/list 只回 hash 串，映射不出人。"""
    name, err = _require_admin(request)
    if err:
        return err
    try:
        logs = _litellm(
            "GET", "/spend/logs",
            ).json()
        rows = logs if isinstance(logs, list) else logs.get("data") or []
    except Exception:
        rows = []
    by_user, by_model = {}, {}
    recent = []
    for r in rows[-200:]:
        md = r.get("metadata") or {}
        u = (md.get("user_api_key_alias") or "").removeprefix("dsh-web-") \
            or "?"
        m = r.get("model") or "?"
        t = int(r.get("total_tokens") or 0)
        by_user[u] = by_user.get(u, 0) + t
        by_model[m] = by_model.get(m, 0) + t
        recent.append({
            "user": u, "model": m, "tokens": t,
            "spend": r.get("spend"), "at": r.get("startTime"),
        })
    return {"by_user": by_user, "by_model": by_model,
            "recent": recent[-50:]}


def _ai_call_events(actor, limit):
    """审计时间线用的模型调用事件（P6）：归属取每行自带的
    user_api_key_alias（dsh-web-<用户>，签发时写入），转成 action_log
    同形的行。不复制进 action_log——按需合并，网关日志仍是唯一
    事实源。"""
    try:
        logs = _litellm("GET", "/spend/logs").json()
        rows = logs if isinstance(logs, list) else logs.get("data") or []
    except Exception:
        return []
    out = []
    for r in rows:
        md = r.get("metadata") or {}
        u = (md.get("user_api_key_alias") or "").removeprefix("dsh-web-")
        if not u:
            continue
        if actor and u != actor:
            continue
        at = str(r.get("startTime") or "")
        if at.endswith("Z"):
            at = at[:-1] + "+00:00"
        out.append({
            "at": at,
            "actor": u,
            "action": "ai_call",
            "target": r.get("model_group") or r.get("model") or "?",
            "duration_ms": r.get("request_duration_ms"),
            "detail": {
                "tier": r.get("model_group") or "",
                "model": r.get("model") or "",
                "prompt_tokens": int(r.get("prompt_tokens") or 0),
                "completion_tokens": int(r.get("completion_tokens") or 0),
                "tokens": int(r.get("total_tokens") or 0),
            },
        })
    return out[-limit:]


def _revoke_unauthorized_hub_instances() -> list[str]:
    """当管理员缩窄平台准入范围时，扫描当前 Hub 在线用户：
    凡不再满足 is_platform_access_allowed(u) 的用户，立即停止其运行容器并吊销 Hub 会话。"""
    stopped_users: list[str] = []
    try:
        r = _hub_get("/users")
        if r.status_code != 200:
            return []
        hub_users = r.json() or []
    except Exception:
        return []

    for hu in hub_users:
        if not isinstance(hu, dict):
            continue
        uname = str(hu.get("name") or "").strip()
        if not uname or access_store.is_platform_access_allowed(uname):
            continue
        q_user = urllib.parse.quote(uname, safe="")
        servers = hu.get("servers") or {}
        had_server = False
        for sname in list(servers.keys()):
            del_path = (
                f"/users/{q_user}/server"
                if sname in ("", "default")
                else f"/users/{q_user}/servers/{urllib.parse.quote(sname, safe='')}"
            )
            try:
                sr = _hub_delete(del_path)
                if sr.status_code in (200, 202, 204):
                    had_server = True
            except httpx.HTTPError:
                pass
        try:
            dr = _hub_delete(f"/users/{q_user}")
            if had_server or dr.status_code in (200, 202, 204):
                stopped_users.append(uname)
        except httpx.HTTPError:
            if had_server:
                stopped_users.append(uname)
    return stopped_users


def ops_users(request: Request):
    """用户台账：ISC 全量多公司名录 + 平台准入状态 + 平台角色 + 实例状态 + 最近活跃。"""
    name, err = _require_admin(request)
    if err:
        return err
    from app.foundation import directory_snapshot

    snap = directory_snapshot(engine)
    policy, access_verdicts = access_store.evaluate_directory_users(snap)
    whitelist_set = set(policy.get("usernames") or [])
    users = {u["username"]: u for u in snap["users"]}
    roles = {}
    with engine.connect() as conn:
        for r in conn.execute(text(
                "SELECT username, role FROM platform_user_roles")):
            roles.setdefault(r.username, []).append(r.role)

    activity = {}
    try:
        r = _hub_get("/users")
        if r.status_code == 200:
            for u in r.json():
                servers = u.get("servers") or {}
                activity[u["name"]] = {
                    "last_activity": u.get("last_activity") or "",
                    "running": any(
                        s.get("ready") for s in servers.values()),
                }
    except httpx.HTTPError:
        pass

    out = []
    for n in sorted(set(users) | set(activity)):
        u = users.get(n, {})
        a = activity.get(n, {})
        if n in access_verdicts:
            pf_allowed, deny_reason = access_verdicts[n]
        else:
            pf_allowed, deny_reason = access_store.check_access(n)
        out.append({
            "username": n,
            "real_name": u.get("real_name", ""),
            "company_id": u.get("company_id", ""),
            "company_name": u.get("company_name", ""),
            "bizorg_id": u.get("bizorg_id", ""),
            "bizorg_ids": u.get("bizorg_ids", []),
            "dept": u.get("dept_path", ""),
            "dept_paths": u.get("dept_paths", []),
            "position": u.get("position_name", ""),
            "duty": u.get("duty", ""),
            "employ_no": u.get("employ_no", ""),
            "enabled": u.get("enabled", True),
            "platform_allowed": bool(pf_allowed),
            "deny_reason": deny_reason,
            "in_access_whitelist": n in whitelist_set,
            "roles": roles.get(n, []),
            "running": bool(a.get("running")),
            "last_activity": a.get("last_activity", ""),
        })
    sync_last = ""
    try:
        with engine.connect() as conn:
            row = conn.execute(text(
                "SELECT at FROM action_log WHERE action LIKE 'isc_%'"
                " ORDER BY id DESC LIMIT 1")).first()
        sync_last = row.at if row else ""
    except Exception:
        sync_last = ""
    return {
        "users": out,
        "companies": snap["companies"],
        "orgs": snap["orgs"],
        "access_policy": policy,
        "idp": os.environ.get("DSH_IDP", ""),
        "idp_sync": {"last": sync_last, "count": len(users) or len(out)},
    }


async def ops_set_user_status(username: str, request: Request):
    """管理员在 /ops 即时停用或恢复成员账号：停用后立即阻断浏览器会话、停止运行实例并吊销 Hub 会话与令牌。"""
    actor, err = _require_admin(request)
    if err:
        return err
    target = str(username or "").strip()
    if not target:
        return JSONResponse({"error": "用户名不能为空"}, status_code=400)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, status_code=400)
    if not isinstance(body, dict) or "enabled" not in body:
        return JSONResponse({"error": "enabled (bool) required"}, status_code=400)
    enabled = bool(body.get("enabled"))
    reason = str(body.get("reason") or "").strip()[:200]
    if not enabled and (target == actor or _is_admin(target)):
        return JSONResponse({"error": "不能停用平台管理员账号，请先移除其管理员角色"}, status_code=400)

    directory = _users_directory()
    from app.foundation import directory_snapshot

    snap_users = {u["username"] for u in (directory_snapshot(engine).get("users") or []) if u.get("username")}
    if (directory is not None and target not in directory) and target not in snap_users:
        return JSONResponse({"error": f"未找到成员账号: {target}"}, status_code=404)

    user_status_store.set_disabled(target, not enabled, actor=actor, reason=reason)
    q_user = urllib.parse.quote(target, safe="")
    stopped_servers = []
    if not enabled:
        h_user = _hub_user(target)
        if h_user:
            for sname in list((h_user.get("servers") or {}).keys()):
                del_path = (
                    f"/users/{q_user}/server"
                    if sname in ("", "default")
                    else f"/users/{q_user}/servers/{urllib.parse.quote(sname, safe='')}"
                )
                try:
                    sr = _hub_delete(del_path)
                    if sr.status_code in (200, 202, 204):
                        stopped_servers.append(sname or "default")
                except httpx.HTTPError:
                    pass
        try:
            _hub_delete(f"/users/{q_user}")
        except httpx.HTTPError:
            pass
    else:
        try:
            _hub_post(f"/users/{q_user}")
        except httpx.HTTPError:
            pass

    audit_store.record(
        actor,
        "account_update",
        target,
        {"enabled": enabled, "stopped": len(stopped_servers), **({"reason": reason} if reason else {})},
    )
    return {"ok": True, "username": target, "enabled": enabled, "stopped": stopped_servers}


# 同一套路由挂两份：浏览器经 hub 代理走 /services/platform 前缀，
# 实例直接打容器 http://platform:8000 不带前缀
for prefix in ("", SERVICE_PATH):
    register_foundation(
        app,
        prefix,
        engine,
        _identify,
        _roles_of,
        SERVICE_TOKEN,
        ai_calls=_ai_call_events,
        on_access_policy_change=_revoke_unauthorized_hub_instances,
    )
    register_catalog_routes(
        app,
        prefix,
        catalog=catalog_store,
        egress=egress_store,
        services=service_store,
        audit=audit_store,
        identify=_identify,
        roles_of=_roles_of,
        service_token=SERVICE_TOKEN,
        gateway_url_fn=lambda: _LITELLM,
        master_key=_LITELLM_KEY,
        default_model_fn=_primary_model_id,
    )
    register_mirrors_routes(
        app,
        prefix,
        catalog=catalog_store,
        services=service_store,
        audit=audit_store,
        identify=_identify,
        roles_of=_roles_of,
        service_token=SERVICE_TOKEN,
        public_origin=PUBLIC_ORIGIN,
    )
    register_library_routes(
        app,
        prefix,
        library=library_store,
        audit=audit_store,
        identify=_identify,
        roles_of=_roles_of,
        gateway_url_fn=lambda: _LITELLM,
        master_key=_LITELLM_KEY,
        default_model_fn=_primary_model_id,
    )
    register_security_routes(
        app,
        prefix,
        egress=egress_store,
        vault=vault_store,
        frames=frame_store,
        audit=audit_store,
        identify=_identify,
        roles_of=_roles_of,
        service_token=SERVICE_TOKEN,
    )
    app.add_api_route(prefix + "/", root_page, methods=["GET"])
    app.add_api_route(prefix + "/api/whoami", whoami, methods=["GET"])
    app.add_api_route(
        prefix + "/api/instance/restart", instance_restart, methods=["POST"]
    )
    app.add_api_route(prefix + "/oauth_login", oauth_login, methods=["GET"])
    app.add_api_route(
        prefix + "/oauth_callback", oauth_callback, methods=["GET"]
    )
    app.add_api_route(prefix + "/healthz", healthz, methods=["GET"])
    # P3 MCP 通道（streamable-http）：实例直连，含身份核验与资料库工具
    app.add_api_route(prefix + "/mcp", mcp, methods=["POST"])
    register_toolkit_mcp_routes(
        app,
        prefix,
        user_for_token=lambda tok: (
            None
            if not (u := _user_for_token(tok))
            or _is_instance_account_disabled(u)
            or not access_store.is_platform_access_allowed(u)
            else u
        ),
        seen_user=lambda name, src: _seen_user(name, src),
        audit=audit_store,
    )
    app.add_api_route(prefix + "/ops", ops_page, methods=["GET"])
    app.add_api_route(
        prefix + "/ops-assets/{asset_path:path}", ops_assets, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/instances", ops_instances, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/instances/{username}/stop",
        ops_stop_instance,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/instances/{username}/start",
        ops_start_instance,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/runtime-quotas",
        api_runtime_quotas,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/runtime-quotas",
        ops_get_runtime_quotas,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/runtime-quotas",
        ops_set_runtime_quotas,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/health", ops_health, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/model-tiers", ops_model_tiers,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-tiers", ops_set_tier,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-swap", ops_swap_backup,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-pool", ops_add_pool_model,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-pool/{model_id}",
        ops_remove_pool_model, methods=["DELETE"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-test/{tier_id}",
        ops_model_test, methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/overview", ops_overview, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/recycle", ops_recycle, methods=["POST"]
    )
    app.add_api_route(
        prefix + "/api/admin/ai-usage", ops_ai_usage, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/users", ops_users, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/users/{username}/status",
        ops_set_user_status,
        methods=["POST"],
    )


def _seed_internal_roles():
    """种子管理员、配置中心、服务接入、内置数字员工与企业标准母版库幂等初始化。"""
    from app.foundation import ConfigStore, RoleStore

    audit_store.ensure()
    user_status_store.ensure()
    egress_store.ensure()
    vault_store.ensure()
    frame_store.ensure()
    catalog_store.ensure()
    catalog_store.seed_builtins()
    library_store.ensure()
    library_store.seed_company_templates()

    names = [
        n.strip()
        for n in os.environ.get("DSH_PLATFORM_ADMINS", "").split(",")
        if n.strip()
    ]
    if not names and os.environ.get("DSH_IDP", "").strip().lower() != "isc":
        adm = os.environ.get("DSH_ADMIN_USER", "").strip()
        if adm:
            names = [adm]
    role_store = RoleStore(engine)
    role_store.ensure()
    if names:
        role_store.seed(names)
    conf = ConfigStore(engine)
    conf.ensure()
    access_store.ensure()
    service_store.ensure()
    for seed in json.loads(os.environ.get("DSH_SEED_SERVICES") or "[]"):
        if seed.get("name") and seed.get("url"):
            service_store.seed(
                seed["name"], seed["url"], seed.get("token") or "",
                title=seed.get("title") or "",
            )
    threading.Thread(
        target=_apply_tiers_with_retry, daemon=True).start()
