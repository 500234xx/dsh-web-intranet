"""平台 2.0 能力目录、ISC 四级组织子树授权、内置标杆数字员工、我的工坊与上架审核打包器。"""

from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timezone
import gzip
import hashlib
import io
import ipaddress
import json
import logging
import mimetypes
import os
from pathlib import Path
import re
import secrets
import tarfile
import tempfile
import time
import urllib.parse
import zipfile

import httpx
import yaml
from fastapi import Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from sqlalchemy import inspect as sa_inspect, text

from zoneinfo import ZoneInfo

from app.builtin_capabilities import (
    BUILTIN_DIGITAL_EMPLOYEES,
    BUILTIN_GENERAL_MCPS,
    BUILTIN_GENERAL_SKILLS,
)
from app.foundation import (
    ConfigStore,
    PlatformAccessStore,
    UserStatusStore,
    directory_snapshot,
    get_platform_internal_url,
    get_user_brief,
    is_managed_app_url,
    now_iso,
    scrub_secrets,
)
from app.market_index import (
    build_market_index,
    load_workbench_plugins_from_manifest,
    retired_builtin_ids,
)
from app.mcp_probe import (
    MCP_PROTOCOL_VERSION,
    parse_mcp_servers_json,
    probe_mcp_http,
    probe_mcp_stdio,
)
from app.preflight import extract_native_presets_from_entries, run_preflight_check
from app.security import verify_same_origin_write

_SH_TZ = ZoneInfo("Asia/Shanghai")
logger = logging.getLogger("dsh.platform.catalog")


def _fmt_shanghai_time(raw_val) -> str:
    """将容器 StartedAt（UTC 或已带 +08:00 偏移量的 ISO 串）幂等归一化为北京时间 YYYY-MM-DDTHH:MM:SS+08:00。"""
    s = str(raw_val or "").strip()
    if not s or s.startswith("0001-"):
        return ""
    if re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", s):
        return s.replace(" ", "T") + "+08:00"
    if re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$", s):
        return s.replace(" ", "T") + ":00+08:00"
    norm = s.replace("Z", "+00:00")
    norm = re.sub(r"\.(\d{6})\d+([+-]\d{2}:\d{2})?$", lambda m: f".{m.group(1)}{m.group(2) or ''}", norm)
    try:
        dt = datetime.fromisoformat(norm)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(_SH_TZ).strftime("%Y-%m-%dT%H:%M:%S+08:00")
    except ValueError:
        return s[:19]

CATEGORIES = ("app", "preset", "skill", "mcp", "plugin")
KINDS = ("plugin", "preset", "skill", "mcp")
VISIBILITY_MODES = ("public", "assigned")
VALID_GRANT_MODES = ("replace", "add", "remove")
_LEGACY_VISIBILITY_ALIASES = {"all": "public", "public": "public", "assigned": "assigned", "orgs": "assigned", "users": "assigned"}
WORKSHOP_CATEGORIES = ("app", "preset", "skill", "mcp", "plugin")


def normalize_visibility_mode(raw_mode: str | None) -> str:
    """将可见范围统一收敛为 public（全员公开）或 assigned（指定人员授权），平滑兼容旧参数别名。"""
    clean = str(raw_mode or "").strip().lower()
    if clean in _LEGACY_VISIBILITY_ALIASES:
        return _LEGACY_VISIBILITY_ALIASES[clean]
    raise ValueError(f"不支持的可见范围模式: {raw_mode}（仅支持 public 或 assigned）")


_VERDACCIO_DOC_CACHE: dict[tuple[str, str], tuple[dict | None, float]] = {}
_VERDACCIO_DOC_TTL_SEC = 300.0


def invalidate_verdaccio_cache(pkg_name: str | None = None) -> None:
    """发布或卸载插件时 0ms 即时清除 Verdaccio 包元数据缓存。"""
    if not pkg_name:
        _VERDACCIO_DOC_CACHE.clear()
        return
    stale = [k for k in _VERDACCIO_DOC_CACHE if k[1] == pkg_name]
    for k in stale:
        _VERDACCIO_DOC_CACHE.pop(k, None)


def record_usage_daily(
    engine,
    *,
    item_kind: str,
    item_id: str,
    username: str,
    count_delta: int = 1,
) -> None:
    """轻量幂等按『日 × 能力类型 × 能力ID × 用户』记入 usage_daily，自动排除系统账号与管理员巡检。"""
    uname = str(username or "").strip()
    iid = str(item_id or "").strip()
    ikind = str(item_kind or "").strip()
    if not uname or not iid or not ikind:
        return
    if uname == "automation" or uname.startswith(("key:", "service:")):
        return
    day_str = datetime.now(_SH_TZ).strftime("%Y-%m-%d")
    brief = get_user_brief(engine, uname) or {}
    unit_name = str(brief.get("company_name") or "")[:190]
    dept_name = str(brief.get("dept") or brief.get("dept_path") or "")[:190]
    delta = max(1, int(count_delta or 1))
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO usage_daily (day, item_kind, item_id, username, unit_name, dept_name, call_count)"
                    " VALUES (:d, :k, :i, :u, :un, :dn, :cnt)"
                    " ON CONFLICT (day, item_kind, item_id, username) DO UPDATE SET"
                    " call_count = usage_daily.call_count + :cnt,"
                    " unit_name = CASE WHEN EXCLUDED.unit_name <> '' THEN EXCLUDED.unit_name ELSE usage_daily.unit_name END,"
                    " dept_name = CASE WHEN EXCLUDED.dept_name <> '' THEN EXCLUDED.dept_name ELSE usage_daily.dept_name END"
                ),
                {
                    "d": day_str,
                    "k": ikind[:32],
                    "i": iid[:190],
                    "u": uname[:128],
                    "un": unit_name,
                    "dn": dept_name,
                    "cnt": delta,
                },
            )
    except Exception as exc:
        logger.warning(
            "写入 usage_daily 失败 (item_kind=%s, item_id=%s, username=%s): %s",
            ikind,
            iid,
            uname,
            exc,
        )

_TGZ_MAX = 50 * 1024 * 1024
_WORKSHOP_ZIP_MAX = 8 * 1024 * 1024
_PKG_NAME_RE = re.compile(r"^(@[a-z0-9-][a-z0-9._~-]*/)?[a-z0-9][a-z0-9._~/-]{0,200}$")
_SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
_SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SKILL_MAX_FILES = 60
_SKILL_DESC_MAX = 1024
_SKILL_COMPAT_MAX = 500


def _mcp_urls(spec, found=None) -> list[str]:
    if found is None:
        found = []
    if isinstance(spec, dict):
        for v in spec.values():
            _mcp_urls(v, found)
    elif isinstance(spec, list):
        for v in spec:
            _mcp_urls(v, found)
    elif isinstance(spec, str) and re.match(r"^https?://", spec.strip()):
        found.append(spec.strip())
    return found


def _parse_json_list(raw) -> list[str]:
    if isinstance(raw, list):
        vals = raw
    else:
        try:
            vals = json.loads(raw or "[]")
        except Exception:
            vals = []
    if not isinstance(vals, list):
        return []
    seen = set()
    out = []
    for x in vals:
        s = str(x or "").strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


# ---- ISC 四级组织树：祖先链（由 foundation.user_ancestor_orgs 统一提供）与子树人员解析 ----


def org_subtree_usernames(engine, root_org_id: str, *, include_disabled: bool = False) -> set[str]:
    """返回指定 ISC 组织节点及其全部下属子组织（省公司→单位→部门→班组）内的登录用户名集合。"""
    target = str(root_org_id or "").strip()
    if not target:
        return set()
    snap = directory_snapshot(engine)
    children: dict[str, list[str]] = {}
    for o in snap.get("orgs") or []:
        pid = o.get("parent_bizorg_id") or ""
        children.setdefault(pid, []).append(o["bizorg_id"])
    subtree = set()
    queue = [target]
    while queue:
        cur = queue.pop(0)
        if cur in subtree:
            continue
        subtree.add(cur)
        queue.extend(children.get(cur, []))
    matched = set()
    for u in snap.get("users") or []:
        if not include_disabled and not u.get("enabled", True):
            continue
        u_orgs = set(u.get("bizorg_ids") or [])
        if u.get("bizorg_id"):
            u_orgs.add(u["bizorg_id"])
        if u_orgs & subtree:
            matched.add(u["username"])
    return matched


def sanitize_skill_name(raw_id: str) -> str:
    """生成严格符合 agentskills.io 规范的 kebab-case 小写技能标识（1~64 字符，^[a-z0-9]+(-[a-z0-9]+)*$）。"""
    no_scope = re.sub(r"^@[^/]+/", "", str(raw_id or "").strip())
    cleaned = re.sub(r"[^a-z0-9]+", "-", no_scope.lower())
    cleaned = re.sub(r"-+", "-", cleaned).strip("-")[:64].strip("-")
    return cleaned or "custom-skill"


def parse_skill_frontmatter(skill_md: str) -> tuple[dict, str]:
    """用 PyYAML 无损解析 SKILL.md 的 YAML frontmatter 与正文（保留 license/compatibility/metadata/allowed-tools 及多行 description）。"""
    text_md = str(skill_md or "")
    stripped = text_md.lstrip("\ufeff")
    m = re.match(r"^[ \t]*---[ \t]*\r?\n([\s\S]*?)\r?\n[ \t]*---[ \t]*(?:\r?\n|$)", stripped)
    if not m:
        return {}, stripped.strip()
    raw_yaml = m.group(1)
    body = stripped[m.end() :].lstrip("\r\n")
    try:
        parsed = yaml.safe_load(raw_yaml)
    except Exception:
        parsed = None
    if not isinstance(parsed, dict):
        return {}, body
    return dict(parsed), body


def extract_skill_name(skill_md: str, fallback: str = "") -> str:
    """从 SKILL.md 的 YAML frontmatter (title/name) 或一级标题提取展示名称。"""
    fm, body = parse_skill_frontmatter(skill_md)
    for key in ("title", "name"):
        val = fm.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()[:120]
    for ln in body.splitlines():
        s = ln.strip()
        if s.startswith("#"):
            heading = re.sub(r"^#+\s*", "", s).strip()
            if heading:
                return heading[:120]
    return str(fallback or "").strip()[:120]


def extract_skill_summary(skill_md: str, fallback: str = "") -> str:
    """从 SKILL.md 的 YAML description（完整支持多行与最高 1024 字符）或首段正文提取干净摘要。"""
    fm, body = parse_skill_frontmatter(skill_md)
    raw_desc = fm.get("description")
    if isinstance(raw_desc, str) and raw_desc.strip():
        collapsed = re.sub(r"\s+", " ", raw_desc).strip()
        if collapsed:
            return collapsed[:_SKILL_DESC_MAX]
    for ln in body.splitlines():
        s = ln.strip()
        if not s or s.startswith("#") or s.startswith("```") or s.startswith(">") or s.startswith("|"):
            continue
        s = re.sub(r"^[-*+]\s+", "", s)
        s = re.sub(r"`([^`]+)`", r"\1", s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s).strip()
        if len(s) >= 4:
            return s[:_SKILL_DESC_MAX]
    return str(fallback or "").strip()[:_SKILL_DESC_MAX]


def sanitize_skill_frontmatter(
    skill_md: str,
    item_id: str,
    description: str = "",
    *,
    extra_meta: dict | None = None,
    force_name: bool = True,
) -> str:
    """基于 PyYAML 规范化 SKILL.md YAML frontmatter，100% 保留 agentskills.io 全部标准扩展字段（绝不破坏性剥离）。"""
    trimmed = str(skill_md or "").strip()
    safe_name = sanitize_skill_name(item_id)
    fm, body = parse_skill_frontmatter(trimmed)
    existing_desc = str(fm.get("description") or "").strip() if isinstance(fm.get("description"), str) else ""
    explicit_desc = str(description or "").strip()
    safe_desc = (
        explicit_desc
        or existing_desc
        or extract_skill_summary(trimmed, safe_name)
        or safe_name
    )[:_SKILL_DESC_MAX]

    existing_name = str(fm.get("name") or "").strip().lower()
    final_name = safe_name if (force_name or not _SKILL_NAME_RE.match(existing_name)) else existing_name

    merged = dict(fm)
    merged["name"] = final_name
    merged["description"] = safe_desc

    if isinstance(extra_meta, dict):
        if "license" in extra_meta:
            lic = str(extra_meta.get("license") or "").strip()[:200]
            if lic:
                merged["license"] = lic
            else:
                merged.pop("license", None)
        if "compatibility" in extra_meta:
            compat = str(extra_meta.get("compatibility") or "").strip()[:_SKILL_COMPAT_MAX]
            if compat:
                merged["compatibility"] = compat
            else:
                merged.pop("compatibility", None)
        if "allowed-tools" in extra_meta or "allowed_tools" in extra_meta:
            at_val = extra_meta.get("allowed-tools") if "allowed-tools" in extra_meta else extra_meta.get("allowed_tools")
            if isinstance(at_val, list):
                at_str = " ".join(str(x).strip() for x in at_val if str(x or "").strip())
            else:
                at_str = str(at_val or "").strip()
            if at_str:
                merged["allowed-tools"] = at_str[:500]
            else:
                merged.pop("allowed-tools", None)
        if "metadata" in extra_meta:
            md_val = extra_meta.get("metadata")
            if isinstance(md_val, dict):
                clean_md = {
                    str(k).strip()[:80]: str(v).strip()[:400]
                    for k, v in md_val.items()
                    if str(k or "").strip()
                }
                if clean_md:
                    merged["metadata"] = clean_md
                else:
                    merged.pop("metadata", None)
            elif md_val is None:
                merged.pop("metadata", None)

    ordered: dict = {}
    for k in ("name", "description", "license", "compatibility", "allowed-tools", "metadata"):
        if k in merged and merged[k] not in (None, ""):
            ordered[k] = merged[k]
    for k, v in merged.items():
        if k not in ordered and v not in (None, ""):
            ordered[k] = v

    yaml_text = yaml.safe_dump(
        ordered,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
        width=120,
    ).strip()
    if body:
        return f"---\n{yaml_text}\n---\n\n{body.rstrip()}\n"
    return f"---\n{yaml_text}\n---\n"


BUILTIN_WORKBENCH_PLUGINS = load_workbench_plugins_from_manifest()
RETIRED_BUILTIN_IDS = retired_builtin_ids()
CORE_FOUNDATION_CATALOG_IDS: frozenset[str] = frozenset(
    {"preset-standard", "dsh-univer-office", "dsh-ppt", "skill-platform-help"}
)
DELETED_BUILTINS_CONFIG_KEY = "catalog_deleted_builtins"
DEFAULT_BUILTIN_REQUIRED_SERVICES: dict[str, list[str]] = {
    "skill-multimodal-studio": ["speech", "vision", "decision", "image", "embedding"],
    "skill-pdf-toolkit": ["doc"],
    "dsh-univer-office": ["doc"],
}
_VALID_SVC_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_DANGEROUS_STDIO_ENV_KEYS: frozenset[str] = frozenset(
    {
        "LD_PRELOAD",
        "LD_LIBRARY_PATH",
        "NODE_OPTIONS",
        "PYTHONPATH",
        "PYTHONSTARTUP",
        "BASH_ENV",
        "ENV",
        "JUPYTERHUB_API_TOKEN",
        "DSH_PLATFORM_API_TOKEN",
        "DSH_SERVICE_TOKEN",
        "DSH_PLATFORM_SECRET",
        "LITELLM_MASTER_KEY",
        "DATABASE_URL",
    }
)


def _normalize_required_services(raw_val) -> list[str]:
    """清洗并去重能力条目声明依赖的 HTTP 基础引擎 / 服务标识列表。"""
    if not isinstance(raw_val, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw_val[:20]:
        sid = str(item or "").strip().lower()
        if sid and sid not in seen and _VALID_SVC_ID_RE.match(sid):
            seen.add(sid)
            out.append(sid)
    return out


def _resolve_item_required_services(item_id: str, spec: dict) -> list[str]:
    """解析能力条目当前生效的依赖服务 ID 列表（显式声明优先，其次 open-svc 关联或内置默认）。"""
    sp = spec if isinstance(spec, dict) else {}
    if "required_services" in sp and isinstance(sp.get("required_services"), list):
        return _normalize_required_services(sp.get("required_services"))
    svc_id = str(sp.get("service_id") or "").strip().lower()
    if svc_id and _VALID_SVC_ID_RE.match(svc_id):
        return [svc_id]
    if str(item_id or "").startswith("open-svc-"):
        inferred = str(item_id).removeprefix("open-svc-").strip().lower()
        if _VALID_SVC_ID_RE.match(inferred):
            return [inferred]
    return list(DEFAULT_BUILTIN_REQUIRED_SERVICES.get(str(item_id or "").strip(), []))


def _normalize_stdio_mcp(raw_body: dict, prev_mcp: dict | None = None) -> dict:
    """按行业标准 MCP stdio (command/args/env) 校验并构建持久化载荷，继承 ****** 掩码密钥。"""
    prev = prev_mcp if isinstance(prev_mcp, dict) else {}
    cmd = str(raw_body.get("command") if "command" in raw_body else (prev.get("command") or "")).strip()
    if not cmd or len(cmd) > 120 or ".." in cmd or re.search(r"[\r\n\x00;|&$`<>]", cmd):
        raise ValueError("stdio 命令格式非法：必须为 1~120 字符可执行名或安全路径，禁止换行及 Shell 元字符")

    if "args" in raw_body:
        raw_args = raw_body.get("args")
        if raw_args is None:
            args_list: list[str] = []
        elif isinstance(raw_args, list):
            args_list = []
            for a in raw_args[:32]:
                sa = str(a if a is not None else "")
                if any(ch in sa for ch in ("\r", "\n", "\x00")):
                    raise ValueError("stdio 参数不得包含换行或空字符")
                if sa != "":
                    args_list.append(sa[:300])
        else:
            raise ValueError("stdio 参数列表 args 必须为字符串数组")
    else:
        args_list = [str(x)[:300] for x in (prev.get("args") or []) if str(x) != ""][:32]

    prev_env = prev.get("env") if isinstance(prev.get("env"), dict) else {}
    clean_env: dict[str, str] = {}
    if "env" in raw_body:
        raw_env = raw_body.get("env")
        if isinstance(raw_env, dict):
            for k, v in list(raw_env.items())[:40]:
                sk = str(k or "").strip()
                if not sk:
                    continue
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", sk):
                    raise ValueError(f"环境变量名 {sk} 格式非法")
                if sk.upper() in _DANGEROUS_STDIO_ENV_KEYS:
                    raise ValueError(f"安全策略禁止设置环境变量 {sk}")
                sv = str(v if v is not None else "")[:2000]
                if any(ch in sv for ch in ("\r", "\n", "\x00")):
                    raise ValueError(f"环境变量 {sk} 值不得包含换行或空字符")
                if sv == "******" and sk in prev_env:
                    clean_env[sk] = str(prev_env[sk])[:2000]
                elif sv != "******":
                    clean_env[sk] = sv
    else:
        clean_env = {str(k): str(v) for k, v in prev_env.items()}

    cwd = str(raw_body.get("cwd") or prev.get("cwd") or "/home/dsh/工作空间").strip()[:240]
    return {
        "transport": "stdio",
        "command": cmd,
        "args": args_list,
        **({"env": clean_env} if clean_env else {}),
        **({"cwd": cwd} if cwd else {}),
    }


def _safe_catalog_media_dir_name(item_key: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9._-]+", "_", str(item_key or "")).strip("_")[:100] or "item"
    # 避让预置展陈路由保留前缀 builtin/，避免管理员新建同名 item="builtin" 时发生媒体路径撞车
    if clean.lower() == "builtin":
        return "item-builtin"
    return clean


_BUILTIN_MEDIA_URL_PREFIX = "/services/platform/api/catalog-media/builtin/"


def _bundled_showcase_root() -> Path:
    return (Path(__file__).resolve().parent.parent / "assets" / "catalog-showcase").resolve()


def _builtin_showcase_url_exists(raw_url: str) -> bool:
    """校验 /api/catalog-media/builtin/* 链接指向的随包展陈文件是否存在；非内置（管理员上传/外链）一律保留。"""
    s = str(raw_url or "").strip()
    if not s.startswith(_BUILTIN_MEDIA_URL_PREFIX):
        return True
    rel_sub = s[len(_BUILTIN_MEDIA_URL_PREFIX):].split("?", 1)[0].split("#", 1)[0].lstrip("/")
    if not rel_sub or "\x00" in rel_sub or "\\" in rel_sub or ".." in rel_sub.split("/"):
        return False
    root = _bundled_showcase_root()
    if not root.is_dir():
        return False
    target = (root / rel_sub).resolve()
    return target.is_relative_to(root) and target.is_file()


def _builtin_showcase_media(item_key: str) -> tuple[str, str, list[str]]:
    """查找随底座镜像预置的内置工具展陈媒体（视频/PDF手册/截图）；未生成时返回空，绝不伪造 404 链接。"""
    root = _bundled_showcase_root()
    if not root.is_dir():
        return "", "", []
    safe_dir = _safe_catalog_media_dir_name(item_key)
    item_dir = (root / safe_dir).resolve()
    if not item_dir.is_relative_to(root) or not item_dir.is_dir():
        return "", "", []
    prefix = f"{_BUILTIN_MEDIA_URL_PREFIX}{safe_dir}"
    video_url = f"{prefix}/demo.mp4" if (item_dir / "demo.mp4").is_file() else ""
    manual_url = f"{prefix}/manual.pdf" if (item_dir / "manual.pdf").is_file() else ""
    shots: list[str] = []
    for fname in ("screenshot-01.png", "screenshot-02.png"):
        if (item_dir / fname).is_file():
            shots.append(f"{prefix}/{fname}")
    return video_url, manual_url, shots


class CatalogStore:
    """统一能力目录、ISC 四级组织子树可见性、个人启用偏好、我的工坊与上架审核。"""

    def __init__(self, engine):
        self.engine = engine

    def ensure(self) -> None:
        if getattr(self.engine, "_dsh_catalog_ensured", False):
            return
        is_sqlite = self.engine.dialect.name == "sqlite"
        id_pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "SERIAL PRIMARY KEY"
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS catalog_items ("
                    " item TEXT PRIMARY KEY,"
                    " category TEXT NOT NULL,"
                    " kind TEXT NOT NULL,"
                    " title TEXT NOT NULL DEFAULT '',"
                    " description TEXT NOT NULL DEFAULT '',"
                    " version TEXT NOT NULL DEFAULT '0.1.0',"
                    " visibility_mode TEXT NOT NULL DEFAULT 'public',"
                    " org_ids TEXT NOT NULL DEFAULT '[]',"
                    " usernames TEXT NOT NULL DEFAULT '[]',"
                    " default_enabled INTEGER NOT NULL DEFAULT 0,"
                    " spec TEXT NOT NULL DEFAULT '{}',"
                    " source TEXT NOT NULL DEFAULT 'admin',"
                    " created_by TEXT NOT NULL DEFAULT '',"
                    " created_at TEXT NOT NULL DEFAULT '',"
                    " updated_at TEXT NOT NULL DEFAULT '',"
                    " demo_video_url TEXT NOT NULL DEFAULT '',"
                    " manual_url TEXT NOT NULL DEFAULT '',"
                    " screenshots_json TEXT NOT NULL DEFAULT '[]',"
                    " owner_dept VARCHAR(190) NOT NULL DEFAULT '',"
                    " owner_contact VARCHAR(190) NOT NULL DEFAULT '',"
                    " featured BOOLEAN NOT NULL DEFAULT FALSE,"
                    " ptc_enabled BOOLEAN NOT NULL DEFAULT FALSE)"
                )
            )
            cat_cols = {c["name"] for c in sa_inspect(conn).get_columns("catalog_items")}
            for col_name, col_ddl in (
                ("demo_video_url", "TEXT NOT NULL DEFAULT ''"),
                ("manual_url", "TEXT NOT NULL DEFAULT ''"),
                ("screenshots_json", "TEXT NOT NULL DEFAULT '[]'"),
                ("owner_dept", "VARCHAR(190) NOT NULL DEFAULT ''"),
                ("owner_contact", "VARCHAR(190) NOT NULL DEFAULT ''"),
                ("featured", "BOOLEAN NOT NULL DEFAULT FALSE"),
                ("ptc_enabled", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ):
                if col_name not in cat_cols:
                    conn.execute(text(f"ALTER TABLE catalog_items ADD COLUMN {col_name} {col_ddl}"))

            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS user_capability_grants ("
                    " username VARCHAR(128) NOT NULL,"
                    " item_id VARCHAR(190) NOT NULL,"
                    " granted_at VARCHAR(64) DEFAULT '',"
                    " granted_by VARCHAR(128) DEFAULT '',"
                    " PRIMARY KEY (username, item_id))"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS usage_daily ("
                    " day VARCHAR(16) NOT NULL,"
                    " item_kind VARCHAR(32) NOT NULL,"
                    " item_id VARCHAR(190) NOT NULL,"
                    " username VARCHAR(128) NOT NULL,"
                    " unit_name VARCHAR(190) DEFAULT '',"
                    " dept_name VARCHAR(190) DEFAULT '',"
                    " call_count INTEGER NOT NULL DEFAULT 1,"
                    " PRIMARY KEY (day, item_kind, item_id, username))"
                )
            )
            # 平滑收敛旧库 catalog_items 中 orgs / users 可见性
            for legacy_row in conn.execute(
                text("SELECT item, visibility_mode, usernames, updated_at, created_by FROM catalog_items")
            ).fetchall():
                lv = str(legacy_row.visibility_mode or "public").strip()
                if lv in ("orgs", "users", "assigned"):
                    for u in _parse_json_list(legacy_row.usernames):
                        conn.execute(
                            text(
                                "INSERT INTO user_capability_grants (username, item_id, granted_at, granted_by)"
                                " VALUES (:u, :i, :at, :by) ON CONFLICT (username, item_id) DO NOTHING"
                            ),
                            {
                                "u": u,
                                "i": str(legacy_row.item),
                                "at": str(legacy_row.updated_at or ""),
                                "by": str(legacy_row.created_by or "system"),
                            },
                        )
                    if lv != "assigned":
                        conn.execute(
                            text("UPDATE catalog_items SET visibility_mode = 'assigned' WHERE item = :i"),
                            {"i": str(legacy_row.item)},
                        )
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS user_enables ("
                    " username TEXT NOT NULL,"
                    " item TEXT NOT NULL,"
                    " state TEXT NOT NULL DEFAULT 'enabled',"
                    " updated_at TEXT NOT NULL DEFAULT '',"
                    " PRIMARY KEY (username, item))"
                )
            )
            conn.execute(
                text(
                    f"CREATE TABLE IF NOT EXISTS workshop_items ("
                    f" id {id_pk},"
                    " username TEXT NOT NULL,"
                    " category TEXT NOT NULL,"
                    " slug TEXT NOT NULL,"
                    " title TEXT NOT NULL,"
                    " description TEXT NOT NULL DEFAULT '',"
                    " spec TEXT NOT NULL DEFAULT '{}',"
                    " status TEXT NOT NULL DEFAULT 'active',"
                    " ban_reason TEXT NOT NULL DEFAULT '',"
                    " created_at TEXT NOT NULL DEFAULT '',"
                    " updated_at TEXT NOT NULL DEFAULT '',"
                    " UNIQUE (username, category, slug))"
                )
            )
            conn.execute(
                text(
                    f"CREATE TABLE IF NOT EXISTS publish_requests ("
                    f" id {id_pk},"
                    " username TEXT NOT NULL,"
                    " workshop_item_id INTEGER NOT NULL DEFAULT 0,"
                    " category TEXT NOT NULL,"
                    " slug TEXT NOT NULL,"
                    " title TEXT NOT NULL,"
                    " description TEXT NOT NULL DEFAULT '',"
                    " target_scope TEXT NOT NULL DEFAULT 'assigned',"
                    " target_org_ids TEXT NOT NULL DEFAULT '[]',"
                    " payload_json TEXT NOT NULL DEFAULT '{}',"
                    " note TEXT NOT NULL DEFAULT '',"
                    " status TEXT NOT NULL DEFAULT 'pending',"
                    " reviewer TEXT NOT NULL DEFAULT '',"
                    " review_note TEXT NOT NULL DEFAULT '',"
                    " published_item TEXT NOT NULL DEFAULT '',"
                    " created_at TEXT NOT NULL DEFAULT '',"
                    " reviewed_at TEXT NOT NULL DEFAULT '')"
                )
            )
        try:
            self.engine._dsh_catalog_ensured = True
        except Exception:
            pass

    def _load_deleted_builtins(self) -> set[str]:
        raw = ConfigStore(self.engine).get_all().get(DELETED_BUILTINS_CONFIG_KEY) or "[]"
        try:
            arr = json.loads(raw)
        except Exception:
            arr = []
        if not isinstance(arr, list):
            return set()
        return {
            str(x).strip()
            for x in arr
            if str(x or "").strip() and str(x).strip() not in CORE_FOUNDATION_CATALOG_IDS
        }

    def _mark_builtin_deleted(self, actor: str, item_id: str) -> None:
        sid = str(item_id or "").strip()
        if not sid or sid in CORE_FOUNDATION_CATALOG_IDS:
            return
        cur = self._load_deleted_builtins()
        if sid in cur:
            return
        cur.add(sid)
        ConfigStore(self.engine).set(
            actor or "admin",
            DELETED_BUILTINS_CONFIG_KEY,
            json.dumps(sorted(cur), ensure_ascii=False),
        )

    def _unmark_builtin_deleted(self, actor: str, item_id: str) -> None:
        sid = str(item_id or "").strip()
        if not sid:
            return
        cur = self._load_deleted_builtins()
        if sid not in cur:
            return
        cur.discard(sid)
        ConfigStore(self.engine).set(
            actor or "admin",
            DELETED_BUILTINS_CONFIG_KEY,
            json.dumps(sorted(cur), ensure_ascii=False),
        )

    def seed_builtins(self) -> None:
        self.ensure()
        now = now_iso()
        manifest_plugins = load_workbench_plugins_from_manifest()
        retired_ids = retired_builtin_ids()
        deleted_builtins = self._load_deleted_builtins() - CORE_FOUNDATION_CATALOG_IDS
        prune_ids = sorted(set(retired_ids) | deleted_builtins)
        with self.engine.begin() as conn:
            if prune_ids:
                ph = ", ".join(f":ret_{i}" for i in range(len(prune_ids)))
                ret_params = {f"ret_{i}": rid for i, rid in enumerate(prune_ids)}
                conn.execute(text(f"DELETE FROM user_capability_grants WHERE item_id IN ({ph})"), ret_params)
                conn.execute(text(f"DELETE FROM user_enables WHERE item IN ({ph})"), ret_params)
                conn.execute(text(f"DELETE FROM catalog_items WHERE item IN ({ph})"), ret_params)

            # 幂等自愈清理：自动剔除指向已移除内置预置文件（/api/catalog-media/builtin/*）的失效链接，
            # 100% 保留管理员自定义上传媒体（非 /builtin/ 路径）。
            stale_rows = conn.execute(
                text(
                    "SELECT item, demo_video_url, manual_url, screenshots_json"
                    " FROM catalog_items"
                    " WHERE COALESCE(demo_video_url, '') LIKE :pfx"
                    "    OR COALESCE(manual_url, '') LIKE :pfx"
                    "    OR COALESCE(screenshots_json, '') LIKE :pfx_any"
                ),
                {
                    "pfx": f"{_BUILTIN_MEDIA_URL_PREFIX}%",
                    "pfx_any": f"%{_BUILTIN_MEDIA_URL_PREFIX}%",
                },
            ).fetchall()
            for s_row in stale_rows:
                s_item = s_row[0]
                cur_vid = str(s_row[1] or "")
                cur_man = str(s_row[2] or "")
                cur_shots_raw = str(s_row[3] or "[]")
                new_vid = cur_vid if _builtin_showcase_url_exists(cur_vid) else ""
                new_man = cur_man if _builtin_showcase_url_exists(cur_man) else ""
                try:
                    cur_shots = json.loads(cur_shots_raw) if cur_shots_raw else []
                except ValueError:
                    cur_shots = []
                if not isinstance(cur_shots, list):
                    cur_shots = []
                new_shots = [u for u in cur_shots if _builtin_showcase_url_exists(str(u or ""))]
                new_shots_json = json.dumps(new_shots, ensure_ascii=False)
                if new_vid != cur_vid or new_man != cur_man or new_shots_json != cur_shots_raw:
                    conn.execute(
                        text(
                            "UPDATE catalog_items"
                            " SET demo_video_url = :v, manual_url = :m, screenshots_json = :s, updated_at = :at"
                            " WHERE item = :it"
                        ),
                        {"v": new_vid, "m": new_man, "s": new_shots_json, "at": now, "it": s_item},
                    )

            # 幂等文案迁移：清理已落库（含管理员自定义编辑过）的 preset-standard 遗留 GB/T 9704 展示文案，保留其余自定义项
            std_row = conn.execute(
                text("SELECT description, spec FROM catalog_items WHERE item = 'preset-standard'")
            ).fetchone()
            if std_row is not None:
                std_desc = str(std_row[0] or "")
                std_spec = str(std_row[1] or "")
                new_desc = (
                    std_desc.replace("GB/T 9704 国标排版", "标准公文排版")
                    .replace("公文写作与国标排版", "公文写作与标准公文排版")
                    .replace("并生成 GB/T 9704 标准排版 Word", "并生成标准公文排版 Word")
                )
                new_spec = (
                    std_spec.replace("GB/T 9704 国标排版", "标准公文排版")
                    .replace("公文写作与国标排版", "公文写作与标准公文排版")
                    .replace("并生成 GB/T 9704 标准排版 Word", "并生成标准公文排版 Word")
                )
                if new_desc != std_desc or new_spec != std_spec:
                    conn.execute(
                        text(
                            "UPDATE catalog_items SET description = :d, spec = :s, updated_at = :at"
                            " WHERE item = 'preset-standard'"
                        ),
                        {"d": new_desc, "s": new_spec, "at": now},
                    )

            for b in BUILTIN_DIGITAL_EMPLOYEES:
                if b["item"] in deleted_builtins:
                    continue
                emp_def_on = 1 if b.get("default_enabled", True) else 0
                b_vid, b_man, b_shots = _builtin_showcase_media(b["item"])
                conn.execute(
                    text(
                        "INSERT INTO catalog_items"
                        " (item, category, kind, title, description, version,"
                        "  visibility_mode, org_ids, usernames, default_enabled,"
                        "  demo_video_url, manual_url, screenshots_json,"
                        "  spec, source, created_by, created_at, updated_at)"
                        " VALUES (:item, 'preset', 'preset', :title, :desc, :ver,"
                        "  'public', '[]', '[]', :def_en, :vurl, :murl, :shots,"
                        "  :spec, 'builtin', 'system', :at, :at)"
                        " ON CONFLICT (item) DO UPDATE SET"
                        " title = CASE WHEN catalog_items.created_by = 'system' THEN EXCLUDED.title ELSE catalog_items.title END,"
                        " description = CASE WHEN catalog_items.created_by = 'system' THEN EXCLUDED.description ELSE catalog_items.description END,"
                        " default_enabled = CASE WHEN catalog_items.created_by = 'system' THEN EXCLUDED.default_enabled ELSE catalog_items.default_enabled END,"
                        " demo_video_url = CASE WHEN COALESCE(catalog_items.demo_video_url, '') = '' THEN EXCLUDED.demo_video_url ELSE catalog_items.demo_video_url END,"
                        " manual_url = CASE WHEN COALESCE(catalog_items.manual_url, '') = '' THEN EXCLUDED.manual_url ELSE catalog_items.manual_url END,"
                        " screenshots_json = CASE WHEN COALESCE(catalog_items.screenshots_json, '') IN ('', '[]') THEN EXCLUDED.screenshots_json ELSE catalog_items.screenshots_json END,"
                        " spec = CASE WHEN catalog_items.created_by = 'system' THEN EXCLUDED.spec ELSE catalog_items.spec END,"
                        " version = CASE WHEN catalog_items.created_by = 'system' THEN EXCLUDED.version ELSE catalog_items.version END"
                    ),
                    {
                        "item": b["item"],
                        "title": b["title"],
                        "desc": b["description"],
                        "ver": b["version"],
                        "def_en": emp_def_on,
                        "vurl": b_vid,
                        "murl": b_man,
                        "shots": json.dumps(b_shots, ensure_ascii=False),
                        "spec": json.dumps(b["spec"], ensure_ascii=False),
                        "at": now,
                    },
                )
            for sk in BUILTIN_GENERAL_SKILLS:
                if sk["item"] in deleted_builtins:
                    continue
                sk_spec = {
                    "version": sk["version"],
                    "skill_md": sk["skill_md"],
                    **({"files": sk["files"]} if sk.get("files") else {}),
                }
                sk_vid, sk_man, sk_shots = _builtin_showcase_media(sk["item"])
                conn.execute(
                    text(
                        "INSERT INTO catalog_items"
                        " (item, category, kind, title, description, version,"
                        "  visibility_mode, org_ids, usernames, default_enabled,"
                        "  demo_video_url, manual_url, screenshots_json,"
                        "  spec, source, created_by, created_at, updated_at)"
                        " VALUES (:item, 'skill', 'skill', :title, :desc, :ver,"
                        "  'public', '[]', '[]', :def_en, :vurl, :murl, :shots,"
                        "  :spec, 'builtin', 'system', :at, :at)"
                        " ON CONFLICT (item) DO UPDATE SET"
                        " title = CASE WHEN catalog_items.created_by = 'system' THEN EXCLUDED.title ELSE catalog_items.title END,"
                        " description = CASE WHEN catalog_items.created_by = 'system' THEN EXCLUDED.description ELSE catalog_items.description END,"
                        " default_enabled = CASE WHEN catalog_items.source = 'builtin' AND catalog_items.created_by = 'system' THEN EXCLUDED.default_enabled ELSE catalog_items.default_enabled END,"
                        " demo_video_url = CASE WHEN COALESCE(catalog_items.demo_video_url, '') = '' THEN EXCLUDED.demo_video_url ELSE catalog_items.demo_video_url END,"
                        " manual_url = CASE WHEN COALESCE(catalog_items.manual_url, '') = '' THEN EXCLUDED.manual_url ELSE catalog_items.manual_url END,"
                        " screenshots_json = CASE WHEN COALESCE(catalog_items.screenshots_json, '') IN ('', '[]') THEN EXCLUDED.screenshots_json ELSE catalog_items.screenshots_json END,"
                        " spec = CASE WHEN catalog_items.created_by = 'system' THEN EXCLUDED.spec ELSE catalog_items.spec END,"
                        " version = CASE WHEN catalog_items.created_by = 'system' THEN EXCLUDED.version ELSE catalog_items.version END"
                    ),
                    {
                        "item": sk["item"],
                        "title": sk["title"],
                        "desc": sk["description"],
                        "ver": sk["version"],
                        "def_en": 1 if sk.get("default_enabled", True) else 0,
                        "vurl": sk_vid,
                        "murl": sk_man,
                        "shots": json.dumps(sk_shots, ensure_ascii=False),
                        "spec": json.dumps(sk_spec, ensure_ascii=False),
                        "at": now,
                    },
                )
            for mc in BUILTIN_GENERAL_MCPS:
                if mc["item"] in deleted_builtins:
                    continue
                mc_spec = mc.get("spec") or {"version": mc["version"], "mcp": mc["mcp"]}
                mc_vid, mc_man, mc_shots = _builtin_showcase_media(mc["item"])
                conn.execute(
                    text(
                        "INSERT INTO catalog_items"
                        " (item, category, kind, title, description, version,"
                        "  visibility_mode, org_ids, usernames, default_enabled,"
                        "  demo_video_url, manual_url, screenshots_json,"
                        "  spec, source, created_by, created_at, updated_at)"
                        " VALUES (:item, 'mcp', 'mcp', :title, :desc, :ver,"
                        "  'public', '[]', '[]', :def_en, :vurl, :murl, :shots,"
                        "  :spec, 'builtin', 'system', :at, :at)"
                        " ON CONFLICT (item) DO UPDATE SET"
                        " title = CASE WHEN catalog_items.created_by = 'system' THEN EXCLUDED.title ELSE catalog_items.title END,"
                        " description = CASE WHEN catalog_items.created_by = 'system' THEN EXCLUDED.description ELSE catalog_items.description END,"
                        " default_enabled = CASE WHEN catalog_items.source = 'builtin' AND catalog_items.created_by = 'system' THEN EXCLUDED.default_enabled ELSE catalog_items.default_enabled END,"
                        " demo_video_url = CASE WHEN COALESCE(catalog_items.demo_video_url, '') = '' THEN EXCLUDED.demo_video_url ELSE catalog_items.demo_video_url END,"
                        " manual_url = CASE WHEN COALESCE(catalog_items.manual_url, '') = '' THEN EXCLUDED.manual_url ELSE catalog_items.manual_url END,"
                        " screenshots_json = CASE WHEN COALESCE(catalog_items.screenshots_json, '') IN ('', '[]') THEN EXCLUDED.screenshots_json ELSE catalog_items.screenshots_json END,"
                        " spec = CASE WHEN catalog_items.created_by = 'system' THEN EXCLUDED.spec ELSE catalog_items.spec END,"
                        " version = CASE WHEN catalog_items.created_by = 'system' THEN EXCLUDED.version ELSE catalog_items.version END"
                    ),
                    {
                        "item": mc["item"],
                        "title": mc["title"],
                        "desc": mc["description"],
                        "ver": mc["version"],
                        "def_en": 1 if mc.get("default_enabled", False) else 0,
                        "vurl": mc_vid,
                        "murl": mc_man,
                        "shots": json.dumps(mc_shots, ensure_ascii=False),
                        "spec": json.dumps(mc_spec, ensure_ascii=False),
                        "at": now,
                    },
                )
            default_reg = os.environ.get("DSH_NPM_REGISTRY", "http://verdaccio:4873").rstrip("/")
            for pl in manifest_plugins:
                if pl["item"] in deleted_builtins:
                    continue
                pl_spec = {
                    "version": pl["version"],
                    "npm_name": pl.get("npm_name") or pl["item"],
                    "registry": default_reg,
                }
                pl_vid, pl_man, pl_shots = _builtin_showcase_media(pl["item"])
                conn.execute(
                    text(
                        "INSERT INTO catalog_items"
                        " (item, category, kind, title, description, version,"
                        "  visibility_mode, org_ids, usernames, default_enabled,"
                        "  demo_video_url, manual_url, screenshots_json,"
                        "  spec, source, created_by, created_at, updated_at)"
                        " VALUES (:item, 'plugin', 'plugin', :title, :desc, :ver,"
                        "  'public', '[]', '[]', :def_en, :vurl, :murl, :shots,"
                        "  :spec, 'builtin', 'system', :at, :at)"
                        " ON CONFLICT (item) DO UPDATE SET"
                        " category = 'plugin', kind = 'plugin',"
                        " title = CASE WHEN catalog_items.created_by = 'system' THEN EXCLUDED.title ELSE catalog_items.title END,"
                        " description = CASE WHEN catalog_items.created_by = 'system' THEN EXCLUDED.description ELSE catalog_items.description END,"
                        " default_enabled = CASE WHEN catalog_items.source = 'builtin' AND catalog_items.created_by = 'system' THEN EXCLUDED.default_enabled ELSE catalog_items.default_enabled END,"
                        " demo_video_url = CASE WHEN COALESCE(catalog_items.demo_video_url, '') = '' THEN EXCLUDED.demo_video_url ELSE catalog_items.demo_video_url END,"
                        " manual_url = CASE WHEN COALESCE(catalog_items.manual_url, '') = '' THEN EXCLUDED.manual_url ELSE catalog_items.manual_url END,"
                        " screenshots_json = CASE WHEN COALESCE(catalog_items.screenshots_json, '') IN ('', '[]') THEN EXCLUDED.screenshots_json ELSE catalog_items.screenshots_json END,"
                        " spec = CASE WHEN catalog_items.created_by = 'system' THEN EXCLUDED.spec ELSE catalog_items.spec END,"
                        " version = CASE WHEN catalog_items.created_by = 'system' THEN EXCLUDED.version ELSE catalog_items.version END"
                    ),
                    {
                        "item": pl["item"],
                        "title": pl["title"],
                        "desc": pl["description"],
                        "ver": pl["version"],
                        "def_en": 1 if pl["default_enabled"] else 0,
                        "vurl": pl_vid,
                        "murl": pl_man,
                        "shots": json.dumps(pl_shots, ensure_ascii=False),
                        "spec": json.dumps(pl_spec, ensure_ascii=False),
                        "at": now,
                    },
                )

            core_list = sorted(CORE_FOUNDATION_CATALOG_IDS)
            c_ph = ", ".join(f":core_{i}" for i in range(len(core_list)))
            c_params = {f"core_{i}": cid for i, cid in enumerate(core_list)}
            conn.execute(
                text(f"DELETE FROM user_enables WHERE state = 'disabled' AND item IN ({c_ph})"),
                c_params,
            )

    @staticmethod
    def _hydrate_row(r, granted_users: list[str] | None = None) -> dict:
        try:
            spec = json.loads(r.spec or "{}")
        except Exception:
            spec = {}
        raw_vis = str(r.visibility_mode or "public").strip()
        vis = "public" if raw_vis in ("public", "all") else "assigned"
        merged_users = _parse_json_list(
            [*(granted_users or []), *_parse_json_list(r.usernames)]
        )
        screenshots = _parse_json_list(getattr(r, "screenshots_json", "[]"))
        ptc_val = bool(getattr(r, "ptc_enabled", False) or spec.get("ptc_enabled", False))
        return {
            "item": r.item,
            "name": r.item,
            "category": r.category,
            "kind": r.kind,
            "title": r.title or r.item,
            "description": r.description or "",
            "version": r.version or "0.1.0",
            "visibility_mode": vis,
            "org_ids": _parse_json_list(r.org_ids),
            "usernames": merged_users,
            "default_enabled": bool(r.default_enabled),
            "demo_video_url": str(getattr(r, "demo_video_url", "") or ""),
            "manual_url": str(getattr(r, "manual_url", "") or ""),
            "screenshots": screenshots,
            "owner_dept": str(getattr(r, "owner_dept", "") or ""),
            "owner_contact": str(getattr(r, "owner_contact", "") or ""),
            "featured": bool(getattr(r, "featured", False)),
            "ptc_enabled": ptc_val,
            "core_protected": str(r.item) in CORE_FOUNDATION_CATALOG_IDS,
            "required_services": _resolve_item_required_services(str(r.item), spec),
            "spec": spec,
            "source": r.source or "admin",
            "created_by": r.created_by or "",
            "created_at": r.created_at or "",
            "updated_at": r.updated_at or "",
        }

    def list_user_grants(self, username: str) -> set[str]:
        uname = str(username or "").strip()
        if not uname:
            return set()
        self.ensure()
        with self.engine.connect() as conn:
            existing_items = {
                str(r.item): (str(r.visibility_mode or "public").strip(), _parse_json_list(r.usernames))
                for r in conn.execute(text("SELECT item, visibility_mode, usernames FROM catalog_items"))
                if r.item
            }
            out = {
                str(r.item_id)
                for r in conn.execute(
                    text("SELECT item_id FROM user_capability_grants WHERE username = :u"),
                    {"u": uname},
                )
                if r.item_id and str(r.item_id) in existing_items
            }
            for item_id, (vis, unames) in existing_items.items():
                if vis not in ("public", "all") and uname in unames:
                    out.add(item_id)
        return out

    def list_all_grants_by_user(self) -> dict[str, list[str]]:
        self.ensure()
        sets_by_user: dict[str, set[str]] = {}
        with self.engine.connect() as conn:
            existing_items = {
                str(r.item): (str(r.visibility_mode or "public").strip(), _parse_json_list(r.usernames))
                for r in conn.execute(text("SELECT item, visibility_mode, usernames FROM catalog_items"))
                if r.item
            }
            for r in conn.execute(
                text("SELECT username, item_id FROM user_capability_grants ORDER BY item_id ASC")
            ):
                u = str(r.username or "").strip()
                it = str(r.item_id or "").strip()
                if u and it and it in existing_items:
                    sets_by_user.setdefault(u, set()).add(it)
            for item_id, (vis, unames) in existing_items.items():
                if vis not in ("public", "all"):
                    for u in unames:
                        sets_by_user.setdefault(u, set()).add(item_id)
        return {u: sorted(items) for u, items in sets_by_user.items()}

    def list_all_grants_by_item(self) -> dict[str, list[str]]:
        self.ensure()
        sets_by_item: dict[str, set[str]] = {}
        with self.engine.connect() as conn:
            existing_items = {
                str(r.item): (str(r.visibility_mode or "public").strip(), _parse_json_list(r.usernames))
                for r in conn.execute(text("SELECT item, visibility_mode, usernames FROM catalog_items"))
                if r.item
            }
            for r in conn.execute(
                text("SELECT username, item_id FROM user_capability_grants ORDER BY username ASC")
            ):
                u = str(r.username or "").strip()
                it = str(r.item_id or "").strip()
                if u and it and it in existing_items:
                    sets_by_item.setdefault(it, set()).add(u)
            for item_id, (vis, unames) in existing_items.items():
                if vis not in ("public", "all"):
                    for u in unames:
                        sets_by_item.setdefault(item_id, set()).add(u)
        return {it: sorted(users) for it, users in sets_by_item.items()}

    def set_user_grants(
        self,
        actor: str,
        username: str,
        item_ids: list[str],
        *,
        mode: str = "replace",
    ) -> list[str]:
        self.ensure()
        uname = str(username or "").strip()
        clean_mode = str(mode or "replace").strip().lower()
        if clean_mode not in VALID_GRANT_MODES:
            raise ValueError("grant_mode 仅支持 replace / add / remove")
        if not uname:
            return []
        clean_items = _parse_json_list(item_ids)
        now = now_iso()
        by = str(actor or "admin").strip()[:120]
        with self.engine.begin() as conn:
            cat_rows = {
                str(r.item): (str(r.visibility_mode or "public").strip(), _parse_json_list(r.usernames))
                for r in conn.execute(text("SELECT item, visibility_mode, usernames FROM catalog_items"))
                if r.item
            }
            prev_items = {
                str(r.item_id)
                for r in conn.execute(
                    text("SELECT item_id FROM user_capability_grants WHERE username = :u"),
                    {"u": uname},
                )
                if r.item_id
            }
            for item_id, (vis, unames) in cat_rows.items():
                if vis not in ("public", "all") and uname in unames:
                    prev_items.add(item_id)

            affected_items = (prev_items | set(clean_items)) & set(cat_rows.keys())
            # 变更前先将受影响条目的 catalog_items.usernames 幂等补齐至 user_capability_grants，避免丢失同条目其他人员授权
            for iid in affected_items:
                vis, unames = cat_rows[iid]
                if vis not in ("public", "all"):
                    for existing_u in unames:
                        conn.execute(
                            text(
                                "INSERT INTO user_capability_grants (username, item_id, granted_at, granted_by)"
                                " VALUES (:u, :i, :at, :by) ON CONFLICT (username, item_id) DO NOTHING"
                            ),
                            {"u": existing_u, "i": iid, "at": now, "by": by},
                        )

            if clean_mode == "replace":
                conn.execute(
                    text("DELETE FROM user_capability_grants WHERE username = :u"),
                    {"u": uname},
                )
            if clean_mode in ("replace", "add"):
                for iid in clean_items:
                    conn.execute(
                        text(
                            "INSERT INTO user_capability_grants (username, item_id, granted_at, granted_by)"
                            " VALUES (:u, :i, :at, :by) ON CONFLICT (username, item_id) DO NOTHING"
                        ),
                        {"u": uname, "i": iid, "at": now, "by": by},
                    )
            elif clean_mode == "remove" and clean_items:
                ph = ", ".join(f":it_{idx}" for idx in range(len(clean_items)))
                params = {"u": uname, **{f"it_{idx}": iid for idx, iid in enumerate(clean_items)}}
                conn.execute(
                    text(f"DELETE FROM user_capability_grants WHERE username = :u AND item_id IN ({ph})"),
                    params,
                )

            # 双向同源写回 catalog_items.usernames，确保能力目录视图与用户权限表零漂移
            synced_acl_updates: list[tuple[str, str, list[str]]] = []
            for iid in affected_items:
                synced_users = [
                    str(r.username)
                    for r in conn.execute(
                        text("SELECT username FROM user_capability_grants WHERE item_id = :i ORDER BY username ASC"),
                        {"i": iid},
                    )
                    if r.username
                ]
                conn.execute(
                    text("UPDATE catalog_items SET usernames = :unames WHERE item = :i"),
                    {"unames": json.dumps(synced_users, ensure_ascii=False), "i": iid},
                )
                vis_mode = cat_rows[iid][0]
                synced_acl_updates.append((iid, vis_mode, synced_users))
        if synced_acl_updates:
            try:
                from app.kb_bridge import sync_hosted_kb_tokens_acl_for_preset

                for iid, vis_mode, synced_users in synced_acl_updates:
                    sync_hosted_kb_tokens_acl_for_preset(
                        self.engine,
                        iid,
                        visibility_mode=vis_mode,
                        allowed_users=synced_users,
                        actor=by,
                    )
            except Exception as exc:
                logger.warning("同步用户 %s 关联数字员工托管知识令牌 ACL 失败: %s", uname, exc)
        return sorted(self.list_user_grants(uname))

    def _sync_item_grants(self, conn, actor: str, item_id: str, usernames: list[str]) -> None:
        conn.execute(
            text("DELETE FROM user_capability_grants WHERE item_id = :i"),
            {"i": item_id},
        )
        now = now_iso()
        by = str(actor or "admin").strip()[:120]
        for u in usernames:
            conn.execute(
                text(
                    "INSERT INTO user_capability_grants (username, item_id, granted_at, granted_by)"
                    " VALUES (:u, :i, :at, :by) ON CONFLICT (username, item_id) DO NOTHING"
                ),
                {"u": u, "i": item_id, "at": now, "by": by},
            )

    def list_all(self, *, category: str = "") -> list[dict]:
        self.ensure()
        where = " WHERE category = :cat" if category else ""
        params = {"cat": category} if category else {}
        grants_by_item = self.list_all_grants_by_item()
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT item, category, kind, title, description, version,"
                    " visibility_mode, org_ids, usernames, default_enabled,"
                    " spec, source, created_by, created_at, updated_at,"
                    " demo_video_url, manual_url, screenshots_json,"
                    " owner_dept, owner_contact, featured, ptc_enabled"
                    f" FROM catalog_items{where}"
                    " ORDER BY CASE category"
                    "  WHEN 'app' THEN 1 WHEN 'preset' THEN 2"
                    "  WHEN 'skill' THEN 3 WHEN 'mcp' THEN 4"
                    "  WHEN 'plugin' THEN 5 ELSE 6 END,"
                    " default_enabled DESC, item ASC"
                ),
                params,
            ).all()
        return [self._hydrate_row(r, grants_by_item.get(str(r.item))) for r in rows]

    def get_item(self, item: str) -> dict | None:
        self.ensure()
        with self.engine.connect() as conn:
            r = conn.execute(
                text(
                    "SELECT item, category, kind, title, description, version,"
                    " visibility_mode, org_ids, usernames, default_enabled,"
                    " spec, source, created_by, created_at, updated_at,"
                    " demo_video_url, manual_url, screenshots_json,"
                    " owner_dept, owner_contact, featured, ptc_enabled"
                    " FROM catalog_items WHERE item = :i"
                ),
                {"i": item},
            ).first()
            if not r:
                return None
            granted = [
                str(gr.username)
                for gr in conn.execute(
                    text("SELECT username FROM user_capability_grants WHERE item_id = :i ORDER BY username"),
                    {"i": item},
                )
                if gr.username
            ]
        return self._hydrate_row(r, granted)

    @staticmethod
    def _validate_media_url(raw_u: object, label: str) -> str:
        u = str(raw_u or "").strip()
        if not u:
            return ""
        if u.startswith("//") or any(c in u for c in ("\r", "\n", "\x00")):
            raise ValueError(f"{label}地址格式不合法")
        if u.startswith("/services/platform/api/catalog-media/") or u.startswith("/api/catalog-media/"):
            return u
        parsed = urllib.parse.urlsplit(u)
        if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
            return u
        raise ValueError(f"{label}仅允许站内媒体路径或 http(s):// 链接")

    def upsert_item(
        self,
        actor: str,
        *,
        item: str,
        category: str,
        kind: str,
        title: str = "",
        description: str = "",
        version: str = "0.1.0",
        visibility_mode: str | None = None,
        org_ids: list[str] | None = None,
        usernames: list[str] | None = None,
        default_enabled: bool | None = None,
        demo_video_url: str | None = None,
        manual_url: str | None = None,
        screenshots: list[str] | None = None,
        owner_dept: str | None = None,
        owner_contact: str | None = None,
        featured: bool | None = None,
        ptc_enabled: bool | None = None,
        spec: dict | None = None,
        source: str = "admin",
        replace_spec: bool = False,
    ) -> dict:
        if category not in CATEGORIES:
            raise ValueError(f"不支持的能力分类: {category}")
        if kind not in KINDS:
            raise ValueError(f"不支持的安装单元类型: {kind}")
        existing = self.get_item(item)
        if visibility_mode:
            vis = normalize_visibility_mode(visibility_mode)
        elif existing:
            vis = existing["visibility_mode"]
        elif source == "builtin":
            vis = "public"
        else:
            vis = "assigned"
        oids: list[str] = []
        unames = _parse_json_list(usernames) if usernames is not None else (existing["usernames"] if existing else [])
        if default_enabled is None:
            def_en = existing["default_enabled"] if existing else (category == "app" or vis == "assigned")
        else:
            def_en = bool(default_enabled)
        next_video = (
            self._validate_media_url(demo_video_url, "演示视频")
            if demo_video_url is not None
            else (existing["demo_video_url"] if existing else "")
        )
        next_manual = (
            self._validate_media_url(manual_url, "操作手册")
            if manual_url is not None
            else (existing["manual_url"] if existing else "")
        )
        next_shots = (
            [self._validate_media_url(x, "界面截图") for x in _parse_json_list(screenshots) if str(x or "").strip()]
            if screenshots is not None
            else (existing["screenshots"] if existing else [])
        )
        next_owner_dept = str(owner_dept).strip()[:190] if owner_dept is not None else (existing["owner_dept"] if existing else "")
        next_owner_contact = str(owner_contact).strip()[:190] if owner_contact is not None else (existing["owner_contact"] if existing else "")
        next_featured = bool(featured) if featured is not None else (existing["featured"] if existing else False)
        next_ptc = bool(ptc_enabled) if ptc_enabled is not None else (existing["ptc_enabled"] if existing else False)
        merged_spec = dict(spec or {}) if replace_spec else {**(existing["spec"] if existing else {}), **(spec or {})}
        if category == "preset":
            merged_spec["ptc_enabled"] = next_ptc
        now = now_iso()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO catalog_items"
                    " (item, category, kind, title, description, version,"
                    "  visibility_mode, org_ids, usernames, default_enabled,"
                    "  spec, source, created_by, created_at, updated_at,"
                    "  demo_video_url, manual_url, screenshots_json,"
                    "  owner_dept, owner_contact, featured, ptc_enabled)"
                    " VALUES (:item, :cat, :kind, :title, :desc, :ver,"
                    "  :vis, :oids, :unames, :def_en, :spec, :src, :by, :at, :at,"
                    "  :vurl, :murl, :shots, :odept, :ocontact, :feat, :ptc)"
                    " ON CONFLICT (item) DO UPDATE SET"
                    " category = EXCLUDED.category,"
                    " kind = EXCLUDED.kind,"
                    " title = CASE WHEN EXCLUDED.title <> '' THEN EXCLUDED.title ELSE catalog_items.title END,"
                    " description = CASE WHEN EXCLUDED.description <> '' THEN EXCLUDED.description ELSE catalog_items.description END,"
                    " version = EXCLUDED.version,"
                    " visibility_mode = EXCLUDED.visibility_mode,"
                    " org_ids = EXCLUDED.org_ids,"
                    " usernames = EXCLUDED.usernames,"
                    " default_enabled = EXCLUDED.default_enabled,"
                    " spec = EXCLUDED.spec,"
                    " demo_video_url = EXCLUDED.demo_video_url,"
                    " manual_url = EXCLUDED.manual_url,"
                    " screenshots_json = EXCLUDED.screenshots_json,"
                    " owner_dept = EXCLUDED.owner_dept,"
                    " owner_contact = EXCLUDED.owner_contact,"
                    " featured = EXCLUDED.featured,"
                    " ptc_enabled = EXCLUDED.ptc_enabled,"
                    " created_by = CASE WHEN EXCLUDED.created_by <> 'system' THEN EXCLUDED.created_by ELSE catalog_items.created_by END,"
                    " updated_at = EXCLUDED.updated_at"
                ),
                {
                    "item": item,
                    "cat": category,
                    "kind": kind,
                    "title": (title or (existing["title"] if existing else item))[:200],
                    "desc": (description if description != "" else (existing["description"] if existing else ""))[:800],
                    "ver": str(version or "0.1.0")[:60],
                    "vis": vis,
                    "oids": json.dumps(oids, ensure_ascii=False),
                    "unames": json.dumps(unames, ensure_ascii=False),
                    "def_en": 1 if def_en else 0,
                    "spec": json.dumps(merged_spec, ensure_ascii=False),
                    "src": source,
                    "by": str(actor or "admin")[:120],
                    "at": now,
                    "vurl": next_video,
                    "murl": next_manual,
                    "shots": json.dumps(next_shots, ensure_ascii=False),
                    "odept": next_owner_dept,
                    "ocontact": next_owner_contact,
                    "feat": bool(next_featured),
                    "ptc": bool(next_ptc),
                },
            )
            if usernames is not None or (visibility_mode is not None and vis == "public") or (vis == "assigned" and unames):
                self._sync_item_grants(conn, actor, item, unames)
        self._unmark_builtin_deleted(actor, item)
        return self.get_item(item)

    def update_acl(
        self,
        item: str,
        *,
        actor: str = "admin",
        visibility_mode: str | None = None,
        org_ids: list[str] | None = None,
        usernames: list[str] | None = None,
        default_enabled: bool | None = None,
        title: str | None = None,
        description: str | None = None,
        demo_video_url: str | None = None,
        manual_url: str | None = None,
        screenshots: list[str] | None = None,
        owner_dept: str | None = None,
        owner_contact: str | None = None,
        featured: bool | None = None,
        ptc_enabled: bool | None = None,
        required_services: list[str] | None = None,
    ) -> dict | None:
        cur = self.get_item(item)
        if not cur:
            return None
        vis = normalize_visibility_mode(visibility_mode) if visibility_mode is not None else cur["visibility_mode"]
        if usernames is not None:
            unames = _parse_json_list(usernames)
        elif visibility_mode is not None and vis == "public":
            unames = []
        else:
            unames = cur["usernames"]
        def_en = bool(default_enabled) if default_enabled is not None else cur["default_enabled"]
        next_title = title.strip()[:200] if isinstance(title, str) and title.strip() else cur["title"]
        next_desc = description.strip()[:800] if isinstance(description, str) else cur["description"]
        next_video = self._validate_media_url(demo_video_url, "演示视频") if demo_video_url is not None else cur["demo_video_url"]
        next_manual = self._validate_media_url(manual_url, "操作手册") if manual_url is not None else cur["manual_url"]
        next_shots = (
            [self._validate_media_url(x, "界面截图") for x in _parse_json_list(screenshots) if str(x or "").strip()]
            if screenshots is not None
            else cur["screenshots"]
        )
        next_odept = str(owner_dept).strip()[:190] if owner_dept is not None else cur["owner_dept"]
        next_ocontact = str(owner_contact).strip()[:190] if owner_contact is not None else cur["owner_contact"]
        next_feat = bool(featured) if featured is not None else cur["featured"]
        next_ptc = bool(ptc_enabled) if ptc_enabled is not None else cur["ptc_enabled"]
        next_spec = dict(cur.get("spec") or {})
        is_native_preset = cur["category"] == "preset" and (
            cur.get("source") == "app_bundle" or bool(next_spec.get("nativePreset"))
        )
        if is_native_preset:
            next_ptc = cur["ptc_enabled"]
        elif cur["category"] == "preset" and ptc_enabled is not None:
            next_spec["ptc_enabled"] = next_ptc
        if required_services is not None:
            next_spec["required_services"] = _normalize_required_services(required_services)
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE catalog_items SET visibility_mode = :vis, org_ids = '[]',"
                    " usernames = :unames, default_enabled = :def_en,"
                    " title = :title, description = :desc,"
                    " demo_video_url = :vurl, manual_url = :murl, screenshots_json = :shots,"
                    " owner_dept = :odept, owner_contact = :ocontact,"
                    " featured = :feat, ptc_enabled = :ptc, spec = :spec,"
                    " created_by = CASE WHEN :by <> 'system' THEN :by ELSE created_by END,"
                    " updated_at = :at"
                    " WHERE item = :item"
                ),
                {
                    "vis": vis,
                    "unames": json.dumps(unames, ensure_ascii=False),
                    "def_en": 1 if def_en else 0,
                    "title": next_title,
                    "desc": next_desc,
                    "vurl": next_video,
                    "murl": next_manual,
                    "shots": json.dumps(next_shots, ensure_ascii=False),
                    "odept": next_odept,
                    "ocontact": next_ocontact,
                    "feat": bool(next_feat),
                    "ptc": bool(next_ptc),
                    "spec": json.dumps(next_spec, ensure_ascii=False),
                    "by": str(actor or "admin").strip()[:120] or "admin",
                    "at": now_iso(),
                    "item": item,
                },
            )
            if usernames is not None or (visibility_mode is not None and vis == "public") or (vis == "assigned" and unames):
                self._sync_item_grants(conn, actor, item, unames)
        updated = self.get_item(item)
        if updated and updated.get("category") == "preset" and (visibility_mode is not None or usernames is not None):
            try:
                from app.kb_bridge import sync_hosted_kb_tokens_acl_for_preset

                sync_hosted_kb_tokens_acl_for_preset(
                    self.engine,
                    item,
                    visibility_mode=updated["visibility_mode"],
                    allowed_users=updated["usernames"],
                    actor=actor,
                )
            except Exception as exc:
                logger.warning("同步数字员工 %s 托管知识令牌 ACL 失败: %s", item, exc)
        return updated

    def remove_item(self, item: str) -> dict | None:
        cur = self.get_item(item)
        if not cur:
            return None
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM catalog_items WHERE item = :i"), {"i": item})
            conn.execute(text("DELETE FROM user_enables WHERE item = :i"), {"i": item})
            conn.execute(text("DELETE FROM user_capability_grants WHERE item_id = :i"), {"i": item})
        if cur.get("category") == "preset":
            try:
                from app.kb_bridge import remove_hosted_kb_tokens_for_preset

                remove_hosted_kb_tokens_for_preset(self.engine, item, actor="admin")
            except Exception as exc:
                logger.warning("清理已删除数字员工 %s 的托管知识令牌失败: %s", item, exc)
        return cur

    @staticmethod
    def is_authorized(
        row: dict,
        username: str,
        user_grants: set[str] | None = None,
    ) -> bool:
        mode = row.get("visibility_mode") or "public"
        if mode in ("public", "all"):
            return True
        uname = str(username or "").strip()
        if not uname:
            return False
        if user_grants is not None and str(row.get("item") or "") in user_grants:
            return True
        if uname in set(row.get("usernames") or []):
            return True
        return False

    @staticmethod
    def _collect_preset_linked_ids(row: dict) -> set[str]:
        """收集数字员工（preset）或托管业务应用（app.nativePresets）绑定的全部技能与连接器 ID。"""
        out: set[str] = set()
        cat = str(row.get("category") or "")
        sp = row.get("spec") if isinstance(row.get("spec"), dict) else {}

        def _extract(spec_obj: dict | None) -> None:
            sdict = spec_obj if isinstance(spec_obj, dict) else {}
            pr = sdict.get("preset") if isinstance(sdict.get("preset"), dict) else sdict
            for key in ("skills", "mcps"):
                for cid in (sdict.get(key) or pr.get(key) or []):
                    val = str(cid or "").strip()
                    if val:
                        out.add(val)

        if cat == "preset":
            _extract(sp)
        elif cat == "app":
            for np in sp.get("nativePresets") or []:
                if isinstance(np, dict):
                    _extract(np)
        return out

    def is_user_authorized(self, row: dict, username: str) -> bool:
        uname = str(username or "").strip()
        if not uname:
            return False
        grants = self.list_user_grants(uname)
        return self.is_authorized(row, uname, grants)

    def is_user_effectively_authorized(self, row: dict, username: str) -> bool:
        """校验用户是否直接获权，或经由已授权且启用的数字员工/业务应用级联放行该技能/MCP。"""
        if self.is_user_authorized(row, username):
            return True
        if str(row.get("category") or "") not in ("skill", "mcp"):
            return False
        target_item = str(row.get("item") or "").strip()
        if not target_item:
            return False
        return any(
            str(r.get("item") or "") == target_item
            for r in self.list_authorized_for_user(username, include_apps=True)
        )

    def user_prefs(self, username: str) -> dict[str, str]:
        if not username:
            return {}
        with self.engine.connect() as conn:
            rows = conn.execute(
                text("SELECT item, state FROM user_enables WHERE username = :u"),
                {"u": username},
            ).all()
        return {str(r.item): str(r.state) for r in rows}

    def set_user_enable(self, username: str, item: str, enabled: bool) -> None:
        state = "enabled" if enabled else "disabled"
        now = now_iso()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO user_enables (username, item, state, updated_at)"
                    " VALUES (:u, :i, :st, :at)"
                    " ON CONFLICT (username, item) DO UPDATE SET"
                    " state = EXCLUDED.state, updated_at = EXCLUDED.updated_at"
                ),
                {"u": username, "i": item, "st": state, "at": now},
            )

    def enabled_user_counts(self) -> dict[str, int]:
        """精确计算含 default_enabled 与 public/assigned 规则的真实启用人数。"""
        self.ensure()
        snap = directory_snapshot(self.engine)
        _, verdicts = PlatformAccessStore(self.engine).evaluate_directory_users(snap)
        allowed_users = {u for u, (ok, _) in verdicts.items() if ok}
        pf_disabled = UserStatusStore(self.engine).disabled_usernames()
        try:
            with self.engine.connect() as conn:
                if sa_inspect(conn).has_table("seen_users"):
                    for sr in conn.execute(text("SELECT username FROM seen_users")):
                        su = str(sr.username or "").strip()
                        if su and su not in pf_disabled and su not in verdicts:
                            if PlatformAccessStore(self.engine).is_platform_access_allowed(su):
                                allowed_users.add(su)
        except Exception:
            pass

        enabled_by_item: dict[str, set[str]] = {}
        disabled_by_item: dict[str, set[str]] = {}
        with self.engine.connect() as conn:
            for r in conn.execute(text("SELECT username, item, state FROM user_enables")):
                u = str(r.username or "").strip()
                it = str(r.item or "").strip()
                if not u or not it or u in pf_disabled:
                    continue
                if str(r.state) == "enabled":
                    enabled_by_item.setdefault(it, set()).add(u)
                elif str(r.state) == "disabled":
                    disabled_by_item.setdefault(it, set()).add(u)

        grants_by_item = self.list_all_grants_by_item()
        all_rows = self.list_all()
        eff_by_item: dict[str, set[str]] = {}
        cascaded_users_by_item: dict[str, set[str]] = {}
        for row in all_rows:
            item_id = row["item"]
            en_set = enabled_by_item.get(item_id, set())
            dis_set = disabled_by_item.get(item_id, set())
            if row["visibility_mode"] == "public":
                auth_pool = allowed_users | en_set
                eff = (auth_pool - dis_set) if row["default_enabled"] else (auth_pool & en_set)
            else:
                granted_set = (set(grants_by_item.get(item_id) or []) | set(row.get("usernames") or [])) - pf_disabled
                eff = granted_set - dis_set
            eff_by_item[item_id] = set(eff)
            if row["category"] in ("preset", "app") and eff:
                for linked_id in self._collect_preset_linked_ids(row):
                    cascaded_users_by_item.setdefault(linked_id, set()).update(eff)

        counts: dict[str, int] = {}
        for row in all_rows:
            item_id = row["item"]
            eff = set(eff_by_item.get(item_id, set()))
            if row["category"] in ("skill", "mcp") and item_id in cascaded_users_by_item:
                dis_set = disabled_by_item.get(item_id, set())
                eff |= cascaded_users_by_item[item_id] - dis_set
            counts[item_id] = len(eff)
        return counts

    def list_authorized_for_user(
        self, username: str, *, include_apps: bool = False
    ) -> list[dict]:
        uname = str(username or "").strip()
        grants = self.list_user_grants(uname) if uname else set()
        prefs = self.user_prefs(uname)
        all_rows = self.list_all()
        out = []
        included_ids: set[str] = set()
        cascaded_linked_ids: set[str] = set()

        for row in all_rows:
            if not self.is_authorized(row, uname, grants):
                continue
            pref = prefs.get(row["item"])
            if row["item"] in CORE_FOUNDATION_CATALOG_IDS:
                effective = True
            elif row.get("visibility_mode") == "assigned":
                # 管理员显式指定授权的专属能力（业务应用/数字员工/技能/MCP）默认自动开启，同时尊重员工本人手动关闭偏好
                effective = pref != "disabled"
            else:
                effective = (row["default_enabled"] and pref != "disabled") or (pref == "enabled")

            if effective and row["category"] in ("preset", "app"):
                cascaded_linked_ids.update(self._collect_preset_linked_ids(row))

            if row["category"] == "app" and not include_apps:
                continue
            included_ids.add(row["item"])
            out.append(
                {
                    **row,
                    "enabled": bool(effective),
                    "mine": bool(effective),
                    "user_pref": pref or "",
                }
            )

        # 专员级联绑定技能与连接器自动放行：
        # 1) 对已在列表中的公共按需（default_enabled=False）技能/MCP，被已启用专员/应用绑定且用户未手动关闭时自动升级为开启；
        # 2) 对未直接授权的专属技能/MCP，随所属已启用专员/应用级联放行，无需逐个二次授权。
        if cascaded_linked_ids:
            for item_out in out:
                if (
                    item_out["category"] in ("skill", "mcp")
                    and item_out["item"] in cascaded_linked_ids
                    and not item_out["enabled"]
                    and item_out.get("user_pref") != "disabled"
                ):
                    item_out["enabled"] = True
                    item_out["mine"] = True
                    item_out["auto_bundled"] = True

            for row in all_rows:
                if row["item"] in included_ids:
                    continue
                if row["category"] not in ("skill", "mcp"):
                    continue
                if row["item"] not in cascaded_linked_ids:
                    continue
                pref = prefs.get(row["item"])
                effective = pref != "disabled"
                included_ids.add(row["item"])
                out.append(
                    {
                        **row,
                        "enabled": bool(effective),
                        "mine": bool(effective),
                        "auto_bundled": True,
                        "user_pref": pref or "",
                    }
                )
        return out

    def list_instance_fulfillment(self, username: str) -> dict:
        """供 GET /api/instance/market（fulfill-plugins.sh 与 dsh-web-market/host.js）读取：
        1. 已授权且启用（默认启用未手动关闭，或员工按需开启）的 category=='app'（业务应用，kind=='plugin'）自动下发挂载至「工具箱 ›」浮层；
        2. 已授权且生效（默认启用未手动关闭，或个人已开启）的 preset / skill / mcp / plugin 一并下发；
        3. 附带本人我的工坊未封禁自建项与已封禁黑名单。
        """
        default_reg = os.environ.get("DSH_NPM_REGISTRY", "http://verdaccio:4873").rstrip("/")
        authorized = self.list_authorized_for_user(username, include_apps=True)
        preset_linked_ids: set[str] = set()
        for row in authorized:
            if row["category"] in ("preset", "app") and row["enabled"]:
                preset_linked_ids.update(self._collect_preset_linked_ids(row))

        items = []
        for row in authorized:
            if row["category"] == "app":
                # 业务应用与其余四类统一：已授权且员工未手动关闭（或按需开启）时自动下发挂载
                if row["enabled"]:
                    items.append(
                        {
                            "item": row["item"],
                            "category": "app",
                            "kind": "plugin",
                            "title": row["title"],
                            "description": row["description"],
                            "version": row["version"],
                            "featured": bool(row.get("featured")),
                            "demo_video_url": row.get("demo_video_url") or "",
                            "manual_url": row.get("manual_url") or "",
                            "screenshots": row.get("screenshots") or [],
                            "owner_dept": row.get("owner_dept") or "",
                            "owner_contact": row.get("owner_contact") or "",
                            "spec": {"registry": default_reg, **row["spec"], "version": row["version"]},
                        }
                    )
            elif row["enabled"] or (
                row["category"] in ("skill", "mcp")
                and row["item"] in preset_linked_ids
                and row.get("user_pref") != "disabled"
            ):
                spec_out = {**row["spec"], "version": row["version"]}
                if row["kind"] == "plugin":
                    spec_out.setdefault("registry", default_reg)
                if row["category"] == "preset":
                    spec_out["ptc_enabled"] = bool(row.get("ptc_enabled"))
                items.append(
                    {
                        "item": row["item"],
                        "category": row["category"],
                        "kind": row["kind"],
                        "title": row["title"],
                        "description": row["description"],
                        "version": row["version"],
                        "default_enabled": row["default_enabled"],
                        "enabled": bool(row["enabled"]),
                        "auto_bundled": bool(row.get("auto_bundled")) or (not bool(row["enabled"])),
                        "featured": bool(row.get("featured")),
                        "ptc_enabled": bool(row.get("ptc_enabled")),
                        "demo_video_url": row.get("demo_video_url") or "",
                        "manual_url": row.get("manual_url") or "",
                        "screenshots": row.get("screenshots") or [],
                        "owner_dept": row.get("owner_dept") or "",
                        "owner_contact": row.get("owner_contact") or "",
                        "spec": spec_out,
                    }
                )

        ws_all = self.list_workshop_items(username=username)
        workshop_active = []
        for w in ws_all:
            if w["status"] != "active":
                continue
            if w.get("category") in ("app", "plugin") and isinstance(w.get("spec"), dict):
                w_sp = dict(w["spec"])
                if not w_sp.get("has_service") and w_sp.get("tarball_rel"):
                    w_sp["tarball_url"] = f"/api/instance/workshop-bundles/{w['id']}/tarball"
                workshop_active.append({**w, "spec": w_sp})
            else:
                workshop_active.append(w)
        banned_slugs = [w["slug"] for w in ws_all if w["status"] == "banned"]
        reset_nonce = self.get_user_profile_reset_nonce(username)
        return {
            "items": items,
            "workshop": workshop_active,
            "banned_workshop_slugs": banned_slugs,
            "profile_reset_nonce": reset_nonce,
        }

    def get_user_profile_reset_nonce(self, username: str) -> str:
        if not username:
            return ""
        conf = ConfigStore(self.engine)
        conf.ensure()
        raw = conf.get_all().get("profile_reset_nonces") or "{}"
        try:
            mp = json.loads(raw)
        except Exception:
            mp = {}
        return str((mp or {}).get(username) or "") if isinstance(mp, dict) else ""

    def mark_user_profile_reset(self, actor: str, username: str) -> str:
        """清除用户个人对 plugin 类的覆盖开关并生成新的黄金 Profile 重置口令（保留工作区文件、数字员工、技能与连接器偏好）。"""
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "DELETE FROM user_enables WHERE username = :u AND item IN ("
                    " SELECT item FROM catalog_items WHERE category = 'plugin')"
                ),
                {"u": username},
            )
        conf = ConfigStore(self.engine)
        conf.ensure()
        raw = conf.get_all().get("profile_reset_nonces") or "{}"
        try:
            mp = json.loads(raw)
        except Exception:
            mp = {}
        if not isinstance(mp, dict):
            mp = {}
        nonce = f"{now_iso()}-{secrets.token_hex(4)}"
        mp[username] = nonce
        conf.set(str(actor or username)[:120], "profile_reset_nonces", json.dumps(mp, ensure_ascii=False))
        return nonce

    # ---- 我的工坊（个人技能 / 受控远程连接器 / 自建数字员工） ----

    def resolve_or_generate_slug(
        self,
        username: str,
        category: str,
        *,
        slug: str = "",
        title: str = "",
        item_id: int | None = None,
    ) -> str:
        clean_slug = str(slug or "").strip().lower()
        if clean_slug:
            if not _SLUG_RE.match(clean_slug):
                raise ValueError("标识仅限小写字母、数字与连字符（2~49 个字符，字母或数字开头）")
            return clean_slug
        if item_id:
            cur = self.get_workshop_item(int(item_id))
            if cur and cur["username"] == username and cur["category"] == category:
                return cur["slug"]
        prefix = {"preset": "emp", "skill": "sk", "mcp": "conn", "app": "app", "plugin": "plg"}.get(category, "ws")
        ascii_stem = re.sub(r"[^a-z0-9]+", "-", str(title or "").lower()).strip("-")[:24]
        base = f"{prefix}-{ascii_stem}" if len(ascii_stem) >= 2 else f"{prefix}-{secrets.token_hex(3)}"
        base = re.sub(r"-+", "-", base).strip("-")[:40]
        candidate = base
        while self.get_workshop_by_slug(username, category, candidate):
            candidate = f"{base[:34]}-{secrets.token_hex(2)}"
        return candidate

    def save_workshop_item(
        self,
        username: str,
        *,
        category: str,
        slug: str = "",
        title: str,
        description: str = "",
        spec: dict | None = None,
        item_id: int | None = None,
    ) -> dict:
        if category not in WORKSHOP_CATEGORIES:
            raise ValueError("工坊仅支持业务应用（app）、数字员工（preset）、技能（skill）、MCP 连接器（mcp）与工作台插件（plugin）")
        clean_title = str(title or "").strip()[:120]
        if not clean_title:
            raise ValueError("名称不能为空")
        clean_slug = self.resolve_or_generate_slug(
            username, category, slug=slug, title=clean_title, item_id=item_id
        )
        existing = self.get_workshop_by_slug(username, category, clean_slug)
        if existing and existing["status"] == "banned":
            raise PermissionError(f"该自建能力已被平台管理员封禁（原因：{existing['ban_reason'] or '合规管控'}），禁止覆盖")
        now = now_iso()
        payload = json.dumps(spec or {}, ensure_ascii=False)
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO workshop_items"
                    " (username, category, slug, title, description, spec, status, ban_reason, created_at, updated_at)"
                    " VALUES (:u, :cat, :slug, :title, :desc, :spec, 'active', '', :at, :at)"
                    " ON CONFLICT (username, category, slug) DO UPDATE SET"
                    " title = EXCLUDED.title, description = EXCLUDED.description,"
                    " spec = EXCLUDED.spec, updated_at = EXCLUDED.updated_at"
                ),
                {
                    "u": username,
                    "cat": category,
                    "slug": clean_slug,
                    "title": clean_title,
                    "desc": str(description or "").strip()[:_SKILL_DESC_MAX],
                    "spec": payload,
                    "at": now,
                },
            )
        return self.get_workshop_by_slug(username, category, clean_slug)

    @staticmethod
    def _hydrate_workshop(r) -> dict:
        try:
            spec = json.loads(r.spec or "{}")
        except Exception:
            spec = {}
        return {
            "id": r.id,
            "username": r.username,
            "category": r.category,
            "slug": r.slug,
            "title": r.title,
            "description": r.description or "",
            "spec": spec,
            "status": r.status or "active",
            "ban_reason": r.ban_reason or "",
            "created_at": r.created_at or "",
            "updated_at": r.updated_at or "",
        }

    def get_workshop_by_slug(self, username: str, category: str, slug: str) -> dict | None:
        with self.engine.connect() as conn:
            r = conn.execute(
                text(
                    "SELECT id, username, category, slug, title, description, spec,"
                    " status, ban_reason, created_at, updated_at"
                    " FROM workshop_items WHERE username = :u AND category = :c AND slug = :s"
                ),
                {"u": username, "c": category, "s": slug},
            ).first()
        return self._hydrate_workshop(r) if r else None

    def get_workshop_item(self, item_id: int) -> dict | None:
        with self.engine.connect() as conn:
            r = conn.execute(
                text(
                    "SELECT id, username, category, slug, title, description, spec,"
                    " status, ban_reason, created_at, updated_at"
                    " FROM workshop_items WHERE id = :id"
                ),
                {"id": int(item_id)},
            ).first()
        return self._hydrate_workshop(r) if r else None

    def list_workshop_items(
        self, *, username: str = "", category: str = "", status: str = ""
    ) -> list[dict]:
        clauses = []
        params: dict = {}
        if username:
            clauses.append("username = :u")
            params["u"] = username
        if category:
            clauses.append("category = :c")
            params["c"] = category
        if status:
            clauses.append("status = :st")
            params["st"] = status
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, username, category, slug, title, description, spec,"
                    " status, ban_reason, created_at, updated_at"
                    f" FROM workshop_items{where} ORDER BY id DESC"
                ),
                params,
            ).all()
        return [self._hydrate_workshop(r) for r in rows]

    def delete_workshop_item(self, item_id: int, *, owner: str = "") -> dict | None:
        cur = self.get_workshop_item(item_id)
        if not cur:
            return None
        if owner and cur["username"] != owner:
            raise PermissionError("无权删除他人的工坊条目")
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM workshop_items WHERE id = :id"), {"id": int(item_id)})
        return cur

    def set_workshop_ban(self, item_id: int, banned: bool, reason: str = "") -> dict | None:
        cur = self.get_workshop_item(item_id)
        if not cur:
            return None
        st = "banned" if banned else "active"
        now = now_iso()
        clean_rs = str(reason or "").strip()[:300] if banned else ""
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE workshop_items SET status = :st, ban_reason = :rs, updated_at = :at"
                    " WHERE id = :id"
                ),
                {
                    "st": st,
                    "rs": clean_rs,
                    "at": now,
                    "id": int(item_id),
                },
            )
            if banned:
                conn.execute(
                    text(
                        "UPDATE publish_requests SET status = 'rejected', reviewer = 'system',"
                        " review_note = :rs, reviewed_at = :at"
                        " WHERE workshop_item_id = :id AND status = 'pending'"
                    ),
                    {"rs": clean_rs or "工坊源条目已被封禁", "at": now, "id": int(item_id)},
                )
        if banned:
            pkg_name = f"@workshop/{cur['category']}-{cur['username']}-{cur['slug']}".lower()
            self.remove_item(pkg_name)
        return self.get_workshop_item(item_id)

    # ---- 上架审核队列 ----

    def create_publish_request(
        self,
        username: str,
        *,
        workshop_item_id: int,
        target_scope: str = "assigned",
        note: str = "",
    ) -> dict:
        ws = self.get_workshop_item(workshop_item_id)
        if not ws or ws["username"] != username:
            raise LookupError("未找到该个人自建能力")
        if ws["status"] == "banned":
            raise PermissionError("该自建能力已被封禁，不可申请上架")
        scope = str(target_scope or "assigned").strip().lower()
        if scope not in VISIBILITY_MODES:
            raise ValueError("拟共享范围仅支持 public（全员公开）或 assigned（指定人员）")

        now = now_iso()
        params = {
            "u": username,
            "wid": ws["id"],
            "cat": ws["category"],
            "slug": ws["slug"],
            "title": ws["title"],
            "desc": ws["description"],
            "scope": scope,
            "oids": "[]",
            "payload": json.dumps(ws["spec"], ensure_ascii=False),
            "note": str(note or "").strip()[:400],
            "at": now,
        }
        with self.engine.begin() as conn:
            existing_pending = conn.execute(
                text(
                    "SELECT id FROM publish_requests"
                    " WHERE workshop_item_id = :wid AND status = 'pending'"
                    " ORDER BY id DESC LIMIT 1"
                ),
                {"wid": ws["id"]},
            ).first()
            if existing_pending:
                rid = int(existing_pending.id)
                conn.execute(
                    text(
                        "UPDATE publish_requests SET"
                        " title = :title, description = :desc, target_scope = :scope,"
                        " target_org_ids = :oids, payload_json = :payload, note = :note, created_at = :at"
                        " WHERE id = :rid AND status = 'pending'"
                    ),
                    {**params, "rid": rid},
                )
            elif self.engine.dialect.name == "postgresql":
                rid = conn.execute(
                    text(
                        "INSERT INTO publish_requests"
                        " (username, workshop_item_id, category, slug, title, description,"
                        "  target_scope, target_org_ids, payload_json, note, status, created_at)"
                        " VALUES (:u, :wid, :cat, :slug, :title, :desc,"
                        "  :scope, :oids, :payload, :note, 'pending', :at) RETURNING id"
                    ),
                    params,
                ).scalar()
            else:
                res = conn.execute(
                    text(
                        "INSERT INTO publish_requests"
                        " (username, workshop_item_id, category, slug, title, description,"
                        "  target_scope, target_org_ids, payload_json, note, status, created_at)"
                        " VALUES (:u, :wid, :cat, :slug, :title, :desc,"
                        "  :scope, :oids, :payload, :note, 'pending', :at)"
                    ),
                    params,
                )
                rid = res.lastrowid
        return self.get_publish_request(int(rid or 0))

    @staticmethod
    def _hydrate_pub_req(r) -> dict:
        try:
            payload = json.loads(r.payload_json or "{}")
        except Exception:
            payload = {}
        raw_scope = str(r.target_scope or "assigned").strip().lower()
        norm_scope = "public" if raw_scope == "public" else "assigned"
        return {
            "id": r.id,
            "username": r.username,
            "workshop_item_id": r.workshop_item_id,
            "category": r.category,
            "slug": r.slug,
            "title": r.title,
            "description": r.description or "",
            "target_scope": norm_scope,
            "payload": payload,
            "note": r.note or "",
            "status": r.status or "pending",
            "reviewer": r.reviewer or "",
            "review_note": r.review_note or "",
            "published_item": r.published_item or "",
            "created_at": r.created_at or "",
            "reviewed_at": r.reviewed_at or "",
        }

    def get_publish_request(self, req_id: int) -> dict | None:
        with self.engine.connect() as conn:
            r = conn.execute(
                text(
                    "SELECT id, username, workshop_item_id, category, slug, title, description,"
                    " target_scope, target_org_ids, payload_json, note, status,"
                    " reviewer, review_note, published_item, created_at, reviewed_at"
                    " FROM publish_requests WHERE id = :id"
                ),
                {"id": int(req_id)},
            ).first()
        return self._hydrate_pub_req(r) if r else None

    def list_publish_requests(self, *, username: str = "", status: str = "") -> list[dict]:
        clauses = []
        params: dict = {}
        if username:
            clauses.append("username = :u")
            params["u"] = username
        if status:
            clauses.append("status = :st")
            params["st"] = status
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, username, workshop_item_id, category, slug, title, description,"
                    " target_scope, target_org_ids, payload_json, note, status,"
                    " reviewer, review_note, published_item, created_at, reviewed_at"
                    f" FROM publish_requests{where} ORDER BY id DESC"
                ),
                params,
            ).all()
        return [self._hydrate_pub_req(r) for r in rows]

    def mark_publish_request(
        self,
        req_id: int,
        *,
        status: str,
        reviewer: str,
        review_note: str = "",
        published_item: str = "",
    ) -> dict | None:
        with self.engine.begin() as conn:
            res = conn.execute(
                text(
                    "UPDATE publish_requests SET status = :st, reviewer = :rev,"
                    " review_note = :note, published_item = :pub, reviewed_at = :at"
                    " WHERE id = :id AND status = 'pending'"
                ),
                {
                    "st": status,
                    "rev": reviewer,
                    "note": str(review_note or "")[:400],
                    "pub": str(published_item or "")[:200],
                    "at": now_iso(),
                    "id": int(req_id),
                },
            )
            if not res.rowcount:
                raise ValueError("该审核单已被处理")
        return self.get_publish_request(req_id)


def _mask_mcp_headers(headers_obj, placeholder: str = "******") -> dict:
    if not isinstance(headers_obj, dict):
        return {}
    return {str(k): (placeholder if str(v).strip() else "") for k, v in headers_obj.items()}


_ENV_TEMPLATE_ONLY_RE = re.compile(r"^(?:[A-Za-z]+\s+)?\$\{[A-Z0-9_]+\}$")


def _mask_catalog_mcp_headers(headers_obj) -> dict:
    """目录项对浏览器回显时：保留 ${VAR} 环境变量占位符，单向掩码任何字面量鉴权密钥。"""
    if not isinstance(headers_obj, dict):
        return {}
    out = {}
    for k, v in headers_obj.items():
        sv = str(v or "").strip()
        if not sv:
            out[str(k)] = ""
        elif _ENV_TEMPLATE_ONLY_RE.match(sv):
            out[str(k)] = sv
        else:
            out[str(k)] = "******"
    return out


_SECRET_ENV_KEY_RE = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASS|PWD|AUTH|COOKIE|CREDENTIAL)", re.IGNORECASE)
_RESERVED_RUNTIME_ENV_KEYS = {
    "PATH", "HOME", "HOSTNAME", "LD_PRELOAD", "LD_LIBRARY_PATH", "PYTHONPATH", "NODE_OPTIONS",
    "DSH_PLATFORM_URL", "DSH_SERVICE_TOKEN", "DSH_APP_DB_URL", "DSH_APP_DATA_DIR",
    "DSH_APP_NAME", "DSH_APP_HOST_PORT", "DSH_OPEN_API_URL", "DSH_LLM_BASE_URL", "DSH_LLM_API_KEY",
}


def _is_secret_env_key(key_name: str) -> bool:
    return bool(_SECRET_ENV_KEY_RE.search(str(key_name or "")))


def _mask_runtime_config_for_browser(rt_cfg: dict | None) -> dict:
    if not isinstance(rt_cfg, dict):
        return {}
    out = dict(rt_cfg)
    raw_env = out.get("env_overrides")
    if isinstance(raw_env, dict):
        masked_env: dict[str, str] = {}
        for k, v in raw_env.items():
            sk = str(k).strip()
            sv = str(v or "")
            if not sk:
                continue
            masked_env[sk] = ("******" if (sv and _is_secret_env_key(sk)) else sv)
        out["env_overrides"] = masked_env
    return out


def _normalize_app_runtime_config(raw_cfg: dict | None, prev_cfg: dict | None = None) -> dict:
    src = raw_cfg if isinstance(raw_cfg, dict) else {}
    prev = prev_cfg if isinstance(prev_cfg, dict) else {}
    prev_env = prev.get("env_overrides") if isinstance(prev.get("env_overrides"), dict) else {}

    model_tier = str(
        src.get("default_model_tier")
        if "default_model_tier" in src
        else (prev.get("default_model_tier") or "")
    ).strip()[:80]
    if model_tier and not re.fullmatch(r"[A-Za-z0-9._:/-]{1,80}", model_tier):
        raise ValueError("默认模型档位标识包含非法字符")

    mem_limit = str(
        src.get("mem_limit") if "mem_limit" in src else (prev.get("mem_limit") or "512m")
    ).strip().lower() or "512m"
    if not re.fullmatch(r"\d+(?:\.\d+)?[mg]", mem_limit):
        raise ValueError(f"内存配额格式非法（{mem_limit}），请填写如 512m、1g、2g")

    raw_cpu = src.get("cpu_limit") if "cpu_limit" in src else prev.get("cpu_limit", 2.0)
    try:
        cpu_limit = round(max(0.25, min(float(raw_cpu if raw_cpu not in ("", None) else 2.0), 16.0)), 2)
    except (TypeError, ValueError) as exc:
        raise ValueError("CPU 配额必须为 0.25 ~ 16 之间的数字") from exc

    raw_timeout = (
        src.get("proxy_timeout_sec")
        if "proxy_timeout_sec" in src
        else prev.get("proxy_timeout_sec", os.environ.get("DSH_APP_PROXY_TIMEOUT_SEC", "300"))
    )
    try:
        proxy_timeout_sec = max(15, min(1800, int(raw_timeout if raw_timeout not in ("", None) else 300)))
    except (TypeError, ValueError) as exc:
        raise ValueError("反向代理流式超时时间必须是 15 ~ 1800 之间的整数秒") from exc

    env_overrides: dict[str, str] = {}
    if "env_overrides" in src:
        raw_env = src.get("env_overrides")
        if isinstance(raw_env, list):
            pairs = [
                (row.get("key") or row.get("name"), row.get("value"))
                for row in raw_env
                if isinstance(row, dict)
            ]
        elif isinstance(raw_env, dict):
            pairs = list(raw_env.items())
        else:
            pairs = []
        for k, v in pairs[:80]:
            sk = str(k or "").strip().upper()
            if not sk:
                continue
            if not re.fullmatch(r"[A-Z_][A-Z0-9_]{1,63}", sk):
                raise ValueError(f"环境变量名 {sk} 格式非法（仅允许大写字母、数字与下划线）")
            if sk in _RESERVED_RUNTIME_ENV_KEYS:
                raise ValueError(f"环境变量 {sk} 为平台受管系统注入项，禁止手动覆盖")
            sv = str(v if v is not None else "")[:2000]
            if any(ch in sv for ch in ("\r", "\n", "\x00")):
                raise ValueError(f"环境变量 {sk} 值不得包含换行符或空字符")
            if sv == "******" and sk in prev_env:
                env_overrides[sk] = str(prev_env[sk])
            elif sv != "******":
                env_overrides[sk] = sv
    else:
        env_overrides = {str(k): str(v) for k, v in prev_env.items()}

    return {
        "default_model_tier": model_tier,
        "mem_limit": mem_limit,
        "cpu_limit": cpu_limit,
        "proxy_timeout_sec": proxy_timeout_sec,
        "env_overrides": env_overrides,
    }


def _mask_catalog_item_for_browser(row: dict) -> dict:
    if not isinstance(row, dict):
        return row
    out = dict(row)
    sp = out.get("spec")
    if isinstance(sp, dict):
        sp_copy = dict(sp)
        changed = False
        if isinstance(sp_copy.get("mcp"), dict):
            mcp_copy = dict(sp_copy["mcp"])
            if isinstance(mcp_copy.get("headers"), dict):
                mcp_copy["headers"] = _mask_catalog_mcp_headers(mcp_copy["headers"])
            if isinstance(mcp_copy.get("upstream_headers"), dict):
                mcp_copy["upstream_headers"] = _mask_catalog_mcp_headers(mcp_copy["upstream_headers"])
            if isinstance(mcp_copy.get("env"), dict):
                mcp_copy["env"] = {
                    str(ek): ("******" if (str(ev or "") and _is_secret_env_key(str(ek))) else str(ev or ""))
                    for ek, ev in mcp_copy["env"].items()
                    if str(ek or "").strip()
                }
            sp_copy["mcp"] = mcp_copy
            changed = True
        if isinstance(sp_copy.get("runtime_config"), dict):
            sp_copy["runtime_config"] = _mask_runtime_config_for_browser(sp_copy["runtime_config"])
            changed = True
        if changed:
            out["spec"] = sp_copy
    return out


def _mask_workshop_item_for_browser(it: dict) -> dict:
    out = dict(it)
    if out.get("category") == "mcp" and isinstance(out.get("spec"), dict):
        spec_copy = dict(out["spec"])
        if isinstance(spec_copy.get("headers"), dict):
            spec_copy["headers"] = _mask_mcp_headers(spec_copy["headers"], "******")
        if isinstance(spec_copy.get("upstream_headers"), dict):
            spec_copy["upstream_headers"] = _mask_mcp_headers(spec_copy["upstream_headers"], "******")
        if isinstance(spec_copy.get("env"), dict):
            spec_copy["env"] = {
                str(ek): ("******" if (str(ev or "") and _is_secret_env_key(str(ek))) else str(ev or ""))
                for ek, ev in spec_copy["env"].items()
                if str(ek or "").strip()
            }
        out["spec"] = spec_copy
    return out


def _mask_pub_req_for_browser(r: dict) -> dict:
    out = dict(r)
    if out.get("category") == "mcp" and isinstance(out.get("payload"), dict):
        p_copy = dict(out["payload"])
        if isinstance(p_copy.get("headers"), dict):
            p_copy["headers"] = _mask_mcp_headers(p_copy["headers"], "******")
        if isinstance(p_copy.get("upstream_headers"), dict):
            p_copy["upstream_headers"] = _mask_mcp_headers(p_copy["upstream_headers"], "******")
        if isinstance(p_copy.get("env"), dict):
            p_copy["env"] = {
                str(ek): ("******" if (str(ev or "") and _is_secret_env_key(str(ek))) else str(ev or ""))
                for ek, ev in p_copy["env"].items()
                if str(ek or "").strip()
            }
        out["payload"] = p_copy
    return out


# ---- 原生 DSH Bundle (.tgz) 元数据与随包 @deepseek-ai/dsh-agent-preset 解析 ----


def extract_native_presets_from_tgz(data: bytes, manifest: dict) -> list[dict]:
    """从原生 DSH Bundle (.tgz) 的 dsh.bundle.patch 中静态提取全部 `@deepseek-ai/dsh-agent-preset` 声明。"""
    entry_map: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        for m in tf.getmembers():
            if not m.isfile():
                continue
            norm = m.name.replace("\\", "/").lstrip("./")
            fp = tf.extractfile(m)
            entry_map[norm] = fp.read() if fp is not None else b""
    return extract_native_presets_from_entries(entry_map, manifest)


def extract_tgz_manifest(data: bytes) -> dict:
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        for m in tf.getmembers():
            raw_name = m.name.replace("\\", "/")
            if "\x00" in raw_name or raw_name.startswith("/"):
                raise ValueError(f"能力包存在非法绝对路径或特殊字符: {m.name}")
            parts = raw_name.lstrip("./").split("/")
            if ".." in parts or (parts and ":" in parts[0]):
                raise ValueError(f"能力包存在非法越界路径: {m.name}")
            if m.issym() or m.islnk() or m.isdev() or m.isfifo():
                raise ValueError(f"能力包存在非法符号链接或特殊设备文件: {m.name}")
        member = tf.getmember("package/package.json")
        if not member.isfile():
            raise ValueError("package.json 不能为符号链接或特殊文件")
        if member.size > 1_000_000:
            raise ValueError("package.json 体积超过上限")
        fp = tf.extractfile(member)
        raw = fp.read(1_000_001) if fp is not None else b""
        if len(raw) > 1_000_000:
            raise ValueError("package.json 解压体积超过上限")
        return json.loads(raw)


_MANAGED_SVC_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,28}$")
_RESERVED_MANAGED_SVCS = {
    "platform", "hub", "verdaccio", "model-gateway",
    "egress-proxy", "mock-isc", "litellm-db", "platform-db",
    "mock-llm", "market-sync", "instance-image",
    "pypi", "npm", "artifacts",
}
_TGZ_SINGLE_FILE_MAX = 20 * 1024 * 1024
_TGZ_UNCOMPRESSED_MAX = 80 * 1024 * 1024
_ZIP_SINGLE_FILE_MAX = 2 * 1024 * 1024
_ZIP_UNCOMPRESSED_MAX = 12 * 1024 * 1024
_DISABLED_CLIENT_INJECTS = {
    "@deepseek-ai/dsh-client-ui-plugin-manager",
    "@deepseek-ai/dsh-client-ui-settings-plugins",
}
_HOST_SERVICE_SIGNAL_RE = re.compile(
    r"\b(?:connection|fetch\.register|agentTools|mcpManager|commands|agentPresets|systemPrompt|import\s*\(|require\s*\(|node:)\b"
)


def normalize_plugin_tgz_for_intranet(data: bytes, manifest: dict) -> tuple[bytes, dict, bool]:
    """对上传的插件/业务应用 .tgz 执行内网离线兼容清洗，并识别是否包含非空 Node 宿主服务（cordis.patch.yml + host.js）：
    1. 放宽 @deepseek-ai/* peerDependencies 为 '*' 并标记 peerDependenciesMeta[*].optional = True（防止离线 pnpm auto-install-peers 404）；
    2. 移除 engines.dsh 版本锁与已停用客户端注入项；
    3. 识别非托管外部容器（无 service/）且携带真实宿主逻辑或运行期 npm 依赖的业务应用（has_host_service=True）。
    """
    cleaned_manifest = json.loads(json.dumps(manifest))
    changed = False

    if isinstance(cleaned_manifest.get("engines"), dict) and "dsh" in cleaned_manifest["engines"]:
        cleaned_manifest["engines"].pop("dsh", None)
        if not cleaned_manifest["engines"]:
            cleaned_manifest.pop("engines", None)
        changed = True

    dsh_meta = cleaned_manifest.get("dsh") if isinstance(cleaned_manifest.get("dsh"), dict) else {}
    if isinstance(dsh_meta.get("client"), dict) and isinstance(dsh_meta["client"].get("inject"), list):
        orig_inject = dsh_meta["client"]["inject"]
        kept_inject = [x for x in orig_inject if str(x).strip() not in _DISABLED_CLIENT_INJECTS]
        if kept_inject != orig_inject:
            dsh_meta["client"]["inject"] = kept_inject
            changed = True

    peer_deps = cleaned_manifest.get("peerDependencies")
    if isinstance(peer_deps, dict) and peer_deps:
        peer_meta = (
            dict(cleaned_manifest.get("peerDependenciesMeta"))
            if isinstance(cleaned_manifest.get("peerDependenciesMeta"), dict)
            else {}
        )
        for p_name in list(peer_deps.keys()):
            if str(p_name).startswith("@deepseek-ai/") and peer_deps[p_name] != "*":
                peer_deps[p_name] = "*"
                changed = True
            cur_pm = peer_meta.get(p_name)
            if not isinstance(cur_pm, dict) or cur_pm.get("optional") is not True:
                peer_meta[p_name] = {**(cur_pm if isinstance(cur_pm, dict) else {}), "optional": True}
                changed = True
        if cleaned_manifest.get("peerDependenciesMeta") != peer_meta:
            cleaned_manifest["peerDependenciesMeta"] = peer_meta
            changed = True

    entries: list[tuple[str, bytes, int]] = []
    entry_map: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        for m in tf.getmembers():
            if not m.isfile():
                continue
            norm = m.name.replace("\\", "/").lstrip("./")
            fp = tf.extractfile(m)
            raw = fp.read() if fp is not None else b""
            entries.append((norm, raw, m.mode or 0o644))
            entry_map[norm] = raw

    has_host_service = False
    explicit_flag = dsh_meta.get("requiresHostBoot")
    has_patch = bool(
        (isinstance(dsh_meta.get("bundle"), dict) and dsh_meta["bundle"].get("patch"))
        or "package/cordis.patch.yml" in entry_map
        or "package/cordis.patch.yaml" in entry_map
    )
    has_external_be = isinstance(dsh_meta.get("backend"), dict) and bool(
        dsh_meta["backend"].get("serviceName") or dsh_meta["backend"].get("name")
    )
    if explicit_flag is True:
        has_host_service = True
    elif explicit_flag is False or has_external_be:
        has_host_service = False
    elif has_patch:
        deps = cleaned_manifest.get("dependencies") if isinstance(cleaned_manifest.get("dependencies"), dict) else {}
        if any(k and k != "@dsh-web/ui" for k in deps):
            has_host_service = True
        else:
            main_rel = str(cleaned_manifest.get("main") or "host.js").strip().lstrip("./")
            host_bytes = entry_map.get(f"package/{main_rel}") or entry_map.get("package/host.js") or b""
            if host_bytes:
                host_src = host_bytes.decode("utf-8", errors="ignore")
                stripped = re.sub(r"/\*[\s\S]*?\*/|//.*$", "", host_src, flags=re.M)
                if _HOST_SERVICE_SIGNAL_RE.search(stripped):
                    has_host_service = True

    if not changed:
        return data, cleaned_manifest, has_host_service

    new_pkg_bytes = (json.dumps(cleaned_manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    norm_entries = [
        (arc, new_pkg_bytes if arc == "package/package.json" else content, mode)
        for arc, content, mode in entries
    ]
    return _pack_deterministic_tgz(norm_entries), cleaned_manifest, has_host_service


def _pack_deterministic_tgz(entries: list[tuple[str, bytes, int]]) -> bytes:
    """生成时间戳恒定（mtime=0）的确定性 .tgz 字节流，确保跨秒/跨天重跑 SHA256/SHA512 100% 幂等一致。"""
    out_buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=out_buf, mtime=0) as gz_out:
        with tarfile.open(fileobj=gz_out, mode="w") as tf_out:
            for arc, body, mode in entries:
                ti = tarfile.TarInfo(arc)
                ti.size = len(body)
                ti.mode = mode
                ti.mtime = 0
                tf_out.addfile(ti, io.BytesIO(body))
    return out_buf.getvalue()


def ensure_managed_app_database(engine, svc_name: str) -> str:
    """为全栈托管业务应用（service/Dockerfile）在底座数据库实例中幂等创建独立隔离的 PostgreSQL 库与受限角色（非 PG 环境回退 /data/app.db）。"""
    safe_ident = re.sub(r"[^a-z0-9_]", "_", str(svc_name or "").strip().lower()).strip("_")[:40]
    if not safe_ident:
        raise ValueError(f"非法的托管应用数据库标识: {svc_name}")
    if engine.dialect.name != "postgresql":
        return "sqlite:////data/app.db"

    db_name = f"dsh_app_{safe_ident}"
    role_name = f"dsh_app_{safe_ident}"
    conf = ConfigStore(engine)
    conf.ensure()
    pw_key = f"managed_app_db_pw:{safe_ident}"
    app_pw = ""
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT value FROM platform_config WHERE key = :k"),
            {"k": pw_key},
        ).first()
        if row and str(row.value or "").strip():
            app_pw = str(row.value).strip()
    if not app_pw:
        legacy_pw = ""
        raw_secrets = conf.get_all().get("managed_app_db_passwords") or "{}"
        try:
            pw_map = json.loads(raw_secrets)
        except Exception:
            pw_map = {}
        if isinstance(pw_map, dict):
            legacy_pw = str(pw_map.get(safe_ident) or "").strip()
        cand_pw = legacy_pw or secrets.token_hex(20)
        now = now_iso()
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO platform_config (key, value, updated_by, updated_at)"
                    " VALUES (:k, :v, 'system', :at)"
                    " ON CONFLICT (key) DO NOTHING"
                ),
                {"k": pw_key, "v": cand_pw, "at": now},
            )
            row = conn.execute(
                text("SELECT value FROM platform_config WHERE key = :k"),
                {"k": pw_key},
            ).first()
            app_pw = str((row.value if row else "") or cand_pw).strip()

    escaped_pw = app_pw.replace("'", "''")
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        role_exists = conn.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :r"),
            {"r": role_name},
        ).scalar()
        if not role_exists:
            conn.execute(text(f"CREATE ROLE {role_name} WITH LOGIN PASSWORD '{escaped_pw}' NOSUPERUSER NOCREATEDB NOCREATEROLE"))
        else:
            conn.execute(text(f"ALTER ROLE {role_name} WITH LOGIN PASSWORD '{escaped_pw}'"))
        db_exists = conn.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :d"),
            {"d": db_name},
        ).scalar()
        if not db_exists:
            conn.execute(text(f"GRANT {role_name} TO CURRENT_USER"))
            conn.execute(text(f"CREATE DATABASE {db_name} OWNER {role_name} ENCODING 'UTF8'"))

    url_obj = engine.url
    host = url_obj.host or "platform-db"
    port = url_obj.port or 5432
    quoted_pw = urllib.parse.quote(app_pw, safe="")
    return f"postgresql+psycopg2://{role_name}:{quoted_pw}@{host}:{port}/{db_name}"


def split_tgz_frontend_and_service(data: bytes, pkg: str, dsh: dict) -> tuple[bytes, bytes | None, dict]:
    """校验整个 .tgz 归档安全性，若包含 package/service/ 目录则自动剥离出纯净前端插件包与独立后端构建包。"""
    fe_files: list[tuple[str, bytes, int]] = []
    be_files: list[tuple[str, bytes, int]] = []
    total_bytes = 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        for m in tf.getmembers():
            raw_name = m.name.replace("\\", "/")
            if "\x00" in raw_name or raw_name.startswith("/"):
                raise ValueError(f"能力包存在非法绝对路径或特殊字符: {m.name}")
            norm = raw_name.lstrip("./")
            parts = norm.split("/")
            if ".." in parts or (parts and ":" in parts[0]):
                raise ValueError(f"能力包存在非法越界路径: {m.name}")
            if m.issym() or m.islnk() or m.isdev() or m.isfifo():
                raise ValueError(f"能力包存在非法符号链接或特殊设备文件: {m.name}")
            if not m.isfile():
                continue
            if m.size > _TGZ_SINGLE_FILE_MAX:
                raise ValueError(f"能力包单文件体积超出 20MB 限制: {m.name}")
            fp = tf.extractfile(m)
            content = fp.read(_TGZ_SINGLE_FILE_MAX + 1) if fp is not None else b""
            if len(content) > _TGZ_SINGLE_FILE_MAX:
                raise ValueError(f"能力包单文件解压体积超出 20MB 限制: {m.name}")
            total_bytes += len(content)
            if total_bytes > _TGZ_UNCOMPRESSED_MAX:
                raise ValueError("能力包解压后总大小超出 80MB 安全上限")
            if norm.startswith("package/service/"):
                rel = norm[len("package/service/") :].strip("/")
                if not rel:
                    raise ValueError(f"一体包 service 目录存在非法路径: {m.name}")
                be_files.append((rel, content, m.mode or 0o644))
            elif norm.startswith("package/"):
                fe_files.append((norm, content, m.mode or 0o644))

    if not be_files:
        return data, None, {}

    raw_be_cfg = dsh.get("backend") if isinstance(dsh.get("backend"), dict) else {}
    default_svc = pkg.split("/")[-1].removeprefix("dsh-web-").removeprefix("mcp-")
    default_svc = re.sub(r"[^a-z0-9-]+", "-", default_svc.lower()).strip("-")[:28]
    svc_name = str(raw_be_cfg.get("serviceName") or raw_be_cfg.get("name") or default_svc).strip().lower()
    if not _MANAGED_SVC_RE.match(svc_name) or svc_name in _RESERVED_MANAGED_SVCS:
        raise ValueError(f"非法或受保护的后端服务标识: {svc_name}")
    try:
        port = int(raw_be_cfg.get("port") or 8000)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"非法的后端服务端口: {raw_be_cfg.get('port')}") from exc
    if not (1 <= port <= 65535):
        raise ValueError("后端服务端口须在 1~65535 之间")
    healthz = str(raw_be_cfg.get("healthz") or "/healthz").strip()
    if not healthz.startswith("/"):
        healthz = "/" + healthz

    return _pack_deterministic_tgz(fe_files), _pack_deterministic_tgz(be_files), {
        "service_name": svc_name,
        "port": port,
        "healthz": healthz,
    }


_VERDACCIO_TOKEN_CACHE: dict[tuple[str, str, str], str] = {}


def _httpx_put_compat(url: str, *, json_body: dict, headers: dict[str, str] | None = None, timeout: float = 30):
    if headers:
        try:
            return httpx.put(url, json=json_body, headers=headers, timeout=timeout)
        except TypeError:
            return httpx.put(url, json=json_body, timeout=timeout)
    return httpx.put(url, json=json_body, timeout=timeout)


def _httpx_request_compat(method: str, url: str, *, headers: dict[str, str] | None = None, json_body: dict | None = None, timeout: float = 30):
    kw: dict = {"timeout": timeout}
    if headers:
        kw["headers"] = headers
    if json_body is not None:
        kw["json"] = json_body
    try:
        return httpx.request(method, url, **kw)
    except TypeError:
        kw.pop("headers", None)
        return httpx.request(method, url, **kw)


def verdaccio_auth_headers(registry_url: str, *, force_refresh: bool = False) -> dict[str, str]:
    """获取或刷新受控账号 market-bot 的 Verdaccio 6 Bearer/Basic 鉴权请求头。

    Verdaccio 6 在 max_users: 1 + publish/unpublish: market-bot 模式下：
    - 首次调用 PUT /-/user/org.couchdb.user:market-bot 创建唯一受控发布用户并返回 201 {"token": "..."}；
    - 老账号已存在时，同名同口令调用 PUT /-/user/org.couchdb.user:market-bot 直接验证口令并返回 201 {"token": "..."}；
    - 兼容严格 CouchDB 返回 409 的场景（回退 POST /_session 或 Basic 凭据）。
    """
    reg = registry_url.rstrip("/")
    bot_user = (os.environ.get("MARKET_BOT_USER") or "market-bot").strip() or "market-bot"
    bot_pw = (os.environ.get("MARKET_BOT_PASSWORD") or "").strip()
    if not bot_pw:
        raise RuntimeError("未配置 MARKET_BOT_PASSWORD 环境变量，拒绝向制品源执行发布或删除操作")
    cache_key = (reg, bot_user, bot_pw)
    if force_refresh:
        _VERDACCIO_TOKEN_CACHE.pop(cache_key, None)
    elif cache_key in _VERDACCIO_TOKEN_CACHE:
        return {"Authorization": _VERDACCIO_TOKEN_CACHE[cache_key]}

    basic_val = "Basic " + base64.b64encode(f"{bot_user}:{bot_pw}".encode("utf-8")).decode("ascii")
    login_payload = {"name": bot_user, "password": bot_pw, "type": "user"}
    try:
        r = _httpx_put_compat(
            f"{reg}/-/user/org.couchdb.user:{urllib.parse.quote(bot_user, safe='')}",
            json_body=login_payload,
            timeout=10,
        )
        if r.status_code in (200, 201):
            data = r.json() if hasattr(r, "json") else {}
            tok = str((data or {}).get("token") or "").strip()
            if tok:
                auth_val = f"Bearer {tok}"
                _VERDACCIO_TOKEN_CACHE[cache_key] = auth_val
                return {"Authorization": auth_val}
            return {"Authorization": basic_val}
        if r.status_code == 409:
            # Verdaccio 6 中老用户已存在时 PUT /-/user/org.couchdb.user:<name> 返回 409，
            # 携带 Basic 凭据调用 /-rev/undefined 即返回 201 {"token": "..."} 完成二次登录
            try:
                rr = _httpx_put_compat(
                    f"{reg}/-/user/org.couchdb.user:{urllib.parse.quote(bot_user, safe='')}/-rev/undefined",
                    json_body=login_payload,
                    headers={"Authorization": basic_val},
                    timeout=10,
                )
                if rr.status_code in (200, 201):
                    rdata = rr.json() if hasattr(rr, "json") else {}
                    rtok = str((rdata or {}).get("token") or "").strip()
                    if rtok:
                        auth_val = f"Bearer {rtok}"
                        _VERDACCIO_TOKEN_CACHE[cache_key] = auth_val
                        return {"Authorization": auth_val}
            except Exception:
                pass
            try:
                sr = httpx.post(
                    f"{reg}/_session",
                    json={"name": bot_user, "password": bot_pw},
                    timeout=8,
                )
                if sr.status_code in (200, 201):
                    sdata = sr.json() if hasattr(sr, "json") else {}
                    stok = str((sdata or {}).get("token") or "").strip()
                    if stok:
                        auth_val = f"Bearer {stok}"
                        _VERDACCIO_TOKEN_CACHE[cache_key] = auth_val
                        return {"Authorization": auth_val}
            except Exception:
                pass
            _VERDACCIO_TOKEN_CACHE[cache_key] = basic_val
            return {"Authorization": basic_val}
    except Exception as exc:
        logger.warning("获取 Verdaccio 认证令牌失败，回退 Basic Auth: %s", exc)
    return {"Authorization": basic_val}


def publish_tgz_to_registry(data: bytes, manifest: dict, registry_url: str) -> tuple[bool, str]:
    """将 .tgz 推送至 Verdaccio（自动携带 market-bot 鉴权令牌），完整支持首个版本发布与多版本平滑升级。"""
    pkg = manifest["name"]
    version = manifest["version"]
    reg = registry_url.rstrip("/")
    quoted = urllib.parse.quote(pkg, safe="@/")
    base = quoted.rsplit("/", 1)[-1]

    manifest = dict(manifest)
    manifest["_id"] = f"{pkg}@{version}"
    manifest["dist"] = {
        "tarball": f"{reg}/{quoted}/-/{base}-{version}.tgz",
        "integrity": "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode(),
        "shasum": hashlib.sha1(data).hexdigest(),
    }
    attachment = {
        f"{base}-{version}.tgz": {
            "content_type": "application/octet-stream",
            "data": base64.b64encode(data).decode(),
            "length": len(data),
        }
    }
    payload = {
        "_id": pkg,
        "name": pkg,
        "description": manifest.get("description", ""),
        "dist-tags": {"latest": version},
        "versions": {version: manifest},
        "_attachments": attachment,
    }
    auth_hdrs = verdaccio_auth_headers(reg)
    try:
        put = _httpx_put_compat(f"{reg}/{quoted}", json_body=payload, headers=auth_hdrs, timeout=30)
        if put.status_code in (401, 403):
            auth_hdrs = verdaccio_auth_headers(reg, force_refresh=True)
            put = _httpx_put_compat(f"{reg}/{quoted}", json_body=payload, headers=auth_hdrs, timeout=30)
    except httpx.HTTPError as exc:
        return False, f"制品源连接失败: {exc}"

    if put.status_code == 409:
        try:
            doc_resp = httpx.get(f"{reg}/{quoted}", timeout=10)
        except httpx.HTTPError as exc:
            return False, f"读取已存在制品元数据失败: {exc}"
        if doc_resp.status_code != 200:
            return False, f"conflict, doc unreadable ({doc_resp.status_code})"
        doc_json = doc_resp.json()
        existing_versions = doc_json.get("versions") or {}
        if version in existing_versions:
            existing_v = existing_versions.get(version) or {}
            same = (existing_v.get("dist") or {}).get("integrity") == manifest["dist"]["integrity"]
            if not same:
                return (
                    False,
                    f"{pkg}@{version} 已在源上且内容不同：同版本不可覆盖，请升级版本号后重传",
                )
            return True, "idempotent"
        merged_payload = {
            "_id": pkg,
            "_rev": doc_json.get("_rev"),
            "name": pkg,
            "description": manifest.get("description") or doc_json.get("description", ""),
            "dist-tags": {**(doc_json.get("dist-tags") or {}), "latest": version},
            "versions": {**existing_versions, version: manifest},
            "_attachments": attachment,
        }
        try:
            put = _httpx_put_compat(f"{reg}/{quoted}", json_body=merged_payload, headers=auth_hdrs, timeout=30)
            if put.status_code in (401, 403):
                auth_hdrs = verdaccio_auth_headers(reg, force_refresh=True)
                put = _httpx_put_compat(f"{reg}/{quoted}", json_body=merged_payload, headers=auth_hdrs, timeout=30)
        except httpx.HTTPError as exc:
            return False, f"制品源升级写入失败: {exc}"

    if put.status_code not in (200, 201):
        return False, f"registry {put.status_code}: {put.text[:160]}"
    invalidate_verdaccio_cache(pkg)
    return True, "published"


def unpublish_from_registry(pkg_name: str, registry_url: str, *, version: str = "") -> tuple[bool, int, str]:
    """从 Verdaccio 移除整个包或指定版本（自动携带 market-bot 鉴权头）。"""
    reg = registry_url.rstrip("/")
    quoted_slash = urllib.parse.quote(pkg_name, safe="@/")
    quoted_encoded = urllib.parse.quote(pkg_name, safe="@")
    doc_resp = None
    used_quoted = quoted_slash
    for cand in (quoted_encoded, quoted_slash):
        try:
            r = httpx.get(f"{reg}/{cand}", timeout=10)
        except httpx.HTTPError as exc:
            return False, 502, f"连接前端制品源失败: {exc}"
        if r.status_code == 200:
            doc_resp = r
            used_quoted = cand
            break
    if doc_resp is None:
        return False, 404, f"未在 npm 源中找到包: {pkg_name}"

    doc = doc_resp.json() if hasattr(doc_resp, "json") else {}
    rev = str(doc.get("_rev") or "1-0")
    versions = dict(doc.get("versions") or {})
    auth_hdrs = verdaccio_auth_headers(reg)

    if version:
        if version not in versions:
            return False, 404, f"包 {pkg_name} 不存在版本 {version}"
        if len(versions) > 1:
            ver_meta = versions.pop(version, {}) or {}
            dist_tags = dict(doc.get("dist-tags") or {})
            remaining_vers = list(versions.keys())
            for tk, tv in list(dist_tags.items()):
                if tv == version:
                    dist_tags[tk] = remaining_vers[-1]
            dist_tags.setdefault("latest", remaining_vers[-1])
            updated_doc = {**doc, "versions": versions, "dist-tags": dist_tags}
            try:
                ur = _httpx_put_compat(
                    f"{reg}/{used_quoted}/-rev/{urllib.parse.quote(rev, safe='')}",
                    json_body=updated_doc,
                    headers=auth_hdrs,
                    timeout=20,
                )
                if ur.status_code in (401, 403):
                    auth_hdrs = verdaccio_auth_headers(reg, force_refresh=True)
                    ur = _httpx_put_compat(
                        f"{reg}/{used_quoted}/-rev/{urllib.parse.quote(rev, safe='')}",
                        json_body=updated_doc,
                        headers=auth_hdrs,
                        timeout=20,
                    )
                if ur.status_code not in (200, 201):
                    return False, 502, f"更新包版本元数据失败（HTTP {ur.status_code}）"
                tar_url = str((ver_meta.get("dist") or {}).get("tarball") or "")
                tar_fn = tar_url.rsplit("/", 1)[-1] if tar_url else f"{pkg_name.rsplit('/', 1)[-1]}-{version}.tgz"
                new_rev = rev
                try:
                    refreshed = httpx.get(f"{reg}/{used_quoted}", timeout=10)
                    if refreshed.status_code == 200:
                        new_rev = str(refreshed.json().get("_rev") or rev)
                except Exception:
                    pass
                _httpx_request_compat(
                    "DELETE",
                    f"{reg}/{quoted_slash}/-/{urllib.parse.quote(tar_fn, safe='')}/-rev/{urllib.parse.quote(new_rev, safe='')}",
                    headers=auth_hdrs,
                    timeout=20,
                )
                return True, 200, "version_removed"
            except httpx.HTTPError as exc:
                return False, 502, f"移除指定版本失败: {exc}"

    try:
        dr = _httpx_request_compat(
            "DELETE",
            f"{reg}/{used_quoted}/-rev/{urllib.parse.quote(rev, safe='')}",
            headers=auth_hdrs,
            timeout=30,
        )
        if dr.status_code in (401, 403):
            auth_hdrs = verdaccio_auth_headers(reg, force_refresh=True)
            dr = _httpx_request_compat(
                "DELETE",
                f"{reg}/{used_quoted}/-rev/{urllib.parse.quote(rev, safe='')}",
                headers=auth_hdrs,
                timeout=30,
            )
        if dr.status_code not in (200, 201, 204, 404):
            return False, 502, f"从制品源删除包失败（HTTP {dr.status_code}）"
    except httpx.HTTPError as exc:
        return False, 502, f"从制品源删除包失败: {exc}"
    return True, 200, "package_removed"


def _normalize_inline_skill_files(raw_files) -> list[dict]:
    if not isinstance(raw_files, list):
        return []
    if len(raw_files) > _SKILL_MAX_FILES:
        raise ValueError(f"技能附属文件数量超过上限（最多 {_SKILL_MAX_FILES} 个，当前 {len(raw_files)} 个）")
    cleaned: list[dict] = []
    seen_paths: set[str] = set()
    total_bytes = 0
    for item in raw_files:
        if not isinstance(item, dict):
            continue
        rel = str(item.get("path") or "").strip().replace("\\", "/").lstrip("/")
        segs = rel.split("/") if rel else []
        if (
            not rel
            or rel.endswith("/")
            or "\x00" in rel
            or ":" in segs[0]
            or any(s in ("", ".", "..") for s in segs)
            or rel.lower() in ("skill.md", "package.json")
        ):
            raise ValueError(f"脚本或资源文件路径非法: {item.get('path')}")
        if rel in seen_paths:
            raise ValueError(f"技能附属文件路径重复: {rel}")
        seen_paths.add(rel)
        if "content_b64" in item and item.get("content_b64") is not None:
            b64 = str(item.get("content_b64") or "").strip()
            try:
                raw = base64.b64decode(b64) if b64 else b""
            except Exception as exc:
                raise ValueError(f"脚本或资源文件编码非法: {rel}") from exc
        elif "content" in item and item.get("content") is not None:
            raw = str(item.get("content") or "").encode("utf-8")
        else:
            raw = b""
        if len(raw) > _ZIP_SINGLE_FILE_MAX:
            raise ValueError(f"单文件体积超限（最大 2MB）: {rel}")
        total_bytes += len(raw)
        if total_bytes > _ZIP_UNCOMPRESSED_MAX:
            raise ValueError("技能附属文件总大小不能超过 12MB")
        cleaned.append({"path": rel, "content_b64": base64.b64encode(raw).decode("ascii")})
    return cleaned


def _decode_zip_entry_name(info: zipfile.ZipInfo) -> str:
    """解码 ZIP 条目文件名：自动兼容 UTF-8（flag_bits & 0x800）与 Windows 中文压缩包 GB18030/CP936，并拦截预损坏 U+FFFD 乱码名。"""
    raw_name = info.filename
    if not (info.flag_bits & 0x800):
        try:
            raw_bytes = raw_name.encode("cp437")
        except UnicodeEncodeError:
            decoded = raw_name
        else:
            decoded = None
            for enc in ("utf-8", "gb18030", "cp936"):
                try:
                    decoded = raw_bytes.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            if decoded is None:
                decoded = raw_name
    else:
        decoded = raw_name
    if "\ufffd" in decoded:
        raise ValueError(
            f"压缩包内存在文件名已损坏（包含乱码替换字符 U+FFFD）的条目：{decoded}。"
            "该压缩包在打包前中文文件名即已损坏，请在本地修复为正常 UTF-8 文件名后重新压缩上传。"
        )
    return decoded.replace("\\", "/")


def parse_uploaded_skill_archive(raw_bytes: bytes, filename: str = "") -> tuple[str, list[dict]]:
    """解析严格符合 agentskills.io 标准的技能文件（仅接受单文件 .md 或含 SKILL.md 与 scripts/references/assets 的 .zip，拒绝 .tgz）。"""
    if not raw_bytes:
        raise ValueError("技能文件内容为空")
    if len(raw_bytes) > _WORKSHOP_ZIP_MAX:
        raise ValueError("技能包大小不能超过 8MB")

    fname = str(filename or "").lower()
    if fname.endswith((".tgz", ".tar.gz")) or raw_bytes[:2] == b"\x1f\x8b":
        raise ValueError(
            "技能仅支持 agentskills.io 标准的单文件 .md 或 .zip 压缩包；.tgz 为 DSH 业务应用/工作台插件包，请前往「业务应用」或「工作台插件」上传"
        )

    if fname.endswith(".zip") or raw_bytes[:4] == b"PK\x03\x04":
        try:
            zf = zipfile.ZipFile(io.BytesIO(raw_bytes))
        except Exception as exc:
            raise ValueError("ZIP 压缩包损坏或格式非法") from exc
        skill_md = ""
        files = []
        all_infos = zf.infolist()
        valid_entries: list[tuple[str, zipfile.ZipInfo]] = []
        for info in all_infos:
            norm_name = _decode_zip_entry_name(info)
            if "\x00" in norm_name or norm_name.startswith("/"):
                raise ValueError(f"压缩包内存在非法绝对路径: {norm_name}")
            parts = [p for p in norm_name.split("/") if p]
            if ".." in parts or (parts and ":" in parts[0]):
                raise ValueError(f"压缩包内存在非法越界路径: {norm_name}")
            # 拦截 ZIP 内 UNIX 符号链接（S_IFLNK = 0o120000）与特殊设备文件
            unix_ftype = (info.external_attr >> 16) & 0o170000
            if unix_ftype == 0o120000 or unix_ftype in (0o020000, 0o060000, 0o010000):
                raise ValueError(f"压缩包内禁止包含符号链接或特殊设备文件: {norm_name}")
            if norm_name.endswith("/") or norm_name.startswith("__MACOSX") or "/__MACOSX/" in norm_name:
                continue
            valid_entries.append((norm_name, info))

        if len(valid_entries) > _SKILL_MAX_FILES + 1:
            raise ValueError(
                f"技能压缩包内文件数量超过上限（最多 {_SKILL_MAX_FILES} 个附属文件 + SKILL.md，当前共 {len(valid_entries)} 个文件）"
            )

        names = [n for n, _ in valid_entries]
        # 剥离可能存在的单层顶层目录
        common_prefix = ""
        top_dirs = {n.split("/", 1)[0] for n in names if "/" in n}
        if len(top_dirs) == 1 and all("/" in n for n in names):
            only = next(iter(top_dirs)) + "/"
            common_prefix = only

        total_uncompressed = 0
        seen_rel_paths: set[str] = set()
        for norm_name, info in valid_entries:
            rel = norm_name[len(common_prefix):] if common_prefix and norm_name.startswith(common_prefix) else norm_name
            rel = rel.strip().lstrip("/")
            rel_segs = rel.split("/") if rel else []
            if not rel or rel.endswith("/") or any(s in ("", ".", "..") for s in rel_segs):
                raise ValueError(f"压缩包内存在非法路径: {norm_name}")
            rel_key = rel.lower() if rel.lower() == "skill.md" else rel
            if rel_key in seen_rel_paths:
                raise ValueError(f"压缩包内存在重复文件路径: {rel}")
            seen_rel_paths.add(rel_key)
            if info.file_size > _ZIP_SINGLE_FILE_MAX:
                raise ValueError(f"单文件体积超限（最大 2MB）: {rel}")
            with zf.open(info, "r") as fp:
                data = fp.read(_ZIP_SINGLE_FILE_MAX + 1)
            if len(data) > _ZIP_SINGLE_FILE_MAX:
                raise ValueError(f"单文件解压体积超限（防压缩炸弹）: {rel}")
            total_uncompressed += len(data)
            if total_uncompressed > _ZIP_UNCOMPRESSED_MAX:
                raise ValueError("技能压缩包解压后总体积超过 12MB 安全上限")
            if rel.lower() == "skill.md":
                skill_md = data.decode("utf-8", errors="replace")
            elif rel.lower() != "package.json":
                files.append({"path": rel, "content_b64": base64.b64encode(data).decode("ascii")})
        if not skill_md.strip():
            raise ValueError("ZIP 技能包根目录必须包含 SKILL.md 说明文件")
        return skill_md, files

    try:
        text_md = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("技能文件必须是 UTF-8 编码的 .md 或标准 .zip 压缩包") from exc
    if not text_md.strip():
        raise ValueError("SKILL.md 内容不能为空")
    return text_md, []


_FORBIDDEN_MCP_INFRA_HOSTS = {
    "localhost",
    "0.0.0.0",
    "platform",
    "hub",
    "verdaccio",
    "pypi",
    "model-gateway",
    "egress-proxy",
    "mock-isc",
    "platform-db",
    "litellm-db",
}


def _merge_mcp_headers(raw_headers, prev_headers: dict | None = None) -> dict[str, str]:
    """合并远程连接器请求头：对留空或掩码占位符（******）自动继承已存密文，对新值做长度收敛。"""
    prev = prev_headers if isinstance(prev_headers, dict) else {}
    headers = raw_headers if isinstance(raw_headers, dict) else {}
    clean: dict[str, str] = {}
    for k, v in headers.items():
        ck = str(k).strip()[:80]
        if not ck or any(ch in ck for ch in ("\r", "\n", ":")):
            continue
        sv = str(v)[:400]
        if any(ch in sv for ch in ("\r", "\n")):
            continue
        if sv in ("******", "") and ck in prev:
            clean[ck] = str(prev[ck])[:400]
        elif sv and sv != "******":
            clean[ck] = sv
    return clean


_RESERVED_SYSTEM_PLUGIN_NAMES: frozenset[str] = frozenset(
    {
        "@deepseek-ai/dsh-base",
        "@deepseek-ai/dsh-web-app",
        "dsh-web-nav",
        "dsh-web-library",
        "dsh-web-market",
        "dsh-web-browser-sidebar",
        "dsh-web-entry-menu",
        "dsh-web-default-model",
    }
)


def _strip_internal_identity_headers(headers: dict | None) -> dict[str, str]:
    """剥离所有内部身份透传头（X-DSH-*），防止经由用户自定义连接器伪造身份。"""
    if not isinstance(headers, dict):
        return {}
    out: dict[str, str] = {}
    for k, v in headers.items():
        sk = str(k or "").strip()
        if not sk or sk.lower().startswith("x-dsh-"):
            continue
        if v is None or str(v) == "":
            continue
        out[sk] = str(v)
    return out


def _validate_mcp_connector_url(url: str, egress, service_hosts: set[str] | None = None) -> tuple[bool, int, str]:
    """统一校验远程连接器 URL：拦截核心基础设施/托管应用容器反控、IPv4 映射回环与 SSRF，并复核平台联网出站白名单策略。"""
    clean_url = str(url or "").strip()
    parsed = urllib.parse.urlparse(clean_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False, 400, "请填写合法的 http:// 或 https:// 远程连接地址"
    host = parsed.hostname.strip().lower().rstrip(".")
    if (
        not host
        or host in _FORBIDDEN_MCP_INFRA_HOSTS
        or host == "localhost"
        or host.endswith(".localhost")
        or re.match(r"^dsh-(?:web|app)-", host)
    ):
        return False, 403, f"安全策略禁止将平台内部核心组件或托管应用容器（{host}）登记为连接器目标"
    try:
        ip_obj = ipaddress.ip_address(host)
        if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
            ip_obj = ip_obj.ipv4_mapped
        if ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_unspecified:
            return False, 403, f"安全策略禁止指向本地回环、未指定或元数据地址（{host}）"
    except ValueError:
        pass
    allowed, reason = egress.is_url_allowed(clean_url, set())
    if not allowed:
        msg = str(reason or "")
        return False, 403, msg if "白名单" in msg else f"未列入出站允许白名单：{msg}"
    return True, 200, "ok"


def register_catalog_routes(
    app,
    prefix: str,
    *,
    catalog: CatalogStore,
    egress,
    services,
    audit,
    identify,
    roles_of,
    service_token: str = "",
    gateway_url_fn=None,
    master_key: str = "",
    default_model_fn=None,
    exact_llm_dispatch_fn=None,
):
    def _err(status: int, msg: str):
        return JSONResponse({"error": msg}, status_code=status)

    def _is_service_token(request: Request) -> bool:
        auth = str(request.headers.get("authorization") or "").strip()
        low = auth.lower()
        if not (low.startswith("token ") or low.startswith("bearer ")):
            return False
        tok = auth.split(None, 1)[1].strip()
        if not tok:
            return False
        pf_tok = service_token or os.environ.get("DSH_PLATFORM_API_TOKEN", "")
        if pf_tok and secrets.compare_digest(tok, pf_tok):
            return True
        return bool(services.verify_token(tok))

    def _admin(request: Request):
        name, source = identify(request)
        if not name:
            return None, _err(401, "login required")
        if source != "browser" or "platform-admin" not in roles_of(name):
            return None, _err(403, "forbidden")
        return name, None

    def _registry() -> str:
        return os.environ.get("DSH_NPM_REGISTRY", "http://verdaccio:4873").rstrip("/")

    # ---- 实例启动履约入口 ----
    def instance_market(request: Request):
        name, source = identify(request)
        if not name or source != "instance":
            return _err(403, "instance token required")
        return catalog.list_instance_fulfillment(name)

    # ---- 员工端：能力目录（业务应用 / 数字员工 / 技能 / MCP 连接器 / 工作台插件） ----
    def user_catalog(request: Request):
        name, source = identify(request)
        if not name or source not in ("browser", "instance"):
            return _err(401, "login required")
        items = catalog.list_authorized_for_user(name, include_apps=True)
        try:
            en_counts = catalog.enabled_user_counts()
        except Exception:
            en_counts = {}
        if en_counts:
            items = [{**x, "enabled_count": int(en_counts.get(x["item"], 0))} for x in items]
        if source == "browser":
            items = [_mask_catalog_item_for_browser(x) for x in items]
        return {"items": items}

    async def toggle_catalog_item(request: Request, forced_enable: bool | None = None):
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser":
            return _err(403, "browser session required")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")
        item_name = str(body.get("item") or body.get("name") or "").strip()
        row = catalog.get_item(item_name)
        if not row:
            return _err(404, "not in catalog")
        if not catalog.is_user_effectively_authorized(row, name):
            return _err(403, "当前账号无权启用该能力，请联系管理员授权")
        enable_val = bool(body.get("enabled", True)) if forced_enable is None else forced_enable
        if not enable_val and (
            item_name in CORE_FOUNDATION_CATALOG_IDS
            or bool((row.get("spec") or {}).get("systemAgent"))
        ):
            return _err(400, "系统核心底座能力常驻开启，不可关闭")
        catalog.set_user_enable(name, item_name, enable_val)
        audit.record(
            name,
            "toolbox_install" if enable_val else "toolbox_uninstall",
            item_name,
            {"kind": row["kind"], "category": row["category"]},
        )
        return {"ok": True, "kind": row["kind"], "category": row["category"], "name": item_name, "enabled": enable_val}

    # ---- 员工端：我的工坊（传 Skill / 接白名单远程 MCP / 0秒数字员工 / 申请上架） ----
    def get_my_workshop(request: Request):
        name, source = identify(request)
        if not name or source not in ("browser", "instance"):
            return _err(401, "login required")
        items = catalog.list_workshop_items(username=name)
        reqs = catalog.list_publish_requests(username=name)
        if source == "browser":
            items = [_mask_workshop_item_for_browser(x) for x in items]
            reqs = [_mask_pub_req_for_browser(r) for r in reqs]
        snap = directory_snapshot(catalog.engine)
        u_info = next((u for u in (snap.get("users") or []) if u["username"] == name), None) or {}
        orgs_by_id = {o["bizorg_id"]: o for o in (snap.get("orgs") or [])}
        dept_id = u_info.get("bizorg_id") or ""
        comp_id = u_info.get("company_id") or ""
        return {
            "items": items,
            "publish_requests": reqs,
            "my_org": {
                "dept_id": dept_id,
                "dept_name": (orgs_by_id.get(dept_id) or {}).get("bizorg_name") or u_info.get("dept_path") or "",
                "company_id": comp_id,
                "company_name": (orgs_by_id.get(comp_id) or {}).get("bizorg_name") or u_info.get("company_name") or "",
            },
        }

    async def post_workshop_skill(request: Request):
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser":
            return _err(403, "写操作仅允许浏览器登录会话发起")
        ctype = (request.headers.get("content-type") or "").lower()
        item_id = None
        if "application/json" in ctype:
            try:
                body = await request.json()
            except Exception:
                return _err(400, "bad json")
            slug = str((body or {}).get("slug") or "").strip()
            title = str((body or {}).get("title") or slug).strip()
            desc = str((body or {}).get("description") or "").strip()
            raw_id = (body or {}).get("id") or (body or {}).get("workshop_item_id")
            item_id = int(raw_id) if str(raw_id or "").isdigit() else None
            if body.get("archive_b64"):
                try:
                    raw = base64.b64decode(body["archive_b64"])
                    up_fname = str(body.get("filename") or "")
                    parsed_md, files = parse_uploaded_skill_archive(raw, up_fname)
                    is_zip_arc = up_fname.lower().endswith(".zip") or raw[:4] == b"PK\x03\x04"
                    override_md = str((body or {}).get("skill_md") or "").strip()
                    skill_md = parsed_md if is_zip_arc else (override_md or parsed_md)
                except ValueError as exc:
                    return _err(400, str(exc))
            else:
                skill_md = str((body or {}).get("skill_md") or "").strip()
                existing_sk = (
                    catalog.get_workshop_by_slug(name, "skill", slug.lower())
                    if slug
                    else (catalog.get_workshop_item(item_id) if item_id else None)
                )
                if existing_sk and (
                    existing_sk.get("username") != name or existing_sk.get("category") != "skill"
                ):
                    existing_sk = None
                if "files" in (body or {}):
                    try:
                        files = _normalize_inline_skill_files((body or {}).get("files"))
                    except ValueError as exc:
                        return _err(400, str(exc))
                else:
                    files = list(((existing_sk or {}).get("spec") or {}).get("files") or [])
                if not skill_md:
                    return _err(400, "请填写或上传技能说明文档内容")
        else:
            slug = (request.query_params.get("slug") or "").strip()
            title = (request.query_params.get("title") or slug).strip()
            desc = (request.query_params.get("description") or "").strip()
            raw_id = request.query_params.get("id")
            item_id = int(raw_id) if str(raw_id or "").isdigit() else None
            fname = request.query_params.get("filename") or ""
            raw = await request.body()
            try:
                skill_md, files = parse_uploaded_skill_archive(raw, fname)
            except ValueError as exc:
                return _err(400, str(exc))
        frontmatter_meta = body.get("frontmatter_meta") if ("application/json" in ctype and isinstance(body, dict) and isinstance(body.get("frontmatter_meta"), dict)) else None
        fm_parsed, _ = parse_skill_frontmatter(skill_md)
        if not title:
            title = extract_skill_name(skill_md, slug or "自定义技能")
        if not desc:
            desc = extract_skill_summary(skill_md, title)
        slug_candidate = slug
        if not slug_candidate and not item_id:
            fm_name = str(fm_parsed.get("name") or "").strip().lower()
            if _SKILL_NAME_RE.match(fm_name) and len(fm_name) <= 64 and not catalog.get_workshop_by_slug(name, "skill", fm_name):
                slug_candidate = fm_name
        elif slug_candidate:
            slug_candidate = sanitize_skill_name(slug_candidate)
        try:
            resolved_slug = catalog.resolve_or_generate_slug(
                name,
                "skill",
                slug=slug_candidate,
                title=title,
                item_id=item_id,
            )
            resolved_slug = sanitize_skill_name(resolved_slug)
            skill_md = sanitize_skill_frontmatter(
                skill_md,
                resolved_slug,
                desc or title,
                extra_meta=frontmatter_meta,
            )
            saved = catalog.save_workshop_item(
                name,
                category="skill",
                slug=resolved_slug,
                title=title,
                description=desc,
                spec={"skill_md": skill_md, "files": files},
                item_id=item_id,
            )
        except PermissionError as exc:
            return _err(403, str(exc))
        except ValueError as exc:
            return _err(400, str(exc))
        audit.record(name, "workshop_save", f"skill:{saved['slug']}", {"title": saved["title"]})
        return {"ok": True, "item": saved}

    async def post_workshop_mcp(request: Request):
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser":
            return _err(403, "写操作仅允许浏览器登录会话发起")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")
        raw_transport = str(body.get("transport") or "streamable-http").strip().lower()
        if raw_transport in ("http", "streamable_http", "streamable-http"):
            transport = "streamable-http"
        elif raw_transport == "sse":
            transport = "sse"
        elif raw_transport == "stdio":
            transport = "stdio"
        else:
            return _err(400, f"不支持的 MCP 传输协议: {raw_transport}（仅支持 streamable-http / sse / stdio）")
        mode = str(body.get("mode") or "remote_mcp").strip().lower()
        raw_id = body.get("id") or body.get("workshop_item_id")
        item_id = int(raw_id) if str(raw_id or "").isdigit() else None
        slug_raw = str(body.get("slug") or "")
        existing = (
            catalog.get_workshop_by_slug(name, "mcp", slug_raw.strip().lower())
            if slug_raw.strip()
            else (catalog.get_workshop_item(item_id) if item_id else None)
        )
        if existing and (existing.get("username") != name or existing.get("category") != "mcp"):
            existing = None

        if mode == "http_compile":
            from app.open_api_bridge import normalize_service_endpoints

            base_url = str(body.get("base_url") or body.get("url") or "").strip().rstrip("/")
            ok_url, err_code, url_reason = _validate_mcp_connector_url(base_url, egress)
            if not ok_url:
                return _err(err_code, url_reason)
            norm_eps = normalize_service_endpoints(body.get("endpoints") or [])
            if not norm_eps:
                return _err(400, "HTTP 接口转 MCP 模式至少需要包含 1 个有效接口端点（可通过粘贴 cURL 或 OpenAPI 自动解析）")
            prev_up_hdrs = (
                ((existing or {}).get("spec") or {}).get("upstream_headers")
                or ((existing or {}).get("spec") or {}).get("headers")
                or {}
            )
            clean_up_hdrs = _merge_mcp_headers(body.get("upstream_headers") if "upstream_headers" in body else body.get("headers"), prev_up_hdrs)
            spec_to_save: dict = {
                "transport": "streamable-http",
                "mode": "http_compile",
                "base_url": base_url,
                "endpoints": norm_eps,
                "upstream_headers": clean_up_hdrs,
                "url": f"${{DSH_PLATFORM_URL}}/api/workshop/mcp-bridge/{item_id or 0}/mcp",
                "headers": {"Authorization": "token ${JUPYTERHUB_API_TOKEN}"},
            }
            audit_target_url = base_url
        elif transport == "stdio":
            prev_spec = (existing or {}).get("spec") if isinstance((existing or {}).get("spec"), dict) else {}
            try:
                stdio_cfg = _normalize_stdio_mcp(body, prev_mcp=prev_spec)
            except ValueError as exc:
                return _err(400, str(exc))
            spec_to_save = {
                **stdio_cfg,
                "mode": "remote_mcp",
            }
            audit_target_url = f"stdio://{stdio_cfg['command']}"
        else:
            url = str(body.get("url") or "").strip()
            ok_url, err_code, url_reason = _validate_mcp_connector_url(url, egress)
            if not ok_url:
                return _err(err_code, url_reason)
            prev_headers = ((existing or {}).get("spec") or {}).get("headers") or {}
            clean_headers = _merge_mcp_headers(body.get("headers"), prev_headers)
            spec_to_save = {
                "transport": transport,
                "mode": "remote_mcp",
                "url": url,
                "headers": clean_headers,
            }
            audit_target_url = url

        try:
            saved = catalog.save_workshop_item(
                name,
                category="mcp",
                slug=slug_raw,
                title=str(body.get("title") or ""),
                description=str(body.get("description") or ""),
                spec=spec_to_save,
                item_id=item_id,
            )
            if mode == "http_compile":
                bridge_url = f"${{DSH_PLATFORM_URL}}/api/workshop/mcp-bridge/{saved['id']}/mcp"
                if saved["spec"].get("url") != bridge_url:
                    spec_to_save = {**spec_to_save, "url": bridge_url}
                    saved = catalog.save_workshop_item(
                        name,
                        category="mcp",
                        slug=saved["slug"],
                        title=saved["title"],
                        description=saved["description"],
                        spec=spec_to_save,
                        item_id=saved["id"],
                    )
        except PermissionError as exc:
            return _err(403, str(exc))
        except ValueError as exc:
            return _err(400, str(exc))
        audit.record(name, "mcp_add", audit_target_url, {"slug": saved["slug"], "title": saved["title"], "mode": mode, "transport": spec_to_save.get("transport")})
        out_item = _mask_workshop_item_for_browser(saved) if source == "browser" else saved
        return {"ok": True, "item": out_item}

    async def post_workshop_mcp_import_spec(request: Request):
        """一键将 cURL 命令、OpenAPI 3.x / Swagger 2.0、Postman Collection 或多服务 mcpServers JSON 解析为工坊连接器草稿。"""
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser":
            return _err(403, "forbidden")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        raw_text = str((body or {}).get("raw_text") or "").strip()
        if not raw_text:
            return _err(400, "请粘贴 mcpServers JSON、cURL 命令、OpenAPI 或 Postman 文档")

        # 1. 优先识别标准 {"mcpServers": {...}} JSON（支持多服务列表与 streamable-http / sse / stdio）
        try:
            maybe_json = json.loads(raw_text)
        except Exception:
            maybe_json = None
        if isinstance(maybe_json, dict) and (
            isinstance(maybe_json.get("mcpServers"), dict)
            or (
                any(k in maybe_json for k in ("url", "serverUrl", "command"))
                and not maybe_json.get("openapi")
                and not maybe_json.get("paths")
                and not maybe_json.get("info")
            )
        ):
            parsed_servers = parse_mcp_servers_json(maybe_json)
            if not parsed_servers:
                return _err(400, "mcpServers JSON 中未解析到有效的 MCP 服务配置")
            validated_servers: list[dict] = []
            for srv in parsed_servers:
                if srv["transport"] == "stdio":
                    try:
                        norm_stdio = _normalize_stdio_mcp(srv)
                    except ValueError as exc:
                        return _err(400, f"服务 `{srv['key']}`：{exc}")
                    validated_servers.append(
                        {
                            "key": srv["key"],
                            "title": srv["title"],
                            "description": srv["description"],
                            "transport": "stdio",
                            "command": norm_stdio["command"],
                            "args": norm_stdio["args"],
                            "env": norm_stdio.get("env") or {},
                            "cwd": norm_stdio.get("cwd") or "",
                        }
                    )
                else:
                    ok_u, err_c, reason_u = _validate_mcp_connector_url(srv["url"], egress)
                    if not ok_u:
                        return _err(err_c, f"服务 `{srv['key']}`：{reason_u}")
                    validated_servers.append(srv)
            first = validated_servers[0]
            return {
                "ok": True,
                "mode": "remote_mcp",
                "detected_format": "mcpServers",
                "servers": validated_servers,
                "title": first["title"],
                "description": first["description"],
                "transport": first["transport"],
                "url": first.get("url") or "",
                "headers": first.get("headers") or {},
                "command": first.get("command") or "",
                "args": first.get("args") or [],
                "env": first.get("env") or {},
                "cwd": first.get("cwd") or "",
                "endpoints": [],
                "tools_preview": [],
            }

        # 2. 复用 open_api_bridge.parse_api_import_spec 解析 cURL / OpenAPI / Postman
        from app.open_api_bridge import (
            compile_endpoints_to_mcp_tools,
            parse_api_import_spec,
            strip_internal_mcp_tool_fields,
        )

        try:
            parsed = parse_api_import_spec(raw_text, str((body or {}).get("format_hint") or ""))
        except ValueError as exc:
            return _err(400, str(exc))
        urls = parsed.get("urls") or []
        base_url = str(urls[0] if urls else "").strip().rstrip("/")
        if base_url:
            ok_u, err_c, reason_u = _validate_mcp_connector_url(base_url, egress)
            if not ok_u:
                return _err(err_c, reason_u)
        hdrs = dict(parsed.get("headers") or {})
        if parsed.get("auth_token") and not any(k.lower() == "authorization" for k in hdrs):
            hdrs["Authorization"] = f"Bearer {parsed['auth_token']}"
        eps = parsed.get("endpoints") or []
        tools_preview = strip_internal_mcp_tool_fields(
            compile_endpoints_to_mcp_tools(parsed.get("suggested_id") or "ws_api", parsed.get("title") or "API", eps)
        )
        return {
            "ok": True,
            "mode": "http_compile",
            "detected_format": parsed.get("detected_format") or "openapi",
            "title": parsed.get("title") or "HTTP 转换连接器",
            "description": parsed.get("description") or "",
            "base_url": base_url,
            "headers": hdrs,
            "endpoints": eps,
            "tools_preview": tools_preview,
        }

    async def post_workshop_mcp_test_compile(request: Request):
        """工坊在线调试 HTTP 接口转 MCP（支持未保存草稿直接预览工具并按需发包试跑，严格 SSRF 白名单校验）。"""
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser":
            return _err(403, "forbidden")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")
        from app.open_api_bridge import (
            build_endpoint_invocation_from_args,
            compile_endpoints_to_mcp_tools,
            normalize_service_endpoints,
            strip_internal_mcp_tool_fields,
        )
        import app.open_gateway as _open_gw

        raw_id = body.get("id") or body.get("workshop_item_id")
        existing = catalog.get_workshop_item(int(raw_id)) if str(raw_id or "").isdigit() else None
        if existing and (existing.get("username") != name or existing.get("category") != "mcp"):
            existing = None
        prev_spec = (existing or {}).get("spec") if isinstance((existing or {}).get("spec"), dict) else {}

        base_url = str(body.get("base_url") or prev_spec.get("base_url") or "").strip().rstrip("/")
        ok_u, err_c, reason_u = _validate_mcp_connector_url(base_url, egress)
        if not ok_u:
            return _err(err_c, reason_u)
        norm_eps = normalize_service_endpoints(body.get("endpoints") if "endpoints" in body else (prev_spec.get("endpoints") or []))
        if not norm_eps:
            return _err(400, "请先配置至少 1 个接口端点")
        prev_hdrs = prev_spec.get("upstream_headers") or prev_spec.get("headers") or {}
        clean_hdrs = _merge_mcp_headers(
            body.get("upstream_headers") if "upstream_headers" in body else body.get("headers"),
            prev_hdrs,
        )
        svc_slug = f"ws_{(existing or {}).get('slug') or 'draft'}"
        title = str(body.get("title") or (existing or {}).get("title") or "HTTP 转换连接器").strip()
        tools = strip_internal_mcp_tool_fields(compile_endpoints_to_mcp_tools(svc_slug, title, norm_eps))

        t0 = time.monotonic()
        raw_call_tool = body.get("call_tool") if isinstance(body.get("call_tool"), dict) else None
        call_result = None
        if raw_call_tool and str(raw_call_tool.get("name") or "").strip():
            tname = str(raw_call_tool["name"]).strip()
            targs = raw_call_tool.get("arguments") if isinstance(raw_call_tool.get("arguments"), dict) else {}
            try:
                inv_method, inv_path, inv_query, inv_hdrs, inv_json = build_endpoint_invocation_from_args(
                    svc_slug, norm_eps, tname, targs
                )
            except LookupError as exc:
                return _err(400, str(exc))
            target_full = f"{base_url}/{inv_path.lstrip('/')}"
            ok_tu, err_tu, reason_tu = _validate_mcp_connector_url(target_full, egress)
            if not ok_tu:
                return _err(err_tu, f"安全策略拦截：{reason_tu}")
            req_headers = {
                "Accept": "application/json, text/plain;q=0.9, */*;q=0.8",
                **_strip_internal_identity_headers(clean_hdrs),
                **_strip_internal_identity_headers(inv_hdrs),
            }
            client = _open_gw.get_shared_async_client()
            try:
                up_resp = await client.request(
                    inv_method,
                    target_full,
                    params=inv_query or None,
                    headers=req_headers,
                    json=inv_json if inv_json is not None else None,
                    follow_redirects=False,
                    timeout=25.0,
                )
                body_txt = up_resp.text[:32000]
                is_err = up_resp.status_code >= 400
                call_result = {
                    "isError": is_err,
                    "content": [{"type": "text", "text": f"[HTTP {up_resp.status_code}]\n{body_txt}" if is_err else body_txt}],
                }
            except httpx.HTTPError as exc:
                call_result = {"isError": True, "content": [{"type": "text", "text": f"调用目标接口失败：{exc}"}]}
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        return {
            "ok": True if call_result is None else not bool(call_result.get("isError")),
            "ms": elapsed_ms,
            "transport": "streamable-http",
            "protocol_version": MCP_PROTOCOL_VERSION,
            "server_info": {"name": f"dsh-workshop-{svc_slug}", "version": "1.0.0"},
            "tool_count": len(tools),
            "tools": tools,
            "resources": [],
            "prompts": [],
            **({"call_result": call_result} if call_result is not None else {}),
        }

    async def post_workshop_mcp_bridge(item_id: int, request: Request):
        """个人工坊 HTTP 转 MCP 托管桥接端点（Streamable-HTTP JSON-RPC 2.0）：已审批目录项只读不可变快照，未上架仅限属主草稿，严格校验 ACL 与 SSRF。"""
        caller, _source = identify(request)
        if not caller:
            return _err(401, "authentication required")

        bridge_path = f"/api/workshop/mcp-bridge/{item_id}/mcp"
        cat_key = (request.query_params.get("catalog") or "").strip()
        ws_item = catalog.get_workshop_item(item_id)
        approved_cat: dict | None = None

        def _norm_bridge_path(raw_u: str) -> str:
            cleaned = str(raw_u or "").replace("${DSH_PLATFORM_URL}", "").strip()
            p = urllib.parse.urlparse(cleaned).path
            if p.startswith("/services/platform/"):
                p = p.removeprefix("/services/platform")
            return p.rstrip("/")

        if cat_key:
            cand = catalog.get_item(cat_key)
            cand_mcp = (cand.get("spec") or {}).get("mcp") if isinstance(cand, dict) else None
            cand_path = _norm_bridge_path((cand_mcp or {}).get("url") or "")
            if (
                not cand
                or cand.get("category") != "mcp"
                or not isinstance(cand_mcp, dict)
                or cand_mcp.get("mode") != "http_compile"
                or cand_path != bridge_path
            ):
                return _err(404, "catalog mcp connector not found")
            if not catalog.is_user_effectively_authorized(cand, caller):
                return _err(403, "当前账号无权调用该 MCP 连接器")
            approved_cat = cand
        elif not (ws_item and ws_item.get("category") == "mcp" and ws_item.get("status") != "banned" and ws_item.get("username") == caller):
            auth_mcps = catalog.list_authorized_for_user(caller, include_apps=False)
            for row in auth_mcps:
                if row.get("category") != "mcp":
                    continue
                rmcp = (row.get("spec") or {}).get("mcp")
                if not isinstance(rmcp, dict) or rmcp.get("mode") != "http_compile":
                    continue
                if _norm_bridge_path(rmcp.get("url") or "") == bridge_path:
                    approved_cat = row
                    break
            if approved_cat is None:
                if not ws_item or ws_item.get("category") != "mcp" or ws_item.get("status") == "banned":
                    return _err(404, "workshop mcp connector not found")
                return _err(403, "无权调用他人的未公开工坊连接器")

        if approved_cat is not None:
            spec = ((approved_cat.get("spec") or {}).get("mcp")) or {}
            raw_slug = str(spec.get("slug") or approved_cat["item"].removeprefix("@workshop/mcp-")).strip() or str(item_id)
            svc_slug = f"ws_{raw_slug}"
            svc_title = str(approved_cat.get("title") or svc_slug)
        else:
            spec = ws_item.get("spec") or {}
            raw_slug = str(ws_item.get("slug") or item_id)
            svc_slug = f"ws_{raw_slug}"
            svc_title = str(ws_item.get("title") or svc_slug)

        if spec.get("mode") != "http_compile":
            return _err(400, "该连接器非 HTTP 编译托管模式")
        base_url = str(spec.get("base_url") or "").strip().rstrip("/")
        ok_u, err_c, reason_u = _validate_mcp_connector_url(base_url, egress)
        if not ok_u:
            return _err(err_c, reason_u)

        try:
            rpc = await request.json()
        except Exception:
            return _err(400, "invalid json-rpc body")
        if not isinstance(rpc, dict):
            return _err(400, "invalid json-rpc object")

        rpc_id = rpc.get("id")
        method = str(rpc.get("method") or "").strip()
        params = rpc.get("params") if isinstance(rpc.get("params"), dict) else {}

        from app.open_api_bridge import (
            build_endpoint_invocation_from_args,
            compile_endpoints_to_mcp_tools,
            strip_internal_mcp_tool_fields,
        )
        import app.open_gateway as _open_gw

        eps = spec.get("endpoints") or []

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {
                    "protocolVersion": str(params.get("protocolVersion") or MCP_PROTOCOL_VERSION),
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {"listChanged": False},
                        "prompts": {"listChanged": False},
                    },
                    "serverInfo": {"name": f"dsh-workshop-{raw_slug}", "version": "1.0.0"},
                },
            }
        if method.startswith("notifications/"):
            return Response(status_code=202)
        if method == "ping":
            return {"jsonrpc": "2.0", "id": rpc_id, "result": {}}
        if method == "tools/list":
            tools = strip_internal_mcp_tool_fields(
                compile_endpoints_to_mcp_tools(svc_slug, svc_title, eps)
            )
            return {"jsonrpc": "2.0", "id": rpc_id, "result": {"tools": tools}}
        if method == "resources/list":
            return {"jsonrpc": "2.0", "id": rpc_id, "result": {"resources": []}}
        if method == "resources/templates/list":
            return {"jsonrpc": "2.0", "id": rpc_id, "result": {"resourceTemplates": []}}
        if method == "prompts/list":
            return {"jsonrpc": "2.0", "id": rpc_id, "result": {"prompts": []}}
        if method == "tools/call":
            tname = str(params.get("name") or "").strip()
            targs = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            try:
                inv_method, inv_path, inv_query, inv_hdrs, inv_json = build_endpoint_invocation_from_args(
                    svc_slug,
                    eps,
                    tname,
                    targs,
                )
            except LookupError as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "error": {"code": -32602, "message": str(exc)},
                }
            target_full = f"{base_url}/{inv_path.lstrip('/')}"
            ok_tu, _, reason_tu = _validate_mcp_connector_url(target_full, egress)
            if not ok_tu:
                return {
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "result": {"isError": True, "content": [{"type": "text", "text": f"安全策略拦截：{reason_tu}"}]},
                }
            req_headers = {
                "Accept": "application/json, text/plain;q=0.9, */*;q=0.8",
                **_strip_internal_identity_headers(spec.get("upstream_headers")),
                **_strip_internal_identity_headers(inv_hdrs),
            }

            client = _open_gw.get_shared_async_client()
            try:
                up_resp = await client.request(
                    inv_method,
                    target_full,
                    params=inv_query or None,
                    headers=req_headers,
                    json=inv_json if inv_json is not None else None,
                    follow_redirects=False,
                    timeout=25.0,
                )
                body_txt = up_resp.text[:32000]
                is_err = up_resp.status_code >= 400
                return {
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "result": {
                        "isError": is_err,
                        "content": [
                            {
                                "type": "text",
                                "text": f"[HTTP {up_resp.status_code}]\n{body_txt}" if is_err else body_txt,
                            }
                        ],
                    },
                }
            except httpx.HTTPError as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": rpc_id,
                    "result": {
                        "isError": True,
                        "content": [{"type": "text", "text": f"调用目标接口失败：{exc}"}],
                    },
                }

        return {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    async def post_workshop_preset(request: Request):
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser":
            return _err(403, "写操作仅允许浏览器登录会话发起")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")
        prompt = str(body.get("systemPrompt") or body.get("prompt") or "").strip()
        if not prompt:
            return _err(400, "请填写数字员工的岗位职责说明")
        raw_id = body.get("id") or body.get("workshop_item_id")
        item_id = int(raw_id) if str(raw_id or "").isdigit() else None
        title = str(body.get("title") or "").strip()
        if not title:
            return _err(400, "请填写数字员工名称")
        try:
            resolved_slug = catalog.resolve_or_generate_slug(
                name,
                "preset",
                slug=str(body.get("slug") or ""),
                title=title,
                item_id=item_id,
            )
        except ValueError as exc:
            return _err(400, str(exc))
        avatar_char = str(body.get("avatarChar") or body.get("avatar") or title[:1] or "专")[:1]
        spec = {
            "presetId": f"custom-{resolved_slug}",
            "title": title,
            "avatar": avatar_char,
            "avatarChar": avatar_char,
            "preset": {"avatarChar": avatar_char},
            "roleTitle": str(body.get("roleTitle") or "个人自建数字员工")[:60],
            "welcomePrompt": str(body.get("welcomePrompt") or body.get("description") or "")[:300],
            "starterPrompts": [str(x)[:160] for x in (body.get("starterPrompts") or []) if str(x).strip()][:4],
            "systemPrompt": prompt[:12000],
            "skills": _parse_json_list(body.get("skills")),
            "mcps": _parse_json_list(body.get("mcps")),
            "kb_space_ids": _parse_json_list(body.get("kb_space_ids")),
            "kb_token_ids": _parse_json_list(body.get("kb_token_ids")),
            "playwright": bool(body.get("playwright")),
            "ptc_enabled": bool(body.get("ptc_enabled") if "ptc_enabled" in body else body.get("ptcEnabled")),
        }
        try:
            saved = catalog.save_workshop_item(
                name,
                category="preset",
                slug=resolved_slug,
                title=title,
                description=str(body.get("description") or "")[:400],
                spec=spec,
                item_id=item_id,
            )
        except PermissionError as exc:
            return _err(403, str(exc))
        except ValueError as exc:
            return _err(400, str(exc))
        audit.record(
            name,
            "workshop_save",
            f"preset:{saved['slug']}",
            {"title": saved["title"], "playwright": spec["playwright"]},
        )
        return {"ok": True, "item": saved}

    def _resolve_workshop_bundles_root():
        from pathlib import Path as _Path

        configured = (os.environ.get("DSH_WORKSHOP_BUNDLES_DIR") or "").strip()
        if configured:
            p = _Path(configured)
            try:
                p.mkdir(parents=True, exist_ok=True)
                return p.resolve()
            except OSError:
                pass
        sibling = _resolve_media_root().parent / "dsh-workshop-bundles"
        try:
            sibling.mkdir(parents=True, exist_ok=True)
            return sibling.resolve()
        except OSError:
            fallback = _Path(tempfile.gettempdir()) / "dsh-workshop-bundles"
            fallback.mkdir(parents=True, exist_ok=True)
            return fallback.resolve()

    def _workshop_bundle_path(username: str, rel_name: str):
        safe_user = re.sub(r"[^a-zA-Z0-9._-]+", "_", str(username or "user").strip())[:64] or "user"
        clean_rel = str(rel_name or "").replace("\\", "/").lstrip("/")
        if not clean_rel or ".." in clean_rel.split("/") or "/" in clean_rel:
            raise ValueError("非法的个人扩展包文件名")
        base_dir = (_resolve_workshop_bundles_root() / safe_user).resolve()
        base_dir.mkdir(parents=True, exist_ok=True)
        target = (base_dir / clean_rel).resolve()
        if base_dir not in target.parents:
            raise ValueError("个人扩展包路径越界")
        return target

    async def post_workshop_bundle(request: Request):
        """员工在工具箱上传个人 .tgz 业务应用或工作台插件：强制通过 8 项预检，纯实例包即刻本人容器私有自用，并可一键提交管理员审批上架。"""
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser":
            return _err(403, "写操作仅允许浏览器登录会话发起")

        ctype = (request.headers.get("content-type") or "").lower()
        req_cat = ""
        req_title = ""
        req_desc = ""
        if "multipart/form-data" in ctype:
            try:
                form = await request.form()
            except Exception:
                return _err(400, "无法解析表单数据")
            upload = form.get("file")
            if upload is None or not hasattr(upload, "read"):
                return _err(400, "请先选择要上传的标准 .tgz 扩展包文件")
            fname = str(getattr(upload, "filename", "") or "bundle.tgz").strip()
            raw_bytes = await upload.read()
            req_cat = str(form.get("category") or "").strip().lower()
            req_title = str(form.get("title") or "").strip()
            req_desc = str(form.get("description") or "").strip()
        else:
            fname = str(request.query_params.get("filename") or "bundle.tgz").strip()
            req_cat = str(request.query_params.get("category") or "").strip().lower()
            req_title = str(request.query_params.get("title") or "").strip()
            req_desc = str(request.query_params.get("description") or "").strip()
            raw_bytes = await request.body()

        if not raw_bytes or len(raw_bytes) > _TGZ_MAX:
            return _err(400, "扩展包为空或体积超过上限")
        if not (fname.lower().endswith((".tgz", ".tar.gz")) or raw_bytes[:2] == b"\x1f\x8b"):
            return _err(400, "业务应用与工作台插件仅支持标准 npm .tgz 压缩包")

        report = await asyncio.to_thread(
            run_preflight_check,
            filename=fname,
            raw_bytes=raw_bytes,
            npm_registry_url=_registry(),
        )
        if not report.get("passed"):
            return JSONResponse(
                {
                    "error": "扩展包未通过 8 项离线兼容性预检，请按下方逐项诊断修正后再上传",
                    "preflight": report,
                },
                status_code=400,
            )

        try:
            manifest = extract_tgz_manifest(raw_bytes)
            pkg_name = str(manifest.get("name") or "").strip()
            pkg_ver = str(manifest.get("version") or "0.1.0").strip()
        except Exception as exc:
            return _err(400, f"无法解析 package.json: {exc}")
        if not pkg_name or not _PKG_NAME_RE.match(pkg_name):
            return _err(400, "package.json 中的包名格式非法")
        if (
            pkg_name.startswith("@deepseek-ai/")
            or pkg_name in _RESERVED_SYSTEM_PLUGIN_NAMES
            or pkg_name in CORE_FOUNDATION_CATALOG_IDS
        ):
            return _err(403, f"安全策略禁止使用平台保留系统包名：{pkg_name}")
        existing_cat = catalog.get_item(pkg_name)
        if existing_cat and (
            existing_cat.get("source") in ("builtin", "manifest")
            or existing_cat.get("created_by") not in (name,)
        ):
            return _err(409, f"包名 `{pkg_name}` 已被平台目录占用，请更换独立的包名后再上传")
        dsh = manifest.get("dsh") if isinstance(manifest.get("dsh"), dict) else {}
        if str(dsh.get("kind") or "plugin").strip() != "plugin":
            return _err(400, "仅支持 dsh.kind='plugin' 的标准业务应用或工作台插件 .tgz")

        try:
            frontend_data, service_tar, be_cfg = split_tgz_frontend_and_service(raw_bytes, pkg_name, dsh)
        except ValueError as exc:
            return _err(400, str(exc))

        has_service = service_tar is not None
        explicit_host_boot = dsh.get("requiresHostBoot") is True
        norm_frontend, cleaned_manifest, has_host_service = normalize_plugin_tgz_for_intranet(frontend_data, manifest)
        if has_service and not explicit_host_boot:
            has_host_service = False
        try:
            native_presets = extract_native_presets_from_tgz(norm_frontend, cleaned_manifest)
        except Exception as exc:
            return _err(400, f"解析 cordis.patch.yml 失败: {exc}")

        if req_cat in ("app", "plugin"):
            cat = req_cat
        else:
            is_app = (
                dsh.get("appKind") == "business-app"
                or dsh.get("category") == "app"
                or has_service
            )
            cat = "app" if is_app else "plugin"

        mkt = dsh.get("market") if isinstance(dsh.get("market"), dict) else {}
        title = req_title or str(mkt.get("title") or dsh.get("title") or pkg_name).strip()[:120]
        desc = req_desc or str(mkt.get("description") or mkt.get("summary") or manifest.get("description") or "").strip()[:_SKILL_DESC_MAX]
        slug = sanitize_skill_name(pkg_name)
        tarball_sha256 = hashlib.sha256(norm_frontend).hexdigest()

        raw_rel = f"{cat}-{slug}.orig.tgz"
        rt_rel = f"{cat}-{slug}.runtime.tgz"
        try:
            _workshop_bundle_path(name, raw_rel).write_bytes(raw_bytes)
            if not has_service:
                _workshop_bundle_path(name, rt_rel).write_bytes(norm_frontend)
        except Exception as exc:
            return _err(500, f"持久化个人扩展包失败: {exc}")

        client_cfg = dsh.get("client") if isinstance(dsh.get("client"), dict) else {}
        spec_payload = {
            "package_name": pkg_name,
            "version": pkg_ver,
            "filename": fname[:120],
            "tarball_rel": raw_rel,
            "runtime_tarball_rel": "" if has_service else rt_rel,
            "tarball_sha256": tarball_sha256,
            "has_service": has_service,
            "service_name": (be_cfg or {}).get("service_name") or "",
            "has_host_service": bool(has_host_service),
            "requires_host_boot": bool(explicit_host_boot),
            "has_client": bool(client_cfg.get("entry") or report.get("has_client")),
            "requires_admin_publish": bool(has_service),
            "native_presets": native_presets,
            "market": mkt,
            "preflight_summary": [
                {"id": c.get("id"), "title": c.get("title"), "status": c.get("status"), "detail": c.get("detail")}
                for c in (report.get("checks") or [])
            ],
        }
        try:
            saved = catalog.save_workshop_item(
                name,
                category=cat,
                slug=slug,
                title=title,
                description=desc,
                spec=spec_payload,
            )
        except PermissionError as exc:
            return _err(403, str(exc))
        except ValueError as exc:
            return _err(400, str(exc))

        audit.record(
            name,
            "workshop_save",
            f"{cat}:{pkg_name}@{pkg_ver}",
            {"kind": "bundle_upload", "slug": saved["slug"], "has_service": has_service, "bytes": len(raw_bytes)},
        )
        return {"ok": True, "item": _mask_workshop_item_for_browser(saved), "preflight": report}

    async def get_instance_workshop_bundle_tarball(item_id: int, request: Request):
        """仅限属主个人隔离容器拉取本人上传的纯实例 .tgz 私有包（严格隔离他人访问并阻断未审批全栈后端包）。"""
        name, source = identify(request)
        if not name or source != "instance":
            return _err(403, "instance token required")
        ws_item = catalog.get_workshop_item(item_id)
        if not ws_item or ws_item.get("category") not in ("app", "plugin"):
            return _err(404, "not found")
        if ws_item.get("username") != name:
            return _err(403, "无权访问他人的个人扩展包")
        if ws_item.get("status") == "banned":
            return _err(403, "该扩展包已被封禁")
        sp = ws_item.get("spec") if isinstance(ws_item.get("spec"), dict) else {}
        if sp.get("has_service"):
            return _err(400, "含独立后端容器（service/）的全栈应用需由管理员在运营管理台审批上架后运行")
        rel_name = str(sp.get("runtime_tarball_rel") or sp.get("tarball_rel") or "").strip()
        if not rel_name:
            return _err(404, "bundle file missing")
        try:
            fp = _workshop_bundle_path(name, rel_name)
        except ValueError:
            return _err(400, "bad bundle path")
        if not fp.is_file():
            return _err(404, "bundle file not found")
        return Response(content=fp.read_bytes(), media_type="application/gzip")

    async def delete_my_workshop_item(item_id: int, request: Request):
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser":
            return _err(403, "写操作仅允许浏览器登录会话发起")
        try:
            removed = catalog.delete_workshop_item(item_id, owner=name)
        except PermissionError as exc:
            return _err(403, str(exc))
        if not removed:
            return _err(404, "not found")
        if removed.get("category") in ("app", "plugin") and isinstance(removed.get("spec"), dict):
            for key in ("tarball_rel", "runtime_tarball_rel"):
                rel_name = str(removed["spec"].get(key) or "").strip()
                if rel_name:
                    try:
                        fp = _workshop_bundle_path(name, rel_name)
                        if fp.is_file():
                            fp.unlink(missing_ok=True)
                    except Exception:
                        pass
        audit.record(name, "workshop_delete", f"{removed['category']}:{removed['slug']}", {})
        return {"ok": True, "removed": _mask_workshop_item_for_browser(removed)}

    async def post_publish_request(request: Request):
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser":
            return _err(403, "写操作仅允许浏览器登录会话发起")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")
        try:
            req_row = catalog.create_publish_request(
                name,
                workshop_item_id=int(body.get("workshop_item_id") or 0),
                target_scope=str(body.get("target_scope") or "assigned"),
                note=str(body.get("note") or ""),
            )
        except LookupError as exc:
            return _err(404, str(exc))
        except PermissionError as exc:
            return _err(403, str(exc))
        except ValueError as exc:
            return _err(400, str(exc))
        audit.record(
            name,
            "publish_request_submit",
            f"{req_row['category']}:{req_row['slug']}",
            {"scope": req_row["target_scope"], "request_id": req_row["id"]},
        )
        return {"ok": True, "request": _mask_pub_req_for_browser(req_row)}

    async def _dispatch_fast_json_completion(
        messages: list[dict],
        *,
        temperature: float = 0.3,
        max_tokens: int = 1200,
        timeout_sec: float = 60.0,
        fail_hint: str = "模型网关连接失败",
        parse_hint: str = "模型网关返回的 JSON 格式无法解析",
    ):
        """同源调用当前默认快速对话模型池并提取 JSON 对象，网关异常严格 502 Fail-Loud。"""
        gw = (
            gateway_url_fn()
            if callable(gateway_url_fn)
            else os.environ.get("DSH_MODEL_GATEWAY_URL", "http://127.0.0.1:1")
        ).rstrip("/")
        mkey = master_key or os.environ.get("LITELLM_MASTER_KEY", "")
        model_id = default_model_fn() if callable(default_model_fn) else "dsh-default"
        req_payload = {
            "model": model_id,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "messages": messages,
        }
        resp_json: dict | None = None
        if callable(exact_llm_dispatch_fn):
            try:
                exact_res = await exact_llm_dispatch_fn(
                    model_id,
                    {**req_payload, "reasoning_effort": "minimal"},
                    timeout_sec=timeout_sec,
                )
            except httpx.HTTPError as exc:
                err_detail = (str(exc).strip() or exc.__class__.__name__)[:120]
                return None, _err(502, f"{fail_hint}：{err_detail}")
            if exact_res is not None:
                ex_status, ex_body = exact_res
                if ex_status != 200 or not isinstance(ex_body, dict):
                    err_txt = (
                        json.dumps(ex_body, ensure_ascii=False)[:160]
                        if isinstance(ex_body, dict)
                        else str(ex_body or "")[:160]
                    )
                    return None, _err(502, f"模型网关返回异常（HTTP {ex_status}）：{err_txt}")
                resp_json = ex_body

        if resp_json is None:
            import app.open_gateway as _open_gw

            client = _open_gw.get_shared_async_client()
            post_headers = {"Authorization": f"Bearer {mkey}"}

            async def _post_completion(payload_obj: dict):
                try:
                    return await client.post(
                        f"{gw}/chat/completions",
                        headers=post_headers,
                        json=payload_obj,
                        timeout=timeout_sec,
                    )
                except TypeError:
                    return await client.post(
                        f"{gw}/chat/completions",
                        headers=post_headers,
                        json=payload_obj,
                    )

            try:
                r = await _post_completion({**req_payload, "reasoning_effort": "minimal"})
                if r.status_code in (400, 422):
                    r = await _post_completion(req_payload)
            except httpx.HTTPError as exc:
                err_detail = (str(exc).strip() or exc.__class__.__name__)[:120]
                return None, _err(502, f"{fail_hint}：{err_detail}")

            if r.status_code != 200:
                return None, _err(502, f"模型网关返回异常（HTTP {r.status_code}）：{r.text[:160]}")
            try:
                resp_json = r.json()
            except Exception:
                return None, _err(502, parse_hint)

        try:
            raw_content = (
                (((resp_json or {}).get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            ).strip()
            cleaned = re.sub(r"<think>.*?</think>", "", raw_content, flags=re.IGNORECASE | re.DOTALL).strip()
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE | re.DOTALL).strip()
            brace_start = cleaned.find("{")
            brace_end = cleaned.rfind("}")
            if brace_start >= 0 and brace_end > brace_start:
                cleaned = cleaned[brace_start : brace_end + 1]
            parsed = json.loads(cleaned)
            if not isinstance(parsed, dict):
                raise ValueError("not a json object")
            return parsed, None
        except Exception:
            return None, _err(502, parse_hint)

    async def post_workshop_ai_draft(request: Request):
        """一句话智能生成数字员工配置（POST /api/workshop/ai-draft）：网关不可达时严格 502 Fail-Loud。"""
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser":
            return _err(403, "forbidden")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")
        idea = str(body.get("idea") or "").strip()[:800]
        if not idea:
            return _err(400, "请先输入一句话需求描述")

        builtin_skill_catalog = [
            ("office", "Office 办公文档综合处理"),
            ("office-docx", "Word 公文与文档生成"),
            ("office-pptx", "PPT 汇报课件生成"),
            ("office-xlsx", "Excel 表格统计与公式重算"),
            ("office-pdf", "PDF 文档解析与读取"),
            *[(sk["item"], sk["title"]) for sk in BUILTIN_GENERAL_SKILLS],
        ]
        valid_skill_ids = {sid for sid, _ in builtin_skill_catalog}
        skills_desc = "\n".join(f"- {sid}: {stitle}" for sid, stitle in builtin_skill_catalog)

        sys_msg = (
            "你是企业智能办公平台的数字员工岗位配置设计专家。请根据用户的一句话办公需求，设计一位开箱即用的专属数字员工。\n"
            "你必须且只能输出一个合法的 JSON 对象（不要输出 Markdown 代码块标记或多余解释），字段严格如下：\n"
            "{\n"
            '  "title": "数字员工中文名称（4~10字，如：机房巡检周报专员）",\n'
            '  "avatarChar": "最具代表性的单个汉字（1字，如：巡）",\n'
            '  "roleTitle": "职责头衔（6~16字，如：运维管理 · 巡检核验与通报）",\n'
            '  "description": "一句话通俗职责简介（20~50字，平实易懂，不含技术黑话）",\n'
            '  "systemPrompt": "详细的岗位职责说明（分1、2、3条写明工作目标、核对规则、输出结构与严禁编造数据的边界，150~500字；语言自然专业，严禁出现底层服务器目录路径或生硬技术黑话）",\n'
            '  "skills": ["从下方候选技能ID中挑选最匹配的0~4项"],\n'
            '  "playwright": false,\n'
            '  "starterPrompts": ["具体可一键提问的日常任务示例1", "示例2", "示例3"]\n'
            "}\n"
            "判断规则：若用户需求涉及打开网页、浏览门户网站、用百度搜索政策动态或巡检网页，将 playwright 设为 true，否则设为 false。\n"
            f"候选内置技能列表（skills 数组仅允许从以下 ID 中选择）：\n{skills_desc}"
        )
        parsed, err_resp = await _dispatch_fast_json_completion(
            [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": f"需求描述：{idea}"},
            ],
            temperature=0.3,
            max_tokens=2400,
            timeout_sec=60.0,
            fail_hint="模型网关连接失败，无法智能生成配置",
            parse_hint="模型网关返回的配置格式无法解析，请稍后重试或调整描述",
        )
        if err_resp is not None or parsed is None:
            return err_resp

        title = str(parsed.get("title") or "").strip()[:60]
        sys_prompt = str(parsed.get("systemPrompt") or "").strip()[:8000]
        if not title or not sys_prompt:
            return _err(502, "模型网关未生成完整的数字员工名称或职责说明，请重试")
        avatar_char = str(parsed.get("avatarChar") or title[:1] or "专").strip()[:1] or "专"
        role_title = str(parsed.get("roleTitle") or "业务协作专员").strip()[:60]
        description = str(parsed.get("description") or "").strip()[:300]
        raw_skills = parsed.get("skills") if isinstance(parsed.get("skills"), list) else []
        picked_skills = []
        for sk_id in raw_skills:
            s_clean = str(sk_id or "").strip()
            if s_clean in valid_skill_ids and s_clean not in picked_skills:
                picked_skills.append(s_clean)
        raw_starters = parsed.get("starterPrompts") if isinstance(parsed.get("starterPrompts"), list) else []
        starters = [str(x).strip()[:120] for x in raw_starters if str(x or "").strip()][:3]
        pw_flag = bool(parsed.get("playwright", False))

        draft = {
            "title": title,
            "avatarChar": avatar_char,
            "roleTitle": role_title,
            "description": description,
            "systemPrompt": sys_prompt,
            "skills": picked_skills,
            "playwright": pw_flag,
            "starterPrompts": starters,
        }
        audit.record(name, "workshop_save", f"ai-draft:{title}", {"idea": idea[:120], "playwright": pw_flag})
        return {"ok": True, "draft": draft, **draft}

    async def post_workshop_ai_draft_skill(request: Request):
        """一句话智能生成符合 agentskills.io 标准的 SKILL.md 与配套确定性 Python 辅助脚本（POST /api/workshop/ai-draft-skill）。"""
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser":
            return _err(403, "forbidden")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        idea = str((body or {}).get("idea") or "").strip()[:800]
        if not idea:
            return _err(400, "请先输入一句话技能需求描述")

        sys_msg = (
            "你是企业内网智能体平台的标准 Agent Skill（agentskills.io）架构师。请根据用户的需求，"
            "生成一份完全遵循 agentskills.io 开放标准的技能包（核心 SKILL.md + 按需创建的 scripts/、references/、assets/ 文件，不必强行生成无意义的脚本）。\n"
            "容器运行环境预装库：Python 标准库、openpyxl、python-docx、python-pptx、pypdf、PyMuPDF (fitz)、pdfplumber、Pillow、PyYAML；"
            "也可通过子进程调用免密底座 CLI：`dsh-open doc extract`、`dsh-open kb search`、`dsh-open library`、`dsh-open ocr`、`dsh-open image`。\n"
            "你必须且只能输出一个合法 JSON 对象（禁止输出 Markdown 代码块标记），字段严格如下：\n"
            "{\n"
            '  "title": "技能中文名称（4~16字，如：周度台账异常波动核查）",\n'
            '  "slug": "严格 kebab-case 小写英文短横线标识（如：weekly-ledger-audit）",\n'
            '  "description": "清晰触发条件与核心职责摘要（30~120字，说明什么时候自动触发以及做什么）",\n'
            '  "skill_md": "完整 Markdown 正文（建议包含：## 适用时机、## 执行步骤、## 交付物规范；明确引用随包 scripts/ 或 references/ 路径）",\n'
            '  "files": [\n'
            '    {"path": "scripts/process_task.py", "content": "可选：确需代码处理时生成纯离线 Python3 脚本，禁止访问公网或编造假数据"},\n'
            '    {"path": "references/checklist.md", "content": "可选：核查清单、术语标准或输出样例参考文档"}\n'
            "  ]\n"
            "}"
        )
        parsed, err_resp = await _dispatch_fast_json_completion(
            [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": f"技能需求描述：{idea}"},
            ],
            temperature=0.25,
            max_tokens=3200,
            timeout_sec=60.0,
            fail_hint="模型网关连接失败，无法智能生成技能草稿",
            parse_hint="模型网关返回的技能草稿格式无法解析，请稍后重试",
        )
        if err_resp is not None or parsed is None:
            return err_resp

        title = str(parsed.get("title") or "").strip()[:60]
        raw_md = str(parsed.get("skill_md") or "").strip()[:16000]
        if not title or not raw_md:
            return _err(502, "模型未生成完整的技能名称或 SKILL.md 正文，请重试")
        slug = sanitize_skill_name(str(parsed.get("slug") or "custom-skill"))
        desc = str(parsed.get("description") or "").strip()[:_SKILL_DESC_MAX] or title
        clean_md = sanitize_skill_frontmatter(raw_md, slug, desc)
        raw_files = parsed.get("files") if isinstance(parsed.get("files"), list) else []
        candidate_files: list[dict] = []
        for entry in raw_files[:20]:
            if not isinstance(entry, dict):
                continue
            rel = str(entry.get("path") or "").strip().replace("\\", "/").lstrip("/")
            content_str = str(entry.get("content") or "").strip()[:24000]
            if rel and content_str and rel.lower() != "skill.md" and ".." not in rel.split("/"):
                candidate_files.append({"path": rel, "content": content_str})
        if not candidate_files:
            script_py = str(parsed.get("script_py") or "").strip()[:20000]
            if script_py:
                candidate_files.append({"path": "scripts/process_task.py", "content": script_py})
        try:
            files = _normalize_inline_skill_files(candidate_files)
        except ValueError:
            files = []
        draft = {
            "title": title,
            "slug": slug,
            "description": desc,
            "skill_md": clean_md,
            "files": files,
        }
        audit.record(name, "workshop_save", f"ai-draft-skill:{title}", {"idea": idea[:120]})
        return {"ok": True, "draft": draft}

    async def post_chat_followups(request: Request):
        """每轮对话完成后异步生成 3 条贴合上下文的下一步追问胶囊（POST /api/chat/followups）：网关不可达时 502 Fail-Loud。"""
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser":
            return _err(403, "forbidden")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")
        user_text = str(body.get("user_text") or "").strip()[:1000]
        assistant_text = str(body.get("assistant_text") or "").strip()[:2200]
        employee_title = str(body.get("employee_title") or "智能助手").strip()[:48]
        if len(assistant_text) < 4:
            return _err(400, "assistant_text required")

        sys_msg = (
            f"你是企业办公智能体（当前角色：{employee_title}）的追问建议生成器。"
            "请根据本轮用户提问与助手回复，站在用户第一人称视角生成 3 条自然、具体、可一键点击继续推进工作的后续追问或操作指令。\n"
            "要求：\n"
            "1. 每条控制在 8~24 个汉字，像真实员工对助手下达下一步指令（如“先帮我列一份年度工作复盘大纲”、“把以上要点整理成正式 Word 通知”）；\n"
            "2. 紧扣本轮回复内容向纵深推进，3 条角度互补，不要带编号、首尾引号或多余寒暄；\n"
            '3. 只输出合法 JSON 对象：{"suggestions": ["追问1", "追问2", "追问3"]}'
        )
        user_msg = (
            f"用户提问：\n{user_text or '（继续对话）'}\n\n"
            f"助手本轮回复：\n{assistant_text}"
        )
        parsed, err_resp = await _dispatch_fast_json_completion(
            [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": user_msg},
            ],
            temperature=0.35,
            max_tokens=240,
            timeout_sec=18.0,
            fail_hint="模型网关连接失败，无法生成追问建议",
            parse_hint="模型网关返回的追问建议格式无法解析",
        )
        if err_resp is not None or parsed is None:
            return err_resp

        raw_list = parsed.get("suggestions") if isinstance(parsed.get("suggestions"), list) else []
        suggestions: list[str] = []
        for item in raw_list:
            text = re.sub(r"^\s*(?:\d+[.、)）]\s*|[-•*]\s*)", "", str(item or "").strip())
            text = text.strip(" \"'“”‘’")
            if 4 <= len(text) <= 42 and text not in suggestions:
                suggestions.append(text)
            if len(suggestions) >= 3:
                break
        if not suggestions:
            return _err(502, "模型未返回有效追问建议")
        return {"ok": True, "suggestions": suggestions}

    # ---- 管理面：能力目录与组织授权 + 可视化新建编辑 + .tgz 上下架 ----

    async def admin_visual_save_catalog(request: Request):
        """管理员在后台可视化创建或编辑声明式能力插件（preset 数字员工 / skill 标准技能 / mcp 连接器）。"""
        actor, err = _admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")

        cat = str(body.get("category") or "preset").strip().lower()
        if cat not in ("preset", "skill", "mcp"):
            return _err(400, "在线可视化配置仅支持数字员工（preset）、技能（skill）或 MCP 连接器（mcp）")

        title = str(body.get("title") or "").strip()[:120]
        desc = str(body.get("description") or "").strip()[:_SKILL_DESC_MAX]
        pre_skill_md = ""
        pre_skill_files: list[dict] = []
        if cat == "skill":
            if body.get("archive_b64"):
                try:
                    raw = base64.b64decode(body["archive_b64"])
                    up_fname = str(body.get("filename") or "")
                    parsed_md, pre_skill_files = parse_uploaded_skill_archive(raw, up_fname)
                    is_zip_arc = up_fname.lower().endswith(".zip") or raw[:4] == b"PK\x03\x04"
                    pre_skill_md = parsed_md if is_zip_arc else (str(body.get("skill_md") or "").strip() or parsed_md)
                except ValueError as exc:
                    return _err(400, str(exc))
            else:
                pre_skill_md = str(body.get("skill_md") or "").strip()
            if not title and pre_skill_md:
                fname_base = os.path.splitext(os.path.basename(str(body.get("filename") or "")))[0]
                fallback_fname = "" if fname_base.lower() == "skill" else fname_base
                title = extract_skill_name(pre_skill_md, fallback_fname)
        if not title:
            return _err(400, "请填写名称")

        raw_item = str(body.get("item") or "").strip()
        existing = None
        if raw_item:
            if not _PKG_NAME_RE.match(raw_item):
                return _err(400, "能力标识仅支持小写字母、数字、连字符与标准包名格式")
            existing = catalog.get_item(raw_item)
            item_id = raw_item
        else:
            prefix_tag = cat
            slug_seed = re.sub(r"[^a-z0-9]+", "-", str(body.get("slug") or title).lower()).strip("-")[:24]
            base_id = f"{prefix_tag}-{slug_seed}" if len(slug_seed) >= 2 else f"{prefix_tag}-{secrets.token_hex(3)}"
            item_id = base_id
            while catalog.get_item(item_id):
                item_id = f"{base_id}-{secrets.token_hex(2)}"

        if existing:
            v_parts = [int(x) if x.isdigit() else 0 for x in str(existing.get("version") or "1.0.0").split(".")[:3]]
            while len(v_parts) < 3:
                v_parts.append(0)
            version = f"{v_parts[0]}.{v_parts[1]}.{v_parts[2] + 1}"
            prev_spec = existing.get("spec") or {}
        else:
            version = "1.0.0"
            prev_spec = {}

        vis_mode = str(body.get("visibility_mode") or "").strip()
        if vis_mode:
            try:
                resolved_vis = normalize_visibility_mode(vis_mode)
            except ValueError as exc:
                return _err(400, str(exc))
        else:
            resolved_vis = existing["visibility_mode"] if existing else "public"
        org_ids: list[str] = []
        usernames = _parse_json_list(body.get("usernames")) if "usernames" in body else (existing["usernames"] if existing else [])
        default_def_flag = True if resolved_vis == "assigned" else (False if cat == "mcp" else True)
        def_enabled = bool(body["default_enabled"]) if "default_enabled" in body else (existing["default_enabled"] if existing else default_def_flag)
        ptc_flag = bool(body["ptc_enabled"]) if "ptc_enabled" in body else (existing["ptc_enabled"] if existing else False)
        if item_id in CORE_FOUNDATION_CATALOG_IDS:
            resolved_vis = "public"
            def_enabled = True
        replace_spec = False

        if cat == "preset":
            is_system_agent = bool(item_id == "preset-standard" or prev_spec.get("systemAgent"))
            is_native_preset = bool(prev_spec.get("nativePreset") or (existing or {}).get("source") == "app_bundle")
            sys_prompt = (
                str(prev_spec.get("systemPrompt") or prev_spec.get("prompt") or "")
                if is_native_preset
                else str(body.get("systemPrompt") or body.get("prompt") or "").strip()
            )
            if not sys_prompt and not is_system_agent and not is_native_preset:
                return _err(400, "请填写数字员工的岗位职责说明")
            if is_system_agent:
                resolved_vis = "public"
                def_enabled = True
            if is_native_preset and existing is not None:
                ptc_flag = bool(existing.get("ptc_enabled"))
            avatar_char = str(body.get("avatarChar") or body.get("avatar") or title[:1] or "专").strip()[:1] or "专"
            role_title = str(body.get("roleTitle") or prev_spec.get("roleTitle") or "官方数字员工").strip()[:60]
            raw_sp = body.get("starterPrompts")
            if isinstance(raw_sp, str):
                starters = [ln.strip()[:160] for ln in raw_sp.splitlines() if ln.strip()][:8]
            elif isinstance(raw_sp, list):
                starters = [str(x).strip()[:160] for x in raw_sp if str(x or "").strip()][:8]
            else:
                starters = list(prev_spec.get("starterPrompts") or [])
            preset_id = "standard" if is_system_agent else str(prev_spec.get("presetId") or item_id.removeprefix("preset-") or item_id)
            if is_native_preset:
                skills_val = list(prev_spec.get("skills") or [])
                mcps_list = list(prev_spec.get("mcps") or ["platform"])
                kb_val = list(prev_spec.get("kb_space_ids") or [])
                kb_tok_val = list(prev_spec.get("kb_token_ids") or [])
                pw_val = bool(prev_spec.get("playwright", False))
            else:
                skills_val = _parse_json_list(body.get("skills")) if "skills" in body else list(prev_spec.get("skills") or [])
                mcps_list = _parse_json_list(body.get("mcps")) if "mcps" in body else list(prev_spec.get("mcps") or ["platform"])
                if "platform" not in mcps_list:
                    mcps_list = ["platform", *mcps_list]
                kb_val = _parse_json_list(body.get("kb_space_ids")) if "kb_space_ids" in body else list(prev_spec.get("kb_space_ids") or [])
                kb_tok_val = _parse_json_list(body.get("kb_token_ids")) if "kb_token_ids" in body else list(prev_spec.get("kb_token_ids") or [])
                pw_val = bool(body["playwright"]) if "playwright" in body else bool(prev_spec.get("playwright", False))
            spec_payload = {
                **prev_spec,
                "presetId": preset_id,
                **({"systemAgent": True} if is_system_agent else {}),
                "title": title,
                "avatar": avatar_char,
                "avatarChar": avatar_char,
                "preset": {"avatarChar": avatar_char},
                "roleTitle": role_title,
                "welcomePrompt": str(body.get("welcomePrompt") or desc or prev_spec.get("welcomePrompt") or "")[:300],
                "starterPrompts": starters,
                "systemPrompt": sys_prompt[:12000],
                "skills": skills_val,
                "mcps": mcps_list,
                "kb_space_ids": kb_val,
                "kb_token_ids": kb_tok_val,
                "playwright": pw_val,
            }
        elif cat == "skill":
            replace_spec = True
            skill_md = pre_skill_md
            if body.get("archive_b64"):
                files = pre_skill_files
            else:
                if "files" in body:
                    try:
                        files = _normalize_inline_skill_files(body.get("files"))
                    except ValueError as exc:
                        return _err(400, str(exc))
                else:
                    files = list(prev_spec.get("files") or [])
            if not skill_md:
                return _err(400, "请填写技能规范正文或上传包含 SKILL.md 的技能包（.zip / .md）")
            if not desc:
                desc = extract_skill_summary(skill_md, title)
            fm_meta = body.get("frontmatter_meta") if isinstance(body.get("frontmatter_meta"), dict) else None
            skill_md = sanitize_skill_frontmatter(skill_md, item_id, desc or title, extra_meta=fm_meta)
            spec_payload = {
                **({"author": prev_spec["author"]} if prev_spec.get("author") else {}),
                "version": version,
                "skill_md": skill_md,
                **({"files": files} if files else {}),
            }
        else:
            prev_mcp = prev_spec.get("mcp") if isinstance(prev_spec.get("mcp"), dict) else {}
            req_transport = str(body.get("transport") or prev_mcp.get("transport") or "streamable-http").strip().lower()
            if req_transport in ("http", "streamable_http"):
                req_transport = "streamable-http"
            if req_transport == "stdio":
                replace_spec = True
                try:
                    stdio_mcp = _normalize_stdio_mcp(body, prev_mcp=prev_mcp)
                except ValueError as exc:
                    return _err(400, str(exc))
                spec_payload = {
                    **({k: v for k, v in prev_spec.items() if k in ("service_id", "tool_names", "auto_bind_standard")}),
                    "version": version,
                    "mcp": stdio_mcp,
                }
            elif req_transport in ("streamable-http", "sse"):
                replace_spec = not bool(prev_spec.get("managedService"))
                url = str(body.get("url") or prev_mcp.get("url") or "").strip()
                parsed_u = urllib.parse.urlparse(url) if url else urllib.parse.urlparse("")
                url_path_lower = (parsed_u.path or "").lower()
                is_internal_host = (parsed_u.hostname or "").lower() in ("", "127.0.0.1", "localhost", "platform")
                is_open_mcp_path = bool(
                    re.fullmatch(
                        r"(?:(?:\$\{dsh_platform_url\}|/services/platform)?/api/open/v1|\$\{dsh_open_api_url\})/[a-z0-9][a-z0-9_-]*/mcp/?",
                        url_path_lower,
                    )
                )
                is_internal_open_svc = bool(
                    (item_id.startswith("open-svc-") or prev_spec.get("service_id"))
                    and is_internal_host
                    and is_open_mcp_path
                )
                is_ws_bridge_path = bool(
                    re.fullmatch(
                        r"(?:\$\{dsh_platform_url\}|/services/platform)?/api/workshop/mcp-bridge/\d+/mcp/?",
                        url_path_lower,
                    )
                )
                is_internal_ws_bridge = bool(
                    is_ws_bridge_path
                    and is_internal_host
                    and (prev_mcp.get("mode") == "http_compile" or url == str(prev_mcp.get("url") or "").strip())
                )
                if not is_internal_open_svc and not is_internal_ws_bridge:
                    ok_url, err_code, url_reason = _validate_mcp_connector_url(url, egress)
                    if not ok_url:
                        return _err(err_code, url_reason)
                prev_headers = prev_mcp.get("headers") if isinstance(prev_mcp.get("headers"), dict) else {}
                clean_headers = (
                    _merge_mcp_headers(body.get("headers"), prev_headers)
                    if "headers" in body
                    else dict(prev_headers)
                )
                preserved_mcp_extra = (
                    {
                        k: prev_mcp[k]
                        for k in ("mode", "base_url", "endpoints", "upstream_headers")
                        if k in prev_mcp
                    }
                    if is_internal_ws_bridge
                    else {}
                )
                spec_payload = {
                    **({k: v for k, v in prev_spec.items() if k in ("managedService", "managedGatewayPrefix", "service_id", "tool_names", "auto_bind_standard")}),
                    "version": version,
                    "mcp": {
                        **preserved_mcp_extra,
                        "transport": req_transport,
                        "url": url,
                        **({"headers": clean_headers} if clean_headers else {}),
                    },
                }
            else:
                return _err(400, f"不支持的连接器协议: {req_transport}")
            if not desc:
                desc = f"{title} MCP 连接服务"

        if "required_services" in body:
            spec_payload["required_services"] = _normalize_required_services(body.get("required_services"))
        elif "required_services" in prev_spec and isinstance(prev_spec.get("required_services"), list):
            spec_payload["required_services"] = _normalize_required_services(prev_spec.get("required_services"))

        try:
            saved = catalog.upsert_item(
                actor,
                item=item_id,
                category=cat,
                kind=cat,
                title=title,
                description=desc,
                version=version,
                visibility_mode=resolved_vis,
                org_ids=org_ids,
                usernames=usernames,
                default_enabled=def_enabled,
                demo_video_url=str(body["demo_video_url"]).strip() if "demo_video_url" in body else None,
                manual_url=str(body["manual_url"]).strip() if "manual_url" in body else None,
                screenshots=body.get("screenshots") if "screenshots" in body else None,
                owner_dept=str(body["owner_dept"]).strip() if "owner_dept" in body else None,
                owner_contact=str(body["owner_contact"]).strip() if "owner_contact" in body else None,
                featured=bool(body["featured"]) if "featured" in body else None,
                ptc_enabled=ptc_flag if cat == "preset" else None,
                spec=spec_payload,
                source=existing["source"] if existing else "admin",
                replace_spec=replace_spec,
            )
        except ValueError as exc:
            return _err(400, str(exc))
        audit.record(
            actor,
            "plugin_publish",
            item_id,
            {"category": cat, "title": title, "visual": True, "updated": bool(existing)},
        )
        return {"ok": True, "item": _mask_catalog_item_for_browser(saved)}

    async def admin_test_mcp_connector(request: Request):
        """管理员在后台在线探测并调试 MCP 连接器（支持 Streamable HTTP / 真实 SSE / stdio，发现并试跑 Tools / Resources / Prompts）。"""
        actor, err = _admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")

        item_key = str(body.get("item") or "").strip()
        existing = catalog.get_item(item_key) if item_key else None
        prev_spec = (existing or {}).get("spec") if isinstance((existing or {}).get("spec"), dict) else {}
        prev_mcp = prev_spec.get("mcp") if isinstance(prev_spec.get("mcp"), dict) else {}
        transport = str(body.get("transport") or prev_mcp.get("transport") or "streamable-http").strip().lower()
        if transport in ("http", "streamable_http"):
            transport = "streamable-http"
        raw_call_tool = body.get("call_tool") if isinstance(body.get("call_tool"), dict) else None
        raw_read_res = body.get("read_resource") if isinstance(body.get("read_resource"), dict) else None
        raw_get_prompt = body.get("get_prompt") if isinstance(body.get("get_prompt"), dict) else None

        if transport == "stdio":
            try:
                stdio_cfg = _normalize_stdio_mcp(body, prev_mcp=prev_mcp)
            except ValueError as exc:
                return _err(400, str(exc))
            try:
                res_obj = await probe_mcp_stdio(
                    command=stdio_cfg["command"],
                    args=stdio_cfg.get("args") or [],
                    env=stdio_cfg.get("env") or {},
                    cwd=stdio_cfg.get("cwd") or "",
                    call_tool=raw_call_tool,
                    read_resource=raw_read_res,
                    get_prompt=raw_get_prompt,
                    timeout_sec=25.0,
                )
            except ValueError as exc:
                return _err(400, str(exc))
            except (ConnectionError, TimeoutError) as exc:
                msg = str(exc)
                if any(k in msg for k in ("No module named", "Cannot find module", "未找到可执行命令")):
                    return _err(
                        400,
                        f"控制面容器未安装该本地 stdio 运行依赖（{msg}）；此类本地连接器运行于员工独立工作台容器内，请前往工作台「工具箱 → MCP 连接器」执行实测。",
                    )
                return _err(502, msg)
            audit.record(
                actor,
                "mcp_probe",
                f"stdio://{stdio_cfg['command']}",
                {"tool_count": res_obj.get("tool_count", 0), "ms": res_obj.get("ms", 0), "called": bool(raw_call_tool)},
            )
            return res_obj

        url = str(body.get("url") or prev_mcp.get("url") or "").strip()

        # 已上架的工坊 HTTP 接口转 MCP（mode=http_compile）走进程内免自环调试
        if prev_mcp.get("mode") == "http_compile" and prev_mcp.get("base_url") and prev_mcp.get("endpoints"):
            from app.open_api_bridge import (
                build_endpoint_invocation_from_args,
                compile_endpoints_to_mcp_tools,
                normalize_service_endpoints,
                strip_internal_mcp_tool_fields,
            )
            import app.open_gateway as _open_gw

            hc_base = str(prev_mcp.get("base_url") or "").strip().rstrip("/")
            ok_hc, err_hc, reason_hc = _validate_mcp_connector_url(hc_base, egress)
            if not ok_hc:
                return _err(err_hc, reason_hc)
            hc_eps = normalize_service_endpoints(prev_mcp.get("endpoints") or [])
            hc_slug = f"ws_{prev_mcp.get('slug') or item_key.removeprefix('mcp-')}"
            hc_title = str((existing or {}).get("title") or item_key)
            hc_tools = strip_internal_mcp_tool_fields(compile_endpoints_to_mcp_tools(hc_slug, hc_title, hc_eps))
            t0_hc = time.monotonic()
            hc_call_res = None
            if raw_call_tool and str(raw_call_tool.get("name") or "").strip():
                tname = str(raw_call_tool["name"]).strip()
                targs = raw_call_tool.get("arguments") if isinstance(raw_call_tool.get("arguments"), dict) else {}
                try:
                    inv_m, inv_p, inv_q, inv_h, inv_j = build_endpoint_invocation_from_args(hc_slug, hc_eps, tname, targs)
                except LookupError as exc:
                    return _err(400, str(exc))
                target_full = f"{hc_base}/{inv_p.lstrip('/')}"
                ok_t, err_t, reason_t = _validate_mcp_connector_url(target_full, egress)
                if not ok_t:
                    return _err(err_t, reason_t)
                up_hdrs = prev_mcp.get("upstream_headers") if isinstance(prev_mcp.get("upstream_headers"), dict) else {}
                req_h = {
                    "Accept": "application/json, text/plain;q=0.9, */*;q=0.8",
                    **_strip_internal_identity_headers(up_hdrs),
                    **_strip_internal_identity_headers(inv_h),
                }
                cli = _open_gw.get_shared_async_client()
                try:
                    up_r = await cli.request(
                        inv_m,
                        target_full,
                        params=inv_q or None,
                        headers=req_h,
                        json=inv_j if inv_j is not None else None,
                        follow_redirects=False,
                        timeout=25.0,
                    )
                    hc_call_res = {
                        "content": [{"type": "text", "text": up_r.text[:32000]}],
                        "isError": up_r.status_code >= 400,
                        "statusCode": up_r.status_code,
                    }
                except Exception as exc:
                    return _err(502, f"调用上游 HTTP 接口失败：{exc}")
            hc_ms = int((time.monotonic() - t0_hc) * 1000)
            audit.record(
                actor,
                "mcp_probe",
                f"http-compile:{item_key}",
                {"tool_count": len(hc_tools), "ms": hc_ms, "called": bool(raw_call_tool)},
            )
            return {
                "ok": True,
                "transport": "streamable-http",
                "ms": hc_ms,
                "tools": hc_tools,
                "tool_count": len(hc_tools),
                "resources": [],
                "prompts": [],
                "server_info": {"name": hc_title, "version": "1.0.0"},
                **({"call_result": hc_call_res} if hc_call_res is not None else {}),
            }

        # 平台内部 OpenAPI 编译生成的 MCP（open-svc-<id>）走进程内免自环调试，既避免单进程互锁也能直测 tools/list 与 tools/call
        parsed_u = urllib.parse.urlparse(url) if url else urllib.parse.urlparse("")
        m_open_mcp = re.search(r"/api/open/v1/([a-z0-9][a-z0-9_-]*)/mcp/?$", (parsed_u.path or "").lower())
        internal_sid = ""
        if item_key.startswith("open-svc-") and (not url or m_open_mcp or (parsed_u.hostname or "").lower() in ("127.0.0.1", "localhost", "platform")):
            internal_sid = (m_open_mcp.group(1) if m_open_mcp else str(prev_spec.get("service_id") or item_key.removeprefix("open-svc-"))).strip().lower()
        elif m_open_mcp and (parsed_u.hostname or "").lower() in ("", "127.0.0.1", "localhost", "platform"):
            internal_sid = m_open_mcp.group(1).strip().lower()

        if internal_sid:
            debug_fn = getattr(request.app.state, "open_gateway_debug_mcp", None)
            if callable(debug_fn):
                res_obj = await debug_fn(
                    internal_sid,
                    actor=actor,
                    call_tool=raw_call_tool,
                    read_resource=raw_read_res,
                    get_prompt=raw_get_prompt,
                )
                if res_obj is not None:
                    audit.record(
                        actor,
                        "mcp_probe",
                        f"open-svc:{internal_sid}",
                        {"tool_count": res_obj.get("tool_count", 0), "ms": res_obj.get("ms", 0), "called": bool(raw_call_tool)},
                    )
                    return res_obj

        ok_url, err_code, url_reason = _validate_mcp_connector_url(url, egress)
        if not ok_url:
            return _err(err_code, url_reason)

        prev_headers = prev_mcp.get("headers") if isinstance(prev_mcp.get("headers"), dict) else {}
        merged_headers = (
            _merge_mcp_headers(body.get("headers"), prev_headers)
            if "headers" in body
            else dict(prev_headers)
        )
        try:
            res_obj = await probe_mcp_http(
                url=url,
                headers=_strip_internal_identity_headers(merged_headers),
                transport=transport,
                call_tool=raw_call_tool,
                read_resource=raw_read_res,
                get_prompt=raw_get_prompt,
                url_validator=lambda target_u: _validate_mcp_connector_url(target_u, egress),
                timeout_sec=25.0,
            )
        except PermissionError as exc:
            return _err(400, str(exc))
        except ValueError as exc:
            return _err(400, str(exc))
        except (ConnectionError, TimeoutError, httpx.HTTPError) as exc:
            return _err(502, f"连接远程 MCP 服务失败：{exc}")

        audit.record(
            actor,
            "mcp_probe",
            url[:120],
            {
                "transport": transport,
                "tool_count": res_obj.get("tool_count", 0),
                "ms": res_obj.get("ms", 0),
                "called": bool(raw_call_tool),
            },
        )
        return res_obj

    def _guardian_ctx() -> tuple[str, str]:
        g_url = (
            os.environ.get("DSH_GUARDIAN_URL")
            or os.environ.get("DSH_RUNNER_URL")
            or "http://hub:8091"
        ).rstrip("/")
        pf_tok = service_token or os.environ.get("DSH_PLATFORM_API_TOKEN", "")
        return g_url, pf_tok

    def _fetch_managed_apps_status() -> dict[str, dict]:
        g_url, pf_tok = _guardian_ctx()
        if not g_url or not pf_tok:
            return {}
        try:
            r = httpx.get(
                f"{g_url}/apps/status",
                headers={"Authorization": f"Bearer {pf_tok}"},
                timeout=2.0,
            )
            if r.status_code == 200:
                data = r.json()
                if isinstance(data, dict) and isinstance(data.get("apps"), dict):
                    apps_out = {}
                    for k, v in data["apps"].items():
                        if isinstance(v, dict):
                            apps_out[k] = {
                                **v,
                                **({"started_at": _fmt_shanghai_time(v.get("started_at"))} if v.get("started_at") else {}),
                            }
                    return apps_out
        except Exception:
            pass
        return {}

    def admin_list_catalog(request: Request):
        _, err = _admin(request)
        if err:
            return err
        cat = (request.query_params.get("category") or "").strip()
        rows = [_mask_catalog_item_for_browser(r) for r in catalog.list_all(category=cat)]
        counts = catalog.enabled_user_counts()
        ext_svc_names = {
            str(s.get("name") or "").strip().lower()
            for s in services.list()
            if s.get("name") and not is_managed_app_url(s.get("url"))
        }
        has_managed = any(
            ((r.get("spec") or {}).get("managedService") or "") not in ("", *ext_svc_names)
            for r in rows
        )
        rt_map = _fetch_managed_apps_status() if has_managed else {}
        for r in rows:
            r["installed_users"] = counts.get(r["item"], 0)
            r["versions"] = [{"version": r["version"], "source": {"type": "npm", "registry": _registry()}}]
            r["mine"] = False
            msvc = (r.get("spec") or {}).get("managedService")
            if msvc and msvc not in ext_svc_names:
                r["managed_runtime"] = rt_map.get(msvc) or {}
        return {"items": rows}

    async def admin_managed_app_logs(service_name: str, request: Request):
        """管理员在 /ops「运营管控 → 能力目录与上架审批」实时查看全栈一体包后端容器运行状态、探活延迟与最近日志。"""
        _, err = _admin(request)
        if err:
            return err
        svc = str(service_name or "").strip().lower()
        if not _MANAGED_SVC_RE.match(svc) or svc in _RESERVED_MANAGED_SVCS:
            return _err(400, f"非法或受保护的托管服务标识: {svc}")
        try:
            tail = max(20, min(int(request.query_params.get("tail", "150") or 150), 500))
        except ValueError:
            tail = 150

        g_url, pf_tok = _guardian_ctx()
        try:
            async with httpx.AsyncClient(timeout=8.0) as gcli:
                gr = await gcli.get(
                    f"{g_url}/apps/logs",
                    params={"service_name": svc, "tail": str(tail)},
                    headers={"Authorization": f"Bearer {pf_tok}"},
                )
        except httpx.HTTPError as exc:
            return _err(502, f"连接容器守护服务失败: {exc}")

        if gr.status_code == 404:
            return _err(404, f"托管容器 dsh-app-{svc} 当前不存在或已下架清理")
        if gr.status_code != 200:
            detail = gr.json().get("error") if gr.headers.get("content-type", "").startswith("application/json") else gr.text[:200]
            return _err(502, f"获取容器运行日志失败: {detail}")

        gdata = gr.json() if isinstance(gr.json(), dict) else {}
        raw_logs = scrub_secrets(str(gdata.get("logs") or ""))
        svc_row = services.get(svc)
        health_ok = None
        health_ms = None
        health_status = None
        if svc_row and svc_row.get("url"):
            import time as _time

            probe_url = svc_row["url"].rstrip("/") + (svc_row.get("healthz") or "/healthz")
            t0 = _time.monotonic()
            try:
                async with httpx.AsyncClient(timeout=3.0) as hcli:
                    hr = await hcli.get(probe_url)
                health_ms = int((_time.monotonic() - t0) * 1000)
                health_status = hr.status_code
                health_ok = hr.status_code < 500
            except httpx.HTTPError:
                health_ms = int((_time.monotonic() - t0) * 1000)
                health_ok = False

        return {
            "ok": True,
            "service_name": svc,
            "container": gdata.get("container") or f"dsh-app-{svc}",
            "status": gdata.get("status") or "running",
            "running": bool(gdata.get("running", True)),
            "started_at": _fmt_shanghai_time(gdata.get("started_at")),
            "restart_count": int(gdata.get("restart_count") or 0),
            "image": gdata.get("image") or "",
            "mem_limit_mb": gdata.get("mem_limit_mb") or 512,
            "gateway_prefix": f"/services/platform/apps/{svc}",
            "health_ok": health_ok,
            "health_ms": health_ms,
            "health_status": health_status,
            "logs": raw_logs,
        }

    async def _remove_managed_container_only(svc_name: str) -> None:
        if not svc_name:
            return
        g_url, pf_tok = _guardian_ctx()
        try:
            async with httpx.AsyncClient(timeout=15.0) as gcli:
                await gcli.post(
                    f"{g_url}/apps/remove",
                    headers={"Authorization": f"Bearer {pf_tok}"},
                    json={"service_name": svc_name},
                )
        except Exception:
            pass

    async def _cleanup_managed_service(svc_name: str) -> None:
        if not svc_name:
            return
        cur_svc = services.get(svc_name)
        if cur_svc and is_managed_app_url(cur_svc.get("url")):
            services.revoke(svc_name)
        await _remove_managed_container_only(svc_name)
        gw_base = (gateway_url_fn() if callable(gateway_url_fn) else os.environ.get("DSH_MODEL_GATEWAY_URL", "")).rstrip("/")
        if gw_base and master_key:
            try:
                async with httpx.AsyncClient(timeout=6.0) as kcli:
                    await kcli.post(
                        f"{gw_base.removesuffix('/v1')}/key/delete",
                        headers={"Authorization": f"Bearer {master_key}"},
                        json={"key_aliases": [f"dsh-app-{svc_name}"]},
                    )
            except Exception:
                pass

    async def _publish_tgz_bytes(
        *,
        actor: str,
        data: bytes,
        q_cat: str = "",
        q_vis: str | None = None,
        q_users: str | None = None,
        q_def: str | None = None,
        deploy_mode: str = "",
        force_managed: bool = False,
        skip_backend: bool = False,
    ):
        if not data or len(data) > _TGZ_MAX:
            return _err(400, "bad size")
        try:
            manifest = extract_tgz_manifest(data)
            pkg = manifest["name"]
            version = manifest["version"]
        except Exception:
            return _err(400, "bad tarball")
        if not isinstance(pkg, str) or not _PKG_NAME_RE.match(pkg):
            return _err(400, "bad name")
        dsh = manifest.get("dsh") if isinstance(manifest.get("dsh"), dict) else {}
        kind = str(dsh.get("kind") or "plugin").strip()
        if kind != "plugin":
            return _err(
                400,
                f".tgz 制品仅支持原生 DSH 插件或业务应用（dsh.kind='plugin'，当前为 '{kind}'）；"
                "技能请通过 .md/.zip 上传，MCP 请通过连接器配置登记，数字员工请在线组装或在 cordis.patch.yml 中声明原生 @deepseek-ai/dsh-agent-preset",
            )
        if "digitalEmployee" in dsh:
            return _err(
                400,
                "已下线私有字段 dsh.digitalEmployee：请改为在包内 cordis.patch.yml 中声明标准 @deepseek-ai/dsh-agent-preset，平台将自动提取合入数字员工目录",
            )

        existing_cat = catalog.get_item(pkg)
        q_cat = str(q_cat or "").strip().lower()
        try:
            frontend_data, service_tar, be_cfg = split_tgz_frontend_and_service(data, pkg, dsh)
        except ValueError as exc:
            return _err(400, str(exc))

        _skeleton_plugins = _RESERVED_SYSTEM_PLUGIN_NAMES
        is_business_app = (
            dsh.get("appKind") == "business-app"
            or q_cat == "app"
            or dsh.get("category") == "app"
            or service_tar is not None
            or (existing_cat and existing_cat.get("category") == "app")
            or (
                pkg.startswith("dsh-web-")
                and pkg not in _skeleton_plugins
                and q_cat != "plugin"
                and dsh.get("category") != "plugin"
            )
        )
        category = "app" if is_business_app else "plugin"

        managed_svc_name = ""
        bound_svc_name = ""
        prev_external_svc: dict | None = None
        created_new_managed_svc = False
        if service_tar is not None:
            svc_name = be_cfg["service_name"]
            bound_svc_name = svc_name
            be_port = be_cfg["port"]
            be_healthz = be_cfg["healthz"]
            target_url = f"http://dsh-app-{svc_name}:{be_port}"
            mkt_pre = dsh.get("market") if isinstance(dsh.get("market"), dict) else {}
            svc_title = str(mkt_pre.get("title") or dsh.get("title") or pkg).strip()

            force_managed = bool(force_managed or deploy_mode == "managed")
            skip_backend = bool(skip_backend or deploy_mode in ("external", "frontend"))

            existing_svc = services.get(svc_name)
            has_external_mode_b = bool(
                existing_svc
                and existing_svc.get("url")
                and not is_managed_app_url(existing_svc.get("url"))
            )
            if (
                not has_external_mode_b
                and not force_managed
                and existing_svc
                and is_managed_app_url(existing_svc.get("url"))
            ):
                # 自愈：若历史记录被误写为未运行的 dsh-app-<svc>，而独立 Mode B 容器 http://<svc>:<port> 在线健康，自动恢复为 Mode B
                managed_alive = False
                standalone_url = f"http://{svc_name}:{be_port}"
                standalone_alive = False
                try:
                    async with httpx.AsyncClient(timeout=2.0) as _pcli:
                        try:
                            _mr = await _pcli.get(f"{existing_svc['url'].rstrip('/')}{be_healthz}")
                            managed_alive = _mr.status_code < 500
                        except httpx.HTTPError:
                            managed_alive = False
                        if not managed_alive:
                            try:
                                _sr = await _pcli.get(f"{standalone_url}{be_healthz}")
                                standalone_alive = _sr.status_code == 200
                            except httpx.HTTPError:
                                standalone_alive = False
                except Exception:
                    pass
                if not managed_alive and standalone_alive:
                    existing_svc = services.upsert(
                        actor,
                        svc_name,
                        standalone_url,
                        healthz=be_healthz,
                        title=svc_title,
                        token=existing_svc["token"],
                    )
                    has_external_mode_b = True

            if skip_backend or (has_external_mode_b and not force_managed):
                # 外部独立服务（Mode B，如 http://supervision:8000）已注册激活或显式仅发布前端目录元数据时：
                # 绝不覆盖 platform_services 的 URL 与 token，也不拉起竞争的 dsh-app-* 容器。
                if has_external_mode_b and existing_svc and not existing_svc.get("title") and svc_title:
                    services.upsert(
                        actor,
                        svc_name,
                        existing_svc["url"],
                        healthz=existing_svc.get("healthz") or "/healthz",
                        title=svc_title,
                        token=existing_svc["token"],
                    )
            else:
                managed_svc_name = svc_name
                if has_external_mode_b and existing_svc:
                    prev_external_svc = dict(existing_svc)
                created_new_managed_svc = existing_svc is None
                svc_tok = (
                    existing_svc["token"]
                    if (existing_svc and is_managed_app_url(existing_svc.get("url")))
                    else ("dsh-svc-" + secrets.token_hex(24))
                )

                pf_internal = get_platform_internal_url()
                pub_orig = os.environ.get("DSH_PUBLIC_ORIGIN", "").strip().rstrip("/")
                guardian_url, pf_tok = _guardian_ctx()
                if not guardian_url or not pf_tok:
                    return _err(503, "容器编排守护服务或平台令牌未配置")
                try:
                    app_db_url = ensure_managed_app_database(catalog.engine, managed_svc_name)
                except Exception as exc:
                    return _err(500, f"为全栈应用准备独立数据库失败: {exc}")
                saved_rt_cfg = _normalize_app_runtime_config(
                    ((existing_cat or {}).get("spec") or {}).get("runtime_config")
                )
                eff_default_model = (
                    saved_rt_cfg.get("default_model_tier")
                    or (default_model_fn() if callable(default_model_fn) else "dsh-default")
                )
                # 单令牌收敛：托管容器直接通过平台开放网关调用模型与公共能力，零双令牌漂移
                dep_env = {
                    **(saved_rt_cfg.get("env_overrides") or {}),
                    "DSH_PLATFORM_URL": pf_internal,
                    "DSH_SERVICE_TOKEN": svc_tok,
                    "DSH_APP_DB_URL": app_db_url,
                    "DSH_OPEN_API_URL": f"{pf_internal}/api/open/v1",
                    "DSH_DEFAULT_MODEL": eff_default_model,
                    **({"DSH_PUBLIC_ORIGIN": pub_orig} if pub_orig else {}),
                    "DSH_LLM_BASE_URL": f"{pf_internal}/api/open/v1/llm/v1",
                    "DSH_LLM_API_KEY": svc_tok,
                }
                try:
                    async with httpx.AsyncClient(timeout=90.0) as gcli:
                        gr = await gcli.post(
                            f"{guardian_url}/apps/deploy",
                            headers={"Authorization": f"Bearer {pf_tok}"},
                            json={
                                "service_name": managed_svc_name,
                                "version": version,
                                "port": be_port,
                                "service_tar_b64": base64.b64encode(service_tar).decode("ascii"),
                                "env": dep_env,
                                "mem_limit": saved_rt_cfg.get("mem_limit") or "512m",
                                "cpu_limit": saved_rt_cfg.get("cpu_limit") or 2.0,
                            },
                        )
                    if gr.status_code != 200:
                        err_detail = (gr.json().get("error") if gr.headers.get("content-type", "").startswith("application/json") else gr.text[:240])
                        return _err(502, f"部署全栈应用后端容器失败: {err_detail}")
                except httpx.HTTPError as exc:
                    return _err(502, f"连接容器编排守护服务失败: {exc}")

                if created_new_managed_svc:
                    services.upsert(
                        actor,
                        managed_svc_name,
                        target_url,
                        healthz=be_healthz,
                        title=svc_title,
                        token=svc_tok,
                    )

                healthy = False
                probe_url = f"{target_url}{be_healthz}"
                async with httpx.AsyncClient(timeout=3.0) as hcli:
                    for _ in range(40):
                        try:
                            hr = await hcli.get(probe_url)
                            if hr.status_code == 200:
                                healthy = True
                                break
                        except httpx.HTTPError:
                            pass
                        await asyncio.sleep(0.5)
                if not healthy:
                    logs_tail = ""
                    try:
                        async with httpx.AsyncClient(timeout=6.0) as gcli:
                            lr = await gcli.get(
                                f"{guardian_url}/apps/logs",
                                params={"service_name": managed_svc_name},
                                headers={"Authorization": f"Bearer {pf_tok}"},
                            )
                            if lr.status_code == 200:
                                logs_tail = str(lr.json().get("logs") or "")[-300:]
                    except Exception:
                        pass
                    if prev_external_svc is not None:
                        await _remove_managed_container_only(managed_svc_name)
                    elif created_new_managed_svc or not existing_cat:
                        await _cleanup_managed_service(managed_svc_name)
                    return _err(502, f"一体包后端服务 {probe_url} 启动自检超时。日志摘要: {logs_tail or '无输出'}")

                services.upsert(
                    actor,
                    managed_svc_name,
                    target_url,
                    healthz=be_healthz,
                    title=svc_title,
                    token=svc_tok,
                )

        async def _rollback_managed_on_publish_err() -> None:
            if not managed_svc_name:
                return
            if prev_external_svc is not None:
                services.upsert(
                    actor,
                    managed_svc_name,
                    prev_external_svc["url"],
                    healthz=prev_external_svc.get("healthz") or "/healthz",
                    title=prev_external_svc.get("title") or "",
                    token=prev_external_svc["token"],
                )
                await _remove_managed_container_only(managed_svc_name)
            elif created_new_managed_svc and not existing_cat:
                await _cleanup_managed_service(managed_svc_name)

        has_host_service = False
        explicit_host_boot = dsh.get("requiresHostBoot")
        frontend_data, manifest, has_host_service = normalize_plugin_tgz_for_intranet(
            frontend_data, manifest
        )
        if service_tar is not None and explicit_host_boot is not True:
            has_host_service = False

        try:
            native_presets = extract_native_presets_from_tgz(frontend_data, manifest)
        except Exception as exc:
            await _rollback_managed_on_publish_err()
            return _err(400, f"解析 cordis.patch.yml 随包预设失败: {exc}")

        reg = _registry()
        tarball_sha256 = hashlib.sha256(frontend_data).hexdigest()
        ok, status_msg = publish_tgz_to_registry(frontend_data, manifest, reg)
        if not ok:
            await _rollback_managed_on_publish_err()
            code = 409 if "已在源上且内容不同" in status_msg else 502
            return _err(code, status_msg)

        mkt = dsh.get("market") if isinstance(dsh.get("market"), dict) else {}
        title = str(mkt.get("title") or dsh.get("title") or pkg).strip()
        desc = str(
            mkt.get("description") or mkt.get("summary") or manifest.get("description") or ""
        ).strip()

        norm_q_vis = None
        if q_vis:
            try:
                norm_q_vis = normalize_visibility_mode(q_vis)
            except ValueError as exc:
                return _err(400, str(exc))
        prev_spec = dict((existing_cat or {}).get("spec") or {})
        for _tgz_key in (
            "digitalEmployee",
            "nativePresets",
            "hasHostService",
            "requiresHostBoot",
            "market",
            "appKind",
            "serviceName",
            "managedService",
            "managedGatewayPrefix",
            "tarballSha256",
            "mcp",
            "preset",
            "skill_md",
            "files",
        ):
            prev_spec.pop(_tgz_key, None)
        spec_payload = {
            **prev_spec,
            "version": version,
            "registry": reg,
            "tarballSha256": tarball_sha256,
            **({"appKind": dsh.get("appKind")} if dsh.get("appKind") else {}),
            **({"hasHostService": True} if has_host_service else {}),
            **({"requiresHostBoot": True} if explicit_host_boot is True else {}),
            **({"nativePresets": native_presets} if native_presets else {}),
            **({"market": mkt} if mkt else {}),
            **({"serviceName": bound_svc_name} if bound_svc_name else {}),
            **(
                {
                    "managedService": managed_svc_name,
                    "managedGatewayPrefix": f"/services/platform/apps/{managed_svc_name}",
                }
                if managed_svc_name
                else {}
            ),
        }
        saved = catalog.upsert_item(
            actor,
            item=pkg,
            category=category,
            kind=kind,
            title=title,
            description=desc,
            version=version,
            visibility_mode=norm_q_vis,
            usernames=q_users.split(",") if q_users is not None else None,
            default_enabled=(q_def.lower() in ("1", "true", "yes")) if q_def is not None else None,
            spec=spec_payload,
            source="admin",
            replace_spec=True,
        )

        # 将包内 cordis.patch.yml 声明的原生 @deepseek-ai/dsh-agent-preset 自动同步合入唯一【数字员工】表
        active_preset_item_ids: set[str] = set()
        for np in native_presets:
            pid = str(np.get("presetId") or "").strip()
            if not pid:
                continue
            p_item_id = f"preset-{pid}"
            active_preset_item_ids.add(p_item_id)
            prev_p = catalog.get_item(p_item_id)
            prev_p_spec = dict((prev_p or {}).get("spec") or {})
            merged_p_spec = {
                **{
                    k: prev_p_spec[k]
                    for k in ("avatar", "avatarChar")
                    if k in prev_p_spec and prev_p_spec[k]
                },
                **np,
                **{
                    k: prev_p_spec[k]
                    for k in ("welcomePrompt", "starterPrompts", "roleTitle", "order")
                    if k in prev_p_spec and prev_p_spec[k]
                },
                "presetId": pid,
                "nativePreset": True,
                "sourceApp": pkg,
                "title": (prev_p or {}).get("title") or np.get("title") or pid,
            }
            catalog.upsert_item(
                actor,
                item=p_item_id,
                category="preset",
                kind="preset",
                title=merged_p_spec["title"],
                description=(prev_p or {}).get("description") or np.get("description") or desc,
                version=version,
                visibility_mode=(
                    saved["visibility_mode"]
                    if (q_vis is not None or prev_p is None)
                    else prev_p.get("visibility_mode")
                ),
                usernames=(
                    saved["usernames"]
                    if (q_users is not None or prev_p is None)
                    else prev_p.get("usernames")
                ),
                default_enabled=bool((prev_p or {}).get("default_enabled", True)),
                spec=merged_p_spec,
                source="app_bundle",
                replace_spec=True,
            )
        for stale_p in catalog.list_all(category="preset"):
            if stale_p.get("source") == "app_bundle" and (stale_p.get("spec") or {}).get("sourceApp") == pkg:
                if stale_p["item"] not in active_preset_item_ids:
                    catalog.remove_item(stale_p["item"])

        audit.record(
            actor,
            "plugin_publish",
            f"{pkg}@{version}",
            {
                "kind": kind,
                "category": category,
                "bytes": len(data),
                "native_presets": [np["presetId"] for np in native_presets],
            },
        )
        return {
            "ok": True,
            "name": pkg,
            "version": version,
            "kind": kind,
            "category": category,
            "item": _mask_catalog_item_for_browser(saved),
        }

    async def admin_publish_tgz(request: Request):
        """上传 .tgz 上架至能力目录（跨仓标准接线 POST /api/admin/catalog，兼容裸字节流与 multipart/form-data file 字段）。"""
        actor, err = _admin(request)
        if err:
            return err
        ctype = (request.headers.get("content-type") or "").lower()
        if "multipart/form-data" in ctype:
            _, data, uerr = await _read_preflight_upload(request)
            if uerr is not None:
                return uerr
        else:
            data = await request.body()
        deploy_mode = (request.query_params.get("deploy_mode") or "").strip().lower()
        force_managed = (request.query_params.get("force_managed") or "").strip().lower() in ("1", "true", "yes")
        skip_backend = (request.query_params.get("skip_backend") or "").strip().lower() in ("1", "true", "yes")
        return await _publish_tgz_bytes(
            actor=actor,
            data=data,
            q_cat=(request.query_params.get("category") or "").strip().lower(),
            q_vis=request.query_params.get("visibility_mode"),
            q_users=request.query_params.get("usernames"),
            q_def=request.query_params.get("default_enabled"),
            deploy_mode=deploy_mode,
            force_managed=force_managed,
            skip_backend=skip_backend,
        )

    def _resolve_media_root():
        from pathlib import Path as _Path

        configured = (os.environ.get("DSH_CATALOG_MEDIA_DIR") or "").strip()
        if configured:
            p = _Path(configured)
            try:
                p.mkdir(parents=True, exist_ok=True)
                return p.resolve()
            except OSError:
                pass
        default_dir = _Path("/var/lib/dsh-catalog-media")
        try:
            default_dir.mkdir(parents=True, exist_ok=True)
            return default_dir.resolve()
        except OSError:
            fallback = _Path(tempfile.gettempdir()) / "dsh-catalog-media"
            fallback.mkdir(parents=True, exist_ok=True)
            return fallback.resolve()

    _MEDIA_EXT_RULES = {
        "video": ({".mp4", ".webm"}, 200 * 1024 * 1024),
        "manual": ({".pdf", ".docx", ".pptx", ".md"}, 50 * 1024 * 1024),
        "screenshot": ({".png", ".jpg", ".jpeg", ".webp", ".gif"}, 20 * 1024 * 1024),
    }

    async def admin_upload_catalog_media(item: str, request: Request):
        """上传能力目录旁路展陈媒体（演示视频 / 操作手册 / 界面截图），落入 dsh-catalog-media 卷。"""
        from pathlib import Path as _Path

        actor, err = _admin(request)
        if err:
            return err
        item_key = urllib.parse.unquote(item).strip()
        cur = catalog.get_item(item_key)
        if not cur:
            return _err(404, "能力目录条目不存在")

        ctype = (request.headers.get("content-type") or "").lower()
        if "multipart/form-data" not in ctype:
            return _err(400, "请通过 multipart/form-data 上传媒体文件")
        form = await request.form()
        kind = str(form.get("kind") or request.query_params.get("kind") or "").strip().lower()
        if kind not in _MEDIA_EXT_RULES:
            return _err(400, "媒体类型 kind 仅支持 video（视频）、manual（手册）或 screenshot（截图）")
        up = form.get("file")
        if up is None or not hasattr(up, "read"):
            return _err(400, "缺少上传文件字段 file")
        orig_name = str(getattr(up, "filename", "") or "media.bin").strip()
        ext = _Path(orig_name).suffix.lower()
        allowed_exts, max_bytes = _MEDIA_EXT_RULES[kind]
        if ext not in allowed_exts:
            return _err(400, f"{kind} 不支持 {ext or '无后缀'} 格式（允许：{', '.join(sorted(allowed_exts))}）")

        raw = await up.read(max_bytes + 1)
        if not raw:
            return _err(400, "上传的媒体文件为空")
        if len(raw) > max_bytes:
            return _err(413, f"媒体文件体积超出上限（最大 {max_bytes // (1024 * 1024)}MB）")

        safe_dir_name = _safe_catalog_media_dir_name(item_key)
        digest = hashlib.sha256(raw).hexdigest()[:12]
        out_fname = f"{kind}-{digest}{ext}"
        media_root = _resolve_media_root()
        target_dir = (media_root / safe_dir_name).resolve()
        if not target_dir.is_relative_to(media_root):
            return _err(400, "非法的媒体存储路径")
        target_dir.mkdir(parents=True, exist_ok=True)
        target_file = target_dir / out_fname
        tmp_file = target_dir / f".tmp-{secrets.token_hex(4)}-{out_fname}"
        tmp_file.write_bytes(raw)
        os.replace(tmp_file, target_file)

        rel_url = f"/services/platform/api/catalog-media/{safe_dir_name}/{out_fname}"
        upd_kwargs: dict = {"actor": actor}
        if kind == "video":
            upd_kwargs["demo_video_url"] = rel_url
        elif kind == "manual":
            upd_kwargs["manual_url"] = rel_url
        else:
            replace_shots = str(form.get("replace") or "").lower() in ("1", "true", "yes")
            cur_shots = [] if replace_shots else list(cur.get("screenshots") or [])
            if rel_url not in cur_shots:
                cur_shots.append(rel_url)
            upd_kwargs["screenshots"] = cur_shots[:10]

        updated = catalog.update_acl(item_key, **upd_kwargs)
        audit.record(
            actor,
            "catalog_media_upload",
            item_key,
            {"kind": kind, "bytes": len(raw), "url": rel_url},
        )
        return {
            "ok": True,
            "kind": kind,
            "url": rel_url,
            "bytes": len(raw),
            "item": _mask_catalog_item_for_browser(updated) if updated else None,
        }

    def get_catalog_media(media_path: str, request: Request):
        """读取能力目录旁路展陈媒体，原生支持 HTTP 206 Partial Content（Range 流式分块响应）。"""
        from pathlib import Path as _Path

        uname, _src = identify(request)
        if not uname and not _is_service_token(request):
            return _err(401, "login required")
        clean_rel = str(media_path or "").strip().lstrip("/")
        segs = [s.lower() for s in clean_rel.split("/") if s]
        if (
            not clean_rel
            or "\x00" in clean_rel
            or "\\" in clean_rel
            or ".." in segs
            or "workshop-bundles" in segs
        ):
            return _err(400, "非法的媒体路径")
        allowed_media_exts = {ext for exts, _ in _MEDIA_EXT_RULES.values() for ext in exts}
        if clean_rel.startswith("builtin/"):
            base_root = _bundled_showcase_root()
            rel_sub = clean_rel[len("builtin/"):].lstrip("/")
            raw_target = base_root / rel_sub
        else:
            base_root = _resolve_media_root()
            rel_sub = clean_rel
            raw_target = base_root / rel_sub
        # 在 resolve() 前逐段核验软链，杜绝目录内软链逃逸
        cur_walk = base_root
        has_symlink = False
        for seg in [p for p in rel_sub.split("/") if p]:
            cur_walk = cur_walk / seg
            if cur_walk.is_symlink():
                has_symlink = True
                break
        target = raw_target.resolve()
        if (
            has_symlink
            or not target.is_relative_to(base_root)
            or not target.is_file()
            or target.suffix.lower() not in allowed_media_exts
        ):
            return _err(404, "媒体资源不存在")

        file_size = target.stat().st_size
        ext = target.suffix.lower()
        mime_map = {
            ".mp4": "video/mp4",
            ".webm": "video/webm",
            ".pdf": "application/pdf",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".gif": "image/gif",
            ".md": "text/markdown; charset=utf-8",
        }
        content_type = mime_map.get(ext) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"

        def _iter_file_slice(path_obj: _Path, offset: int, length: int):
            chunk_sz = 64 * 1024
            remaining = length
            with path_obj.open("rb") as fh:
                fh.seek(offset)
                while remaining > 0:
                    data = fh.read(min(chunk_sz, remaining))
                    if not data:
                        break
                    remaining -= len(data)
                    yield data

        range_hdr = (request.headers.get("range") or "").strip()
        base_headers = {
            "Accept-Ranges": "bytes",
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        }
        if request.method.upper() == "HEAD" and not range_hdr:
            return Response(
                content=b"",
                status_code=200,
                media_type=content_type,
                headers={**base_headers, "Content-Length": str(file_size)},
            )

        if range_hdr:
            m = re.match(r"^bytes=(\d*)-(\d*)$", range_hdr, flags=re.IGNORECASE)
            if not m or (not m.group(1) and not m.group(2)) or file_size == 0:
                return Response(
                    content=b"",
                    status_code=416,
                    headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"},
                )
            s_str, e_str = m.group(1), m.group(2)
            if s_str:
                start = int(s_str)
                end = int(e_str) if e_str else (file_size - 1)
            else:
                suffix_len = int(e_str)
                if suffix_len <= 0:
                    return Response(
                        content=b"",
                        status_code=416,
                        headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"},
                    )
                start = max(0, file_size - suffix_len)
                end = file_size - 1
            if start >= file_size or start > end:
                return Response(
                    content=b"",
                    status_code=416,
                    headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"},
                )
            end = min(end, file_size - 1)
            chunk_len = end - start + 1
            headers_206 = {
                **base_headers,
                "Content-Range": f"bytes {start}-{end}/{file_size}",
                "Content-Length": str(chunk_len),
            }
            if request.method.upper() == "HEAD":
                return Response(content=b"", status_code=206, media_type=content_type, headers=headers_206)
            return StreamingResponse(
                _iter_file_slice(target, start, chunk_len),
                status_code=206,
                media_type=content_type,
                headers=headers_206,
            )

        return StreamingResponse(
            _iter_file_slice(target, 0, file_size),
            status_code=200,
            media_type=content_type,
            headers={**base_headers, "Content-Length": str(file_size)},
        )

    def _find_managed_app_catalog_row(clean_svc: str) -> dict | None:
        for row in catalog.list_all(category="app"):
            sp = row.get("spec") or {}
            be_meta = sp.get("backend") if isinstance(sp.get("backend"), dict) else {}
            if (
                sp.get("managedService") == clean_svc
                or sp.get("serviceName") == clean_svc
                or be_meta.get("serviceName") == clean_svc
                or row["item"] in (clean_svc, f"dsh-web-{clean_svc}")
            ):
                return row
        return None

    def admin_get_app_runtime_config(service_name: str, request: Request):
        """读取全栈托管业务应用（Mode A dsh-app-<svc>）在线运行参数配置（单向掩码敏感环境变量）。"""
        _, err = _admin(request)
        if err:
            return err
        svc = str(service_name or "").strip().lower()
        if not _MANAGED_SVC_RE.match(svc) or svc in _RESERVED_MANAGED_SVCS:
            return _err(400, f"非法或受保护的托管服务标识: {svc}")
        app_row = _find_managed_app_catalog_row(svc)
        if not app_row:
            return _err(404, f"未在能力目录找到托管业务应用: {svc}")
        raw_rt = ((app_row.get("spec") or {}).get("runtime_config"))
        norm_rt = _normalize_app_runtime_config(raw_rt)
        masked_rt = _mask_runtime_config_for_browser(norm_rt)
        rt_status = _fetch_managed_apps_status().get(svc) or {}
        return {
            "ok": True,
            "service_name": svc,
            "item": app_row["item"],
            "title": app_row["title"],
            "runtime_config": masked_rt,
            "managed_runtime": rt_status,
            "platform_default_model": (default_model_fn() if callable(default_model_fn) else "dsh-default"),
        }

    async def admin_put_app_runtime_config(service_name: str, request: Request):
        """在线保存并 <1s 秒级热重载全栈托管业务应用（Mode A dsh-app-<svc>）运行环境变量、默认模型档位与 CPU/内存配额。"""
        actor, err = _admin(request)
        if err:
            return err
        svc = str(service_name or "").strip().lower()
        if not _MANAGED_SVC_RE.match(svc) or svc in _RESERVED_MANAGED_SVCS:
            return _err(400, f"非法或受保护的托管服务标识: {svc}")
        app_row = _find_managed_app_catalog_row(svc)
        if not app_row:
            return _err(404, f"未在能力目录找到托管业务应用: {svc}")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")

        prev_spec = dict(app_row.get("spec") or {})
        prev_rt = prev_spec.get("runtime_config") if isinstance(prev_spec.get("runtime_config"), dict) else {}
        try:
            next_rt = _normalize_app_runtime_config(body, prev_rt)
        except ValueError as exc:
            return _err(400, str(exc))

        eff_model = next_rt.get("default_model_tier") or (
            default_model_fn() if callable(default_model_fn) else "dsh-default"
        )
        svc_row = services.get(svc)
        pf_internal = get_platform_internal_url()
        dep_env = {
            **(next_rt.get("env_overrides") or {}),
            "DSH_DEFAULT_MODEL": eff_model,
            "DSH_OPEN_API_URL": f"{pf_internal}/api/open/v1",
            "DSH_LLM_BASE_URL": f"{pf_internal}/api/open/v1/llm/v1",
            **({"DSH_LLM_API_KEY": str(svc_row["token"])} if svc_row and svc_row.get("token") else {}),
        }
        is_managed_active = bool(svc_row and is_managed_app_url(svc_row.get("url")))
        reconfigured_container = False
        health_ok = None
        if is_managed_active:
            g_url, pf_tok = _guardian_ctx()
            parsed_svc_url = urllib.parse.urlparse(svc_row.get("url") or "")
            be_port = parsed_svc_url.port or 8000
            try:
                async with httpx.AsyncClient(timeout=20.0) as gcli:
                    gr = await gcli.post(
                        f"{g_url}/apps/reconfigure",
                        headers={"Authorization": f"Bearer {pf_tok}"},
                        json={
                            "service_name": svc,
                            "version": app_row.get("version") or "latest",
                            "port": be_port,
                            "env": dep_env,
                            "mem_limit": next_rt["mem_limit"],
                            "cpu_limit": next_rt["cpu_limit"],
                            "replace_user_env": True,
                        },
                    )
            except httpx.HTTPError as exc:
                return _err(502, f"连接容器守护服务热重载失败: {exc}")
            if gr.status_code != 200:
                detail = (
                    gr.json().get("error")
                    if gr.headers.get("content-type", "").startswith("application/json")
                    else gr.text[:240]
                )
                return _err(gr.status_code if gr.status_code in (400, 404) else 502, f"热重载托管应用失败: {detail}")
            reconfigured_container = True
            probe_url = svc_row["url"].rstrip("/") + (svc_row.get("healthz") or "/healthz")
            health_ok = False
            async with httpx.AsyncClient(timeout=2.5) as hcli:
                for _ in range(16):
                    try:
                        hr = await hcli.get(probe_url)
                        if hr.status_code < 500:
                            health_ok = True
                            break
                    except httpx.HTTPError:
                        pass
                    await asyncio.sleep(0.25)

        prev_spec["runtime_config"] = next_rt
        saved_row = catalog.upsert_item(
            actor,
            item=app_row["item"],
            category=app_row["category"],
            kind=app_row["kind"],
            title=app_row["title"],
            description=app_row["description"],
            version=app_row["version"],
            visibility_mode=app_row["visibility_mode"],
            usernames=app_row["usernames"],
            default_enabled=app_row["default_enabled"],
            spec=prev_spec,
            source=app_row.get("source") or "admin",
            replace_spec=True,
        )
        audit.record(
            actor,
            "app_runtime_config_update",
            svc,
            {
                "item": app_row["item"],
                "default_model_tier": next_rt["default_model_tier"] or "(follow_default)",
                "mem_limit": next_rt["mem_limit"],
                "cpu_limit": next_rt["cpu_limit"],
                "env_keys": sorted((next_rt.get("env_overrides") or {}).keys()),
                "reconfigured_container": reconfigured_container,
            },
        )
        return {
            "ok": True,
            "service_name": svc,
            "reconfigured_container": reconfigured_container,
            "health_ok": health_ok,
            "runtime_config": _mask_runtime_config_for_browser(next_rt),
            "item": _mask_catalog_item_for_browser(saved_row),
        }

    async def admin_patch_catalog(item: str, request: Request):
        actor, err = _admin(request)
        if err:
            return err
        item = urllib.parse.unquote(item).strip()
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")
        if item in CORE_FOUNDATION_CATALOG_IDS:
            if "default_enabled" in body and not bool(body.get("default_enabled")):
                return _err(400, "系统核心底座能力常驻开启，不可取消默认启用")
            if "visibility_mode" in body and str(body.get("visibility_mode")).strip().lower() not in ("public", "all"):
                return _err(400, "系统核心底座能力须保持全员公开可见")
        try:
            updated = catalog.update_acl(
                item,
                actor=actor,
                visibility_mode=body.get("visibility_mode") if "visibility_mode" in body else None,
                usernames=body.get("usernames") if "usernames" in body else None,
                default_enabled=body.get("default_enabled") if "default_enabled" in body else None,
                title=body.get("title"),
                description=body.get("description"),
                demo_video_url=body.get("demo_video_url") if "demo_video_url" in body else None,
                manual_url=body.get("manual_url") if "manual_url" in body else None,
                screenshots=body.get("screenshots") if "screenshots" in body else None,
                owner_dept=body.get("owner_dept") if "owner_dept" in body else None,
                owner_contact=body.get("owner_contact") if "owner_contact" in body else None,
                featured=body.get("featured") if "featured" in body else None,
                ptc_enabled=body.get("ptc_enabled") if "ptc_enabled" in body else None,
                required_services=body.get("required_services") if "required_services" in body else None,
            )
        except ValueError as exc:
            return _err(400, str(exc))
        if not updated:
            return _err(404, "not found")
        if updated.get("category") == "app" and ("visibility_mode" in body or "usernames" in body):
            for child_p in catalog.list_all(category="preset"):
                if child_p.get("source") == "app_bundle" and (child_p.get("spec") or {}).get("sourceApp") == item:
                    catalog.update_acl(
                        child_p["item"],
                        actor=actor,
                        visibility_mode=updated["visibility_mode"],
                        usernames=updated["usernames"],
                    )
        audit.record(
            actor,
            "catalog_acl_update",
            item,
            {
                "visibility_mode": updated["visibility_mode"],
                "default_enabled": updated["default_enabled"],
                "user_count": len(updated["usernames"]),
                "featured": bool(updated["featured"]),
            },
        )
        return {"ok": True, "item": _mask_catalog_item_for_browser(updated)}

    def _build_skill_zip_http_response(raw_slug: str, fallback_desc: str, spec: dict) -> Response:
        safe_slug = sanitize_skill_name(raw_slug)
        raw_md = str(spec.get("skill_md") or "").strip()
        skill_md = sanitize_skill_frontmatter(raw_md, safe_slug, fallback_desc or safe_slug)

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(f"{safe_slug}/SKILL.md", skill_md.encode("utf-8"))
            for f in spec.get("files") or []:
                if not isinstance(f, dict):
                    continue
                rel = str(f.get("path") or "").replace("\\", "/").strip().lstrip("./")
                if not rel or ".." in rel.split("/") or rel.lower() == "skill.md":
                    continue
                if "content_b64" in f and f.get("content_b64") is not None:
                    try:
                        raw_bytes = base64.b64decode(str(f["content_b64"]))
                    except Exception:
                        continue
                elif "content" in f and f.get("content") is not None:
                    raw_bytes = str(f["content"]).encode("utf-8")
                else:
                    continue
                zf.writestr(f"{safe_slug}/{rel}", raw_bytes)
        return Response(
            content=buf.getvalue(),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{safe_slug}.zip"'},
        )

    async def export_my_workshop_skill_zip(item_id: int, request: Request):
        """员工在个人工坊将自建技能一键导出为标准 agentskills.io `.zip` 技能包。"""
        name, _source = identify(request)
        if not name:
            return _err(401, "login required")
        ws_item = catalog.get_workshop_item(item_id)
        if not ws_item or ws_item.get("category") != "skill":
            return _err(404, "not found")
        if ws_item.get("username") != name:
            _, admin_err = _admin(request)
            if admin_err is not None:
                return _err(403, "forbidden")
        spec = ws_item.get("spec") if isinstance(ws_item.get("spec"), dict) else {}
        return _build_skill_zip_http_response(
            str(ws_item.get("slug") or f"skill-{item_id}"),
            str(ws_item.get("description") or ws_item.get("title") or ""),
            spec,
        )

    async def admin_export_skill_zip(item: str, request: Request):
        """将任意在架技能按 agentskills.io 标准导出为 <slug>/SKILL.md + 附属文件 .zip 包。"""
        actor, err = _admin(request)
        if err:
            return err
        del actor
        item = urllib.parse.unquote(item).strip()
        row = catalog.get_item(item)
        if not row:
            return _err(404, "not found")
        if row.get("category") != "skill":
            return _err(400, "仅支持对技能（skill）条目导出标准 .zip 包")
        spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
        return _build_skill_zip_http_response(
            str(row.get("item") or "skill"),
            str(row.get("description") or row.get("title") or row["item"]),
            spec,
        )

    async def admin_unpublish_catalog(name_arg: str, request: Request):
        actor, err = _admin(request)
        if err:
            return err
        name_arg = urllib.parse.unquote(name_arg).strip()
        if not _PKG_NAME_RE.match(name_arg):
            return _err(400, "bad name")
        cur = catalog.get_item(name_arg)
        if name_arg in CORE_FOUNDATION_CATALOG_IDS:
            return _err(400, "系统核心底座组件（办公助手 / Univer 套件 / 演示文稿工作台 / 平台使用帮助）不可下架")
        is_builtin_row = bool(cur and cur.get("source") == "builtin")
        reg = _registry()
        quoted = urllib.parse.quote(name_arg, safe="@/")
        doc_found = False
        if not is_builtin_row:
            try:
                doc = httpx.get(f"{reg}/{quoted}", timeout=10)
                if doc.status_code == 200:
                    doc_found = True
                    rev = doc.json().get("_rev")
                    auth_hdrs = verdaccio_auth_headers(reg)
                    dr = _httpx_request_compat("DELETE", f"{reg}/{quoted}/-rev/{rev}", headers=auth_hdrs, timeout=30)
                    if dr.status_code in (401, 403):
                        auth_hdrs = verdaccio_auth_headers(reg, force_refresh=True)
                        _httpx_request_compat("DELETE", f"{reg}/{quoted}/-rev/{rev}", headers=auth_hdrs, timeout=30)
            except httpx.HTTPError:
                pass
        if not cur and not doc_found:
            return _err(404, "not found")
        if is_builtin_row:
            catalog._mark_builtin_deleted(actor, name_arg)
        removed = catalog.remove_item(name_arg)
        if not is_builtin_row:
            invalidate_verdaccio_cache(name_arg)
        for child_p in catalog.list_all(category="preset"):
            if child_p.get("source") == "app_bundle" and (child_p.get("spec") or {}).get("sourceApp") == name_arg:
                catalog.remove_item(child_p["item"])
        managed_svc = ((removed or cur or {}).get("spec") or {}).get("managedService")
        if managed_svc:
            await _cleanup_managed_service(managed_svc)
        exposed_sid = str(((removed or cur or {}).get("spec") or {}).get("service_id") or "").strip().lower()
        if not exposed_sid and name_arg.startswith("open-svc-"):
            exposed_sid = name_arg.removeprefix("open-svc-").strip().lower()
        if exposed_sid:
            unexpose_fn = getattr(request.app.state, "open_gateway_unexpose_mcp", None)
            if callable(unexpose_fn):
                try:
                    await asyncio.to_thread(unexpose_fn, exposed_sid, actor)
                except Exception as exc:
                    logger.warning("同步关闭开放服务 %s 的 MCP 投影失败: %s", exposed_sid, exc)
        kind = removed["kind"] if removed else "plugin"
        audit.record(actor, "plugin_unpublish", name_arg, {"kind": kind, **({"managed_service": managed_svc} if managed_svc else {})})
        return {"ok": True}

    async def proxy_managed_app(service_name: str, subpath: str, request: Request):
        uname, source = identify(request)
        if not uname or source not in ("browser", "instance"):
            return _err(401, "login required")
        is_write_method = request.method.upper() not in ("GET", "HEAD", "OPTIONS")
        if source != "browser" and is_write_method:
            return _err(403, "写操作仅允许浏览器登录会话发起")
        if source == "browser" and is_write_method:
            csrf_err = verify_same_origin_write(request, os.environ.get("DSH_PUBLIC_ORIGIN", ""))
            if csrf_err is not None:
                return _err(403, csrf_err)

        clean_svc = str(service_name or "").strip().lower()
        svc_row = services.get(clean_svc)
        if not svc_row:
            return _err(404, f"业务应用服务 {clean_svc} 未注册")

        app_row = None
        for row in catalog.list_all(category="app"):
            sp = row.get("spec") or {}
            be_meta = sp.get("backend") if isinstance(sp.get("backend"), dict) else {}
            if (
                sp.get("managedService") == clean_svc
                or sp.get("serviceName") == clean_svc
                or be_meta.get("serviceName") == clean_svc
                or row["item"] in (clean_svc, f"dsh-web-{clean_svc}")
            ):
                app_row = row
                break
        if app_row is None:
            return _err(404, f"业务应用 {clean_svc} 未在能力目录上架")
        if not catalog.is_user_authorized(app_row, uname):
            return _err(403, "当前账号无权访问该业务应用，请联系管理员开通授权")

        upstream_base = svc_row["url"].rstrip("/")
        rel_path = subpath.lstrip("/")
        qs = request.url.query
        target_url = f"{upstream_base}/{rel_path}" + (f"?{qs}" if qs else "")

        _hop_headers = {
            "host", "cookie", "authorization", "content-length", "connection",
            "keep-alive", "transfer-encoding", "upgrade",
            "x-forwarded-user", "x-remote-user", "x-authenticated-user",
        }
        fwd_headers = {}
        for k, v in request.headers.items():
            kl = k.lower()
            if kl in _hop_headers or kl.startswith("x-dsh-"):
                continue
            fwd_headers[k] = v
        fwd_headers["X-DSH-User"] = uname
        fwd_headers["X-DSH-Source"] = source
        fwd_headers["X-DSH-Is-Admin"] = "1" if (source == "browser" and "platform-admin" in roles_of(uname)) else "0"
        if not is_managed_app_url(upstream_base):
            # 外部独立服务（Mode B）不采信客户端裸 X-DSH-User，仅透传已经本网关验真过的平台会话 Cookie 或实例令牌
            if source == "browser":
                sess_ck = request.cookies.get("dsh-platform-session")
                if sess_ck:
                    fwd_headers["Cookie"] = f"dsh-platform-session={sess_ck}"
            elif source == "instance":
                raw_auth = (request.headers.get("authorization") or "").strip()
                if raw_auth.lower().startswith("token "):
                    fwd_headers["Authorization"] = raw_auth
        orig_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
        if orig_host:
            fwd_headers["X-Forwarded-Host"] = orig_host
        orig_proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "http").split(",")[0].strip()
        if orig_proto:
            fwd_headers["X-Forwarded-Proto"] = orig_proto

        rt_cfg = _normalize_app_runtime_config((app_row.get("spec") or {}).get("runtime_config"))
        proxy_timeout = float(rt_cfg.get("proxy_timeout_sec") or 300)
        req_timeout = httpx.Timeout(proxy_timeout, connect=min(10.0, proxy_timeout))
        import app.open_gateway as _open_gw

        pcli = _open_gw.get_shared_async_client()

        def _rewrite_app_location(loc_val: str) -> str:
            loc = str(loc_val or "").strip()
            if not loc.startswith("/") or loc.startswith("//"):
                return loc_val
            app_prefix = f"/services/platform/apps/{clean_svc}"
            if (
                loc == app_prefix
                or loc.startswith(f"{app_prefix}/")
                or loc.startswith("/hub/")
                or loc.startswith("/services/platform/")
            ):
                return loc
            return f"{app_prefix}{loc}"

        try:
            stream_threshold = int(os.environ.get("DSH_PROXY_STREAM_THRESHOLD_BYTES") or str(4 * 1024 * 1024))
        except ValueError:
            stream_threshold = 4 * 1024 * 1024
        raw_cl = (request.headers.get("content-length") or "").strip()
        try:
            req_cl = int(raw_cl) if raw_cl else -1
        except ValueError:
            req_cl = -1
        is_chunked = "chunked" in (request.headers.get("transfer-encoding") or "").lower()
        can_stream_req = (
            hasattr(pcli, "build_request")
            and hasattr(pcli, "send")
            and is_write_method
            and (req_cl > stream_threshold or is_chunked)
        )
        req_body = request.stream() if can_stream_req else (await request.body())
        low_rel = rel_path.lower()
        is_api_sub = (
            low_rel == "api"
            or low_rel.startswith("api/")
            or "/api/" in f"/{low_rel}"
            or low_rel == "healthz"
            or "application/json" in (request.headers.get("accept") or "").lower()
        )
        is_static_sub = (
            low_rel.endswith(
                (
                    ".js", ".mjs", ".css", ".png", ".jpg", ".jpeg", ".gif",
                    ".webp", ".svg", ".ico", ".woff", ".woff2", ".ttf", ".otf", ".map",
                )
            )
            or low_rel.startswith(("assets/", "static/", "_next/", "favicon"))
        )

        if not (hasattr(pcli, "build_request") and hasattr(pcli, "send")):
            try:
                async with pcli:
                    up_resp = await pcli.request(request.method, target_url, headers=fwd_headers, content=req_body)
            except httpx.HTTPError as exc:
                return _err(502, f"业务应用后端暂不可达: {exc}")
            up_ct = (up_resp.headers.get("content-type") or "").lower()
            trimmed_body = (up_resp.content or b"").lstrip()[:32].lower()
            if up_resp.status_code >= 400 and is_api_sub and ("text/html" in up_ct or trimmed_body.startswith((b"<!doctype", b"<html"))):
                return JSONResponse(
                    {
                        "error": f"业务应用后端接口异常（HTTP {up_resp.status_code}）",
                        "status_code": up_resp.status_code,
                        "service": clean_svc,
                    },
                    status_code=up_resp.status_code,
                )
            if (
                up_resp.status_code < 500
                and not is_static_sub
                and request.method.upper() != "OPTIONS"
                and request.headers.get("x-dsh-inspect") != "1"
            ):
                record_usage_daily(catalog.engine, item_kind="app", item_id=app_row["item"], username=uname)
            resp_headers = {
                k: (_rewrite_app_location(v) if k.lower() == "location" else v)
                for k, v in up_resp.headers.items()
                if k.lower() not in ("content-encoding", "transfer-encoding", "content-length", "connection")
            }
            return Response(content=up_resp.content, status_code=up_resp.status_code, headers=resp_headers)

        try:
            up_req = pcli.build_request(
                request.method,
                target_url,
                headers=fwd_headers,
                content=req_body,
                timeout=req_timeout,
            )
        except TypeError:
            up_req = pcli.build_request(
                request.method,
                target_url,
                headers=fwd_headers,
                content=req_body,
            )
        try:
            up_resp = await pcli.send(up_req, stream=True)
        except httpx.HTTPError as exc:
            return _err(502, f"业务应用后端暂不可达: {exc}")

        try:
            up_ct = (up_resp.headers.get("content-type") or "").lower()
            if up_resp.status_code >= 400 and is_api_sub:
                try:
                    err_bytes = await up_resp.aread()
                finally:
                    await up_resp.aclose()
                trimmed_body = (err_bytes or b"").lstrip()[:32].lower()
                if "text/html" in up_ct or trimmed_body.startswith((b"<!doctype", b"<html")):
                    return JSONResponse(
                        {
                            "error": f"业务应用后端接口异常（HTTP {up_resp.status_code}）",
                            "status_code": up_resp.status_code,
                            "service": clean_svc,
                        },
                        status_code=up_resp.status_code,
                    )
                resp_headers = {
                    k: (_rewrite_app_location(v) if k.lower() == "location" else v)
                    for k, v in up_resp.headers.items()
                    if k.lower() not in ("content-encoding", "transfer-encoding", "content-length", "connection")
                }
                return Response(content=err_bytes, status_code=up_resp.status_code, headers=resp_headers)

            # 按 日 × 用户 × 应用 轻量幂等记入 usage_daily（排除静态资源子请求与巡检请求）
            if (
                up_resp.status_code < 500
                and not is_static_sub
                and request.method.upper() != "OPTIONS"
                and request.headers.get("x-dsh-inspect") != "1"
            ):
                await asyncio.to_thread(
                    record_usage_daily,
                    catalog.engine,
                    item_kind="app",
                    item_id=app_row["item"],
                    username=uname,
                )

            resp_headers = {}
            for k, v in up_resp.headers.items():
                if k.lower() in ("content-encoding", "transfer-encoding", "content-length", "connection"):
                    continue
                resp_headers[k] = _rewrite_app_location(v) if k.lower() == "location" else v
            if "text/event-stream" in up_ct:
                resp_headers.setdefault("Cache-Control", "no-cache")
                resp_headers.setdefault("X-Accel-Buffering", "no")

            async def _stream_app():
                try:
                    async for chunk in up_resp.aiter_bytes():
                        yield chunk
                finally:
                    await up_resp.aclose()

            return StreamingResponse(
                _stream_app(),
                status_code=up_resp.status_code,
                media_type=up_resp.headers.get("content-type"),
                headers=resp_headers,
            )
        except BaseException:
            await up_resp.aclose()
            raise

    async def proxy_managed_app_root(service_name: str, request: Request):
        return await proxy_managed_app(service_name, "", request)

    # ---- 管理面：上架审核队列与全员自建能力巡检封禁 ----

    def admin_list_publish_requests(request: Request):
        _, err = _admin(request)
        if err:
            return err
        st = (request.query_params.get("status") or "").strip()
        reqs = [_mask_pub_req_for_browser(r) for r in catalog.list_publish_requests(status=st)]
        snap = directory_snapshot(catalog.engine)
        umap = {u["username"]: u for u in snap.get("users") or []}
        for r in reqs:
            u = umap.get(r["username"]) or {}
            r["real_name"] = u.get("real_name") or r["username"]
            r["dept_path"] = u.get("dept_path") or ""
        return {"requests": reqs}

    async def admin_approve_publish_request(req_id: int, request: Request):
        actor, err = _admin(request)
        if err:
            return err
        req_row = catalog.get_publish_request(req_id)
        if not req_row:
            return _err(404, "审核单不存在")
        if req_row["status"] != "pending":
            return _err(409, f"该审核单已处理（{req_row['status']}）")
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}

        raw_vis_mode = body.get("visibility_mode")
        usernames_grant = _parse_json_list(body.get("usernames")) if "usernames" in body else [req_row["username"]]
        if raw_vis_mode:
            try:
                vis_mode = normalize_visibility_mode(raw_vis_mode)
            except ValueError as exc:
                return _err(400, str(exc))
        else:
            vis_mode = "public" if req_row.get("target_scope") == "public" else "assigned"

        req_payload = req_row.get("payload") or {}

        # 业务应用 / 工作台插件 (.tgz) 审批上架：复核 8 项预检后直接复用标准 _publish_tgz_bytes 发布至 Verdaccio (+ 托管容器)
        if req_row["category"] in ("app", "plugin"):
            rel_name = str(req_payload.get("tarball_rel") or "").strip()
            if not rel_name:
                return _err(400, "审核单缺少对应的个人 .tgz 制品文件路径")
            try:
                fp = _workshop_bundle_path(req_row["username"], rel_name)
            except ValueError as exc:
                return _err(400, str(exc))
            if not fp.is_file():
                return _err(404, "提交人的 .tgz 扩展包文件已不存在，请让提交人重新上传后再提交审批")
            raw_tgz = fp.read_bytes()
            try:
                cand_manifest = extract_tgz_manifest(raw_tgz)
                cand_pkg = str(cand_manifest.get("name") or "").strip()
            except Exception as exc:
                return _err(400, f"无法解析提交包 package.json: {exc}")
            if (
                not cand_pkg
                or cand_pkg.startswith("@deepseek-ai/")
                or cand_pkg in _RESERVED_SYSTEM_PLUGIN_NAMES
                or cand_pkg in CORE_FOUNDATION_CATALOG_IDS
            ):
                return _err(403, f"安全策略禁止审批覆盖平台保留系统包：{cand_pkg}")
            existing_pub = catalog.get_item(cand_pkg)
            if existing_pub and (
                existing_pub.get("source") in ("builtin", "manifest")
                or (
                    existing_pub.get("created_by")
                    and existing_pub.get("created_by") not in (req_row["username"], actor)
                )
            ):
                return _err(409, f"包名 `{cand_pkg}` 已被平台已有目录占用，禁止覆盖上架")
            pre = await asyncio.to_thread(
                run_preflight_check,
                filename=str(req_payload.get("filename") or f"{req_row['slug']}.tgz"),
                raw_bytes=raw_tgz,
                npm_registry_url=_registry(),
            )
            if not pre.get("passed"):
                return JSONResponse(
                    {"error": "该 .tgz 扩展包未通过 8 项离线预检，无法审批上架", "preflight": pre},
                    status_code=400,
                )
            pub_res = await _publish_tgz_bytes(
                actor=actor,
                data=raw_tgz,
                q_cat=req_row["category"],
                q_vis=vis_mode,
                q_users=",".join(usernames_grant) if vis_mode == "assigned" else "",
                q_def="true" if bool(body.get("default_enabled", req_row["category"] == "app")) else "false",
            )
            if isinstance(pub_res, JSONResponse):
                return pub_res
            published_pkg = str(pub_res.get("name") or "")
            try:
                updated_req = catalog.mark_publish_request(
                    req_id,
                    status="approved",
                    reviewer=actor,
                    review_note=str(body.get("review_note") or "审核通过并已发布"),
                    published_item=published_pkg,
                )
            except ValueError as exc:
                return _err(409, str(exc))
            audit.record(
                actor,
                "publish_request_approve",
                published_pkg,
                {"request_id": req_id, "submitter": req_row["username"], "visibility": vis_mode, "category": req_row["category"]},
            )
            return {
                "ok": True,
                "request": _mask_pub_req_for_browser(updated_req),
                "catalog_item": pub_res.get("item"),
            }

        pkg_name = f"@workshop/{req_row['category']}-{req_row['username']}-{req_row['slug']}".lower()
        # 若为 MCP 连接器，按真实模式（http_compile / stdio / streamable-http / sse）分别执行合规校验
        approved_mcp: dict | None = None
        if req_row["category"] == "mcp":
            mcp_mode = str(req_payload.get("mode") or "remote_mcp").strip().lower()
            mcp_transport = str(req_payload.get("transport") or "streamable-http").strip().lower()
            if mcp_transport in ("http", "streamable_http"):
                mcp_transport = "streamable-http"
            if mcp_mode == "http_compile":
                base_url = str(req_payload.get("base_url") or "").strip()
                ok_u, err_c, reason_u = _validate_mcp_connector_url(base_url, egress)
                if not ok_u:
                    return _err(err_c, f"出站合规拦截：{reason_u}")
                approved_mcp = {
                    "transport": "streamable-http",
                    "mode": "http_compile",
                    "slug": req_row["slug"],
                    "base_url": base_url,
                    "endpoints": list(req_payload.get("endpoints") or []),
                    "upstream_headers": dict(req_payload.get("upstream_headers") or {}) if isinstance(req_payload.get("upstream_headers"), dict) else {},
                    "url": f"${{DSH_PLATFORM_URL}}/api/workshop/mcp-bridge/{req_row['workshop_item_id']}/mcp?catalog={urllib.parse.quote(pkg_name, safe='')}",
                    "headers": dict(req_payload.get("headers") or {"Authorization": "token ${JUPYTERHUB_API_TOKEN}"}),
                }
            elif mcp_transport == "stdio":
                try:
                    approved_mcp = _normalize_stdio_mcp(req_payload)
                except ValueError as exc:
                    return _err(400, f"stdio 参数合规校验失败：{exc}")
            elif mcp_transport in ("streamable-http", "sse"):
                url = str(req_payload.get("url") or "")
                ok_u, err_c, reason_u = _validate_mcp_connector_url(url, egress)
                if not ok_u:
                    return _err(err_c, f"出站合规拦截：{reason_u}")
                approved_mcp = {
                    "transport": mcp_transport,
                    "url": url,
                    "headers": dict(req_payload.get("headers") or {}) if isinstance(req_payload.get("headers"), dict) else {},
                }
            else:
                return _err(400, f"不支持的 MCP 协议：{mcp_transport}")

        existing = catalog.get_item(pkg_name)
        if existing:
            parts = [int(x) if x.isdigit() else 0 for x in existing["version"].split(".")[:3]]
            while len(parts) < 3:
                parts.append(0)
            version = f"{parts[0]}.{parts[1]}.{parts[2] + 1}"
        else:
            version = "1.0.0"

        try:
            updated_req = catalog.mark_publish_request(
                req_id,
                status="approved",
                reviewer=actor,
                review_note=str(body.get("review_note") or "审核通过"),
                published_item=pkg_name,
            )
        except ValueError as exc:
            return _err(409, str(exc))

        req_desc = req_row["description"]
        if req_row["category"] == "skill" and not req_desc:
            req_desc = extract_skill_summary(str(req_payload.get("skill_md") or ""), req_row["title"])
        approved_skill_md = (
            sanitize_skill_frontmatter(
                str(req_payload.get("skill_md") or ""),
                pkg_name,
                req_desc or req_row["title"],
            )
            if req_row["category"] == "skill"
            else ""
        )
        approved_files = req_payload.get("files") if req_row["category"] == "skill" else None
        approved_preset = (
            {
                "presetId": f"shared-{req_row['slug']}",
                "title": req_row["title"],
                "avatar": str(req_payload.get("avatar") or req_row["title"][:1]),
                "roleTitle": str(req_payload.get("roleTitle") or "团队共享数字员工"),
                "welcomePrompt": str(req_payload.get("welcomePrompt") or req_desc or req_row["title"]),
                "starterPrompts": req_payload.get("starterPrompts") if isinstance(req_payload.get("starterPrompts"), list) else [],
                "systemPrompt": str(req_payload.get("systemPrompt") or req_payload.get("prompt") or ""),
                "skills": _parse_json_list(req_payload.get("skills")),
                "mcps": _parse_json_list(req_payload.get("mcps")),
                "kb_space_ids": _parse_json_list(req_payload.get("kb_space_ids")),
                "playwright": bool(req_payload.get("playwright")),
                "ptc_enabled": bool(req_payload.get("ptc_enabled")),
            }
            if req_row["category"] == "preset"
            else None
        )

        # 先落库能力目录，确认上架记录持久化成功后再执行个人知识令牌托管，防止 upsert 失败留下孤立托管令牌
        saved_cat = catalog.upsert_item(
            actor,
            item=pkg_name,
            category=req_row["category"],
            kind=req_row["category"],
            title=req_row["title"],
            description=req_desc,
            version=version,
            visibility_mode=vis_mode,
            usernames=usernames_grant if vis_mode == "assigned" else [],
            default_enabled=bool(body.get("default_enabled", False)),
            ptc_enabled=bool(req_payload.get("ptc_enabled")) if req_row["category"] == "preset" else None,
            spec={
                "version": version,
                "author": req_row["username"],
                **({"mcp": approved_mcp} if approved_mcp else {}),
                **({"preset": approved_preset} if approved_preset else {}),
                **({"skill_md": approved_skill_md} if req_row["category"] == "skill" else {}),
                **({"files": approved_files} if approved_files else {}),
            },
            source="workshop",
            replace_spec=(req_row["category"] in ("skill", "mcp")),
        )

        promoted_kb_tokens: list[dict] = []
        if req_row["category"] == "preset":
            p_space_ids = _parse_json_list(req_payload.get("kb_space_ids"))
            p_token_ids = _parse_json_list(req_payload.get("kb_token_ids"))
            if p_space_ids or p_token_ids:
                from app.kb_bridge import promote_user_kb_tokens_for_preset, remove_hosted_kb_tokens_for_preset

                promoted_kb_tokens = await asyncio.to_thread(
                    promote_user_kb_tokens_for_preset,
                    catalog.engine,
                    owner_username=req_row["username"],
                    kb_space_ids=p_space_ids,
                    explicit_token_ids=p_token_ids,
                    preset_item=pkg_name,
                    preset_title=req_row["title"],
                    visibility_mode=vis_mode,
                    allowed_users=usernames_grant if vis_mode == "assigned" else [],
                    actor=actor,
                )
                if promoted_kb_tokens and approved_preset is not None:
                    approved_preset["hosted_kb_token_ids"] = [t["id"] for t in promoted_kb_tokens]
                    saved_cat = catalog.upsert_item(
                        actor,
                        item=pkg_name,
                        category=req_row["category"],
                        kind=req_row["category"],
                        title=req_row["title"],
                        description=req_desc,
                        version=version,
                        visibility_mode=vis_mode,
                        usernames=usernames_grant if vis_mode == "assigned" else [],
                        default_enabled=bool(body.get("default_enabled", False)),
                        ptc_enabled=bool(req_payload.get("ptc_enabled")),
                        spec={
                            "version": version,
                            "author": req_row["username"],
                            "preset": approved_preset,
                        },
                        source="workshop",
                    )
                elif not promoted_kb_tokens:
                    await asyncio.to_thread(remove_hosted_kb_tokens_for_preset, catalog.engine, pkg_name, actor=actor)
            else:
                from app.kb_bridge import remove_hosted_kb_tokens_for_preset

                await asyncio.to_thread(remove_hosted_kb_tokens_for_preset, catalog.engine, pkg_name, actor=actor)
        audit.record(
            actor,
            "publish_request_approve",
            pkg_name,
            {
                "request_id": req_id,
                "submitter": req_row["username"],
                "visibility": vis_mode,
                "promoted_kb_tokens": len(promoted_kb_tokens),
            },
        )
        return {
            "ok": True,
            "request": _mask_pub_req_for_browser(updated_req),
            "catalog_item": _mask_catalog_item_for_browser(saved_cat),
            "promoted_kb_tokens": promoted_kb_tokens,
        }

    async def admin_reject_publish_request(req_id: int, request: Request):
        actor, err = _admin(request)
        if err:
            return err
        req_row = catalog.get_publish_request(req_id)
        if not req_row:
            return _err(404, "审核单不存在")
        if req_row["status"] != "pending":
            return _err(409, f"该审核单已处理（{req_row['status']}）")
        try:
            body = await request.json()
        except Exception:
            body = {}
        note = str((body or {}).get("review_note") or (body or {}).get("reason") or "未通过安全与规范审查")
        try:
            updated = catalog.mark_publish_request(
                req_id, status="rejected", reviewer=actor, review_note=note
            )
        except ValueError as exc:
            return _err(409, str(exc))
        audit.record(
            actor,
            "publish_request_reject",
            f"{req_row['category']}:{req_row['slug']}",
            {"request_id": req_id, "submitter": req_row["username"], "reason": note[:120]},
        )
        return {"ok": True, "request": _mask_pub_req_for_browser(updated)}

    def admin_list_workshop_items(request: Request):
        _, err = _admin(request)
        if err:
            return err
        u = (request.query_params.get("username") or "").strip()
        cat = (request.query_params.get("category") or "").strip()
        st = (request.query_params.get("status") or "").strip()
        items = [_mask_workshop_item_for_browser(x) for x in catalog.list_workshop_items(username=u, category=cat, status=st)]
        snap = directory_snapshot(catalog.engine)
        umap = {usr["username"]: usr for usr in snap.get("users") or []}
        for it in items:
            usr = umap.get(it["username"]) or {}
            it["real_name"] = usr.get("real_name") or it["username"]
            it["dept_path"] = usr.get("dept_path") or ""
        return {"items": items}

    async def admin_ban_workshop_item(item_id: int, request: Request):
        actor, err = _admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            body = {}
        reason = str((body or {}).get("reason") or "管理员合规巡检封禁")
        updated = catalog.set_workshop_ban(item_id, True, reason)
        if not updated:
            return _err(404, "not found")
        audit.record(
            actor,
            "workshop_ban",
            f"{updated['username']}:{updated['category']}:{updated['slug']}",
            {"reason": reason[:160]},
        )
        return {"ok": True, "item": _mask_workshop_item_for_browser(updated)}

    async def admin_unban_workshop_item(item_id: int, request: Request):
        actor, err = _admin(request)
        if err:
            return err
        updated = catalog.set_workshop_ban(item_id, False, "")
        if not updated:
            return _err(404, "not found")
        audit.record(
            actor,
            "workshop_unban",
            f"{updated['username']}:{updated['category']}:{updated['slug']}",
            {},
        )
        return {"ok": True, "item": _mask_workshop_item_for_browser(updated)}

    async def _read_preflight_upload(request: Request) -> tuple[str, bytes, JSONResponse | None]:
        ctype = (request.headers.get("content-type") or "").lower()
        if "multipart/form-data" in ctype:
            try:
                form = await request.form()
            except Exception as exc:
                return "", b"", _err(400, f"无法解析上传表单: {exc}")
            upload = form.get("file")
            if upload is None or not hasattr(upload, "read"):
                return "", b"", _err(400, "缺少上传文件字段 file")
            fname = str(getattr(upload, "filename", "") or request.query_params.get("filename") or "bundle.tgz").strip()
            raw = await upload.read(_TGZ_MAX + 1)
        else:
            fname = str(
                request.query_params.get("filename")
                or request.headers.get("x-filename")
                or "bundle.tgz"
            ).strip()
            raw = await request.body()
        if not raw:
            return fname, b"", _err(400, "上传文件内容为空")
        if len(raw) > _TGZ_MAX:
            return fname, b"", _err(400, "上传包体积超出安全上限")
        return fname, raw, None

    async def post_workshop_preflight(request: Request):
        """普通授权用户在工作台「工具箱 / 开发者中心」执行的零副作用扩展包 8 项离线兼容性自测。"""
        name, source = identify(request)
        if not name or source not in ("browser", "instance"):
            return _err(401, "login required")
        fname, raw, uerr = await _read_preflight_upload(request)
        if uerr is not None:
            return uerr
        report = await asyncio.to_thread(
            run_preflight_check,
            filename=fname,
            raw_bytes=raw,
            npm_registry_url=_registry(),
        )
        audit.record(
            name,
            "preflight_check",
            str(report.get("artifact_name") or fname),
            {"passed": bool(report.get("passed")), "kind": str(report.get("detected_kind") or ""), "scope": "workshop"},
        )
        return report

    async def post_admin_catalog_preflight(request: Request):
        """管理员在 /ops「能力目录」上架前执行的零副作用扩展包 8 项离线兼容性预检。"""
        actor, err = _admin(request)
        if err:
            return err
        fname, raw, uerr = await _read_preflight_upload(request)
        if uerr is not None:
            return uerr
        report = await asyncio.to_thread(
            run_preflight_check,
            filename=fname,
            raw_bytes=raw,
            npm_registry_url=_registry(),
        )
        audit.record(
            actor,
            "preflight_check",
            str(report.get("artifact_name") or fname),
            {"passed": bool(report.get("passed")), "kind": str(report.get("detected_kind") or ""), "scope": "admin"},
        )
        return report

    # ---- plugin-index.json（供已认证会话或服务令牌读取已授权项） ----
    def plugin_index_v2(request: Request):
        reg = _registry()
        name, _src = identify(request)
        is_svc = _is_service_token(request)
        if not name and not is_svc:
            return _err(401, "authentication required")
        if name:
            rows = catalog.list_authorized_for_user(name, include_apps=False)
            if _src == "browser":
                rows = [_mask_catalog_item_for_browser(r) for r in rows]
        else:
            rows = [r for r in catalog.list_all() if r["visibility_mode"] == "public" and r["category"] != "app"]
        enabled_set = {r["item"] for r in rows if r.get("enabled")}
        documents = []
        synthetic = []
        for r in rows:
            if r["source"] in ("builtin", "workshop", "app_bundle") or r["kind"] != "plugin":
                synthetic.append(
                    {
                        "name": r["item"],
                        "title": r["title"],
                        "description": r["description"],
                        "kind": r["kind"],
                        "category": r["category"],
                        "default_enabled": r["default_enabled"],
                        "mine": r["item"] in enabled_set,
                        "spec": r["spec"],
                        "versions": [
                            {
                                "version": r["version"],
                                "publishTimestamp": 0,
                                "source": {
                                    "type": "npm" if r["kind"] == "plugin" else "builtin",
                                    "registry": reg,
                                },
                            }
                        ],
                    }
                )
                continue
            cache_key = (reg, r["item"])
            now_mono = time.monotonic()
            cached = _VERDACCIO_DOC_CACHE.get(cache_key)
            if cached is not None and cached[1] > now_mono:
                if cached[0] is not None:
                    documents.append(cached[0])
                    continue
            else:
                try:
                    detail = httpx.get(f"{reg}/{urllib.parse.quote(r['item'], safe='@/')}", timeout=3)
                    if detail.status_code == 200:
                        doc_obj = detail.json()
                        _VERDACCIO_DOC_CACHE[cache_key] = (doc_obj, now_mono + _VERDACCIO_DOC_TTL_SEC)
                        documents.append(doc_obj)
                        continue
                    _VERDACCIO_DOC_CACHE[cache_key] = (None, now_mono + 30.0)
                except httpx.HTTPError:
                    _VERDACCIO_DOC_CACHE[cache_key] = (None, now_mono + 15.0)
            synthetic.append(
                {
                    "name": r["item"],
                    "title": r["title"],
                    "description": r["description"],
                    "kind": r["kind"],
                    "category": r["category"],
                    "default_enabled": r["default_enabled"],
                    "mine": r["item"] in enabled_set,
                    "spec": r["spec"],
                    "versions": [
                        {
                            "version": r["version"],
                            "publishTimestamp": 0,
                            "source": {"type": "npm", "registry": reg},
                        }
                    ],
                }
            )
        index = build_market_index(documents, reg)
        row_map = {r["item"]: r for r in rows}
        for p in index.get("plugins") or []:
            meta = row_map.get(p.get("name") or "") or {}
            p["mine"] = p.get("name") in enabled_set
            p["category"] = meta.get("category") or p.get("kind")
            p["default_enabled"] = bool(meta.get("default_enabled"))
        index["plugins"] = synthetic + (index.get("plugins") or [])
        return index

    app.add_api_route(prefix + "/plugin-index.json", plugin_index_v2, methods=["GET"])
    app.add_api_route(prefix + "/api/instance/market", instance_market, methods=["GET"])

    app.add_api_route(prefix + "/api/catalog", user_catalog, methods=["GET"])
    app.add_api_route(prefix + "/api/catalog/toggle", toggle_catalog_item, methods=["POST"])
    app.add_api_route(prefix + "/api/catalog-media/{media_path:path}", get_catalog_media, methods=["GET", "HEAD"])

    app.add_api_route(prefix + "/api/workshop/items", get_my_workshop, methods=["GET"])
    app.add_api_route(prefix + "/api/workshop/skills", post_workshop_skill, methods=["POST"])
    app.add_api_route(prefix + "/api/workshop/skills/{item_id}/export", export_my_workshop_skill_zip, methods=["GET"])
    app.add_api_route(prefix + "/api/workshop/mcps", post_workshop_mcp, methods=["POST"])
    app.add_api_route(prefix + "/api/workshop/mcps/import-spec", post_workshop_mcp_import_spec, methods=["POST"])
    app.add_api_route(prefix + "/api/workshop/mcps/test-compile", post_workshop_mcp_test_compile, methods=["POST"])
    app.add_api_route(prefix + "/api/workshop/mcp-bridge/{item_id}/mcp", post_workshop_mcp_bridge, methods=["POST"])
    app.add_api_route(prefix + "/api/workshop/bundles", post_workshop_bundle, methods=["POST"])
    app.add_api_route(prefix + "/api/instance/workshop-bundles/{item_id}/tarball", get_instance_workshop_bundle_tarball, methods=["GET"])
    app.add_api_route(prefix + "/api/workshop/presets", post_workshop_preset, methods=["POST"])
    app.add_api_route(prefix + "/api/workshop/ai-draft", post_workshop_ai_draft, methods=["POST"])
    app.add_api_route(prefix + "/api/workshop/ai-draft-skill", post_workshop_ai_draft_skill, methods=["POST"])
    app.add_api_route(prefix + "/api/chat/followups", post_chat_followups, methods=["POST"])
    app.add_api_route(prefix + "/api/workshop/items/{item_id}", delete_my_workshop_item, methods=["DELETE"])
    app.add_api_route(prefix + "/api/workshop/publish-requests", post_publish_request, methods=["POST"])
    app.add_api_route(prefix + "/api/me/workshop/preflight", post_workshop_preflight, methods=["POST"])

    app.add_api_route(prefix + "/api/admin/catalog", admin_list_catalog, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/catalog", admin_publish_tgz, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/catalog/preflight", post_admin_catalog_preflight, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/catalog/visual", admin_visual_save_catalog, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/catalog/test-mcp", admin_test_mcp_connector, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/apps/{service_name}/logs", admin_managed_app_logs, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/apps/{service_name}/runtime-config", admin_get_app_runtime_config, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/apps/{service_name}/runtime-config", admin_put_app_runtime_config, methods=["PUT"])
    app.add_api_route(prefix + "/api/admin/catalog/{item:path}/export-skill", admin_export_skill_zip, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/catalog/{item:path}/media", admin_upload_catalog_media, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/catalog/{item:path}", admin_patch_catalog, methods=["PATCH"])
    app.add_api_route(prefix + "/api/admin/catalog/{name_arg:path}", admin_unpublish_catalog, methods=["DELETE"])

    app.add_api_route(prefix + "/api/admin/publish-requests", admin_list_publish_requests, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/publish-requests/{req_id}/approve", admin_approve_publish_request, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/publish-requests/{req_id}/reject", admin_reject_publish_request, methods=["POST"])

    app.add_api_route(prefix + "/api/admin/workshop-items", admin_list_workshop_items, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/workshop-items/{item_id}/ban", admin_ban_workshop_item, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/workshop-items/{item_id}/unban", admin_unban_workshop_item, methods=["POST"])

    _PROXY_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    app.add_api_route(prefix + "/apps/{service_name}", proxy_managed_app_root, methods=_PROXY_METHODS)
    app.add_api_route(prefix + "/apps/{service_name}/{subpath:path}", proxy_managed_app, methods=_PROXY_METHODS)
