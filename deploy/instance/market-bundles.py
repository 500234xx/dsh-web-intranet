"""根据唯一事实清单 plugins-manifest.json 打包官方可选 DSH bundle 与青衡 @dsh-web/ui，
供部署时发进内网 npm 源（verdaccio）。

镜像构建期执行一次：
1. 从 /opt/dsh-web/plugins-manifest.json（本地单测回退 deploy/plugins-manifest.json）
   读取 source == "official" 的官方可选 bundle 种子（仅保留精简正交的 2 款，彻底剔除僵尸实验包）；
2. 在 dsh 安装的 node_modules 里按 npm 嵌套解析规则（先 requester/node_modules 再顶层）BFS 依赖闭包，
   每个包打成 package/ 前缀的 tarball 落入 /opt/dsh-web/market-bundles/；
3. 将青衡共享组件库 @dsh-web/ui 一并打包写入 manifest.json，随后由 Dockerfile 清理上游可选目录包。
"""

from __future__ import annotations

import gzip
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile

NM = Path("/usr/local/lib/node_modules/@deepseek-ai/dsh/node_modules")
UI_KIT = Path("/opt/dsh-ui-kit")
OUT = Path("/opt/dsh-web/market-bundles")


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
OFFICIAL_PLUGIN_SPECS: dict[str, dict] = {
    str(p["npm_name"]): p
    for p in (_MANIFEST_DATA.get("plugins") or [])
    if p.get("source") == "official" and p.get("npm_name")
}
SEEDS: list[str] = [
    str(p.get("bundle_seed") or str(p["npm_name"]).split("/")[-1])
    for p in (_MANIFEST_DATA.get("plugins") or [])
    if p.get("source") == "official" and p.get("npm_name")
]


def pkg_json(pkg_dir: Path) -> dict:
    f = pkg_dir / "package.json"
    return json.loads(f.read_text("utf-8")) if f.exists() else {}


def zh_meta(pkg_dir: Path | None) -> dict:
    """上游包的 locale/zh.json meta：本地化的标题/描述/详情文档。"""
    if not pkg_dir:
        return {}
    f = pkg_dir / "locale" / "zh.json"
    if not f.exists():
        return {}
    try:
        meta = json.loads(f.read_text("utf-8")).get("meta")
        return meta if isinstance(meta, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def _patch_inserts(patch: Path) -> list:
    """cordis.patch.yml 的 insert 条目；!!js 标记先剥掉再按扁平结构解析。"""
    try:
        import yaml

        class L(yaml.SafeLoader):
            pass

        L.add_multi_constructor("tag:yaml.org,2002:js", lambda loader, suffix, node: None)
        doc = yaml.load(patch.read_text("utf-8"), Loader=L)
        rows = doc if isinstance(doc, list) else [doc]
        out = []
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get("insert"), list):
                out.extend(
                    e for e in row["insert"] if isinstance(e, dict) and e.get("name")
                )
        return out
    except Exception:
        text = patch.read_text("utf-8")
        pairs = re.findall(
            r"id:\s*(\S+)\s*\n\s*name:\s*['\"]?([^'\"\n]+)['\"]?",
            text,
        )
        return [{"id": i, "name": n.strip()} for i, n in pairs]


def components(pkg_dir: Path) -> list:
    """bundle 的组件清单：patch insert 条目 + 各组件包自己的中文标题/描述。"""
    patch = pkg_dir / "cordis.patch.yml"
    if not patch.exists():
        return []
    out = []
    for e in _patch_inserts(patch):
        name = e["name"]
        d = resolve(name, pkg_dir)
        loc = zh_meta(d)
        meta = pkg_json(d) if d else {}
        out.append(
            {
                "id": e.get("id"),
                "name": name,
                "title": loc.get("title") or name.split("/")[-1],
                "description": loc.get("description") or meta.get("description") or "",
            }
        )
    return out


def _text(path: Path, cap: int) -> str | None:
    try:
        if path.exists() and path.stat().st_size <= cap:
            return path.read_text("utf-8")
    except OSError:
        pass
    return None


def enrich(pkg_dir: Path) -> None:
    """市场包打包前将展示元数据写入 package.json 的 dsh.market 并标记 dsh.kind = 'plugin'。"""
    meta = pkg_json(pkg_dir)
    name = meta.get("name", "")
    loc = zh_meta(pkg_dir)
    spec_override = OFFICIAL_PLUGIN_SPECS.get(name) or {}
    detail = {
        "title": spec_override.get("title") or loc.get("title"),
        "description": spec_override.get("description") or loc.get("description"),
        "experimental": "experimental" in name or None,
        "components": components(pkg_dir) or None,
        "icon": _text(pkg_dir / "icon.svg", 30_000),
    }
    for pv in ("docs/preview.zh.svg", "docs/preview.svg"):
        v = _text(pkg_dir / pv, 150_000)
        if v:
            detail["preview"] = v
            break
    detail = {k: v for k, v in detail.items() if v}
    dsh_meta = meta.get("dsh")
    if not isinstance(dsh_meta, dict):
        dsh_meta = {}
        meta["dsh"] = dsh_meta
    if not dsh_meta.get("kind"):
        dsh_meta["kind"] = "plugin"
    if detail:
        dsh_meta["market"] = detail
    (pkg_dir / "package.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"[market-bundles] 富化展示元数据 {name}")


def resolve(name: str, requester_dir: Path) -> Path | None:
    """npm 解析顺序：requester/node_modules → 顶层 node_modules。"""
    for base in (requester_dir / "node_modules", NM):
        d = base.joinpath(*name.split("/"))
        if (d / "package.json").exists():
            return d
    return None


def closure() -> dict[str, Path]:
    """BFS 依赖闭包：seed 的 dependencies+peerDependencies 全展开。"""
    seen: dict[str, Path] = {}
    queue = [resolve(f"@deepseek-ai/{s}", NM) for s in SEEDS]
    while queue:
        d = queue.pop(0)
        if d is None:
            continue
        d = Path(os.path.realpath(d))
        if d in seen:
            continue
        meta = pkg_json(d)
        seen[d] = meta.get("name", d.name)
        for sec in ("dependencies", "peerDependencies"):
            for dep in meta.get(sec) or {}:
                r = resolve(dep, d)
                if r is None:
                    print(
                        f"[market-bundles] 未解析 {dep}"
                        f"（{meta.get('name')} 需要）——发布时缺它"
                    )
                elif r not in seen:
                    queue.append(r)
    return seen


def pack(pkg_dir: Path, name: str) -> str:
    meta = pkg_json(pkg_dir)
    version = meta.get("version", "0.0.0")
    base = name.split("/")[-1]
    tgz = OUT / f"{base}-{version}.tgz"

    def _det_filter(ti: tarfile.TarInfo) -> tarfile.TarInfo | None:
        if "node_modules" in ti.name or ti.name.endswith((".tgz", ".log")):
            return None
        ti.mtime = 0
        ti.uid = 0
        ti.gid = 0
        ti.uname = ""
        ti.gname = ""
        return ti

    with gzip.GzipFile(tgz, "wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w") as tf:
            tf.add(pkg_dir, arcname="package", filter=_det_filter)
    return tgz.name


def pack_ui_kit() -> tuple[str, str] | None:
    """将底座青衡 UI 组件库 @dsh-web/ui 打包为标准 npm tgz 放入 market-bundles。"""
    pkg_file = UI_KIT / "package.json"
    if not pkg_file.exists():
        return None
    meta = json.loads(pkg_file.read_text("utf-8"))
    meta.pop("private", None)
    meta.setdefault(
        "description",
        "渝电小信青衡 2.0 设计系统共享前端组件库（React 组件、单色图标与亮暗双模语义令牌）",
    )
    peer_deps = meta.get("peerDependencies") or {}
    if isinstance(peer_deps, dict) and peer_deps:
        peer_meta = dict(meta.get("peerDependenciesMeta") or {})
        for peer_name in peer_deps:
            peer_meta[peer_name] = {"optional": True}
        meta["peerDependenciesMeta"] = peer_meta
    pkg_file.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", "utf-8"
    )
    res = subprocess.run(
        ["npm", "pack", str(UI_KIT), "--pack-destination", str(OUT)],
        capture_output=True,
        text=True,
        check=True,
    )
    lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip().endswith(".tgz")]
    tgz_name = (
        Path(lines[-1]).name
        if lines
        else f"dsh-web-ui-{meta.get('version', '1.0.0')}.tgz"
    )
    return meta.get("name", "@dsh-web/ui"), tgz_name


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for s in SEEDS:
        d = resolve(f"@deepseek-ai/{s}", NM)
        if d:
            enrich(Path(os.path.realpath(d)))
    dirs = closure()
    manifest = {}
    for d, name in dirs.items():
        manifest[name] = pack(d, name)
        print(f"[market-bundles] pack {name} -> {manifest[name]}")
    ui_packed = pack_ui_kit()
    if ui_packed:
        ui_name, ui_tgz = ui_packed
        manifest[ui_name] = ui_tgz
        print(f"[market-bundles] npm pack {ui_name} -> {ui_tgz}")
    seeds_manifest = {}
    for s in SEEDS:
        d = resolve(f"@deepseek-ai/{s}", NM)
        if d:
            meta = pkg_json(d)
            seeds_manifest[f"@deepseek-ai/{s}"] = meta.get("version")
        else:
            print(f"[market-bundles] seed {s} 不在镜像里")
    (OUT / "manifest.json").write_text(
        json.dumps(
            {"seeds": seeds_manifest, "packages": manifest},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(
        f"[market-bundles] {len(manifest)} 个包，"
        f"其中 {len(seeds_manifest)} 个是官方市场种子"
    )


if __name__ == "__main__":
    main()
