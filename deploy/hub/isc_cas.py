"""重庆内网真实 ISC-SSO（Apereo CAS 3.0）纯协议与 SM2/SM3 直连核心模块。

设计原则：
1. 纯 Python 标准库（零 Tornado / JupyterHub / 第三方依赖），同时供：
   - Hub 认证器（deploy/hub/isc_auth.py）运行路线 A（cas_sso）与路线 B（cas_direct）；
   - Windows 离线现场探针脚本（tools/isc_probe.py）与宿主机单元测试直接导入使用。
2. 强制脱敏铁律：`<cas:user>` 解码 JSON 后在同一函数内第一时间递归剔除所有键名含
   `password` / `pwd`（不区分大小写）的字段，严禁流向调用方、数据库、会话或日志。
3. 路线 B 风控红线：命中 `L-100514`..`L-100517`、图形验证码 `id="picture_code"` 或
   提交登录非 302 响应时立即抛 `CasDirectError(retryable=False)` 停手，严禁自动重试。
"""

from __future__ import annotations

import gzip
import http.cookiejar
import importlib.util
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


def _load_hub_sm_crypto():
    """按文件路径加载同目录 sm_crypto.py，避免与仓内其他同名模块争抢 sys.modules['sm_crypto']。"""
    import sys

    mod_name = "_dsh_hub_sm_crypto"
    cached = sys.modules.get(mod_name)
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location(mod_name, Path(__file__).with_name("sm_crypto.py"))
    if spec is None or spec.loader is None:
        raise ImportError("Unable to locate deploy/hub/sm_crypto.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


_sm_crypto = _load_hub_sm_crypto()
encrypt_isc_field = _sm_crypto.encrypt_isc_field
make_anti_replay = _sm_crypto.make_anti_replay

# 实测重庆 ISC 预检风控码停手表（零重试红线）
RISK_CODE_MESSAGES: dict[str, str] = {
    "L-100514": "当前账号触发 ISC 短信二次认证（L-100514），请前往统一门户完成验证后再试",
    "L-100515": "当前账号触发 ISC 实名状态拦截（L-100515），请联系统一权限管理员或在门户处理",
    "L-100516": "当前账号需先绑定手机号（L-100516），请前往内网统一门户完成绑定后再登录",
    "L-100517": "当前登录来源 IP 不在单位允许网段内（L-100517），请检查接入网络",
}

_CAS_USER_RE = re.compile(r"<(?:[A-Za-z0-9_]+:)?user>\s*([^<]+?)\s*</(?:[A-Za-z0-9_]+:)?user>", re.S)
_CAS_FAIL_RE = re.compile(
    r"<(?:[A-Za-z0-9_]+:)?authenticationFailure(?:\s+code=[\"']([^\"']*)[\"'])?[^>]*>(.*?)</(?:[A-Za-z0-9_]+:)?authenticationFailure>",
    re.S,
)
_APP_ID_RE = re.compile(r'name=["\']appId["\'][^>]*value=["\']([^"\']+)["\']', re.I)
_APP_ID_REV_RE = re.compile(r'value=["\']([^"\']+)["\'][^>]*name=["\']appId["\']', re.I)
_EXECUTION_RE = re.compile(r'name=["\']execution["\'][^>]*value=["\']([^"\']*)["\']', re.I)
_EXECUTION_REV_RE = re.compile(r'value=["\']([^"\']*)["\'][^>]*name=["\']execution["\']', re.I)
_ENCRYPT_KEY_RE = re.compile(r'encryptKey\s*:\s*["\']([0-9a-fA-F]{128,130})["\']')
_REDIRECT_URI_RE = re.compile(r'id=["\']theRedirectUri["\'][^>]*value=["\']([^"\']*)["\']', re.I)
_REDIRECT_URI_REV_RE = re.compile(r'value=["\']([^"\']*)["\'][^>]*id=["\']theRedirectUri["\']', re.I)
_PICTURE_CODE_RE = re.compile(r'id=["\']picture_code["\']', re.I)


class CasValidationError(RuntimeError):
    """CAS 3.0 服务端验票失败。"""

    def __init__(self, message: str, *, code: str = "", status_code: int = 400):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


class CasDirectError(RuntimeError):
    """路线 B（SM2/SM3 表单直连）登录中止错误（永不自动重试）。"""

    def __init__(self, message: str, *, code: str = "", retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


def _is_secret_key(key: Any) -> bool:
    low = str(key or "").strip().lower()
    return "password" in low or "pwd" in low


def scrub_cas_profile(obj: Any) -> Any:
    """递归剔除所有键名包含 password / pwd（不区分大小写）的敏感字段。"""
    if isinstance(obj, dict):
        return {
            str(k): scrub_cas_profile(v)
            for k, v in obj.items()
            if not _is_secret_key(k)
        }
    if isinstance(obj, list):
        return [scrub_cas_profile(item) for item in obj]
    return obj


def _extract_cas_xml_fields(xml_body: str) -> tuple[str | None, tuple[str, str] | None]:
    """优先使用标准 XML 解析提取 `<cas:user>` 或 `<cas:authenticationFailure>`，并兼容非标准命名空间。"""
    raw = str(xml_body or "").strip()
    if not raw:
        return None, ("EMPTY_RESPONSE", "CAS 验票返回为空")
    try:
        root = ET.fromstring(raw)
        for elem in root.iter():
            local = elem.tag.split("}", 1)[-1]
            if local == "authenticationFailure":
                return None, (elem.attrib.get("code", ""), (elem.text or "").strip())
            if local == "user" and elem.text and elem.text.strip():
                return elem.text.strip(), None
    except ET.ParseError:
        pass

    m_fail = _CAS_FAIL_RE.search(raw)
    if m_fail:
        return None, (m_fail.group(1) or "", (m_fail.group(2) or "").strip())
    m_user = _CAS_USER_RE.search(raw)
    if m_user:
        return m_user.group(1).strip(), None
    return None, ("MALFORMED_XML", "CAS 验票响应缺少 authenticationSuccess/user 节点")


def parse_cas_validate_xml(xml_body: str) -> tuple[str, dict[str, Any]]:
    """解析 CAS 3.0 `p3/serviceValidate` XML，URL 解码 JSON 档案并在返回前 100% 脱敏。"""
    raw_user, failure = _extract_cas_xml_fields(xml_body)
    if failure is not None:
        code, reason = failure
        raise CasValidationError(
            f"CAS 验票未通过{f' ({code})' if code else ''}: {reason or '票据无效或已过期'}",
            code=code,
            status_code=400,
        )
    if not raw_user:
        raise CasValidationError("CAS 验票成功但缺少 <cas:user> 字段", status_code=500)

    decoded = urllib.parse.unquote(raw_user)
    parsed: Any
    try:
        parsed = json.loads(decoded)
    except ValueError:
        parsed = {"iscAdCode": decoded}
    if not isinstance(parsed, dict):
        parsed = {"iscAdCode": str(parsed)}

    # 强制脱敏铁律：第一时间递归清除 passWord / pwd 等键，绝不留存任何口令摘要
    clean_prof = scrub_cas_profile(parsed)
    username = str(
        clean_prof.get("iscAdCode")
        or clean_prof.get("iscUserSourceId")
        or clean_prof.get("loginName")
        or ""
    ).strip()
    if not username:
        raise CasValidationError("CAS 用户档案缺少 iscAdCode 域账号字段", status_code=500)
    clean_prof["iscAdCode"] = username
    return username, clean_prof


def build_cas_login_url(isc_public_base: str, service_url: str) -> str:
    base = isc_public_base.rstrip("/")
    return f"{base}/isc_sso/login?service={urllib.parse.quote(service_url, safe='')}"


def build_cas_validate_url(isc_base: str, ticket: str, service_url: str) -> str:
    base = isc_base.rstrip("/")
    qs = urllib.parse.urlencode({"ticket": ticket, "service": service_url, "format": "XML"})
    return f"{base}/isc_sso/p3/serviceValidate?{qs}"


def build_cas_logout_url(
    isc_public_base: str,
    target_url: str,
    *,
    param_name: str = "service",
) -> str:
    base = isc_public_base.rstrip("/")
    pname = (param_name or "service").strip()
    if pname not in ("service", "redirect_uri"):
        pname = "service"
    return f"{base}/isc_sso/logout?{pname}={urllib.parse.quote(target_url, safe='')}"


def extract_cas_login_fields(html_body: str) -> dict[str, Any]:
    """从重庆 ISC `/isc_sso/login` 登录页 HTML 提取表单必填字段、动态 SM2 公钥与图形验证码标识。"""
    text = str(html_body or "")
    has_captcha = bool(_PICTURE_CODE_RE.search(text))

    m_app = _APP_ID_RE.search(text) or _APP_ID_REV_RE.search(text)
    m_exec = _EXECUTION_RE.search(text) or _EXECUTION_REV_RE.search(text)
    m_key = _ENCRYPT_KEY_RE.search(text)
    m_redir = _REDIRECT_URI_RE.search(text) or _REDIRECT_URI_REV_RE.search(text)

    return {
        "appId": (m_app.group(1).strip() if m_app else ""),
        "execution": (m_exec.group(1).strip() if m_exec else "e1s1") or "e1s1",
        "encryptKey": (m_key.group(1).strip() if m_key else ""),
        "theRedirectUri": (m_redir.group(1).strip() if m_redir else ""),
        "has_captcha": has_captcha,
    }


def _decode_http_body(raw: bytes, headers: Any) -> str:
    enc = ""
    if headers is not None:
        enc = str(headers.get("Content-Encoding", "") or "").lower()
    data = raw
    if "gzip" in enc or (len(raw) >= 2 and raw[:2] == b"\x1f\x8b"):
        try:
            data = gzip.decompress(raw)
        except OSError:
            data = raw
    for codec in ("utf-8", "gb18030"):
        try:
            return data.decode(codec)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _origin_of(url: str) -> str:
    p = urllib.parse.urlsplit(url)
    return f"{p.scheme}://{p.netloc}"


def _extract_ticket_from_location(location: str) -> str:
    if not location:
        return ""
    parsed = urllib.parse.urlsplit(location)
    qs = urllib.parse.parse_qs(parsed.query)
    tickets = qs.get("ticket") or []
    return str(tickets[0]).strip() if tickets else ""


def _http_call(
    opener: urllib.request.OpenerDirector,
    url: str,
    *,
    method: str = "GET",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 12.0,
) -> tuple[int, dict[str, str], str]:
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read()
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return int(resp.status), hdrs, _decode_http_body(raw, resp.headers)
    except urllib.error.HTTPError as exc:
        raw = b""
        try:
            raw = exc.read()
        except Exception:
            pass
        hdrs = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        return int(exc.code), hdrs, _decode_http_body(raw, exc.headers)


def _check_prelogin_json(body_text: str, step_name: str) -> dict[str, Any]:
    try:
        payload = json.loads(body_text or "{}")
    except ValueError as exc:
        raise CasDirectError(f"ISC {step_name} 返回非 JSON 响应", retryable=False) from exc
    if not isinstance(payload, dict):
        raise CasDirectError(f"ISC {step_name} 返回格式异常", retryable=False)
    code = str(payload.get("code") or "").strip()
    if code in RISK_CODE_MESSAGES:
        raise CasDirectError(RISK_CODE_MESSAGES[code], code=code, retryable=False)
    # 实测 100001 / 100002 / 200 / 空 code 放行；其余非零错误码即停不重试
    if code and code not in ("100001", "100002", "200", "0"):
        msg = str(payload.get("message") or payload.get("msg") or f"ISC 预检拦截 ({code})").strip()
        raise CasDirectError(msg, code=code, retryable=False)
    return payload


def validate_cas_ticket_sync(
    isc_base: str,
    ticket: str,
    service_url: str,
    *,
    timeout: float = 12.0,
) -> tuple[str, dict[str, Any]]:
    """同步执行 CAS 3.0 `p3/serviceValidate` 验票并脱敏（供路线 B 与 CLI 探针调用）。"""
    val_url = build_cas_validate_url(isc_base, ticket, service_url)
    opener = urllib.request.build_opener(_NoRedirectHandler())
    status, _hdrs, body = _http_call(
        opener,
        val_url,
        method="GET",
        headers={"Accept": "application/xml, text/xml, */*", "Accept-Encoding": "gzip"},
        timeout=timeout,
    )
    if status == 500 and "未认证授权的服务" in body:
        raise CasValidationError("CAS service 未在白名单注册（HTTP 500 未认证授权的服务）", status_code=500)
    if status != 200:
        raise CasValidationError(f"CAS 验票请求失败（HTTP {status}）", status_code=502)
    return parse_cas_validate_xml(body)


def authenticate_cas_direct(
    isc_base: str,
    verify_service: str,
    username: str,
    password: str,
    *,
    timeout: float = 12.0,
) -> tuple[str, dict[str, Any]]:
    """路线 B：执行重庆 ISC SM2/SM3 网页表单 5 步流，返回 `(username, scrubbed_profile)`。

    安全红线：
    - 每次登录使用独立内存 CookieJar，函数退出即销毁，不落盘 TGC、不访问第三方业务回调；
    - 密码仅存在于本函数栈帧局部变量，严禁打印或写入异常文本；
    - 命中图形验证码、`L-100514`..`L-100517` 或登录提交非 302 时立即抛错中止，零重试。
    """
    base = isc_base.rstrip("/")
    service = str(verify_service or "").strip()
    user = str(username or "").strip()
    pwd = str(password or "")
    if not base or not service:
        raise CasDirectError("未配置 DSH_ISC_BASE 或 DSH_ISC_VERIFY_SERVICE", retryable=False)
    if not user or not pwd:
        raise CasDirectError("请输入 ISC 域账号与登录口令", retryable=False)

    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(jar),
        _NoRedirectHandler(),
    )
    origin = _origin_of(base)
    login_url = build_cas_login_url(base, service)
    ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) dsh-web-intranet/1.0"

    try:
        # Step 1: GET /isc_sso/login?service=...
        s1, _h1, html1 = _http_call(
            opener,
            login_url,
            method="GET",
            headers={"User-Agent": ua, "Accept-Encoding": "gzip"},
            timeout=timeout,
        )
        if s1 == 500 or "未认证授权的服务" in html1:
            raise CasDirectError(
                "所配置的 DSH_ISC_VERIFY_SERVICE 未在 ISC 白名单中（HTTP 500 未认证授权的服务）",
                code="UNREGISTERED_SERVICE",
                retryable=False,
            )
        if s1 != 200:
            raise CasDirectError(f"无法获取 ISC 登录页（HTTP {s1}）", retryable=False)

        fields = extract_cas_login_fields(html1)
        if fields["has_captcha"]:
            raise CasDirectError(
                "ISC 登录已触发图形验证码（picture_code），请前往内网门户登录后再试",
                code="CAPTCHA_REQUIRED",
                retryable=False,
            )
        pubkey = fields["encryptKey"]
        if not pubkey:
            raise CasDirectError("ISC 登录页未返回 SM2 公钥（encryptKey）", retryable=False)

        post_common_headers = {
            "User-Agent": ua,
            "Origin": origin,
            "Referer": login_url,
            "Accept": "application/json, text/plain, */*",
            "Accept-Encoding": "gzip",
        }

        # Step 2: POST /isc_sso/preLoginValidate/check
        rt2, nonce2, sign2 = make_anti_replay()
        qs2 = urllib.parse.urlencode({"requestTime": rt2, "nonce": nonce2, "sign": sign2})
        body2 = json.dumps(
            {
                "loginAccount": encrypt_isc_field(user, pubkey),
                "password": encrypt_isc_field(pwd, pubkey),
                "typeMode": "",
                "authMode": "",
                "redirectUri": fields["theRedirectUri"],
            },
            ensure_ascii=False,
        ).encode("utf-8")
        s2, _h2, resp2 = _http_call(
            opener,
            f"{base}/isc_sso/preLoginValidate/check?{qs2}",
            method="POST",
            data=body2,
            headers={**post_common_headers, "Content-Type": "application/json;charset=UTF-8"},
            timeout=timeout,
        )
        if s2 != 200:
            raise CasDirectError(f"ISC 账号预检请求失败（HTTP {s2}）", retryable=False)
        _check_prelogin_json(resp2, "preLoginValidate/check")

        # Step 3: POST /isc_sso/preLogin/check
        rt3, nonce3, sign3 = make_anti_replay()
        qs3 = urllib.parse.urlencode({"requestTime": rt3, "nonce": nonce3, "sign": sign3})
        enc_pwd_submit = encrypt_isc_field(pwd, pubkey)
        form_fields: dict[str, str] = {
            "appId": fields["appId"],
            "authMode": "ACCOUNT_PASSWORD",
            "username": urllib.parse.quote(user, safe=""),
            "password": enc_pwd_submit,
            "captchaPattern": "popup",
            "execution": fields["execution"],
            "_eventId": "submit",
            "messageCode": "",
            "requestTime": rt3,
            "nonce": nonce3,
            "sign": sign3,
        }
        pre_payload3 = {**form_fields, "redirectUri": fields["theRedirectUri"]}
        s3, _h3, resp3 = _http_call(
            opener,
            f"{base}/isc_sso/preLogin/check?{qs3}",
            method="POST",
            data=json.dumps(pre_payload3, ensure_ascii=False).encode("utf-8"),
            headers={**post_common_headers, "Content-Type": "application/json;charset=UTF-8"},
            timeout=timeout,
        )
        if s3 != 200:
            raise CasDirectError(f"ISC 登录预检请求失败（HTTP {s3}）", retryable=False)
        j3 = _check_prelogin_json(resp3, "preLogin/check")
        data3 = j3.get("data") if isinstance(j3.get("data"), dict) else {}
        user_ticket = str(data3.get("userTicket") or "").strip()
        if user_ticket:
            form_fields["userTicket"] = user_ticket

        # Step 4: POST /isc_sso/login?service=... (禁止自动跟随 302)
        rt4, nonce4, sign4 = make_anti_replay()
        form_fields["requestTime"] = rt4
        form_fields["nonce"] = nonce4
        form_fields["sign"] = sign4
        encoded_form = urllib.parse.urlencode(form_fields).encode("utf-8")
        s4, h4, resp4 = _http_call(
            opener,
            login_url,
            method="POST",
            data=encoded_form,
            headers={
                **post_common_headers,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            timeout=timeout,
        )
        if s4 not in (301, 302, 303, 307):
            if _PICTURE_CODE_RE.search(resp4):
                raise CasDirectError(
                    "ISC 登录触发图形验证码，请前往内网门户处理后再试",
                    code="CAPTCHA_REQUIRED",
                    retryable=False,
                )
            raise CasDirectError(
                "ISC 账号或口令验证未通过（已立即中止，请核对后再试，避免连续重试触发锁号）",
                code="INVALID_CREDENTIALS",
                retryable=False,
            )
        ticket = _extract_ticket_from_location(h4.get("location", ""))
        if not ticket:
            raise CasDirectError("ISC 重定向未返回有效票据（ST），已中止", retryable=False)

        # Step 5: GET /isc_sso/p3/serviceValidate?ticket=<ST>&service=<verify_service>&format=XML
        try:
            return validate_cas_ticket_sync(base, ticket, service, timeout=timeout)
        except CasValidationError as exc:
            raise CasDirectError(str(exc), code=exc.code, retryable=False) from exc
    finally:
        # 显式清空内存 CookieJar（不保留任何 TGC / SESSION）
        jar.clear()
