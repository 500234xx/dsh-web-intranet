"""ISC_SSO 统一权限平台认证（OAuth2 变种三步）。

手册流程：
  1. GET {base}/isc_sso/oauth2.0/authorize?response_type=code&client_id&redirect_uri&state
     → 回调 ?ticket=ST-x&state=y（ISC 的 ticket 相当于标准 code）
  2. POST {base}/isc_sso/oauth2.0/accessToken（client_id+code+redirect_uri+state）
     → {access_token, expires, token_type}
  3. GET {base}/isc_sso/oauth2.0/profile?access_token=
     → {iscAdCode, name, iscUserId, baseOrgId, ...}

username = iscAdCode（登录账号）；name 是显示名，不进 username
——用户数据卷按 username 命名，改名不换卷。

ISC profile 不带分组：登录时 hub 调平台的
``/api/idp/user_groups`` 拿内部角色组名（组名即角色名，
platform-admin 等；组织/岗位信息落 isc_* 表供台账直读）。
"""

import re
from oauthenticator.oauth2 import (
    STATE_COOKIE_NAME,
    OAuthCallbackHandler,
    OAuthenticator,
    OAuthLoginHandler,
    _deserialize_state,
    _serialize_state,
)
from tornado import web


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
                # 丢弃失效/重复刷新的回调 ticket，绝不执行 login_user()（严格保持 CSRF 防护），
                # 已登录则回本人工作台，未登录则自动重新发起干净的 OAuth 登录流程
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
                try:
                    self.clear_cookie("dsh-platform-session", path="/")
                except Exception:
                    pass
                self.set_status(403)
                html = await self.render_template(
                    "error.html",
                    status_code=403,
                    status_message="Forbidden",
                    message=exc.log_message
                    or "当前账号暂未开通『信通千问』平台使用权限，请联系管理员在运营管理台开通授权",
                    access_denied=True,
                )
                self.finish(html)
                return
            raise
        if user is None:
            raise web.HTTPError(403, self.authenticator.custom_403_message)
        self.redirect(self.get_next_url(user))


class IscAuthenticator(OAuthenticator):
    """ISC_SSO OAuth2。用户名取 profile 的 iscAdCode。"""

    login_handler = IscLoginHandler
    callback_handler = IscCallbackHandler
    login_service = "ISC_SSO"

    async def authenticate(self, handler, data):
        result = await super().authenticate(handler, data)
        if result and handler is not None:
            # 换账号直接重登时清理上一位用户的平台共用会话 Cookie，彻底杜绝跨账号串身份；
            # 注意绝不能清除 dsh-platform-oauth（直连 /services/platform/ops 未登录跳 Hub 时正处于该 OAuth state 周期内）
            try:
                handler.clear_cookie("dsh-platform-session", path="/")
            except Exception:
                pass
        if AUDIT_HOOK:
            if isinstance(result, str):
                actor = result
            elif isinstance(result, dict):
                actor = str(result.get("name") or "")
            else:
                actor = str(getattr(result, "name", "") or "")
            if actor:
                try:
                    AUDIT_HOOK("login", actor)
                except Exception:
                    self.log.warning("登录审计失败", exc_info=True)
        return result

    def build_access_tokens_request_params(self, handler, data=None):
        ticket = handler.get_argument("code", "") or handler.get_argument(
            "ticket", ""
        )
        if not ticket:
            raise web.HTTPError(400, "Authentication Cancelled.")
        # 手册参数表：client_id、code、redirect_uri、state。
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
        # ISC profile 不带分组：问平台的同步落地表 + 自有授权表、启停熔断表与平台准入范围
        groups, enabled, platform_allowed, _deny_reason = await self._platform_user_auth(name)
        if not enabled:
            if _deny_reason and _deny_reason != "disabled":
                raise web.HTTPError(403, _deny_reason)
            raise web.HTTPError(403, "当前账号已被平台管理员停用，请联系管理员恢复")
        if not platform_allowed:
            raise web.HTTPError(
                403,
                "当前账号暂未开通『信通千问』平台使用权限，请联系管理员在运营管理台开通授权",
            )
        user_info["groups"] = groups
        return user_info

    async def refresh_user(self, user, handler=None):
        _groups, enabled, platform_allowed, _deny_reason = await self._platform_user_auth(user.name)
        if not enabled or not platform_allowed:
            return False
        # ISC OAuth2 票据令牌为一次性短期令牌且无 refresh_token；
        # 平台实时准入表与启停熔断表核验通过后直接放行并刷新角色组，避免冷态自动化唤醒与常驻保活因旧 access_token 过期被拒。
        return {"name": user.name, "groups": _groups}

    async def _platform_user_auth(self, username: str) -> tuple[list, bool, bool, str]:
        import json as _json
        import os
        import urllib.parse

        from tornado.httpclient import AsyncHTTPClient, HTTPRequest

        fail_closed = ([], False, False, "平台准入服务暂不可用，请稍后重试")
        base = os.environ.get(
            "DSH_PLATFORM_INTERNAL_URL", "http://platform:8000"
        ).rstrip("/")
        token = os.environ.get("DSH_PLATFORM_API_TOKEN", "").strip()
        if not token:
            return fail_closed
        try:
            resp = await AsyncHTTPClient().fetch(HTTPRequest(
                f"{base}/api/idp/user_groups/"
                + urllib.parse.quote(username, safe=""),
                headers={"Authorization": f"token {token}"},
                request_timeout=8,
            ))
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
