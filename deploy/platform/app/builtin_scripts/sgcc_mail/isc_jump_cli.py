#!/usr/bin/env python3
"""国网内网统一认证（ISC CAS）跨系统免浏览器签票与跳转 CLI。

与内网邮箱技能共享个人工作空间私有状态目录 `.sgcc-sso-state/` 及加解密模块 `sgcc_auth.py`；
输出严格脱敏（仅回显状态、Cookie 名称与落地 URL，绝不输出密码、TGC 或会话令牌值）。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sgcc_auth import (  # noqa: E402
    SSO,
    AuthError,
    NeedCredentials,
    RiskBlockedError,
    _decode_body,
    _fetch,
    _follow,
    _load_cookies_into_jar,
    _new_state,
    _paths,
    _read_json,
    _write_private_json,
    cas_login_portal,
    clear_state,
    read_credentials,
    status_summary,
    write_credentials,
)


def issue_service_ticket(service_url: str, *, follow: bool = False) -> dict:
    """复用共享 .sgcc-sso-state/sso_session.json 中的 TGC 免密签发目标业务系统 ST（可选跟随 302 落会话）。"""
    clean_svc = str(service_url or "").strip()
    if not clean_svc.startswith(("http://", "https://")):
        raise AuthError("请提供合法的 http:// 或 https:// 目标业务系统地址")
    st_dir, _, _, sso_file = _paths()
    sso_data = _read_json(sso_file)
    jar, op = _new_state()
    if sso_data and sso_data.get("cookies"):
        _load_cookies_into_jar(jar, sso_data.get("cookies") or [])
    if not any(c.name == "TGC" and c.value for c in jar):
        u, p = read_credentials()
        res = cas_login_portal(u, p, verbose=False)
        op, jar = res["op"], res["jar"]

    login_url = f"{SSO}/login?service={urllib.parse.quote(clean_svc, safe='')}"
    st_code, hdr, _ = _fetch(op, login_url)
    loc = (hdr.get("Location") or "") if hdr else ""
    if st_code not in (301, 302, 303, 307, 308) or "ticket=" not in loc:
        try:
            u, p = read_credentials()
            res = cas_login_portal(u, p, verbose=False)
            op, jar = res["op"], res["jar"]
            st_code, hdr, _ = _fetch(op, login_url)
            loc = (hdr.get("Location") or "") if hdr else ""
        except NeedCredentials:
            pass
    if st_code not in (301, 302, 303, 307, 308) or "ticket=" not in loc:
        raise AuthError("未能签发目标系统服务票据（ST），该地址可能尚未在统一认证中心登记或会话已过期")

    full_loc = urllib.parse.urljoin(login_url, loc)
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(full_loc).query)
    ticket = (qs.get("ticket") or [""])[0]
    out: dict = {
        "ok": True,
        "service_url": clean_svc,
        "ticket_prefix": f"{ticket[:18]}..." if len(ticket) > 18 else ticket,
        "redirect_url": full_loc if not follow else "",
    }
    if follow:
        fin_status, fin_url, _, _ = _follow(op, full_loc, max_hop=10)
        target_host = urllib.parse.urlparse(clean_svc).hostname or "target"
        safe_host = re.sub(r"[^a-zA-Z0-9._-]+", "_", target_host)
        target_cookie_items = [
            {"name": c.name, "value": c.value, "domain": c.domain, "path": c.path}
            for c in jar
            if c.name != "TGC"
        ]
        target_file = st_dir / f"target_{safe_host}.json"
        _write_private_json(
            target_file,
            {
                "service_url": clean_svc,
                "final_url": fin_url,
                "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "cookies": target_cookie_items,
            },
        )
        out["final_status"] = fin_status
        out["final_url"] = fin_url
        out["cookie_names"] = sorted({c["name"] for c in target_cookie_items})
        out["session_saved"] = True
    return out


def cas_rest_jump(service_url: str, *, callback_url: str = "") -> dict:
    """经 CAS REST (/v1/tickets) 换取 TGT 并签发 ST 回调目标系统，落盘目标会话至 .sgcc-sso-state/。"""
    clean_svc = str(service_url or "").strip()
    if not clean_svc.startswith(("http://", "https://")):
        raise AuthError("请提供合法的 http:// 或 https:// 校验回调地址")
    user, pwd = read_credentials()
    st_dir, _, _, _ = _paths()
    jar, op = _new_state()
    tgt_form = urllib.parse.urlencode({"username": user, "password": pwd}).encode("utf-8")
    st1, hdr1, rb1 = _fetch(
        op,
        f"{SSO}/v1/tickets",
        tgt_form,
        referer=f"{SSO}/login",
        ctype="application/x-www-form-urlencoded",
    )
    pwd = ""
    loc_tgt = (hdr1.get("Location") or "") if hdr1 else ""
    if st1 not in (200, 201) or not loc_tgt:
        body_u = _decode_body(rb1, hdr1)
        if any(code in body_u for code in ("L-100514", "L-100515", "L-100516", "L-100517")):
            raise RiskBlockedError("触发统一认证风控拦截，已停止操作且禁止重试")
        raise AuthError(f"CAS REST 申请 TGT 未通过（HTTP {st1}）")
    tgt_endpoint = loc_tgt if loc_tgt.startswith("http") else urllib.parse.urljoin(f"{SSO}/v1/tickets/", loc_tgt)
    st_form = urllib.parse.urlencode({"service": clean_svc}).encode("utf-8")
    st2, hdr2, rb2 = _fetch(
        op,
        tgt_endpoint,
        st_form,
        referer=tgt_endpoint,
        ctype="application/x-www-form-urlencoded",
    )
    st_ticket = _decode_body(rb2, hdr2).strip()
    if st2 != 200 or not st_ticket.startswith("ST-"):
        raise AuthError(f"CAS REST 签发服务票据失败（HTTP {st2}）")

    cb_base = str(callback_url or clean_svc).strip()
    sep = "&" if "?" in cb_base else "?"
    cb_full = f"{cb_base}{sep}ticket={urllib.parse.quote(st_ticket, safe='')}"
    fin_status, fin_url, _, _ = _follow(op, cb_full, max_hop=8)
    target_host = urllib.parse.urlparse(cb_base).hostname or "target"
    safe_host = re.sub(r"[^a-zA-Z0-9._-]+", "_", target_host)
    cookie_items = [
        {"name": c.name, "value": c.value, "domain": c.domain, "path": c.path}
        for c in jar
        if c.name != "TGC"
    ]
    _write_private_json(
        st_dir / f"target_{safe_host}.json",
        {
            "service_url": clean_svc,
            "final_url": fin_url,
            "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "cookies": cookie_items,
        },
    )
    return {
        "ok": True,
        "service_url": clean_svc,
        "ticket_prefix": f"{st_ticket[:18]}...",
        "final_status": fin_status,
        "final_url": fin_url,
        "cookie_names": sorted({c["name"] for c in cookie_items}),
        "session_saved": True,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="国网统一认证（ISC CAS）纯 API 状态查询与跨系统跳转工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="查看当前统一认证会话与 TGC 有效状态（脱敏摘要）")
    sub.add_parser("login", help="从环境变量 SSU_USER/SSU_PASS 登录统一认证门户并保存私有 TGC")

    p_ticket = sub.add_parser("ticket", help="复用已登录 TGC 免密签发目标业务系统服务票据（ST）")
    p_ticket.add_argument("--service", required=True, help="目标业务系统完整 URL")
    p_ticket.add_argument("--follow", action="store_true", help="跟随 302 跳转并将目标业务系统 Cookie 保存至私有状态目录")

    p_jump = sub.add_parser("jump", help="经 CAS REST 签发 ST 并回调目标系统换取会话")
    p_jump.add_argument("--service-url", required=True, help="目标系统 CAS 校验回调地址")
    p_jump.add_argument("--callback", default="", help="可选显式回调地址")

    p_logout = sub.add_parser("logout", help="清理本地统一认证会话缓存")
    p_logout.add_argument("--clear-credentials", action="store_true", help="同时清除私有目录中保存的凭据")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "status":
            print(json.dumps({"ok": True, **status_summary()}, ensure_ascii=False))
            return 0
        if args.cmd == "login":
            u, p = read_credentials()
            cas_login_portal(u, p, verbose=False)
            if (os.environ.get("SGCC_SAVE_CREDS") or "1").strip().lower() not in ("0", "false", "no"):
                write_credentials(u, p)
            print(json.dumps({"ok": True, **status_summary()}, ensure_ascii=False))
            return 0
        if args.cmd == "ticket":
            res = issue_service_ticket(args.service, follow=bool(args.follow))
            print(json.dumps(res, ensure_ascii=False))
            return 0
        if args.cmd == "jump":
            res = cas_rest_jump(args.service_url, callback_url=args.callback)
            print(json.dumps(res, ensure_ascii=False))
            return 0
        if args.cmd == "logout":
            res = clear_state(clear_credentials=bool(args.clear_credentials))
            print(json.dumps({"ok": True, **res}, ensure_ascii=False))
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
