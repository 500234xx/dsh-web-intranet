#!/usr/bin/env python3
"""渝电光明 · 内网 Python (pip) 离线软件源批量导入命令行工具（tools/pypi-import.py）。

用法示例：
  python3 tools/pypi-import.py /path/to/offline-wheels/
  python3 tools/pypi-import.py ./wheels/ --origin https://dsh.example.cn --username dengjunlin --password '***'
  python3 tools/pypi-import.py ./wheels/ --origin https://dsh.example.cn --session-cookie '<dsh-platform-session>'

特性：
  1. 零第三方依赖（100% Python 标准库），在纯离线 Linux/macOS/Windows 宿主机直接运行；
  2. 自动读取 deploy/.env 默认配置，支持本地 Hub 表单登录、ISC/模拟 ISC 统一认证登录及会话 Cookie 直传；
  3. 自动按批次走平台管理接口 POST /services/platform/api/admin/pypi/packages（携带同源 Origin 与审计身份）。
"""

from __future__ import annotations

import argparse
import getpass
from html.parser import HTMLParser
import http.cookiejar
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid


class _LoginFormParser(HTMLParser):
    """提取登录页（Hub _xsrf 或 ISC OAuth2 authorize）表单 action 与隐藏字段。"""

    def __init__(self) -> None:
        super().__init__()
        self.in_form = False
        self.form_action = ""
        self.inputs: dict[str, str] = {}
        self.input_names: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        t = tag.lower()
        if t == "form" and not self.in_form:
            self.in_form = True
            self.form_action = attr_map.get("action", "")
        elif t == "input" and self.in_form:
            name = attr_map.get("name", "").strip()
            if name:
                self.input_names.add(name)
                if name not in self.inputs or attr_map.get("type", "").lower() == "hidden":
                    self.inputs[name] = attr_map.get("value", "")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "form" and self.in_form:
            self.in_form = False


def load_dotenv_defaults(repo_root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for candidate in (repo_root / "deploy" / ".env", repo_root / "deploy" / ".env.example"):
        if not candidate.is_file():
            continue
        for raw_line in candidate.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            key = k.strip()
            val = v.strip().strip('"').strip("'")
            if key and key not in out:
                out[key] = val
        if candidate.name == ".env":
            break
    return out


def collect_package_files(paths: list[str]) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()
    for raw in paths:
        p = Path(raw).expanduser().resolve()
        if not p.exists():
            raise FileNotFoundError(f"路径不存在: {raw}")
        if p.is_file():
            if p.name.endswith((".whl", ".tar.gz")) and p not in seen:
                seen.add(p)
                found.append(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file() and not child.name.startswith(".") and child.name.endswith((".whl", ".tar.gz")):
                    rp = child.resolve()
                    if rp not in seen:
                        seen.add(rp)
                        found.append(rp)
    return found


def encode_multipart_files(files: list[Path]) -> tuple[bytes, str]:
    boundary = f"----dshPypiImport{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for fp in files:
        data = fp.read_bytes()
        header = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="files"; filename="{fp.name}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n"
        ).encode("utf-8")
        chunks.append(header)
        chunks.append(data)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def build_opener() -> tuple[urllib.request.OpenerDirector, http.cookiejar.CookieJar]:
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    return opener, jar


def login_platform_admin(
    opener: urllib.request.OpenerDirector,
    jar: http.cookiejar.CookieJar,
    *,
    origin: str,
    username: str,
    password: str,
    session_cookie: str = "",
) -> dict:
    base = origin.rstrip("/")
    parsed_origin = urllib.parse.urlparse(base)

    if session_cookie:
        ck = http.cookiejar.Cookie(
            version=0,
            name="dsh-platform-session",
            value=session_cookie.removeprefix("dsh-platform-session=").strip(),
            port=None,
            port_specified=False,
            domain=parsed_origin.hostname or "127.0.0.1",
            domain_specified=False,
            domain_initial_dot=False,
            path="/",
            path_specified=True,
            secure=(parsed_origin.scheme == "https"),
            expires=None,
            discard=True,
            comment=None,
            comment_url=None,
            rest={},
        )
        jar.set_cookie(ck)
    else:
        login_url = f"{base}/hub/login"
        with opener.open(login_url, timeout=20) as resp:
            final_url = resp.geturl()
            html_text = resp.read().decode("utf-8", errors="replace")

        parser = _LoginFormParser()
        parser.feed(html_text)
        post_url = urllib.parse.urljoin(final_url, parser.form_action or final_url)

        if "login_name" in parser.input_names or "/isc_sso/" in final_url:
            form_data = {
                **parser.inputs,
                "login_name": username,
                "password": password,
            }
        else:
            xsrf = parser.inputs.get("_xsrf")
            if not xsrf:
                m = re.search(r'name="_xsrf"[^>]*value="([^"]+)"', html_text) or re.search(
                    r'value="([^"]+)"[^>]*name="_xsrf"', html_text
                )
                xsrf = m.group(1) if m else ""
            form_data = {
                **parser.inputs,
                **({"_xsrf": xsrf} if xsrf else {}),
                "username": username,
                "password": password,
            }

        encoded = urllib.parse.urlencode(form_data).encode("utf-8")
        req = urllib.request.Request(
            post_url,
            data=encoded,
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        try:
            with opener.open(req, timeout=30) as post_resp:
                body_after = post_resp.read().decode("utf-8", errors="replace")
                after_url = post_resp.geturl()
                if "Invalid username or password" in body_after or "login_error" in after_url or "账号或口令错误" in body_after:
                    raise RuntimeError("管理员账号或口令验证失败")
        except urllib.error.HTTPError as exc:
            # 若登录后 302 跳转至尚未拉起的个人实例返回 502/503，Hub 登录 Cookie 已写入，可继续完成平台 OAuth
            if exc.code not in (502, 503, 504):
                detail = exc.read().decode("utf-8", errors="replace")[:200]
                raise RuntimeError(f"登录请求失败（HTTP {exc.code}）: {detail}") from exc

        oauth_url = f"{base}/services/platform/oauth_login?next=/services/platform/api/whoami"
        with opener.open(oauth_url, timeout=20) as oa_resp:
            oa_resp.read()

    whoami_req = urllib.request.Request(
        f"{base}/services/platform/api/whoami",
        headers={"Accept": "application/json"},
    )
    try:
        with opener.open(whoami_req, timeout=15) as w_resp:
            info = json.loads(w_resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:200]
        raise RuntimeError(f"平台身份核验失败（HTTP {exc.code}）: {detail}") from exc

    if not info.get("is_admin"):
        raise RuntimeError(f"当前登录账号 {info.get('username')!r} 不具备平台管理员（platform-admin）权限")
    return info


def upload_batches(
    opener: urllib.request.OpenerDirector,
    *,
    origin: str,
    files: list[Path],
    batch_size: int = 10,
) -> tuple[int, int]:
    base = origin.rstrip("/")
    endpoint = f"{base}/services/platform/api/admin/pypi/packages"
    uploaded_ok = 0
    failed = 0

    for start in range(0, len(files), max(1, batch_size)):
        batch = files[start : start + max(1, batch_size)]
        body, ctype = encode_multipart_files(batch)
        req = urllib.request.Request(
            endpoint,
            data=body,
            method="POST",
            headers={
                "Content-Type": ctype,
                "Origin": base,
                "Accept": "application/json",
            },
        )
        label = ", ".join(f.name for f in batch[:3]) + (f" 等 {len(batch)} 个文件" if len(batch) > 3 else "")
        try:
            with opener.open(req, timeout=180) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                cnt = int(data.get("count") or len(batch))
                uploaded_ok += cnt
                print(f"[pypi-import] 已上传 ({uploaded_ok}/{len(files)}): {label}")
        except urllib.error.HTTPError as exc:
            raw_err = exc.read().decode("utf-8", errors="replace")
            try:
                err_msg = json.loads(raw_err).get("error") or raw_err[:200]
            except Exception:
                err_msg = raw_err[:200]
            print(f"[pypi-import] 上传失败 ({label}) HTTP {exc.code}: {err_msg}", file=sys.stderr)
            failed += len(batch)
    return uploaded_ok, failed


def main(argv: list[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parents[1]
    env_defaults = load_dotenv_defaults(repo_root)

    default_origin = os.environ.get("DSH_PUBLIC_ORIGIN") or env_defaults.get("DSH_PUBLIC_ORIGIN") or "http://127.0.0.1:8000"
    default_admins = (os.environ.get("DSH_PLATFORM_ADMINS") or env_defaults.get("DSH_PLATFORM_ADMINS") or "").split(",")
    first_isc_admin = next((x.strip() for x in default_admins if x.strip()), "")
    is_isc = (os.environ.get("DSH_IDP") or env_defaults.get("DSH_IDP") or "").strip().lower() == "isc"
    default_user = (
        os.environ.get("DSH_IMPORT_USER")
        or (first_isc_admin if is_isc and first_isc_admin else "")
        or os.environ.get("DSH_ADMIN_USER")
        or env_defaults.get("DSH_ADMIN_USER")
        or "admin"
    )
    default_pw = os.environ.get("DSH_IMPORT_PASSWORD") or os.environ.get("DSH_ADMIN_PASSWORD") or env_defaults.get("DSH_ADMIN_PASSWORD") or ""

    ap = argparse.ArgumentParser(description="批量上传本地 .whl / .tar.gz 离线包至平台内网 Python 软件源")
    ap.add_argument("paths", nargs="+", help="包含 .whl / .tar.gz 的本地目录或文件路径")
    ap.add_argument("--origin", default=default_origin, help=f"平台对外访问地址（默认: {default_origin}）")
    ap.add_argument("--username", "-u", default=default_user, help=f"平台管理员账号（默认: {default_user}）")
    ap.add_argument("--password", "-p", default=default_pw, help="平台管理员口令（不传则交互输入或读取环境变量）")
    ap.add_argument("--session-cookie", default=os.environ.get("DSH_SESSION_COOKIE", ""), help="直接传入浏览器已登录的 dsh-platform-session Cookie 值")
    ap.add_argument("--batch-size", type=int, default=8, help="每批并发上传的包数量（默认: 8）")
    args = ap.parse_args(argv)

    try:
        pkg_files = collect_package_files(args.paths)
    except FileNotFoundError as exc:
        print(f"[pypi-import] 错误: {exc}", file=sys.stderr)
        return 1

    if not pkg_files:
        print("[pypi-import] 未在指定路径下找到任何 .whl 或 .tar.gz 文件", file=sys.stderr)
        return 1

    pw = args.password
    if not args.session_cookie and not pw:
        pw = getpass.getpass(f"请输入管理员 {args.username} 的登录口令: ")

    opener, jar = build_opener()
    try:
        who = login_platform_admin(
            opener,
            jar,
            origin=args.origin,
            username=args.username,
            password=pw,
            session_cookie=args.session_cookie,
        )
    except Exception as exc:
        print(f"[pypi-import] 登录鉴权失败: {exc}", file=sys.stderr)
        return 1

    print(
        f"[pypi-import] 已认证管理员 {who.get('username')}，准备向 {args.origin.rstrip('/')} 导入 {len(pkg_files)} 个 Python 包…"
    )
    ok_cnt, fail_cnt = upload_batches(
        opener,
        origin=args.origin,
        files=pkg_files,
        batch_size=args.batch_size,
    )
    print(f"[pypi-import] 完成: 成功 {ok_cnt} 个, 失败 {fail_cnt} 个")
    return 0 if fail_cnt == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
