#!/usr/bin/env python3
"""镜像构建期预烘焙黄金工作台 Profile（/opt/dsh-web/golden-profile）。

原理：
1. 在本机 127.0.0.1 临时启动零公网依赖的内存 npm 只读源，直接索引 /opt/dsh-web/market-bundles/*.tgz；
2. 以非 root 用户一次性将 6 个系统骨架插件（DSH_PLUGINS）与 plugins-manifest.json 中全部 default_enabled=true
   的默认办公插件（共 10 款，含 dsh-univer-office 等）预装进黄金 web profile；
3. 移除临时锁文件中的本机临时端口痕迹并写入 .golden-meta.json 与 .bundle-sha256，清理 pnpm 临时 store 避免镜像体积膨胀；
4. 运行期新用户首启、平台升级或点击「重置插件运行环境」时，直接秒级拷贝黄金 Profile（< 0.4s，0 次 pnpm 调用）。
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
from pathlib import Path
import shutil
import socketserver
import subprocess
import tarfile
import tempfile
import threading
import urllib.parse

BUNDLES_DIR = Path("/opt/dsh-web/market-bundles")
MANIFEST_PATH = Path("/opt/dsh-web/plugins-manifest.json")
SYS_PLUGINS_DIR = Path("/opt/dsh-plugins")
GOLDEN_OUT_DIR = Path("/opt/dsh-web/golden-profile")
DEFAULT_SYS_PLUGINS = [
    "dsh-web-nav",
    "dsh-web-library",
    "dsh-web-market",
    "dsh-web-browser-sidebar",
    "dsh-web-entry-menu",
    "dsh-web-default-model",
]


def _index_local_tarballs(bundles_dir: Path) -> tuple[dict[str, dict], dict[str, Path]]:
    packages: dict[str, dict] = {}
    tarballs: dict[str, Path] = {}
    for tgz in sorted(bundles_dir.glob("*.tgz")):
        raw = tgz.read_bytes()
        shasum = hashlib.sha1(raw).hexdigest()
        integrity = "sha512-" + base64.b64encode(hashlib.sha512(raw).digest()).decode("ascii")
        with tarfile.open(tgz, "r:gz") as tf:
            fp = tf.extractfile("package/package.json")
            if fp is None:
                continue
            meta = json.loads(fp.read().decode("utf-8"))
        name = str(meta.get("name") or "").strip()
        ver = str(meta.get("version") or "").strip()
        if not name or not ver:
            continue
        tarballs[tgz.name] = tgz
        pkg_doc = packages.setdefault(
            name,
            {
                "_id": name,
                "name": name,
                "dist-tags": {"latest": ver},
                "versions": {},
            },
        )
        ver_meta = dict(meta)
        ver_meta["_id"] = f"{name}@{ver}"
        ver_meta["dist"] = {
            "tarball_file": tgz.name,
            "shasum": shasum,
            "integrity": integrity,
        }
        pkg_doc["versions"][ver] = ver_meta
        pkg_doc["dist-tags"]["latest"] = ver
    return packages, tarballs


def main() -> None:
    if not BUNDLES_DIR.is_dir() or not MANIFEST_PATH.is_file():
        raise SystemExit("缺少 /opt/dsh-web/market-bundles 或 plugins-manifest.json")

    manifest_data = json.loads(MANIFEST_PATH.read_text("utf-8"))
    default_plugins: list[tuple[str, str]] = []
    for p in manifest_data.get("plugins") or []:
        if isinstance(p, dict) and p.get("default_enabled") is True and p.get("id") and p.get("version"):
            default_plugins.append((str(p["id"]), str(p["version"])))

    packages, tarballs = _index_local_tarballs(BUNDLES_DIR)

    class LocalNpmHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            raw_path = urllib.parse.unquote(self.path.split("?", 1)[0]).lstrip("/")
            if raw_path == "-/ping":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b"{}")
                return
            if raw_path.startswith("-/tarballs/"):
                fname = raw_path[len("-/tarballs/") :]
                tpath = tarballs.get(fname)
                if tpath is None or not tpath.is_file():
                    self.send_response(404)
                    self.end_headers()
                    return
                body = tpath.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            doc = packages.get(raw_path)
            if doc is None:
                self.send_response(404)
                self.end_headers()
                return
            host_hdr = self.headers.get("Host") or f"127.0.0.1:{self.server.server_port}"
            rendered = json.loads(json.dumps(doc))
            for vmeta in rendered["versions"].values():
                tf_name = vmeta["dist"].pop("tarball_file")
                vmeta["dist"]["tarball"] = f"http://{host_hdr}/-/tarballs/{urllib.parse.quote(tf_name)}"
            payload = json.dumps(rendered, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    class ReusableTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
        allow_reuse_address = True
        daemon_threads = True

    # 直接使用 /tmp/dsh-gb-xxxx 作为临时 HOME，使 .dsh/profiles/web 路径深度固定为 5 层，
    # 与运行期 /home/dsh/.dsh/profiles/web 完全一致（file+..+..+..+..+..+opt+dsh-plugins+*）。
    stage_root = Path(tempfile.mkdtemp(prefix="dsh-gb-", dir="/tmp"))
    srv = ReusableTCPServer(("127.0.0.1", 0), LocalNpmHandler)
    port = srv.server_address[1]
    srv_thread = threading.Thread(target=srv.serve_forever, daemon=True)
    srv_thread.start()

    try:
        fake_home = stage_root
        dsh_home = fake_home / ".dsh"
        dsh_home.mkdir(parents=True, exist_ok=True)
        pnpm_store_dir = Path(os.environ.get("NPM_CONFIG_STORE_DIR") or "/opt/dsh-web/pnpm-store")
        pnpm_store_dir.mkdir(parents=True, exist_ok=True)
        (fake_home / ".npmrc").write_text(
            f"ignore-workspace-root-check=true\nstore-dir={pnpm_store_dir}\nregistry=http://127.0.0.1:{port}\n"
            "fetch-retries=1\nprefer-offline=true\npackage-import-method=clone-or-copy\nverify-store-integrity=false\n",
            encoding="utf-8",
        )
        env = {
            **os.environ,
            "HOME": str(fake_home),
            "DSH_HOME": str(dsh_home),
            "NPM_CONFIG_STORE_DIR": str(pnpm_store_dir),
            "npm_config_store_dir": str(pnpm_store_dir),
            "npm_config_registry": f"http://127.0.0.1:{port}",
            "DSH_TELEMETRY_DISABLED": "1",
        }

        installed_sys: list[str] = []
        for spkg in DEFAULT_SYS_PLUGINS:
            sdir = SYS_PLUGINS_DIR / spkg
            if not sdir.is_dir():
                raise RuntimeError(f"系统骨架插件目录缺失: {sdir}")
            print(f"[golden-profile] 预装系统插件 {spkg} ...", flush=True)
            subprocess.run(
                ["dsh", "plugin", "--profile", "web", "add", "-w", f"file://{sdir}/"],
                env=env,
                check=True,
            )
            installed_sys.append(spkg)

        installed_defaults: dict[str, str] = {}
        for pid, pver in default_plugins:
            spec = f"{pid}@{pver}"
            print(f"[golden-profile] 预装默认离线插件 {spec} ...", flush=True)
            subprocess.run(
                ["dsh", "plugin", "--profile", "web", "add", "-w", spec],
                env=env,
                check=True,
            )
            installed_defaults[pid] = pver

        built_prof = dsh_home / "profiles" / "web"
        if not (built_prof / "package.json").is_file():
            raise RuntimeError("黄金 Profile 构建后缺少 package.json")

        # 预置工作台默认用户偏好（浅色外观、新标签页打开链接、紧凑性能计量、工作步骤展示默认最简「简洁 compact」）
        patch_yml = built_prof / "cordis.patch.yml"
        existing_patch = patch_yml.read_text("utf-8") if patch_yml.is_file() else ""
        if "id: ui-chat" not in existing_patch:
            default_patch_block = (
                "# Your patch layer for this dsh profile, applied after every bundle layer:\n"
                "# a top-level YAML array of loader patch entries (id-targeted config\n"
                "# overrides, disables, and insert lists; `!!js` expressions allowed).\n"
                "- id: ui-theme\n"
                '  name: "@deepseek-ai/dsh-client-ui-theme"\n'
                "  config:\n"
                "    preference: light\n"
                "- id: ui-chat\n"
                '  name: "@deepseek-ai/dsh-client-ui-chat"\n'
                "  config:\n"
                "    linkOpening: new-tab\n"
                "    performanceUsage: compact\n"
                "    transcriptView: compact\n"
            )
            patch_yml.write_text(default_patch_block, encoding="utf-8")

        # 移除包含临时回环端口的 lockfile 与构建日志，并将 .modules.yaml 默认源归一化为内网 verdaccio
        for lock_rel in ("pnpm-lock.yaml", "node_modules/.pnpm/lock.yaml"):
            lp = built_prof / lock_rel
            if lp.is_file():
                lp.unlink()
        shutil.rmtree(built_prof / ".plugin-manager" / "logs", ignore_errors=True)
        modules_yaml = built_prof / "node_modules" / ".modules.yaml"
        if modules_yaml.is_file():
            raw_mod = modules_yaml.read_text("utf-8")
            modules_yaml.write_text(
                raw_mod.replace(f"http://127.0.0.1:{port}/", "http://verdaccio:4873/").replace(
                    f"http://127.0.0.1:{port}", "http://verdaccio:4873"
                ),
                encoding="utf-8",
            )

        bundle_sha = ""
        sha_file = BUNDLES_DIR / ".bundle-sha256"
        if sha_file.is_file():
            bundle_sha = sha_file.read_text("utf-8").strip()

        (built_prof / ".bundle-sha256").write_text(bundle_sha + "\n", encoding="utf-8")
        (built_prof / ".golden-meta.json").write_text(
            json.dumps(
                {
                    "bundle_sha256": bundle_sha,
                    "system_plugins": installed_sys,
                    "default_plugins": installed_defaults,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

        GOLDEN_OUT_DIR.mkdir(parents=True, exist_ok=True)
        for existing in list(GOLDEN_OUT_DIR.iterdir()):
            if existing.is_dir() and not existing.is_symlink():
                shutil.rmtree(existing)
            else:
                existing.unlink()
        for item in list(built_prof.iterdir()):
            shutil.move(str(item), str(GOLDEN_OUT_DIR / item.name))
        print(
            f"[golden-profile] 预烘焙完成：{len(installed_sys)} 个系统件 + {len(installed_defaults)} 个默认插件 -> {GOLDEN_OUT_DIR}",
            flush=True,
        )
    finally:
        srv.shutdown()
        srv.server_close()
        shutil.rmtree(stage_root, ignore_errors=True)


if __name__ == "__main__":
    main()
