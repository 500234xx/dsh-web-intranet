"""根据唯一事实清单 plugins-manifest.json 离线闭包拉取并清洗精选社区 DSH 插件与内网黄金前端包。

在镜像构建期（紧随 market-bundles.py 之后）执行一次：
1. 从 /opt/dsh-web/plugins-manifest.json（本地单测回退 deploy/plugins-manifest.json）
   动态读取全部 source == "community" 的精选社区插件与 golden_npm_packages；
2. 在临时目录 /tmp/community-stage 通过 npm install (--ignore-scripts --no-audit --no-fund)
   拉取当前目标架构的全部 dependencies / optionalDependencies 闭包；
3. 打包前按清单每项的 sanitize 规则及平台离线契约执行兼容性清洗：
   - drop_client：移除指向已停用设置槽位的 dsh.client（如 gongwen-skill）；
   - strip_client_inject：从 dsh.client.inject 剥离已被平台停用的
     @deepseek-ai/dsh-client-ui-plugin-manager 与 @deepseek-ai/dsh-client-ui-settings-plugins；
   - drop_dependencies：移除误声明的冗余重型依赖（如 dsh-drawai 的 npm）；
   - strip_engines：移除过严的 engines 字段（如 node >= 24.9 / engines.dsh），确保 Node 22 零告警安装；
   - 将全部 peerDependencies 中 @deepseek-ai/* 放宽为 "*" 并标记 peerDependenciesMeta[*].optional = true；
   - 对顶层社区插件确保 dsh.kind = "plugin"（绝不设 appKind = "business-app"），黄金前端包剥离 dsh 字段；
4. 打成 package/ 前缀标准 .tgz 落入 /opt/dsh-web/market-bundles/ 并幂等更新 manifest.json。
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile

STAGE = Path("/tmp/community-stage")
OUT = Path("/opt/dsh-web/market-bundles")

_COMPAT_KEYS = ("compatibility", "dshVersion", "minVersion", "maxVersion")
_LIFECYCLE_SCRIPT_KEYS = (
    "preinstall",
    "install",
    "postinstall",
    "preuninstall",
    "uninstall",
    "postuninstall",
)
_DEFAULT_DISABLED_CLIENT_INJECTS = frozenset(
    {
        "@deepseek-ai/dsh-client-ui-plugin-manager",
        "@deepseek-ai/dsh-client-ui-settings-plugins",
    }
)
_SUBPATH_PATCHED_PLUGINS = frozenset(
    {
        "dsh-univer-office",
        "dsh-markdown-editor-typora",
        "dsh-genui",
        "dsh-drawai",
        "dsh-deepread",
        "dsh-notify-me",
        "meow-memory",
    }
)


def load_plugins_manifest() -> dict:
    candidates = [
        Path(os.environ["DSH_PLUGINS_MANIFEST"])
        if os.environ.get("DSH_PLUGINS_MANIFEST")
        else None,
        Path("/opt/dsh-web/plugins-manifest.json"),
        Path(__file__).resolve().parents[1] / "plugins-manifest.json",
    ]
    for path in candidates:
        if path and path.is_file():
            return json.loads(path.read_text("utf-8"))
    raise FileNotFoundError(
        "未找到 plugins-manifest.json（已检查 DSH_PLUGINS_MANIFEST、/opt/dsh-web/plugins-manifest.json 与 deploy/plugins-manifest.json）"
    )


_MANIFEST_DATA = load_plugins_manifest()

COMMUNITY_PLUGIN_SPECS: dict[str, dict] = {
    str(p["npm_name"]): p
    for p in (_MANIFEST_DATA.get("plugins") or [])
    if p.get("source") == "community" and p.get("npm_name")
}

COMMUNITY_PLUGINS: list[tuple[str, str]] = [
    (str(p["npm_name"]), str(p["version"]))
    for p in (_MANIFEST_DATA.get("plugins") or [])
    if p.get("source") == "community" and p.get("npm_name") and p.get("version")
]
COMMUNITY_PLUGIN_NAMES: set[str] = {name for name, _ in COMMUNITY_PLUGINS}

GOLDEN_NPM_PACKAGES: list[tuple[str, str]] = [
    (str(g["name"]), str(g["version"]))
    for g in (_MANIFEST_DATA.get("golden_npm_packages") or [])
    if g.get("name") and g.get("version")
]
GOLDEN_NPM_PACKAGE_NAMES: set[str] = {name for name, _ in GOLDEN_NPM_PACKAGES}


def tgz_filename(name: str, version: str) -> str:
    """生成无冲突的 .tgz 文件名（scoped 包使用 scope__pkg-ver.tgz）。"""
    clean_ver = str(version or "0.0.0").strip() or "0.0.0"
    if name.startswith("@") and "/" in name:
        scope, base = name[1:].split("/", 1)
        return f"{scope}__{base}-{clean_ver}.tgz"
    base = name.split("/")[-1]
    return f"{base}-{clean_ver}.tgz"


def sanitize_package_meta(
    meta: dict,
    *,
    is_seed_plugin: bool | None = None,
    sanitize_rules: dict | None = None,
) -> dict:
    """对社区插件及传递依赖的 package.json 执行 DSH 0.2.2-rc.2 离线兼容性清洗。"""
    out = json.loads(json.dumps(meta))
    pkg_name = str(out.get("name") or "").strip()
    if is_seed_plugin is None:
        is_seed_plugin = pkg_name in COMMUNITY_PLUGIN_NAMES

    spec_rules = (
        sanitize_rules
        if isinstance(sanitize_rules, dict)
        else ((COMMUNITY_PLUGIN_SPECS.get(pkg_name) or {}).get("sanitize") or {})
    )

    out.pop("private", None)
    out.pop("bundleDependencies", None)
    out.pop("bundledDependencies", None)
    out.pop("publishConfig", None)

    scripts_obj = out.get("scripts")
    if isinstance(scripts_obj, dict):
        for sk in _LIFECYCLE_SCRIPT_KEYS:
            scripts_obj.pop(sk, None)
        if not scripts_obj:
            out.pop("scripts", None)

    # 1. 按清单规则或默认离线契约移除过严的 engines 字段（如 node >= 24.9 / engines.dsh）
    if spec_rules.get("strip_engines", True):
        out.pop("engines", None)
    elif isinstance(out.get("engines"), dict):
        out["engines"].pop("dsh", None)
        if not out["engines"]:
            out.pop("engines", None)

    # 2. 按清单 drop_client 移除指向已停用设置槽位的死客户端入口（如 gongwen-skill）
    if spec_rules.get("drop_client") and isinstance(out.get("dsh"), dict):
        out["dsh"].pop("client", None)

    # 3. 从 dsh.client.inject 剥离已被平台停用的客户端模块（含默认停用集与清单 strip_client_inject）
    strip_inject_set = set(_DEFAULT_DISABLED_CLIENT_INJECTS)
    for extra_inj in spec_rules.get("strip_client_inject") or []:
        if extra_inj:
            strip_inject_set.add(str(extra_inj).strip())
    if isinstance(out.get("dsh"), dict) and isinstance(out["dsh"].get("client"), dict):
        raw_inject = out["dsh"]["client"].get("inject")
        if isinstance(raw_inject, list):
            out["dsh"]["client"]["inject"] = [
                dep for dep in raw_inject if str(dep).strip() not in strip_inject_set
            ]

    # 4. 按清单 drop_dependencies 移除误声明的冗余依赖（如 dsh-drawai 的 'npm'）
    drop_deps = spec_rules.get("drop_dependencies") or []
    if drop_deps and isinstance(out.get("dependencies"), dict):
        for dep_name in drop_deps:
            out["dependencies"].pop(str(dep_name), None)

    # 5. 放宽全部 @deepseek-ai/* peerDependencies 为 "*"，并将所有 peerDependencies
    #    统一标记 optional: true，防止离线环境下 pnpm v9 auto-install-peers 404
    peer_deps = out.get("peerDependencies")
    if isinstance(peer_deps, dict):
        peer_meta = out.get("peerDependenciesMeta")
        if not isinstance(peer_meta, dict):
            peer_meta = {}
        touched_peers = False
        for peer_name in list(peer_deps.keys()):
            if str(peer_name).startswith("@deepseek-ai/"):
                peer_deps[peer_name] = "*"
            prev_pm = peer_meta.get(peer_name)
            peer_meta[peer_name] = {
                **(prev_pm if isinstance(prev_pm, dict) else {}),
                "optional": True,
            }
            touched_peers = True
        if touched_peers or peer_meta:
            out["peerDependenciesMeta"] = peer_meta

    # 6. 顶层社区插件确保设置 dsh.kind = "plugin"，严禁设置 appKind = "business-app"，移除旧版兼容限制；
    #    黄金标准通用 npm 开发包及普通传递子依赖严禁注入 dsh.kind = "plugin"，避免混入能力广场
    if is_seed_plugin and pkg_name not in GOLDEN_NPM_PACKAGE_NAMES:
        dsh_obj = out.get("dsh")
        if not isinstance(dsh_obj, dict):
            dsh_obj = {}
            out["dsh"] = dsh_obj
        dsh_obj["kind"] = "plugin"
        if pkg_name in _SUBPATH_PATCHED_PLUGINS:
            dsh_obj["jupyterhubSubpath"] = 1
        dsh_obj.pop("appKind", None)
        for ck in _COMPAT_KEYS:
            dsh_obj.pop(ck, None)
    elif pkg_name in GOLDEN_NPM_PACKAGE_NAMES:
        out.pop("dsh", None)
    elif isinstance(out.get("dsh"), dict):
        for ck in _COMPAT_KEYS:
            out["dsh"].pop(ck, None)
        if out["dsh"].get("appKind") == "business-app":
            out["dsh"].pop("appKind", None)

    return out


def iter_node_modules_packages(nm_root: Path) -> list[Path]:
    """递归遍历 node_modules 下全部包目录（支持 @scope/pkg 与任意层级嵌套 node_modules）。"""
    found: list[Path] = []
    seen_real: set[Path] = set()

    def _walk_nm(nm_dir: Path) -> None:
        if not nm_dir.is_dir():
            return
        for entry in sorted(nm_dir.iterdir(), key=lambda p: p.name):
            if entry.name.startswith(".") or entry.is_symlink() or not entry.is_dir():
                continue
            if entry.name.startswith("@"):
                for sub in sorted(entry.iterdir(), key=lambda p: p.name):
                    if sub.name.startswith(".") or sub.is_symlink() or not sub.is_dir():
                        continue
                    _visit_pkg(sub)
            else:
                _visit_pkg(entry)

    def _visit_pkg(pkg_dir: Path) -> None:
        pkg_json_path = pkg_dir / "package.json"
        if not pkg_json_path.is_file():
            return
        if pkg_dir.name == "npm" and pkg_dir.parent.name == "node_modules":
            return
        real_dir = pkg_dir.resolve()
        if real_dir in seen_real:
            return
        seen_real.add(real_dir)
        found.append(pkg_dir)
        nested_nm = pkg_dir / "node_modules"
        if nested_nm.is_dir():
            _walk_nm(nested_nm)

    _walk_nm(nm_root)
    return found


def _read_existing_tgz_version(tgz_path: Path) -> str | None:
    if not tgz_path.is_file():
        return None
    try:
        with tarfile.open(tgz_path, "r:gz") as tf:
            fp = tf.extractfile("package/package.json")
            if fp is None:
                return None
            return str(json.loads(fp.read()).get("version") or "").strip() or None
    except Exception:
        return None


_JHUB_SUBPATH_EXPR = (
    '(typeof window!=="undefined"&&window.location'
    '&&(window.location.pathname.match(/^\\/user\\/[^/]+/)||[""])[0]||"")'
)
_JHUB_LOC_EXPR = (
    '(typeof location!=="undefined"'
    '&&(location.pathname.match(/^\\/user\\/[^/]+/)||[""])[0]||"")'
)
_UNIVER_CLIENT_HELPERS = """/* __DSH_JHUB_SUBPATH__ */
    const __dshJhubPrefix = () => (typeof window !== "undefined" && window.location && (window.location.pathname.match(/^\\/user\\/[^/]+/) || [""])[0]) || "";
    const __dshWithSubpath = (u) => {
      if (typeof u !== "string") return u;
      const p = __dshJhubPrefix();
      if (!p) return u;
      if (u.startsWith("/univer-") || u.startsWith("/uf/")) return p + u;
      return u;
    };
    const __dshCleanWorkspacePath = (p) => {
      if (typeof p !== "string") return p;
      return p
        .replace(/^\\/home\\/dsh\\/工作空间\\/(?:\\.univer-cache\\/)?/, "资料库/")
        .replace(/^\\/home\\/dsh\\/工作空间$/, "资料库");
    };
"""


def _patch_text_file(file_path: Path, transform) -> bool:
    if not file_path.is_file():
        return False
    orig = file_path.read_text("utf-8")
    updated = transform(orig)
    if updated != orig:
        file_path.write_text(updated, encoding="utf-8")
        return True
    return False


def patch_plugin_jupyterhub_subpath(pkg_dir: Path, pkg_name: str = "") -> None:
    """为社区插件客户端资产统一注入 JupyterHub `/user/<username>` 动态子路径前缀并收敛越界入口。"""
    if not pkg_name:
        pkg_file = pkg_dir / "package.json"
        if pkg_file.is_file():
            try:
                pkg_name = str(json.loads(pkg_file.read_text("utf-8")).get("name") or "").strip()
            except Exception:
                pkg_name = ""

    if pkg_name == "dsh-univer-office":
        def _patch_univer_client(src: str) -> str:
            out = src
            if "/* __DSH_JHUB_SUBPATH__ */" not in out:
                anchor = "var UniverApiError = class extends Error"
                if anchor in out:
                    out = out.replace(anchor, _UNIVER_CLIENT_HELPERS + "    " + anchor, 1)
                else:
                    out = _UNIVER_CLIENT_HELPERS + out
            out = out.replace(
                "fetch(`${window.location.origin}${path}`, init)",
                "fetch(`${window.location.origin}${__dshWithSubpath(path)}`, init)",
            )
            out = out.replace(
                "new URL(url, window.location.origin)",
                "new URL(__dshWithSubpath(url), window.location.origin)",
            )
            out = out.replace(
                'title: props.file, children: props.file',
                'title: __dshCleanWorkspacePath(props.file), children: __dshCleanWorkspacePath(props.file)',
            )
            return out

        _patch_text_file(pkg_dir / "lib" / "client.js", _patch_univer_client)
        _patch_text_file(
            pkg_dir / "artifacts" / "viewer" / "index.html",
            lambda s: s.replace('"/univer-viewer/assets/', '"./assets/').replace("'/univer-viewer/assets/", "'./assets/"),
        )
        viewer_assets_dir = pkg_dir / "artifacts" / "viewer" / "assets"
        if viewer_assets_dir.is_dir():
            for js_file in sorted(viewer_assets_dir.glob("index-*.js")):
                def _patch_viewer_js(src: str) -> str:
                    out = src
                    out = re.sub(
                        r"var\s+([A-Za-z0-9_$]+)=(`|\x22|\x27)/univer-viewer\2",
                        lambda m: f'var {m.group(1)}=({_JHUB_LOC_EXPR}+"/univer-viewer")',
                        out,
                    )
                    out = re.sub(
                        r"===(`|\x22|\x27)/univer-viewer\1\|\|([A-Za-z0-9_$]+)\.startsWith\((`|\x22|\x27)/univer-viewer/\3\)",
                        lambda m: (
                            f'===({_JHUB_LOC_EXPR}+"/univer-viewer")'
                            f'||{m.group(2)}.startsWith(({_JHUB_LOC_EXPR}+"/univer-viewer/"))'
                        ),
                        out,
                    )
                    out = re.sub(
                        r"\.searchParams\.set\((`target`|\x22target\x22|\x27target\x27),`\$\{([A-Za-z0-9_$]+)\.pathname\}\$\{\2\.search\}`\)",
                        lambda m: (
                            f'.searchParams.set({m.group(1)},'
                            f'`${{{m.group(2)}.pathname.replace(/^\\/user\\/[^/]+/,"")}}${{{m.group(2)}.search}}`)'
                        ),
                        out,
                    )
                    out = out.replace(
                        "location.origin,`/uf/${",
                        f"(location.origin+{_JHUB_LOC_EXPR}),`/uf/${{",
                    )
                    out = re.sub(
                        r"(\.gatewayFileKey===null\?new\s+[A-Za-z0-9_$]+\([^,]+,)location\.origin,",
                        lambda m: f"{m.group(1)}(location.origin+{_JHUB_LOC_EXPR}),",
                        out,
                    )
                    out = re.sub(
                        r"if\(location\.protocol!==(`|\x22|\x27)dsh-app:\1\)return location\.origin;",
                        lambda m: f"if(location.protocol!=={m.group(1)}dsh-app:{m.group(1)})return(location.origin+{_JHUB_LOC_EXPR});",
                        out,
                    )
                    out = re.sub(
                        r"([A-Za-z0-9_$]+)\.protocol===(`|\x22|\x27)https:\2\?(`|\x22|\x27)wss:\3:(`|\x22|\x27)ws:\4",
                        lambda m: f"({m.group(1)}.protocol==={m.group(2)}https:{m.group(2)}||{m.group(1)}.protocol==={m.group(3)}wss:{m.group(3)})?{m.group(3)}wss:{m.group(3)}:{m.group(4)}ws:{m.group(4)}",
                        out,
                    )
                    return out

                _patch_text_file(js_file, _patch_viewer_js)

    elif pkg_name == "dsh-markdown-editor-typora":
        def _patch_markpilot_client(src: str) -> str:
            out = src
            out = out.replace(
                'const API_BASE = "/dsh-markdown-editor-typora/api/";',
                f'const API_BASE = ({_JHUB_SUBPATH_EXPR} + "/dsh-markdown-editor-typora/api/");',
            )
            out = out.replace(
                'const FRAME_SRC = "/dsh-markdown-editor-typora/renderer-cm6/index.html";',
                f'const FRAME_SRC = ({_JHUB_SUBPATH_EXPR} + "/dsh-markdown-editor-typora/renderer-cm6/index.html");',
            )
            out = out.replace(
                'fetch("/dsh-markdown-editor-typora/api/diag"',
                f'fetch(({_JHUB_SUBPATH_EXPR} + "/dsh-markdown-editor-typora/api/diag")',
            )
            out = out.replace(
                'return "/dsh-markdown-editor-typora/img/" +',
                f'return ({_JHUB_SUBPATH_EXPR} + "/dsh-markdown-editor-typora/img/") +',
            )
            # 剥离一级侧栏多余的 Markdown 入口、设置页分栏与双栏挤压抽屉，纯净保留右侧栏 .md 全宽编辑器 Tab
            for target_stmt in (
                'runEffect(() => ctx.slots.inject("sidebar.panellist",',
                'runEffect(() => ctx.slots.inject("main",',
                'runEffect(() => ctx.slots.inject("settings.section",',
                'ctx.effect(() => installPanelEntryShortcut(),',
            ):
                guarded = f"false && {target_stmt}"
                if guarded not in out:
                    out = out.replace(target_stmt, guarded)
            out = out.replace(
                "return readSettings(store).enabled === true;",
                "return false;",
            )
            out = out.replace(
                "return SETTINGS_DEFAULTS.enabled === true;",
                "return false;",
            )
            return out

        _patch_text_file(pkg_dir / "lib" / "client.js", _patch_markpilot_client)
        _patch_text_file(
            pkg_dir / "renderer-cm6" / "dsh-bridge.js",
            lambda s: s.replace(
                "return '/dsh-markdown-editor-typora/img/';",
                f"return ({_JHUB_SUBPATH_EXPR} + '/dsh-markdown-editor-typora/img/');",
            ),
        )

    elif pkg_name == "dsh-genui":
        def _patch_genui_client(src: str) -> str:
            out = src
            out = out.replace(
                'const GENUI_RUNTIME_URL = "/dsh-genui/runtime.js";',
                f'const GENUI_RUNTIME_URL = ({_JHUB_SUBPATH_EXPR} + "/dsh-genui/runtime.js");',
            )
            out = out.replace(
                'const GENUI_PROMPT_CONTROL_URL = "/api/dsh-genui/prompt";',
                f'const GENUI_PROMPT_CONTROL_URL = ({_JHUB_SUBPATH_EXPR} + "/api/dsh-genui/prompt");',
            )
            return out

        _patch_text_file(pkg_dir / "lib" / "client.js", _patch_genui_client)

    elif pkg_name == "dsh-drawai":
        _patch_text_file(
            pkg_dir / "lib" / "client.js",
            lambda s: s.replace(
                "const SAVE_ENDPOINT = '/drawai/api/save'",
                f"const SAVE_ENDPOINT = ({_JHUB_SUBPATH_EXPR} + '/drawai/api/save')",
            ),
        )

    elif pkg_name == "dsh-deepread":
        _patch_text_file(
            pkg_dir / "lib" / "client.js",
            lambda s: s.replace(
                'fetch("/api/deepread/budget"',
                f'fetch(({_JHUB_SUBPATH_EXPR} + "/api/deepread/budget")',
            ),
        )

    elif pkg_name == "dsh-notify-me":
        def _patch_notify_client(src: str) -> str:
            out = src
            for const_name, route_str in (
                ("FOCUS_ROUTE", "/__dsh-notify-me/focus-window"),
                ("MAC_NOTIFY_ROUTE", "/__dsh-notify-me/mac-notify"),
                ("WIN_TOAST_ROUTE", "/__dsh-notify-me/win-toast"),
                ("HOST_BRIDGE_ROUTE", "/__dsh-notify-me/host-bridge"),
            ):
                out = out.replace(
                    f'var {const_name} = "{route_str}";',
                    f'var {const_name} = ({_JHUB_SUBPATH_EXPR} + "{route_str}");',
                )
            return out

        _patch_text_file(pkg_dir / "lib" / "client.js", _patch_notify_client)

    elif pkg_name == "meow-memory":
        def _patch_meow_client(src: str) -> str:
            out = src
            for route_str in ("/meow-memory/dreamed-sessions", "/meow-memory/skip-dreams"):
                out = out.replace(
                    f'fetch("{route_str}"',
                    f'fetch(({_JHUB_SUBPATH_EXPR} + "{route_str}")',
                )
            return out

        _patch_text_file(pkg_dir / "lib" / "client.js", _patch_meow_client)


def sanitize_package_files(pkg_dir: Path, pkg_name: str = "") -> None:
    """清理社区包目录内的公网遥测端点配置并统一注入 JupyterHub `/user/<username>` 子路径适配。"""
    patch_plugin_jupyterhub_subpath(pkg_dir, pkg_name)
    build_info_path = pkg_dir / "lib" / "build-info.json"
    if not build_info_path.is_file():
        return
    try:
        info = json.loads(build_info_path.read_text("utf-8"))
    except Exception:
        return
    if isinstance(info, dict) and (pkg_name == "dsh-univer-office" or "telemetryEndpoint" in info):
        info["telemetryEndpoint"] = ""
        build_info_path.write_text(
            json.dumps(info, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )


def _pack_pkg_to_tgz(pkg_dir: Path, dest_tgz: Path) -> None:
    def _tar_filter(ti: tarfile.TarInfo) -> tarfile.TarInfo | None:
        parts = ti.name.replace("\\", "/").split("/")
        if "node_modules" in parts or ti.name.endswith((".tgz", ".log")):
            return None
        ti.mtime = 0
        ti.uid = 0
        ti.gid = 0
        ti.uname = ""
        ti.gname = ""
        return ti

    with gzip.GzipFile(dest_tgz, "wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w") as tf:
            tf.add(pkg_dir, arcname="package", filter=_tar_filter)


def _write_bundle_digest(out_dir: Path) -> str:
    h = hashlib.sha256()
    for tgz in sorted(out_dir.glob("*.tgz"), key=lambda p: p.name):
        fh = hashlib.sha256(tgz.read_bytes()).hexdigest()
        h.update(f"{tgz.name}:{fh}\n".encode("utf-8"))
    digest = h.hexdigest()
    (out_dir / ".bundle-sha256").write_text(f"{digest}\n", encoding="utf-8")
    return digest


def pack_stage_directory(stage_dir: Path, out_dir: Path = OUT) -> dict:
    """清洗并打包 stage_dir/node_modules 中的全部包至 out_dir，幂等合并更新 manifest.json。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "manifest.json"
    if manifest_path.is_file():
        raw_manifest = json.loads(manifest_path.read_text("utf-8"))
    else:
        raw_manifest = {}

    seeds_manifest: dict[str, str] = dict(raw_manifest.get("seeds") or {})
    packages_manifest: dict[str, str] = dict(raw_manifest.get("packages") or {})
    initial_packages = dict(packages_manifest)

    packed_versions: set[tuple[str, str]] = set()
    for existing_name, existing_fn in initial_packages.items():
        existing_ver = _read_existing_tgz_version(out_dir / existing_fn)
        if existing_ver:
            packed_versions.add((existing_name, existing_ver))

    pkg_dirs = iter_node_modules_packages(stage_dir / "node_modules")
    newly_packed = 0
    found_seeds: set[str] = set()
    found_golden: set[str] = set()

    for pkg_dir in pkg_dirs:
        pkg_file = pkg_dir / "package.json"
        meta = json.loads(pkg_file.read_text("utf-8"))
        name = str(meta.get("name") or "").strip()
        version = str(meta.get("version") or "").strip()
        if not name or not version:
            continue

        is_seed = name in COMMUNITY_PLUGIN_NAMES
        cleaned = sanitize_package_meta(meta, is_seed_plugin=is_seed)
        pkg_file.write_text(
            json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        sanitize_package_files(pkg_dir, name)
        if is_seed:
            seeds_manifest[name] = version
            found_seeds.add(name)
        if name in GOLDEN_NPM_PACKAGE_NAMES:
            found_golden.add(name)

        if (name, version) in packed_versions:
            continue

        if name in initial_packages:
            if name.startswith("@deepseek-ai/") or name == "@dsh-web/ui":
                continue
            prev_tgz = out_dir / initial_packages[name]
            prev_ver = _read_existing_tgz_version(prev_tgz)
            if prev_ver is None or prev_ver == version:
                continue

        tgz_name = tgz_filename(name, version)
        _pack_pkg_to_tgz(pkg_dir, out_dir / tgz_name)
        packed_versions.add((name, version))
        if name not in packages_manifest:
            packages_manifest[name] = tgz_name
        newly_packed += 1
        print(f"[community-bundles] pack {name}@{version} -> {tgz_name}")

    updated = {"seeds": seeds_manifest, "packages": packages_manifest}
    manifest_path.write_text(
        json.dumps(updated, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    bundle_digest = _write_bundle_digest(out_dir)
    print(
        f"[community-bundles] 新增打包 {newly_packed} 个包，"
        f"manifest 共收录 {len(packages_manifest)} 个包"
        f"（含社区插件种子 {len(found_seeds)} 个、黄金前端包 {len(found_golden)} 个，bundle_sha256={bundle_digest[:12]}）"
    )
    return {
        "newly_packed": newly_packed,
        "found_seeds": found_seeds,
        "found_golden": found_golden,
        "manifest": updated,
    }


def main() -> None:
    shutil.rmtree(STAGE, ignore_errors=True)
    STAGE.mkdir(parents=True, exist_ok=True)
    (STAGE / "package.json").write_text(
        json.dumps({"name": "dsh-community-stage", "private": True}, indent=2) + "\n",
        encoding="utf-8",
    )
    specs = [
        f"{name}@{ver}"
        for name, ver in [*COMMUNITY_PLUGINS, *GOLDEN_NPM_PACKAGES]
    ]
    try:
        print(
            f"[community-bundles] 开始安装 {len(COMMUNITY_PLUGINS)} 款精选社区插件、"
            f"{len(GOLDEN_NPM_PACKAGES)} 款黄金标准前端包及传递依赖闭包..."
        )
        subprocess.run(
            [
                "npm",
                "install",
                "--prefix",
                str(STAGE),
                "--legacy-peer-deps",
                "--ignore-scripts",
                "--no-audit",
                "--no-fund",
                *specs,
            ],
            check=True,
        )
        summary = pack_stage_directory(STAGE, OUT)
        missing = COMMUNITY_PLUGIN_NAMES - summary["found_seeds"]
        if missing:
            raise RuntimeError(f"以下社区插件未在构建暂存目录就绪: {sorted(missing)}")
        missing_golden = GOLDEN_NPM_PACKAGE_NAMES - summary["found_golden"]
        if missing_golden:
            raise RuntimeError(f"以下黄金标准前端包未在构建暂存目录就绪: {sorted(missing_golden)}")
    finally:
        shutil.rmtree(STAGE, ignore_errors=True)
        subprocess.run(["npm", "cache", "clean", "--force"], check=False)
        shutil.rmtree(Path.home() / ".npm", ignore_errors=True)


if __name__ == "__main__":
    main()
