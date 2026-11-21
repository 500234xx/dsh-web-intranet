"""把 market-bundles 打好的 tgz 发进内网 npm 源，幂等。

部署期在实例镜像的一次性容器里跑（compose 的 market-sync 服务）：
  docker compose up market-sync
verdaccio 已存在的版本跳过；缺发布用户先建一个（内网源 publish
开给 $all，账号只是 npm CLI 要的登录态）。
"""

import base64
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

REG = os.environ.get("DSH_NPM_REGISTRY",
                     "http://verdaccio:4873").rstrip("/")
BUNDLES = Path("/opt/dsh-web/market-bundles")
BOT_USER = "market-bot"
BOT_PW = os.environ.get("MARKET_BOT_PASSWORD", "market-bot-pw")


def http(method: str, path: str, body=None, token: str | None = None):
    req = urllib.request.Request(
        f"{REG}{path}", method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"content-type": "application/json",
                 **({"authorization": f"Bearer {token}"}
                    if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:
            return e.code, {}


def ensure_bot() -> None:
    status, body = http(
        "PUT", f"/-/user/org.couchdb.user:{BOT_USER}",
        {"name": BOT_USER, "password": BOT_PW})
    if status in (200, 201):
        print(f"[market-publish] 发布用户 {BOT_USER} 已建")
    elif status == 409:
        pass  # 已存在
    else:
        print(f"[market-publish] 建发布用户返回 {status}: {body}")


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


def main() -> int:
    ensure_bot()
    auth = base64.b64encode(f"{BOT_USER}:{BOT_PW}".encode()).decode()
    npmrc = Path("/tmp/market-npmrc")
    npmrc.write_text(f"//{REG.split('://', 1)[1]}/:_auth={auth}\n")

    tgzs = sorted(BUNDLES.glob("*.tgz"))
    if not tgzs:
        print("[market-publish] market-bundles 里没有 tgz")
        return 1
    # 先收集要发的版本；同版本但 dsh 展示元数据变了的
    # （富化过的市场包）先 unpublish 再重发，其余幂等跳过
    want = {t: tgz_meta(t) for t in tgzs}
    have_cache: dict[str, dict] = {}
    ok = skipped = failed = 0
    for t, meta in want.items():
        name, ver = meta["name"], meta["version"]
        if name not in have_cache:
            have_cache[name] = published_meta(name)
        remote = have_cache[name].get(ver)
        if remote is not None:
            if (remote.get("dsh") or {}) == (meta.get("dsh") or {}):
                skipped += 1
                continue
            u = subprocess.run(
                ["npm", "unpublish", f"{name}@{ver}", "--force",
                 "--registry", REG, "--userconfig", str(npmrc)],
                capture_output=True, text=True)
            if u.returncode != 0:
                tail = (u.stderr or u.stdout).strip().splitlines()
                print(f"[market-publish] {name}@{ver} 撤版失败:"
                      f" {tail[-1] if tail else '?'}")
                failed += 1
                continue
            print(f"[market-publish] {name}@{ver} 元数据变了，重发")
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
