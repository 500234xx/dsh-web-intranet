"""重庆内网真实 ISC-SSO（Apereo CAS 3.0 路线 A + SM2/SM3 路线 B）、JIT 建档与组织花名册导入单测。"""

from __future__ import annotations

import asyncio
import hashlib
import http.server
import importlib.util
import json
import os
import re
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
# 2b. aostaritEncrypt 字段加密分支选择器（RSA 结构 / SM2 往返 / 明文直通）
# ---------------------------------------------------------------------------


def test_aostarit_encrypt_branch_selection():
    # ---- 无 encryptKey：force 与否都返回原文（无公钥时不加密） ----
    assert isc_cas._aostarit_encrypt("secret", {}, force=True) == "secret"

    # ---- 国密 SM2 分支（isIE8=false, smPass=true）：可用内建 SM2 私钥回读明文 ----
    priv, pub = sm_crypto.sm2_generate_keypair()
    sm2_fields = {"encryptKey": pub, "smPass": True, "isIE8": False}
    enc_pwd = isc_cas._aostarit_encrypt("P@ss#2026!中文", sm2_fields, force=True)
    assert sm_crypto.unwrap_isc_field(priv, enc_pwd) == "P@ss#2026!中文"

    # username 走 encodeURIComponent 语义再加密（空格->%20，保留 !~*'()）
    enc_user = isc_cas._aostarit_encrypt(
        isc_cas._enc_uri_component("deng jun(x)"), sm2_fields, force=True
    )
    assert sm_crypto.unwrap_isc_field(priv, enc_user) == "deng%20jun(x)"

    # smPass=false 且非 force：不加密直通（对齐前端 string.encrypt 语义）
    noforce = {**sm2_fields, "smPass": False}
    assert isc_cas._aostarit_encrypt("plainUser", noforce, force=False) == "plainUser"

    # ---- RSA 分支（isIE8=true, encryptKey=modulus#exponent）：结构校验（结构，真实由 RsaUtils.js 实测背书）----
    modulus_hex = format(int(hashlib.sha256(b"isc-rsa-modulus").hexdigest() * 4, 16) | 1, "x")
    rsa_fields = {
        "encryptKey": f"{modulus_hex}#10001",
        "rsaModulus": modulus_hex,
        "rsaExponent": "10001",
        "smPass": False,
        "isIE8": True,
    }
    c1 = isc_cas._aostarit_encrypt("Cqep.1234", rsa_fields, force=True)
    c2 = isc_cas._aostarit_encrypt("Cqep.1234", rsa_fields, force=True)
    assert c1 != "Cqep.1234"
    assert c1 != c2  # envelope 内置 random8 -> 非确定密文
    assert re.fullmatch(r"[0-9a-f]+( [0-9a-f]+)*", c1)
    assert all(len(b) % 4 == 0 for b in c1.split(" "))

    # RSA 分支同样吃 smPass=true + isIE8=true（优先 IE8 走 RSA）
    both = {**rsa_fields, "smPass": True}
    assert isc_cas._aostarit_encrypt("x", both, force=False) != "x"


# ---------------------------------------------------------------------------
# 3. 路线 B 账号密码表单直连端到端联调（对接高保真 mock-isc）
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


def test_cas_direct_form_flow_with_inline_cas_server():
    """纯 FastAPI 内联 CAS 3.0 仿真器（SM2 分支回读明文，跨 Python 3.10/3.12）：验证表单直连单 POST 流与风控即停红线。"""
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
            '<script>var options = { encryptKey: "%s", smPass: true, isIE8: false };</script>'
            '<input name="appId" value="app1">'
            '<input name="authMode" id="apAuthMode" value="ACCOUNT_PASSWORD">'
            '<input name="captchaPattern" value="embed">'
            '<input name="execution" value="e1s1">'
            '<input id="theRedirectUri" value="%s">%s' % (pub_hex, service, cap)
        )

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
        uname = urllib.parse.unquote(sm_crypto.unwrap_isc_field(priv, str(form.get("username") or "")))
        plain_pwd = sm_crypto.unwrap_isc_field(priv, str(form.get("password") or ""))
        if state["risk_code"]:
            return HTMLResponse("风控拦截 %s" % state["risk_code"], status_code=200)
        if uname != "dengjunlin" or plain_pwd != "Cqep.1234":
            return HTMLResponse("账号或口令错误", status_code=200)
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
def test_cas_direct_form_flow_and_risk_guards(monkeypatch):
    monkeypatch.setenv("DSH_MOCK_ISC_SYNC_ON_START", "0")
    monkeypatch.setenv("ISC_MOCK_CAS_WHITELIST", "http://tbbb.cq.sgcc.com.cn:80/report_main")
    monkeypatch.delenv("ISC_MOCK_FORCE_CAPTCHA", raising=False)
    monkeypatch.delenv("ISC_MOCK_RISK_USERS", raising=False)
    mock_isc = _load_module("mock_isc_cas_test", "deploy/mock-isc/app.py")

    with _AsgiBridgeServer(mock_isc.app) as srv:
        verify_svc = "http://tbbb.cq.sgcc.com.cn:80/report_main"

        # 1) 正常 SM2/SM3 五步流验票成功，且 passWord 已被 100% 脱敏
        user, prof = isc_cas.authenticate_cas_direct(
            srv.base_url, verify_svc, "dengjl4430", "Cqep.1234"
        )
        assert user == "dengjl4430"
        assert prof["name"] == "邓钧霖"
        assert prof["baseOrgId"] == "o10"
        assert "passWord" not in prof
        assert "MOCK_SENSITIVE_DIGEST" not in json.dumps(prof)

        # 2) 未注册白名单 service 必须返回 HTTP 500 并立即中止
        with pytest.raises(isc_cas.CasDirectError) as e_wl:
            isc_cas.authenticate_cas_direct(
                srv.base_url, "http://unregistered.local/cb", "dengjl4430", "Cqep.1234"
            )
        assert e_wl.value.code == "UNREGISTERED_SERVICE"
        assert e_wl.value.retryable is False

        # 3) 命中 L-100514..L-100517 风控码必须立即中止不重试
        for rcode in ("L-100514", "L-100515", "L-100516", "L-100517"):
            monkeypatch.setenv("ISC_MOCK_RISK_USERS", json.dumps({"dengjl4430": rcode}))
            with pytest.raises(isc_cas.CasDirectError) as e_risk:
                isc_cas.authenticate_cas_direct(
                    srv.base_url, verify_svc, "dengjl4430", "Cqep.1234"
                )
            assert e_risk.value.code == rcode
            assert e_risk.value.retryable is False
        monkeypatch.delenv("ISC_MOCK_RISK_USERS", raising=False)

        # 4) 命中图形验证码 id="picture_code" 必须立即中止
        monkeypatch.setenv("ISC_MOCK_FORCE_CAPTCHA", "1")
        with pytest.raises(isc_cas.CasDirectError) as e_cap:
            isc_cas.authenticate_cas_direct(
                srv.base_url, verify_svc, "dengjl4430", "Cqep.1234"
            )
        assert e_cap.value.code == "CAPTCHA_REQUIRED"
        monkeypatch.delenv("ISC_MOCK_FORCE_CAPTCHA", raising=False)

        # 5) 错密立即中止且异常消息绝不回显明文口令
        secret_pwd = "WrongSecret!9988"
        with pytest.raises(isc_cas.CasDirectError) as e_bad:
            isc_cas.authenticate_cas_direct(srv.base_url, verify_svc, "dengjl4430", secret_pwd)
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

    # 校验 GET /api/idp/directory 完整输出四级树 + 兼职人员（模板示例已脱敏为 zhangsan / lisi）
    r_dir = tc.get("/services/platform/api/idp/directory", headers=svc_hdr)
    assert r_dir.status_code == 200
    snap = r_dir.json()
    zs = next(u for u in snap["users"] if u["username"] == "zhangsan")
    assert zs["real_name"] == "张三"
    assert len(zs["bizorg_ids"]) == 2
    ls = next(u for u in snap["users"] if u["username"] == "lisi")
    assert "信息运维班" in ls["dept_path"]

    # 3) 对已有同步人员执行 JIT：绝不覆写 position_name / update_date / 兼职 orgs
    r_jit_exist = tc.post(
        "/services/platform/api/idp/jit_upsert",
        headers=svc_hdr,
        json={
            "iscAdCode": "zhangsan",
            "name": "新名字不应覆盖已有姓名",
            "baseOrgId": "some-other-org",
            "passWord": "LEAK_IN_JIT_MUST_DROP",
        },
    )
    assert r_jit_exist.status_code == 200 and r_jit_exist.json()["created"] is False
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT real_name, position_name, update_date, raw FROM isc_users WHERE login_name='zhangsan'")
        ).first()
        assert row.real_name == "张三"
        assert row.position_name == "智能体平台系统管理员"
        assert row.update_date == "2026-12-01T12:00:00Z"
        org_cnt = conn.execute(
            text("SELECT COUNT(*) FROM isc_user_orgs WHERE user_id='u-zhangsan'")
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
    """验证默认 ISC 协议模式为模式 2（cas_direct 免白名单直连）且零硬编码特定现场内网域名。"""
    jh_src = (REPO_ROOT / "deploy/hub/jupyterhub_config.py").read_text(encoding="utf-8")
    compose_src = (REPO_ROOT / "deploy/stacks/04-core/compose.yml").read_text(encoding="utf-8")
    assert 'os.environ.get("DSH_ISC_MODE", "cas_direct")' in jh_src
    assert "DSH_ISC_MODE: ${DSH_ISC_MODE:-cas_direct}" in compose_src
    assert "tbbb.cq.sgcc.com.cn" not in jh_src
    assert "DSH_ISC_VERIFY_SERVICE" in jh_src
    assert "DSH_ISC_VERIFY_SERVICE" in compose_src


def test_cas_login_template_has_jupyterhub_xsrf_and_error_page_no_misleading_403():
    """验证 cas_login.html 使用 JupyterHub 5.4.3 标准 {{ xsrf }} 隐藏域，且非准入 403 不误报未开通权限。"""
    cas_html = (REPO_ROOT / "deploy/hub/templates/cas_login.html").read_text(encoding="utf-8")
    assert '<input type="hidden" name="_xsrf" value="{{ xsrf }}">' in cas_html
    assert "xsrf_input" not in cas_html

    native_html = (REPO_ROOT / "deploy/hub/templates/native-login.html").read_text(encoding="utf-8")
    assert '<input type="hidden" name="_xsrf" value="{{ xsrf }}">' in native_html
    assert "/services/platform/ops-assets/qingheng.css" in native_html
    assert "btn-jupyter" not in native_html and "JupyterHub seems to be served" not in native_html

    err_html = (REPO_ROOT / "deploy/hub/templates/error.html").read_text(encoding="utf-8")
    assert "请求校验未通过（403）" in err_html
    assert "刷新重新登录" in err_html


def test_instance_seccomp_auto_compat_for_legacy_docker():
    """验证 DSH_INSTANCE_SECCOMP 策略：Docker < 20.10.18 自动放行 Landlock，>= 20.10.18 保持默认 seccomp。"""
    jhub_src = (REPO_ROOT / "deploy/hub/jupyterhub_config.py").read_text(encoding="utf-8")
    start_idx = jhub_src.index("_LANDLOCK_DEFAULT_SECCOMP_MIN_DOCKER =")
    end_idx = jhub_src.index("class IntranetSpawner(")
    ns: dict = {}
    exec(compile(jhub_src[start_idx:end_idx], "resolve_instance_seccomp_opt", "exec"), ns)
    resolve = ns["resolve_instance_seccomp_opt"]

    # auto 模式按 Moby v20.10.18 边界精确切换
    assert resolve("auto", "20.10.13") == "seccomp=unconfined"
    assert resolve("auto", "20.10.17-ce") == "seccomp=unconfined"
    assert resolve("auto", "19.03.15") == "seccomp=unconfined"
    assert resolve("auto", "20.10.18") is None
    assert resolve("auto", "24.0.7") is None
    assert resolve("auto", "27.5.1") is None
    assert resolve("auto", "") is None

    # 显式策略覆盖
    assert resolve("default", "20.10.13") is None
    assert resolve("unconfined", "27.5.1") == "seccomp=unconfined"

    # 编排与模板接线
    compose_src = (REPO_ROOT / "deploy/stacks/04-core/compose.yml").read_text(encoding="utf-8")
    env_src = (REPO_ROOT / "deploy/.env.example").read_text(encoding="utf-8")
    assert "DSH_INSTANCE_SECCOMP: ${DSH_INSTANCE_SECCOMP:-auto}" in compose_src
    assert "DSH_INSTANCE_SECCOMP=auto" in env_src


def test_raise_direct_block_distinguishes_zero_captcha_popup():
    """验证提交失败页若残留隐藏 `<input id="captcha_popup" value="0">` 不误判为验证码，仅非零值才报 CAPTCHA_REQUIRED。"""
    with pytest.raises(isc_cas.CasDirectError) as e_zero:
        isc_cas._raise_direct_block('<form><input id="captcha_popup" value="0">口令错误</form>')
    assert e_zero.value.code == "INVALID_CREDENTIALS"

    with pytest.raises(isc_cas.CasDirectError) as e_active:
        isc_cas._raise_direct_block('<form><input id="captcha_popup" value="1"></form>')
    assert e_active.value.code == "CAPTCHA_REQUIRED"


def test_portal_org_sync_and_ops_manual_coexistence(tmp_path, monkeypatch):
    """验证重庆门户通讯录信通组织树拉取（pId 陷阱锚定 BFS、400 抖动重试、项目厂商过滤、禁调 extendInfo）
    以及 /ops 同步接口与手动维护其他单位组织/人员的无冲突共存。"""
    plat_dir = str(REPO_ROOT / "deploy" / "platform")
    if plat_dir not in sys.path:
        sys.path.insert(0, plat_dir)

    from sqlalchemy import create_engine, text
    from app.foundation_http import register_foundation
    from app.portal_org_sync import fetch_portal_org_tree_and_users

    # 1) 构造仿真重庆门户通讯录（复现 ADR 0007 附注全部特征：// 路径、pId 假前缀、400 抖动、越界 400、项目厂商过滤）
    portal_app = FastAPI()
    portal_state = {"xt_dept_attempts": 0, "extend_called": False}

    @portal_app.post("/up//apps/rest/address/getTreeNode")
    async def _tree(request: Request):
        if request.headers.get("x-requested-with") != "XMLHttpRequest":
            return JSONResponse({"error": "missing xhr"}, status_code=400)
        if "JSESSIONID=valid-portal-sid" not in (request.headers.get("cookie") or ""):
            return RedirectResponse("/isc_sso/login", status_code=302)
        form = await request.form()
        pid = str(form.get("id") or "").strip()
        if not pid:
            return [{"id": "506SCQDL", "pId": "0", "name": "国网重庆市电力公司", "isParent": True}]
        if pid == "506SCQDL":
            return [
                {"id": "ORG-XT", "pId": "506DXTGS", "name": "信息通信分公司", "isParent": True},
                {"id": "ORG-VENDOR", "pId": "506DXTGS", "name": "项目厂商", "isParent": True},
                {"id": "ORG-OUTSIDE", "pId": "506OTHER", "name": "其他越权单位", "isParent": True},
            ]
        if pid == "ORG-XT":
            # 模拟前 2 次间歇性 400 抖动，第 3 次成功（验证指数退避重试）
            portal_state["xt_dept_attempts"] += 1
            if portal_state["xt_dept_attempts"] <= 2:
                return JSONResponse({"msg": "无效的请求！"}, status_code=400)
            return [
                {"id": "ORG-XT-ARCH", "pId": "506DXTGS", "name": "数字平台架构中心", "isParent": True},
                {"id": "ORG-XT-ZHB", "pId": "506DXTGS", "name": "综合管理部", "isParent": False},
            ]
        if pid == "ORG-XT-ARCH":
            return [{"id": "ORG-XT-TEAM1", "pId": "506DXTGS", "name": "信息运维班", "isParent": False}]
        if pid == "ORG-VENDOR":
            return [{"id": "ORG-V1", "pId": "506V", "name": "外包项目组", "isParent": False}]
        if pid == "ORG-OUTSIDE":
            # 持续 400 表示真权限裁剪边界
            return JSONResponse({"msg": "无效的请求！"}, status_code=400)
        return []

    @portal_app.get("/up//apps/rest/address/queryUserByOrgid")
    async def _users(request: Request, orgId: str = "", pageNo: int = 1, pageSize: int = 100):
        if request.headers.get("x-requested-with") != "XMLHttpRequest":
            return JSONResponse({"error": "missing xhr"}, status_code=400)
        if orgId == "ORG-XT-ARCH" and pageNo == 1:
            return {
                "data": {
                    "total": 2,
                    "list": [
                        {
                            "userId": "u-deng",
                            "iscAdCode": "dengjunlin",
                            "realName": "邓钧霖",
                            "postName": "系统管理员",
                            "employNo": "CQ10004",
                        },
                        {
                            "userId": "u-cheng",
                            "loginName": "chengxiao",
                            "name": "程晓",
                            "postName": "专责",
                        },
                    ],
                }
            }
        if orgId == "ORG-XT-ZHB" and pageNo == 1:
            # 模拟兼职人员（同时挂数字平台架构中心与综合管理部）
            return {
                "data": {
                    "total": 1,
                    "list": [
                        {
                            "userId": "u-deng",
                            "iscAdCode": "dengjunlin",
                            "realName": "邓钧霖",
                            "duty": "兼职专责",
                        }
                    ],
                }
            }
        return {"data": {"total": 0, "list": []}}

    @portal_app.get("/up//apps/rest/address/extendInfo")
    async def _extend():
        portal_state["extend_called"] = True
        return {"mobile": "13800000000"}

    with _AsgiBridgeServer(portal_app) as portal_srv:
        # 默认排除项目厂商
        res = fetch_portal_org_tree_and_users(
            portal_base=portal_srv.base_url,
            portal_cookie="JSESSIONID=valid-portal-sid",
            include_vendors=False,
            retry_delays=(0.0, 0.0, 0.0),
        )
        assert portal_state["extend_called"] is False
        assert res["stats"]["retried_400_count"] >= 2
        assert res["stats"]["skipped_branches_count"] == 1  # ORG-OUTSIDE
        orgs_by_id = {o["BIZORG_ID"]: o for o in res["orgs"]}
        assert "ORG-VENDOR" not in orgs_by_id
        # 严格校验陷阱①：PARENT_BIZORG_ID 锚定 BFS 展开父节点 id，而非返回的假 pId "506DXTGS"
        assert orgs_by_id["ORG-XT"]["PARENT_BIZORG_ID"] == "506SCQDL"
        assert orgs_by_id["ORG-XT-ARCH"]["PARENT_BIZORG_ID"] == "ORG-XT"
        assert orgs_by_id["ORG-XT-TEAM1"]["PARENT_BIZORG_ID"] == "ORG-XT-ARCH"
        # 校验兼职多部门聚合与零手机号采集
        users_by_ln = {u["LOGIN_NAME"]: u for u in res["users"]}
        assert set(users_by_ln["dengjunlin"]["BIZORG_ID"]) == {"ORG-XT-ARCH", "ORG-XT-ZHB"}
        assert users_by_ln["dengjunlin"]["MOBILE"] == ""

        # 2) 验证 /ops 管理员接口：手动维护其他单位 + 门户同步信通互不覆盖 + 非管理员 403
        db_file = tmp_path / "ops_portal_sync.db"
        engine = create_engine(f"sqlite:///{db_file}", future=True)
        with engine.begin() as conn:
            for ddl in (
                "CREATE TABLE isc_bizorgs (bizorg_id TEXT PRIMARY KEY, bizorg_name TEXT, parent_bizorg_id TEXT, bizorg_type TEXT, bizorg_code TEXT, short_name TEXT, bizorg_catlog TEXT, sort_no TEXT, base_org_code TEXT, bizorg_desc TEXT, is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT DEFAULT '{}')",
                "CREATE TABLE isc_users (user_id TEXT PRIMARY KEY, login_name TEXT, real_name TEXT, user_status TEXT, bizorg_id TEXT, position_name TEXT, position_code TEXT, duty TEXT, employ_no TEXT, base_org_id TEXT, email TEXT, mobile TEXT, job TEXT, is_deleted INTEGER DEFAULT 0, update_date TEXT DEFAULT '', raw TEXT DEFAULT '{}')",
                "CREATE TABLE isc_user_orgs (user_id TEXT, bizorg_id TEXT, is_primary INTEGER DEFAULT 0, update_date TEXT DEFAULT '', PRIMARY KEY (user_id, bizorg_id))",
                "CREATE TABLE seen_users (username TEXT PRIMARY KEY, source TEXT DEFAULT '', last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP)",
                "CREATE TABLE action_log (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, actor TEXT, action TEXT, target TEXT, detail TEXT, session_id TEXT DEFAULT '', preset_id TEXT DEFAULT '', turn INTEGER, step INTEGER, call_id TEXT DEFAULT '', tool_name TEXT DEFAULT '', duration_ms INTEGER, is_error INTEGER DEFAULT 0)",
                "CREATE TABLE platform_user_roles (username TEXT, role TEXT, granted_by TEXT DEFAULT '', granted_at TEXT DEFAULT '', PRIMARY KEY (username, role))",
                "CREATE TABLE platform_services (name TEXT PRIMARY KEY, title TEXT DEFAULT '', url TEXT, healthz TEXT DEFAULT '/healthz', token TEXT DEFAULT '', created_by TEXT DEFAULT '', created_at TEXT DEFAULT '')",
                "CREATE TABLE platform_disabled_users (username TEXT PRIMARY KEY, reason TEXT DEFAULT '', disabled_by TEXT DEFAULT '', disabled_at TEXT DEFAULT '')",
                "CREATE TABLE platform_config (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_by TEXT DEFAULT '', updated_at TEXT DEFAULT '')",
            ):
                conn.execute(text(ddl))

        cur_actor = {"name": "normaluser", "roles": []}
        plat_app = FastAPI()
        register_foundation(
            plat_app,
            "/services/platform",
            engine,
            identify=lambda req: (cur_actor["name"], "browser"),
            roles_of=lambda u: cur_actor["roles"] if u == cur_actor["name"] else [],
            service_token="svc-portal-tok",
        )
        tc = TestClient(plat_app)

        # 非管理员一律 403
        assert tc.post("/services/platform/api/admin/idp/sync-portal", json={}).status_code == 403
        assert tc.post("/services/platform/api/admin/idp/manual-org", json={"bizorg_name": "X"}).status_code == 403
        assert tc.post("/services/platform/api/admin/idp/manual-user", json={"login_name": "a", "real_name": "A"}).status_code == 403

        # 切换为平台管理员：先手动维护一个非信通兄弟单位与人员
        cur_actor["name"] = "dengjunlin"
        cur_actor["roles"] = ["platform-admin"]
        r_morg = tc.post(
            "/services/platform/api/admin/idp/manual-org",
            json={"bizorg_id": "manual-xinghe", "bizorg_name": "星河供电公司", "bizorg_catlog": "1"},
        )
        assert r_morg.status_code == 200 and r_morg.json()["bizorg_id"] == "manual-xinghe"
        r_musr = tc.post(
            "/services/platform/api/admin/idp/manual-user",
            json={"login_name": "waibuce", "real_name": "张外", "bizorg_id": "manual-xinghe", "position_name": "外部试点"},
        )
        assert r_musr.status_code == 200

        # 先 dry_run 预览，再正式同步信通门户通讯录（重置抖动计数确保正常通过）
        portal_state["xt_dept_attempts"] = 3
        r_dry = tc.post(
            "/services/platform/api/admin/idp/sync-portal",
            json={
                "portal_base": portal_srv.base_url,
                "portal_cookie": "JSESSIONID=valid-portal-sid",
                "dry_run": True,
            },
        )
        assert r_dry.status_code == 200 and r_dry.json()["dry_run"] is True
        assert r_dry.json()["stats"]["orgs_count"] >= 4

        r_real = tc.post(
            "/services/platform/api/admin/idp/sync-portal",
            json={
                "portal_base": portal_srv.base_url,
                "portal_cookie": "JSESSIONID=valid-portal-sid",
                "dry_run": False,
            },
        )
        assert r_real.status_code == 200 and r_real.json()["synced_orgs"] >= 4
        assert r_real.json()["synced_users"] == 2

        # 验证 GET /api/idp/directory 同时保留了「信通自动同步子树」与「手动维护的星河公司+张外」
        r_dir = tc.get("/services/platform/api/idp/directory", headers={"Authorization": "token svc-portal-tok"})
        assert r_dir.status_code == 200
        dir_orgs = {o["bizorg_id"]: o for o in r_dir.json()["orgs"]}
        dir_users = {u["username"]: u for u in r_dir.json()["users"]}
        assert "ORG-XT-TEAM1" in dir_orgs and "信息运维班" in dir_orgs["ORG-XT-TEAM1"]["path"]
        assert "manual-xinghe" in dir_orgs
        assert "dengjunlin" in dir_users and "waibuce" in dir_users

        # 审计日志零 Cookie/口令泄露
        with engine.connect() as conn:
            logs = [r[0] for r in conn.execute(text("SELECT detail FROM action_log WHERE action='isc_portal_sync'"))]
            assert len(logs) == 1
            assert "valid-portal-sid" not in (logs[0] or "")


def test_platform_session_bootstrap_url_preserves_inflight_platform_oauth():
    """未登录直接访问 /services/platform/ops 时，next 为 /hub/api/oauth2/authorize?client_id=service-platform...，
    不得二次包裹 /services/platform/oauth_login 冲刷原 oauth_state Cookie。"""
    isc_auth = _load_module("_test_hub_isc_auth", "deploy/hub/isc_auth.py")
    inflight = (
        "/hub/api/oauth2/authorize?client_id=service-platform"
        "&redirect_uri=http%3A%2F%2F127.0.0.1%3A31081%2Fservices%2Fplatform%2Foauth_callback"
        "&response_type=code&state=state-keep-1"
    )
    assert isc_auth.platform_session_bootstrap_url(inflight) == inflight
    assert isc_auth.platform_session_bootstrap_url("/services/platform/oauth_login?next=%2Fops") == (
        "/services/platform/oauth_login?next=%2Fops"
    )
    other_svc = "/hub/api/oauth2/authorize?client_id=service-supervision&state=s2"
    assert isc_auth.platform_session_bootstrap_url(other_svc).startswith("/services/platform/oauth_login?next=")
    assert isc_auth.platform_session_bootstrap_url("/user/alice/") == "/services/platform/oauth_login?next=%2Fuser%2Falice%2F"

