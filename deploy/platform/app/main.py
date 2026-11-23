"""平台后端：场景服务的宿主与治理方（场景仓库经服务接入

身份只认 JupyterHub 证明过的两种来源：
- browser：浏览器完成 hub OAuth 后拿到的平台会话 cookie；
- instance：实例容器里拿 JUPYTERHUB_API_TOKEN 直接调用，平台用
  该令牌回查 hub /api/user 得到令牌属主——伪造不了别人的名字。
"""

import base64
import calendar as _cal
import datetime
import hashlib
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


def _display_name(username: str) -> str:
    """ISC 名录里的真名（本地模式没这批表、名录没有这个人都是空串）。
    身份卡展示用，自看自己的名录行不算越权。"""
    try:
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT real_name FROM isc_users"
                     " WHERE login_name = :u AND is_deleted = 0"),
                {"u": username},
            ).first()
    except Exception:
        return ""
    return (row.real_name or "") if row else ""


def whoami(request: Request):
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("token "):
        # 实例侧：令牌属主就是用户名，头部/参数里报谁都不算数
        name = _user_for_token(auth.split(None, 1)[1])
        if not name:
            return JSONResponse({"error": "invalid token"}, status_code=401)
        _seen_user(name, "instance")
        return {"username": name, "source": "instance",
                "display_name": _display_name(name)}
    name = _browser_user(request)
    if name:
        _check_enabled(name)
        _seen_user(name, "browser")
        return {"username": name, "source": "browser",
                "display_name": _display_name(name),
                "is_admin": _is_admin(name)}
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


def plugin_index(request: Request):
    """发现页读的索引 = 目录（market_installs 目录行）——管理员上
    架什么，发现页就有什么；没上架的不出现（完整目录聚合是用户自装
    时代的设计，已废，见 docs/adr/0001）。带请求方视角：已声明的项
    打 mine 标，安装/卸载按钮据此出。逐包 GET 也从全目录收敛到目录
    行内的几包。"""
    registry = os.environ.get("DSH_NPM_REGISTRY", "http://verdaccio:4873").rstrip("/")
    from app.foundation import MarketInstallStore
    store = MarketInstallStore(engine)
    rows = []
    mine = set()
    try:
        rows = store.list_catalog()
        username, _source = _identify(request)
        if username:
            mine = store.declared_by(username)
    except Exception:
        rows = []
    documents = []
    for row in rows:
        name = row.get("item") if isinstance(row, dict) else None
        if not isinstance(name, str) or not name:
            continue
        try:
            detail = httpx.get(f"{registry}/{name}", timeout=5)
            if detail.status_code == 200:
                documents.append(detail.json())
        except httpx.HTTPError:
            continue
    index = build_market_index(documents, registry)
    for item in index.get("plugins") or []:
        item["mine"] = item.get("name") in mine
    return index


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
    try:
        with engine.connect() as conn:
            for row in conn.execute(text(
                "SELECT login_name, is_deleted, user_status FROM isc_users"
            )):
                ln = (row.login_name or "").strip()
                if not ln:
                    continue
                st = str(row.user_status or "").strip().lower()
                if row.is_deleted == 1 or st in (
                    "0", "2", "disabled", "inactive", "停用", "冻结"
                ):
                    native[ln] = False
    except Exception:
        pass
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
    """运维门户：账号体系、实例状态、市场、审计等区块按权限显隐。"""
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
        try:
            r = _hub_delete(f"/users/{qname}/servers/{sname}")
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
        _hub_post(f"/users/{qname}/servers/")
    except httpx.HTTPError:
        pass
    from app.foundation import AuditLog

    AuditLog(engine).record(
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
    # 场景服务自报的中文名（DSH_SEED_SERVICES 的 title）：健康墙与
    # 运营台侧栏直达显示「督办 · 组织管理」而不是裸英文服务名
    titles = {s["name"]: s.get("title") or ""
              for s in ServiceStore(engine).list()}
    for s in services:
        s["title"] = titles.get(s["name"], "")
    return {"services": services}


# ---- 模型分档运营：档位↔池映射存配置中心，经网关管理 API 热更新 ----
# 实例只见档位名（dsh-deep/std/fast）；LLM_MODELS 是模型池（真实上游），
# 池只给运营后台做下拉，不下发实例。

_LITELLM = os.environ.get(
    "DSH_MODEL_GATEWAY_URL", "http://model-gateway:4000").rstrip("/")
_LITELLM_KEY = os.environ.get("LITELLM_MASTER_KEY", "")


def _tier_defs() -> list:
    try:
        tiers = json.loads(os.environ.get("DSH_MODEL_TIERS") or "[]")
    except ValueError:
        return []
    return [t for t in tiers if isinstance(t, dict) and t.get("id")]


def _pool() -> dict:
    """池 = 部署侧 LLM_MODELS 播种 + 运营台加的模型（存平台库）。
    env 是基底不可删；台加的可删（档位引用时拒删）。"""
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


def _litellm(method: str, path: str, body=None) -> httpx.Response:
    return httpx.request(
        method, f"{_LITELLM}{path}",
        headers={"Authorization": f"Bearer {_LITELLM_KEY}"},
        json=body, timeout=15)


def _apply_tier(tier_id: str, pool_id: str) -> str | None:
    """档位部署重指向池模型：先撤该 model_name 的旧部署再新建，
    避免同名多部署被负载均摊。返回错误串或 None。

    池模型可带自己的接口地址/密钥（多上游，台上表单填写）；
    没填的回落部署 env 的上游（os.environ 引用形态，密钥不落
    litellm 库）。"""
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
    for tier_id, pool_id in _tier_map().items():
        err = _apply_tier(tier_id, pool_id)
        if err:
            print(f"[tiers] {tier_id}→{pool_id} 应用失败: {err}",
                  flush=True)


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
    return {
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
        "mapping": _tier_map(),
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
    """加池模型（多上游）：接口地址/密钥留空回落部署 env 的上游。
    上台即出现在档位映射下拉里；档位指过来时才在网关建部署。"""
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
    from app.foundation import AuditLog, ConfigStore

    stored = _pool_stored()
    stored.append(entry)
    ConfigStore(engine).set(name, "model_pool", json.dumps(stored))
    AuditLog(engine).record(name, "model_pool_add", mid,
                            {"upstream": upstream,
                             "own_upstream": bool(base_url)})
    return {"ok": True, "model": entry}


async def ops_remove_pool_model(model_id: str, request: Request):
    """下池：先认是不是台加模型（部署侧 LLM_MODELS 播种的 404 不可删），
    再看档位引用（被引用的 409 先改映射）。"""
    name, err = _require_admin(request)
    if err:
        return err
    from app.foundation import AuditLog, ConfigStore

    stored = _pool_stored()
    rest = [x for x in stored if x["id"] != model_id]
    if len(rest) == len(stored):
        return JSONResponse({"error": "没有这个台加模型（部署侧基底不可删）"},
                            404)
    if model_id in _tier_map().values():
        return JSONResponse(
            {"error": f"{model_id} 正被档位引用，先改档位映射"}, 409)
    ConfigStore(engine).set(name, "model_pool", json.dumps(rest))
    AuditLog(engine).record(name, "model_pool_remove", model_id, {})
    return {"ok": True}


async def ops_model_test(tier_id: str, request: Request):
    """档位测试：经网关以该档位真发一条对话，回显耗时/上游/结果。
    网关按部署名路由（model=档位 id），一验全链：映射→部署→上游。"""
    name, err = _require_admin(request)
    if err:
        return err
    if tier_id not in {t["id"] for t in _tier_defs()}:
        return JSONResponse({"error": f"未知档位: {tier_id}"}, 400)
    pool_id = _tier_map().get(tier_id)
    m = _pool().get(pool_id) or {}
    out = {"tier": tier_id, "pool": pool_id,
           "upstream": m.get("upstream", "")}
    started = time.time()
    try:
        r = httpx.post(
            f"{_LITELLM}/chat/completions",
            headers={"Authorization": f"Bearer {_LITELLM_KEY}"},
            json={"model": tier_id, "max_tokens": 16,
                  "messages": [{"role": "user",
                                "content": "回复一个字：ok"}]},
            timeout=30,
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
    from app.foundation import AuditLog, ConfigStore

    # 保存只有一种形态：{mapping: {档位: 池}}（运营台保存按钮）
    wanted = body.get("mapping")
    if not (isinstance(wanted, dict) and wanted):
        return JSONResponse(
            {"error": "mapping: {tier: pool} required"}, 400)
    valid_tiers = {t["id"] for t in _tier_defs()}
    bad_tier = [t for t in wanted if t not in valid_tiers]
    if bad_tier:
        return JSONResponse(
            {"error": f"未知档位: {', '.join(bad_tier)}"}, 400)
    bad_pool = [p for p in wanted.values() if p not in _pool()]
    if bad_pool:
        return JSONResponse(
            {"error": f"池里没有: {', '.join(bad_pool)}"}, 400)
    mapping = _tier_map()
    mapping.update(wanted)
    ConfigStore(engine).set(name, "model_tiers", json.dumps(mapping))
    errors = {}
    for tier, pool in wanted.items():
        err = _apply_tier(tier, pool)
        AuditLog(engine).record(
            name, "model_tier", tier, {"pool": pool, "err": err or ""})
        if err:
            errors[tier] = err
    if errors:
        return JSONResponse(
            {"ok": False, "error": f"已存映射但网关应用失败: {errors}"},
            502)
    return {"ok": True, "applied": wanted}


# ---- 工作台：/ops 首屏一屏看全 ----

def ops_overview(request: Request):
    name, err = _require_admin(request)
    if err:
        return err
    users = _hub_get("/users")
    total, running = 0, 0
    idle_names: list[str] = []
    idle_after = datetime.datetime.now(datetime.timezone.utc) \
        - datetime.timedelta(seconds=_IDLE_TIMEOUT)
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
    from app.foundation import AuditLog, TaskStore

    today = datetime.date.today().isoformat()
    runs = TaskStore(engine).recent_runs()
    runs_today = [r for r in runs if str(r.get("started_at", ""))[:10]
                  == today]
    with engine.connect() as conn:
        active_today = conn.execute(
            text("SELECT COUNT(*) FROM seen_users"
                 " WHERE last_seen::date = CURRENT_DATE")).scalar() or 0
    health = ops_health(request)["services"]
    unhealthy = [s["name"] for s in health if not s.get("ok")]
    return {
        "users_total": total, "users_active_today": active_today,
        "instances_running": running,
        "instances_idle": idle_names,
        "tasks_today": len(runs_today),
        "tasks_failed": sum(
            1 for r in runs_today
            if r.get("status") not in ("ok", "running", "queued")),
        "last_runs": runs[:5],
        "unhealthy": unhealthy,
        "ops_last": AuditLog(engine).list(8),
    }


_IDLE_TIMEOUT = int(os.environ.get("DSH_IDLE_TIMEOUT", "1800"))


def ops_recycle(request: Request):
    """一键回收：停掉所有闲置超时的用户实例（和 idle-culler 同口径）。"""
    name, err = _require_admin(request)
    if err:
        return err
    stopped = []
    idle_after = datetime.datetime.now(datetime.timezone.utc) \
        - datetime.timedelta(seconds=_IDLE_TIMEOUT)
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
    return {"stopped": stopped, "idle_timeout": _IDLE_TIMEOUT}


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
    for r in rows[-limit:]:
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
            "target": r.get("model") or "?",
            "detail": {"tokens": int(r.get("total_tokens") or 0)},
        })
    return out


def ops_users(request: Request):
    """用户台账：ISC 名录 + 平台角色 + 实例状态 + 最近活跃。

    账号权威在 IdP（ISC 推送落地 isc_* 表）；这里只是把平台掌握的
    用户信息汇成一张运营视图，不做账号增删改。本地模式（非 ISC）
    时名录为空，退化为 hub 注册账号 + 角色。"""
    name, err = _require_admin(request)
    if err:
        return err
    orgs, users, roles = {}, {}, {}
    with engine.connect() as conn:
        for r in conn.execute(text(
                "SELECT bizorg_id, bizorg_name, parent_bizorg_id,"
                " is_deleted FROM isc_bizorgs")):
            orgs[r.bizorg_id] = (
                r.bizorg_name, r.parent_bizorg_id, r.is_deleted)
        for r in conn.execute(text(
                "SELECT login_name, real_name, user_status, bizorg_id,"
                " position_name, is_deleted FROM isc_users"
                " WHERE is_deleted=0")):
            users[r.login_name] = {
                "real_name": r.real_name or "",
                "status": r.user_status or "",
                "bizorg_id": r.bizorg_id or "",
                "position": r.position_name or "",
            }
        for r in conn.execute(text(
                "SELECT username, role FROM platform_user_roles")):
            roles.setdefault(r.username, []).append(r.role)

    def org_path(oid: str) -> str:
        names, seen, cur = [], set(), oid
        while cur and cur not in seen and cur in orgs:
            seen.add(cur)
            nm, parent, deleted = orgs[cur]
            names.append(nm)
            cur = "" if deleted else parent
        names.reverse()
        return "/".join(names)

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
        out.append({
            "username": n,
            "real_name": u.get("real_name", ""),
            "dept": org_path(u.get("bizorg_id", "")),
            "position": u.get("position", ""),
            "roles": roles.get(n, []),
            "running": bool(a.get("running")),
            "last_activity": a.get("last_activity", ""),
        })
    # 名录状态行（P5）：最近一次 ISC 同步（走审计流水）+ 名录人数。
    # 拉不到按未同步展示，不挡台账本身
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
        "idp": os.environ.get("DSH_IDP", ""),
        "idp_sync": {"last": sync_last, "count": len(out)},
    }


_TGZ_MAX = 50 * 1024 * 1024
_TBX_KINDS = ("plugin", "skill", "mcp")
# npm 包名全形：可选 @scope/ 前缀 + 原名（scoped 包此前进不来）
_TBX_NAME = re.compile(
    r"^(@[a-z0-9-][a-z0-9.-]*/)?[a-z0-9][a-z0-9@/.-]{0,200}$")


def _tbx_manifest(data: bytes) -> dict:
    """tgz 里只读 package/package.json，不解包落盘——没有路径风险。"""
    import io
    import tarfile

    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        member = tf.getmember("package/package.json")
        if member.size > 1_000_000:
            raise ValueError("package.json too large")
        return json.loads(tf.extractfile(member).read())


def _tbx_registry() -> str:
    return os.environ.get(
        "DSH_NPM_REGISTRY", "http://verdaccio:4873").rstrip("/")


def ops_toolbox(request: Request):
    """工具箱目录：管理员上架的可安装三类包（插件/技能/MCP）。"""
    name, err = _require_admin(request)
    if err:
        return err
    return {"items": plugin_index(request).get("plugins") or []}


async def ops_toolbox_publish(request: Request):
    """上架：tgz 原文进体 → 验 manifest → 直发内网源（npm publish
    的 HTTP 形态，不需要 npm CLI）。三类安装单元都走这一条路。"""
    name, err = _require_admin(request)
    if err:
        return err
    data = await request.body()
    if not data or len(data) > _TGZ_MAX:
        return JSONResponse({"error": "bad size"}, status_code=400)
    try:
        manifest = _tbx_manifest(data)
        pkg = manifest["name"]
        version = manifest["version"]
    except Exception:
        return JSONResponse({"error": "bad tarball"}, status_code=400)
    if not isinstance(pkg, str) or not _TBX_NAME.match(pkg):
        return JSONResponse({"error": "bad name"}, status_code=400)
    dsh = manifest.get("dsh") if isinstance(manifest.get("dsh"), dict) else {}
    kind = (dsh or {}).get("kind", "plugin")
    if kind not in _TBX_KINDS:
        return JSONResponse({"error": "dsh.kind must be one of "
                            + "/".join(_TBX_KINDS)}, status_code=400)

    reg = _tbx_registry()
    manifest["_id"] = f"{pkg}@{version}"
    # npm 客户端发布会把 dist 写进版本文档；手拼载荷少了它，verdaccio
    # 原样落库 → pnpm 解析 integrity 失败、技能取不到 tarball 地址。
    # 从手里的 tgz 字节直接补齐。
    quoted = urllib.parse.quote(pkg, safe="@/")
    _base = quoted.rsplit("/", 1)[-1]
    manifest["dist"] = {
        "tarball": f"{reg}/{quoted}/-/{_base}-{version}.tgz",
        "integrity": "sha512-" + base64.b64encode(
            hashlib.sha512(data).digest()).decode(),
        "shasum": hashlib.sha1(data).hexdigest(),
    }
    payload = {
        "_id": pkg,
        "name": pkg,
        "description": manifest.get("description", ""),
        "dist-tags": {"latest": version},
        "versions": {version: manifest},
        "_attachments": {
            f"{pkg}-{version}.tgz": {
                "content_type": "application/octet-stream",
                "data": base64.b64encode(data).decode(),
                "length": len(data),
            }},
    }
    # MCP 上架即校验+探测：transport 是 dsh-mcp-manager ServerEntrySchema
    # 的必填字段——缺了它用户侧（dsh-web-market 履约）注册会静默失败
    # （注册 throw 被履约 catch 吞掉，sup-mcp 0.1.1 实测栽过）；
    # 连接清单里声明的服务地址要真可达，连不通拒收
    if kind == "mcp":
        entry = dsh.get("mcp") or {}
        if entry.get("transport") not in ("stdio", "streamable-http"):
            return JSONResponse(
                {"error": "dsh.mcp.transport 必填且只能是 "
                 "stdio / streamable-http（缺失则用户侧注册必失败）"},
                status_code=400)
        urls = [v for v in _mcp_urls(entry)
                if v.startswith(("http://", "https://"))]
        dead = []
        for u in urls[:5]:
            try:
                probe = httpx.get(u, timeout=6)
            except httpx.HTTPError:
                dead.append(u)
                continue
            # 404/405 也算服务在——探的是"地址活着"，不是业务语义
            if probe.status_code >= 500:
                dead.append(u)
        if dead:
            return JSONResponse(
                {"error": "MCP 服务地址不可达: " + "、".join(dead)},
                status_code=400)

    put = httpx.put(f"{reg}/{quoted}", json=payload, timeout=30)
    catalog_only = False
    if put.status_code == 409:
        # 已有同名包：带上服务端的 _rev 重放一次（新版本合入）；
        # 同版本重传按 npm 语义拒绝，报人话而不是把 409 包成 502
        doc = httpx.get(f"{reg}/{quoted}", timeout=10)
        if doc.status_code != 200:
            return JSONResponse(
                {"error": "conflict, doc unreadable"}, status_code=502)
        if version in (doc.json().get("versions") or {}):
            # 幂等路径：源里已有同版本且字节一致（market-sync 等通道
            # 先发过），只落目录行、不重写源——「内网化的原生可选件
            # 上架」就靠这条（重传不同内容仍拒绝）。
            existing = (doc.json().get("versions") or {}).get(version) or {}
            same = (existing.get("dist") or {}).get("integrity") \
                == manifest.get("dist", {}).get("integrity")
            if not same:
                return JSONResponse(
                    {"error": f"{pkg}@{version} 已在源上且内容不同："
                              "同版本不可覆盖，请升版本号或先卸载重发"},
                    status_code=409)
            catalog_only = True
        else:
            payload["_rev"] = doc.json().get("_rev")
            put = httpx.put(f"{reg}/{quoted}", json=payload, timeout=30)
    if not catalog_only and put.status_code not in (200, 201):
        return JSONResponse({"error": f"registry {put.status_code}"},
                            status_code=502)

    # 上架=目录行（docs/adr/0001）：发现页内容即这些行，不装载任何
    # 人——装载由用户「安装」声明驱动
    from app.foundation import AuditLog, MarketInstallStore
    MarketInstallStore(engine).publish(
        name, kind, pkg,
        {"version": version, "registry": reg, **(
            {"mcp": dsh.get("mcp")} if kind == "mcp" and dsh.get("mcp")
            else {})})
    AuditLog(engine).record(name, "plugin_publish", f"{pkg}@{version}",
                            {"kind": kind, "bytes": len(data)})
    return {"ok": True, "name": pkg, "version": version, "kind": kind}


def _mcp_urls(spec, found=None) -> list:
    """递归捞 dsh.mcp 连接规格里的 http(s) 地址。"""
    import re as _re

    if found is None:
        found = []
    if isinstance(spec, dict):
        for v in spec.values():
            _mcp_urls(v, found)
    elif isinstance(spec, list):
        for v in spec:
            _mcp_urls(v, found)
    elif isinstance(spec, str) and _re.match(r"^https?://", spec.strip()):
        found.append(spec.strip())
    return found


async def ops_toolbox_unpublish(name_arg: str, request: Request):
    """下架=彻底回收（docs/adr/0001）：整包从内网源移除 + 目录行与
    全体用户的安装声明行一起清——实例下次启动按新声明重放，不在声明
    里的一并卸掉（技能删目录、插件 removeBundle、MCP 不再注册）。"""
    actor, err = _require_admin(request)
    if err:
        return err
    if not _TBX_NAME.match(name_arg):
        return JSONResponse({"error": "bad name"}, status_code=400)
    reg = _tbx_registry()
    quoted = urllib.parse.quote(name_arg, safe="@/")
    doc = httpx.get(f"{reg}/{quoted}", timeout=10)
    if doc.status_code != 200:
        return JSONResponse({"error": "not found"}, status_code=404)
    versions = doc.json().get("versions") or {}
    kind = "plugin"
    for meta in versions.values():
        dsh = meta.get("dsh") if isinstance(meta, dict) \
            and isinstance(meta.get("dsh"), dict) else {}
        if dsh.get("kind") in _TBX_KINDS:
            kind = dsh["kind"]
            break
    rev = doc.json().get("_rev")
    gone = httpx.request("DELETE", f"{reg}/{quoted}/-rev/{rev}",
                         timeout=30)
    if gone.status_code not in (200, 201):
        return JSONResponse({"error": f"registry {gone.status_code}"},
                            status_code=502)
    from app.foundation import AuditLog, MarketInstallStore
    MarketInstallStore(engine).unpublish(kind, name_arg)
    AuditLog(engine).record(actor, "plugin_unpublish", name_arg,
                            {"kind": kind})
    return {"ok": True}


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
    app.add_api_route(
        prefix + "/api/admin/model-tiers", ops_model_tiers,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/model-tiers", ops_set_tier,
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
        prefix + "/api/admin/toolbox", ops_toolbox, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/toolbox", ops_toolbox_publish, methods=["POST"]
    )
    app.add_api_route(
        prefix + "/api/admin/toolbox/{name_arg}",
        ops_toolbox_unpublish, methods=["DELETE"]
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
    # 服务接入表播种（通用）：底座不认识任何场景名——场景仓库的
    # compose 片段经 DSH_SEED_SERVICES（JSON：name/url/token）登记自己
    svc = ServiceStore(engine)
    svc.ensure()
    for seed in json.loads(os.environ.get("DSH_SEED_SERVICES") or "[]"):
        if seed.get("name") and seed.get("url"):
            svc.seed(seed["name"], seed["url"], seed.get("token") or "",
                     title=seed.get("title") or "")
    # agent 任务表 + 调度线程
    from app.foundation import TaskStore

    TaskStore(engine).ensure()
    threading.Thread(target=_task_scheduler, daemon=True).start()
    # 档位映射重放：网关重启会丢 API 加的部署，按配置中心兜底
    threading.Thread(
        target=_apply_tiers_with_retry, daemon=True).start()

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
