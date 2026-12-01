"""把 market-bundles 打好的 tgz 发进内网 npm 源，幂等。

部署期在实例镜像的一次性容器里跑（compose 的 market-sync 服务）：
  docker compose up market-sync
verdaccio 已存在的版本跳过；通过受控账号 market-bot 获取 Bearer 令牌（:_authToken）完成发布。
"""

import base64
import hashlib
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

REG = os.environ.get("DSH_NPM_REGISTRY",
                     "http://verdaccio:4873").rstrip("/")
BUNDLES = Path("/opt/dsh-web/market-bundles")
BOT_USER = (os.environ.get("MARKET_BOT_USER") or "market-bot").strip() or "market-bot"
BOT_PW = (os.environ.get("MARKET_BOT_PASSWORD") or "").strip()


def http(method: str, path: str, body=None, token: str | None = None,
         extra_headers: dict[str, str] | None = None):
    hdrs = {"content-type": "application/json"}
    if token:
        hdrs["authorization"] = f"Bearer {token}"
    if extra_headers:
        hdrs.update(extra_headers)
    req = urllib.request.Request(
        f"{REG}{path}", method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:
            return e.code, {}


def ensure_bot() -> str:
    payload = {"name": BOT_USER, "password": BOT_PW, "type": "user"}
    user_path = f"/-/user/org.couchdb.user:{urllib.request.quote(BOT_USER, safe='')}"
    status, body = http("PUT", user_path, payload)
    if status in (200, 201):
        print(f"[market-publish] 发布用户 {BOT_USER} 已建")
        return str((body or {}).get("token") or "").strip()
    if status == 409:
        basic = base64.b64encode(f"{BOT_USER}:{BOT_PW}".encode()).decode()
        st2, body2 = http(
            "PUT", f"{user_path}/-rev/undefined", payload,
            extra_headers={"authorization": f"Basic {basic}"})
        if st2 in (200, 201):
            tok = str((body2 or {}).get("token") or "").strip()
            if tok:
                return tok
        st3, body3 = http("POST", "/_session", {"name": BOT_USER, "password": BOT_PW})
        if st3 in (200, 201):
            return str((body3 or {}).get("token") or "").strip()
        return ""
    print(f"[market-publish] 建发布用户返回 {status}: {body}")
    return ""


def published_meta(name: str) -> dict:
    status, body = http("GET", f"/{urllib.request.quote(name, safe='@')}")
    if status != 200:
        return {}
    return body.get("versions") or {}


def tgz_meta(tgz: Path) -> dict:
    import tarfile
    with tarfile.open(tgz) as tf:
        m = tf.extractfile("package/package.json")
        return json.loads(m.read())


def tgz_sha1(tgz: Path) -> str:
    h = hashlib.sha1()
    with tgz.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def force_unpublish(name: str, ver: str, only_version: bool,
                    npmrc: Path, token: str) -> tuple[bool, str]:
    specs = [f"{name}@{ver}"]
    if only_version:
        specs.insert(0, name)
    last_err = "?"
    for spec in specs:
        u = subprocess.run(
            ["npm", "unpublish", spec, "--force",
             "--registry", REG, "--userconfig", str(npmrc)],
            capture_output=True, text=True)
        if u.returncode == 0:
            return True, ""
        tail = (u.stderr or u.stdout).strip().splitlines()
        last_err = tail[-1] if tail else "?"
    if only_version:
        quoted = urllib.request.quote(name, safe="@")
        st, doc = http("GET", f"/{quoted}")
        rev = str((doc or {}).get("_rev") or "").strip() if st == 200 else ""
        if rev:
            basic = base64.b64encode(f"{BOT_USER}:{BOT_PW}".encode()).decode()
            extra = {} if token else {"authorization": f"Basic {basic}"}
            dst, _ = http(
                "DELETE", f"/{quoted}/-rev/{urllib.request.quote(rev, safe='')}",
                token=token or None, extra_headers=extra)
            if dst in (200, 201, 204, 404):
                return True, ""
    return False, last_err


def main() -> int:
    if not BOT_PW:
        print("[market-publish] 未配置 MARKET_BOT_PASSWORD 环境变量，拒绝发布", file=sys.stderr)
        return 1
    token = ensure_bot()
    host = REG.split("://", 1)[1]
    npmrc = Path("/tmp/market-npmrc")
    if token:
        npmrc.write_text(f"//{host}/:_authToken={token}\n")
    else:
        auth = base64.b64encode(f"{BOT_USER}:{BOT_PW}".encode()).decode()
        npmrc.write_text(f"//{host}/:_auth={auth}\n")

    tgzs = sorted(BUNDLES.glob("*.tgz"))
    if not tgzs:
        print("[market-publish] market-bundles 里没有 tgz")
        return 1
    # 先收集要发的版本；同版本但 dsh 或 peerDependenciesMeta 变了的
    # 先 unpublish 再重发，其余幂等跳过
    want = {t: tgz_meta(t) for t in tgzs}
    have_cache: dict[str, dict] = {}
    ok = skipped = failed = 0
    for t, meta in want.items():
        name, ver = meta["name"], meta["version"]
        if name not in have_cache:
            have_cache[name] = published_meta(name)
        remote = have_cache[name].get(ver)
        if remote is not None:
            remote_shasum = str((remote.get("dist") or {}).get("shasum") or "").strip().lower()
            local_shasum = tgz_sha1(t).lower()
            if (
                (remote.get("dsh") or {}, remote.get("peerDependenciesMeta") or {})
                == (meta.get("dsh") or {}, meta.get("peerDependenciesMeta") or {})
                and (not remote_shasum or remote_shasum == local_shasum)
            ):
                skipped += 1
                continue
            only_ver = len(have_cache[name]) <= 1
            unpub_ok, err_msg = force_unpublish(
                name, ver, only_ver, npmrc, token)
            if not unpub_ok:
                print(f"[market-publish] {name}@{ver} 撤版失败: {err_msg}")
                failed += 1
                continue
            if only_ver:
                have_cache[name] = {}
            print(f"[market-publish] {name}@{ver} 元数据或包体已更新，重发")
        r = subprocess.run(
            ["npm", "publish", str(t), "--registry", REG,
             "--userconfig", str(npmrc), "--ignore-scripts"],
            capture_output=True, text=True)
        if r.returncode == 0:
            ok += 1
            have_cache[name][ver] = meta
            print(f"[market-publish] 发布 {name}@{ver}")
        else:
            tail = (r.stderr or r.stdout).strip().splitlines()
            print(f"[market-publish] {name}@{ver} 失败:"
                  f" {tail[-1] if tail else '?'}")
            failed += 1
    print(f"[market-publish] 完成: 新发 {ok}, 已有 {skipped},"
          f" 失败 {failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
