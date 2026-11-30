"""把内网 npm 源上的包列成 DSH 工具箱索引，并提供工作台插件唯一事实清单读取器。"""

from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import re

_SEMVER = re.compile(
    r"^(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
    r"(?:-(?:(?:0|[1-9]\d*)|\d*[a-zA-Z-][0-9a-zA-Z-]*)"
    r"(?:\.(?:(?:0|[1-9]\d*)|\d*[a-zA-Z-][0-9a-zA-Z-]*))*)?$"
)
_NAME = re.compile(r"^(?:@[a-z0-9][a-z0-9._~-]*/)?[a-z0-9][a-z0-9._~-]*$")


def resolve_plugins_manifest_path() -> Path:
    """按 DSH_PLUGINS_MANIFEST -> /app/plugins-manifest.json -> deploy/plugins-manifest.json 顺序解析唯一事实清单。"""
    env_path = (os.environ.get("DSH_PLUGINS_MANIFEST") or "").strip()
    candidates: list[Path] = []
    if env_path:
        candidates.append(Path(env_path))
    candidates.append(Path("/app/plugins-manifest.json"))
    candidates.append(Path(__file__).resolve().parents[2] / "plugins-manifest.json")
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError(
        "未找到工作台插件唯一事实清单 plugins-manifest.json（已探测 DSH_PLUGINS_MANIFEST、/app/plugins-manifest.json 与 deploy/plugins-manifest.json）"
    )


def load_plugins_manifest() -> dict:
    path = resolve_plugins_manifest_path()
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("plugins"), list):
        raise ValueError(f"plugins-manifest.json 格式非法: {path}")
    return data


def load_workbench_plugins_from_manifest() -> list[dict]:
    data = load_plugins_manifest()
    out: list[dict] = []
    for raw in data.get("plugins") or []:
        if not isinstance(raw, dict):
            continue
        item_id = str(raw.get("id") or raw.get("npm_name") or "").strip()
        if not item_id:
            continue
        out.append(
            {
                "item": item_id,
                "npm_name": str(raw.get("npm_name") or item_id).strip(),
                "title": str(raw.get("title") or raw.get("name") or item_id).strip(),
                "description": str(raw.get("description") or "").strip(),
                "version": str(raw.get("version") or "0.1.0").strip(),
                "default_enabled": bool(raw.get("default_enabled", False)),
                "source": str(raw.get("source") or "community").strip(),
            }
        )
    return out


def retired_builtin_ids() -> set[str]:
    data = load_plugins_manifest()
    return {
        str(item_id).strip()
        for item_id in (data.get("retired_builtin_ids") or [])
        if str(item_id).strip()
    }


def _installable(versions: dict) -> bool:
    """可选安装单元：任一版本带 dsh.kind 或 dsh.bundle.patch。"""
    for meta in (versions or {}).values():
        if not isinstance(meta, dict):
            continue
        dsh = meta.get("dsh") if isinstance(meta.get("dsh"), dict) else {}
        if dsh.get("kind") or (dsh.get("bundle") or {}).get("patch"):
            return True
    return False


def _display(document: dict, versions: dict) -> tuple:
    """包上的 dsh.title 作为卡片标题，description 作为简介。"""
    title = ""
    description = document.get("description") if isinstance(document.get("description"), str) else ""
    kind = "plugin"
    mcp = None
    preset = None
    detail = None
    for meta in versions.values():
        if not isinstance(meta, dict):
            continue
        dsh = meta.get("dsh") if isinstance(meta.get("dsh"), dict) else {}
        named = dsh.get("title")
        if isinstance(named, str) and named.strip():
            title = named.strip()
        described = meta.get("description")
        if isinstance(described, str) and described.strip():
            description = described.strip()
        k = dsh.get("kind")
        if isinstance(k, str) and k in ("plugin", "preset", "skill", "mcp"):
            kind = k
        spec = dsh.get("mcp")
        if isinstance(spec, dict) and spec:
            mcp = spec
        pspec = dsh.get("preset")
        if isinstance(pspec, dict) and pspec:
            preset = pspec
        market = dsh.get("market")
        if isinstance(market, dict) and market:
            detail = market
            if isinstance(market.get("title"), str) and market["title"].strip():
                title = market["title"].strip()
            if isinstance(market.get("description"), str) and market["description"].strip():
                description = market["description"].strip()
    return (
        title,
        description.strip() if isinstance(description, str) else "",
        kind,
        mcp,
        preset,
        detail,
    )


def _timestamp(value) -> int:
    if isinstance(value, (int, float)):
        return int(value)
    if not isinstance(value, str) or not value:
        return 0
    text_val = value.replace("Z", "+00:00")
    try:
        return int(datetime.fromisoformat(text_val).timestamp())
    except ValueError:
        return 0


def build_market_index(documents: list, registry: str) -> dict:
    """一份 Verdaccio 包文档列表，变成 format 1 索引；已列入 retired_builtin_ids 的包一律剔除。"""
    retired = retired_builtin_ids()
    plugins = []
    for document in documents or []:
        if not isinstance(document, dict):
            continue
        name = document.get("name")
        if not isinstance(name, str) or not _NAME.match(name) or name in retired:
            continue
        versions = document.get("versions") or {}
        times = document.get("time") or {}
        if not isinstance(versions, dict):
            continue
        entries = []
        for version, meta in versions.items():
            if not isinstance(version, str) or not _SEMVER.match(version):
                continue
            if not isinstance(meta, dict):
                meta = {}
            entry = {
                "version": version,
                "publishTimestamp": _timestamp(times.get(version) if isinstance(times, dict) else None),
                "source": {"type": "npm", "registry": registry.rstrip("/")},
            }
            engines = meta.get("engines") if isinstance(meta.get("engines"), dict) else {}
            dsh_range = engines.get("dsh")
            if isinstance(dsh_range, str) and dsh_range and not dsh_range.startswith("workspace:"):
                entry["engines"] = {"dsh": dsh_range}
            entries.append(entry)
        if not entries:
            continue
        title, description, kind, mcp, preset, detail = _display(document, versions)
        if not _installable(versions):
            continue
        item = {
            "name": name,
            "title": title or name,
            "description": description or name,
            "kind": kind,
            "versions": entries,
        }
        if mcp:
            item["mcp"] = mcp
        if preset:
            item["preset"] = preset
        if detail:
            item["detail"] = detail
        plugins.append(item)
    plugins.sort(key=lambda item: item["name"])
    return {
        "format": 1,
        "title": "内网工具箱",
        "description": "内网能力广场可选启用的数字员工、技能与 MCP 服务",
        "kinds": ["preset", "skill", "mcp", "plugin"],
        "plugins": plugins,
    }
