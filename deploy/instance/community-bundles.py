"""构建期离线闭包拉取并清洗 14 款精选通用/政企办公社区 DSH 插件及其全部传递依赖。

在镜像构建期（紧随 market-bundles.py 之后）执行一次：
1. 在临时目录 /tmp/community-stage 通过 npm install (--ignore-scripts --no-audit --no-fund)
   安装 14 款精确版本社区插件及当前目标架构（linux/amd64）的全部 dependencies / optionalDependencies 闭包；
2. 打包前执行关键兼容性清洗：
   - 对 gongwen-skill：剥离 package.json 中的 dsh.client（因其指向底座已停用的 ui-settings-plugins），
     保留其 cordis.patch.yml 宿主工具与 GB/T 9704 公文技能零冲突运行；
   - 对全部 14 款社区插件及子依赖：将 peerDependencies 中所有 @deepseek-ai/* 版本范围统一放宽为 "*"，
     并在 peerDependenciesMeta 标记 {"optional": true}；对顶层插件确保 dsh.kind = "plugin"
     （绝不设置 appKind = "business-app"），移除旧版 compatibility / engines.dsh 版本限制；
3. 遍历 node_modules（含 @scope/pkg 与嵌套 node_modules），将尚未收录的包打成 package/ 前缀的
   标准 .tgz 落入 /opt/dsh-web/market-bundles/ 并更新 manifest.json；
4. 彻底清理 /tmp/community-stage 与 npm 缓存，交由部署期 market-publish.py 统一发布至内网 verdaccio。
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import tarfile

STAGE = Path("/tmp/community-stage")
OUT = Path("/opt/dsh-web/market-bundles")

COMMUNITY_PLUGINS: list[tuple[str, str]] = [
    # 默认开启组（4 个社区包；另 2 个官方包已由 market-bundles.py 打包）
    ("dsh-genui", "0.3.4"),
    ("dsh-message-rewind", "1.4.1"),
    ("@showin2333/dsh-plugin-share-image", "1.1.3"),
    ("dsh-office-tools", "1.0.8"),
    # 按需可选组（10 个社区包）
    ("gongwen-skill", "2.17.0"),
    ("dsh-excel-chat", "0.45.0"),
    ("dsh-drawai", "0.4.10"),
    ("@tt-a1i/archify-dsh", "1.2.0"),
    ("dsh-deepread", "1.0.1"),
    ("dsh-notify-me", "1.28.5"),
    ("dsh-agent-compare", "3.4.1"),
    ("meow-memory", "0.33.4"),
    ("dsh-context", "0.88.0"),
    ("dsh-mask", "0.2.29"),
]

COMMUNITY_PLUGIN_NAMES: set[str] = {name for name, _ in COMMUNITY_PLUGINS}

# 内网黄金标准前端/Node 通用开发包（保持普通 npm 包身份，严禁注入 dsh.kind="plugin"，专供内网软件源安装）
GOLDEN_NPM_PACKAGES: list[tuple[str, str]] = [
    ("axios", "1.7.9"),
    ("dayjs", "1.11.13"),
    ("lodash-es", "4.17.21"),
    ("echarts", "5.6.0"),
    ("lucide-react", "0.468.0"),
    ("zustand", "5.0.2"),
    ("clsx", "2.1.1"),
    ("xlsx", "0.18.5"),
    ("marked", "15.0.3"),
    ("dompurify", "3.2.3"),
    ("zod", "3.24.1"),
]
GOLDEN_NPM_PACKAGE_NAMES: set[str] = {name for name, _ in GOLDEN_NPM_PACKAGES}

_COMPAT_KEYS = ("compatibility", "dshVersion", "minVersion", "maxVersion")


def tgz_filename(name: str, version: str) -> str:
    """生成无冲突的 .tgz 文件名（scoped 包使用 scope__pkg-ver.tgz）。"""
    clean_ver = str(version or "0.0.0").strip() or "0.0.0"
    if name.startswith("@") and "/" in name:
        scope, base = name[1:].split("/", 1)
        return f"{scope}__{base}-{clean_ver}.tgz"
    base = name.split("/")[-1]
    return f"{base}-{clean_ver}.tgz"


def sanitize_package_meta(meta: dict, *, is_seed_plugin: bool | None = None) -> dict:
    """对社区插件及传递依赖的 package.json 执行 DSH 0.2.2-rc.2 离线兼容性清洗。"""
    out = json.loads(json.dumps(meta))
    pkg_name = str(out.get("name") or "").strip()
    if is_seed_plugin is None:
        is_seed_plugin = pkg_name in COMMUNITY_PLUGIN_NAMES

    out.pop("private", None)
    out.pop("bundleDependencies", None)
    out.pop("bundledDependencies", None)
    out.pop("publishConfig", None)

    # 1. gongwen-skill：移除指向已停用 @deepseek-ai/dsh-client-ui-settings-plugins 的死设置卡片入口
    if pkg_name == "gongwen-skill" and isinstance(out.get("dsh"), dict):
        out["dsh"].pop("client", None)

    # 1b. dsh-drawai：剥离误声明的冗余 'npm' 依赖（容器已全局预装 npm，避免拖入 400+ 嵌套子包）
    if pkg_name == "dsh-drawai" and isinstance(out.get("dependencies"), dict):
        out["dependencies"].pop("npm", None)

    # 2. 放宽全部 @deepseek-ai/* peerDependencies 为 "*"，并将所有 peerDependencies（含宿主浏览器端
    #    运行时注入的 react / react-dom）统一标记 optional: true，防止离线环境下 pnpm v9 auto-install-peers 404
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

    # 3. 顶层社区插件确保设置 dsh.kind = "plugin"，严禁设置 appKind = "business-app"，移除旧版兼容限制；
    #    黄金标准通用 npm 开发包及普通传递子依赖严禁注入 dsh.kind = "plugin"，避免混入能力广场
    if is_seed_plugin and pkg_name not in GOLDEN_NPM_PACKAGE_NAMES:
        dsh_obj = out.get("dsh")
        if not isinstance(dsh_obj, dict):
            dsh_obj = {}
            out["dsh"] = dsh_obj
        dsh_obj["kind"] = "plugin"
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

    engines = out.get("engines")
    if isinstance(engines, dict) and "dsh" in engines:
        engines.pop("dsh", None)
        if not engines:
            out.pop("engines", None)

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


def _pack_pkg_to_tgz(pkg_dir: Path, dest_tgz: Path) -> None:
    def _tar_filter(ti: tarfile.TarInfo) -> tarfile.TarInfo | None:
        parts = ti.name.replace("\\", "/").split("/")
        if "node_modules" in parts or ti.name.endswith((".tgz", ".log")):
            return None
        return ti

    with tarfile.open(dest_tgz, "w:gz") as tf:
        tf.add(pkg_dir, arcname="package", filter=_tar_filter)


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
        if is_seed:
            seeds_manifest[name] = version
            found_seeds.add(name)
        if name in GOLDEN_NPM_PACKAGE_NAMES:
            found_golden.add(name)

        if (name, version) in packed_versions:
            continue

        if name in initial_packages:
            # 已在 market-bundles.py manifest.json 中的包默认跳过；
            # 仅当旧 tgz 真实存在且为非 @deepseek-ai/* 第三方依赖的不同大版本时补充打包该版本 tgz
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
    print(
        f"[community-bundles] 新增打包 {newly_packed} 个包，"
        f"manifest 共收录 {len(packages_manifest)} 个包"
        f"（含社区插件种子 {len(found_seeds)} 个、黄金前端包 {len(found_golden)} 个）"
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
