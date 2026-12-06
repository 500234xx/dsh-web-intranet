"""正式路线 A（国网重庆 ISC_SSO OAuth2.0）单元测试。

覆盖：
1. authorize 固定 response_type=token、干净 UUID/hex state（无 base64 = 填充）与多标签并发 state 池；
2. 隐式片段回调（#access_token=...）：GET 无缓存桥接页 + POST 校验 state 免调 accessToken 直查 profile；
3. 换票回调（?ticket=ST-... / ?code=...）：accessToken 兼容 302 Location 片段、200 JSON、200 表单纯文本
   以及 auto 模式 POST 405 自动切 GET；
4. 重庆真机 profile 脱敏（剔除 passWord/pwd）、JIT 建档、Fail-Closed 403 拦截与 get_user_groups 保全角色组；
5. 动态单点注销 IscLogoutHandler：登出前提取 iscUserId 回跳 /isc_sso/logout?iscUserId=...&redirect_uri=...
   与外网 sgid-sso ?service=...；
6. mock-isc 三种 OAuth2 联调形态（ticket+json / ticket+302 / ticket+form / implicit）与 Hub 配置契约。
"""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import json
import sys
import types
import urllib.parse
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]


def _b64_serialize(state: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(state).encode("utf-8")).decode("ascii")


def _b64_deserialize(raw: str) -> dict:
    if isinstance(raw, str):
        raw_b = raw.encode("ascii")
    else:
        raw_b = raw
    try:
        return json.loads(base64.urlsafe_b64decode(raw_b).decode("utf-8"))
    except Exception:
        return {}


def _load_isc_auth_oauth2_stubbed(monkeypatch, http_responder):
    """以轻量 Tornado / oauthenticator 桩加载 deploy/hub/isc_auth.py（兼容宿主机无 JupyterHub 环境）。"""

    class _FakeHTTPError(Exception):
        def __init__(self, status_code: int, log_message: str = ""):
            super().__init__(log_message)
            self.status_code = status_code
            self.log_message = log_message

    class _FakeHTTPRequest:
        def __init__(self, url: str, **kwargs):
            self.url = url
            self.kwargs = kwargs

    class _FakeAsyncHTTPClient:
        async def fetch(self, req, raise_error: bool = True):
            resp = http_responder(req)
            if raise_error and getattr(resp, "code", 200) >= 400:
                raise _FakeHTTPError(resp.code, f"HTTP {resp.code}")
            return resp

    class _FakeLoginHandler:
        def __init__(self):
            self.authenticator = None
            self.log = types.SimpleNamespace(
                info=lambda *a, **k: None,
                warning=lambda *a, **k: None,
            )
            self.cookies: dict[str, bytes] = {}
            self.redirect_calls: list[dict] = []
            self._next = ""

        def _generate_state_id(self):
            return "7308cad2aeae49598e9ddf2f6a0b111f"

        def _get_next_url(self):
            return self._next

        def get_secure_cookie(self, name):
            return self.cookies.get(name)

        def set_state_cookie(self, val):
            self.cookies["oauthenticator-state"] = val.encode("utf-8")

        def authorize_redirect(self, **kwargs):
            self.redirect_calls.append(kwargs)

    class _FakeCallbackHandler:
        def __init__(self):
            self.authenticator = None
            self.log = types.SimpleNamespace(
                info=lambda *a, **k: None,
                warning=lambda *a, **k: None,
            )
            self.args: dict[str, str] = {}
            self.cookies: dict[str, bytes] = {}
            self.cleared: list[str] = []
            self.headers_out: dict[str, str] = {}
            self.status_out: int = 200
            self.rendered: list[tuple[str, dict]] = []
            self.finished_body: str = ""
            self.redirected_to: str = ""
            self.current_user = None
            self.request = types.SimpleNamespace(path="/hub/oauth_callback")

        def get_argument(self, name, default=None):
            return self.args.get(name, default)

        def get_secure_cookie(self, name):
            return self.cookies.get(name)

        def _set_cookie(self, name, value, **kwargs):
            self.cookies[name] = value.encode("utf-8")

        def clear_cookie(self, name, **kwargs):
            self.cleared.append(name)
            self.cookies.pop(name, None)

        def set_header(self, k, v):
            self.headers_out[k] = v

        def set_status(self, code):
            self.status_out = code

        async def render_template(self, tpl, **kwargs):
            self.rendered.append((tpl, kwargs))
            return f"RENDERED:{tpl}:{kwargs.get('message', '')}"

        def finish(self, body=""):
            self.finished_body = body

        def redirect(self, url):
            self.redirected_to = url

        def check_error(self):
            err = self.get_argument("error", False)
            if err:
                raise _FakeHTTPError(400, f"OAuth error: {err}")

        def check_arguments(self):
            self.check_error()
            self.check_code()
            self.check_state()

        def get_next_url(self, user=None):
            return f"/user/{user.name}/" if user else "/hub/home"

        async def login_user(self):
            res = await self.authenticator.authenticate(self, None)
            if not res:
                return None
            return types.SimpleNamespace(name=res["name"], auth_model=res)

    class _FakeLogoutHandler:
        def __init__(self):
            self.authenticator = None
            self.current_user = None
            self.cleared: list[str] = []
            self.redirected_to: str = ""
            self.default_ran = False
            self.super_handle_ran = False

        def clear_cookie(self, name, **kwargs):
            self.cleared.append(name)

        def redirect(self, url):
            self.redirected_to = url

        async def default_handle_logout(self):
            self.default_ran = True
            # 模拟 JupyterHub 登出清理：执行后 current_user 置空
            self.current_user = None

        async def handle_logout(self):
            self.super_handle_ran = True
            self.clear_cookie("oauthenticator-state")

        async def render_logout_page(self):
            if getattr(self.authenticator, "logout_redirect_url", ""):
                self.redirect(self.authenticator.logout_redirect_url)

    class _FakeOAuthenticator:
        user_auth_state_key = "oauth_user"
        allow_all = True
        manage_groups = True
        enable_auth_state = True
        enable_pkce = False
        validate_server_cert = True
        scope: list[str] = []
        extra_authorize_params: dict = {}
        token_params: dict = {}
        userdata_token_method = "url"
        custom_403_message = "当前账号暂未开通平台使用权限"
        client_id = ""
        client_secret = ""
        token_url = ""
        userdata_url = ""
        oauth_callback_url = ""
        logout_redirect_url = ""

        def __init__(self, **kwargs):
            for k, v in kwargs.items():
                setattr(self, k, v)

        def get_callback_url(self, handler=None):
            return self.oauth_callback_url

        async def token_to_user(self, token_info):
            url = f"{self.userdata_url}?access_token={urllib.parse.quote(token_info['access_token'], safe='')}"
            hdrs = self.build_userdata_request_headers(
                token_info["access_token"], token_info["token_type"]
            )
            resp = await _FakeAsyncHTTPClient().fetch(
                _FakeHTTPRequest(url, method="GET", headers=hdrs)
            )
            return json.loads(resp.body.decode("utf-8"))

        async def authenticate(self, handler, data=None):
            params = self.build_access_tokens_request_params(handler, data)
            token_info = await self.get_token_info(handler, params)
            user_info = await self.token_to_user(token_info)
            username = self.user_info_to_username(user_info)
            auth_state = {
                "access_token": token_info["access_token"],
                "token_response": token_info,
                self.user_auth_state_key: user_info,
            }
            groups = sorted(await self.get_user_groups(auth_state))
            return {
                "name": username,
                "groups": groups,
                "auth_state": auth_state,
            }

    fake_oauth2 = types.ModuleType("oauthenticator.oauth2")
    fake_oauth2.STATE_COOKIE_NAME = "oauthenticator-state"
    fake_oauth2.OAuthLoginHandler = _FakeLoginHandler
    fake_oauth2.OAuthCallbackHandler = _FakeCallbackHandler
    fake_oauth2.OAuthLogoutHandler = _FakeLogoutHandler
    fake_oauth2.OAuthenticator = _FakeOAuthenticator
    fake_oauth2._serialize_state = _b64_serialize
    fake_oauth2._deserialize_state = _b64_deserialize
    fake_oauth_pkg = types.ModuleType("oauthenticator")
    fake_oauth_pkg.oauth2 = fake_oauth2

    fake_tornado = types.ModuleType("tornado")
    fake_tornado_web = types.ModuleType("tornado.web")
    fake_tornado_web.HTTPError = _FakeHTTPError
    fake_tornado_hc = types.ModuleType("tornado.httpclient")
    fake_tornado_hc.AsyncHTTPClient = _FakeAsyncHTTPClient
    fake_tornado_hc.HTTPRequest = _FakeHTTPRequest
    fake_tornado.web = fake_tornado_web
    fake_tornado.httpclient = fake_tornado_hc

    monkeypatch.setitem(sys.modules, "oauthenticator", fake_oauth_pkg)
    monkeypatch.setitem(sys.modules, "oauthenticator.oauth2", fake_oauth2)
    monkeypatch.setitem(sys.modules, "tornado", fake_tornado)
    monkeypatch.setitem(sys.modules, "tornado.web", fake_tornado_web)
    monkeypatch.setitem(sys.modules, "tornado.httpclient", fake_tornado_hc)

    spec = importlib.util.spec_from_file_location(
        "hub_isc_oauth2_formal_test", REPO_ROOT / "deploy/hub/isc_auth.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, _FakeHTTPError


def test_isc_oauth2_authorize_uses_fixed_token_and_clean_state_pool(monkeypatch):
    """验证正式路线 A 发起授权固定 response_type=token、干净 state（无 base64 =）、多标签并发池共存。"""
    mod, _ = _load_isc_auth_oauth2_stubbed(monkeypatch, lambda req: types.SimpleNamespace(code=200, body=b"{}"))
    authn = mod.IscAuthenticator(
        client_id="99c0c4f97e421315018068f8df30678d",
        oauth_callback_url="http://dsh.cq.sgcc.com.cn/hub/oauth_callback",
        oauth_response_type="token",
        scope=[],
        enable_pkce=False,
    )

    h1 = mod.IscLoginHandler()
    h1.authenticator = authn
    h1._next = "/services/platform/ops"
    h1._generate_state_id = lambda: "aaaa1111bbbb2222cccc3333dddd4444"
    h1.get()

    assert len(h1.redirect_calls) == 1
    call1 = h1.redirect_calls[0]
    assert call1["response_type"] == "token"
    assert call1["client_id"] == "99c0c4f97e421315018068f8df30678d"
    assert call1["redirect_uri"] == "http://dsh.cq.sgcc.com.cn/hub/oauth_callback"
    assert call1["scope"] == []
    assert call1["extra_params"]["state"] == "aaaa1111bbbb2222cccc3333dddd4444"
    assert "=" not in call1["extra_params"]["state"]

    # 第二个标签页复用同一浏览器 Cookie 发起新登录，不覆盖 Tab 1 的 state
    h2 = mod.IscLoginHandler()
    h2.authenticator = authn
    h2.cookies = dict(h1.cookies)
    h2._next = "/user/olduser/"
    h2._generate_state_id = lambda: "eeee5555ffff66667777888899990000"
    h2.get()

    states = mod._decode_cookie_states(h2.cookies["oauthenticator-state"].decode("utf-8"))
    assert "aaaa1111bbbb2222cccc3333dddd4444" in states
    assert "eeee5555ffff66667777888899990000" in states


def test_isc_oauth2_parse_all_three_access_token_wire_formats(monkeypatch):
    """验证 /isc_sso/oauth2.0/accessToken 三种实网回包（302 Location 片段 / JSON / 表单纯文本）全部精确解析。"""
    mod, FakeHTTPError = _load_isc_auth_oauth2_stubbed(
        monkeypatch, lambda req: types.SimpleNamespace(code=200, body=b"{}")
    )

    # 1) 文档步骤 2 实示：302 Location 携带 #access_token=TGT-...&state=...&expires=7200&token_type=bearer
    t_302 = mod.parse_isc_oauth_token_response(
        302,
        {
            "Location": (
                "http://localhost:8080/oauth_demo/dashboard"
                "#access_token=TGT-7-ZnNCwhNKge2VdIpE6396wW1kZMOtxN"
                "&state=25e52a63-700a-48f0-9614-61004ea20557"
                "&expires=7200&token_type=bearer"
            )
        },
        b"",
    )
    assert t_302["access_token"] == "TGT-7-ZnNCwhNKge2VdIpE6396wW1kZMOtxN"
    assert t_302["expires"] == 7200
    assert t_302["token_type"] == "bearer"

    # 2) 200 JSON 省略 token_type -> 自动补齐 bearer
    t_json = mod.parse_isc_oauth_token_response(
        200,
        {"Content-Type": "application/json"},
        b'{"access_token":"AT-700-KrpWMF5t1j9TjDihB1Sc9f2zM9Qv8cSr","expires":7200}',
    )
    assert t_json["access_token"] == "AT-700-KrpWMF5t1j9TjDihB1Sc9f2zM9Qv8cSr"
    assert t_json["token_type"] == "bearer"
    assert t_json["expires"] == 7200

    # 3) 200 Apereo CAS 经典纯文本表单回包
    t_form = mod.parse_isc_oauth_token_response(
        200,
        {"Content-Type": "text/plain; charset=utf-8"},
        b"access_token=AT-700-FORM-TOKEN&expires=3600",
    )
    assert t_form["access_token"] == "AT-700-FORM-TOKEN"
    assert t_form["token_type"] == "bearer"
    assert t_form["expires"] == 3600

    # 4) 302 跳回登录页（无 access_token）-> 400 触发平滑重登
    with pytest.raises(FakeHTTPError) as e_expired:
        mod.parse_isc_oauth_token_response(
            302, {"Location": "http://cas.cq.sgcc.com.cn/isc_sso/login"}, b""
        )
    assert e_expired.value.status_code == 400

    # 5) 401/403 客户端配置错误 -> 403
    with pytest.raises(FakeHTTPError) as e_401:
        mod.parse_isc_oauth_token_response(401, {}, b'{"error":"invalid_client"}')
    assert e_401.value.status_code == 403


def test_isc_oauth2_implicit_fragment_bridge_and_real_cq_profile_closure(monkeypatch):
    """验证简化模式隐式 #access_token 全链路：GET 桥接页 -> POST 验 state -> 免调 accessToken ->
    profile 真机字段脱敏 -> JIT 建档 -> 准入放行 -> 保留 platform-admin 角色组 -> 仅清 dsh-platform-session。"""
    token_endpoint_calls = 0
    jit_payloads: list[dict] = []
    profile_headers_seen: list[dict] = []
    authz = {"enabled": True, "platform_allowed": True, "groups": ["platform-admin"]}

    # 真实重庆 ISC 截图返回形态（另注入一条 passWord 验证强制脱敏）
    cq_profile = {
        "logintime": 1765526944167,
        "iscUserSourceId": "cqisc",
        "iscAdCode": "cqisc",
        "scop": "0",
        "baseOrgId": "baf771286c424276b06a842254dfee8a",
        "ip": "26.64.249.229",
        "name": "吴伟T",
        "id": "330000000118008",
        "state": 1,
        "provinceId": "cq",
        "iscUserId": "330000000118008",
        "username": "cqisc",
        "passWord": "MUST_BE_SCRUBBED_BEFORE_JIT_AND_STATE",
    }

    def _responder(req):
        nonlocal token_endpoint_calls
        if "/isc_sso/oauth2.0/accessToken" in req.url:
            token_endpoint_calls += 1
            return types.SimpleNamespace(code=500, headers={}, body=b"should not be called")
        if "/isc_sso/oauth2.0/profile" in req.url:
            profile_headers_seen.append(dict(req.kwargs.get("headers") or {}))
            assert "access_token=AT-700-IMPLICIT" in req.url
            return types.SimpleNamespace(
                code=200,
                headers={"Content-Type": "application/json"},
                body=json.dumps(cq_profile, ensure_ascii=False).encode("utf-8"),
            )
        if "/api/idp/jit_upsert" in req.url:
            jit_payloads.append(json.loads(req.kwargs["body"].decode("utf-8")))
            return types.SimpleNamespace(code=200, headers={}, body=b'{"ok":true}')
        if "/api/idp/user_groups/cqisc" in req.url:
            return types.SimpleNamespace(code=200, headers={}, body=json.dumps(authz).encode("utf-8"))
        return types.SimpleNamespace(code=404, headers={}, body=b"not found")

    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-oauth2-token")
    mod, _ = _load_isc_auth_oauth2_stubbed(monkeypatch, _responder)
    audit_events: list[tuple[str, str]] = []
    mod.AUDIT_HOOK = lambda act, actor: audit_events.append((act, actor))

    authn = mod.IscAuthenticator(
        client_id="99c0c4f97e421315018068f8df30678d",
        token_url="http://25.64.71.208/isc_sso/oauth2.0/accessToken",
        userdata_url="http://25.64.71.208/isc_sso/oauth2.0/profile",
        oauth_callback_url="http://dsh.cq.sgcc.com.cn/hub/oauth_callback",
        jit_provision=True,
    )

    state_cookie = _b64_serialize(
        {
            "state_id": "st-implicit-1",
            "next_url": "/user/someone_else/",
            "states": {
                "st-other-tab": {"state_id": "st-other-tab", "next_url": "/services/platform/ops"},
                "st-implicit-1": {"state_id": "st-implicit-1", "next_url": "/user/someone_else/"},
            },
        }
    ).encode("utf-8")

    # 1) 浏览器带 #access_token 访问 GET /hub/oauth_callback（服务端看不到 hash）-> 渲染无缓存桥接页
    cb_get = mod.IscCallbackHandler()
    cb_get.authenticator = authn
    cb_get.cookies["oauthenticator-state"] = state_cookie
    asyncio.run(cb_get.get())
    assert cb_get.rendered and cb_get.rendered[0][0] == "oauth_fragment_callback.html"
    assert "no-store" in cb_get.headers_out.get("Cache-Control", "")
    assert cb_get.redirected_to == ""

    # 2) 桥接页 JS 提取 #access_token 后 POST 回传 /hub/oauth_callback
    cb_post = mod.IscCallbackHandler()
    cb_post.authenticator = authn
    cb_post.cookies["oauthenticator-state"] = state_cookie
    cb_post.args = {
        "access_token": "AT-700-IMPLICIT",
        "state": "st-implicit-1",
        "expires": "7200",
        "token_type": "bearer",
    }
    asyncio.run(cb_post.post())

    assert token_endpoint_calls == 0  # 隐式拿到 access_token 直接免调 accessToken
    assert len(jit_payloads) == 1
    assert jit_payloads[0]["iscAdCode"] == "cqisc"
    assert jit_payloads[0]["iscUserId"] == "330000000118008"
    assert "passWord" not in jit_payloads[0]
    assert "Authorization" not in profile_headers_seen[0]  # userdata_token_method=url 时不附多余 Authorization 头
    # 跨账号 next_url (/user/someone_else/) 自动归位到 /user/cqisc/
    assert cb_post.redirected_to == "/services/platform/oauth_login?next=%2Fuser%2Fcqisc%2F"
    # 另一标签页 state 仍保留在池中未误删
    rem_states = mod._decode_cookie_states(cb_post.cookies["oauthenticator-state"].decode("utf-8"))
    assert "st-other-tab" in rem_states and "st-implicit-1" not in rem_states
    assert "dsh-platform-session" in cb_post.cleared
    assert audit_events == [("login", "cqisc")]

    # 3) 验证未获准入账号在 OAuth2 回调直接渲染 403 中文受限页（零唤醒）
    authz["platform_allowed"] = False
    cb_denied = mod.IscCallbackHandler()
    cb_denied.authenticator = authn
    cb_denied.cookies["oauthenticator-state"] = _b64_serialize(
        {"state_id": "st-deny", "states": {"st-deny": {"state_id": "st-deny", "next_url": ""}}}
    ).encode("utf-8")
    cb_denied.args = {"access_token": "AT-700-IMPLICIT", "state": "st-deny"}
    asyncio.run(cb_denied.post())
    assert cb_denied.status_out == 403
    assert cb_denied.rendered and cb_denied.rendered[0][0] == "error.html"
    assert cb_denied.rendered[0][1]["access_denied"] is True

    # 4) 验证 ISC 返回 ?error=invalid_client 时展示 400 错误页，不死循环重定向 /hub/oauth_login
    cb_err = mod.IscCallbackHandler()
    cb_err.authenticator = authn
    cb_err.args = {"error": "invalid_client", "error_description": "未注册的 client_id"}
    asyncio.run(cb_err.get())
    assert cb_err.status_out == 400
    assert cb_err.redirected_to == ""
    assert cb_err.rendered and cb_err.rendered[0][0] == "error.html"


def test_isc_oauth2_ticket_exchange_405_get_fallback_and_302_location(monkeypatch):
    """验证 ?ticket=ST-... 回调：POST accessToken 遇 405 自动切 GET，并从 302 Location 片段取 TGT/AT 令牌。"""
    token_requests: list[tuple[str, str, dict]] = []

    def _responder(req):
        if "/isc_sso/oauth2.0/accessToken" in req.url:
            method = req.kwargs.get("method", "GET")
            assert req.kwargs.get("follow_redirects") is False
            token_requests.append((method, req.url, dict(req.kwargs)))
            if method == "POST":
                return types.SimpleNamespace(code=405, headers={}, body=b"Method Not Allowed")
            # GET 回退返回文档示例的 302 Location #access_token=TGT-...
            assert "client_id=10001" in req.url
            assert "code=ST-11-TICKET" in req.url
            assert "client_secret=" not in req.url  # 未配置 client_secret 时不发空参数
            return types.SimpleNamespace(
                code=302,
                headers={
                    "Location": (
                        "http://dsh.cq.sgcc.com.cn/hub/oauth_callback"
                        "#access_token=TGT-7-TOKEN-FROM-GET&state=st-ticket-1&expires=7200&token_type=bearer"
                    )
                },
                body=b"",
            )
        if "/isc_sso/oauth2.0/profile" in req.url:
            assert "access_token=TGT-7-TOKEN-FROM-GET" in req.url
            # 同时验证 Apereo CAS 嵌套 attributes 兼容 + 脱敏
            return types.SimpleNamespace(
                code=200,
                headers={},
                body=json.dumps(
                    {
                        "id": "330000000118008",
                        "attributes": {
                            "iscAdCode": ["dengjunlin"],
                            "name": ["邓钧霖"],
                            "baseOrgId": ["o9"],
                            "pwdHash": "DROP_ME",
                        },
                    },
                    ensure_ascii=False,
                ).encode("utf-8"),
            )
        if "/api/idp/jit_upsert" in req.url:
            return types.SimpleNamespace(code=200, headers={}, body=b'{"ok":true}')
        if "/api/idp/user_groups/dengjunlin" in req.url:
            return types.SimpleNamespace(
                code=200,
                headers={},
                body=json.dumps(
                    {"enabled": True, "platform_allowed": True, "groups": ["platform-admin"]}
                ).encode("utf-8"),
            )
        return types.SimpleNamespace(code=404, headers={}, body=b"not found")

    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-test-token")
    mod, _ = _load_isc_auth_oauth2_stubbed(monkeypatch, _responder)

    authn = mod.IscAuthenticator(
        client_id="10001",
        client_secret="",
        token_url="http://cas.cq.sgcc.com.cn/isc_sso/oauth2.0/accessToken",
        userdata_url="http://cas.cq.sgcc.com.cn/isc_sso/oauth2.0/profile",
        oauth_callback_url="http://dsh.cq.sgcc.com.cn/hub/oauth_callback",
        token_request_method="auto",
        jit_provision=True,
    )

    cb = mod.IscCallbackHandler()
    cb.authenticator = authn
    cb.cookies["oauthenticator-state"] = _b64_serialize(
        {"state_id": "st-ticket-1", "states": {"st-ticket-1": {"state_id": "st-ticket-1", "next_url": "/services/platform/ops"}}}
    ).encode("utf-8")
    cb.args = {"ticket": "ST-11-TICKET ", "state": "st-ticket-1"}  # 带尾随空格也自动 strip

    res = asyncio.run(authn.authenticate(cb, None))
    assert [m for m, _, _ in token_requests] == ["POST", "GET"]
    assert res["name"] == "dengjunlin"
    assert res["groups"] == ["platform-admin"]
    assert res["auth_state"]["oauth_user"]["iscUserId"] == "330000000118008"
    assert "pwdHash" not in res["auth_state"]["oauth_user"]


def test_isc_oauth2_logout_handler_carries_isc_user_id_and_supports_sgid_sso(monkeypatch):
    """验证 IscLogoutHandler 登出前提取 iscUserId、清 Cookie，并按内网 isc_sso / 外网 sgid-sso 规范跳转。"""
    mod, _ = _load_isc_auth_oauth2_stubbed(monkeypatch, lambda req: types.SimpleNamespace(code=200, body=b"{}"))

    class _FakeUser:
        name = "cqisc"

        async def get_auth_state(self):
            return {
                "oauth_user": {
                    "iscAdCode": "cqisc",
                    "iscUserId": "330000000118008",
                    "id": "330000000118008",
                }
            }

    # 1) 内网 isc_sso 注销：携带 iscUserId + redirect_uri
    authn_intranet = mod.IscAuthenticator(
        isc_logout_base_url="http://25.64.71.208/isc_sso/logout",
        isc_logout_return_url="http://dsh.cq.sgcc.com.cn/hub/login",
        isc_logout_param="redirect_uri",
    )
    lh = mod.IscLogoutHandler()
    lh.authenticator = authn_intranet
    lh.current_user = _FakeUser()

    async def _run_logout(handler):
        await handler.default_handle_logout()
        await handler.handle_logout()
        await handler.render_logout_page()

    asyncio.run(_run_logout(lh))
    assert lh.default_ran is True
    assert lh.super_handle_ran is True
    assert "dsh-platform-session" in lh.cleared
    assert "oauthenticator-state" in lh.cleared
    assert lh.redirected_to == (
        "http://25.64.71.208/isc_sso/logout"
        "?iscUserId=330000000118008"
        "&redirect_uri=http%3A%2F%2Fdsh.cq.sgcc.com.cn%2Fhub%2Flogin"
    )

    # 2) 外网 sgid-sso 注销：仅带 service=...，不发 iscUserId
    authn_ext = mod.IscAuthenticator(
        isc_logout_base_url="http://id.sgcc.com.cn/sgid-sso/logout",
        isc_logout_return_url="https://dsh.cq.sgcc.com.cn/hub/login",
        isc_logout_param="service",
    )
    lh_ext = mod.IscLogoutHandler()
    lh_ext.authenticator = authn_ext
    lh_ext.current_user = _FakeUser()
    asyncio.run(_run_logout(lh_ext))
    assert lh_ext.redirected_to == (
        "http://id.sgcc.com.cn/sgid-sso/logout"
        "?service=https%3A%2F%2Fdsh.cq.sgcc.com.cn%2Fhub%2Flogin"
    )


def test_fragment_bridge_template_es5_compat_and_xsrf():
    """验证 oauth_fragment_callback.html 含 JupyterHub {{ xsrf }}、无 ES6 语法（兼容老内核国网浏览器）。"""
    tpl = (REPO_ROOT / "deploy/hub/templates/oauth_fragment_callback.html").read_text(encoding="utf-8")
    assert '<input type="hidden" name="_xsrf" value="{{ xsrf }}">' in tpl
    assert "window.location.hash" in tpl
    assert "history.replaceState" in tpl
    script_body = tpl.split("<script>", 1)[1].split("</script>", 1)[0]
    for es6_token in ("const ", "let ", "=>"):
        assert es6_token not in script_body


def test_hub_oauth2_config_and_compose_contract():
    """验证正式路线 A（DSH_ISC_MODE=oauth2）在 jupyterhub_config / compose / .env.example / mock-isc 源码中的接线契约。"""
    jh_src = (REPO_ROOT / "deploy/hub/jupyterhub_config.py").read_text(encoding="utf-8")
    compose_src = (REPO_ROOT / "deploy/stacks/04-core/compose.yml").read_text(encoding="utf-8")
    env_src = (REPO_ROOT / "deploy/.env.example").read_text(encoding="utf-8")
    mock_src = (REPO_ROOT / "deploy/mock-isc/app.py").read_text(encoding="utf-8")

    assert "c.IscAuthenticator.oauth_response_type = ISC_OAUTH_RESPONSE_TYPE" in jh_src
    assert "c.IscAuthenticator.token_request_method = ISC_OAUTH_TOKEN_METHOD" in jh_src
    assert "c.IscAuthenticator.jit_provision = ISC_JIT" in jh_src
    assert "c.IscAuthenticator.isc_logout_base_url = ISC_OAUTH_LOGOUT_URL" in jh_src
    assert "c.IscAuthenticator.isc_logout_return_url = ISC_OAUTH_LOGOUT_RETURN" in jh_src
    assert "c.IscAuthenticator.isc_logout_param = ISC_OAUTH_LOGOUT_PARAM" in jh_src
    assert "DSH_ISC_MODE=oauth2 必须配置由 ISC 统一权限平台颁发的 DSH_ISC_CLIENT_ID" in jh_src
    assert "DSH_ISC_OAUTH_RESPONSE_TYPE: ${DSH_ISC_OAUTH_RESPONSE_TYPE:-token}" in compose_src
    assert "DSH_ISC_OAUTH_TOKEN_METHOD: ${DSH_ISC_OAUTH_TOKEN_METHOD:-auto}" in compose_src
    assert "DSH_ISC_OAUTH_LOGOUT_URL: ${DSH_ISC_OAUTH_LOGOUT_URL:-}" in compose_src
    assert "DSH_ISC_OAUTH_LOGOUT_PARAM: ${DSH_ISC_OAUTH_LOGOUT_PARAM:-}" in compose_src
    assert "DSH_ISC_MODE=oauth2" in env_src
    assert "DSH_ISC_OAUTH_RESPONSE_TYPE=token" in env_src
    assert '@app.api_route("/isc_sso/oauth2.0/accessToken", methods=["GET", "POST"])' in mock_src
    assert 'if oauth_flow == "implicit":' in mock_src


@pytest.mark.skipif(
    sys.version_info < (3, 12),
    reason="deploy/mock-isc/app.py uses Python 3.12+ PEP 701 syntax",
)
def test_mock_isc_oauth2_all_modes(monkeypatch):
    """验证 mock-isc 完整支持重庆 OAuth2 三种模式（ticket+form/GET、implicit #access_token、完整真机 profile 字段）。"""
    spec = importlib.util.spec_from_file_location("mock_isc_oauth2_unit", REPO_ROOT / "deploy/mock-isc/app.py")
    assert spec and spec.loader
    mock_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mock_mod)
    tc = TestClient(mock_mod.app)

    # 1) ticket + GET accessToken (form text) + profile
    monkeypatch.setenv("ISC_MOCK_OAUTH_FLOW", "ticket")
    monkeypatch.setenv("ISC_MOCK_TOKEN_FORMAT", "form")
    r_auth = tc.post(
        "/isc_sso/oauth2.0/authorize",
        data={
            "login_name": "dengjunlin",
            "password": "Cqep.1234",
            "client_id": mock_mod.CLIENT_ID,
            "redirect_uri": "http://127.0.0.1:8000/hub/oauth_callback",
            "state": "st-mock-1",
        },
        follow_redirects=False,
    )
    assert r_auth.status_code == 302
    loc = r_auth.headers["location"]
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(loc).query)
    ticket = q["ticket"][0]
    assert q["state"][0] == "st-mock-1"

    r_tok = tc.get(
        "/isc_sso/oauth2.0/accessToken",
        params={
            "client_id": mock_mod.CLIENT_ID,
            "code": ticket,
            "redirect_uri": "http://127.0.0.1:8000/hub/oauth_callback",
            "state": "st-mock-1",
        },
        follow_redirects=False,
    )
    assert r_tok.status_code == 200
    assert r_tok.text.startswith("access_token=AT-")
    tok_val = urllib.parse.parse_qs(r_tok.text)["access_token"][0]

    r_prof = tc.get("/isc_sso/oauth2.0/profile", params={"access_token": tok_val})
    assert r_prof.status_code == 200
    prof = r_prof.json()
    assert prof["iscAdCode"] == "dengjunlin"
    assert prof["id"] == prof["iscUserId"]
    assert prof["username"] == "dengjunlin"
    assert prof["state"] == 1
    assert isinstance(prof["logintime"], int)

    # 2) implicit #access_token 回跳模式
    monkeypatch.setenv("ISC_MOCK_OAUTH_FLOW", "implicit")
    r_imp = tc.post(
        "/isc_sso/oauth2.0/authorize",
        data={
            "login_name": "dengjunlin",
            "password": "Cqep.1234",
            "client_id": mock_mod.CLIENT_ID,
            "redirect_uri": "http://127.0.0.1:8000/hub/oauth_callback",
            "state": "st-imp-2",
        },
        follow_redirects=False,
    )
    assert r_imp.status_code == 302
    imp_frag = urllib.parse.parse_qs(urllib.parse.urlsplit(r_imp.headers["location"]).fragment)
    assert imp_frag["access_token"][0].startswith("AT-")
    assert imp_frag["state"][0] == "st-imp-2"
    assert imp_frag["token_type"][0] == "bearer"
