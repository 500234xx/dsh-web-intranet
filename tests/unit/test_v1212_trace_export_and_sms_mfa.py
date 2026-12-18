"""v1.2.12 核心特性与协议级单测：
1. 会话轨迹一键脱敏导出（trace-export.mjs + dsh-web-nav 路由/槽位/巡检只读兼容）；
2. 国网重庆 ISC L-100514 纯 API 短信二次认证与统一 TGC 票据签发（sgcc_auth.py + dsh-sgcc-sso-auth@2.2.0）；
3. 平台 Hub 路线 B（cas_direct）L-100514 原地短信二次认证（isc_cas.py + isc_auth.py + cas_login.html）。
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import stat
import subprocess
import sys
import tarfile
import urllib.parse
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SM2_PUBKEY_HEX = (
    "0432c4ae2c1f1981195f9904466a39c9948fe30bbff2660be1715a4589334c74c7"
    "bc3736a2f4f6779c59bdcee36b692153d0a9877cc62a474002df32e52139f0a0"
)


def _load_module(name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(name, file_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# ── Track 1: 会话诊断轨迹一键脱敏导出 ─────────────────────────────────────────────


@pytest.mark.unit
def test_v1212_trace_export_discovery_redaction_and_nav_wiring(tmp_path: Path):
    dsh_home = tmp_path / ".dsh"
    sess_dir = dsh_home / "sessions" / "-home-dsh-ws" / "session-diag-001"
    sess_dir.mkdir(parents=True)

    huge_b64 = "A" * 2400
    secret_tgc = "TGT-98765-ABCDEF0123456789"
    secret_bearer = "sk-live-supersecret9876543210"
    secret_gzid = "deadbeefcafebabe1234567890abcdef"
    secret_jwt = "eyJhbGciOiJIUzI1NiJ9.eyJ1c2VyIjoidGVzdGVyIn0.sig1234567890"
    events = [
        {
            "type": "session",
            "version": 4,
            "id": 'session-diag-001"\r\nX-Evil: 1',
            "createdAt": 1797580000000,
            "cwd": "/home/dsh/工作空间",
            "agentPreset": "standard",
        },
        {
            "type": "request/context",
            "seq": 1,
            "time": 1797580004000,
            "data": {"model": "dsh-fast"},
        },
        {
            "type": "agent/inbox/spliced",
            "seq": 2,
            "time": 1797580005000,
            "data": {
                "inserted": [
                    {
                        "role": "user",
                        "content": (
                            f"帮我排查授权失败 Authorization: Bearer {secret_bearer} "
                            f"Cookie: TGC={secret_tgc}; JSESSIONID=JSESS9999; EMPHPSID=EMPHP8888; SESSION=CASSESS777 "
                            f"jwt={secret_jwt}"
                        ),
                    }
                ]
            },
        },
        {
            "type": "assistant/message",
            "seq": 3,
            "time": 1797580008000,
            "data": {
                "finishReason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "source": {"model": "dsh-default"},
                    "content": [
                        {"type": "thinking", "thinking": "先排查邮箱网关认证参数"},
                        {
                            "type": "tool-call",
                            "id": "call-001",
                            "name": "bash",
                            "arguments": {
                                "command": f"curl -H 'Authorization: Bearer {secret_bearer}' 'http://mailgw.sgcc.com.cn/?zid={secret_gzid}&foo=1'",
                                "password": "PlainPassword!123",
                                "pass": "ShortPassKey!456",
                                "cookies": "EMPHPSID=COOKIEPLURAL888",
                                "modifyTicket": "MOD-TICKET-SECRET-99",
                            },
                        },
                    ],
                },
            },
        },
        {
            "type": "tool/ptc-dispatch",
            "seq": 4,
            "time": 1797580010000,
            "data": {
                "name": "read",
                "subCallId": "ptc-sub-1",
                "arguments": {"file_path": "/tmp/demo.txt", "zid": secret_gzid},
            },
        },
        {
            "type": "tool/result",
            "seq": 5,
            "time": 1797580012000,
            "data": {
                "isError": True,
                "message": {
                    "toolCallId": "call-001",
                    "toolName": "bash",
                    "content": f"Error: 大模型未返回有效内容 data:image/png;base64,{huge_b64}",
                },
            },
        },
        {
            "type": "compaction/summary",
            "seq": 6,
            "time": 1797580020000,
            "data": {
                "tokensBefore": 96000,
                "tokensAfter": 24000,
                "summary": "已压缩历史工具输出",
            },
        },
        {
            "type": "assistant/message",
            "seq": 7,
            "time": 1797580025000,
            "data": {
                "model": "dsh-default",
                "finishReason": "stop",
                "message": {"role": "assistant", "content": "已完成排查并修复。"},
            },
        },
    ]
    jsonl_text = "\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n"
    (sess_dir / "session.v4.jsonl").write_text(jsonl_text, encoding="utf-8")

    # 若本机装有 zstd，同时构造一份真实 .zstd 会话轨迹测试解压路径
    has_zstd = shutil.which("zstd") is not None
    if has_zstd:
        z_dir = dsh_home / "sessions" / "-home-dsh-ws" / "session-zstd-002"
        z_dir.mkdir(parents=True)
        raw_path = tmp_path / "raw_zstd.jsonl"
        raw_path.write_text(jsonl_text.replace("session-diag-001", "session-zstd-002"), encoding="utf-8")
        subprocess.run(
            ["zstd", "-q", "-f", str(raw_path), "-o", str(z_dir / "session.v4.jsonl.zstd")],
            check=True,
        )

    js_test = f"""
import assert from 'node:assert/strict';
import {{
  findSessionTraceFile,
  buildRedactedTraceExport,
}} from './deploy/instance/trace-export.mjs';

const dshHome = {json.dumps(str(dsh_home))};

// 1. 路径遍历与非法 session_id 必须拒绝
assert.equal(findSessionTraceFile('../etc/passwd', dshHome), '');
assert.equal(findSessionTraceFile('session-diag-001/../../etc', dshHome), '');
assert.equal(findSessionTraceFile('', dshHome), '');

// 2. 精确两级查找 session.v4.jsonl
const found = findSessionTraceFile('session-diag-001', dshHome);
assert.ok(found && found.endsWith('session.v4.jsonl'), 'should locate session.v4.jsonl');

// 3. 导出 Markdown 报告并验证全部敏感凭据/zid/JWT/base64 均被脱敏，文件名无头注入
const mdOut = buildRedactedTraceExport({{
  sessionId: 'session-diag-001',
  format: 'md',
  dshHome,
}});
assert.equal(mdOut.ok, true);
assert.ok(mdOut.contentType.includes('text/markdown'));
assert.ok(mdOut.filename.endsWith('.md'));
assert.ok(!/["\\r\\n]/.test(mdOut.filename), 'filename must not contain header-injection chars');
assert.ok(mdOut.body.includes('session-diag-001'));
assert.ok(mdOut.body.includes('大模型未返回有效内容'));
assert.ok(mdOut.body.includes('上下文压缩'));
assert.ok(mdOut.body.includes('PTC 子调用'));
assert.ok(mdOut.body.includes('foo=1'), 'URL query redaction must stop at &');
for (const leaked of [
  {json.dumps(secret_tgc)},
  {json.dumps(secret_bearer)},
  {json.dumps(secret_gzid)},
  {json.dumps(secret_jwt)},
  'JSESS9999',
  'EMPHP8888',
  'CASSESS777',
  'PlainPassword!123',
  'ShortPassKey!456',
  'COOKIEPLURAL888',
  'MOD-TICKET-SECRET-99',
  'AAAAAAAAAA'.repeat(20),
]) {{
  assert.ok(!mdOut.body.includes(leaked), `markdown leaked secret: ${{leaked.slice(0, 20)}}`);
}}
assert.ok(mdOut.body.includes('[REDACTED'));

// 4. 导出 JSON 事件包并校验 schema、v4 事件统计与全量脱敏（不重复计数）
const jsonOut = buildRedactedTraceExport({{
  sessionId: 'session-diag-001',
  format: 'json',
  dshHome,
}});
assert.equal(jsonOut.ok, true);
assert.ok(jsonOut.contentType.includes('application/json'));
const parsed = JSON.parse(jsonOut.body);
assert.equal(parsed.format, 'dsh-trace-export/v1');
assert.equal(parsed.summary.total_events, 8);
assert.equal(parsed.summary.user_turns, 1);
assert.equal(parsed.summary.tool_calls, 2);
assert.equal(parsed.summary.error_count, 1);
assert.equal(parsed.summary.compaction_count, 1);
assert.ok(parsed.summary.models.includes('dsh-fast'));
assert.ok(parsed.summary.models.includes('dsh-default'));
assert.ok(parsed.summary.redaction.secrets_redacted > 0);
assert.ok(parsed.summary.redaction.binaries_stripped > 0);
for (const leaked of [
  {json.dumps(secret_tgc)},
  {json.dumps(secret_bearer)},
  {json.dumps(secret_gzid)},
  {json.dumps(secret_jwt)},
  'PlainPassword!123',
  'ShortPassKey!456',
  'COOKIEPLURAL888',
]) {{
  assert.ok(!jsonOut.body.includes(leaked), `json leaked secret: ${{leaked.slice(0, 20)}}`);
}}

// 5. 若本机有 zstd，验证原生 .jsonl.zstd 真实解压导出
if ({str(has_zstd).lower()}) {{
  const zOut = buildRedactedTraceExport({{
    sessionId: 'session-zstd-002',
    format: 'md',
    dshHome,
  }});
  assert.equal(zOut.ok, true);
  assert.ok(zOut.body.includes('session-zstd-002'));
  assert.ok(!zOut.body.includes('PlainPassword!123'));
}}

console.log('TRACE_EXPORT_V1212_OK');
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", js_test],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "TRACE_EXPORT_V1212_OK" in proc.stdout

    # 校验宿主路由、前端顶栏槽位、Dockerfile 打包与管理员巡检 GET 放行
    nav_host = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/host.js").read_text("utf-8")
    nav_client = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/client.jsx").read_text("utf-8")
    trace_jsx = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/TraceExportAction.jsx").read_text("utf-8")
    dockerfile = (REPO_ROOT / "deploy/instance/Dockerfile").read_text("utf-8")
    front_proxy = (REPO_ROOT / "deploy/instance/front-proxy.cjs").read_text("utf-8")

    assert "/api/dsh-web-nav/session-trace/export" in nav_host
    assert "buildRedactedTraceExport" in nav_host
    assert "conversation.session.header.utilities" in nav_client
    assert "dsh-web-nav.trace-export" in nav_client
    assert 'data-testid="session-export-trace-btn"' in trace_jsx
    assert "trace-export.mjs" in dockerfile
    assert "/api/dsh-web-nav" in front_proxy


# ── Track 2: sgcc_auth.py 纯 API L-100514 短信二次认证 + 统一 TGC 签票 ──────────


@pytest.mark.unit
def test_v1212_sgcc_auth_pure_api_sms_mfa_and_ticket_broker(tmp_path: Path, monkeypatch):
    sgcc_path = REPO_ROOT / "deploy/platform/app/builtin_scripts/sgcc_mail/sgcc_auth.py"
    sgcc = _load_module("sgcc_auth_v1212", sgcc_path)
    state_dir = tmp_path / "sso-state"
    monkeypatch.setenv("SGCC_SSO_STATE_DIR", str(state_dir))

    login_html = (
        f'<input name="appId" value="APP-CQ-01" />'
        f'<input name="execution" value="e1s1-exec" />'
        f'<input id="theRedirectUri" value="{sgcc.PORTAL_SVC}" />'
        f'<script>var cfg = {{ encryptKey: "{SM2_PUBKEY_HEX}" }};</script>'
    )
    calls: list[tuple[str, dict | None]] = []
    scenario = {"send_sms_required": True, "send_sms_code": "100001", "validate_code": "100002"}

    def fake_fetch(op, url, data=None, referer=None, ctype=None, timeout=30):
        body_obj = None
        if data and ctype and "json" in ctype:
            body_obj = json.loads(data.decode("utf-8"))
        calls.append((url, body_obj))

        # 1) 门户入口 -> 302 到 CAS login
        if url == sgcc.PORTAL_SVC:
            return 302, {"Location": f"{sgcc.SSO}/login?service={urllib.parse.quote(sgcc.PORTAL_SVC, safe='')}"}, b""

        # 2) 拉取登录页，种 CAS SESSION Cookie
        if url.startswith(f"{sgcc.SSO}/login?service=") and data is None:
            if "app-demo.cq.sgcc.com.cn" in url:
                return 302, {"Location": "http://app-demo.cq.sgcc.com.cn/cb?ticket=ST-REUSED-TGC-888"}, b""
            # 模拟 Set-Cookie SESSION 写入 CookieJar
            for handler in op.handlers:
                jar = getattr(handler, "cookiejar", None)
                if jar is not None:
                    sgcc._load_cookies_into_jar(
                        jar,
                        [{"name": "SESSION", "value": "CAS-SESS-MFA-01", "domain": "cas.cq.sgcc.com.cn", "path": "/isc_sso"}],
                    )
            return 200, {"Content-Type": "text/html"}, login_html.encode("utf-8")

        # 3) preLoginValidate/check
        if "/preLoginValidate/check" in url:
            if scenario["send_sms_required"]:
                return (
                    200,
                    {"Content-Type": "application/json"},
                    json.dumps(
                        {
                            "code": "L-100514",
                            "message": "",
                            "data": {
                                "sendSms": True,
                                "modifyTicket": "MOD-TICKET-001",
                                "tel": "138****8888",
                                "loginIp": "10.185.1.20",
                                "typeMode": "sms",
                            },
                        }
                    ).encode("utf-8"),
                )
            return (
                200,
                {"Content-Type": "application/json"},
                json.dumps({"code": "L-100514", "message": "", "data": {"sendSms": False}}).encode("utf-8"),
            )

        # 4) preLoginValidate/sendSms
        if "/preLoginValidate/sendSms" in url:
            return (
                200,
                {"Content-Type": "application/json"},
                json.dumps(
                    {
                        "code": scenario["send_sms_code"],
                        "message": "60秒内请勿重复发送" if scenario["send_sms_code"] == "L-100001" else "发送成功",
                    }
                ).encode("utf-8"),
            )

        # 5) preLoginValidate/validateSmsCode
        if "/preLoginValidate/validateSmsCode" in url:
            assert body_obj is not None
            assert body_obj.get("typeMode") == "unchecked"
            for req_field in ("loginAccount", "smsCode", "modifyTicket", "modifyIp", "existIps"):
                assert req_field in body_obj and isinstance(body_obj[req_field], str)
            return (
                200,
                {"Content-Type": "application/json"},
                json.dumps({"code": scenario["validate_code"], "message": "ok"}).encode("utf-8"),
            )

        # 6) preLogin/check
        if "/preLogin/check" in url:
            return (
                200,
                {"Content-Type": "application/json"},
                json.dumps({"code": "100001", "data": {"userTicket": "UT-777"}}).encode("utf-8"),
            )

        # 7) POST /isc_sso/login -> 签发 ST + JWT 格式 TGC（含毫秒 exp）
        if url.startswith(f"{sgcc.SSO}/login?service=") and data is not None:
            import base64

            jwt_payload = base64.urlsafe_b64encode(json.dumps({"exp": 1893456000000}).encode("utf-8")).decode("ascii").rstrip("=")
            jwt_tgc = f"eyJhbGciOiJub25lIn0.{jwt_payload}.sig"
            for handler in op.handlers:
                jar = getattr(handler, "cookiejar", None)
                if jar is not None:
                    sgcc._load_cookies_into_jar(
                        jar,
                        [
                            {
                                "name": "TGC",
                                "value": jwt_tgc,
                                "domain": "cas.cq.sgcc.com.cn",
                                "path": "/isc_sso",
                            }
                        ],
                    )
            return 302, {"Location": f"{sgcc.PORTAL_SVC}?ticket=ST-PORTAL-123"}, b""

        raise AssertionError(f"unexpected URL in fake_fetch: {url}")

    monkeypatch.setattr(sgcc, "_fetch", fake_fetch)
    monkeypatch.setattr(sgcc, "_follow", lambda op, url, max_hop=12: (200, url, {}, b"ok"))
    monkeypatch.setattr(
        sgcc,
        "acquire_mailgw_session",
        lambda state, verbose=True: {
            "cookies": "EMPHPSID=MAIL-MFA-OK",
            "zid": "0123456789abcdef0123456789abcdef",
            "addr": "tester@cq.sgcc.com.cn",
            "display": "测试员",
            "maillist_url": "http://mailgw.sgcc.com.cn/user/?q=base",
            "source": "api-login",
            "exported_at": "2026-12-18 20:00:00",
        },
    )

    # A. L-100514 sendSms=true -> 抛 MfaRequiredError，落无密码 0600 断点，严禁污染 sso_session.json 误报已连接
    with pytest.raises(sgcc.MfaRequiredError) as ei:
        sgcc.cas_login_portal("tester01", "SecretPass!99", verbose=False)
    assert ei.value.tel == "138****8888"
    assert ei.value.login_ip == "10.185.1.20"

    mfa_path = state_dir / "mfa_pending.json"
    assert mfa_path.is_file()
    assert stat.S_IMODE(mfa_path.stat().st_mode) == 0o600
    mfa_raw = mfa_path.read_text("utf-8")
    assert "SecretPass!99" not in mfa_raw
    assert "password" not in json.loads(mfa_raw)
    assert not (state_dir / "sso_session.json").exists(), "pending MFA must not pollute sso_session.json"

    summary = sgcc.status_summary()
    assert summary["mfa_pending"] is True
    assert summary["logged_in"] is False
    assert summary["sso_ready"] is False
    assert summary["mfa_tel"] == "138****8888"
    assert "MOD-TICKET-001" not in json.dumps(summary, ensure_ascii=False)

    # B. mfa_send_sms：正常下发 100001 与 60s 限频 L-100001
    r_send = sgcc.mfa_send_sms(verbose=False)
    assert r_send["ok"] is True and r_send["code"] == "100001" and r_send["rate_limited"] is False
    scenario["send_sms_code"] = "L-100001"
    r_limit = sgcc.mfa_send_sms(verbose=False)
    assert r_limit["ok"] is False and r_limit["rate_limited"] is True

    # C. mfa_verify_and_login：typeMode="unchecked" + code="100002" 放行，保存邮箱会话并清零断点
    sess = sgcc.mfa_verify_and_login(
        "654321",
        cli_user="tester01",
        cli_pass="SecretPass!99",
        verbose=False,
        save_creds=False,
    )
    assert sess["source"] == "api-mfa-login"
    assert sess["addr"] == "tester@cq.sgcc.com.cn"
    assert not mfa_path.exists()

    # D. 毫秒与秒级 JWT TGC 时间戳解析 & 复用 TGC 免密签发其他内网系统 ST 票据
    import base64 as _b64

    ms_seg = _b64.urlsafe_b64encode(json.dumps({"exp": 1893456000000}).encode("utf-8")).decode("ascii").rstrip("=")
    sec_seg = _b64.urlsafe_b64encode(json.dumps({"exp": 1893456000}).encode("utf-8")).decode("ascii").rstrip("=")
    tgc_ts, tgc_str = sgcc._parse_tgc_exp([{"name": "TGC", "value": f"hdr.{ms_seg}.sig"}])
    assert tgc_ts == 1893456000 and tgc_str.startswith("2030-")
    tgc_ts2, _ = sgcc._parse_tgc_exp([{"name": "TGC", "value": f"hdr.{sec_seg}.sig"}])
    assert tgc_ts2 == 1893456000

    st_res = sgcc.issue_service_ticket("http://app-demo.cq.sgcc.com.cn/cb", follow=False, verbose=False)
    assert st_res["ok"] is True and st_res["st_ticket"] == "ST-REUSED-TGC-888"
    with pytest.raises(sgcc.AuthError):
        sgcc.issue_service_ticket("javascript:alert(1)", verbose=False)

    # E. L-100514 且 sendSms=false 直接免短信完成登录
    scenario["send_sms_required"] = False
    cas_direct_ok = sgcc.cas_login_portal("tester01", "SecretPass!99", verbose=False)
    assert cas_direct_ok["tgc_exp"] == 1893456000

    # F. 校验 dsh-sgcc-sso-auth-2.2.0.tgz 打包同源一致且 2.1.0 已清退
    tgz_220 = REPO_ROOT / "deploy/instance/vendor-plugins/dsh-sgcc-sso-auth-2.2.0.tgz"
    assert tgz_220.is_file()
    assert not (REPO_ROOT / "deploy/instance/vendor-plugins/dsh-sgcc-sso-auth-2.1.0.tgz").exists()
    with tarfile.open(tgz_220, "r:gz") as tf:
        pkg = json.loads(tf.extractfile("package/package.json").read().decode("utf-8"))
        assert pkg["version"] == "2.2.0"
        host_js = tf.extractfile("package/host.js").read().decode("utf-8")
        client_js = tf.extractfile("package/lib/client.js").read().decode("utf-8")
        packed_auth = tf.extractfile("package/scripts/sgcc_auth.py").read()
        assert "/api/dsh-sgcc-sso/mfa-send" in host_js
        assert "/api/dsh-sgcc-sso/mfa-verify" in host_js
        assert "sgcc-sso-mfa-panel" in client_js
        assert "needMfaPassword" in client_js
        assert "!mfaState.active" in client_js
        assert packed_auth == sgcc_path.read_bytes()


# ── Track 3: Hub cas_direct L-100514 纯 API 短信二次认证 ─────────────────────────


@pytest.mark.unit
def test_v1212_hub_cas_direct_sms_mfa_and_pending_store(monkeypatch):
    isc_cas = _load_module("hub_isc_cas_v1212", REPO_ROOT / "deploy/hub/isc_cas.py")
    isc_auth = _load_module("hub_isc_auth_v1212", REPO_ROOT / "deploy/hub/isc_auth.py")

    # 生产环境 DSH_ISC_BASE 不含 /isc_sso，必须由 _cas_sso_base 精准补齐单一 /isc_sso 前缀
    cas_base = "http://cas.cq.sgcc.com.cn"
    verify_svc = "http://portalnew.cq.sgcc.com.cn/up/pweb/desktop/index"
    login_html = (
        f'<input name="appId" value="APP-HUB-01" />'
        f'<input name="authMode" value="ACCOUNT_PASSWORD" />'
        f'<input name="captchaPattern" value="popup" />'
        f'<input name="execution" value="e1s1" />'
        f'<input id="theRedirectUri" value="{verify_svc}" />'
        f'<script>aostaritEncrypt({{ encryptKey: "{SM2_PUBKEY_HEX}", smPass: true }});</script>'
    )
    mode = {"pre_status": 200, "send_code": "100001"}
    seen_urls: list[str] = []

    def fake_http_call(opener, url, *, method="GET", data=None, headers=None, timeout=12.0):
        seen_urls.append(url)
        assert "/isc_sso/isc_sso/" not in url, f"double /isc_sso prefix in {url}"
        if method == "GET" and url.startswith(f"{cas_base}/isc_sso/login?"):
            return 200, {}, login_html
        if url.startswith(f"{cas_base}/isc_sso/preLoginValidate/check?"):
            if mode["pre_status"] == 404:
                return 404, {}, "Not Found"
            return (
                200,
                {},
                json.dumps(
                    {
                        "code": "L-100514",
                        "message": "非常用IP登录需短信校验",
                        "data": {
                            "sendSms": True,
                            "modifyTicket": "HUB-MOD-01",
                            "tel": "139****6666",
                            "loginIp": "10.185.2.99",
                        },
                    }
                ),
            )
        if url.startswith(f"{cas_base}/isc_sso/preLoginValidate/sendSms?"):
            return (
                200,
                {},
                json.dumps({"code": mode["send_code"], "message": "ok"}),
            )
        if url.startswith(f"{cas_base}/isc_sso/preLoginValidate/validateSmsCode?"):
            payload = json.loads(data.decode("utf-8"))
            assert payload["typeMode"] == "unchecked"
            return 200, {}, json.dumps({"code": "100002", "message": "passed"})
        if url.startswith(f"{cas_base}/isc_sso/preLogin/check?"):
            return 200, {}, json.dumps({"code": "100001", "data": {"userTicket": "UT-HUB-1"}})
        if method == "POST" and url.startswith(f"{cas_base}/isc_sso/login?"):
            return 302, {"location": f"{verify_svc}?ticket=ST-HUB-MFA-001"}, ""
        raise AssertionError(f"unexpected hub cas call: {method} {url}")

    monkeypatch.setattr(isc_cas, "_http_call", fake_http_call)
    monkeypatch.setattr(
        isc_cas,
        "validate_cas_ticket_sync",
        lambda base, ticket, service, timeout=12.0: ("hubuser01", {"username": "hubuser01", "ticket_seen": ticket}),
    )

    # 1. 触发 L-100514 抛 CasMfaRequiredError，pending_state 零密码留存
    with pytest.raises(isc_cas.CasMfaRequiredError) as ei:
        isc_cas.authenticate_cas_direct(cas_base, verify_svc, "hubuser01", "HubPass!23")
    assert ei.value.tel == "139****6666"
    assert ei.value.login_ip == "10.185.2.99"
    assert "HubPass!23" not in json.dumps(ei.value.pending_state, ensure_ascii=False)
    assert "password" not in ei.value.pending_state

    # 2. 发送短信验证码（100001 与 L-100001）
    r_sms = isc_cas.cas_direct_send_sms(ei.value.pending_state)
    assert r_sms["ok"] is True and r_sms["tel"] == "139****6666"
    mode["send_code"] = "L-100001"
    r_sms_lim = isc_cas.cas_direct_send_sms(ei.value.pending_state)
    assert r_sms_lim["ok"] is False and r_sms_lim["rate_limited"] is True

    # 3. 校验短信码（100002）并完成验票
    u, prof = isc_cas.cas_direct_verify_sms_and_login(ei.value.pending_state, "HubPass!23", "123456")
    assert u == "hubuser01" and prof["ticket_seen"] == "ST-HUB-MFA-001"

    # 4. mock-isc 不提供 preLoginValidate/check（404）时平滑直行表单登录
    mode["pre_status"] = 404
    u2, prof2 = isc_cas.authenticate_cas_direct(cas_base, verify_svc, "hubuser01", "HubPass!23")
    assert u2 == "hubuser01" and prof2["ticket_seen"] == "ST-HUB-MFA-001"

    # 5. _CasMfaPendingStore 服务端冷却/并发保护/pop 与 cas_login.html 模板元素契约
    store = isc_auth._CasMfaPendingStore(ttl_seconds=60, max_entries=16, sms_cooldown_seconds=55)
    tok = store.create(username="hubuser01", tel="139****6666", login_ip="10.185.2.99", pending_state={"cookies": []})
    snap1, wait1, inflight1 = store.try_begin_sms_send(tok)
    assert snap1 is not None and wait1 == 0 and inflight1 is False
    # 并发重入必须拦截
    _, wait_re, inflight_re = store.try_begin_sms_send(tok)
    assert inflight_re is True and wait_re >= 1
    store.finish_sms_send(tok, cookies=[{"name": "SESSION", "value": "S1"}], mark_sent=True)
    # 冷却期内禁止重复发短信
    _, wait_cd, inflight_cd = store.try_begin_sms_send(tok)
    assert inflight_cd is False and wait_cd >= 50
    assert store.pop(tok)["username"] == "hubuser01"
    assert store.get(tok) is None

    tpl = (REPO_ROOT / "deploy/hub/templates/cas_login.html").read_text("utf-8")
    assert "/hub/isc_mfa_send" in tpl
    assert 'name="sms_code"' in tpl
    assert 'name="mfa_token"' in tpl
