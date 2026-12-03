#!/usr/bin/env python3
"""重庆内网真实 ISC-SSO（CAS 3.0）与内网模型现场只读探针（纯 Python 标准库，Windows 离线直跑，无需 Docker）。

用途（对应 docs/plans/active/isc-cas-real-integration.md 进内网第一步 T1）：
1. `whitelist`：探测拟部署回调地址是否已在 CAS 白名单内（HTTP 200 vs 500）、探测登录页健康与登出回跳参数；
2. `login`：通过环境变量（ISC_PROBE_USER / ISC_PROBE_PASS）或交互安全输入，走 CAS 账号密码表单直连
   （口令按前端 aostaritEncrypt/RSA 加密）单 POST 换票并跑通一次 `p3/serviceValidate`，
   **在内存中强制剔除全部 password/pwd 字段后**打印完整脱敏字段字典与推荐 `.env` 配置；
3. `llm`：探测内网上游大模型服务是否支持标准 OpenAI `/v1/models`，并给出 `03-llm-gateway` 对接建议。

安全红线：
- 严禁通过命令行参数传入明文密码；仅从环境变量或 getpass 交互读取；
- 命中风控码（L-100514..L-100517）或图形验证码立即退出不重试，绝不触发锁号。
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
HUB_DIR = REPO_ROOT / "deploy" / "hub"
if str(HUB_DIR) not in sys.path:
    sys.path.insert(0, str(HUB_DIR))

from isc_cas import (  # noqa: E402
    CasDirectError,
    authenticate_cas_direct,
    build_cas_login_url,
    extract_cas_login_fields,
    scrub_cas_profile,
)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _http_get(url: str, *, headers: dict[str, str] | None = None, timeout: float = 10.0) -> tuple[int, dict[str, str], str]:
    opener = urllib.request.build_opener(_NoRedirect())
    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    try:
        with opener.open(req, timeout=timeout) as resp:
            return int(resp.status), {k.lower(): v for k, v in resp.headers.items()}, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "replace")
        except Exception:
            pass
        hdrs = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        return int(exc.code), hdrs, body


def cmd_whitelist(args: argparse.Namespace) -> int:
    isc_base = args.isc_base.rstrip("/")
    callback = args.callback.strip()
    print(f"=== [1/3] 探测 CAS 登录页健康与动态公钥 ({isc_base}/isc_sso/login) ===")
    s0, _h0, b0 = _http_get(f"{isc_base}/isc_sso/login", timeout=args.timeout)
    print(f"  HTTP {s0}")
    if s0 == 200:
        fields = extract_cas_login_fields(b0)
        print(f"  appId={fields['appId']!r} execution={fields['execution']!r} has_pubkey={bool(fields['encryptKey'])} has_captcha={fields['has_captcha']}")

    print(f"\n=== [2/3] 探测回调地址白名单 ({callback}) ===")
    url = build_cas_login_url(isc_base, callback)
    s1, _h1, b1 = _http_get(url, timeout=args.timeout)
    if s1 == 200 and "未认证授权的服务" not in b1:
        print("  [PASS] HTTP 200 —— 该回调地址已被 CAS 白名单覆盖！推荐直接使用路线 A：DSH_ISC_MODE=cas_sso")
    elif s1 == 500 or "未认证授权的服务" in b1:
        print("  [NEED WHITELIST] HTTP 500 未认证授权的服务 —— 该地址尚未加入白名单。")
        print("  建议：先使用路线 B（DSH_ISC_MODE=cas_direct + 已入白名单的 DSH_ISC_VERIFY_SERVICE）上线过渡，同时向 ISC 运维申请登记上述回调地址。")
    else:
        print(f"  [INFO] 返回 HTTP {s1}，请结合网络策略进一步核查。")

    print("\n=== [3/3] 探测 /isc_sso/logout 回跳参数（service vs redirect_uri）===")
    probe_target = args.logout_target or callback
    for pname in ("service", "redirect_uri"):
        lurl = f"{isc_base}/isc_sso/logout?{pname}={urllib.parse.quote(probe_target, safe='')}"
        sl, hl, _bl = _http_get(lurl, timeout=args.timeout)
        loc = hl.get("location", "")
        print(f"  ?{pname}=... -> HTTP {sl}" + (f" Location={loc}" if loc else ""))
    return 0


def cmd_login(args: argparse.Namespace) -> int:
    isc_base = args.isc_base.rstrip("/")
    verify_service = args.verify_service.strip()
    username = os.environ.get("ISC_PROBE_USER", "").strip()
    password = os.environ.get("ISC_PROBE_PASS", "")
    if not username:
        username = input("请输入 ISC 测试域账号: ").strip()
    if not password:
        password = getpass.getpass("请输入 ISC 测试口令（不回显、不落盘）: ")
    if not username or not password:
        print("[ERROR] 账号或口令为空，已中止。", file=sys.stderr)
        return 2

    print(f"==> 正在使用 CAS 账号密码表单直连（RSA 口令加密）向 {isc_base} 验票（verify_service={verify_service}）...")
    try:
        resolved_user, profile = authenticate_cas_direct(
            isc_base,
            verify_service,
            username,
            password,
            timeout=args.timeout,
        )
    except CasDirectError as exc:
        print(f"[FAILED] 验票中止（零重试保护）: {exc} (code={exc.code or 'N/A'})", file=sys.stderr)
        return 1
    finally:
        password = ""

    clean = scrub_cas_profile(profile)
    # 二次断言绝不打印任何 password/pwd 字段
    assert not any("password" in k.lower() or "pwd" in k.lower() for k in clean), "scrub guard failed"

    print("\n[OK] 真实 CAS 3.0 验票与脱敏成功！")
    print(f"  解析域账号 (username / iscAdCode): {resolved_user}")
    print(f"  脱敏后字段键名集合 ({len(clean)} 项): {sorted(clean.keys())}")
    print("\n  脱敏后档案样例 JSON（已彻底剔除 passWord/pwd）:")
    print(json.dumps(clean, ensure_ascii=False, indent=2))

    base_org = str(clean.get("baseOrgId") or "").strip()
    print("\n  推荐 deploy/.env 过渡配置片段（拿到白名单后仅将 DSH_ISC_MODE 改为 cas_sso）:")
    print("  ------------------------------------------------------------------")
    print("  DSH_IDP=isc")
    print("  DSH_ISC_MODE=cas_direct")
    print(f"  DSH_ISC_BASE={isc_base}")
    print(f"  DSH_ISC_PUBLIC_BASE={isc_base}")
    print(f"  DSH_ISC_VERIFY_SERVICE={verify_service}")
    print("  DSH_ISC_JIT_PROVISION=1")
    print(f"  DSH_PLATFORM_ADMINS={resolved_user}")
    if base_org:
        print(f"  # 实测本人 baseOrgId={base_org}，请核对组织树 BIZORG_ID 后配置 DSH_DEFAULT_ACCESS_ORGS")
    print("  ------------------------------------------------------------------")
    return 0


def cmd_llm(args: argparse.Namespace) -> int:
    url = args.url.rstrip("/")
    api_key = os.environ.get(args.api_key_env, "").strip() if args.api_key_env else ""
    print(f"=== 探测内网模型接口 ({url}) ===")
    if "/chat/completions/V2" in url or url.endswith("/V2"):
        print("  检测到非标重庆人工智能平台 /V2 路径：")
        print("  - 标准 LiteLLM openai/<model> 会自动拼接 /chat/completions 并发送 Authorization: Bearer <key>；")
        print("  - 若直连此 /V2 入口，需先申请应用密钥并在 03-llm-gateway 侧加轻量路径/鉴权头转发。")
        return 0
    models_url = url if url.endswith("/models") else f"{url}/models"
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    status, _hdrs, body = _http_get(models_url, headers=headers, timeout=args.timeout)
    print(f"  GET {models_url} -> HTTP {status}")
    if status == 200:
        try:
            data = json.loads(body)
            items = data.get("data") if isinstance(data, dict) else (data if isinstance(data, list) else [])
            ids = [str(x.get("id") or x.get("name") or "") for x in (items or []) if isinstance(x, dict)]
            ids = [x for x in ids if x]
            print(f"  [PASS] 标准 OpenAI 兼容接口！共发现 {len(ids)} 个模型，前 10 个：{ids[:10]}")
            print("  可直接填入 deploy/.env 的 LLM_UPSTREAM_BASE_URL 或在 /services/platform/ops 一键探测并切换主模型。")
        except ValueError:
            print("  [WARN] HTTP 200 但响应非标准 JSON。")
    else:
        print(f"  [WARN] 探测未返回 200（响应前 200 字符）: {body[:200]}")
    return 0


def cmd_oauth2(args: argparse.Namespace) -> int:
    isc_base = args.isc_base.rstrip("/")
    client_id = args.client_id.strip()
    callback = args.callback.strip()
    state = "dshprobe" + str(int(__import__("time").time()))
    auth_url = f"{isc_base}/isc_sso/oauth2.0/authorize?" + urllib.parse.urlencode(
        {
            "response_type": "token",
            "client_id": client_id,
            "redirect_uri": callback,
            "state": state,
        }
    )
    print(f"=== [1/2] 探测 ISC OAuth2 authorize 授权入口 ({isc_base}/isc_sso/oauth2.0/authorize) ===")
    s1, h1, b1 = _http_get(auth_url, timeout=args.timeout)
    loc1 = h1.get("location", "")
    print(f"  HTTP {s1}" + (f" Location={loc1}" if loc1 else ""))
    if s1 == 200 and "未认证授权的服务" not in b1 and "invalid_client" not in b1.lower():
        print("  [PASS] authorize 返回登录页（HTTP 200），client_id 与 redirect_uri 已被 ISC 接受！")
    elif s1 in (301, 302, 303, 307) and loc1 and "error=" not in loc1.lower():
        print(f"  [PASS] authorize 返回重定向（HTTP {s1} -> {loc1}），请浏览器实测登录回跳。")
    else:
        print(f"  [WARN] 返回 HTTP {s1}（响应前 240 字符）：{b1[:240]}")
        print("  请确认 ISC 管理员已创建该 CLIENT_ID 并登记 redirect_uri 白名单。")

    print(f"\n=== [2/2] 探测 /isc_sso/logout 注销回跳（redirect_uri）===")
    logout_target = args.logout_target or (
        urllib.parse.urljoin(callback, "/hub/login") if callback else ""
    )
    lurl = f"{isc_base}/isc_sso/logout?" + urllib.parse.urlencode({"redirect_uri": logout_target})
    s2, h2, _b2 = _http_get(lurl, timeout=args.timeout)
    loc2 = h2.get("location", "")
    print(f"  GET /isc_sso/logout?redirect_uri=... -> HTTP {s2}" + (f" Location={loc2}" if loc2 else ""))

    if args.access_token:
        print("\n=== [可选] 实测 /isc_sso/oauth2.0/profile?access_token=...（强制脱敏打印）===")
        purl = f"{isc_base}/isc_sso/oauth2.0/profile?" + urllib.parse.urlencode(
            {"access_token": args.access_token.strip()}
        )
        sp, _hp, bp = _http_get(purl, timeout=args.timeout)
        print(f"  HTTP {sp}")
        if sp == 200:
            try:
                raw_prof = json.loads(bp)
                clean = scrub_cas_profile(raw_prof if isinstance(raw_prof, dict) else {})
                print(json.dumps(clean, ensure_ascii=False, indent=2))
            except ValueError:
                print(f"  [WARN] 非 JSON 响应：{bp[:200]}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="重庆内网真实 ISC-SSO（OAuth2.0 / CAS 3.0）与内网模型只读现场探针（Windows 离线直跑，无需 Docker）"
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    p_oa = sub.add_parser("oauth2", help="探测正式路线 A（ISC_SSO OAuth2.0）client_id、回调与注销是否已放行")
    p_oa.add_argument("--isc-base", default="http://cas.cq.sgcc.com.cn", help="ISC 服务根地址（不含 /isc_sso）")
    p_oa.add_argument("--client-id", required=True, help="ISC 统一权限管理员颁发的 CLIENT_ID")
    p_oa.add_argument("--callback", required=True, help="平台回调地址，如 http://10.x.x.x:8000/hub/oauth_callback")
    p_oa.add_argument("--logout-target", default="", help="登出回跳目标地址（默认同源 /hub/login）")
    p_oa.add_argument("--access-token", default="", help="可选：已手工获取的 access_token，用于脱敏验证 profile 返回字段")
    p_oa.add_argument("--timeout", type=float, default=10.0)
    p_oa.set_defaults(func=cmd_oauth2)

    p_wl = sub.add_parser("whitelist", help="探测 CAS 回调白名单、登录页公钥与登出参数")
    p_wl.add_argument("--isc-base", default="http://cas.cq.sgcc.com.cn", help="ISC 服务根地址（不含 /isc_sso）")
    p_wl.add_argument("--callback", required=True, help="拟注册的平台回调地址，如 http://10.x.x.x:8000/hub/cas_callback")
    p_wl.add_argument("--logout-target", default="", help="登出回跳探测目标地址（默认同 --callback）")
    p_wl.add_argument("--timeout", type=float, default=10.0)
    p_wl.set_defaults(func=cmd_whitelist)

    p_lg = sub.add_parser("login", help="走 CAS 账号密码表单直连（RSA 口令加密）实测一次脱敏验票并输出 <cas:user> 字段字典")
    p_lg.add_argument("--isc-base", default="http://cas.cq.sgcc.com.cn", help="ISC 服务根地址（不含 /isc_sso）")
    p_lg.add_argument(
        "--verify-service",
        default="http://tbbb.cq.sgcc.com.cn:80/report_main",
        help="已入白名单的验证 service（默认使用文档实测通过的 tbbb 地址）",
    )
    p_lg.add_argument("--timeout", type=float, default=12.0)
    p_lg.set_defaults(func=cmd_login)

    p_llm = sub.add_parser("llm", help="探测内网上游模型服务是否兼容 OpenAI /v1/models")
    p_llm.add_argument("--url", required=True, help="模型接口基础地址，如 http://10.x.x.x:11434/v1")
    p_llm.add_argument("--api-key-env", default="", help="存放模型密钥的环境变量名（可选，绝不从命令行传明文）")
    p_llm.add_argument("--timeout", type=float, default=10.0)
    p_llm.set_defaults(func=cmd_llm)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
