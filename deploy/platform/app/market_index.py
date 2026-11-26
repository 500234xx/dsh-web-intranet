"""把内网 npm 源上的包列成 DSH 工具箱索引。"""

import re
from datetime import datetime

_SEMVER = re.compile(
    r"^(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
    r"(?:-(?:(?:0|[1-9]\d*)|\d*[a-zA-Z-][0-9a-zA-Z-]*)"
    r"(?:\.(?:(?:0|[1-9]\d*)|\d*[a-zA-Z-][0-9a-zA-Z-]*))*)?$"
)
_NAME = re.compile(r"^(?:@[a-z0-9][a-z0-9._~-]*/)?[a-z0-9][a-z0-9._~-]*$")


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
    """包上的 dsh.title 作为卡片标题，description 作为简介。

    一并读出 `dsh.kind`（plugin/preset/skill/mcp，缺省 plugin）、
    mcp 包的 `dsh.mcp` 连接规格、数字员工的 `dsh.preset` 规格，以及打包期注入的
    `dsh.market` 详情展示元数据（本地化标题、组件清单、icon、preview）。"""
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
            # 打包期富化的本地化标题优先于裸包名
            if isinstance(market.get("title"), str) and market["title"].strip():
                title = market["title"].strip()
            if isinstance(market.get("description"), str) \
                    and market["description"].strip():
                description = market["description"].strip()
    return (title, description.strip() if isinstance(description, str) else "",
            kind, mcp, preset, detail)


def _timestamp(value) -> int:
    if isinstance(value, (int, float)):
        return int(value)
    if not isinstance(value, str) or not value:
        return 0
    text = value.replace("Z", "+00:00")
    try:
        return int(datetime.fromisoformat(text).timestamp())
    except ValueError:
        return 0


def build_market_index(documents: list, registry: str) -> dict:
    """一份 Verdaccio 包文档列表，变成 format 1 索引。没有版本的包不出现。"""
    plugins = []
    for document in documents or []:
        if not isinstance(document, dict):
            continue
        name = document.get("name")
        if not isinstance(name, str) or not _NAME.match(name):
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
