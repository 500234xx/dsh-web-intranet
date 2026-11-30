"""把内网能用的官方可选 bundle 连依赖闭包打成 tgz，供部署时
发进内网 npm 源（verdaccio）——用户经统一市场安装。

镜像构建期跑一次：在 dsh 安装的 node_modules 里按 npm 的
嵌套解析规则（先 requester/node_modules 再顶层）BFS 依赖闭包，
每个包打成 package/ 前缀的 tarball 落 /opt/dsh-web/market-bundles/。
之后 Dockerfile 删掉全部官方目录 bundle 目录，包本体只以
tgz 形式随镜像——插件页目录区天然为空，要装只能走市场。

部署期由同目录 market-publish.py 发布，见该文件。
"""

import json
import os
import re
import subprocess
import tarfile
from pathlib import Path

NM = Path(
    "/usr/local/lib/node_modules/@deepseek-ai/dsh/node_modules")
UI_KIT = Path("/opt/dsh-ui-kit")
OUT = Path("/opt/dsh-web/market-bundles")

# 进内网市场的官方可选 bundle：都是纯 LLM/本地能力，
# 不依赖 GitHub、外网 API 或桌面宿主。
SEEDS = [
    "dsh-experimental-auto-review",
    "dsh-experimental-voice-input-bundle",
    "dsh-experimental-session-titles-bundle",
    "dsh-experimental-cot-translation-bundle",
    "dsh-experimental-session-search",
    "dsh-experimental-badge-skill-bundle",
    "dsh-experimental-ralph-bundle",
    "dsh-experimental-inspector-profile",
    "dsh-personalized-recommendations",
]

# 官方目录里不上市场的（依赖外网/已被替代），只删不发：
# forge-bundle（GitHub）、plugin-market-bundle（被统一市场顶替）、
# liveshare（实例外联不通）、cua-bundle（桌面 macOS 专用）、
# subagent-claude-code/codex（要外部 CLI+外网 API）。
# dsh-base/terminal-bundle/tool-worktree 是系统件，不删不发。


def pkg_json(pkg_dir: Path) -> dict:
    f = pkg_dir / "package.json"
    return json.loads(f.read_text()) if f.exists() else {}


def zh_meta(pkg_dir: Path | None) -> dict:
    """上游包的 locale/zh.json meta：本地化的标题/描述/详情文档。"""
    if not pkg_dir:
        return {}
    f = pkg_dir / "locale" / "zh.json"
    if not f.exists():
        return {}
    try:
        meta = json.loads(f.read_text()).get("meta")
        return meta if isinstance(meta, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def _patch_inserts(patch: Path) -> list:
    """cordis.patch.yml 的 insert 条目；!!js 标记先剥掉再按
    扁平结构解析，解析失败就退正则抓 id/name 对。"""
    try:
        import yaml

        class L(yaml.SafeLoader):
            pass

        L.add_multi_constructor(
            "tag:yaml.org,2002:js", lambda loader, suffix, node: None)
        doc = yaml.load(patch.read_text(), Loader=L)
        rows = doc if isinstance(doc, list) else [doc]
        out = []
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get("insert"), list):
                out.extend(
                    e for e in row["insert"]
                    if isinstance(e, dict) and e.get("name"))
        return out
    except Exception:
        text = patch.read_text()
        pairs = re.findall(
            r"id:\s*(\S+)\s*\n\s*name:\s*['\"]?([^'\"\n]+)['\"]?",
            text)
        return [{"id": i, "name": n.strip()} for i, n in pairs]


def components(pkg_dir: Path) -> list:
    """bundle 的组件清单：patch insert 条目 + 各组件包自己的
    中文标题/描述（详情页「包含的组件」区块用）。"""
    patch = pkg_dir / "cordis.patch.yml"
    if not patch.exists():
        return []
    out = []
    for e in _patch_inserts(patch):
        name = e["name"]
        d = resolve(name, pkg_dir)
        loc = zh_meta(d)
        meta = pkg_json(d) if d else {}
        out.append({
            "id": e.get("id"),
            "name": name,
            "title": loc.get("title") or name.split("/")[-1],
            "description": loc.get("description")
                or meta.get("description") or "",
        })
    return out


def _text(path: Path, cap: int) -> str | None:
    try:
        if path.exists() and path.stat().st_size <= cap:
            return path.read_text()
    except OSError:
        pass
    return None


def enrich(pkg_dir: Path) -> None:
    """市场包打包前把展示元数据注进 package.json 的 dsh.market——
    本地化标题/描述、组件清单、icon、preview 头图，随 tgz 经
    verdaccio 元数据进市场索引，详情页拿它渲染。"""
    meta = pkg_json(pkg_dir)
    name = meta.get("name", "")
    loc = zh_meta(pkg_dir)
    detail = {
        "title": loc.get("title"),
        "description": loc.get("description"),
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
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n")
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
                    print(f"[market-bundles] 未解析 {dep}"
                          f"（{meta.get('name')} 需要）——发布时缺它")
                elif r not in seen:
                    queue.append(r)
    return seen


def pack(pkg_dir: Path, name: str) -> str:
    meta = pkg_json(pkg_dir)
    version = meta.get("version", "0.0.0")
    base = name.split("/")[-1]
    tgz = OUT / f"{base}-{version}.tgz"
    with tarfile.open(tgz, "w:gz") as tf:
        tf.add(pkg_dir, arcname="package",
               filter=lambda ti: None if "node_modules" in ti.name or
               ti.name.endswith((".tgz", ".log")) else ti)
    return tgz.name


def pack_ui_kit() -> tuple[str, str] | None:
    """将底座青衡 UI 组件库 @dsh-web/ui 打包为标准 npm tgz 放入 market-bundles。

    注意：剥离构建态 private:true 使 market-publish.py 可正常 npm publish 到 verdaccio，
    且不注入任何 dsh.kind 字段，确保普通前端组件包不会混入 DSH 能力广场卡片。
    """
    pkg_file = UI_KIT / "package.json"
    if not pkg_file.exists():
        return None
    meta = json.loads(pkg_file.read_text("utf-8"))
    meta.pop("private", None)
    meta.setdefault(
        "description",
        "信通千问青衡设计系统共享前端组件库（React 组件、单色图标与亮暗双模语义令牌）",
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
    tgz_name = Path(lines[-1]).name if lines else f"dsh-web-ui-{meta.get('version', '1.0.0')}.tgz"
    return meta.get("name", "@dsh-web/ui"), tgz_name


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    # 种子包先富化展示元数据再打包（目录随后会被 Dockerfile
    # 删掉，package.json 就地改不回滚）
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
    (OUT / "manifest.json").write_text(json.dumps(
        {"seeds": seeds_manifest, "packages": manifest},
        ensure_ascii=False, indent=2) + "\n")
    print(f"[market-bundles] {len(manifest)} 个包，"
          f"其中 {len(seeds_manifest)} 个是市场种子")


if __name__ == "__main__":
    main()
