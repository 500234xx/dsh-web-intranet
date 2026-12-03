"""平台后端：场景服务的宿主与治理方（场景仓库经服务接入

身份只认 JupyterHub 证明过的两种来源：
- browser：浏览器完成 hub OAuth 后拿到的平台会话 cookie；
- instance：实例容器里拿 JUPYTERHUB_API_TOKEN 直接调用，平台用
  该令牌回查 hub /api/user 得到令牌属主——伪造不了别人的名字。
"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import asyncio
import datetime
import hmac
import ipaddress
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
import urllib.request

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import (
    JSONResponse, RedirectResponse, Response)
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import create_engine, text

from app.catalog import CatalogStore, register_catalog_routes
from app.foundation import (
    AuditLog,
    AutomationKeyStore,
    KeepAliveStore,
    PlatformAccessStore,
    ServiceStore,
    UserStatusStore,
    now_iso,
    scrub_secrets,
)
from app.foundation_http import register_foundation
from app.help_kb import register_help_routes
from app.mirrors import register_mirrors_routes
from app.library import (
    LIBRARY_MCP_TOOLS,
    LibraryStore,
    handle_library_mcp_call,
    register_library_routes,
)
from app.open_gateway import (
    OpenCapabilityRegistry,
    dispatch_mcp_jsonrpc,
    register_open_gateway_routes,
)
from app.service_center import register_service_center_routes
from app.security import (
    BrowserFrameStore,
    EgressWhitelistStore,
    register_security_routes,
    verify_same_origin_write,
)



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
    stop_event = asyncio.Event()
    daemon_task = asyncio.create_task(_keep_alive_daemon(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        daemon_task.cancel()
        try:
            await daemon_task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="dsh-web platform", lifespan=_lifespan)


@app.middleware("http")
async def _security_headers_and_csrf_guard(request: Request, call_next):
    if (
        request.method.upper() in ("POST", "PUT", "PATCH", "DELETE")
        and not (request.headers.get("authorization") or "").strip()
        and not (request.headers.get("x-isc-token") or "").strip()
        and not (request.headers.get("x-api-key") or "").strip()
        and bool(request.cookies.get(SESSION_COOKIE))
    ):
        csrf_err = verify_same_origin_write(request, PUBLIC_ORIGIN)
        if csrf_err:
            denied = JSONResponse({"error": csrf_err}, status_code=403)
            denied.headers["X-Content-Type-Options"] = "nosniff"
            denied.headers["X-Frame-Options"] = "SAMEORIGIN"
            return denied
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    return resp

audit_store = AuditLog(engine)
service_store = ServiceStore(engine)
user_status_store = UserStatusStore(engine)
access_store = PlatformAccessStore(engine, is_admin_fn=lambda u: _is_admin(u))
keep_alive_store = KeepAliveStore(engine)
automation_key_store = AutomationKeyStore(engine)
open_capability_registry = OpenCapabilityRegistry(engine)
catalog_store = CatalogStore(engine)
library_store = LibraryStore(engine)
egress_store = EgressWhitelistStore(engine)
frame_store = BrowserFrameStore(engine)

HUB_ACTIVITY_THROTTLE_SEC = 120.0
_LAST_HUB_ACTIVITY_TOUCH: dict[str, float] = {}
_ACTIVITY_TOUCH_LOCK = threading.Lock()
_ACTIVITY_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="hub-activity")


def _post_hub_user_activity(username: str) -> bool:
    """向 Hub 上报用户最近活跃时间戳（绕过环境代理，不抢占测试侧 httpx 全局补丁）。"""
    uname = str(username or "").strip()
    if not uname or not HUB_API or not SERVICE_TOKEN:
        return False
    ts = now_iso()
    payload = json.dumps(
        {"last_activity": ts, "servers": {"": {"last_activity": ts}}},
        ensure_ascii=False,
    ).encode("utf-8")
    q_user = urllib.parse.quote(uname, safe="")
    req = urllib.request.Request(
        f"{HUB_API}/users/{q_user}/activity",
        data=payload,
        headers={
            "Authorization": f"token {SERVICE_TOKEN}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=5.0) as resp:
            return 200 <= int(getattr(resp, "status", 200)) < 300
    except Exception:
        return False


def _maybe_touch_hub_activity(username: str) -> bool:
    """浏览器访问平台或业务应用网关时，按每用户 120s 节流异步向 Hub 续期活跃状态。"""
    uname = str(username or "").strip()
    if not uname:
        return False
    now_mono = time.monotonic()
    with _ACTIVITY_TOUCH_LOCK:
        last = _LAST_HUB_ACTIVITY_TOUCH.get(uname)
        if last is not None and (now_mono - last) < HUB_ACTIVITY_THROTTLE_SEC:
            return False
        _LAST_HUB_ACTIVITY_TOUCH[uname] = now_mono
    _ACTIVITY_EXECUTOR.submit(_post_hub_user_activity, uname)
    return True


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
                    "error": "当前账号暂未开通「渝电光明」平台使用权限，请联系管理员在运营管理台开通授权",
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
        _maybe_touch_hub_activity(name)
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


def _sanitize_next_url(raw_next: str | None) -> str:
    val = str(raw_next or "/").strip()
    if not val or "\\" in val or "\r" in val or "\n" in val:
        return "/"
    if not val.startswith("/") or val.startswith("//"):
        return "/"
    parsed = urllib.parse.urlsplit(val)
    if parsed.scheme or parsed.netloc or "\\" in urllib.parse.unquote(parsed.path or ""):
        return "/"
    return val


async def oauth_login(request: Request):
    state = secrets.token_urlsafe(16)
    next_url = _sanitize_next_url(request.query_params.get("next", "/"))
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
        secure=PUBLIC_ORIGIN.startswith("https://"),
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
        msg = "当前账号暂未开通「渝电光明」平台使用权限，请联系管理员在运营管理台开通授权"
        if "text/html" in accept and "application/json" not in accept:
            from fastapi.responses import HTMLResponse

            return HTMLResponse(
                _render_access_denied_html(name, _display_name(name), msg),
                status_code=403,
                headers={"Cache-Control": "no-store"},
            )
        return JSONResponse({"error": msg, "code": "not_authorized"}, status_code=403)
    resp = RedirectResponse(_sanitize_next_url(saved.get("next")))
    resp.set_cookie(
        SESSION_COOKIE,
        signer.dumps({"u": name}),
        httponly=True,
        secure=PUBLIC_ORIGIN.startswith("https://"),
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

    def _handle_builtin_tool(tool_name: str, args: dict) -> dict:
        if tool_name == "whoami":
            return {"content": [{"type": "text", "text": name}], "isError": False}
        if tool_name in _LIBRARY_TOOL_NAMES:
            return handle_library_mcp_call(
                library_store,
                audit_store,
                name,
                tool_name,
                args,
                is_admin=False,
            )
        raise ValueError(f"unknown tool: {tool_name}")

    return await dispatch_mcp_jsonrpc(
        request,
        server_name="dsh-web-platform",
        server_version="2.0.0",
        tools=_MCP_TOOLS,
        call_handler=_handle_builtin_tool,
    )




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
            "当前账号暂未开通「渝电光明」平台使用权限，请联系管理员在运营管理台开通授权",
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
        _maybe_touch_hub_activity(name)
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
    data = r.json()
    if not isinstance(data, dict) or data.get("name") != username:
        return None
    return data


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
    prod = _html.escape(os.environ.get("DSH_PRODUCT_NAME", "渝电光明"))
    msg = _html.escape(
        message or f"当前账号暂未开通「{os.environ.get('DSH_PRODUCT_NAME', '渝电光明')}」平台使用权限，请联系管理员在运营管理台开通授权"
    )
    who_line = f'当前登录账号为 <span class="who">{who}</span>。<br>' if who else ""
    return f"""<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{prod} · 暂未开通访问权限</title>
<link rel="icon" type="image/png" href="{SERVICE_PATH}/ops-assets/brand-logo.png">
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
    display: inline-flex; align-items: center; justify-content: center; gap: 9px;
    font-size: 20px; line-height: 28px; font-weight: 650;
    color: var(--q-text-1); margin-bottom: 16px;
  }}
  .brand img {{ width: 28px; height: 28px; object-fit: contain; display: block; }}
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
  <div class="brand"><img src="{SERVICE_PATH}/ops-assets/brand-logo.png" width="28" height="28" alt=""><span>{prod}</span></div>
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
    prod = _html.escape(os.environ.get("DSH_PRODUCT_NAME", "渝电光明"))
    return f"""<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{prod} · 访问受限</title>
<link rel="icon" type="image/png" href="{SERVICE_PATH}/ops-assets/brand-logo.png">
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
    display: inline-flex; align-items: center; justify-content: center; gap: 9px;
    font-size: 20px; line-height: 28px; font-weight: 650;
    color: var(--q-text-1); margin-bottom: 16px;
  }}
  .brand img {{ width: 28px; height: 28px; object-fit: contain; display: block; }}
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
  <div class="brand"><img src="{SERVICE_PATH}/ops-assets/brand-logo.png" width="28" height="28" alt=""><span>{prod}</span></div>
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
    elif ext == ".png":
        media_type = "image/png"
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
    keep_alive_set = set(keep_alive_store.list_usernames())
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
            "keep_alive": uname in keep_alive_set,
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


def _perform_instance_plugin_reset(actor: str, target_user: str) -> tuple[int, dict]:
    """一键重置指定用户的插件运行环境为镜像预烘焙黄金 Profile（保留工作空间文件与对话历史零丢失）。"""
    qname = urllib.parse.quote(target_user, safe="")
    nonce = catalog_store.mark_user_profile_reset(actor, target_user)
    try:
        httpx.post(
            f"{GUARDIAN_URL}/instances/reset-plugins",
            headers={"Authorization": f"Bearer {SERVICE_TOKEN}"},
            json={"username": target_user},
            timeout=10.0,
        )
    except Exception:
        pass

    user = _hub_user(target_user)
    stopped: list[str] = []
    if user:
        servers = user.get("servers") or {}
        for sname in list(servers.keys()):
            del_path = (
                f"/users/{qname}/server"
                if sname in ("", "default")
                else f"/users/{qname}/servers/{urllib.parse.quote(sname, safe='')}"
            )
            try:
                r = _hub_delete(del_path)
                if r.status_code in (200, 202, 204):
                    stopped.append(sname or "default")
            except httpx.HTTPError:
                continue
        deadline = time.time() + 15
        while time.time() < deadline:
            cur = _hub_user(target_user) or {}
            if not (cur.get("servers") or {}):
                break
            time.sleep(0.4)
        try:
            sp_res = _hub_post(f"/users/{qname}/server")
            if sp_res.status_code in (404, 405):
                _hub_post(f"/users/{qname}/servers/")
        except httpx.HTTPError:
            pass

    audit_store.record(
        actor,
        "instance_reset_plugins",
        target_user,
        {"reset_nonce": nonce, "stopped": len(stopped)},
    )
    return 200, {
        "ok": True,
        "username": target_user,
        "reset_nonce": nonce,
        "stopped": stopped,
        "spawn_url": f"/hub/spawn/{qname}",
    }


def instance_reset_plugins(request: Request):
    """员工在设置页自助重置本人工作台插件运行环境（恢复黄金 Profile，工作空间与历史对话零丢失）。"""
    name, source = _identify(request)
    if not name or source != "browser":
        return JSONResponse({"error": "login required"}, status_code=403)
    code, payload = _perform_instance_plugin_reset(name, name)
    return JSONResponse(payload, status_code=code)


def ops_reset_instance_plugins(username: str, request: Request):
    """管理员在 /ops 运维监控面板一键为指定成员重置实例插件运行环境。"""
    actor, err = _require_admin(request)
    if err:
        return err
    target = str(username or "").strip()
    if not target:
        return JSONResponse({"error": "用户名不能为空"}, status_code=400)
    code, payload = _perform_instance_plugin_reset(actor, target)
    return JSONResponse(payload, status_code=code)


async def ops_diagnostics_logs(request: Request):
    """免 SSH 在线日志查看器：统一读取核心控制面服务、指定用户实例（含履约日志）或托管应用最近日志并脱敏。"""
    _, err = _require_admin(request)
    if err:
        return err
    scope = (request.query_params.get("scope") or "core").strip().lower()
    target = (request.query_params.get("target") or "platform").strip()
    try:
        tail = max(20, min(int(request.query_params.get("tail") or 200), 800))
    except ValueError:
        tail = 200

    if scope == "core":
        path = "/logs/core"
        params = {"service": target.lower(), "tail": str(tail)}
    elif scope == "instance":
        path = "/logs/instance"
        params = {"username": target, "tail": str(tail)}
    elif scope == "app":
        path = "/apps/logs"
        params = {"service_name": target.lower(), "tail": str(tail)}
    else:
        return JSONResponse({"error": f"未知的日志查询范围: {scope}"}, status_code=400)

    try:
        async with httpx.AsyncClient(timeout=10.0) as cli:
            r = await cli.get(
                f"{GUARDIAN_URL}{path}",
                params=params,
                headers={"Authorization": f"Bearer {SERVICE_TOKEN}"},
            )
    except httpx.HTTPError as exc:
        return JSONResponse({"error": f"连接守护服务读取日志失败: {exc}"}, status_code=502)

    if r.status_code != 200:
        detail = r.json().get("error") if r.headers.get("content-type", "").startswith("application/json") else r.text[:200]
        return JSONResponse({"error": detail or "日志目标不存在或未运行"}, status_code=r.status_code)

    data = dict(r.json() if isinstance(r.json(), dict) else {})
    if "logs" in data:
        data["logs"] = scrub_secrets(str(data.get("logs") or ""))
    if isinstance(data.get("boot_logs"), dict):
        data["boot_logs"] = {
            str(k): scrub_secrets(str(v or ""))
            for k, v in data["boot_logs"].items()
        }
    return data


async def ops_diagnostics_bundle(request: Request):
    """一键导出脱敏诊断包（.zip）：含链路拨测快照、配额配置、最近异常审计与核心/目标用户容器日志，全程免 SSH。"""
    import io as _io
    import zipfile as _zipfile
    from fastapi.responses import Response

    actor, err = _require_admin(request)
    if err:
        return err
    target_user = (request.query_params.get("username") or "").strip()
    health_snap = await asyncio.to_thread(ops_health, request)
    quotas_snap = _runtime_quotas()
    recent_err_logs = [
        r for r in audit_store.list(200)
        if r.get("is_error") or "deny" in str(r.get("action") or "") or "block" in str(r.get("action") or "")
    ][:100]

    buf = _io.BytesIO()
    with _zipfile.ZipFile(buf, mode="w", compression=_zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("health.json", scrub_secrets(json.dumps(health_snap, ensure_ascii=False, indent=2)))
        zf.writestr("runtime_quotas.json", json.dumps(quotas_snap, ensure_ascii=False, indent=2))
        zf.writestr("recent_alerts.json", scrub_secrets(json.dumps(recent_err_logs, ensure_ascii=False, indent=2)))
        try:
            async with httpx.AsyncClient(timeout=6.0) as cli:
                for svc in ("hub", "platform", "model-gateway", "doc-service", "egress-proxy"):
                    try:
                        lr = await cli.get(
                            f"{GUARDIAN_URL}/logs/core",
                            params={"service": svc, "tail": "200"},
                            headers={"Authorization": f"Bearer {SERVICE_TOKEN}"},
                        )
                        if lr.status_code == 200:
                            zf.writestr(f"logs/core-{svc}.log", scrub_secrets(str(lr.json().get("logs") or "")))
                    except Exception:
                        continue
                if target_user:
                    try:
                        ur = await cli.get(
                            f"{GUARDIAN_URL}/logs/instance",
                            params={"username": target_user, "tail": "250"},
                            headers={"Authorization": f"Bearer {SERVICE_TOKEN}"},
                        )
                        if ur.status_code == 200:
                            ud = ur.json()
                            zf.writestr(f"logs/instance-{target_user}.log", scrub_secrets(str(ud.get("logs") or "")))
                            for bname, btxt in (ud.get("boot_logs") or {}).items():
                                zf.writestr(f"logs/instance-{target_user}-{bname}", scrub_secrets(str(btxt or "")))
                    except Exception:
                        pass
        except Exception:
            pass

    audit_store.record(actor, "diagnostics_export", target_user or "cluster", {})
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    fname = f"dsh-diagnostics-{ts}.zip"
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{fname}"', "Cache-Control": "no-store"},
    )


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


_AUTOMATION_USERNAME_RE = re.compile(r"^[a-zA-Z0-9._-]{1,64}$")


def _active_keep_alive_usernames() -> list[str]:
    """返回当前未停用且满足平台准入范围的有效常驻保活成员列表。"""
    out: list[str] = []
    for uname in keep_alive_store.list_usernames():
        if _is_instance_account_disabled(uname):
            continue
        if not access_store.is_platform_access_allowed(uname):
            continue
        out.append(uname)
    return out


def _ensure_keep_alive_user(username: str) -> dict:
    """对单个常驻保活成员：向 Hub 续期活跃状态，并在实例未运行且未处于拉起中时自动请求拉起。"""
    uname = str(username or "").strip()
    q_user = urllib.parse.quote(uname, safe="")
    h_user = _hub_user(uname)
    if h_user is None:
        try:
            _hub_post(f"/users/{q_user}")
        except httpx.HTTPError:
            pass
        h_user = _hub_user(uname)

    renewed = False
    try:
        ts = now_iso()
        act_resp = httpx.post(
            f"{HUB_API}/users/{q_user}/activity",
            headers={"Authorization": f"token {SERVICE_TOKEN}"},
            json={"last_activity": ts, "servers": {"": {"last_activity": ts}}},
            timeout=5.0,
        )
        renewed = 200 <= act_resp.status_code < 300
    except httpx.HTTPError:
        renewed = _post_hub_user_activity(uname)

    spawned = False
    if isinstance(h_user, dict):
        srv = (h_user.get("servers") or {}).get("") or {}
        if not srv.get("ready") and not srv.get("pending"):
            try:
                sp = _hub_post(f"/users/{q_user}/server")
                if sp.status_code in (404, 405):
                    sp = _hub_post(f"/users/{q_user}/servers/")
                spawned = sp.status_code in (200, 201, 202)
            except httpx.HTTPError:
                spawned = False
    return {"username": uname, "renewed": renewed, "spawned": spawned}


def _keep_alive_tick() -> list[dict]:
    """执行一轮常驻保活守护巡检：仅针对未停用且符合平台准入范围的保活账号。"""
    results: list[dict] = []
    for uname in _active_keep_alive_usernames():
        try:
            results.append(_ensure_keep_alive_user(uname))
        except Exception:
            results.append({"username": uname, "renewed": False, "spawned": False})
    return results


async def _keep_alive_daemon(stop_event: asyncio.Event) -> None:
    """后台常驻保活守护协程（默认每 60s 巡检一轮）。"""
    initial_delay = max(0.05, float(os.environ.get("DSH_KEEP_ALIVE_INITIAL_DELAY_SEC", "5") or 5))
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=initial_delay)
        return
    except asyncio.TimeoutError:
        pass
    while not stop_event.is_set():
        try:
            await asyncio.to_thread(_keep_alive_tick)
        except Exception:
            pass
        interval = max(1.0, float(os.environ.get("DSH_KEEP_ALIVE_INTERVAL_SEC", "60") or 60))
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
            return
        except asyncio.TimeoutError:
            continue


def api_internal_keep_alive(request: Request):
    """供 Hub idle-culler 内部读取当前生效的常驻保活用户名单（仅服务令牌可调）。"""
    auth = request.headers.get("authorization", "")
    parts = auth.split(None, 1)
    scheme = parts[0].lower() if parts else ""
    tok = parts[1].strip() if len(parts) == 2 else ""
    if scheme not in ("token", "bearer") or not tok or not SERVICE_TOKEN or not hmac.compare_digest(tok, SERVICE_TOKEN):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    return {"ok": True, "usernames": _active_keep_alive_usernames()}


def ops_list_keep_alive(request: Request):
    _, err = _require_admin(request)
    if err:
        return err
    return {
        "ok": True,
        "usernames": keep_alive_store.list_usernames(),
        "active_usernames": _active_keep_alive_usernames(),
    }


async def ops_set_keep_alive(username: str, request: Request):
    actor, err = _require_admin(request)
    if err:
        return err
    target = str(username or "").strip()
    if not _AUTOMATION_USERNAME_RE.match(target):
        return JSONResponse({"error": f"非法的用户名格式: {username}"}, status_code=400)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, status_code=400)
    if not isinstance(body, dict) or "keep_alive" not in body:
        return JSONResponse({"error": "keep_alive (bool) required"}, status_code=400)
    keep_alive = bool(body.get("keep_alive"))

    directory = _users_directory()
    from app.foundation import directory_snapshot

    snap_map = {
        u["username"]: bool(u.get("enabled", True))
        for u in (directory_snapshot(engine).get("users") or [])
        if u.get("username")
    }
    currently_listed = keep_alive_store.is_keep_alive(target)
    known_user = (
        currently_listed
        or (directory is not None and target in directory)
        or (target in snap_map)
        or (_hub_user(target) is not None)
    )
    if not known_user:
        return JSONResponse({"error": f"no such user: {target}"}, status_code=404)

    if keep_alive:
        if (
            _is_instance_account_disabled(target)
            or (directory is not None and target in directory and not directory[target])
            or (target in snap_map and not snap_map[target])
        ):
            return JSONResponse({"error": f"user disabled: {target}"}, status_code=409)
        if not access_store.is_platform_access_allowed(target):
            return JSONResponse(
                {"error": f"账号 {target} 当前未开通平台准入权限，请先纳入准入范围后再开启常驻保活", "code": "not_authorized"},
                status_code=403,
            )

    updated = keep_alive_store.set_user(actor, target, keep_alive)
    audit_store.record(
        actor,
        "instance_keep_alive_update",
        target,
        {"keep_alive": keep_alive},
    )
    if keep_alive:
        try:
            await asyncio.to_thread(_ensure_keep_alive_user, target)
        except Exception:
            pass
    return {
        "ok": True,
        "username": target,
        "keep_alive": keep_alive,
        "usernames": updated,
    }


async def api_automation_trigger(request: Request):
    """受控外部自动化唤醒、任务投递与会话续跑入口（支持主令牌与独立 ak-... 密钥恒定时间鉴权）。"""
    auth = request.headers.get("authorization", "")
    parts = auth.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return JSONResponse({"error": "Bearer token required"}, status_code=401)
    provided_token = parts[1].strip()
    if not provided_token:
        return JSONResponse({"error": "invalid bearer token"}, status_code=403)

    is_master = bool(SERVICE_TOKEN and hmac.compare_digest(provided_token, SERVICE_TOKEN))
    matched_key = None if is_master else automation_key_store.verify_and_touch(provided_token, service_id="automation")
    if not is_master and matched_key is None:
        return JSONResponse({"error": "invalid bearer token"}, status_code=403)
    if not is_master and not AutomationKeyStore.allows_scope(matched_key, "automation"):
        return JSONResponse(
            {
                "error": f"当前接入密钥「{matched_key['name']}」未开通 'automation' 自动唤醒权限",
                "code": "scope_denied",
            },
            status_code=403,
        )
    caller_label = "master-token" if is_master else f"key:{matched_key['name']}"
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)
    return await _execute_automation_trigger(request, body, caller_label)


async def _execute_automation_trigger(_request: Request | None, body: dict, caller_label: str):
    """共享外部自动化唤醒、任务投递与会话续跑执行内核（供 /api/automation/trigger 与开放网关共用）。"""
    username = str(body.get("username") or "").strip()
    if not _AUTOMATION_USERNAME_RE.match(username):
        return JSONResponse({"error": f"非法的用户名格式: {username}"}, status_code=400)

    prompt = str(body.get("prompt") or "").strip()
    raw_preset = body.get("preset_id")
    preset_id = str(raw_preset).strip() if raw_preset is not None and str(raw_preset).strip() else None
    raw_sid = body.get("session_id")
    session_id = str(raw_sid).strip() if raw_sid is not None and str(raw_sid).strip() else None
    if session_id and not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", session_id):
        return JSONResponse({"error": "非法的 session_id 格式"}, status_code=400)
    wait = bool(body.get("wait", False))
    try:
        timeout_sec = max(5, min(600, int(body.get("timeout_sec", 120) or 120)))
    except (TypeError, ValueError):
        return JSONResponse({"error": "timeout_sec 必须为整数"}, status_code=400)

    directory = await asyncio.to_thread(_users_directory)
    from app.foundation import directory_snapshot

    snap_map = {
        u["username"]: bool(u.get("enabled", True))
        for u in (directory_snapshot(engine).get("users") or [])
        if u.get("username")
    }
    h_user = await asyncio.to_thread(_hub_user, username)
    user_exists = (
        (directory is not None and username in directory)
        or (username in snap_map)
        or (h_user is not None)
    )
    if not user_exists:
        return JSONResponse(
            {"error": f"账号不存在或未授权唤醒: {username}", "code": "user_not_found"},
            status_code=403,
        )
    if (
        _is_instance_account_disabled(username)
        or (directory is not None and username in directory and not directory[username])
        or (username in snap_map and not snap_map[username])
    ):
        return JSONResponse(
            {"error": f"账号已停用，拒绝唤醒: {username}", "code": "account_disabled"},
            status_code=403,
        )
    if not access_store.is_platform_access_allowed(username):
        return JSONResponse(
            {"error": f"账号未纳入平台准入范围，拒绝唤醒: {username}", "code": "not_authorized"},
            status_code=403,
        )

    q_user = urllib.parse.quote(username, safe="")
    if h_user is None:
        try:
            await asyncio.to_thread(_hub_post, f"/users/{q_user}")
        except httpx.HTTPError:
            pass
        h_user = await asyncio.to_thread(_hub_user, username)

    srv = ((h_user or {}).get("servers") or {}).get("") or {}
    spawned = False
    if not srv.get("ready"):
        spawned = True
        if not srv.get("pending"):
            try:
                sp = await asyncio.to_thread(_hub_post, f"/users/{q_user}/server")
                if sp.status_code in (404, 405):
                    sp = await asyncio.to_thread(_hub_post, f"/users/{q_user}/servers/")
            except httpx.HTTPError as exc:
                return JSONResponse({"error": f"连接 Hub 发起实例唤醒失败: {exc}"}, status_code=503)
            if sp.status_code not in (200, 201, 202, 400):
                return JSONResponse(
                    {"error": f"Hub 拒绝拉起实例（HTTP {sp.status_code}）"},
                    status_code=502,
                )

        spawn_timeout = max(1.0, float(os.environ.get("DSH_AUTOMATION_SPAWN_TIMEOUT_SEC", "90") or 90))
        poll_interval = max(0.05, float(os.environ.get("DSH_AUTOMATION_POLL_INTERVAL_SEC", "1.0") or 1.0))
        deadline = time.monotonic() + spawn_timeout
        is_ready = False
        while time.monotonic() < deadline:
            cur_u = await asyncio.to_thread(_hub_user, username)
            cur_srv = ((cur_u or {}).get("servers") or {}).get("") or {}
            if cur_srv.get("ready") is True:
                is_ready = True
                break
            await asyncio.sleep(poll_interval)
        if not is_ready:
            audit_store.record(
                "automation",
                "automation_trigger",
                username,
                {"spawned": spawned, "ready": False, "error": "spawn_timeout"},
                preset_id=preset_id or "",
                is_error=True,
            )
            return JSONResponse(
                {"error": f"等待用户 {username} 实例就绪超时（{int(spawn_timeout)}s）", "code": "spawn_timeout"},
                status_code=504,
            )

    await asyncio.to_thread(_post_hub_user_activity, username)

    task_res = None
    if prompt:
        try:
            async with httpx.AsyncClient(timeout=max(15.0, float(timeout_sec) + 10.0)) as gcli:
                gr = await gcli.post(
                    f"{GUARDIAN_URL}/instances/run-task",
                    headers={"Authorization": f"Bearer {SERVICE_TOKEN}"},
                    json={
                        "username": username,
                        "prompt": prompt,
                        "preset_id": preset_id,
                        **({"session_id": session_id} if session_id else {}),
                        "wait": wait,
                        "timeout_sec": timeout_sec,
                    },
                )
        except httpx.HTTPError as exc:
            audit_store.record(
                "automation",
                "automation_trigger",
                username,
                {"spawned": spawned, "ready": True, "has_prompt": True, "wait": wait, "error": str(exc)[:200]},
                preset_id=preset_id or "",
                is_error=True,
            )
            return JSONResponse({"error": f"连接容器执行守护服务失败: {exc}"}, status_code=502)

        if gr.status_code >= 400:
            err_msg = (
                gr.json().get("error")
                if (gr.headers.get("content-type") or "").startswith("application/json")
                else gr.text[:240]
            ) or f"HTTP {gr.status_code}"
            audit_store.record(
                "automation",
                "automation_trigger",
                username,
                {"spawned": spawned, "ready": True, "has_prompt": True, "wait": wait, "error": str(err_msg)[:200]},
                preset_id=preset_id or "",
                is_error=True,
            )
            return JSONResponse(
                {"error": f"执行自动化任务失败: {err_msg}"},
                status_code=502 if gr.status_code >= 500 else gr.status_code,
            )
        task_res = gr.json()

    resolved_sid = (task_res.get("session_id") if isinstance(task_res, dict) else None) or session_id or ""
    audit_store.record(
        "automation",
        "automation_trigger",
        username,
        {
            "spawned": spawned,
            "ready": True,
            "has_prompt": bool(prompt),
            "prompt_len": len(prompt),
            "wait": wait,
            "caller": caller_label,
            "resumed": bool(session_id),
        },
        session_id=resolved_sid,
        preset_id=preset_id or "",
    )
    return {
        "ok": True,
        "username": username,
        "spawned": spawned,
        "ready": True,
        "session_id": resolved_sid or None,
        "task": task_res,
    }


def ops_list_automation_keys(request: Request):
    _, err = _require_admin(request)
    if err:
        return err
    return {
        "ok": True,
        "public_origin": PUBLIC_ORIGIN,
        "endpoint": f"{PUBLIC_ORIGIN}/services/platform/api/automation/trigger",
        "open_gateway_base": f"{PUBLIC_ORIGIN}/services/platform/api/open/v1",
        "available_scopes": [d["id"] for d in open_capability_registry.list_definitions()],
        "items": automation_key_store.list_keys(),
    }


async def ops_create_automation_key(request: Request):
    actor, err = _require_admin(request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
    name = str((body or {}).get("name") or "").strip() if isinstance(body, dict) else ""
    raw_scopes = body.get("scopes") if isinstance(body, dict) and "scopes" in body else None
    try:
        item, raw_token = automation_key_store.create_key(actor, name, scopes=raw_scopes)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    audit_store.record(
        actor,
        "automation_key_create",
        item["name"],
        {"key_id": item["id"], "prefix": item["prefix"], "scopes": item["scopes"]},
    )
    return {"ok": True, "item": item, "api_key": raw_token}


async def ops_update_automation_key(key_id: str, request: Request):
    actor, err = _require_admin(request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "请求体必须是合法 JSON"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "请求体必须是 JSON 对象"}, status_code=400)
    try:
        updated = automation_key_store.update_key(
            actor,
            key_id,
            scopes=body.get("scopes") if "scopes" in body else None,
            name=body.get("name") if "name" in body else None,
        )
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    if updated is None:
        return JSONResponse({"error": "未找到该接入密钥"}, status_code=404)
    audit_store.record(
        actor,
        "automation_key_update",
        updated["name"],
        {"key_id": updated["id"], "scopes": updated["scopes"]},
    )
    return {"ok": True, "item": updated}


def ops_revoke_automation_key(key_id: str, request: Request):
    actor, err = _require_admin(request)
    if err:
        return err
    removed = automation_key_store.revoke_key(actor, key_id)
    if removed is None:
        return JSONResponse({"error": "未找到该自动化接入密钥"}, status_code=404)
    audit_store.record(
        actor,
        "automation_key_revoke",
        removed["name"],
        {"key_id": removed["id"], "prefix": removed["prefix"]},
    )
    return {"ok": True, "revoked": removed}


def _load_migration_tool_module():
    import importlib.util
    from pathlib import Path

    candidates = [
        Path("/app/migration-tool.py"),
        Path(__file__).resolve().parents[2] / "migration-tool.py",
    ]
    for p in candidates:
        if p.is_file():
            spec = importlib.util.spec_from_file_location("dsh_migration_tool", p)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                return mod
    raise RuntimeError("未找到 migration-tool.py 备份模块")


async def ops_export_backup(request: Request):
    actor, err = _require_admin(request)
    if err:
        return err
    import datetime as _dt
    import tempfile
    from pathlib import Path

    def _build_archive() -> tuple[bytes, dict]:
        mod = _load_migration_tool_module()
        with tempfile.TemporaryDirectory(prefix="dsh-ops-backup-") as td:
            out_tar = Path(td) / "dsh-logical-backup.tar.gz"
            manifest = mod.export_migration(out_tar, sa_engine=engine, skip_volumes=True)
            return out_tar.read_bytes(), manifest

    try:
        tar_bytes, manifest = await asyncio.to_thread(_build_archive)
    except Exception as exc:
        return JSONResponse({"error": f"生成逻辑备份归档失败: {exc}"}, status_code=500)

    sh_tz = _dt.timezone(_dt.timedelta(hours=8))
    stamp = _dt.datetime.now(sh_tz).strftime("%Y%m%d-%H%M%S")
    fname = f"dsh-platform-backup-{stamp}.tar.gz"
    total_rows = sum(int(v or 0) for v in (manifest.get("tables") or {}).values())
    audit_store.record(
        actor,
        "backup_export",
        fname,
        {"tables": len(manifest.get("tables") or {}), "rows": total_rows, "size_bytes": len(tar_bytes)},
    )
    return Response(
        content=tar_bytes,
        media_type="application/gzip",
        headers={
            "Content-Disposition": f'attachment; filename="{fname}"',
            "Cache-Control": "no-store",
        },
    )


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
    doc_defn = open_capability_registry.get_definition("doc")
    doc_urls = (doc_defn or {}).get("urls") or []
    checks.append((
        "doc-service",
        (doc_urls[0].rstrip("/") + "/healthz") if doc_urls else None,
        True,
    ))
    if os.environ.get("DSH_IDP", "").strip().lower() == "isc":
        isc_base = os.environ.get("DSH_ISC_BASE", "").rstrip("/")
        checks.append((
            "isc",
            f"{isc_base}/isc_sso/login" if isc_base else None,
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
        "doc-service": "公共离线文档服务",
        "isc": "统一身份认证",
    }
    titles = {
        **builtin_titles,
        **{s["name"]: s.get("title") or "" for s in ServiceStore(engine).list() if s.get("title")},
    }
    for s in out_services:
        s["title"] = titles.get(s["name"], "")
    return {"services": out_services}


# ---- 唯一模型网关运营：员工端收敛为唯一逻辑模型（dsh-default / 渝电光明），后台维护主备池与热切换 ----

_LITELLM = os.environ.get(
    "DSH_MODEL_GATEWAY_URL", "http://model-gateway:4000").rstrip("/")
_LITELLM_KEY = os.environ.get("LITELLM_MASTER_KEY", "")


_DEFAULT_MODEL_TIERS = [
    {
        "id": "dsh-default",
        "name": "渝电光明 · 主力通用池",
        "default": "intranet-chat",
        "contextWindow": 200000,
    },
    {
        "id": "dsh-fast",
        "name": "渝电光明 · 轻量快答池",
        "fallbackTier": "dsh-default",
        "contextWindow": 128000,
    },
    {
        "id": "dsh-vl",
        "name": "渝电光明 · 多模态视觉池",
        "fallbackTier": "dsh-default",
        "contextWindow": 128000,
    },
]


def _tier_defs() -> list:
    try:
        tiers = json.loads(os.environ.get("DSH_MODEL_TIERS") or "[]")
    except ValueError:
        tiers = []
    valid = [t for t in tiers if isinstance(t, dict) and t.get("id")]
    if not valid:
        return [dict(x) for x in _DEFAULT_MODEL_TIERS]
    return valid


def _primary_model_id() -> str:
    defs = _tier_defs()
    for t in defs:
        if t["id"] == "dsh-default":
            return "dsh-default"
    return defs[0]["id"]


def _normalize_model_api_base(raw_url: str) -> str:
    """将完整端点（如 .../chat/completions）或 OpenAI 根路径统一规整为 LiteLLM api_base，零厂商后缀强加。"""
    clean = str(raw_url or "").strip().rstrip("/")
    if clean.endswith("/chat/completions"):
        clean = clean[: -len("/chat/completions")].rstrip("/")
    return clean


def _merge_model_headers(raw_headers, prev_headers: dict | None = None) -> dict[str, str]:
    """合并上游模型节点自定义鉴权/路由 Header 字典：对 ****** 掩码占位自动继承已存密文。"""
    prev = prev_headers if isinstance(prev_headers, dict) else {}
    incoming = raw_headers if isinstance(raw_headers, dict) else {}
    clean: dict[str, str] = {}
    for k, v in incoming.items():
        ck = str(k or "").strip()[:80]
        if not ck or any(ch in ck for ch in ("\r", "\n", ":")):
            continue
        sv = str(v if v is not None else "")[:512]
        if any(ch in sv for ch in ("\r", "\n")):
            continue
        if sv in ("******", "") and ck in prev:
            clean[ck] = str(prev[ck])[:512]
        elif sv and sv != "******":
            clean[ck] = sv
    return clean


def _mask_model_headers(headers) -> dict[str, str]:
    if not isinstance(headers, dict):
        return {}
    return {str(k): "******" for k in headers if str(k).strip()}


def _pool() -> dict:
    """池 = 部署侧 LLM_MODELS 播种 + 运营台加的模型节点（存平台库，支持完整端点 URL、自定义 Header 字典与权重）。"""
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


def _tier_routes() -> dict[str, list[str]]:
    """读取各逻辑模型池显式绑定的 1~N 个上游节点列表（支持多节点加权负载均衡）。"""
    from app.foundation import ConfigStore

    all_cfg = ConfigStore(engine).get_all()
    try:
        saved_routes = json.loads(all_cfg.get("model_pool_routes") or "{}")
    except ValueError:
        saved_routes = {}
    try:
        saved_single = json.loads(all_cfg.get("model_tiers") or "{}")
    except ValueError:
        saved_single = {}
    pool_map = _pool()
    first = next(iter(pool_map), "")
    routes: dict[str, list[str]] = {}
    for t in _tier_defs():
        tid = t["id"]
        raw_r = saved_routes.get(tid)
        nodes: list[str] = []
        if isinstance(raw_r, list):
            nodes = [str(x).strip() for x in raw_r if str(x).strip() in pool_map]
        elif tid in saved_single and str(saved_single[tid]).strip() in pool_map:
            nodes = [str(saved_single[tid]).strip()]
        elif t.get("default") and str(t["default"]).strip() in pool_map:
            nodes = [str(t["default"]).strip()]
        elif not t.get("fallbackTier") and first:
            nodes = [first]
        # 去重保序
        dedup: list[str] = []
        for nid in nodes:
            if nid not in dedup:
                dedup.append(nid)
        routes[tid] = dedup
    return routes


def _effective_tier_routes() -> tuple[dict[str, list[str]], dict[str, str]]:
    """计算各逻辑模型池实际生效的节点列表（未单独配节点的 dsh-fast / dsh-vl 自动回退至 dsh-default 主力池）。"""
    explicit = _tier_routes()
    primary_id = _primary_model_id()
    first = next(iter(_pool()), "")
    primary_nodes = explicit.get(primary_id) or ([first] if first else [])
    effective: dict[str, list[str]] = {}
    inherited_from: dict[str, str] = {}
    for t in _tier_defs():
        tid = t["id"]
        own = explicit.get(tid) or []
        if own:
            effective[tid] = list(own)
        else:
            fb = str(t.get("fallbackTier") or primary_id).strip() or primary_id
            effective[tid] = list(explicit.get(fb) or primary_nodes)
            if tid != fb and effective[tid]:
                inherited_from[tid] = fb
    return effective, inherited_from


def _tier_map() -> dict:
    eff, _ = _effective_tier_routes()
    return {tid: (nodes[0] if nodes else "") for tid, nodes in eff.items()}


def _backup_pool_id() -> str:
    from app.foundation import ConfigStore

    val = (ConfigStore(engine).get_all().get("model_backup") or "").strip()
    return val if val in _pool() else ""


def _litellm(method: str, path: str, body=None) -> httpx.Response:
    return httpx.request(
        method, f"{_LITELLM}{path}",
        headers={"Authorization": f"Bearer {_LITELLM_KEY}"},
        json=body, timeout=15)


def _litellm_params_for_node(m: dict) -> dict:
    raw_url = str(m.get("endpoint_url") or m.get("base_url") or "").strip()
    api_base = _normalize_model_api_base(raw_url) if raw_url else "os.environ/LLM_UPSTREAM_BASE_URL"
    env_extra: dict[str, str] = {}
    raw_env_extra = (os.environ.get("LLM_UPSTREAM_EXTRA_HEADERS") or "").strip()
    if raw_env_extra:
        try:
            parsed = json.loads(raw_env_extra)
            if isinstance(parsed, dict):
                env_extra = {str(k): str(v) for k, v in parsed.items() if str(k).strip()}
        except ValueError:
            pass
    node_hdrs = m.get("headers") if isinstance(m.get("headers"), dict) else {}
    merged_hdrs = {
        **env_extra,
        **{str(k).strip(): str(v) for k, v in node_hdrs.items() if str(k).strip()},
    }
    raw_key = str(m.get("api_key") or "").strip()
    if raw_key:
        api_key = raw_key
    elif merged_hdrs:
        api_key = "custom-header-auth"
    else:
        api_key = "os.environ/LLM_UPSTREAM_API_KEY"
    params: dict = {
        "model": f"openai/{m['upstream']}",
        "api_base": api_base,
        "api_key": api_key,
    }
    if merged_hdrs:
        params["extra_headers"] = merged_hdrs
    elif raw_env_extra and not env_extra:
        params["extra_headers"] = "os.environ/LLM_UPSTREAM_EXTRA_HEADERS"
    try:
        weight = int(m.get("weight") or 1)
    except (TypeError, ValueError):
        weight = 1
    if weight > 1:
        params["weight"] = min(weight, 100)
    return params


def _apply_tier_nodes(tier_id: str, pool_ids: list[str]) -> str | None:
    """将逻辑模型池同步至 LiteLLM：先清该 model_name 旧部署，再逐节点注册以实现多节点加权负载均衡与故障转移。"""
    pool_map = _pool()
    valid_nodes = [pid for pid in pool_ids if pid in pool_map]
    if not valid_nodes:
        return f"模型池节点为空或不存在: {pool_ids}"
    try:
        info = _litellm("GET", "/model/info")
        if info.status_code == 200:
            for d in info.json().get("data") or []:
                if d.get("model_name") == tier_id:
                    _litellm("POST", "/model/delete",
                             {"id": (d.get("model_info") or {}).get("id")})
        for pid in valid_nodes:
            params = _litellm_params_for_node(pool_map[pid])
            r = _litellm("POST", "/model/new",
                         {"model_name": tier_id, "litellm_params": params})
            if r.status_code != 200:
                return f"model/new({pid}) HTTP {r.status_code}: {r.text[:150]}"
    except httpx.HTTPError as exc:
        return str(exc)[:200]
    return None


def _apply_tier(tier_id: str, pool_id: str | list[str]) -> str | None:
    nodes = [pool_id] if isinstance(pool_id, str) else list(pool_id)
    return _apply_tier_nodes(tier_id, nodes)


def _apply_tiers() -> None:
    eff, _ = _effective_tier_routes()
    primary_id = _primary_model_id()
    primary_nodes = eff.get(primary_id) or ([next(iter(_pool()), "")] if _pool() else [])
    for tier_id, node_ids in eff.items():
        if not node_ids:
            continue
        err = _apply_tier_nodes(tier_id, node_ids)
        if err:
            print(f"[model-gateway] {tier_id}→{node_ids} 应用失败: {err}",
                  flush=True)
    if primary_nodes and "dsh-default" not in eff:
        _apply_tier_nodes("dsh-default", primary_nodes)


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
    explicit_routes = _tier_routes()
    eff_routes, inherited_from = _effective_tier_routes()
    tmap = {tid: (nodes[0] if nodes else "") for tid, nodes in eff_routes.items()}
    primary_id = _primary_model_id()
    return {
        "primary_id": primary_id,
        "backup_pool": _backup_pool_id(),
        "tiers": [
            {
                "id": t["id"],
                "name": t.get("name", t["id"]),
                "contextWindow": t.get("contextWindow"),
                "fallbackTier": t.get("fallbackTier") or "",
                "inherited_from": inherited_from.get(t["id"], ""),
            }
            for t in _tier_defs()
        ],
        # api_key 与自定义 headers 密文值永不出服务端
        "pool": [
            {
                "id": k,
                "name": m.get("name", k),
                "upstream": m["upstream"],
                "source": "env" if k in env_ids else "console",
                "base_url": m.get("base_url", ""),
                "endpoint_url": m.get("endpoint_url") or m.get("base_url", ""),
                "weight": int(m.get("weight") or 1),
                "has_api_key": bool(m.get("api_key")),
                "headers": _mask_model_headers(m.get("headers")),
                "contextWindow": m.get("contextWindow", ""),
            }
            for k, m in _pool().items()
        ],
        "mapping": tmap,
        "pool_routes": explicit_routes,
        "effective_routes": eff_routes,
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


_FORBIDDEN_MODEL_PROBE_HOSTS = {
    "localhost",
    "platform",
    "hub",
    "platform-db",
    "litellm-db",
    "verdaccio",
    "pypi",
    "egress-proxy",
    "mock-isc",
}


def _validate_upstream_model_base_url(raw_url: str) -> tuple[str | None, str | None]:
    """校验待探测的上游模型接口地址，允许内网私网地址，阻断回环、元数据与平台内部核心面。"""
    cleaned = str(raw_url or "").strip().rstrip("/")
    if not cleaned:
        return None, "请先填写上游接口地址（例如 http://10.185.66.98:11434/v1）"
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None, "接口地址要以 http(s):// 开头且包含有效主机地址"
    if parsed.username or parsed.password:
        return None, "接口地址中不得内嵌账号或口令"
    host = parsed.hostname.lower()
    if host in _FORBIDDEN_MODEL_PROBE_HOSTS:
        return None, f"安全策略禁止探测平台内部或本地回环地址：{host}"
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None
    if ip_obj is not None and (
        ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_unspecified
    ):
        return None, f"安全策略禁止探测回环或链路本地地址：{host}"
    return cleaned, None


def _extract_discovered_model_ids(payload: object) -> list[str]:
    """兼容 OpenAI /v1/models（{data:[{id}]}）、{models:[{id|name}]} 与纯数组返回格式。"""
    raw_items: list = []
    if isinstance(payload, dict):
        if isinstance(payload.get("data"), list):
            raw_items = payload["data"]
        elif isinstance(payload.get("models"), list):
            raw_items = payload["models"]
        else:
            raise ValueError("上游响应缺少 data/models 模型数组字段")
    elif isinstance(payload, list):
        raw_items = payload
    else:
        raise ValueError("上游模型列表响应格式不正确")

    seen: set[str] = set()
    models: list[str] = []
    for item in raw_items:
        if isinstance(item, dict):
            mid = str(item.get("id") or item.get("model") or item.get("name") or "").strip()
        elif isinstance(item, str):
            mid = item.strip()
        else:
            mid = ""
        if mid and mid not in seen:
            seen.add(mid)
            models.append(mid[:200])
            if len(models) >= 200:
                break
    return models


async def ops_discover_pool_models(request: Request):
    """由平台服务端代发 GET {base_url}/models 探测上游可用模型列表（密钥不出服务端、绝不回显）。"""
    name, err = _require_admin(request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, 400)

    raw_probe_url = str(body.get("endpoint_url") or body.get("base_url") or "").strip()
    clean_base, url_err = _validate_upstream_model_base_url(raw_probe_url)
    if url_err or not clean_base:
        return JSONResponse({"error": url_err or "无效的上游接口地址"}, 400)
    clean_base = _normalize_model_api_base(clean_base)

    existing_node = _pool().get(str(body.get("model_id") or "").strip()) or {}
    api_key = str(body.get("api_key") or "").strip()
    if api_key == "******":
        api_key = str(existing_node.get("api_key") or "").strip()
    custom_hdrs = _merge_model_headers(body.get("headers"), existing_node.get("headers"))
    headers = {"Accept": "application/json", **custom_hdrs}
    if api_key and not any(k.lower() == "authorization" for k in headers):
        headers["Authorization"] = f"Bearer {api_key}"

    if clean_base.endswith("/models"):
        candidates = [(clean_base, clean_base[:-len("/models")] or clean_base)]
    elif clean_base.endswith("/v1"):
        candidates = [(f"{clean_base}/models", clean_base)]
    else:
        candidates = [
            (f"{clean_base}/v1/models", f"{clean_base}/v1"),
            (f"{clean_base}/models", clean_base),
        ]

    started = time.time()
    used_endpoint = candidates[0][0]
    normalized_base = candidates[0][1]
    resp = None
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
            for idx, (ep, norm_base) in enumerate(candidates):
                used_endpoint = ep
                normalized_base = norm_base
                resp = await client.get(ep, headers=headers)
                if resp.status_code == 404 and idx + 1 < len(candidates):
                    continue
                break
    except httpx.HTTPError as exc:
        safe_err = scrub_secrets(str(exc))[:200]
        if api_key:
            safe_err = safe_err.replace(api_key, "[REDACTED]")
        return JSONResponse({"error": f"连接上游模型服务失败：{safe_err}"}, 502)

    elapsed_ms = int((time.time() - started) * 1000)
    if resp is None:
        return JSONResponse({"error": "探测上游模型服务失败"}, 502)
    if resp.status_code in (401, 403):
        return JSONResponse(
            {"error": f"上游模型接口鉴权未通过（HTTP {resp.status_code}），请检查调用密钥"},
            400,
        )
    if resp.status_code == 404:
        return JSONResponse(
            {"error": "上游未提供 OpenAI 兼容 /models 接口（HTTP 404），请核对接口地址（通常以 /v1 结尾）"},
            502,
        )
    if resp.status_code >= 400:
        return JSONResponse(
            {"error": f"上游模型列表接口返回异常（HTTP {resp.status_code}）"},
            502,
        )

    try:
        payload = resp.json()
    except ValueError:
        return JSONResponse(
            {"error": "上游返回了非 JSON 内容（例如 HTML 登录页），请确认接口地址指向 OpenAI 兼容 API 根路径（通常以 /v1 结尾）"},
            502,
        )

    try:
        models = _extract_discovered_model_ids(payload)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, 502)

    audit_store.record(
        name,
        "model_pool_discover",
        used_endpoint[:120],
        {"count": len(models), "ms": elapsed_ms},
    )
    return {
        "ok": True,
        "endpoint": used_endpoint,
        "normalized_base_url": normalized_base,
        "ms": elapsed_ms,
        "models": models,
    }


async def ops_add_pool_model(request: Request):
    """新增模型池上游节点：支持完整端点 URL（不强制拼接 /V2）、自定义鉴权 Headers 字典与负载均衡权重。"""
    name, err = _require_admin(request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, 400)
    mid = str(body.get("id") or "").strip()
    upstream = str(body.get("upstream") or "").strip()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,60}", mid):
        return JSONResponse({"error": "节点 id 只能使用小写字母、数字、连字符或下划线"}, 400)
    if not upstream or len(upstream) > 200:
        return JSONResponse({"error": "要填真实上游模型名"}, 400)
    if mid in _pool():
        return JSONResponse({"error": f"池里已有 {mid}"}, 409)
    raw_ep = str(body.get("endpoint_url") or body.get("base_url") or "").strip().rstrip("/")
    if raw_ep:
        valid_ep, ep_err = _validate_upstream_model_base_url(raw_ep)
        if ep_err or not valid_ep:
            return JSONResponse({"error": ep_err or "接口地址不合法"}, 400)
        raw_ep = valid_ep
    norm_base = _normalize_model_api_base(raw_ep) if raw_ep else ""
    try:
        weight = max(1, min(100, int(body.get("weight") or 1)))
    except (TypeError, ValueError):
        weight = 1
    custom_headers = _merge_model_headers(body.get("headers"), None)

    entry: dict = {
        "id": mid,
        "name": str(body.get("name") or mid)[:80],
        "upstream": upstream,
        "weight": weight,
    }
    if raw_ep:
        entry["endpoint_url"] = raw_ep
        entry["base_url"] = norm_base
    raw_key = str(body.get("api_key") or "").strip()
    if raw_key and raw_key != "******":
        entry["api_key"] = raw_key
    if custom_headers:
        entry["headers"] = custom_headers
    if body.get("contextWindow"):
        entry["contextWindow"] = body["contextWindow"]
    if body.get("maxOutput"):
        entry["maxOutput"] = body["maxOutput"]
    from app.foundation import ConfigStore

    stored = _pool_stored()
    stored.append(entry)
    ConfigStore(engine).set(name, "model_pool", json.dumps(stored, ensure_ascii=False))
    audit_store.record(
        name,
        "model_pool_add",
        mid,
        {
            "upstream": upstream,
            "own_upstream": bool(raw_ep),
            "weight": weight,
            "header_keys": sorted(custom_headers.keys()),
        },
    )
    safe_model = {k: v for k, v in entry.items() if k not in ("api_key", "headers")}
    safe_model["has_api_key"] = bool(entry.get("api_key"))
    safe_model["headers"] = _mask_model_headers(entry.get("headers"))
    return {"ok": True, "model": safe_model}


async def ops_update_pool_model(model_id: str, request: Request):
    """编辑已有台加模型节点（保留 ****** 未改动的密钥与自定义 Header，并热重放所有关联逻辑模型池）。"""
    name, err = _require_admin(request)
    if err:
        return err
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "bad json"}, 400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "bad json"}, 400)
    from app.foundation import ConfigStore

    stored = _pool_stored()
    idx = next((i for i, x in enumerate(stored) if x.get("id") == model_id), -1)
    if idx < 0:
        return JSONResponse({"error": "未找到对应的台加模型节点（部署侧基底不可改）"}, 404)
    prev = dict(stored[idx])
    upstream = str(body.get("upstream") if "upstream" in body else prev.get("upstream") or "").strip()
    if not upstream or len(upstream) > 200:
        return JSONResponse({"error": "要填真实上游模型名"}, 400)
    raw_ep = (
        str(body.get("endpoint_url") if "endpoint_url" in body else body.get("base_url", prev.get("endpoint_url") or prev.get("base_url") or ""))
        .strip()
        .rstrip("/")
    )
    if raw_ep:
        valid_ep, ep_err = _validate_upstream_model_base_url(raw_ep)
        if ep_err or not valid_ep:
            return JSONResponse({"error": ep_err or "接口地址不合法"}, 400)
        raw_ep = valid_ep
    try:
        weight = max(1, min(100, int(body.get("weight", prev.get("weight") or 1))))
    except (TypeError, ValueError):
        weight = 1

    updated: dict = {
        "id": model_id,
        "name": str(body.get("name") or prev.get("name") or model_id)[:80],
        "upstream": upstream,
        "weight": weight,
    }
    if raw_ep:
        updated["endpoint_url"] = raw_ep
        updated["base_url"] = _normalize_model_api_base(raw_ep)
    if "api_key" in body:
        rk = str(body.get("api_key") or "").strip()
        if rk == "******" and prev.get("api_key"):
            updated["api_key"] = prev["api_key"]
        elif rk and rk != "******":
            updated["api_key"] = rk
    elif prev.get("api_key"):
        updated["api_key"] = prev["api_key"]

    merged_hdrs = (
        _merge_model_headers(body.get("headers"), prev.get("headers"))
        if "headers" in body
        else (dict(prev["headers"]) if isinstance(prev.get("headers"), dict) else {})
    )
    if merged_hdrs:
        updated["headers"] = merged_hdrs
    if body.get("contextWindow", prev.get("contextWindow")):
        updated["contextWindow"] = body.get("contextWindow", prev.get("contextWindow"))
    if body.get("maxOutput", prev.get("maxOutput")):
        updated["maxOutput"] = body.get("maxOutput", prev.get("maxOutput"))

    stored[idx] = updated
    ConfigStore(engine).set(name, "model_pool", json.dumps(stored, ensure_ascii=False))
    eff_routes, _ = _effective_tier_routes()
    for tid, nids in eff_routes.items():
        if model_id in nids:
            _apply_tier_nodes(tid, nids)
    audit_store.record(
        name,
        "model_pool_update",
        model_id,
        {"upstream": upstream, "weight": weight, "header_keys": sorted(merged_hdrs.keys())},
    )
    safe_model = {k: v for k, v in updated.items() if k not in ("api_key", "headers")}
    safe_model["has_api_key"] = bool(updated.get("api_key"))
    safe_model["headers"] = _mask_model_headers(updated.get("headers"))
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
    referenced_in_routes = any(model_id in nids for nids in _tier_routes().values())
    if referenced_in_routes or model_id in _tier_map().values() or model_id == _backup_pool_id():
        return JSONResponse(
            {"error": f"{model_id} 正被逻辑模型池或热备映射引用，请先调整路由池后再移除"}, 409)
    ConfigStore(engine).set(name, "model_pool", json.dumps(rest, ensure_ascii=False))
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

    raw_routes = body.get("pool_routes")
    raw_mapping = body.get("mapping")
    if not raw_routes and not raw_mapping and body.get("primary_pool"):
        raw_mapping = {_primary_model_id(): str(body["primary_pool"]).strip()}

    wanted_routes: dict[str, list[str]] = {}
    if isinstance(raw_routes, dict):
        for tid, val in raw_routes.items():
            if isinstance(val, list):
                wanted_routes[str(tid)] = [str(x).strip() for x in val if str(x).strip()]
            elif isinstance(val, str):
                wanted_routes[str(tid)] = [val.strip()] if val.strip() else []
    if isinstance(raw_mapping, dict):
        for tid, val in raw_mapping.items():
            if str(tid) in wanted_routes:
                continue
            if isinstance(val, list):
                wanted_routes[str(tid)] = [str(x).strip() for x in val if str(x).strip()]
            elif isinstance(val, str) and val.strip():
                wanted_routes[str(tid)] = [val.strip()]

    if not wanted_routes:
        return JSONResponse(
            {"error": "mapping 或 pool_routes 不能为空", "code": "invalid_mapping"}, 400)
    valid_tiers = {t["id"]: t for t in _tier_defs()}
    bad_tier = [t for t in wanted_routes if t not in valid_tiers]
    if bad_tier:
        return JSONResponse(
            {"error": f"未知逻辑模型池: {', '.join(bad_tier)}"}, 400)
    pool_map = _pool()
    bad_pool = [
        p
        for nlist in wanted_routes.values()
        for p in nlist
        if p not in pool_map
    ]
    if bad_pool:
        return JSONResponse(
            {"error": f"池里没有: {', '.join(sorted(set(bad_pool)))}"}, 400)
    primary_id = _primary_model_id()
    if primary_id in wanted_routes and not wanted_routes[primary_id]:
        return JSONResponse(
            {"error": f"主力通用池 {primary_id} 至少需要绑定 1 个上游节点"}, 400)
    if "backup_pool" in body:
        bp = str(body.get("backup_pool") or "").strip()
        if bp and bp not in pool_map:
            return JSONResponse({"error": f"模型池里没有热备模型: {bp}"}, 400)
        ConfigStore(engine).set(name, "model_backup", bp)
        audit_store.record(name, "model_backup", primary_id, {"backup": bp})

    explicit_routes = _tier_routes()
    for tid, nlist in wanted_routes.items():
        dedup = []
        for x in nlist:
            if x not in dedup:
                dedup.append(x)
        explicit_routes[tid] = dedup
    ConfigStore(engine).set(name, "model_pool_routes", json.dumps(explicit_routes, ensure_ascii=False))
    eff_routes, _ = _effective_tier_routes()
    single_map = {tid: (nids[0] if nids else "") for tid, nids in eff_routes.items()}
    ConfigStore(engine).set(name, "model_tiers", json.dumps(single_map, ensure_ascii=False))

    errors = {}
    for tier, nids in eff_routes.items():
        if not nids:
            continue
        err = _apply_tier_nodes(tier, nids)
        if tier in wanted_routes:
            audit_store.record(
                name, "model_tier", tier, {"pool": nids[0], "nodes": nids, "err": err or ""})
        if err:
            errors[tier] = err
    if errors:
        return JSONResponse(
            {"ok": False, "error": f"已存路由池但网关热更新失败: {errors}"},
            502)
    applied_single = {tid: (eff_routes.get(tid) or [""])[0] for tid in wanted_routes}
    return {
        "ok": True,
        "applied": applied_single,
        "pool_routes": explicit_routes,
        "effective_routes": eff_routes,
        "backup_pool": _backup_pool_id(),
    }


async def ops_swap_backup(request: Request):
    """一键主备热切换：将唯一主力逻辑池的主用节点与热备节点对调并即时热更新 LiteLLM，员工侧零感知。"""
    name, err = _require_admin(request)
    if err:
        return err
    from app.foundation import ConfigStore

    primary_id = _primary_model_id()
    explicit_routes = _tier_routes()
    cur_nodes = list(explicit_routes.get(primary_id) or [])
    cur_primary = cur_nodes[0] if cur_nodes else (_tier_map().get(primary_id) or "")
    cur_backup = _backup_pool_id()
    if not cur_backup:
        return JSONResponse({"error": "尚未配置热备模型，请先在下拉框选择热备池模型并保存"}, 400)
    if cur_backup == cur_primary:
        return JSONResponse({"error": "当前热备模型与主用模型相同，无需切换"}, 400)

    new_nodes = [cur_backup] + [x for x in cur_nodes[1:] if x != cur_backup]
    explicit_routes[primary_id] = new_nodes
    ConfigStore(engine).set(name, "model_pool_routes", json.dumps(explicit_routes, ensure_ascii=False))
    eff_routes, _ = _effective_tier_routes()
    single_map = {tid: (nids[0] if nids else "") for tid, nids in eff_routes.items()}
    ConfigStore(engine).set(name, "model_tiers", json.dumps(single_map, ensure_ascii=False))
    ConfigStore(engine).set(name, "model_backup", cur_primary)
    err_msg = None
    for tid, nids in eff_routes.items():
        if nids:
            e = _apply_tier_nodes(tid, nids)
            if e and not err_msg:
                err_msg = e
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
    keep_alive_set = set(_active_keep_alive_usernames())
    if users.status_code == 200:
        for u in users.json():
            total += 1
            uname = u.get("name") or ""
            servers = (u.get("servers") or {}).values()
            if not any(s.get("ready") for s in servers):
                continue
            running += 1
            if uname in keep_alive_set:
                continue
            last = u.get("last_activity")
            try:
                seen = datetime.datetime.fromisoformat(
                    str(last).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                continue
            if seen < idle_after:
                idle_names.append(uname)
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
    catalog_titles: dict[str, str] = {"standard": "通用助手"}
    try:
        preset_canon: dict[str, tuple[str, str]] = {"standard": ("standard", "通用助手")}
        for crow in catalog_store.list_all():
            item_key = str(crow["item"])
            title_val = str(crow["title"] or item_key)
            catalog_titles[item_key] = title_val
            short_key = item_key.split("/")[-1]
            catalog_titles.setdefault(short_key, title_val)
            if crow.get("category") == "preset":
                pid = str((crow.get("spec") or {}).get("presetId") or "").strip()
                aliases = {item_key, short_key}
                if pid:
                    aliases.add(pid)
                if short_key.startswith("preset-"):
                    aliases.add(short_key[7:])
                for ak in aliases:
                    if ak:
                        preset_canon[ak] = (item_key, title_val)
                        catalog_titles[ak] = title_val
        with engine.connect() as conn:
            tp_rows = conn.execute(
                text(
                    "SELECT preset_id, COUNT(*) AS cnt, COUNT(DISTINCT session_id) AS sess_cnt"
                    " FROM action_log"
                    " WHERE preset_id IS NOT NULL AND preset_id <> ''"
                    " GROUP BY preset_id"
                    " ORDER BY cnt DESC"
                )
            ).all()
        merged_presets: dict[str, dict] = {}
        for r_tp in tp_rows:
            pid = str(r_tp.preset_id)
            if pid not in preset_canon:
                continue
            canon_id, canon_title = preset_canon[pid]
            bucket = merged_presets.setdefault(
                canon_id,
                {"preset_id": canon_id, "title": canon_title, "count": 0, "sessions": 0},
            )
            bucket["count"] += int(r_tp.cnt or 0)
            bucket["sessions"] += int(r_tp.sess_cnt or 0)
        top_presets = sorted(
            merged_presets.values(),
            key=lambda x: (-x["count"], x["preset_id"]),
        )[:6]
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
        "catalog_titles": catalog_titles,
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
    mem = (os.environ.get("DSH_INSTANCE_MEM_LIMIT", "3g") or "3g").strip().lower()
    if not _MEM_SPEC_RE.match(mem):
        mem = "3g"
    try:
        pids = int(os.environ.get("DSH_INSTANCE_PIDS_LIMIT", "512") or 512)
    except ValueError:
        pids = 512
    try:
        max_conc = int(os.environ.get("DSH_MAX_CONCURRENT_INSTANCES", "0") or 0)
    except ValueError:
        max_conc = 0
    try:
        raw_idle_s = int(os.environ.get("DSH_IDLE_TIMEOUT", "7200") or 7200)
        idle_m = max(1, max(60, raw_idle_s) // 60)
    except ValueError:
        idle_m = 120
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
    keep_alive_set = set(_active_keep_alive_usernames())
    for u in users.json():
        uname = u.get("name") or ""
        if uname in keep_alive_set:
            continue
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
    keep_alive_set = set(keep_alive_store.list_usernames())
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
            "keep_alive": n in keep_alive_set,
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
    )
    register_security_routes(
        app,
        prefix,
        egress=egress_store,
        frames=frame_store,
        audit=audit_store,
        identify=_identify,
        roles_of=_roles_of,
        service_token=SERVICE_TOKEN,
    )
    register_help_routes(app, prefix)
    register_service_center_routes(
        app,
        prefix,
        registry=open_capability_registry,
        automation_keys=automation_key_store,
        services=service_store,
        identify=_identify,
        service_token=SERVICE_TOKEN,
        public_origin=PUBLIC_ORIGIN,
        service_path=SERVICE_PATH,
    )
    register_open_gateway_routes(
        app,
        prefix,
        engine=engine,
        registry=open_capability_registry,
        automation_keys=automation_key_store,
        services=service_store,
        audit=audit_store,
        identify=_identify,
        require_admin=_require_admin,
        roles_of=_roles_of,
        service_token=SERVICE_TOKEN,
        public_origin=PUBLIC_ORIGIN,
        llm_gateway_url_fn=lambda: (
            os.environ.get("DSH_LLM_GATEWAY_URL")
            or f"{os.environ.get('DSH_MODEL_GATEWAY_URL', 'http://model-gateway:4000').rstrip('/').removesuffix('/v1')}/v1"
        ),
        llm_gateway_key_fn=lambda: _LITELLM_KEY,
        primary_model_fn=lambda: _tier_map().get("dsh-default", ""),
        model_tiers_snapshot_fn=lambda: {
            "tiers": _tier_defs(),
            "mapping": _tier_map(),
            "pool_routes": _tier_routes(),
            "effective_routes": _effective_tier_routes()[0],
            "backup": _backup_pool_id(),
            "pool": [
                {
                    "id": k,
                    "name": m.get("name", k),
                    "upstream": m.get("upstream", ""),
                    "weight": int(m.get("weight") or 1),
                    "contextWindow": m.get("contextWindow", ""),
                }
                for k, m in _pool().items()
            ],
        },
        automation_trigger_fn=_execute_automation_trigger,
    )
    app.add_api_route(prefix + "/", root_page, methods=["GET"])
    app.add_api_route(prefix + "/api/whoami", whoami, methods=["GET"])
    app.add_api_route(
        prefix + "/api/instance/restart", instance_restart, methods=["POST"]
    )
    app.add_api_route(
        prefix + "/api/instance/reset-plugins", instance_reset_plugins, methods=["POST"]
    )
    app.add_api_route(prefix + "/oauth_login", oauth_login, methods=["GET"])
    app.add_api_route(
        prefix + "/oauth_callback", oauth_callback, methods=["GET"]
    )
    app.add_api_route(prefix + "/healthz", healthz, methods=["GET"])
    # P3 MCP 通道（streamable-http）：实例直连，含身份核验与个人资料库检索读取
    app.add_api_route(prefix + "/mcp", mcp, methods=["POST"])
    app.add_api_route(prefix + "/ops", ops_page, methods=["GET"])
    app.add_api_route(
        prefix + "/ops-assets/{asset_path:path}", ops_assets, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/instances", ops_instances, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/instances/keep-alive",
        ops_list_keep_alive,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/instances/{username}/keep-alive",
        ops_set_keep_alive,
        methods=["PUT"],
    )
    app.add_api_route(
        prefix + "/api/internal/keep-alive",
        api_internal_keep_alive,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/automation/trigger",
        api_automation_trigger,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/automation-keys",
        ops_list_automation_keys,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/automation-keys",
        ops_create_automation_key,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/automation-keys/{key_id}",
        ops_update_automation_key,
        methods=["PUT"],
    )
    app.add_api_route(
        prefix + "/api/admin/automation-keys/{key_id}",
        ops_revoke_automation_key,
        methods=["DELETE"],
    )
    app.add_api_route(
        prefix + "/api/admin/backup/export",
        ops_export_backup,
        methods=["GET"],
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
        prefix + "/api/admin/instances/{username}/reset-plugins",
        ops_reset_instance_plugins,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/diagnostics/logs",
        ops_diagnostics_logs,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/diagnostics/bundle",
        ops_diagnostics_bundle,
        methods=["GET"],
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
        prefix + "/api/admin/model-pool/discover", ops_discover_pool_models,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-pool/{model_id}",
        ops_update_pool_model, methods=["PUT"],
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
    """种子管理员、配置中心、服务接入、内置数字员工与个人资料库检索表幂等初始化。"""
    from app.foundation import ConfigStore, RoleStore

    audit_store.ensure()
    user_status_store.ensure()
    egress_store.ensure()
    egress_store.seed_defaults()
    frame_store.ensure()
    catalog_store.ensure()
    catalog_store.seed_builtins()
    library_store.ensure()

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
    keep_alive_store.ensure()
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
