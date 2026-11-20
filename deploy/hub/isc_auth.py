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

ISC profile 不带分组。过渡期用 ``user_groups`` 配置把 iscAdCode
映射到平台分组名（platform-admin、dept|…、plugin|… 同 Casdoor
组名契约）；正式接入后业务角色由平台侧同步顶替。
"""

from oauthenticator.oauth2 import OAuthCallbackHandler, OAuthenticator
from tornado import web
from traitlets import Dict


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

    # 过渡期的分组映射：{iscAdCode: ["platform-admin", "dept|…", ...]}
    # 正式接入后由业务角色同步顶替（platform 侧 /api/idp/sync）。
    user_groups = Dict(
        config=True,
        help="iscAdCode → 组名列表（platform-admin/dept|/plugin| 契约）",
    )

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
        # ISC profile 不带分组：过渡期映射进 groups，
        # hub 的 manage_groups + load_roles 照旧翻译成角色
        user_info["groups"] = list(self.user_groups.get(name, []))
        return user_info
