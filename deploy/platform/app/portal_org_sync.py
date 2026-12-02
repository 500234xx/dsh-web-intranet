"""重庆内网统一门户通讯录组织树与人员只读同步模块（纯标准库，自包含，适配 platform 容器与 Windows CLI）。

严格遵循 docs/adr/0007-isc-cas-real-integration.md 附注真机逆向实测结论：
1. 组织树展开：`POST {portal_base}/up//apps/rest/address/getTreeNode?_={ts}`（保留原样 `//`），
   `Content-Type: application/x-www-form-urlencoded`、`X-Requested-With: XMLHttpRequest`，body `id=<父节点id>`；
   空 body 返回公司根（如 `506SCQDL 国网重庆市电力公司`）。
2. 人员分页：`GET {portal_base}/up//apps/rest/address/queryUserByOrgid?orgId={oid}&pageNo={p}&pageSize={n}`，
   必带 `X-Requested-With: XMLHttpRequest`；**绝不调用 `extendInfo` 逐人敏感列接口**。
3. 两大实测避坑铁律：
   - 陷阱①：返回节点 `pId` 为显示码前缀而非上级真实 `id`，重建组织树**必须锚定 BFS 展开父节点 `id`**，严禁轻信 `pId`；
   - 陷阱②：接口存在间歇性 `HTTP 400 无效的请求！` 抖动，必须做 `>= 3` 次指数退避重试，持续 400 才判定为越权裁剪边界并优雅跳过。
4. 权限范围与共存原则：
   - 普通域账号在门户通讯录可见集默认按服务端数据权限裁剪为「信通公司 + 项目厂商」子树；本模块默认过滤「项目厂商」并完整拉取信通分公司各级部门/中心/班组与人员；
   - 写入采用标准 `syncBizOrganization` + `syncUser` 幂等按 ID Upsert，**绝不清删其他单位手动维护或 Excel 导入的组织与人员**。
5. 安全红线：
   - 账号口令与门户 `JSESSIONID` 仅在单次同步栈帧内存瞬时存在，用完立即 `jar.clear()` 销毁，绝不落库、绝不打日志。
"""

from __future__ import annotations

import gzip
import hashlib
import http.cookiejar
import json
import os
import re
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import deque
from datetime import datetime, timezone
from typing import Any

DEFAULT_ISC_BASE = "http://cas.cq.sgcc.com.cn"
DEFAULT_PORTAL_BASE = "http://portalnew.cq.sgcc.com.cn"
DEFAULT_PORTAL_ENTRY = "/up/pweb/desktop/index"
DEFAULT_EXCLUDE_KEYWORDS = ("项目厂商", "外部厂商", "外包厂商")
_COMPANY_SUFFIXES = ("公司", "分公司", "供电局", "电科院", "研究院", "电建集团", "总部", "本部")
_LEVEL_TYPES = ("省公司", "直属单位", "部门", "班组")
_SENSITIVE_KEY_WORDS = ("password", "pwd", "mobile", "phone", "tel", "idcard", "sfz", "cookie", "token", "secret")

# ---- 自包含极简 SM3 + Dave-Shapiro RSA（确保 platform 容器内独立运行，零跨目录依赖） ----

_M32 = 0xFFFFFFFF
_SM3_IV = (
    0x7380166F, 0x4914B2B9, 0x172442D7, 0xDA8A0600,
    0xA96F30BC, 0x163138AA, 0xE38DEE4D, 0xB0FB0E4E,
)
_RCHARS = "ABCDEFGHJKMNPQRSTWXYZabcdefhijkmnprstwxyz2345678"

_APP_ID_RE = re.compile(r'name=["\']appId["\'][^>]*value=["\']([^"\']+)["\']', re.I)
_APP_ID_REV_RE = re.compile(r'value=["\']([^"\']+)["\'][^>]*name=["\']appId["\']', re.I)
_EXECUTION_RE = re.compile(r'name=["\']execution["\'][^>]*value=["\']([^"\']*)["\']', re.I)
_EXECUTION_REV_RE = re.compile(r'value=["\']([^"\']*)["\'][^>]*name=["\']execution["\']', re.I)
_ENCRYPT_KEY_RE = re.compile(r'encryptKey\s*:\s*["\']([0-9a-fA-F]{120,600}(?:#[0-9a-fA-F]{2,16})?)["\']')
_AUTH_MODE_RE = re.compile(r'(?:id|name)=["\']apAuthMode["\'][^>]*value=["\']([^"\']*)["\']', re.I)
_CAPTCHA_PATTERN_RE = re.compile(r'name=["\']captchaPattern["\'][^>]*value=["\']([^"\']*)["\']', re.I)
_PICTURE_CODE_RE = re.compile(r'id=["\']picture_code["\']', re.I)
_CAPTCHA_POPUP_RE = re.compile(r'id=["\']captcha_popup["\'][^>]*value=["\']([^"\']*)["\']', re.I)
_ASCII_LOGIN_RE = re.compile(r"^[A-Za-z0-9._@-]{2,80}$")


class PortalSyncError(RuntimeError):
    """门户通讯录同步失败（绝不携带口令或 Cookie 原文）。"""

    def __init__(self, message: str, *, code: str = ""):
        super().__init__(message)
        self.code = code


def _rotl32(x: int, n: int) -> int:
    n &= 31
    return x & _M32 if n == 0 else ((x << n) | (x >> (32 - n))) & _M32


def _sm3_hex(data: bytes | str) -> str:
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    bit_len = len(raw) * 8
    pad_zeros = (56 - (len(raw) + 1) % 64) % 64
    padded = raw + b"\x80" + (b"\x00" * pad_zeros) + struct.pack(">Q", bit_len)
    v = list(_SM3_IV)
    for offset in range(0, len(padded), 64):
        w = list(struct.unpack(">16I", padded[offset : offset + 64]))
        for j in range(16, 68):
            x = w[j - 16] ^ w[j - 9] ^ _rotl32(w[j - 3], 15)
            p1 = x ^ _rotl32(x, 15) ^ _rotl32(x, 23)
            w.append(p1 ^ _rotl32(w[j - 13], 7) ^ w[j - 6])
        w1 = [w[j] ^ w[j + 4] for j in range(64)]
        a, b, c, d, e, f, g, h = v
        for j in range(64):
            t_j = 0x79CC4519 if j < 16 else 0x7A879D8A
            ss1 = _rotl32((_rotl32(a, 12) + e + _rotl32(t_j, j % 32)) & _M32, 7)
            ss2 = ss1 ^ _rotl32(a, 12)
            ff = (a ^ b ^ c) if j < 16 else ((a & b) | (a & c) | (b & c))
            gg = (e ^ f ^ g) if j < 16 else ((e & f) | ((~e & _M32) & g))
            tt1 = (ff + d + ss2 + w1[j]) & _M32
            tt2 = (gg + h + ss1 + w[j]) & _M32
            d, c, b, a = c, _rotl32(b, 9), a, tt1
            h, g, f = g, _rotl32(f, 19), e
            e = tt2 ^ _rotl32(tt2, 9) ^ _rotl32(tt2, 17)
        for idx, val in enumerate((a, b, c, d, e, f, g, h)):
            v[idx] ^= val
    return struct.pack(">8I", *v).hex()


def _rsa_encrypt_isc_password(modulus_hex: str, exponent_hex: str, password: str) -> str:
    n = int(modulus_hex, 16)
    e = int(exponent_hex or "010001", 16)
    high_idx = (n.bit_length() + 15) // 16 - 1
    chunk = 2 * high_idx
    if chunk <= 0:
        raise PortalSyncError("ISC 登录页 RSA 公钥模数异常")
    rnd = "".join(_RCHARS[b % len(_RCHARS)] for b in os.urandom(8))
    envelope = hashlib.md5(password.encode("utf-8")).hexdigest() + rnd + password
    arr = [ord(ch) for ch in envelope]
    if any(v > 255 for v in arr):
        raise PortalSyncError("ISC 登录口令包含非 ASCII 字符，无法按 RSA 规则封装")
    while len(arr) % chunk != 0:
        arr.append(0)
    blocks: list[str] = []
    for start in range(0, len(arr), chunk):
        blk = int.from_bytes(bytes(arr[start : start + chunk]), "little")
        enc = pow(blk, e, n)
        digits = (enc.bit_length() + 15) // 16
        blocks.append(format(enc, "x").rjust(digits * 4, "0"))
    return " ".join(blocks)


def _decode_body(raw: bytes, headers: Any) -> str:
    enc = str(headers.get("Content-Encoding", "") or "").lower() if headers is not None else ""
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


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _http_raw(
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
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return int(resp.status), hdrs, _decode_body(resp.read(), resp.headers)
    except urllib.error.HTTPError as exc:
        raw = b""
        try:
            raw = exc.read()
        except Exception:
            pass
        hdrs = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        return int(exc.code), hdrs, _decode_body(raw, exc.headers)
    except urllib.error.URLError as exc:
        raise PortalSyncError(f"无法连接内网服务：{exc.reason}") from exc


def _normalize_cookie_header(raw_cookie: str) -> str:
    s = str(raw_cookie or "").strip()
    if not s:
        return ""
    if s.lower().startswith("cookie:"):
        s = s.split(":", 1)[1].strip()
    if "=" not in s:
        return f"JSESSIONID={s}"
    return s


def _acquire_portal_cookie_jar_via_cas(
    *,
    isc_base: str,
    portal_base: str,
    username: str,
    password: str,
    portal_entry: str = DEFAULT_PORTAL_ENTRY,
    timeout: float = 12.0,
) -> http.cookiejar.CookieJar:
    """用一次性内存 CAS fm1 RSA 登录换取内网门户瞬时 JSESSIONID CookieJar（绝不落盘）。"""
    isc = isc_base.rstrip("/")
    portal = portal_base.rstrip("/")
    service_url = (
        portal_entry
        if portal_entry.startswith(("http://", "https://"))
        else f"{portal}/{portal_entry.lstrip('/')}"
    )
    jar = http.cookiejar.CookieJar()
    no_redir = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(jar), _NoRedirect())
    follow_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(jar))
    ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) dsh-web-intranet/1.0"

    login_url = f"{isc}/isc_sso/login?service={urllib.parse.quote(service_url, safe='')}"
    s1, _h1, html1 = _http_raw(
        no_redir, login_url, method="GET", headers={"User-Agent": ua, "Accept-Encoding": "gzip"}, timeout=timeout
    )
    if s1 == 500 or "未认证授权的服务" in html1:
        raise PortalSyncError("门户入口未在 ISC CAS 白名单内（HTTP 500）", code="UNREGISTERED_SERVICE")
    if s1 != 200:
        raise PortalSyncError(f"获取 ISC 登录页失败（HTTP {s1}）")

    m_pop = _CAPTCHA_POPUP_RE.search(html1)
    pop_active = bool(m_pop and m_pop.group(1).strip().lower() not in ("", "0", "false"))
    if _PICTURE_CODE_RE.search(html1) or pop_active:
        raise PortalSyncError("ISC 登录已触发人机验证码，请改用门户浏览器 JSESSIONID 同步", code="CAPTCHA_REQUIRED")

    m_key = _ENCRYPT_KEY_RE.search(html1)
    if not m_key:
        raise PortalSyncError("ISC 登录页未提取到 encryptKey")
    enc_key = m_key.group(1).strip()
    if "#" not in enc_key:
        raise PortalSyncError("当前 ISC 登录页非 RSA 模数格式，请改用门户 Cookie 同步")
    mod_hex, _, exp_hex = enc_key.partition("#")

    m_app = _APP_ID_RE.search(html1) or _APP_ID_REV_RE.search(html1)
    m_exec = _EXECUTION_RE.search(html1) or _EXECUTION_REV_RE.search(html1)
    m_auth = _AUTH_MODE_RE.search(html1)
    m_cap = _CAPTCHA_PATTERN_RE.search(html1)

    req_time = str(int(time.time() * 1000))
    nonce = uuid.uuid4().hex
    sign = _sm3_hex(f"{req_time},{nonce}")
    isc_origin = f"{urllib.parse.urlsplit(isc).scheme}://{urllib.parse.urlsplit(isc).netloc}"

    form_fields = {
        "appId": (m_app.group(1).strip() if m_app else ""),
        "authMode": ((m_auth.group(1).strip() if m_auth else "") or "ACCOUNT_PASSWORD"),
        "username": urllib.parse.quote(username.strip(), safe="!~*'()"),
        "password": _rsa_encrypt_isc_password(mod_hex, exp_hex or "010001", password),
        "captchaPattern": ((m_cap.group(1).strip() if m_cap else "") or "embed"),
        "execution": ((m_exec.group(1).strip() if m_exec else "") or "e1s1"),
        "_eventId": "submit",
        "messageCode": "",
        "requestTime": req_time,
        "nonce": nonce,
        "sign": sign,
    }
    s2, h2, body2 = _http_raw(
        no_redir,
        login_url,
        method="POST",
        data=urllib.parse.urlencode(form_fields).encode("utf-8"),
        headers={
            "User-Agent": ua,
            "Origin": isc_origin,
            "Referer": login_url,
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept-Encoding": "gzip",
        },
        timeout=timeout,
    )
    if s2 not in (301, 302, 303, 307):
        for rcode in ("L-100514", "L-100515", "L-100516", "L-100517"):
            if rcode in body2:
                raise PortalSyncError(f"ISC 触发风控码 {rcode}，已立即中止", code=rcode)
        raise PortalSyncError("ISC 域账号或口令验证未通过（已中止，请核对后重试）", code="INVALID_CREDENTIALS")

    loc = h2.get("location", "")
    if not loc or "ticket=" not in loc:
        raise PortalSyncError("ISC 登录成功但未回跳门户票据 URL")

    # 跟随一次带 ST 票据的门户入口，换取门户 JSESSIONID
    s3, _h3, _b3 = _http_raw(
        follow_opener,
        loc,
        method="GET",
        headers={"User-Agent": ua, "Accept-Encoding": "gzip"},
        timeout=timeout,
    )
    if s3 >= 400:
        raise PortalSyncError(f"门户接收 CAS 票据失败（HTTP {s3}）")
    return jar


def _extract_list(payload: Any) -> tuple[list[dict[str, Any]], int | None]:
    """兼容多种门户 REST JSON 列表封装（裸数组、{data:[...]}、{data:{list|rows|records,total}}）。"""
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)], None
    if not isinstance(payload, dict):
        return [], None
    total: int | None = None
    for tk in ("total", "totalCount", "recordsTotal", "count"):
        tv = payload.get(tk)
        if isinstance(tv, int):
            total = tv
            break
        if isinstance(tv, str) and tv.isdigit():
            total = int(tv)
            break
    for lk in ("list", "rows", "records", "nodes", "items", "result"):
        val = payload.get(lk)
        if isinstance(val, list):
            return [x for x in val if isinstance(x, dict)], total
    data = payload.get("data")
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)], total
    if isinstance(data, dict):
        sub_list, sub_total = _extract_list(data)
        return sub_list, (sub_total if sub_total is not None else total)
    return [], total


def _first_str(rec: dict[str, Any], keys: tuple[str, ...], max_len: int = 200) -> str:
    for k in keys:
        v = rec.get(k)
        if v is not None and str(v).strip():
            return str(v).strip()[:max_len]
    return ""


def _is_truthy_parent(rec: dict[str, Any]) -> bool:
    for k in ("isParent", "hasChild", "hasChildren", "hasSub"):
        if k in rec and rec[k] is not None:
            v = rec[k]
            if isinstance(v, bool):
                return v
            s = str(v).strip().lower()
            if s in ("false", "0", "no", "n"):
                return False
            if s in ("true", "1", "yes", "y"):
                return True
    # 若字段缺失，宁可尝试展开一次也不遗漏下级部门
    return True


def _infer_catlog_and_type(name: str, depth: int) -> tuple[str, str]:
    if depth <= 1 or (depth == 2 and name.endswith(_COMPANY_SUFFIXES)):
        cat = "1"
    else:
        cat = "2"
    typ = _LEVEL_TYPES[min(max(depth - 1, 0), len(_LEVEL_TYPES) - 1)]
    return cat, typ


def _sanitize_key_names(rec: dict[str, Any]) -> list[str]:
    out = []
    for k in sorted(rec.keys()):
        low = str(k).lower()
        if any(w in low for w in _SENSITIVE_KEY_WORDS):
            continue
        out.append(str(k))
    return out


def fetch_portal_org_tree_and_users(
    *,
    portal_base: str = "",
    isc_base: str = "",
    portal_cookie: str = "",
    username: str = "",
    password: str = "",
    portal_entry: str = DEFAULT_PORTAL_ENTRY,
    include_vendors: bool = False,
    fetch_users: bool = True,
    max_depth: int = 6,
    page_size: int = 100,
    retry_delays: tuple[float, ...] = (0.3, 0.8, 1.8),
    timeout: float = 12.0,
    update_date: str = "",
) -> dict[str, Any]:
    """从内网门户通讯录只读拉取当前账号权限可见的组织树（默认信通分公司，过滤项目厂商）与人员名录。

    返回标准 `syncBizOrganization` + `syncUser` 载荷及统计信息：
    `{"orgs": [...], "users": [...], "stats": {...}}`
    """
    portal = (portal_base or os.environ.get("DSH_PORTAL_BASE") or DEFAULT_PORTAL_BASE).rstrip("/")
    isc = (isc_base or os.environ.get("DSH_ISC_BASE") or DEFAULT_ISC_BASE).rstrip("/")
    cookie_hdr = _normalize_cookie_header(portal_cookie)

    jar: http.cookiejar.CookieJar | None = None
    try:
        if cookie_hdr:
            jar = http.cookiejar.CookieJar()
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(jar), _NoRedirect())
        elif username.strip() and password:
            jar = _acquire_portal_cookie_jar_via_cas(
                isc_base=isc,
                portal_base=portal,
                username=username.strip(),
                password=password,
                portal_entry=portal_entry,
                timeout=timeout,
            )
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(jar), _NoRedirect())
        else:
            raise PortalSyncError("请提供门户 Cookie（JSESSIONID）或 ISC 域账号与口令")

        base_headers: dict[str, str] = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) dsh-web-intranet/1.0",
            "X-Requested-With": "XMLHttpRequest",
            "Origin": portal,
            "Referer": f"{portal}{portal_entry}",
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Accept-Encoding": "gzip",
        }
        if cookie_hdr:
            base_headers["Cookie"] = cookie_hdr

        retried_400 = 0
        skipped_branches: list[dict[str, str]] = []

        def _call_with_retry(
            url: str,
            *,
            method: str,
            body: bytes | None = None,
            extra_headers: dict[str, str] | None = None,
        ) -> tuple[int, Any]:
            nonlocal retried_400
            hdrs = {**base_headers, **(extra_headers or {})}
            attempts = len(retry_delays) + 1
            last_status = 0
            last_text = ""
            for idx in range(attempts):
                status, _rh, text_body = _http_raw(
                    opener, url, method=method, data=body, headers=hdrs, timeout=timeout
                )
                last_status, last_text = status, text_body
                if status in (301, 302, 303, 307):
                    raise PortalSyncError(
                        "门户会话已失效（被重定向至登录页），请刷新 JSESSIONID 或改用 ISC 账号密码同步",
                        code="SESSION_EXPIRED",
                    )
                if status == 200:
                    try:
                        return 200, json.loads(text_body or "[]")
                    except ValueError:
                        # 部分门户在会话失效时返回 200 HTML 登录页
                        if "<html" in text_body.lower() and ("isc_sso" in text_body.lower() or "login" in text_body.lower()):
                            raise PortalSyncError(
                                "门户返回登录页而非通讯录 JSON，会话已失效",
                                code="SESSION_EXPIRED",
                            ) from None
                        return 200, []
                if status in (400, 429, 500, 502, 503, 504) and idx < len(retry_delays):
                    if status == 400:
                        retried_400 += 1
                    delay = retry_delays[idx]
                    if delay > 0:
                        time.sleep(delay)
                    continue
                break
            return last_status, last_text

        # ---- 1. BFS 展开组织树（严格锚定 BFS 展开父节点 id，不信返回 pId） ----
        ts_str = update_date or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        tree_endpoint = f"{portal}/up//apps/rest/address/getTreeNode"

        def _fetch_children(parent_id: str) -> tuple[int, list[dict[str, Any]]]:
            url = f"{tree_endpoint}?_={int(time.time() * 1000)}"
            body = urllib.parse.urlencode({"id": parent_id}).encode("utf-8") if parent_id else b""
            status, parsed = _call_with_retry(
                url,
                method="POST",
                body=body,
                extra_headers={"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"},
            )
            if status != 200:
                return status, []
            items, _tot = _extract_list(parsed)
            return 200, items

        root_status, root_nodes = _fetch_children("")
        if root_status != 200 or not root_nodes:
            raise PortalSyncError(
                f"无法拉取门户通讯录根节点（HTTP {root_status}），请检查网络连通性与门户会话"
            )

        orgs_by_id: dict[str, dict[str, Any]] = {}
        queue: deque[tuple[str, int, str]] = deque()
        expanded_parents: set[str] = set()
        sort_counter = 1

        def _should_exclude(name: str) -> bool:
            if include_vendors:
                return False
            return any(kw in name for kw in DEFAULT_EXCLUDE_KEYWORDS)

        def _register_node(node: dict[str, Any], parent_id: str, depth: int) -> str:
            nonlocal sort_counter
            oid = _first_str(node, ("id", "orgId", "bizorgId", "BIZORG_ID"), 100)
            oname = _first_str(node, ("name", "orgName", "bizorgName", "text", "label", "BIZORG_NAME"), 200)
            if not oid or not oname:
                return ""
            if _should_exclude(oname):
                return ""
            if oid in orgs_by_id:
                return oid
            cat, typ = _infer_catlog_and_type(oname, depth)
            orgs_by_id[oid] = {
                "BIZORG_ID": oid,
                "BIZORG_NAME": oname,
                "PARENT_BIZORG_ID": parent_id,  # 铁律：锚定 BFS 展开父节点 id，绝不用 node["pId"]
                "BIZORG_CATLOG": cat,
                "BIZORG_TYPE": _first_str(node, ("orgType", "type", "bizorgType"), 80) or typ,
                "BIZORG_CODE": _first_str(node, ("orgCode", "code", "bizorgCode"), 60),
                "SHORT_NAME": _first_str(node, ("shortName", "abbr"), 200) or oname,
                "SORT_NO": _first_str(node, ("sortNo", "sort", "orderNum", "dispOrder"), 40) or str(sort_counter),
                "BASE_ORG_CODE": _first_str(node, ("baseOrgCode", "baseOrgId", "pId"), 120),
                "BIZORG_DESC": _first_str(node, ("fullName", "orgFullName", "desc"), 250),
                "IS_DELETED": "0",
                "UPDATE_DATE": ts_str,
            }
            sort_counter += 1
            if depth < max_depth and _is_truthy_parent(node):
                queue.append((oid, depth, oname))
            return oid

        for rn in root_nodes:
            _register_node(rn, "", 1)

        while queue:
            cur_id, cur_depth, cur_name = queue.popleft()
            if cur_id in expanded_parents:
                continue
            expanded_parents.add(cur_id)
            st, children = _fetch_children(cur_id)
            if st != 200:
                skipped_branches.append({"id": cur_id, "name": cur_name, "status": str(st)})
                continue
            for ch in children:
                _register_node(ch, cur_id, cur_depth + 1)

        # ---- 2. 按可见组织分页拉取基础人员信息（严禁调 extendInfo 敏感列） ----
        users_by_login: dict[str, dict[str, Any]] = {}
        skipped_users_no_login = 0
        raw_user_keys_sample: list[str] = []

        if fetch_users:
            user_endpoint = f"{portal}/up//apps/rest/address/queryUserByOrgid"
            for oid, org_rec in orgs_by_id.items():
                # 跳过顶层省公司根直查（仅拉取分公司/部门/中心/班组，避免全司分页抖动）
                if not org_rec["PARENT_BIZORG_ID"] and len(orgs_by_id) > 1:
                    continue
                seen_page_sigs: set[tuple[str, ...]] = set()
                for page_no in range(1, 51):
                    qs = urllib.parse.urlencode({
                        "orgId": oid,
                        "pageNo": page_no,
                        "pageSize": page_size,
                        "_": int(time.time() * 1000),
                    })
                    st, parsed = _call_with_retry(f"{user_endpoint}?{qs}", method="GET")
                    if st != 200:
                        break
                    rows, total = _extract_list(parsed)
                    if not rows:
                        break
                    sig = tuple(
                        _first_str(r, ("iscAdCode", "loginName", "userId", "id", "name"), 60)
                        for r in rows[:5]
                    )
                    if sig in seen_page_sigs:
                        break
                    seen_page_sigs.add(sig)

                    for urow in rows:
                        if not raw_user_keys_sample:
                            raw_user_keys_sample = _sanitize_key_names(urow)
                        login = _first_str(
                            urow,
                            (
                                "iscAdCode",
                                "loginName",
                                "login_name",
                                "userCode",
                                "adCode",
                                "account",
                                "iscUserSourceId",
                                "userAccount",
                            ),
                            200,
                        )
                        if not login:
                            cand = _first_str(urow, ("userName", "username"), 200)
                            if cand and _ASCII_LOGIN_RE.match(cand):
                                login = cand
                        if not login:
                            skipped_users_no_login += 1
                            continue

                        real_name = _first_str(
                            urow,
                            ("realName", "real_name", "name", "displayName", "cnName", "userName"),
                            200,
                        ) or login
                        uid = _first_str(urow, ("iscUserId", "userId", "id", "USER_ID"), 100) or f"portal-{login}"
                        pos = _first_str(urow, ("postName", "positionName", "position", "gwName", "post"), 200)
                        duty = _first_str(urow, ("duty", "dutyName", "zwName", "title"), 100)
                        emp_no = _first_str(urow, ("employNo", "empNo", "employeeNo", "staffNo", "sapNo"), 60)
                        email = _first_str(urow, ("email", "mail"), 120)
                        job = _first_str(urow, ("job", "jobName", "major"), 120)

                        existing = users_by_login.get(login)
                        if existing is None:
                            users_by_login[login] = {
                                "USER_ID": uid,
                                "LOGIN_NAME": login,
                                "REAL_NAME": real_name,
                                "USER_STATUS": "1",
                                "BIZORG_ID": [oid],
                                "BASE_ORG_ID": _first_str(urow, ("baseOrgId", "orgId"), 100) or oid,
                                "POSITION_NAME": pos,
                                "POSITION_CODE": _first_str(urow, ("postCode", "positionCode"), 40),
                                "DUTY": duty,
                                "EMPLOY_NO": emp_no,
                                "EMAIL": email,
                                "MOBILE": "",  # 合规红线：不采集个人手机号敏感列
                                "JOB": job,
                                "IS_DELETED": "0",
                                "UPDATE_DATE": ts_str,
                            }
                        else:
                            if oid not in existing["BIZORG_ID"]:
                                existing["BIZORG_ID"].append(oid)
                            if not existing["POSITION_NAME"] and pos:
                                existing["POSITION_NAME"] = pos
                            if not existing["DUTY"] and duty:
                                existing["DUTY"] = duty
                            if not existing["EMPLOY_NO"] and emp_no:
                                existing["EMPLOY_NO"] = emp_no
                            if not existing["EMAIL"] and email:
                                existing["EMAIL"] = email

                    if len(rows) < page_size:
                        break
                    if total is not None and page_no * page_size >= total:
                        break

        users_out: list[dict[str, Any]] = []
        for u in users_by_login.values():
            oids = u["BIZORG_ID"]
            users_out.append({
                **u,
                "BIZORG_ID": oids if len(oids) > 1 else (oids[0] if oids else ""),
            })

        return {
            "orgs": list(orgs_by_id.values()),
            "users": users_out,
            "stats": {
                "orgs_count": len(orgs_by_id),
                "users_count": len(users_out),
                "skipped_branches_count": len(skipped_branches),
                "skipped_branches": skipped_branches[:20],
                "skipped_users_no_login": skipped_users_no_login,
                "retried_400_count": retried_400,
                "raw_user_keys_sample": raw_user_keys_sample,
            },
        }
    finally:
        password = ""
        portal_cookie = ""
        if jar is not None:
            jar.clear()
