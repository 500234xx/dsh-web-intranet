"""sgcc_auth.py — 国网重庆 ISC 统一认证（CAS SM2/SM3）与亿邮 mailgw 级联会话管理。

共享状态目录（技能与工作台登录弹窗共用同一目录，容器内默认落工作空间隐藏目录）：
  优先级: SGCC_SSO_STATE_DIR > SGCC_MAIL_STATE_DIR > /home/dsh/工作空间/.sgcc-sso-state > <skill>/state
"""
from __future__ import annotations

import argparse
import base64
from getpass import getpass
import gzip
import http.cookiejar
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sm_crypto as sm  # noqa: E402

SSO = os.environ.get("SGCC_ISC_SSO_URL", "http://cas.cq.sgcc.com.cn/isc_sso").rstrip("/")
PORTAL_SVC = os.environ.get(
    "SGCC_PORTAL_SVC_URL",
    "http://portalnew.cq.sgcc.com.cn/up/pweb/desktop/index",
)
MAILSSO = os.environ.get(
    "SGCC_MAIL_SSO_URL",
    "http://portalnew.cq.sgcc.com.cn/up/task/rest/email/mailSso?optype=2",
)
MAILGW_HOST = os.environ.get("SGCC_MAILGW_HOST", "http://mailgw.sgcc.com.cn").rstrip("/")
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


def resolve_state_dir() -> Path:
    for env_k in ("SGCC_SSO_STATE_DIR", "SGCC_MAIL_STATE_DIR"):
        v = (os.environ.get(env_k) or "").strip()
        if v:
            return Path(v)
    ws_root = Path(os.environ.get("DSH_WORKSPACE_ROOT") or "/home/dsh/工作空间")
    if ws_root.is_dir():
        return ws_root / ".sgcc-sso-state"
    return Path(__file__).resolve().parent.parent / "state"


def _paths() -> tuple[Path, Path, Path, Path]:
    st = resolve_state_dir()
    return (
        st,
        st / "credentials.json",
        st / "mail_session.json",
        st / "sso_session.json",
    )


def get_mail_session_file() -> Path:
    st, _, mail_f, _ = _paths()
    if mail_f.exists():
        return mail_f
    legacy = st / "session.json"
    if legacy.exists():
        return legacy
    return mail_f


def _chmod_private(path: Path, mode: int) -> None:
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _write_private_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _chmod_private(path.parent, 0o700)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    _chmod_private(tmp, 0o600)
    os.replace(tmp, path)
    _chmod_private(path, 0o600)


class AuthError(RuntimeError):
    """认证失败、协议结构变更或被风控拦截。"""


class RiskBlockedError(AuthError):
    """命中 CAS 风控拦截（MFA/网段/验证码/锁号），严禁自动重试。"""


class NeedCredentials(AuthError):
    """未找到可用会话与凭据，需用户输入 ISC 域账号与密码。"""


def _log(msg: str) -> None:
    try:
        print(msg, file=sys.stderr, flush=True)
    except Exception:
        pass


def _parse_tgc_exp(cookies: list[dict]) -> tuple[int | None, str]:
    tgc_val = ""
    for c in cookies or []:
        if c.get("name") == "TGC" and c.get("value"):
            tgc_val = str(c["value"])
            break
    if not tgc_val or tgc_val.count(".") < 2:
        return None, ""
    try:
        seg = tgc_val.split(".")[1]
        pad = "=" * (-len(seg) % 4)
        payload = json.loads(base64.urlsafe_b64decode(seg + pad).decode("utf-8", "replace"))
        exp = int(payload.get("exp") or 0)
        if exp > 0:
            return exp, time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(exp))
    except Exception:
        pass
    return None, ""


def _read_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def read_credentials(
    cli_user: str | None = None,
    cli_pass: str | None = None,
) -> tuple[str, str]:
    env_u = (os.environ.get("SSU_USER") or "").strip()
    env_p = os.environ.get("SSU_PASS") or ""
    if cli_user and cli_pass:
        return cli_user.strip(), cli_pass
    if cli_user and env_p:
        return cli_user.strip(), env_p
    if env_u and env_p:
        return env_u, env_p
    _, cred_file, _, _ = _paths()
    d = _read_json(cred_file)
    if d and d.get("user") and d.get("pass"):
        return str(d["user"]).strip(), str(d["pass"])
    raise NeedCredentials(
        "当前尚未登录内网统一认证（ISC / 邮箱）。请点击输入框下方的「内网邮箱」按钮在安全弹窗中输入账号密码（密码不经过对话记录）。"
    )


def write_credentials(user: str, pwd: str) -> str:
    _, cred_file, _, _ = _paths()
    _write_private_json(
        cred_file,
        {
            "user": user.strip(),
            "pass": pwd,
            "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        },
    )
    return str(cred_file)


def clear_state(*, clear_credentials: bool = False) -> dict:
    st, cred_file, mail_file, sso_file = _paths()
    removed = []
    targets = [mail_file, st / "session.json", sso_file]
    if clear_credentials:
        targets.append(cred_file)
    for f in targets:
        if f.exists():
            try:
                f.unlink()
                removed.append(f.name)
            except OSError:
                pass
    return {"removed": removed, "cleared_credentials": clear_credentials}


def prompt_credentials(default_user: str = "") -> tuple[str, str]:
    """仅在真实交互终端下提示输入；容器非 TTY / Windows NUL / EOF 环境立即抛出 NeedCredentials 防止阻塞。"""
    if not sys.stdin or not sys.stdin.isatty() or os.environ.get("SGCC_NON_INTERACTIVE") == "1":
        raise NeedCredentials(
            "当前为非交互会话且未登录内网统一认证。请点击输入框下方「内网邮箱」按钮在安全弹窗中完成登录（密码不经过对话记录）。"
        )
    try:
        u = (
            input("  ISC 域账号(不带 @ 后缀，回车使用默认 %s): " % default_user).strip()
            if default_user
            else input("  ISC 域账号(不带 @ 后缀): ").strip()
        )
        if not u:
            raise NeedCredentials("用户未输入账号")
        p = getpass("  ISC 密码(输入不回显): ")
    except (EOFError, KeyboardInterrupt, OSError) as exc:
        raise NeedCredentials(
            "当前尚未登录内网统一认证（ISC / 邮箱）。请点击输入框下方的「内网邮箱」按钮在安全弹窗中输入账号密码（密码不经过对话记录）。"
        ) from exc
    if not p:
        raise NeedCredentials("用户未输入密码")
    return u, p


def _new_ctx():
    c = ssl.create_default_context()
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    return c


def _new_state():
    jar = http.cookiejar.CookieJar()
    ctx = _new_ctx()

    class _NoFollow(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    op = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(jar),
        urllib.request.HTTPSHandler(context=ctx),
        _NoFollow(),
    )
    op.addheaders = [
        ("User-Agent", UA),
        ("Accept", "*/*"),
        ("Accept-Language", "zh-CN,zh;q=0.9"),
    ]
    return jar, op


def _decode_body(raw: bytes, hdr) -> str:
    if hdr and (hdr.get("Content-Encoding") or "").lower() == "gzip":
        try:
            raw = gzip.decompress(raw)
        except OSError:
            pass
    for enc in ("utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _fetch(op, url, data=None, referer=None, ctype: str | None = None, timeout: int = 30):
    sp = urllib.parse.urlsplit(url)
    h = {}
    if referer:
        h["Referer"] = referer
    if data is not None:
        h["Origin"] = "%s://%s" % (sp.scheme, sp.netloc)
        if not referer:
            h["Referer"] = url
        if ctype:
            h["Content-Type"] = ctype
    req = urllib.request.Request(
        url,
        data=data,
        method=("POST" if data is not None else "GET"),
        headers=h,
    )
    try:
        r = op.open(req, timeout=timeout)
        return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()
    except urllib.error.URLError as e:
        raise AuthError("无法连接内网认证/邮箱服务（请核实内网连通性与平台联网白名单）: %s" % e.reason) from e


def _follow(op, url, max_hop: int = 12):
    st, hdr, body = 0, None, b""
    for _ in range(max_hop):
        st, hdr, body = _fetch(op, url)
        if st in (301, 302, 303, 307, 308):
            loc = hdr.get("Location") if hdr else None
            if loc:
                url = urllib.parse.urljoin(url, loc)
                continue
        return st, url, hdr, body
    return st, url, hdr, body


def _uuid4_hex() -> str:
    r = [secrets.choice("0123456789abcdef") for _ in range(32)]
    r[12], r[16] = "4", secrets.choice("89ab")
    return "".join(r)


def _replay_qs() -> str:
    ts = str(int(time.time() * 1000))
    n = _uuid4_hex()
    return "requestTime=%s&nonce=%s&sign=%s" % (ts, n, sm.sm3_hex(ts + "," + n))


def _jar_to_list(jar: http.cookiejar.CookieJar) -> list[dict]:
    return [
        {"name": c.name, "value": c.value, "domain": c.domain, "path": c.path}
        for c in jar
    ]


def _load_cookies_into_jar(jar: http.cookiejar.CookieJar, items: list[dict]) -> None:
    jar.clear()
    for it in items or []:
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


def _save_sso_session(jar: http.cookiejar.CookieJar, final_url: str) -> dict:
    _, _, _, sso_file = _paths()
    cookies = _jar_to_list(jar)
    exp, exp_str = _parse_tgc_exp(cookies)
    payload = {
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "cookies": cookies,
        "final_url": final_url,
        "tgc_exp": exp,
        "tgc_exp_str": exp_str,
    }
    _write_private_json(sso_file, payload)
    return payload


def _assert_cas_clear(code, body) -> None:
    msg = (body or {}).get("message") if isinstance(body, dict) else ""
    intercept = {
        "L-100514": "短信二次认证(SMS MFA)",
        "L-100515": "实名/账号状态拦截",
        "L-100516": "要求绑定手机号",
        "L-100517": "当前登录 IP 不在单位允许网段",
    }
    if code in intercept:
        raise RiskBlockedError("登录被风控拦截: %s — %s" % (intercept[code], msg or ""))


def _assert_cas_clear_code_from_html(st: int, hint_match) -> None:
    hint = hint_match.group(1) if hint_match else ""
    if any(k in hint for k in ("锁定", "验证码")):
        raise RiskBlockedError("CAS 登录被拦截(HTTP %d) %s — 禁止重试" % (st, hint))
    raise AuthError("账号或密码错误，或 CAS 未签发票据(HTTP %d) %s" % (st, hint))


def cas_login_portal(user: str, pwd: str, verbose: bool = True) -> dict:
    """SM2/SM3 加密表单登录 CAS -> 落门户拿 JSESSIONID + 跨系统 TGC。"""
    jar, op = _new_state()
    svc = PORTAL_SVC
    st, hdr, _ = _fetch(op, svc)
    if st in (301, 302, 303, 307, 308):
        loc = (hdr.get("Location") or "") if hdr else ""
        if "isc_sso/login" in loc:
            full = urllib.parse.urljoin(svc, loc)
            q = urllib.parse.parse_qs(urllib.parse.urlparse(full).query)
            svc = q.get("service", [svc])[0]
    login_url = "%s/login?service=%s" % (SSO, urllib.parse.quote(svc, safe=""))
    if verbose:
        _log("[1] 拉取 CAS 登录页")
    st, hdr, rb = _fetch(op, login_url)
    html = _decode_body(rb, hdr)
    if st != 200:
        raise AuthError("门户登录页返回 HTTP %d" % st)
    app_id = (re.search(r'name="appId"\s+value="([^"]+)"', html) or [None, ""])[1]
    execu = (re.search(r'name="execution"\s+value="([^"]*)"', html) or [None, "e1s1"])[1]
    enckey = (re.search(r'encryptKey:\s*"([0-9a-fA-F]+)"', html) or [None, ""])[1]
    red_uri = (re.search(r'id="theRedirectUri"\s+value="([^"]*)"', html) or [None, svc])[1]
    if not enckey:
        raise AuthError("登录页未解析到 encryptKey，页面结构可能已变更")
    if 'id="picture_code"' in html:
        raise RiskBlockedError("登录页触发图形验证码，已中止且禁止重试。")

    enc_u = sm.encrypt_field(user, enckey)
    enc_p = sm.encrypt_field(pwd, enckey)

    payload = {
        "loginAccount": enc_u,
        "password": enc_p,
        "typeMode": "",
        "authMode": "",
        "redirectUri": red_uri,
    }
    st, hdr, rb = _fetch(
        op,
        "%s/preLoginValidate/check?%s" % (SSO, _replay_qs()),
        json.dumps(payload).encode("utf-8"),
        referer=login_url,
        ctype="application/json;charset=UTF-8",
    )
    try:
        pre = json.loads(_decode_body(rb, hdr))
    except Exception as exc:
        raise AuthError("preLoginValidate 返回非 JSON (HTTP %d)" % st) from exc
    code = pre.get("code")
    if verbose:
        _log("[2] preLoginValidate -> %s" % code)
    _assert_cas_clear(code, pre)

    ts = str(int(time.time() * 1000))
    nonce = _uuid4_hex()
    user_ticket = None
    try:
        body2 = {
            "appId": app_id,
            "authMode": "ACCOUNT_PASSWORD",
            "username": user,
            "password": enc_p,
            "captchaPattern": "popup",
            "execution": execu,
            "_eventId": "submit",
            "messageCode": "",
            "requestTime": ts,
            "nonce": nonce,
            "sign": sm.sm3_hex(ts + "," + nonce),
            "redirectUri": red_uri,
        }
        _st2, hdr2, rb2 = _fetch(
            op,
            "%s/preLogin/check?%s" % (SSO, _replay_qs()),
            json.dumps(body2).encode("utf-8"),
            referer=login_url,
            ctype="application/json;charset=UTF-8",
        )
        pdata = (json.loads(_decode_body(rb2, hdr2)) or {}).get("data") or {}
        user_ticket = pdata.get("userTicket")
    except Exception:
        pass

    form = {
        "appId": app_id,
        "authMode": "ACCOUNT_PASSWORD",
        "username": urllib.parse.quote(user),
        "password": enc_p,
        "captchaPattern": "popup",
        "execution": execu,
        "_eventId": "submit",
        "messageCode": "",
        "requestTime": ts,
        "nonce": nonce,
        "sign": sm.sm3_hex(ts + "," + nonce),
    }
    if user_ticket:
        form["userTicket"] = str(user_ticket)
    data = urllib.parse.urlencode(form).encode("utf-8")
    st, hdr, rb = _fetch(
        op,
        login_url,
        data,
        referer=login_url,
        ctype="application/x-www-form-urlencoded",
    )
    loc = (hdr.get("Location") or "") if hdr else ""
    if not (st in (301, 302, 303, 307, 308) and "ticket=" in loc):
        hm = re.search(
            r"(用户名或密码错误|密码[^\n<]{0,12}错误|锁定|验证码)",
            _decode_body(rb, hdr),
        )
        _assert_cas_clear_code_from_html(st, hm)

    nxt = urllib.parse.urljoin(login_url, loc)
    st, fin_url, _, _ = _follow(op, nxt, max_hop=10)
    if verbose:
        _log("[3] CAS 登录成功，已落门户")
    sso_meta = _save_sso_session(jar, fin_url)
    return {
        "op": op,
        "jar": jar,
        "final_url": fin_url,
        "cookies": sso_meta["cookies"],
        "tgc_exp": sso_meta["tgc_exp"],
        "tgc_exp_str": sso_meta["tgc_exp_str"],
    }


def acquire_mailgw_session(state, verbose: bool = True) -> dict:
    """用已认证门户会话或 TGC 走 mailSso，落 mailgw 取 EMPHPSID + gZid + addr/display。"""
    op, jar = state
    mail_host_name = urllib.parse.urlparse(MAILGW_HOST).hostname or "mailgw.sgcc.com.cn"
    _fetch(op, MAILGW_HOST + "/", timeout=15)
    _st, url, hdr, body = _follow(op, MAILSSO, max_hop=12)
    body_u = _decode_body(body, hdr)
    if mail_host_name not in url:
        raise AuthError("mailSso 未跳转至邮箱网关，可能统一认证会话已过期")
    m = re.search(r'var\s+gZid\s*=\s*["\']([0-9a-fA-F]{20,64})["\']', body_u)
    if not m:
        raise AuthError("未在邮箱首页解析到 gZid（会话可能过期或页面结构变化）")
    zid = m.group(1)
    ck = "; ".join(
        f"{c.name}={c.value}"
        for c in jar
        if (c.domain or "").lstrip(".").endswith(mail_host_name)
    )
    if "EMPHPSID" not in ck:
        raise AuthError("mailSso 未写入 EMPHPSID 会话 Cookie")
    addr, display = None, None
    try:
        _st2, hdr2, rb2 = _fetch(
            op,
            f"{MAILGW_HOST}/user/?q=webim&zid={zid}",
            referer=f"{MAILGW_HOST}/user/?q=base",
        )
        j = json.loads(_decode_body(rb2, hdr2))
        if j.get("_login") == 1:
            d = j.get("data") or {}
            addr = d.get("real_email")
            ai = (d.get("sender_info") or {}).get("acct_info") or []
            if ai:
                display = ai[0].get("display")
    except Exception as e:
        if verbose:
            _log("  邮箱身份摘要读取失败(可忽略): %s" % e)
    return {
        "cookies": ck,
        "zid": zid,
        "addr": addr,
        "display": display,
        "maillist_url": url,
        "source": "api-login",
        "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def refresh_mail_from_sso(verbose: bool = True) -> dict | None:
    """尝试仅用 sso_session.json（门户 JSESSIONID 或 CAS TGC）免密刷新 mailgw 会话。"""
    _, _, mail_file, sso_file = _paths()
    sso_data = _read_json(sso_file)
    if not sso_data or not sso_data.get("cookies"):
        return None
    jar, op = _new_state()
    _load_cookies_into_jar(jar, sso_data.get("cookies") or [])
    try:
        sess = acquire_mailgw_session((op, jar), verbose=verbose)
        _save_sso_session(jar, sso_data.get("final_url") or PORTAL_SVC)
        _write_private_json(mail_file, sess)
        if verbose:
            _log("[OK] 已通过统一认证会话免密续签邮箱会话")
        return sess
    except AuthError:
        has_tgc = any(c.name == "TGC" and c.value for c in jar)
        if not has_tgc:
            return None
        try:
            _st, fin_url, _, _ = _follow(op, PORTAL_SVC, max_hop=10)
            if "isc_sso/login" in fin_url:
                return None
            _save_sso_session(jar, fin_url)
            sess = acquire_mailgw_session((op, jar), verbose=verbose)
            _write_private_json(mail_file, sess)
            if verbose:
                _log("[OK] 已通过跨系统 TGC 免密签票续签邮箱会话")
            return sess
        except AuthError:
            return None


def login_and_save(
    cli_user: str | None = None,
    cli_pass: str | None = None,
    verbose: bool = True,
    save_creds: bool | None = None,
) -> dict:
    user, pwd = read_credentials(cli_user, cli_pass)
    _, cred_file, mail_file, _ = _paths()
    st = cas_login_portal(user, pwd, verbose=verbose)
    sess = acquire_mailgw_session((st["op"], st["jar"]), verbose=verbose)
    _write_private_json(mail_file, sess)

    if save_creds is None:
        env_flag = (os.environ.get("SGCC_SAVE_CREDS") or "").strip().lower()
        if env_flag in ("1", "true", "yes"):
            save_creds = True
        elif env_flag in ("0", "false", "no"):
            save_creds = False
        else:
            save_creds = not cred_file.exists() and not (
                os.environ.get("SSU_USER") and os.environ.get("SSU_PASS")
            )
    if save_creds:
        try:
            write_credentials(user, pwd)
            if verbose:
                _log("[+] 凭据已安全保存至个人隔离工作空间隐藏目录")
        except Exception:
            pass
    if verbose:
        _log("[OK] 邮箱会话已就绪 (%s)" % (sess.get("addr") or "ok"))
    return sess


def ensure_session(
    force: bool = False,
    cli_user: str | None = None,
    cli_pass: str | None = None,
    verbose: bool = True,
    interactive: bool = False,
) -> dict:
    """级联会话获取：mail_session -> sso_session/TGC 免密续签 -> 凭据重登。"""
    mail_file = get_mail_session_file()
    if not force and mail_file.exists():
        d = _read_json(mail_file)
        if d and d.get("cookies") and d.get("zid"):
            return d
    if not (cli_user and cli_pass):
        refreshed = refresh_mail_from_sso(verbose=verbose)
        if refreshed:
            return refreshed
    try:
        return login_and_save(cli_user, cli_pass, verbose=verbose)
    except NeedCredentials:
        if not interactive:
            raise
        u, p = prompt_credentials(default_user=(os.environ.get("SSU_USER") or ""))
        return login_and_save(u, p, verbose=verbose, save_creds=True)


def status_summary() -> dict:
    """返回面向界面与对话的安全状态摘要（绝不包含密码、Cookie、TGC 或 gZid）。"""
    _, cred_file, _, sso_file = _paths()
    mail_file = get_mail_session_file()
    cred = _read_json(cred_file) or {}
    mail = _read_json(mail_file) or {}
    sso = _read_json(sso_file) or {}

    tgc_exp = sso.get("tgc_exp")
    tgc_exp_str = str(sso.get("tgc_exp_str") or "")
    if not tgc_exp and sso.get("cookies"):
        tgc_exp, tgc_exp_str = _parse_tgc_exp(sso.get("cookies") or [])
    now_ts = int(time.time())
    tgc_valid = bool(tgc_exp and int(tgc_exp) > now_ts + 30)
    sso_ready = bool(sso.get("cookies")) and (tgc_valid or not tgc_exp)
    mail_ready = bool(mail.get("cookies") and mail.get("zid"))
    has_creds = bool(cred.get("user") and cred.get("pass"))

    return {
        "logged_in": bool(mail_ready or sso_ready),
        "mail_ready": mail_ready,
        "sso_ready": sso_ready,
        "has_saved_credentials": has_creds,
        "user": str(cred.get("user") or ""),
        "addr": str(mail.get("addr") or ""),
        "display": str(mail.get("display") or ""),
        "tgc_valid": tgc_valid,
        "tgc_exp_str": tgc_exp_str,
        "exported_at": str(mail.get("exported_at") or ""),
        "sso_saved_at": str(sso.get("saved_at") or ""),
        "portal_url": PORTAL_SVC,
    }


def _cdp_ws_call(ws_url: str, method: str, params: dict | None = None, timeout: float = 8.0) -> dict:
    """纯标准库本机回环 CDP WebSocket 单次 RPC（RFC 6455，仅允许连接 127.0.0.1 / localhost）。"""
    parsed = urllib.parse.urlparse(ws_url)
    if parsed.scheme != "ws":
        raise AuthError("CDP 会话导入仅支持本机 ws:// 协议")
    host = parsed.hostname or ""
    if host not in ("127.0.0.1", "localhost"):
        raise AuthError("CDP 会话导入仅允许访问本机回环地址")
    port = parsed.port or 9222
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    if "\r" in path or "\n" in path:
        raise AuthError("CDP WebSocket 路径包含非法控制字符")

    key = base64.b64encode(os.urandom(16)).decode("ascii")
    req_lines = [
        f"GET {path} HTTP/1.1",
        f"Host: {host}:{port}",
        "Upgrade: websocket",
        "Connection: Upgrade",
        f"Sec-WebSocket-Key: {key}",
        "Sec-WebSocket-Version: 13",
        "",
        "",
    ]
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
    except OSError as exc:
        raise AuthError(f"无法连接本机受控浏览器调试端口 ({host}:{port}): {exc}") from exc
    sock.settimeout(timeout)
    try:
        deadline = time.monotonic() + timeout
        sock.sendall("\r\n".join(req_lines).encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise AuthError("CDP WebSocket 握手超时")
            sock.settimeout(max(0.1, rem))
            chunk = sock.recv(4096)
            if not chunk:
                raise AuthError("CDP WebSocket 握手意外中断")
            buf += chunk
            if len(buf) > 65536:
                raise AuthError("CDP WebSocket 握手响应头过大")
        head, leftover = buf.split(b"\r\n\r\n", 1)
        if b"101" not in head.split(b"\r\n", 1)[0]:
            raise AuthError("CDP WebSocket 升级失败")

        def _send_ws_frame(opcode_byte: int, body: bytes) -> None:
            mask = os.urandom(4)
            header = bytearray([0x80 | (opcode_byte & 0x0F)])
            n = len(body)
            if n < 126:
                header.append(0x80 | n)
            elif n < 65536:
                header.append(0x80 | 126)
                header.extend(struct.pack("!H", n))
            else:
                header.append(0x80 | 127)
                header.extend(struct.pack("!Q", n))
            header.extend(mask)
            masked = bytes(b ^ mask[i & 3] for i, b in enumerate(body))
            sock.sendall(bytes(header) + masked)

        # 客户端发帧必须加 4 字节掩码
        payload = json.dumps({"id": 1, "method": method, "params": params or {}}).encode("utf-8")
        _send_ws_frame(0x1, payload)

        max_frame_bytes = 16 * 1024 * 1024

        def _read_exact(need: int) -> bytes:
            nonlocal leftover
            while len(leftover) < need:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    raise AuthError("读取 CDP 响应超时")
                sock.settimeout(max(0.1, rem))
                part = sock.recv(max(4096, min(65536, need - len(leftover))))
                if not part:
                    raise AuthError("读取 CDP 响应提前结束")
                leftover += part
            out, leftover = leftover[:need], leftover[need:]
            return out

        msg_chunks: list[bytes] = []
        while time.monotonic() < deadline:
            b1, b2 = _read_exact(2)
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            is_masked = bool(b2 & 0x80)
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack("!H", _read_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", _read_exact(8))[0]
            if length > max_frame_bytes:
                raise AuthError("CDP 响应帧体积超过安全上限")
            frame_mask = _read_exact(4) if is_masked else None
            data = _read_exact(length)
            if frame_mask is not None:
                data = bytes(b ^ frame_mask[i & 3] for i, b in enumerate(data))
            if opcode == 0x8:
                break
            if opcode == 0x9:  # ping -> pong (RFC 6455 echo payload)
                _send_ws_frame(0xA, data[:125])
                continue
            if opcode == 0x2:
                raise AuthError("CDP 返回意外的二进制响应帧")
            if opcode in (0x1, 0x0):
                msg_chunks.append(data)
                if fin:
                    raw_msg = b"".join(msg_chunks)
                    msg_chunks.clear()
                    obj = json.loads(raw_msg.decode("utf-8", "replace"))
                    if obj.get("id") == 1:
                        if "error" in obj:
                            raise AuthError("CDP 调用失败: %s" % obj["error"])
                        return obj.get("result") or {}
        raise AuthError("等待 CDP 返回 Cookie 超时")
    except (OSError, TimeoutError, ValueError) as exc:
        raise AuthError(f"读取受控浏览器会话失败: {exc}") from exc
    finally:
        try:
            sock.close()
        except OSError:
            pass


def _cdp_list_targets(ports: tuple[int, ...] = (9222, 9223), timeout: float = 3.0) -> list[dict]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for port in ports:
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/json/list", method="GET")
            with opener.open(req, timeout=timeout) as r:
                if r.status == 200:
                    data = json.loads(r.read().decode("utf-8", "replace"))
                    if isinstance(data, list) and data:
                        return data
        except Exception:
            continue
    return []


def import_cookies_from_cdp(cdp_port: int | None = None, verbose: bool = True) -> dict:
    """从本机受控浏览器（CDP 127.0.0.1:9222/9223）导入已完成短信/验证码认证的内网 Cookie，同步至 SSO 与邮箱会话。"""
    env_port = int(os.environ.get("SGCC_CDP_PORT") or 0)
    ports: tuple[int, ...] = (
        (cdp_port,)
        if cdp_port
        else ((env_port, 9222, 9223) if env_port > 0 else (9222, 9223))
    )
    targets = _cdp_list_targets(ports)
    pages = [t for t in targets if isinstance(t, dict) and t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
    if not pages:
        raise AuthError("未检测到已启动的受控浏览器标签页，请先点击「在右侧浏览器完成认证」并登录内网门户。")

    sso_host = (urllib.parse.urlparse(SSO).hostname or "cas.cq.sgcc.com.cn").lower()
    portal_host = (urllib.parse.urlparse(PORTAL_SVC).hostname or "portalnew.cq.sgcc.com.cn").lower()
    mail_host = (urllib.parse.urlparse(MAILGW_HOST).hostname or "mailgw.sgcc.com.cn").lower()
    allowed_suffixes = {
        "sgcc.com.cn",
        sso_host,
        portal_host,
        mail_host,
    }

    preferred = next(
        (p for p in pages if any(h in str(p.get("url") or "").lower() for h in ("sgcc.com.cn", sso_host, portal_host))),
        pages[0],
    )
    res = _cdp_ws_call(str(preferred["webSocketDebuggerUrl"]), "Network.getAllCookies")
    raw_cookies = res.get("cookies") if isinstance(res, dict) else []
    if not isinstance(raw_cookies, list):
        raw_cookies = []

    imported: list[dict] = []
    for c in raw_cookies:
        if not isinstance(c, dict):
            continue
        dom = str(c.get("domain") or "").strip().lower()
        cname = str(c.get("name") or "").strip()
        if not dom or not cname:
            continue
        clean_dom = dom.lstrip(".")
        if not any(clean_dom == suf or clean_dom.endswith("." + suf) for suf in allowed_suffixes if suf):
            continue
        imported.append(
            {
                "name": cname,
                "value": str(c.get("value") or ""),
                "domain": dom,
                "path": str(c.get("path") or "/"),
            }
        )

    if not imported:
        raise AuthError("受控浏览器中尚未检测到国网内网认证 Cookie，请确认已在右侧浏览器完成短信/验证码登录并进入门户首页后再同步。")

    jar, op = _new_state()
    _load_cookies_into_jar(jar, imported)
    _save_sso_session(jar, str(preferred.get("url") or PORTAL_SVC))

    _, _, mail_file, _ = _paths()
    try:
        sess = acquire_mailgw_session((op, jar), verbose=verbose)
        sess["source"] = "cdp-browser-sync"
        _save_sso_session(jar, str(preferred.get("url") or PORTAL_SVC))
        _write_private_json(mail_file, sess)
        if verbose:
            _log("[OK] 已从受控浏览器同步统一认证与邮箱会话 (%s)" % (sess.get("addr") or "ok"))
        return sess
    except AuthError as exc:
        refreshed = refresh_mail_from_sso(verbose=verbose)
        if refreshed:
            return refreshed
        raise AuthError(
            "已从浏览器读取到内网 Cookie，但尚未换取到有效邮箱会话：请确认右侧浏览器已完成登录并跳转到内网门户主页后重试。"
        ) from exc


def _main() -> int:
    ap = argparse.ArgumentParser(description="国网重庆 ISC 统一认证与邮箱会话管理")
    ap.add_argument("--json-status", action="store_true", help="输出安全状态 JSON")
    ap.add_argument("--json-login", action="store_true", help="从环境变量 SSU_USER/SSU_PASS 登录并输出 JSON")
    ap.add_argument("--json-refresh", action="store_true", help="优先 TGC/门户免密续签，必要时用已存凭据重登")
    ap.add_argument("--json-import-cookies", action="store_true", help="从本机受控浏览器（CDP）导入已完成 MFA/验证码登录的内网会话")
    ap.add_argument("--json-logout", action="store_true", help="清理会话并输出 JSON")
    ap.add_argument("--clear-credentials", action="store_true", help="与 --json-logout 联用，同时清除已保存凭据")
    args = ap.parse_args()

    if args.json_import_cookies:
        try:
            import_cookies_from_cdp(verbose=False)
            print(json.dumps({"ok": True, **status_summary()}, ensure_ascii=False))
            return 0
        except AuthError as exc:
            print(json.dumps({"ok": False, "code": "cdp_sync_error", "error": str(exc)}, ensure_ascii=False))
            return 1

    if args.json_status:
        print(json.dumps({"ok": True, **status_summary()}, ensure_ascii=False))
        return 0

    if args.json_logout:
        res = clear_state(clear_credentials=args.clear_credentials)
        print(json.dumps({"ok": True, **res, **status_summary()}, ensure_ascii=False))
        return 0

    if args.json_login:
        try:
            env_save = (os.environ.get("SGCC_SAVE_CREDS") or "1").strip().lower()
            save_flag = env_save not in ("0", "false", "no")
            login_and_save(verbose=False, save_creds=save_flag)
            print(json.dumps({"ok": True, **status_summary()}, ensure_ascii=False))
            return 0
        except RiskBlockedError as exc:
            print(json.dumps({"ok": False, "code": "risk_blocked", "error": str(exc)}, ensure_ascii=False))
            return 3
        except NeedCredentials as exc:
            print(json.dumps({"ok": False, "code": "need_credentials", "error": str(exc)}, ensure_ascii=False))
            return 2
        except AuthError as exc:
            print(json.dumps({"ok": False, "code": "auth_error", "error": str(exc)}, ensure_ascii=False))
            return 1

    if args.json_refresh:
        try:
            sess = refresh_mail_from_sso(verbose=False)
            if not sess:
                login_and_save(verbose=False)
            print(json.dumps({"ok": True, **status_summary()}, ensure_ascii=False))
            return 0
        except RiskBlockedError as exc:
            print(json.dumps({"ok": False, "code": "risk_blocked", "error": str(exc)}, ensure_ascii=False))
            return 3
        except NeedCredentials as exc:
            print(json.dumps({"ok": False, "code": "need_credentials", "error": str(exc)}, ensure_ascii=False))
            return 2
        except AuthError as exc:
            print(json.dumps({"ok": False, "code": "auth_error", "error": str(exc)}, ensure_ascii=False))
            return 1

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(_main())
