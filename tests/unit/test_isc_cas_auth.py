"""重庆内网真实 ISC-SSO（Apereo CAS 3.0 路线 A + SM2/SM3 路线 B）、JIT 建档与组织花名册导入单测。"""

from __future__ import annotations

import asyncio
import http.server
import importlib.util
import json
import os
import sys
import threading
import types
import urllib.parse
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_module(name: str, rel_path: str):
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sm_crypto = _load_module("_test_hub_sm_crypto", "deploy/hub/sm_crypto.py")
isc_cas = _load_module("_test_hub_isc_cas", "deploy/hub/isc_cas.py")


# ---------------------------------------------------------------------------
# 1. 国密 SM3 / SM2（GB/T 32905 & GB/T 32918）算法与重庆 ISC 字段加密自检
# ---------------------------------------------------------------------------


def test_sm3_standard_vectors_and_sm2_roundtrip():
    # GB/T 32905-2016 附录 A 标准测试向量（验证 0x80 填充而非 0x81）
    assert sm_crypto.sm3_hex(b"abc") == (
        "66c7f0f462eeedd9d1f2d46bdc10e4e24167c4875cf2f7a2297da02b8f4ba8e0"
    )
    assert sm_crypto.sm3_hex(b"abcd" * 16) == (
        "debe9ff92275b8a138604889c18e5a4d6fdb70e5387e5765293dcba39c0c5732"
    )

    priv, pub_hex = sm_crypto.sm2_generate_keypair()
    assert pub_hex.startswith("04") and len(pub_hex) == 130

    # SM2 ASN.1 DER 小写 hex 加解密往返
    ct = sm_crypto.sm2_encrypt_der_hex(pub_hex, b"Cqep.1234!@#")
    assert ct == ct.lower() and ct.startswith("30")
    assert sm_crypto.sm2_decrypt_der_hex(priv, ct) == b"Cqep.1234!@#"

    # 密文篡改必须触发 C3 完整性校验失败
    tampered = ct[:-2] + ("ff" if ct[-2:] != "ff" else "00")
    with pytest.raises(ValueError):
        sm_crypto.sm2_decrypt_der_hex(priv, tampered)

    # 重庆 ISC 前端字段加密：SM2(SM3(v) + Random8 + v)
    enc_user = sm_crypto.encrypt_isc_field("dengjunlin", pub_hex)
    assert sm_crypto.unwrap_isc_field(priv, enc_user) == "dengjunlin"
    enc_pwd = sm_crypto.encrypt_isc_field("P@ss#2026!中文", pub_hex)
    assert sm_crypto.unwrap_isc_field(priv, enc_pwd) == "P@ss#2026!中文"

    # 防重放签名校验
    rt, nonce, sign = sm_crypto.make_anti_replay()
    assert len(nonce) == 32 and nonce[12] == "4" and nonce[16] in "89ab"
    assert sm_crypto.verify_anti_replay(rt, nonce, sign) is True
    assert sm_crypto.verify_anti_replay(rt, nonce, "0" * 64) is False


# ---------------------------------------------------------------------------
# 2. CAS 3.0 XML 解析与 <cas:user> 强制脱敏红线
# ---------------------------------------------------------------------------


def test_cas_xml_parse_and_mandatory_password_scrub():
    raw_prof = {
        "iscAdCode": "dengjunlin",
        "name": "邓钧霖",
        "iscUserId": "u-dengjunlin",
        "baseOrgId": "o9",
        "provinceId": "500000",
        "passWord": "SENSITIVE_HASH_DO_NOT_LEAK",
        "userPwd": "ANOTHER_SECRET",
        "nested": {"ok": 1, "rawPassword": "LEAK", "safe": "yes"},
    }
    encoded = urllib.parse.quote(json.dumps(raw_prof, ensure_ascii=False), safe="")
    xml = (
        '<cas:serviceResponse xmlns:cas="http://www.yale.edu/tp/cas">'
        "<cas:authenticationSuccess>"
        f"<cas:user>{encoded}</cas:user>"
        "</cas:authenticationSuccess>"
        "</cas:serviceResponse>"
    )
    username, clean = isc_cas.parse_cas_validate_xml(xml)
    assert username == "dengjunlin"
    assert clean["name"] == "邓钧霖"
    assert clean["baseOrgId"] == "o9"
    assert "passWord" not in clean
    assert "userPwd" not in clean
    assert "rawPassword" not in clean["nested"]
    assert clean["nested"]["safe"] == "yes"
    assert "SENSITIVE_HASH" not in json.dumps(clean)

    # 非 JSON 纯文本降级兼容
    plain_xml = "<cas:serviceResponse><cas:authenticationSuccess><cas:user>wangrui</cas:user></cas:authenticationSuccess></cas:serviceResponse>"
    u2, p2 = isc_cas.parse_cas_validate_xml(plain_xml)
    assert u2 == "wangrui" and p2["iscAdCode"] == "wangrui"

    # 验票失败 XML
    fail_xml = '<cas:serviceResponse><cas:authenticationFailure code="INVALID_TICKET">ticket expired</cas:authenticationFailure></cas:serviceResponse>'
    with pytest.raises(isc_cas.CasValidationError) as ei:
        isc_cas.parse_cas_validate_xml(fail_xml)
    assert ei.value.code == "INVALID_TICKET"


# ---------------------------------------------------------------------------
# 3. 路线 B 五步 SM2/SM3 表单流端到端联调（对接高保真 mock-isc）
# ---------------------------------------------------------------------------


class _AsgiBridgeServer:
    """将任意 FastAPI TestClient 暴露为本地 127.0.0.1 临时 HTTP 端口，供纯标准库 urllib 端到端实测。"""

    def __init__(self, app):
        self.tc = TestClient(app)
        tc = self.tc

        class _Handler(http.server.BaseHTTPRequestHandler):
            def _forward(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length > 0 else b""
                hdrs = {
                    k: v
                    for k, v in self.headers.items()
                    if k.lower() not in ("host", "content-length")
                }
                resp = tc.request(
                    self.command,
                    self.path,
                    content=body,
                    headers=hdrs,
                    follow_redirects=False,
                )
                self.send_response(resp.status_code)
                for k, v in resp.headers.multi_items():
                    if k.lower() in ("transfer-encoding", "content-encoding", "content-length"):
                        continue
                    self.send_header(k, v)
                raw = resp.content
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = _forward
            do_POST = _forward

            def log_message(self, fmt, *args):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = self.httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


def test_cas_direct_five_step_flow_with_inline_cas_server():
    """纯 FastAPI 内联 CAS 3.0 仿真器（跨 Python 3.10/3.12 全覆盖）：验证 SM2/SM3 五步流与风控即停红线。"""
    priv, pub_hex = sm_crypto.sm2_generate_keypair()
    state = {"risk_code": "", "force_captcha": False, "tickets": {}}
    allowed_svc = "http://tbbb.cq.sgcc.com.cn:80/report_main"
    app = FastAPI()

    @app.get("/isc_sso/login", response_class=HTMLResponse)
    async def _get_login(service: str = ""):
        if service and not service.startswith(allowed_svc):
            return HTMLResponse("未认证授权的服务", status_code=500)
        cap = '<input id="picture_code">' if state["force_captcha"] else ""
        return HTMLResponse(
            f'<script>encryptKey: "{pub_hex}"</script>'
            f'<input name="appId" value="app1"><input name="execution" value="e1s1">'
            f'<input id="theRedirectUri" value="{service}">{cap}'
        )

    @app.post("/isc_sso/preLoginValidate/check")
    async def _pre1(request: Request, requestTime: str = "", nonce: str = "", sign: str = ""):
        if not request.headers.get("origin"):
            return JSONResponse({"error": "Invalid CORS"}, status_code=403)
        assert sm_crypto.verify_anti_replay(requestTime, nonce, sign)
        body = await request.json()
        assert sm_crypto.unwrap_isc_field(priv, body["loginAccount"]) == "dengjunlin"
        if state["risk_code"]:
            return JSONResponse({"code": state["risk_code"], "message": "risk"})
        return JSONResponse({"code": "100001"})

    @app.post("/isc_sso/preLogin/check")
    async def _pre2(request: Request, requestTime: str = "", nonce: str = "", sign: str = ""):
        if not request.headers.get("origin"):
            return JSONResponse({"error": "Invalid CORS"}, status_code=403)
        assert sm_crypto.verify_anti_replay(requestTime, nonce, sign)
        return JSONResponse({"code": "100002", "data": {"userTicket": "ut-1"}})

    @app.post("/isc_sso/login")
    async def _post_login(request: Request, service: str = ""):
        if not request.headers.get("origin"):
            return HTMLResponse("Invalid CORS", status_code=403)
        form = await request.form()
        assert sm_crypto.verify_anti_replay(
            str(form.get("requestTime") or ""),
            str(form.get("nonce") or ""),
            str(form.get("sign") or ""),
        )
        plain_pwd = sm_crypto.unwrap_isc_field(priv, str(form.get("password") or ""))
        if plain_pwd != "Cqep.1234":
            return HTMLResponse("口令错误", status_code=200)
        st = "ST-inline-ok"
        state["tickets"][st] = service
        return RedirectResponse(f"{service}?ticket={st}", status_code=302)

    @app.get("/isc_sso/p3/serviceValidate")
    async def _val(ticket: str = "", service: str = ""):
        if state["tickets"].pop(ticket, None) != service:
            return Response(
                '<cas:serviceResponse><cas:authenticationFailure code="INVALID_TICKET">bad</cas:authenticationFailure></cas:serviceResponse>',
                media_type="application/xml",
            )
        prof = urllib.parse.quote(
            json.dumps(
                {
                    "iscAdCode": "dengjunlin",
                    "name": "邓钧霖",
                    "baseOrgId": "o9",
                    "passWord": "SENSITIVE_INLINE_MUST_DROP",
                },
                ensure_ascii=False,
            ),
            safe="",
        )
        return Response(
            f"<cas:serviceResponse><cas:authenticationSuccess><cas:user>{prof}</cas:user></cas:authenticationSuccess></cas:serviceResponse>",
            media_type="application/xml",
        )

    with _AsgiBridgeServer(app) as srv:
        user, prof = isc_cas.authenticate_cas_direct(srv.base_url, allowed_svc, "dengjunlin", "Cqep.1234")
        assert user == "dengjunlin"
        assert prof["name"] == "邓钧霖"
        assert "passWord" not in prof

        with pytest.raises(isc_cas.CasDirectError) as e_wl:
            isc_cas.authenticate_cas_direct(srv.base_url, "http://unreg.local/cb", "dengjunlin", "Cqep.1234")
        assert e_wl.value.code == "UNREGISTERED_SERVICE" and e_wl.value.retryable is False

        for rcode in ("L-100514", "L-100515", "L-100516", "L-100517"):
            state["risk_code"] = rcode
            with pytest.raises(isc_cas.CasDirectError) as e_risk:
                isc_cas.authenticate_cas_direct(srv.base_url, allowed_svc, "dengjunlin", "Cqep.1234")
            assert e_risk.value.code == rcode and e_risk.value.retryable is False
        state["risk_code"] = ""

        state["force_captcha"] = True
        with pytest.raises(isc_cas.CasDirectError) as e_cap:
            isc_cas.authenticate_cas_direct(srv.base_url, allowed_svc, "dengjunlin", "Cqep.1234")
        assert e_cap.value.code == "CAPTCHA_REQUIRED"
        state["force_captcha"] = False

        secret_pwd = "WrongSecret!9988"
        with pytest.raises(isc_cas.CasDirectError) as e_bad:
            isc_cas.authenticate_cas_direct(srv.base_url, allowed_svc, "dengjunlin", secret_pwd)
        assert e_bad.value.code == "INVALID_CREDENTIALS"
        assert secret_pwd not in str(e_bad.value)


@pytest.mark.skipif(sys.version_info < (3, 12), reason="deploy/mock-isc/app.py uses Python 3.12+ PEP 701 syntax")
def test_cas_direct_five_step_flow_and_risk_guards(monkeypatch):
    monkeypatch.setenv("DSH_MOCK_ISC_SYNC_ON_START", "0")
    monkeypatch.setenv("ISC_MOCK_CAS_WHITELIST", "http://tbbb.cq.sgcc.com.cn:80/report_main")
    monkeypatch.delenv("ISC_MOCK_FORCE_CAPTCHA", raising=False)
    monkeypatch.delenv("ISC_MOCK_RISK_USERS", raising=False)
    mock_isc = _load_module("mock_isc_cas_test", "deploy/mock-isc/app.py")

    with _AsgiBridgeServer(mock_isc.app) as srv:
        verify_svc = "http://tbbb.cq.sgcc.com.cn:80/report_main"

        # 1) 正常 SM2/SM3 五步流验票成功，且 passWord 已被 100% 脱敏
        user, prof = isc_cas.authenticate_cas_direct(
            srv.base_url, verify_svc, "dengjunlin", "Cqep.1234"
        )
        assert user == "dengjunlin"
        assert prof["name"] == "邓钧霖"
        assert prof["baseOrgId"] == "o9"
        assert "passWord" not in prof
        assert "MOCK_SENSITIVE_DIGEST" not in json.dumps(prof)

        # 2) 未注册白名单 service 必须返回 HTTP 500 并立即中止
        with pytest.raises(isc_cas.CasDirectError) as e_wl:
            isc_cas.authenticate_cas_direct(
                srv.base_url, "http://unregistered.local/cb", "dengjunlin", "Cqep.1234"
            )
        assert e_wl.value.code == "UNREGISTERED_SERVICE"
        assert e_wl.value.retryable is False

        # 3) 命中 L-100514..L-100517 风控码必须立即中止不重试
        for rcode in ("L-100514", "L-100515", "L-100516", "L-100517"):
            monkeypatch.setenv("ISC_MOCK_RISK_USERS", json.dumps({"dengjunlin": rcode}))
            with pytest.raises(isc_cas.CasDirectError) as e_risk:
                isc_cas.authenticate_cas_direct(
                    srv.base_url, verify_svc, "dengjunlin", "Cqep.1234"
                )
            assert e_risk.value.code == rcode
            assert e_risk.value.retryable is False
        monkeypatch.delenv("ISC_MOCK_RISK_USERS", raising=False)

        # 4) 命中图形验证码 id="picture_code" 必须立即中止
        monkeypatch.setenv("ISC_MOCK_FORCE_CAPTCHA", "1")
        with pytest.raises(isc_cas.CasDirectError) as e_cap:
            isc_cas.authenticate_cas_direct(
                srv.base_url, verify_svc, "dengjunlin", "Cqep.1234"
            )
        assert e_cap.value.code == "CAPTCHA_REQUIRED"
        monkeypatch.delenv("ISC_MOCK_FORCE_CAPTCHA", raising=False)

        # 5) 错密立即中止且异常消息绝不回显明文口令
        secret_pwd = "WrongSecret!9988"
        with pytest.raises(isc_cas.CasDirectError) as e_bad:
            isc_cas.authenticate_cas_direct(srv.base_url, verify_svc, "dengjunlin", secret_pwd)
        assert e_bad.value.code == "INVALID_CREDENTIALS"
        assert secret_pwd not in str(e_bad.value)


# ---------------------------------------------------------------------------
# 4. Hub 认证器（路线 A IscCasAuthenticator + 路线 B IscCasDirectAuthenticator）
# ---------------------------------------------------------------------------


def _load_hub_isc_auth_with_stubs(monkeypatch, http_responder):
    fake_oauth = types.ModuleType("oauthenticator")
    fake_oauth_oauth2 = types.ModuleType("oauthenticator.oauth2")

    class _StubBase:
        pass

    fake_oauth_oauth2.STATE_COOKIE_NAME = "oauthenticator-state"
    fake_oauth_oauth2.OAuthCallbackHandler = _StubBase
    fake_oauth_oauth2.OAuthenticator = _StubBase
    fake_oauth_oauth2.OAuthLoginHandler = _StubBase
    fake_oauth_oauth2._deserialize_state = lambda s: {}
    fake_oauth_oauth2._serialize_state = lambda d: ""

    fake_tornado = types.ModuleType("tornado")
    fake_tornado_web = types.ModuleType("tornado.web")
    fake_tornado_hc = types.ModuleType("tornado.httpclient")

    class _FakeHTTPError(Exception):
        def __init__(self, status_code=500, log_message=""):
            super().__init__(log_message)
            self.status_code = status_code
            self.log_message = log_message

    class _FakeHTTPRequest:
        def __init__(self, url, **kwargs):
            self.url = url
            self.kwargs = kwargs

    class _FakeAsyncHTTPClient:
        async def fetch(self, req, **kwargs):
            return http_responder(req)

    fake_tornado_web.HTTPError = _FakeHTTPError
    fake_tornado_hc.AsyncHTTPClient = _FakeAsyncHTTPClient
    fake_tornado_hc.HTTPRequest = _FakeHTTPRequest
    fake_tornado.web = fake_tornado_web
    fake_tornado.httpclient = fake_tornado_hc

    monkeypatch.setitem(sys.modules, "oauthenticator", fake_oauth)
    monkeypatch.setitem(sys.modules, "oauthenticator.oauth2", fake_oauth_oauth2)
    monkeypatch.setitem(sys.modules, "tornado", fake_tornado)
    monkeypatch.setitem(sys.modules, "tornado.web", fake_tornado_web)
    monkeypatch.setitem(sys.modules, "tornado.httpclient", fake_tornado_hc)

    return _load_module("hub_isc_cas_unit", "deploy/hub/isc_auth.py"), _FakeHTTPError


def test_hub_cas_sso_and_cas_direct_authenticators(monkeypatch):
    jit_calls: list[dict] = []
    authz_state = {"enabled": True, "platform_allowed": True, "groups": ["platform-admin"]}

    prof_json = urllib.parse.quote(
        json.dumps(
            {
                "iscAdCode": "dengjunlin",
                "name": "邓钧霖",
                "iscUserId": "u-deng",
                "baseOrgId": "o9",
                "passWord": "MUST_NOT_PASS",
            },
            ensure_ascii=False,
        ),
        safe="",
    )
    ok_xml = (
        f'<cas:serviceResponse><cas:authenticationSuccess><cas:user>{prof_json}</cas:user>'
        "</cas:authenticationSuccess></cas:serviceResponse>"
    ).encode("utf-8")

    def _responder(req):
        if "/isc_sso/p3/serviceValidate" in req.url:
            if "ticket=ST-UNREG" in req.url:
                return types.SimpleNamespace(code=500, body="未认证授权的服务".encode("utf-8"))
            return types.SimpleNamespace(code=200, body=ok_xml)
        if "/api/idp/jit_upsert" in req.url:
            jit_calls.append(json.loads(req.kwargs["body"].decode("utf-8")))
            return types.SimpleNamespace(code=200, body=b'{"ok":true}')
        if "/api/idp/user_groups/" in req.url:
            return types.SimpleNamespace(code=200, body=json.dumps(authz_state).encode("utf-8"))
        return types.SimpleNamespace(code=404, body=b"not found")

    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-test-token")
    mod, FakeHTTPError = _load_hub_isc_auth_with_stubs(monkeypatch, _responder)

    cleared_cookies: list[str] = []
    audit_events: list[tuple[str, str]] = []
    mod.AUDIT_HOOK = lambda act, actor: audit_events.append((act, actor))

    fake_handler = types.SimpleNamespace(
        clear_cookie=lambda name, **kw: cleared_cookies.append(name),
        request=types.SimpleNamespace(remote_ip="10.1.2.3"),
    )

    # 1) 路线 A（cas_sso）：验票脱敏 -> JIT -> 准入放行 -> 仅清 dsh-platform-session
    cas_auth = mod.IscCasAuthenticator(
        cas_base_url="http://cas.cq.sgcc.com.cn",
        cas_public_base_url="http://cas.cq.sgcc.com.cn",
        cas_callback_url="http://dsh.cq.sgcc.com.cn/hub/cas_callback",
        jit_provision=True,
    )
    res = asyncio.run(cas_auth.authenticate(fake_handler, {"ticket": "ST-OK-1"}))
    assert res["name"] == "dengjunlin"
    assert res["groups"] == ["platform-admin"]
    assert "passWord" not in res["auth_state"]["cas_profile"]
    assert len(jit_calls) == 1 and "passWord" not in jit_calls[0]
    assert cleared_cookies == ["dsh-platform-session"]
    assert audit_events == [("login", "dengjunlin")]

    # 未注册白名单 500 提示明确
    with pytest.raises(FakeHTTPError) as e500:
        asyncio.run(cas_auth.authenticate(fake_handler, {"ticket": "ST-UNREG"}))
    assert e500.value.status_code == 500

    # 未获准入账号双层 403 零唤醒
    authz_state["platform_allowed"] = False
    with pytest.raises(FakeHTTPError) as e403:
        asyncio.run(cas_auth.authenticate(fake_handler, {"ticket": "ST-OK-2"}))
    assert e403.value.status_code == 403

    # 2) 路线 B（cas_direct）：失败达到阈值触发 429 防锁号保护（不再打 ISC）
    authz_state["platform_allowed"] = True
    direct_calls = {"n": 0}

    direct_auth = mod.IscCasDirectAuthenticator(
        cas_base_url="http://cas.cq.sgcc.com.cn",
        verify_service="http://tbbb.cq.sgcc.com.cn:80/report_main",
        rate_limit_max_failures=2,
        rate_limit_window_seconds=300,
    )

    async def _fail_direct(u, p):
        direct_calls["n"] += 1
        raise mod.CasDirectError("口令错误", code="INVALID_CREDENTIALS", retryable=False)

    direct_auth._run_cas_direct = _fail_direct
    for _ in range(2):
        with pytest.raises(FakeHTTPError) as e401:
            asyncio.run(direct_auth.authenticate(fake_handler, {"username": "alice", "password": "bad"}))
        assert e401.value.status_code == 401
    assert direct_calls["n"] == 2
    # 第 3 次被防锁号限流拦截，不再调用 _run_cas_direct
    with pytest.raises(FakeHTTPError) as e429:
        asyncio.run(direct_auth.authenticate(fake_handler, {"username": "alice", "password": "bad"}))
    assert e429.value.status_code == 429
    assert direct_calls["n"] == 2


# ---------------------------------------------------------------------------
# 5. 平台侧 POST /api/idp/jit_upsert 幂等防冲刷 + 花名册一键导入到 GET /api/idp/directory
# ---------------------------------------------------------------------------


def test_platform_jit_upsert_and_roster_importer(tmp_path, monkeypatch):
    db_file = tmp_path / "platform_jit_roster.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("DSH_PLATFORM_SECRET", "unit-test-secret-key-32-chars-ok!!")
    monkeypatch.setenv("DSH_PLATFORM_API_TOKEN", "svc-jit-token")
    monkeypatch.setenv("DSH_IDP", "isc")
    monkeypatch.setenv("DSH_DEFAULT_ACCESS_MODE", "scoped")
    monkeypatch.setenv("DSH_DEFAULT_ACCESS_ORGS", "o1")
    monkeypatch.setenv("DSH_PLATFORM_ADMINS", "dengjunlin")

    plat_dir = str(REPO_ROOT / "deploy" / "platform")
    if plat_dir not in sys.path:
        sys.path.insert(0, plat_dir)

    from sqlalchemy import create_engine, text
    from app.foundation import IscSyncStore
    from app.foundation_http import register_foundation

    engine = create_engine(f"sqlite:///{db_file}", future=True)
    # 建齐 isc_* + platform_config + seen_users + action_log + platform_user_roles 等表
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS isc_bizorgs ("
            " bizorg_id TEXT PRIMARY KEY, bizorg_name TEXT, parent_bizorg_id TEXT,"
            " bizorg_type TEXT, bizorg_code TEXT, short_name TEXT, bizorg_catlog TEXT,"
            " sort_no TEXT, base_org_code TEXT, bizorg_desc TEXT,"
            " is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT DEFAULT '{}')"
        ))
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS isc_users ("
            " user_id TEXT PRIMARY KEY, login_name TEXT, real_name TEXT, user_status TEXT,"
            " bizorg_id TEXT, position_name TEXT, position_code TEXT, duty TEXT,"
            " employ_no TEXT, base_org_id TEXT, email TEXT, mobile TEXT, job TEXT,"
            " is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT DEFAULT '{}')"
        ))
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS isc_user_orgs ("
            " user_id TEXT, bizorg_id TEXT, is_primary INTEGER DEFAULT 0, update_date TEXT DEFAULT '',"
            " PRIMARY KEY (user_id, bizorg_id))"
        ))
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS seen_users ("
            " username TEXT PRIMARY KEY, source TEXT DEFAULT '', last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"
        ))
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS action_log ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, actor TEXT, action TEXT,"
            " target TEXT, detail TEXT, session_id TEXT DEFAULT '', preset_id TEXT DEFAULT '',"
            " turn INTEGER, step INTEGER, call_id TEXT DEFAULT '', tool_name TEXT DEFAULT '',"
            " duration_ms INTEGER, is_error INTEGER DEFAULT 0)"
        ))
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS platform_user_roles ("
            " username TEXT, role TEXT, granted_by TEXT DEFAULT '', granted_at TEXT DEFAULT '',"
            " PRIMARY KEY (username, role))"
        ))
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS platform_services ("
            " name TEXT PRIMARY KEY, title TEXT DEFAULT '', url TEXT, healthz TEXT DEFAULT '/healthz',"
            " token TEXT DEFAULT '', created_by TEXT DEFAULT '', created_at TEXT DEFAULT '')"
        ))
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS platform_disabled_users ("
            " username TEXT PRIMARY KEY, reason TEXT DEFAULT '', disabled_by TEXT DEFAULT '', disabled_at TEXT DEFAULT '')"
        ))
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS platform_config ("
            " key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_by TEXT DEFAULT '', updated_at TEXT DEFAULT '')"
        ))

    app = FastAPI()
    register_foundation(
        app,
        "/services/platform",
        engine,
        identify=lambda req: ("", "anonymous"),
        roles_of=lambda u: ["platform-admin"] if u == "dengjunlin" else [],
        service_token="svc-jit-token",
    )
    tc = TestClient(app)
    svc_hdr = {"Authorization": "token svc-jit-token"}

    # 1) 无服务令牌调用 /api/idp/jit_upsert 必须 403
    assert tc.post("/services/platform/api/idp/jit_upsert", json={"iscAdCode": "x"}).status_code == 403

    # 2) 通过工具生成模板并执行简易花名册（部门路径自动拆四级树 + 兼职多部门）导入
    roster_mod = _load_module("import_org_roster_unit", "tools/import_org_roster.py")
    tpl_xlsx = tmp_path / "roster.xlsx"
    roster_mod.generate_excel_template(tpl_xlsx)
    payload = roster_mod.load_roster_files(file_path=tpl_xlsx, update_date="2026-12-01T12:00:00Z")
    assert len(payload["orgs"]) == 5  # 省公司 -> 信通 -> 平台中心/综合部 + 信运班
    assert len(payload["users"]) == 2

    r_orgs = tc.post(
        "/services/platform/api/idp/sync",
        headers=svc_hdr,
        json={"op": "syncBizOrganization", "records": payload["orgs"]},
    )
    assert r_orgs.status_code == 200
    r_users = tc.post(
        "/services/platform/api/idp/sync",
        headers=svc_hdr,
        json={"op": "syncUser", "records": payload["users"]},
    )
    assert r_users.status_code == 200

    # 校验督办模块依赖的 GET /api/idp/directory 完整输出四级树 + 兼职人员
    r_dir = tc.get("/services/platform/api/idp/directory", headers=svc_hdr)
    assert r_dir.status_code == 200
    snap = r_dir.json()
    deng = next(u for u in snap["users"] if u["username"] == "dengjunlin")
    assert deng["real_name"] == "邓钧霖"
    assert len(deng["bizorg_ids"]) == 2
    cheng = next(u for u in snap["users"] if u["username"] == "chengxiao")
    assert "信息运维班" in cheng["dept_path"]

    # 3) 对已有同步人员执行 JIT：绝不覆写 position_name / update_date / 兼职 orgs
    r_jit_exist = tc.post(
        "/services/platform/api/idp/jit_upsert",
        headers=svc_hdr,
        json={
            "iscAdCode": "dengjunlin",
            "name": "新名字不应覆盖已有姓名",
            "baseOrgId": "some-other-org",
            "passWord": "LEAK_IN_JIT_MUST_DROP",
        },
    )
    assert r_jit_exist.status_code == 200 and r_jit_exist.json()["created"] is False
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT real_name, position_name, update_date, raw FROM isc_users WHERE login_name='dengjunlin'")
        ).first()
        assert row.real_name == "邓钧霖"
        assert row.position_name == "智能体平台系统管理员"
        assert row.update_date == "2026-12-01T12:00:00Z"
        org_cnt = conn.execute(
            text("SELECT COUNT(*) FROM isc_user_orgs WHERE user_id='u-dengjunlin'")
        ).scalar()
        assert org_cnt == 2

    # 4) 首次登录的新人执行 JIT：update_date 必为空串且 raw 绝不含 passWord
    target_org_id = payload["orgs"][-1]["BIZORG_ID"]
    r_jit_new = tc.post(
        "/services/platform/api/idp/jit_upsert",
        headers=svc_hdr,
        json={
            "iscAdCode": "newcomer01",
            "name": "李新",
            "iscUserId": "u-newcomer01",
            "baseOrgId": target_org_id,
            "passWord": "SHOULD_NEVER_BE_STORED",
        },
    )
    assert r_jit_new.status_code == 200 and r_jit_new.json()["created"] is True
    with engine.connect() as conn:
        nrow = conn.execute(
            text("SELECT real_name, update_date, bizorg_id, raw FROM isc_users WHERE login_name='newcomer01'")
        ).first()
        assert nrow.real_name == "李新"
        assert nrow.update_date == ""
        assert nrow.bizorg_id == target_org_id
        assert "SHOULD_NEVER_BE_STORED" not in (nrow.raw or "")
        assert "passWord" not in (nrow.raw or "")
        seen = conn.execute(
            text("SELECT username FROM seen_users WHERE username='newcomer01'")
        ).first()
        assert seen is not None

    # 后续权威 syncUser 携带真实 UPDATE_DATE 必须无缝覆盖 JIT 行
    store = IscSyncStore(engine)
    store.apply("syncUser", [{
        "USER_ID": "u-newcomer01",
        "LOGIN_NAME": "newcomer01",
        "REAL_NAME": "李新（正式）",
        "USER_STATUS": "1",
        "BIZORG_ID": target_org_id,
        "POSITION_NAME": "运维专责",
        "UPDATE_DATE": "2026-12-02T01:00:00Z",
    }])
    with engine.connect() as conn:
        after = conn.execute(
            text("SELECT real_name, position_name, update_date FROM isc_users WHERE login_name='newcomer01'")
        ).first()
        assert after.real_name == "李新（正式）"
        assert after.position_name == "运维专责"
        assert after.update_date == "2026-12-02T01:00:00Z"


def test_cookie_secret_windows_newline_binary_persistence(tmp_path, monkeypatch):
    """验证 deploy/instance/run-standaloneproxy.py 持久化含 \\n(0x0a) 的 32 字节密钥在 Windows 下不损坏。"""
    proxy_mod = _load_module("run_standaloneproxy_bin_test", "deploy/instance/run-standaloneproxy.py")
    forced_secret = b"\n" * 8 + b"\r\n" * 4 + bytes(range(16))
    assert len(forced_secret) == 32
    monkeypatch.setattr(os, "urandom", lambda n: forced_secret[:n])
    monkeypatch.setenv("DSH_HOME", str(tmp_path / "dsh_home"))
    sec1 = proxy_mod._load_or_create_cookie_secret()
    sec2 = proxy_mod._load_or_create_cookie_secret()
    assert sec1 == forced_secret
    assert sec2 == forced_secret


def test_default_isc_mode_is_cas_direct():
    """验证默认 ISC 协议模式为模式 2（cas_direct 免白名单直连）且带默认 verify_service。"""
    jh_src = (REPO_ROOT / "deploy/hub/jupyterhub_config.py").read_text(encoding="utf-8")
    compose_src = (REPO_ROOT / "deploy/stacks/04-core/compose.yml").read_text(encoding="utf-8")
    assert 'os.environ.get("DSH_ISC_MODE", "cas_direct")' in jh_src
    assert "DSH_ISC_MODE: ${DSH_ISC_MODE:-cas_direct}" in compose_src
    assert "http://tbbb.cq.sgcc.com.cn:80/report_main" in jh_src
    assert "http://tbbb.cq.sgcc.com.cn:80/report_main" in compose_src
