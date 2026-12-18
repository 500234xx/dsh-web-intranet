"""重庆内网真实 ISC-SSO（Apereo CAS 3.0）纯协议与账号密码表单直连核心模块。

设计原则：
1. 纯 Python 标准库（零 Tornado / JupyterHub / 第三方依赖），同时供：
   - Hub 认证器（deploy/hub/isc_auth.py）运行路线 A（cas_sso）与路线 B（cas_direct）；
   - Windows 离线现场探针脚本（tools/isc_probe.py）与宿主机单元测试直接导入使用。
2. 前端上行加密复刻：路线 B 口令按登录页 `aostaritEncrypt` 规则加密（真实重庆 ISC 为 `isIE8=true`
   的 Dave-Shapiro RSA 分支，`encryptKey=<modulus>#<exponent>`；非 IE8 回退国密 SM2）。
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
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


def _load_hub_sibling(filename: str, mod_name: str):
    """按文件路径加载同目录模块，避免与仓内其他同名模块争抢 sys.modules。"""
    import sys

    cached = sys.modules.get(mod_name)
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location(mod_name, Path(__file__).with_name(filename))
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to locate deploy/hub/{filename}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


_sm_crypto = _load_hub_sibling("sm_crypto.py", "_dsh_hub_sm_crypto")
_rsa_isc = _load_hub_sibling("rsa_isc.py", "_dsh_hub_rsa_isc")
encrypt_isc_field = _sm_crypto.encrypt_isc_field
sm3_hex = _sm_crypto.sm3_hex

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
_ENCRYPT_KEY_RE = re.compile(r'encryptKey\s*:\s*["\']([0-9a-fA-F]{120,600}(?:#[0-9a-fA-F]{2,16})?)["\']')
_SM_PASS_RE = re.compile(r'smPass\s*:\s*(true|false)', re.I)
_IS_IE8_RE = re.compile(r'isIE8\s*:\s*(true|false)', re.I)
_AUTH_MODE_RE = re.compile(r'(?:id|name)=["\']apAuthMode["\'][^>]*value=["\']([^"\']*)["\']', re.I)
_CAPTCHA_PATTERN_RE = re.compile(r'name=["\']captchaPattern["\'][^>]*value=["\']([^"\']*)["\']', re.I)
_CAPTCHA_POPUP_RE = re.compile(r'id=["\']captcha_popup["\'][^>]*value=["\']([^"\']*)["\']', re.I)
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
    """路线 B（CAS 账号密码表单直连）登录中止错误（永不自动重试）。"""

    def __init__(self, message: str, *, code: str = "", retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class CasMfaRequiredError(CasDirectError):
    """路线 B 触发非常用 IP 短信二次认证（L-100514, sendSms=true），携带无密码临时断点等待人工收码。"""

    def __init__(
        self,
        message: str,
        *,
        tel: str = "",
        login_ip: str = "",
        pending_state: dict[str, Any] | None = None,
    ):
        super().__init__(message, code="L-100514", retryable=False)
        self.tel = tel
        self.login_ip = login_ip
        self.pending_state = pending_state or {}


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


def _cas_sso_base(isc_base: str) -> str:
    """规范化重庆 ISC CAS 根路径为单一 `/isc_sso` 前缀（兼容带或不带 `/isc_sso` 的 DSH_ISC_BASE）。"""
    clean = str(isc_base or "").strip().rstrip("/")
    if not clean:
        return ""
    return clean if clean.endswith("/isc_sso") else f"{clean}/isc_sso"


def build_cas_login_url(isc_public_base: str, service_url: str) -> str:
    sso_base = _cas_sso_base(isc_public_base)
    return f"{sso_base}/login?service={urllib.parse.quote(service_url, safe='')}"


def build_cas_validate_url(isc_base: str, ticket: str, service_url: str) -> str:
    sso_base = _cas_sso_base(isc_base)
    qs = urllib.parse.urlencode({"ticket": ticket, "service": service_url, "format": "XML"})
    return f"{sso_base}/p3/serviceValidate?{qs}"


def build_cas_logout_url(
    isc_public_base: str,
    target_url: str,
    *,
    param_name: str = "service",
) -> str:
    sso_base = _cas_sso_base(isc_public_base)
    pname = (param_name or "service").strip()
    if pname not in ("service", "redirect_uri"):
        pname = "service"
    return f"{sso_base}/logout?{pname}={urllib.parse.quote(target_url, safe='')}"


def extract_cas_login_fields(html_body: str) -> dict[str, Any]:
    """从重庆 ISC `/isc_sso/login` 登录页 HTML 提取表单必填字段、`aostaritEncrypt` 加密参数
    与验证码标识。`encryptKey` 兼容两种写法：
    - Dave-Shapiro RSA 分支：`<modulus hex>#<exponent hex>`（实测重庆内网 `isIE8=true` 采用）；
    - 国密分支：纯 SM2 公钥 hex。
    """
    text = str(html_body or "")
    picture_code = bool(_PICTURE_CODE_RE.search(text))

    m_app = _APP_ID_RE.search(text) or _APP_ID_REV_RE.search(text)
    m_exec = _EXECUTION_RE.search(text) or _EXECUTION_REV_RE.search(text)
    m_key = _ENCRYPT_KEY_RE.search(text)
    m_redir = _REDIRECT_URI_RE.search(text) or _REDIRECT_URI_REV_RE.search(text)
    m_sm = _SM_PASS_RE.search(text)
    m_ie8 = _IS_IE8_RE.search(text)
    m_auth = _AUTH_MODE_RE.search(text)
    m_cap_pat = _CAPTCHA_PATTERN_RE.search(text)
    m_popup = _CAPTCHA_POPUP_RE.search(text)

    encrypt_key = (m_key.group(1).strip() if m_key else "")
    sm_pass = (m_sm.group(1).lower() == "true") if m_sm else False
    is_ie8 = (m_ie8.group(1).lower() == "true") if m_ie8 else False
    # 行为/图形 captcha：图形码输入框存在，或滑块弹窗 captcha_popup 携带非零初始值
    captcha_popup_val = (m_popup.group(1).strip() if m_popup else "")
    has_captcha = picture_code or bool(captcha_popup_val and captcha_popup_val not in ("0", "false"))

    rsa_modulus, rsa_exponent = "", ""
    if "#" in encrypt_key:
        modulus_part, _, exponent_part = encrypt_key.partition("#")
        rsa_modulus, rsa_exponent = modulus_part, exponent_part

    return {
        "appId": (m_app.group(1).strip() if m_app else ""),
        "execution": (m_exec.group(1).strip() if m_exec else "e1s1") or "e1s1",
        "encryptKey": encrypt_key,
        "rsaModulus": rsa_modulus,
        "rsaExponent": rsa_exponent or "010001",
        "smPass": sm_pass,
        "isIE8": is_ie8,
        "authMode": ((m_auth.group(1).strip() if m_auth else "") or "ACCOUNT_PASSWORD"),
        "captchaPattern": ((m_cap_pat.group(1).strip() if m_cap_pat else "") or "embed"),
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
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise CasDirectError(
            "无法连接统一身份认证中心（网络超时或连接异常），请稍后重试",
            code="NETWORK_ERROR",
            retryable=False,
        ) from exc


def _replay_params() -> tuple[str, str, str]:
    """与ISC `replayAttackParam()` + `getUID()` + `aostarit sign` 语义一致的防重放三元组。

    `sign = SM3(requestTime + "," + nonce)`（与 `sm_crypto.make_anti_replay` 同源，实测取票链路已验证）。
    """
    request_time = str(int(time.time() * 1000))
    nonce = uuid.uuid4().hex
    sign = sm3_hex(f"{request_time},{nonce}")
    return request_time, nonce, sign


def _enc_uri_component(value: str) -> str:
    """等价 JS `encodeURIComponent`（比 `urllib.parse.quote` 多保留 `!*'()`）。"""
    return urllib.parse.quote(value, safe="!~*'()")


def _aostarit_encrypt(value: str, fields: dict[str, Any], *, force: bool = False) -> str:
    """复刻 `aostaritEncryptUtils.string.encrypt(value, force)`。

    - 无 `encryptKey` → 原文；
    - 仅当 `smPass=true` 或 `force=true` 才加密；
    - `isIE8=true` → Dave-Shapiro RSA：`md5(value)+random8+value` 喂 `RsaUtils`（`modulus#exponent`）；
    - 否则 → 国密 SM2：`SM2(SM3(value)+random8+value)`。
    """
    encrypt_key = fields.get("encryptKey") or ""
    if not encrypt_key:
        return value
    if not (fields.get("smPass") or force):
        return value
    if fields.get("isIE8"):
        modulus = fields.get("rsaModulus") or encrypt_key.partition("#")[0]
        return _rsa_isc.encrypt_isc_password(modulus, fields.get("rsaExponent") or "010001", value)
    return encrypt_isc_field(value, encrypt_key)


def _raise_direct_block(body_text: str) -> None:
    """非 302 响应按风控码 / 验证码 / 口令错误分类，一律零重试中止，异常文本绝不携带口令。"""
    low = str(body_text or "")
    for rcode, message in RISK_CODE_MESSAGES.items():
        if rcode in low:
            raise CasDirectError(message, code=rcode, retryable=False)
    m_popup = _CAPTCHA_POPUP_RE.search(low)
    popup_active = bool(
        m_popup and m_popup.group(1).strip().lower() not in ("", "0", "false")
    )
    if _PICTURE_CODE_RE.search(low) or popup_active:
        raise CasDirectError(
            "ISC 登录触发了行为/图形验证码，已立即中止，请前往统一门户人机验证后再试",
            code="CAPTCHA_REQUIRED",
            retryable=False,
        )
    raise CasDirectError(
        "ISC 账号或口令验证未通过（已立即中止，请核对后再试，避免连续重试触发锁号）",
        code="INVALID_CREDENTIALS",
        retryable=False,
    )


def validate_cas_ticket_sync(
    isc_base: str,
    ticket: str,
    service_url: str,
    *,
    timeout: float = 12.0,
) -> tuple[str, dict[str, Any]]:
    """同步执行 CAS 3.0 `p3/serviceValidate` 验票并脱敏（供路线 B 与 CLI 探针调用）。"""
    val_url = build_cas_validate_url(isc_base, ticket, service_url)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirectHandler())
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


def _replay_qs() -> str:
    ts, nonce, sign = _replay_params()
    return f"requestTime={ts}&nonce={nonce}&sign={sign}"


def _serialize_jar(jar: http.cookiejar.CookieJar) -> list[dict[str, str]]:
    return [
        {"name": c.name, "value": c.value, "domain": c.domain, "path": c.path}
        for c in jar
    ]


def _restore_jar(cookies: list[dict[str, str]]) -> http.cookiejar.CookieJar:
    jar = http.cookiejar.CookieJar()
    for it in cookies or []:
        dom = str(it.get("domain") or "")
        name = str(it.get("name") or "")
        if not dom or not name:
            continue
        jar.set_cookie(
            http.cookiejar.Cookie(
                version=0,
                name=name,
                value=str(it.get("value") or ""),
                port=None,
                port_specified=False,
                domain=dom,
                domain_specified=True,
                domain_initial_dot=dom.startswith("."),
                path=str(it.get("path") or "/"),
                path_specified=True,
                secure=False,
                expires=None,
                discard=True,
                comment=None,
                comment_url=None,
                rest={},
            )
        )
    return jar


def _submit_cas_direct_form(
    opener: urllib.request.OpenerDirector,
    *,
    base: str,
    service: str,
    login_url: str,
    fields: dict[str, Any],
    user: str,
    pwd: str,
    ua: str,
    timeout: float,
) -> tuple[str, dict[str, Any]]:
    """可选 preLogin/check 取 userTicket -> POST /isc_sso/login 签 ST -> p3/serviceValidate 验票脱敏。"""
    origin = _origin_of(base)
    request_time, nonce, sign = _replay_params()
    enc_user_form = _aostarit_encrypt(_enc_uri_component(user), fields, force=fields["smPass"])
    enc_pwd_form = _aostarit_encrypt(pwd, fields, force=True)
    form_fields: dict[str, str] = {
        "appId": fields["appId"],
        "authMode": fields["authMode"],
        "username": enc_user_form,
        "password": enc_pwd_form,
        "captchaPattern": fields["captchaPattern"],
        "execution": fields["execution"],
        "_eventId": "submit",
        "messageCode": "",
        "requestTime": request_time,
        "nonce": nonce,
        "sign": sign,
    }
    sso_base = _cas_sso_base(base)
    try:
        pre_login_body = dict(
            form_fields,
            redirectUri=fields.get("theRedirectUri") or service,
        )
        s_pl, _h_pl, r_pl = _http_call(
            opener,
            f"{sso_base}/preLogin/check?{_replay_qs()}",
            method="POST",
            data=json.dumps(pre_login_body).encode("utf-8"),
            headers={
                "User-Agent": ua,
                "Origin": origin,
                "Referer": login_url,
                "Content-Type": "application/json;charset=UTF-8",
                "Accept-Encoding": "gzip",
            },
            timeout=timeout,
        )
        if s_pl == 200 and r_pl.strip().startswith("{"):
            pl_data = (json.loads(r_pl) or {}).get("data")
            if isinstance(pl_data, dict) and pl_data.get("userTicket"):
                form_fields["userTicket"] = str(pl_data["userTicket"])
    except (CasDirectError, ValueError, OSError):
        pass

    encoded_form = urllib.parse.urlencode(form_fields).encode("utf-8")
    s3, h3, resp3 = _http_call(
        opener,
        login_url,
        method="POST",
        data=encoded_form,
        headers={
            "User-Agent": ua,
            "Origin": origin,
            "Referer": login_url,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept-Encoding": "gzip",
        },
        timeout=timeout,
    )
    if s3 not in (301, 302, 303, 307):
        _raise_direct_block(resp3)

    ticket = _extract_ticket_from_location(h3.get("location", ""))
    if not ticket:
        raise CasDirectError("ISC 重定向未返回有效票据（ST），已中止", retryable=False)

    try:
        return validate_cas_ticket_sync(base, ticket, service, timeout=timeout)
    except CasValidationError as exc:
        raise CasDirectError(str(exc), code=exc.code, retryable=False) from exc


def authenticate_cas_direct(
    isc_base: str,
    verify_service: str,
    username: str,
    password: str,
    *,
    timeout: float = 12.0,
) -> tuple[str, dict[str, Any]]:
    """路线 B：重庆 ISC（标准 Apereo CAS 3.0）账号密码表单直连，返回 `(username, scrubbed_profile)`。

    流程（实测 `cas.cq.sgcc.com.cn/isc_sso`）：
    1. `GET /isc_sso/login?service=...` 取登录页，解析 `aostaritEncrypt` 参数与 `fm1` 字段；
    2. `POST /isc_sso/preLoginValidate/check` 预检风控与非常用 IP 短信二次认证（`L-100514`）：
       - 服务端未实现该接口（404/405/非 JSON）时平滑直走表单提交；
       - `L-100514` 且 `sendSms=true` 时抛 `CasMfaRequiredError`（仅携无密码临时断点）；
       - `L-100514` 且 `sendSms=false` 时免短信直走表单提交；
       - `L-100515/516/517` 立即停手抛 `CasDirectError`；
    3. `POST /isc_sso/login`（禁止自动跟随 302）→ 从 `Location` 取 `ticket`；
    4. `GET /isc_sso/p3/serviceValidate` 本地同步验票并脱敏。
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
        urllib.request.ProxyHandler({}),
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
                "ISC 登录已触发人机验证码，请前往统一门户完成验证后再试",
                code="CAPTCHA_REQUIRED",
                retryable=False,
            )
        if not fields["encryptKey"]:
            raise CasDirectError("ISC 登录页未返回加密公钥（encryptKey）", retryable=False)

        # Step 1.5: POST /isc_sso/preLoginValidate/check（实测非常用 IP 短信二次认证 L-100514 检测入口）
        sso_base = _cas_sso_base(base)
        pre_payload = {
            "loginAccount": _aostarit_encrypt(user, fields, force=True),
            "password": _aostarit_encrypt(pwd, fields, force=True),
            "typeMode": "",
            "authMode": "",
            "redirectUri": fields.get("theRedirectUri") or service,
        }
        s_pre, _h_pre, r_pre = _http_call(
            opener,
            f"{sso_base}/preLoginValidate/check?{_replay_qs()}",
            method="POST",
            data=json.dumps(pre_payload).encode("utf-8"),
            headers={
                "User-Agent": ua,
                "Origin": origin,
                "Referer": login_url,
                "Content-Type": "application/json;charset=UTF-8",
                "Accept-Encoding": "gzip",
            },
            timeout=timeout,
        )
        if s_pre == 200 and r_pre.strip().startswith("{"):
            try:
                pre_obj = json.loads(r_pre)
            except ValueError:
                pre_obj = None
            if isinstance(pre_obj, dict):
                pre_code = str(pre_obj.get("code") or "")
                pre_msg = str(pre_obj.get("message") or "").strip()
                pre_data = pre_obj.get("data") if isinstance(pre_obj.get("data"), dict) else {}
                if pre_code in ("L-100515", "L-100516", "L-100517"):
                    raise CasDirectError(
                        RISK_CODE_MESSAGES.get(pre_code, f"ISC 风控拦截（{pre_code}）"),
                        code=pre_code,
                        retryable=False,
                    )
                if pre_code == "L-100514":
                    if pre_data.get("sendSms") and pre_data.get("modifyTicket"):
                        tel = str(pre_data.get("tel") or "")
                        login_ip = str(pre_data.get("loginIp") or "")
                        pending = {
                            "isc_base": base,
                            "verify_service": service,
                            "login_url": login_url,
                            "fields": fields,
                            "check_data": pre_data,
                            "cookies": _serialize_jar(jar),
                            "username": user,
                        }
                        raise CasMfaRequiredError(
                            f"当前为非常用 IP 登录，需完成短信二次认证（绑定手机：{tel or '已绑定手机'}）",
                            tel=tel,
                            login_ip=login_ip,
                            pending_state=pending,
                        )
                    if pre_data.get("sendSms") or pre_msg:
                        raise CasDirectError(
                            f"{RISK_CODE_MESSAGES['L-100514']}（{pre_msg or '缺少 modifyTicket'}）",
                            code="L-100514",
                            retryable=False,
                        )

        return _submit_cas_direct_form(
            opener,
            base=base,
            service=service,
            login_url=login_url,
            fields=fields,
            user=user,
            pwd=pwd,
            ua=ua,
            timeout=timeout,
        )
    finally:
        # 显式清空内存 CookieJar（不保留任何 TGC / SESSION）
        jar.clear()


def cas_direct_send_sms(pending_state: dict[str, Any], *, timeout: float = 12.0) -> dict[str, Any]:
    """路线 B 短信二次认证第 1 步：复用无密码临时断点向绑定手机发送短信验证码。"""
    base = str(pending_state.get("isc_base") or "").rstrip("/")
    login_url = str(pending_state.get("login_url") or "")
    fields = pending_state.get("fields") if isinstance(pending_state.get("fields"), dict) else {}
    cdata = pending_state.get("check_data") if isinstance(pending_state.get("check_data"), dict) else {}
    user = str(pending_state.get("username") or "").strip()
    if not base or not fields or not user:
        raise CasDirectError("短信二次认证会话无效，请重新提交登录", retryable=False)

    jar = _restore_jar(pending_state.get("cookies") or [])
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPCookieProcessor(jar),
        _NoRedirectHandler(),
    )
    origin = _origin_of(base)
    ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) dsh-web-intranet/1.0"
    sso_base = _cas_sso_base(base)
    try:
        body = {
            "loginAccount": _aostarit_encrypt(user, fields, force=True),
            "modifyTicket": _aostarit_encrypt(str(cdata.get("modifyTicket") or ""), fields, force=True),
        }
        st, _h, resp = _http_call(
            opener,
            f"{sso_base}/preLoginValidate/sendSms?{_replay_qs()}",
            method="POST",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "User-Agent": ua,
                "Origin": origin,
                "Referer": login_url,
                "Content-Type": "application/json;charset=UTF-8",
                "Accept-Encoding": "gzip",
            },
            timeout=timeout,
        )
        try:
            obj = json.loads(resp)
        except ValueError as exc:
            raise CasDirectError(f"发送短信接口返回非 JSON（HTTP {st}）", retryable=False) from exc
        code = str(obj.get("code") or "")
        msg = str(obj.get("message") or "")
        ok = code == "100001"
        pending_state["cookies"] = _serialize_jar(jar)
        return {
            "ok": ok,
            "code": code,
            "rate_limited": code == "L-100001",
            "message": msg or ("短信验证码已发送" if ok else "短信发送失败"),
            "tel": str(cdata.get("tel") or ""),
        }
    finally:
        jar.clear()


def cas_direct_verify_sms_and_login(
    pending_state: dict[str, Any],
    password: str,
    sms_code: str,
    *,
    timeout: float = 12.0,
) -> tuple[str, dict[str, Any]]:
    """路线 B 短信二次认证第 2 步：校验人工输入的短信验证码并复用同一 CAS 会话完成验票脱敏。"""
    base = str(pending_state.get("isc_base") or "").rstrip("/")
    service = str(pending_state.get("verify_service") or "").strip()
    login_url = str(pending_state.get("login_url") or "")
    fields = pending_state.get("fields") if isinstance(pending_state.get("fields"), dict) else {}
    cdata = pending_state.get("check_data") if isinstance(pending_state.get("check_data"), dict) else {}
    user = str(pending_state.get("username") or "").strip()
    pwd = str(password or "")
    clean_code = str(sms_code or "").strip()
    if not base or not service or not fields or not user:
        raise CasDirectError("短信二次认证会话已失效，请重新登录", retryable=False)
    if not pwd or not clean_code:
        raise CasDirectError("请输入短信验证码并确认登录口令", retryable=False)

    jar = _restore_jar(pending_state.get("cookies") or [])
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPCookieProcessor(jar),
        _NoRedirectHandler(),
    )
    origin = _origin_of(base)
    ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) dsh-web-intranet/1.0"
    sso_base = _cas_sso_base(base)
    try:
        body = {
            "loginAccount": _aostarit_encrypt(user, fields, force=True),
            "smsCode": _aostarit_encrypt(clean_code, fields, force=True),
            "modifyTicket": _aostarit_encrypt(str(cdata.get("modifyTicket") or ""), fields, force=True),
            "typeMode": "unchecked",
            "modifyIp": _aostarit_encrypt(str(cdata.get("loginIp") or ""), fields, force=True),
            "existIps": _aostarit_encrypt("", fields, force=True),
        }
        st, _h, resp = _http_call(
            opener,
            f"{sso_base}/preLoginValidate/validateSmsCode?{_replay_qs()}",
            method="POST",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "User-Agent": ua,
                "Origin": origin,
                "Referer": login_url,
                "Content-Type": "application/json;charset=UTF-8",
                "Accept-Encoding": "gzip",
            },
            timeout=timeout,
        )
        try:
            obj = json.loads(resp)
        except ValueError as exc:
            raise CasDirectError(f"短信校验接口返回非 JSON（HTTP {st}）", retryable=False) from exc
        code = str(obj.get("code") or "")
        msg = str(obj.get("message") or "")
        if code not in ("100001", "100002"):
            raise CasDirectError(
                msg or f"短信验证码校验未通过（{code or 'unknown'}），请核对验证码后重试",
                code="MFA_VERIFY_FAILED",
                retryable=False,
            )
        return _submit_cas_direct_form(
            opener,
            base=base,
            service=service,
            login_url=login_url,
            fields=fields,
            user=user,
            pwd=pwd,
            ua=ua,
            timeout=timeout,
        )
    finally:
        jar.clear()
