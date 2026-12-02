"""ISC_SSO 统一权限平台认证层（支持 Apereo CAS 3.0 路线 A、账号密码表单直连路线 B 与遗留 OAuth2 联调模式）。

协议模式由 `DSH_IDP=isc` + `DSH_ISC_MODE` 控制：
- `cas_sso`（生产首选 · 路线 A）：标准 Apereo CAS 3.0 三步（`/isc_sso/login` → `/hub/cas_callback?ticket=ST` → `p3/serviceValidate`），
  `<cas:user>` URL 解码 JSON 后第一时间剥离 `passWord`/`pwd`，平台后端零接触口令；
- `cas_direct`（无白名单过渡 · 路线 B）：Hub 页面收集 ISC 域账号口令，在单次请求内存内按前端
  `aostaritEncrypt` 规则（真实重庆 ISC 为 RSA）加密口令后单表单 `POST /isc_sso/login` 换 `ST` 并验票脱敏，
  零口令落盘、零日志泄露、命中 `L-100514`..`L-100517`/验证码立即停手并叠加防锁号限流；
- `oauth2`（旧联调兼容）：保留既有 `/isc_sso/oauth2.0/*` 变种三步流程，待进内网完成全网核实后退役。

所有模式统一闭环：
  验票脱敏 →（可选）`POST /api/idp/jit_upsert` 幂等建档 → Fail-Closed `GET /api/idp/user_groups/{username}`
  → 未获准入/停用一律 403 中文受限页且零容器唤醒；通过则仅清旧 `dsh-platform-session`、记录 `login` 审计。
"""

from __future__ import annotations

import asyncio
import importlib.util
import json as _json
import os
import re
import sys
import time
import urllib.parse
from collections import deque
from pathlib import Path

from oauthenticator.oauth2 import (
    STATE_COOKIE_NAME,
    OAuthCallbackHandler,
    OAuthenticator,
    OAuthLoginHandler,
    _deserialize_state,
    _serialize_state,
)
from tornado import web


def _load_hub_isc_cas():
    mod_name = "_dsh_hub_isc_cas"
    cached = sys.modules.get(mod_name)
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location(mod_name, Path(__file__).with_name("isc_cas.py"))
    if spec is None or spec.loader is None:
        raise ImportError("Unable to locate deploy/hub/isc_cas.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


_isc_cas = _load_hub_isc_cas()
CasDirectError = _isc_cas.CasDirectError
CasValidationError = _isc_cas.CasValidationError
authenticate_cas_direct = _isc_cas.authenticate_cas_direct
build_cas_login_url = _isc_cas.build_cas_login_url
build_cas_validate_url = _isc_cas.build_cas_validate_url
parse_cas_validate_xml = _isc_cas.parse_cas_validate_xml
scrub_cas_profile = _isc_cas.scrub_cas_profile

try:
    from jupyterhub.auth import Authenticator as _JHubAuthenticator
    from jupyterhub.handlers import BaseHandler as _JHubBaseHandler
    from jupyterhub.utils import url_path_join as _url_path_join
    from traitlets import Bool as _T_Bool
    from traitlets import Int as _T_Int
    from traitlets import Unicode as _T_Unicode
except ImportError:  # pragma: no cover - 宿主机纯单测环境无 jupyterhub 安装时的安全桩
    class _JHubAuthenticator:  # type: ignore[no-redef]
        allow_all = True
        auto_login = False
        manage_groups = True
        enable_auth_state = True
        custom_403_message = "当前账号暂未开通平台使用权限"
        logout_redirect_url = ""

        def __init__(self, **kwargs):
            for k, v in kwargs.items():
                setattr(self, k, v)

    class _JHubBaseHandler:  # type: ignore[no-redef]
        pass

    def _url_path_join(*pieces: str) -> str:  # type: ignore[no-redef]
        cleaned = [str(p).strip("/") for p in pieces if str(p or "").strip("/")]
        return "/" + "/".join(cleaned)

    def _T_Unicode(default="", **kwargs):  # type: ignore[no-redef]
        return default

    def _T_Bool(default=False, **kwargs):  # type: ignore[no-redef]
        return default

    def _T_Int(default=0, **kwargs):  # type: ignore[no-redef]
        return default


# jupyterhub_config 在登录成功后挂上审计回调。未挂上时登录照常
# （与 intranet_auth 同一模式）。
AUDIT_HOOK = None
_MAX_CONCURRENT_STATES = 12
_USER_PATH_RE = re.compile(r"^/(?:hub/)?user/([^/]+)(?:/|$)")


def _decode_cookie_states(raw_cookie: str) -> dict[str, dict]:
    """解析 Cookie 中保存的多标签页并发 OAuth state 池（兼容旧单值格式）。"""
    if not raw_cookie:
        return {}
    data = _deserialize_state(raw_cookie)
    if not isinstance(data, dict):
        return {}
    pool: dict[str, dict] = {}
    raw_states = data.get("states")
    if isinstance(raw_states, dict):
        for sid, entry in raw_states.items():
            if isinstance(sid, str) and sid and isinstance(entry, dict):
                pool[sid] = entry
    sid = data.get("state_id")
    if isinstance(sid, str) and sid and sid not in pool:
        pool[sid] = {"state_id": sid, "next_url": data.get("next_url")}
    return pool


def _normalize_next_url_for_user(next_url: str | None, username: str | None) -> str | None:
    """换号登录时，若残留的 next_url 指向前一位用户的 /user/<旧号>/，自动纠正为新登录人本人工作台。"""
    if not next_url or not username:
        return next_url
    m = _USER_PATH_RE.match(next_url)
    if m and m.group(1) != username:
        return f"/user/{username}/"
    return next_url


class IscLoginHandler(OAuthLoginHandler):
    """支持多标签页/多分屏同时发起登录：保留最近 N 个待完成 state_id，避免后台标签页重登覆盖当前登录页 state。"""

    def get(self):
        redirect_uri = self.authenticator.get_callback_url(self)
        token_params = self.authenticator.extra_authorize_params.copy()
        self.log.info(f"OAuth redirect: {redirect_uri}")

        state_id = self._generate_state_id()
        next_url = self._get_next_url()
        entry = {"state_id": state_id, "next_url": next_url}

        if self.authenticator.enable_pkce:
            code_verifier, code_challenge = self._generate_pkce_params()
            entry["code_verifier"] = code_verifier
            token_params["code_challenge"] = code_challenge
            token_params["code_challenge_method"] = "S256"

        raw_prev = (self.get_secure_cookie(STATE_COOKIE_NAME) or b"").decode("utf8", "replace")
        states = _decode_cookie_states(raw_prev)
        states[state_id] = entry
        if len(states) > _MAX_CONCURRENT_STATES:
            for old_key in list(states.keys())[: len(states) - _MAX_CONCURRENT_STATES]:
                states.pop(old_key, None)

        cookie_payload = {
            "state_id": state_id,
            "next_url": next_url,
            "states": states,
        }
        self.set_state_cookie(_serialize_state(cookie_payload))
        token_params["state"] = _serialize_state({"state_id": state_id})

        self.authorize_redirect(
            redirect_uri=redirect_uri,
            client_id=self.authenticator.client_id,
            scope=self.authenticator.scope,
            extra_params=token_params,
            response_type="code",
        )


def _safe_next_url(raw_next: str | None) -> str:
    """只接受同源相对路径，阻断开放重定向（//evil、http://evil、反斜杠）。"""
    nxt = str(raw_next or "").strip()
    if not nxt or not nxt.startswith("/") or nxt.startswith("//") or "\\" in nxt:
        return ""
    if "\r" in nxt or "\n" in nxt:
        return ""
    return nxt


def _clear_stale_platform_cookie(handler) -> None:
    """换号重登时仅清理旧平台会话 Cookie，严禁清除进行中的平台 OAuth state Cookie。"""
    if handler is None:
        return
    try:
        handler.clear_cookie("dsh-platform-session", path="/")
    except Exception:
        pass


def _emit_login_audit(actor: str, logger=None) -> None:
    if AUDIT_HOOK and actor:
        try:
            AUDIT_HOOK("login", actor)
        except Exception:
            if logger is not None:
                logger.warning("登录审计失败", exc_info=True)


async def _platform_user_auth_request(username: str) -> tuple[list, bool, bool, str]:
    """Fail-Closed 查询平台实时角色组、启停熔断与平台准入状态。"""
    from tornado.httpclient import AsyncHTTPClient, HTTPRequest

    fail_closed = ([], False, False, "平台准入服务暂不可用，请稍后重试")
    base = os.environ.get("DSH_PLATFORM_INTERNAL_URL", "http://platform:8000").rstrip("/")
    token = os.environ.get("DSH_PLATFORM_API_TOKEN", "").strip()
    if not token:
        return fail_closed
    try:
        resp = await AsyncHTTPClient().fetch(
            HTTPRequest(
                f"{base}/api/idp/user_groups/" + urllib.parse.quote(username, safe=""),
                headers={"Authorization": f"token {token}"},
                request_timeout=8,
            )
        )
        if getattr(resp, "code", 200) != 200:
            return fail_closed
        payload = _json.loads(resp.body.decode("utf-8"))
        if not isinstance(payload, dict):
            return fail_closed
        enabled = bool(payload.get("enabled", False))
        platform_allowed = bool(payload.get("platform_allowed", False))
        deny_reason = str(payload.get("deny_reason") or "")
        return (
            list(payload.get("groups") or []),
            enabled,
            platform_allowed,
            deny_reason,
        )
    except Exception:
        return fail_closed


async def _platform_jit_upsert_request(profile: dict, *, logger=None) -> bool:
    """将脱敏后的 CAS 用户档案幂等同步至平台 POST /api/idp/jit_upsert。"""
    from tornado.httpclient import AsyncHTTPClient, HTTPRequest

    base = os.environ.get("DSH_PLATFORM_INTERNAL_URL", "http://platform:8000").rstrip("/")
    token = os.environ.get("DSH_PLATFORM_API_TOKEN", "").strip()
    if not token:
        return False
    clean = scrub_cas_profile(profile if isinstance(profile, dict) else {})
    try:
        resp = await AsyncHTTPClient().fetch(
            HTTPRequest(
                f"{base}/api/idp/jit_upsert",
                method="POST",
                headers={
                    "Authorization": f"token {token}",
                    "Content-Type": "application/json",
                },
                body=_json.dumps(clean, ensure_ascii=False).encode("utf-8"),
                request_timeout=8,
            )
        )
        return getattr(resp, "code", 200) == 200
    except Exception:
        if logger is not None:
            logger.warning("ISC JIT 建档请求失败，继续执行 Fail-Closed 准入核验")
        return False


def _enforce_platform_access(
    groups: list,
    enabled: bool,
    platform_allowed: bool,
    deny_reason: str,
) -> list:
    if not enabled:
        if deny_reason and deny_reason != "disabled":
            raise web.HTTPError(403, deny_reason)
        raise web.HTTPError(403, "当前账号已被平台管理员停用，请联系管理员恢复")
    if not platform_allowed:
        raise web.HTTPError(
            403,
            "当前账号暂未开通『渝电光明』平台使用权限，请联系管理员在运营管理台开通授权",
        )
    return groups


async def _render_403_access_denied(handler, message: str = "") -> None:
    _clear_stale_platform_cookie(handler)
    handler.set_status(403)
    html = await handler.render_template(
        "error.html",
        status_code=403,
        status_message="Forbidden",
        message=message
        or "当前账号暂未开通『渝电光明』平台使用权限，请联系管理员在运营管理台开通授权",
        access_denied=True,
    )
    handler.finish(html)


class IscCallbackHandler(OAuthCallbackHandler):
    """ISC 回调给的是 ticket 不是 code；按 state_id 精确匹配并发池并在过期刷新时平滑重发起登录。"""

    _matched_state: dict | None = None

    def check_code(self):
        if not (
            self.get_argument("code", False)
            or self.get_argument("ticket", False)
        ):
            raise web.HTTPError(400, "OAuth callback made without a code")

    def check_state(self):
        raw_cookie = (self.get_secure_cookie(STATE_COOKIE_NAME) or b"").decode("utf8", "replace")
        url_state = self.get_argument("state", "")
        if not raw_cookie or not url_state:
            raise web.HTTPError(400, "OAuth state missing")
        url_state_id = _deserialize_state(url_state).get("state_id")
        states = _decode_cookie_states(raw_cookie)
        if not url_state_id or url_state_id not in states:
            self.log.warning(
                "OAuth state mismatch: url=%s not in active pool %s",
                url_state_id,
                list(states.keys()),
            )
            raise web.HTTPError(400, "OAuth state mismatch")
        self._matched_state = states.pop(url_state_id)
        if states:
            last_entry = next(reversed(states.values()))
            self._set_cookie(
                STATE_COOKIE_NAME,
                _serialize_state({
                    "state_id": last_entry.get("state_id"),
                    "next_url": last_entry.get("next_url"),
                    "states": states,
                }),
                expires_days=1,
                httponly=True,
            )
        else:
            self.clear_cookie(STATE_COOKIE_NAME)

    def get_next_url(self, user=None):
        uname = getattr(user, "name", None) if user is not None else None
        if self._matched_state:
            next_url = _normalize_next_url_for_user(
                self._matched_state.get("next_url"), uname
            )
            if next_url:
                return next_url
        fallback = super().get_next_url(user)
        return _normalize_next_url_for_user(fallback, uname) or fallback

    async def get(self):
        try:
            self.check_arguments()
        except web.HTTPError as exc:
            if exc.status_code == 400:
                if self.current_user:
                    self.redirect(f"/user/{self.current_user.name}/")
                else:
                    self.redirect("/hub/oauth_login")
                return
            raise
        try:
            user = await self.login_user()
        except web.HTTPError as exc:
            if exc.status_code == 400:
                if self.current_user:
                    self.redirect(f"/user/{self.current_user.name}/")
                else:
                    self.redirect("/hub/oauth_login")
                return
            if exc.status_code == 403:
                await _render_403_access_denied(self, exc.log_message or "")
                return
            raise
        if user is None:
            raise web.HTTPError(403, self.authenticator.custom_403_message)
        self.redirect(self.get_next_url(user))


class IscAuthenticator(OAuthenticator):
    """ISC_SSO OAuth2 变种（联调兼容模式）。用户名取 profile 的 iscAdCode。"""

    login_handler = IscLoginHandler
    callback_handler = IscCallbackHandler
    login_service = "ISC_SSO"

    async def authenticate(self, handler, data):
        result = await super().authenticate(handler, data)
        if result and handler is not None:
            _clear_stale_platform_cookie(handler)
        if isinstance(result, str):
            actor = result
        elif isinstance(result, dict):
            actor = str(result.get("name") or "")
        else:
            actor = str(getattr(result, "name", "") or "")
        _emit_login_audit(actor, getattr(self, "log", None))
        return result

    def build_access_tokens_request_params(self, handler, data=None):
        ticket = handler.get_argument("code", "") or handler.get_argument(
            "ticket", ""
        )
        if not ticket:
            raise web.HTTPError(400, "Authentication Cancelled.")
        params = {
            "client_id": self.client_id,
            "code": ticket,
            "redirect_uri": self.get_callback_url(handler),
            "state": handler.get_argument("state", ""),
        }
        if self.client_secret:
            params["client_secret"] = self.client_secret
        return params

    def user_info_to_username(self, user_info):
        name = user_info.get("iscAdCode") or user_info.get("iscUserSourceId")
        if not name:
            raise web.HTTPError(500, f"ISC profile 缺 iscAdCode: {user_info}")
        return str(name)

    async def token_to_user(self, token_info):
        user_info = await super().token_to_user(token_info)
        name = self.user_info_to_username(user_info)
        groups, enabled, platform_allowed, deny_reason = await self._platform_user_auth(name)
        _enforce_platform_access(groups, enabled, platform_allowed, deny_reason)
        user_info["groups"] = groups
        return user_info

    async def refresh_user(self, user, handler=None):
        groups, enabled, platform_allowed, _deny_reason = await self._platform_user_auth(user.name)
        if not enabled or not platform_allowed:
            return False
        return {"name": user.name, "groups": groups}

    async def _platform_user_auth(self, username: str) -> tuple[list, bool, bool, str]:
        return await _platform_user_auth_request(username)


# ============================================================================
# 路线 A：重庆内网标准 Apereo CAS 3.0 认证器（DSH_ISC_MODE=cas_sso）
# ============================================================================

_CAS_NEXT_COOKIE = "dsh-cas-next"


class CasLoginHandler(_JHubBaseHandler):
    """302 跳转至重庆 ISC CAS 3.0 登录页，并在 HttpOnly 签名 Cookie 内记录同源 next 路径。"""

    async def get(self):
        raw_next = _safe_next_url(self.get_argument("next", ""))
        if raw_next:
            self.set_secure_cookie(
                _CAS_NEXT_COOKIE,
                raw_next,
                expires_days=1,
                httponly=True,
                path="/hub",
            )
        target = build_cas_login_url(
            self.authenticator.cas_public_base_url or self.authenticator.cas_base_url,
            self.authenticator.cas_callback_url,
        )
        self.redirect(target)


class CasCallbackHandler(_JHubBaseHandler):
    """接收 CAS 3.0 `?ticket=ST-...` 回调，验票脱敏、JIT 落库、双层准入放行或渲染 403 中文页。"""

    async def get(self):
        ticket = str(self.get_argument("ticket", "") or "").strip()
        if not ticket:
            if self.current_user:
                self.redirect(f"/user/{self.current_user.name}/")
            else:
                self.redirect(self.authenticator.login_url(self.hub.base_url))
            return

        try:
            user = await self.login_user({"ticket": ticket})
        except web.HTTPError as exc:
            if exc.status_code == 400:
                if self.current_user:
                    self.redirect(f"/user/{self.current_user.name}/")
                else:
                    self.redirect(self.authenticator.login_url(self.hub.base_url))
                return
            if exc.status_code == 403:
                await _render_403_access_denied(self, exc.log_message or "")
                return
            raise

        if user is None:
            await _render_403_access_denied(self, self.authenticator.custom_403_message)
            return

        saved_next = ""
        try:
            raw_cookie = self.get_secure_cookie(_CAS_NEXT_COOKIE)
            if raw_cookie:
                saved_next = _safe_next_url(raw_cookie.decode("utf-8", "replace"))
            self.clear_cookie(_CAS_NEXT_COOKIE, path="/hub")
        except Exception:
            saved_next = ""

        next_url = _normalize_next_url_for_user(saved_next, user.name) or f"/user/{user.name}/"
        self.redirect(next_url)


class IscCasAuthenticator(_JHubAuthenticator):
    """路线 A：标准 Apereo CAS 3.0 认证器（后端零接触用户口令，生产首选）。"""

    cas_base_url = _T_Unicode("", config=True)
    cas_public_base_url = _T_Unicode("", config=True)
    cas_callback_url = _T_Unicode("", config=True)
    jit_provision = _T_Bool(True, config=True)
    auto_login = True
    manage_groups = True
    allow_all = True
    enable_auth_state = True

    def login_url(self, base_url):
        return _url_path_join(base_url, "cas_login")

    def get_handlers(self, app):
        return [
            (r"/cas_login", CasLoginHandler),
            (r"/cas_callback", CasCallbackHandler),
        ]

    async def _validate_ticket(self, ticket: str) -> tuple[str, dict]:
        from tornado.httpclient import AsyncHTTPClient, HTTPRequest

        val_url = build_cas_validate_url(self.cas_base_url, ticket, self.cas_callback_url)
        try:
            resp = await AsyncHTTPClient().fetch(
                HTTPRequest(
                    val_url,
                    method="GET",
                    headers={"Accept": "application/xml, text/xml, */*"},
                    request_timeout=12,
                ),
                raise_error=False,
            )
        except Exception as exc:
            raise web.HTTPError(502, "无法连接统一身份认证中心（CAS 验票超时或网络异常）") from exc

        code = int(getattr(resp, "code", 500) or 500)
        body = (getattr(resp, "body", b"") or b"").decode("utf-8", "replace")
        if code == 500 and "未认证授权的服务" in body:
            raise web.HTTPError(
                500,
                "CAS 回调地址未在统一认证中心白名单注册（HTTP 500 未认证授权的服务），"
                "请联系 ISC 运维登记白名单或临时切换 DSH_ISC_MODE=cas_direct",
            )
        if code != 200:
            raise web.HTTPError(502, f"统一身份认证中心验票异常（HTTP {code}）")

        try:
            return parse_cas_validate_xml(body)
        except CasValidationError as exc:
            raise web.HTTPError(exc.status_code, str(exc)) from exc

    async def _platform_jit_upsert(self, profile: dict) -> bool:
        return await _platform_jit_upsert_request(profile, logger=getattr(self, "log", None))

    async def _platform_user_auth(self, username: str) -> tuple[list, bool, bool, str]:
        return await _platform_user_auth_request(username)

    async def authenticate(self, handler, data):
        ticket = str((data or {}).get("ticket") or "").strip()
        if not ticket:
            raise web.HTTPError(400, "缺少 CAS 票据（ticket）")

        username, clean_profile = await self._validate_ticket(ticket)
        if self.jit_provision:
            await self._platform_jit_upsert(clean_profile)

        groups, enabled, platform_allowed, deny_reason = await self._platform_user_auth(username)
        _enforce_platform_access(groups, enabled, platform_allowed, deny_reason)

        _clear_stale_platform_cookie(handler)
        _emit_login_audit(username, getattr(self, "log", None))
        return {
            "name": username,
            "groups": groups,
            "auth_state": {"cas_profile": clean_profile},
        }

    async def refresh_user(self, user, handler=None):
        groups, enabled, platform_allowed, _deny_reason = await self._platform_user_auth(user.name)
        if not enabled or not platform_allowed:
            return False
        return {"name": user.name, "groups": groups}


# ============================================================================
# 路线 B：无白名单过渡 · 账号密码 CAS 表单直连认证器（DSH_ISC_MODE=cas_direct）
# ============================================================================


class _DirectLoginRateLimiter:
    """短窗防锁号限流器：按账号与来源 IP 分别统计失败次数，达阈值直接阻断不碰 ISC。"""

    def __init__(self, max_failures: int = 5, window_seconds: int = 300):
        self.max_failures = max(1, int(max_failures))
        self.window_seconds = max(10, int(window_seconds))
        self._user_fails: dict[str, deque[float]] = {}
        self._ip_fails: dict[str, deque[float]] = {}

    def _prune(self, bucket: deque[float], now: float) -> None:
        cutoff = now - self.window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()

    def is_blocked(self, username: str, client_ip: str = "", *, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        u = str(username or "").strip().lower()
        ip = str(client_ip or "").strip()
        if u and u in self._user_fails:
            self._prune(self._user_fails[u], t)
            if len(self._user_fails[u]) >= self.max_failures:
                return True
        if ip and ip in self._ip_fails:
            self._prune(self._ip_fails[ip], t)
            if len(self._ip_fails[ip]) >= self.max_failures * 3:
                return True
        return False

    def record_failure(self, username: str, client_ip: str = "", *, now: float | None = None) -> None:
        t = time.monotonic() if now is None else now
        u = str(username or "").strip().lower()
        ip = str(client_ip or "").strip()
        if u:
            b = self._user_fails.setdefault(u, deque())
            self._prune(b, t)
            b.append(t)
        if ip:
            b = self._ip_fails.setdefault(ip, deque())
            self._prune(b, t)
            b.append(t)

    def reset_user(self, username: str) -> None:
        u = str(username or "").strip().lower()
        if u:
            self._user_fails.pop(u, None)


class CasDirectLoginHandler(_JHubBaseHandler):
    """青衡风格 ISC 直连登录页（仅路线 B 过渡期启用；密码零落盘、风控码透传即停）。"""

    async def _render_form(self, *, username: str = "", error: str = "", next_url: str = ""):
        html = await self.render_template(
            "cas_login.html",
            username=username,
            login_error=error,
            next_url=_safe_next_url(next_url),
            product_name=os.environ.get("DSH_PRODUCT_NAME", "渝电光明"),
            login_notice=os.environ.get("DSH_LOGIN_NOTICE", ""),
        )
        self.finish(html)

    async def get(self):
        if self.current_user:
            nxt = _normalize_next_url_for_user(
                _safe_next_url(self.get_argument("next", "")), self.current_user.name
            )
            self.redirect(nxt or f"/user/{self.current_user.name}/")
            return
        await self._render_form(next_url=self.get_argument("next", ""))

    async def post(self):
        username = str(self.get_body_argument("username", "") or "").strip()
        password = str(self.get_body_argument("password", "") or "")
        raw_next = _safe_next_url(
            self.get_body_argument("next", "") or self.get_argument("next", "")
        )
        if not username or not password:
            self.set_status(400)
            await self._render_form(
                username=username,
                error="请输入 ISC 域账号与登录口令",
                next_url=raw_next,
            )
            return

        try:
            user = await self.login_user({"username": username, "password": password})
        except web.HTTPError as exc:
            if exc.status_code == 403:
                await _render_403_access_denied(self, exc.log_message or "")
                return
            self.set_status(exc.status_code if exc.status_code in (400, 401, 429) else 401)
            await self._render_form(
                username=username,
                error=exc.log_message or "ISC 登录未通过，请核对后重试",
                next_url=raw_next,
            )
            return
        finally:
            password = ""

        if user is None:
            self.set_status(401)
            await self._render_form(
                username=username,
                error="ISC 登录未通过，请核对账号与口令",
                next_url=raw_next,
            )
            return

        next_url = _normalize_next_url_for_user(raw_next, user.name) or f"/user/{user.name}/"
        self.redirect(next_url)


class IscCasDirectAuthenticator(_JHubAuthenticator):
    """路线 B：CAS 账号密码表单直连认证器（无白名单过渡专用；口令仅瞬时内存按前端规则加密提交，零落盘零重试）。"""

    cas_base_url = _T_Unicode("", config=True)
    verify_service = _T_Unicode("", config=True)
    jit_provision = _T_Bool(True, config=True)
    rate_limit_max_failures = _T_Int(5, config=True)
    rate_limit_window_seconds = _T_Int(300, config=True)
    auto_login = False
    manage_groups = True
    allow_all = True
    enable_auth_state = True

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._rate_limiter = _DirectLoginRateLimiter(
            max_failures=int(getattr(self, "rate_limit_max_failures", 5) or 5),
            window_seconds=int(getattr(self, "rate_limit_window_seconds", 300) or 300),
        )

    def get_handlers(self, app):
        return [(r"/login", CasDirectLoginHandler)]

    async def _run_cas_direct(self, username: str, password: str) -> tuple[str, dict]:
        return await asyncio.to_thread(
            authenticate_cas_direct,
            self.cas_base_url,
            self.verify_service,
            username,
            password,
        )

    async def _platform_jit_upsert(self, profile: dict) -> bool:
        return await _platform_jit_upsert_request(profile, logger=getattr(self, "log", None))

    async def _platform_user_auth(self, username: str) -> tuple[list, bool, bool, str]:
        return await _platform_user_auth_request(username)

    async def authenticate(self, handler, data):
        payload = data or {}
        username = str(payload.get("username") or "").strip()
        password = str(payload.get("password") or "")
        client_ip = ""
        if handler is not None:
            req = getattr(handler, "request", None)
            client_ip = str(getattr(req, "remote_ip", "") or "").strip()

        if not username or not password:
            raise web.HTTPError(400, "请输入 ISC 域账号与登录口令")

        if self._rate_limiter.is_blocked(username, client_ip):
            raise web.HTTPError(
                429,
                "该账号短时间内登录失败次数过多，已触发防锁号保护（5 分钟后再试）",
            )

        try:
            resolved_user, clean_profile = await self._run_cas_direct(username, password)
        except CasDirectError as exc:
            self._rate_limiter.record_failure(username, client_ip)
            raise web.HTTPError(401, str(exc)) from exc
        finally:
            password = ""

        self._rate_limiter.reset_user(username)
        self._rate_limiter.reset_user(resolved_user)

        if self.jit_provision:
            await self._platform_jit_upsert(clean_profile)

        groups, enabled, platform_allowed, deny_reason = await self._platform_user_auth(
            resolved_user
        )
        _enforce_platform_access(groups, enabled, platform_allowed, deny_reason)

        _clear_stale_platform_cookie(handler)
        _emit_login_audit(resolved_user, getattr(self, "log", None))
        return {
            "name": resolved_user,
            "groups": groups,
            "auth_state": {"cas_profile": clean_profile},
        }

    async def refresh_user(self, user, handler=None):
        groups, enabled, platform_allowed, _deny_reason = await self._platform_user_auth(user.name)
        if not enabled or not platform_allowed:
            return False
        return {"name": user.name, "groups": groups}
