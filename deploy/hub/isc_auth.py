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

from oauthenticator.oauth2 import OAuthCallbackHandler, OAuthenticator
from tornado import web


# jupyterhub_config 在登录成功后挂上审计回调。未挂上时登录照常
# （与 intranet_auth 同一模式）。
AUDIT_HOOK = None


class IscCallbackHandler(OAuthCallbackHandler):
    """ISC 回调给的是 ticket 不是 code，两者等价处理。"""

    def check_code(self):
        if not (
            self.get_argument("code", False)
            or self.get_argument("ticket", False)
        ):
            raise web.HTTPError(400, "OAuth callback made without a code")


class IscAuthenticator(OAuthenticator):
    """ISC_SSO OAuth2。用户名取 profile 的 iscAdCode。"""

    callback_handler = IscCallbackHandler
    login_service = "ISC_SSO"

    async def authenticate(self, handler, data):
        result = await super().authenticate(handler, data)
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
        # ISC profile 不带分组：问平台的同步落地表 + 自有授权表
        # （/api/idp/user_groups 已翻译成组名契约）
        user_info["groups"] = await self._platform_groups(name)
        return user_info

    async def _platform_groups(self, username: str) -> list:
        import os
        import urllib.parse

        from tornado.httpclient import AsyncHTTPClient, HTTPRequest

        base = os.environ.get(
            "DSH_PLATFORM_INTERNAL_URL", "http://platform:8000"
        ).rstrip("/")
        token = os.environ.get("DSH_PLATFORM_API_TOKEN", "")
        if not token:
            return []
        try:
            resp = await AsyncHTTPClient().fetch(HTTPRequest(
                f"{base}/api/idp/user_groups/"
                + urllib.parse.quote(username, safe=""),
                headers={"Authorization": f"token {token}"},
                request_timeout=8,
            ))
            import json as _json

            return list(
                _json.loads(resp.body.decode()).get("groups") or []
            )
        except Exception:
            return []
