"""平台级多人实时协同文档服务（Plan B1）与资料库原地共享协同（ADR 0010）。

职责边界：
1. `CollabStore`：管理 `collab_docs` / `collab_acl` / `collab_snapshots` 真相表与原子落盘文件；
2. `LibraryShareStore`：管理 `library_shares` / `library_share_acl` / `library_share_files`（受控共享目录
   `DSH_SHARED_LIBRARY_DIR`，严禁跨用户容器挂载 NFS，绝不复活 ADR 0006 已退役黑名单表）；
3. `/api/open/v1/collab/*`：面向资料库与独立上层场景（如督办月报等 `app_isolated` 隔离房）的统一协同契约；
4. `/services/platform/collab/view/{collab_id}` 与伴生 WebSocket：强制校验浏览器登录用户在 `collab_acl`
   内（无权 403，绝不透传至 `univer-collab`），并向内部 `univer-collab` 同步引擎注入可信实名身份、角色与锁定态；
5. `/api/library/shares/*`：面向 `dsh-web-library` 的轻量化原地共享（支持按人及按 `/api/idp/directory` 部门展开、
   共享文件夹共同上传/新建/协同编辑、收回立即 403 且保留属主成果）。
"""

from __future__ import annotations

import asyncio
import base64
import hmac
import inspect
import json
import logging
import mimetypes
import os
import re
import tempfile
import urllib.parse
import uuid
from typing import Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, Response
import httpx
from sqlalchemy import text

from app.collab_codec import (
    bytes_to_collab_state,
    collab_state_to_bytes,
    default_docx_state,
    default_xlsx_state,
    new_collab_id,
    new_unit_id,
    normalize_doc_type,
    sha256_bytes,
)
from app.foundation import (
    AutomationKeyStore,
    ConfigStore,
    directory_snapshot,
    now_iso,
)
from app.library import (
    LibraryStore,
    extract_structured_markdown,
    normalize_personal_rel_path,
)
from app.open_gateway import get_shared_async_client, resolve_hub_proxy_base

logger = logging.getLogger("dsh.platform.collab")

OFFICE_COLLAB_EXTS = frozenset({".docx", ".xlsx"})
_ACTIVE_WEB_EXTS = frozenset({".html", ".htm", ".xhtml", ".svg", ".xml"})
VALID_VISIBILITY_SCOPES = frozenset({"library", "app_isolated"})
VALID_ACL_ROLES = frozenset({"editor", "viewer"})
MAX_UPLOAD_BYTES = int(os.environ.get("DSH_COLLAB_MAX_BYTES", str(50 * 1024 * 1024)) or (50 * 1024 * 1024))
_SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{1,126}$")
_SAFE_ASSET_RE = re.compile(r"^[a-zA-Z0-9._/-]{1,240}$")


def _writable_dir(env_key: str, default_path: str, fallback_leaf: str) -> str:
    configured = (os.environ.get(env_key) or "").strip()
    if configured:
        os.makedirs(configured, exist_ok=True)
        return configured
    try:
        os.makedirs(default_path, exist_ok=True)
        probe = os.path.join(default_path, ".write_probe")
        with open(probe, "wb") as fp:
            fp.write(b"ok")
        os.remove(probe)
        return default_path
    except OSError:
        fb = os.path.join(tempfile.gettempdir(), fallback_leaf)
        os.makedirs(fb, exist_ok=True)
        return fb


def get_collab_data_dir() -> str:
    return _writable_dir("DSH_COLLAB_DATA_DIR", "/var/lib/dsh-collab-data", "dsh-collab-data")


def get_shared_library_dir() -> str:
    return _writable_dir("DSH_SHARED_LIBRARY_DIR", "/var/lib/dsh-shared-library", "dsh-shared-library")


def get_univer_collab_url(engine=None) -> str:
    if engine is not None:
        try:
            cfg = ConfigStore(engine).get_all()
            custom = str(cfg.get("univer_collab_url") or "").strip().rstrip("/")
            if custom:
                return custom
        except Exception:
            pass
    return (os.environ.get("DSH_UNIVER_COLLAB_URL") or "http://univer-collab:8095").strip().rstrip("/")


def get_collab_internal_token(service_token: str) -> str:
    return (os.environ.get("DSH_COLLAB_INTERNAL_TOKEN") or service_token or "").strip()


def _atomic_write_bytes(target_path: str, raw: bytes) -> None:
    parent = os.path.dirname(os.path.abspath(target_path))
    os.makedirs(parent, exist_ok=True)
    tmp_path = f"{target_path}.tmp.{uuid.uuid4().hex[:8]}"
    with open(tmp_path, "wb") as fp:
        fp.write(raw)
        fp.flush()
        os.fsync(fp.fileno())
    os.replace(tmp_path, target_path)


def _safe_filename(raw_name: str, default_name: str = "未命名文档") -> str:
    s = str(raw_name or "").replace("\x00", "").replace("\\", "/").split("/")[-1].strip()
    s = re.sub(r'[<>:"|?*]+', "_", s).strip()
    if not s or s in (".", ".."):
        return default_name
    return s[:200]


def _content_disposition_attachment(filename: str) -> str:
    clean = _safe_filename(filename, "document")
    ascii_fb = re.sub(r"[^A-Za-z0-9._-]+", "_", clean).strip("_") or "document"
    encoded = urllib.parse.quote(clean, safe="")
    return f'attachment; filename="{ascii_fb}"; filename*=UTF-8\'\'{encoded}'


def _doc_mime(doc_type: str) -> str:
    if doc_type == "xlsx":
        return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _normalize_acl_role(raw: Any) -> str:
    role = str(raw or "viewer").strip().lower()
    if role in ("editor", "edit", "write", "可协同编辑", "可编辑"):
        return "editor"
    if role in ("viewer", "view", "read", "readonly", "仅查看", "只读"):
        return "viewer"
    raise ValueError(f"不支持的协同权限角色：{raw}（仅允许 editor 或 viewer）")


def _role_rank(role: str) -> int:
    return 2 if role == "editor" else 1


def expand_acl_entries(
    engine,
    raw_acl: list[dict[str, Any]] | None = None,
    *,
    dept_ids: list[str] | None = None,
    dept_role: str = "viewer",
    include_owner: str = "",
) -> list[dict[str, str]]:
    """展开个人 + 部门授权项为扁平 username 集合（遵循 ADR 0009 零组织树强耦合，保留 dept_label 仅作展示）。"""
    merged: dict[str, dict[str, str]] = {}

    def _put(uname: str, role: str, dept_label: str = "") -> None:
        u = str(uname or "").strip()
        if not u:
            return
        r = _normalize_acl_role(role)
        prev = merged.get(u)
        if prev is None or _role_rank(r) > _role_rank(prev["role"]):
            merged[u] = {
                "username": u,
                "role": r,
                "dept_label": str(dept_label or (prev["dept_label"] if prev else "")).strip()[:250],
            }
        elif dept_label and not prev.get("dept_label"):
            prev["dept_label"] = str(dept_label).strip()[:250]

    pending_depts: list[tuple[str, str]] = []
    for item in raw_acl or []:
        if not isinstance(item, dict):
            continue
        role_val = item.get("role") or "viewer"
        uname = str(item.get("username") or "").strip()
        dept_ref = str(item.get("dept_id") or item.get("bizorg_id") or item.get("dept") or "").strip()
        dept_label = str(item.get("dept_label") or item.get("dept_name") or "").strip()
        if uname:
            _put(uname, role_val, dept_label)
        elif dept_ref:
            pending_depts.append((dept_ref, _normalize_acl_role(role_val)))

    for did in dept_ids or []:
        d_str = str(did or "").strip()
        if d_str:
            pending_depts.append((d_str, _normalize_acl_role(dept_role)))

    if pending_depts:
        snap = directory_snapshot(engine) or {}
        orgs = snap.get("orgs") if isinstance(snap.get("orgs"), list) else []
        users = snap.get("users") if isinstance(snap.get("users"), list) else []

        children_by_parent: dict[str, list[str]] = {}
        org_name_by_id: dict[str, str] = {}
        for o in orgs:
            if not isinstance(o, dict):
                continue
            oid = str(o.get("bizorg_id") or "").strip()
            pid = str(o.get("parent_bizorg_id") or "").strip()
            oname = str(o.get("bizorg_name") or o.get("short_name") or oid).strip()
            if oid:
                org_name_by_id[oid] = oname
                if pid:
                    children_by_parent.setdefault(pid, []).append(oid)

        def _subtree_ids(root_id: str) -> set[str]:
            seen = {root_id}
            stack = [root_id]
            while stack:
                cur = stack.pop()
                for ch in children_by_parent.get(cur, ()):
                    if ch not in seen:
                        seen.add(ch)
                        stack.append(ch)
            return seen

        for dept_ref, d_role in pending_depts:
            sub_ids = _subtree_ids(dept_ref) if dept_ref in org_name_by_id else {dept_ref}
            label = org_name_by_id.get(dept_ref) or dept_ref
            for u in users:
                if not isinstance(u, dict) or not u.get("enabled", True):
                    continue
                u_login = str(u.get("username") or "").strip()
                if not u_login:
                    continue
                u_oids = {str(x) for x in (u.get("bizorg_ids") or []) if x}
                if u.get("bizorg_id"):
                    u_oids.add(str(u.get("bizorg_id")))
                u_dept = str(u.get("dept") or "").strip()
                u_dept_path = str(u.get("dept_path") or "").strip()
                matched = bool(u_oids & sub_ids) or (dept_ref == u_dept) or (
                    bool(u_dept_path) and (dept_ref == u_dept_path or u_dept_path.endswith("/" + dept_ref))
                )
                if matched:
                    _put(u_login, d_role, label or u_dept or u_dept_path)

    if include_owner:
        _put(include_owner, "editor")

    return sorted(merged.values(), key=lambda x: x["username"])


class CollabStore:
    """平台级多人协同房间、ACL 与版本快照存储（SQLAlchemy Core，兼容 PG16 与 SQLite 单测）。"""

    def __init__(self, engine) -> None:
        self.engine = engine
        self._ensured = False

    def ensure(self) -> None:
        if self._ensured:
            return
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS collab_docs ("
                    " collab_id VARCHAR(128) PRIMARY KEY,"
                    " unit_id VARCHAR(128) NOT NULL DEFAULT '',"
                    " doc_type VARCHAR(16) NOT NULL DEFAULT 'docx',"
                    " title VARCHAR(512) NOT NULL DEFAULT '未命名协同文稿',"
                    " source_app VARCHAR(128) NOT NULL DEFAULT '',"
                    " source_ref VARCHAR(256) NOT NULL DEFAULT '',"
                    " visibility_scope VARCHAR(32) NOT NULL DEFAULT 'library',"
                    " owner_username VARCHAR(128) NOT NULL DEFAULT '',"
                    " share_id VARCHAR(128) NOT NULL DEFAULT '',"
                    " rev INTEGER NOT NULL DEFAULT 1,"
                    " sha256 VARCHAR(64) NOT NULL DEFAULT '',"
                    " locked INTEGER NOT NULL DEFAULT 0,"
                    " state_json TEXT NOT NULL DEFAULT '{}',"
                    " storage_rel_path TEXT NOT NULL DEFAULT '',"
                    " created_at VARCHAR(64) NOT NULL DEFAULT '',"
                    " updated_at VARCHAR(64) NOT NULL DEFAULT ''"
                    ")"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS collab_acl ("
                    " collab_id VARCHAR(128) NOT NULL,"
                    " username VARCHAR(128) NOT NULL,"
                    " role VARCHAR(16) NOT NULL DEFAULT 'viewer',"
                    " dept_label VARCHAR(256) NOT NULL DEFAULT '',"
                    " granted_by VARCHAR(128) NOT NULL DEFAULT '',"
                    " updated_at VARCHAR(64) NOT NULL DEFAULT '',"
                    " PRIMARY KEY (collab_id, username)"
                    ")"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS collab_snapshots ("
                    " snapshot_id VARCHAR(128) PRIMARY KEY,"
                    " collab_id VARCHAR(128) NOT NULL,"
                    " rev INTEGER NOT NULL DEFAULT 1,"
                    " label VARCHAR(256) NOT NULL DEFAULT '',"
                    " sha256 VARCHAR(64) NOT NULL DEFAULT '',"
                    " state_json TEXT NOT NULL DEFAULT '{}',"
                    " file_rel_path TEXT NOT NULL DEFAULT '',"
                    " created_by VARCHAR(128) NOT NULL DEFAULT '',"
                    " created_at VARCHAR(64) NOT NULL DEFAULT ''"
                    ")"
                )
            )
        self._ensured = True

    def _file_abs_path(self, rel_path: str) -> str:
        base = os.path.abspath(get_collab_data_dir())
        full = os.path.abspath(os.path.join(base, rel_path))
        if not full.startswith(base + os.sep) and full != base:
            raise ValueError("非法的协同文档存储路径")
        return full

    def create_doc(
        self,
        *,
        title: str,
        doc_type: str = "",
        filename: str = "",
        raw_bytes: bytes | None = None,
        initial_state: dict[str, Any] | None = None,
        source_app: str = "",
        source_ref: str = "",
        visibility_scope: str = "library",
        owner_username: str = "",
        share_id: str = "",
        acl_entries: list[dict[str, str]] | None = None,
        actor: str = "",
    ) -> dict[str, Any]:
        self.ensure()
        scope = str(visibility_scope or "library").strip().lower()
        if scope not in VALID_VISIBILITY_SCOPES:
            raise ValueError(f"非法的 visibility_scope：{visibility_scope}（仅允许 library 或 app_isolated）")

        dtype = normalize_doc_type(doc_type, filename or title)
        clean_title = _safe_filename(title or filename or f"未命名协同文档.{dtype}")
        if not clean_title.lower().endswith(f".{dtype}"):
            clean_title = f"{clean_title}.{dtype}"

        if initial_state is not None and isinstance(initial_state, dict):
            state = dict(initial_state)
            state.setdefault("kind", dtype)
            state.setdefault("title", clean_title)
            out_bytes = collab_state_to_bytes(state, dtype)
        elif raw_bytes is not None and len(raw_bytes) > 0:
            if len(raw_bytes) > MAX_UPLOAD_BYTES:
                raise ValueError(f"文件超过协同上限（{MAX_UPLOAD_BYTES // (1024 * 1024)} MB）")
            state = bytes_to_collab_state(raw_bytes, dtype, title=clean_title)
            out_bytes = collab_state_to_bytes(state, dtype)
        else:
            state = default_xlsx_state(clean_title) if dtype == "xlsx" else default_docx_state(clean_title)
            out_bytes = collab_state_to_bytes(state, dtype)

        cid = new_collab_id()
        uid = new_unit_id()
        digest = sha256_bytes(out_bytes)
        ts = now_iso()
        storage_rel = f"docs/{cid}.{dtype}"
        _atomic_write_bytes(self._file_abs_path(storage_rel), out_bytes)

        snap_id = f"snp_{uuid.uuid4().hex[:14]}"
        snap_rel = f"snapshots/{cid}/{snap_id}.{dtype}"
        _atomic_write_bytes(self._file_abs_path(snap_rel), out_bytes)

        state_str = json.dumps(state, ensure_ascii=False)
        eff_acl = list(acl_entries or [])
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO collab_docs ("
                    " collab_id, unit_id, doc_type, title, source_app, source_ref,"
                    " visibility_scope, owner_username, share_id, rev, sha256, locked,"
                    " state_json, storage_rel_path, created_at, updated_at"
                    ") VALUES ("
                    " :cid, :uid, :dt, :title, :sapp, :sref, :scope, :owner, :shid,"
                    " 1, :sha, 0, :sjson, :srel, :ts, :ts"
                    ")"
                ),
                {
                    "cid": cid,
                    "uid": uid,
                    "dt": dtype,
                    "title": clean_title,
                    "sapp": str(source_app or "").strip()[:120],
                    "sref": str(source_ref or "").strip()[:240],
                    "scope": scope,
                    "owner": str(owner_username or "").strip()[:120],
                    "shid": str(share_id or "").strip()[:120],
                    "sha": digest,
                    "sjson": state_str,
                    "srel": storage_rel,
                    "ts": ts,
                },
            )
            for item in eff_acl:
                conn.execute(
                    text(
                        "INSERT INTO collab_acl (collab_id, username, role, dept_label, granted_by, updated_at)"
                        " VALUES (:cid, :u, :role, :dl, :gb, :ts)"
                    ),
                    {
                        "cid": cid,
                        "u": item["username"],
                        "role": item["role"],
                        "dl": item.get("dept_label", ""),
                        "gb": str(actor or owner_username or "")[:120],
                        "ts": ts,
                    },
                )
            conn.execute(
                text(
                    "INSERT INTO collab_snapshots ("
                    " snapshot_id, collab_id, rev, label, sha256, state_json, file_rel_path, created_by, created_at"
                    ") VALUES (:sid, :cid, 1, :lbl, :sha, :sjson, :frel, :cb, :ts)"
                ),
                {
                    "sid": snap_id,
                    "cid": cid,
                    "lbl": "初始版本",
                    "sha": digest,
                    "sjson": state_str,
                    "frel": snap_rel,
                    "cb": str(actor or owner_username or "system")[:120],
                    "ts": ts,
                },
            )

        return {
            "collab_id": cid,
            "unit_id": uid,
            "doc_type": dtype,
            "title": clean_title,
            "source_app": str(source_app or "").strip(),
            "source_ref": str(source_ref or "").strip(),
            "visibility_scope": scope,
            "owner_username": str(owner_username or "").strip(),
            "share_id": str(share_id or "").strip(),
            "rev": 1,
            "sha256": digest,
            "locked": False,
            "acl": eff_acl,
            "created_at": ts,
            "updated_at": ts,
        }

    def get_doc(self, collab_id: str, *, include_state: bool = False) -> dict[str, Any] | None:
        self.ensure()
        cid = str(collab_id or "").strip()
        if not cid or not _SAFE_ID_RE.match(cid):
            return None
        with self.engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT collab_id, unit_id, doc_type, title, source_app, source_ref,"
                    " visibility_scope, owner_username, share_id, rev, sha256, locked,"
                    " state_json, storage_rel_path, created_at, updated_at"
                    " FROM collab_docs WHERE collab_id = :cid"
                ),
                {"cid": cid},
            ).first()
            if row is None:
                return None
            acl_rows = conn.execute(
                text(
                    "SELECT username, role, dept_label, granted_by, updated_at"
                    " FROM collab_acl WHERE collab_id = :cid ORDER BY username ASC"
                ),
                {"cid": cid},
            ).fetchall()

        out: dict[str, Any] = {
            "collab_id": row.collab_id,
            "unit_id": row.unit_id,
            "doc_type": row.doc_type,
            "title": row.title,
            "source_app": row.source_app or "",
            "source_ref": row.source_ref or "",
            "visibility_scope": row.visibility_scope or "library",
            "owner_username": row.owner_username or "",
            "share_id": row.share_id or "",
            "rev": int(row.rev or 1),
            "sha256": row.sha256 or "",
            "locked": bool(int(row.locked or 0)),
            "storage_rel_path": row.storage_rel_path or "",
            "created_at": row.created_at or "",
            "updated_at": row.updated_at or "",
            "acl": [
                {
                    "username": r.username,
                    "role": r.role,
                    "dept_label": r.dept_label or "",
                    "granted_by": r.granted_by or "",
                    "updated_at": r.updated_at or "",
                }
                for r in acl_rows
            ],
        }
        if include_state:
            try:
                out["state"] = json.loads(row.state_json or "{}")
            except Exception:
                out["state"] = (
                    default_xlsx_state(row.title) if row.doc_type == "xlsx" else default_docx_state(row.title)
                )
        return out

    def get_user_role(self, collab_id: str, username: str) -> str | None:
        """严格按 collab_acl 判定用户房间权限（不在名单内一律返回 None）。"""
        self.ensure()
        cid = str(collab_id or "").strip()
        u = str(username or "").strip()
        if not cid or not u:
            return None
        with self.engine.connect() as conn:
            row = conn.execute(
                text("SELECT role FROM collab_acl WHERE collab_id = :cid AND username = :u"),
                {"cid": cid, "u": u},
            ).first()
            if row is not None:
                return str(row.role or "viewer")
        return None

    def update_acl(
        self,
        collab_id: str,
        *,
        acl_entries: list[dict[str, str]] | None = None,
        locked: bool | None = None,
        actor: str = "",
    ) -> tuple[dict[str, Any], list[str]]:
        self.ensure()
        doc = self.get_doc(collab_id)
        if doc is None:
            raise KeyError(f"协同文档不存在：{collab_id}")
        old_users = {a["username"] for a in doc["acl"]}
        ts = now_iso()
        removed: list[str] = []

        with self.engine.begin() as conn:
            if acl_entries is not None:
                new_users = {a["username"] for a in acl_entries}
                removed = sorted(old_users - new_users)
                conn.execute(text("DELETE FROM collab_acl WHERE collab_id = :cid"), {"cid": collab_id})
                for item in acl_entries:
                    conn.execute(
                        text(
                            "INSERT INTO collab_acl (collab_id, username, role, dept_label, granted_by, updated_at)"
                            " VALUES (:cid, :u, :role, :dl, :gb, :ts)"
                        ),
                        {
                            "cid": collab_id,
                            "u": item["username"],
                            "role": item["role"],
                            "dl": item.get("dept_label", ""),
                            "gb": str(actor or "")[:120],
                            "ts": ts,
                        },
                    )
            if locked is not None:
                conn.execute(
                    text("UPDATE collab_docs SET locked = :lk, updated_at = :ts WHERE collab_id = :cid"),
                    {"lk": 1 if locked else 0, "ts": ts, "cid": collab_id},
                )
            else:
                conn.execute(
                    text("UPDATE collab_docs SET updated_at = :ts WHERE collab_id = :cid"),
                    {"ts": ts, "cid": collab_id},
                )

        updated = self.get_doc(collab_id)
        assert updated is not None
        return updated, removed

    def commit_state(
        self,
        collab_id: str,
        state: dict[str, Any],
        *,
        actor: str = "",
        bypass_lock: bool = False,
        min_rev: int | None = None,
    ) -> dict[str, Any]:
        self.ensure()
        doc = self.get_doc(collab_id)
        if doc is None:
            raise KeyError(f"协同文档不存在：{collab_id}")
        if doc["locked"] and not bypass_lock:
            raise PermissionError("当前协同文档已锁定为只读，无法写入修改")
        if not isinstance(state, dict):
            raise ValueError("协同状态必须为 JSON 对象")

        dtype = doc["doc_type"]
        out_bytes = collab_state_to_bytes(state, dtype)
        digest = sha256_bytes(out_bytes)
        storage_rel = doc["storage_rel_path"] or f"docs/{collab_id}.{dtype}"
        _atomic_write_bytes(self._file_abs_path(storage_rel), out_bytes)

        next_rev = max(int(doc["rev"]) + 1, int(min_rev or 0))
        ts = now_iso()
        state_str = json.dumps(state, ensure_ascii=False)
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE collab_docs"
                    " SET rev = :rev, sha256 = :sha, state_json = :sjson,"
                    " storage_rel_path = :srel, updated_at = :ts"
                    " WHERE collab_id = :cid"
                ),
                {
                    "rev": next_rev,
                    "sha": digest,
                    "sjson": state_str,
                    "srel": storage_rel,
                    "ts": ts,
                    "cid": collab_id,
                },
            )
            if doc["share_id"]:
                conn.execute(
                    text(
                        "UPDATE library_share_files"
                        " SET size_bytes = :sz, updated_by = :ub, updated_at = :ts"
                        " WHERE collab_id = :cid"
                    ),
                    {"sz": len(out_bytes), "ub": str(actor or "")[:120], "ts": ts, "cid": collab_id},
                )
        return {
            "collab_id": collab_id,
            "rev": next_rev,
            "sha256": digest,
            "size_bytes": len(out_bytes),
            "updated_at": ts,
        }

    def export_bytes(self, collab_id: str) -> tuple[bytes, dict[str, Any]]:
        self.ensure()
        doc = self.get_doc(collab_id, include_state=True)
        if doc is None:
            raise KeyError(f"协同文档不存在：{collab_id}")
        raw_bytes = collab_state_to_bytes(doc["state"], doc["doc_type"])
        digest = sha256_bytes(raw_bytes)
        if digest != doc["sha256"]:
            storage_rel = doc["storage_rel_path"] or f"docs/{collab_id}.{doc['doc_type']}"
            _atomic_write_bytes(self._file_abs_path(storage_rel), raw_bytes)
            with self.engine.begin() as conn:
                conn.execute(
                    text("UPDATE collab_docs SET sha256 = :sha WHERE collab_id = :cid"),
                    {"sha": digest, "cid": collab_id},
                )
            doc["sha256"] = digest
        return raw_bytes, doc

    def create_snapshot(self, collab_id: str, *, label: str = "", actor: str = "") -> dict[str, Any]:
        self.ensure()
        raw_bytes, doc = self.export_bytes(collab_id)
        snap_id = f"snp_{uuid.uuid4().hex[:14]}"
        snap_rel = f"snapshots/{collab_id}/{snap_id}.{doc['doc_type']}"
        _atomic_write_bytes(self._file_abs_path(snap_rel), raw_bytes)
        ts = now_iso()
        clean_label = str(label or f"版本 v{doc['rev']}").strip()[:240]
        state_str = json.dumps(doc["state"], ensure_ascii=False)
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO collab_snapshots ("
                    " snapshot_id, collab_id, rev, label, sha256, state_json, file_rel_path, created_by, created_at"
                    ") VALUES (:sid, :cid, :rev, :lbl, :sha, :sjson, :frel, :cb, :ts)"
                ),
                {
                    "sid": snap_id,
                    "cid": collab_id,
                    "rev": int(doc["rev"]),
                    "lbl": clean_label,
                    "sha": doc["sha256"],
                    "sjson": state_str,
                    "frel": snap_rel,
                    "cb": str(actor or "")[:120],
                    "ts": ts,
                },
            )
        return {
            "snapshot_id": snap_id,
            "collab_id": collab_id,
            "rev": int(doc["rev"]),
            "label": clean_label,
            "sha256": doc["sha256"],
            "created_by": str(actor or ""),
            "created_at": ts,
        }

    def list_snapshots(self, collab_id: str) -> list[dict[str, Any]]:
        self.ensure()
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT snapshot_id, collab_id, rev, label, sha256, created_by, created_at"
                    " FROM collab_snapshots WHERE collab_id = :cid"
                    " ORDER BY created_at DESC, rev DESC"
                ),
                {"cid": collab_id},
            ).fetchall()
        return [
            {
                "snapshot_id": r.snapshot_id,
                "collab_id": r.collab_id,
                "rev": int(r.rev or 1),
                "label": r.label or "",
                "sha256": r.sha256 or "",
                "created_by": r.created_by or "",
                "created_at": r.created_at or "",
            }
            for r in rows
        ]

    def rollback_snapshot(self, collab_id: str, snapshot_id: str, *, actor: str = "") -> dict[str, Any]:
        self.ensure()
        doc = self.get_doc(collab_id)
        if doc is None:
            raise KeyError(f"协同文档不存在：{collab_id}")
        if doc["locked"]:
            raise PermissionError("当前协同文档已锁定为只读，请先解锁后再回滚版本")
        with self.engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT snapshot_id, state_json, rev, label"
                    " FROM collab_snapshots WHERE collab_id = :cid AND snapshot_id = :sid"
                ),
                {"cid": collab_id, "sid": str(snapshot_id or "").strip()},
            ).first()
        if row is None:
            raise KeyError(f"未找到指定快照：{snapshot_id}")
        try:
            snap_state = json.loads(row.state_json or "{}")
        except Exception as exc:
            raise ValueError(f"快照数据损坏：{exc}") from exc
        committed = self.commit_state(collab_id, snap_state, actor=actor)
        return {
            **committed,
            "restored_from": row.snapshot_id,
            "restored_rev": int(row.rev or 1),
            "state": snap_state,
        }


class LibraryShareStore:
    """资料库原地「共享协同」存储（单文件/文件夹共享 + 平台受控共享目录，绝不跨挂他人 NFS）。"""

    def __init__(self, engine, collab_store: CollabStore) -> None:
        self.engine = engine
        self.collab = collab_store
        self._ensured = False

    def ensure(self) -> None:
        if self._ensured:
            return
        self.collab.ensure()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS library_shares ("
                    " share_id VARCHAR(128) PRIMARY KEY,"
                    " owner_username VARCHAR(128) NOT NULL,"
                    " kind VARCHAR(16) NOT NULL DEFAULT 'file',"
                    " source_rel_path TEXT NOT NULL DEFAULT '',"
                    " title VARCHAR(512) NOT NULL DEFAULT '',"
                    " collab_id VARCHAR(128) NOT NULL DEFAULT '',"
                    " revoked INTEGER NOT NULL DEFAULT 0,"
                    " created_at VARCHAR(64) NOT NULL DEFAULT '',"
                    " updated_at VARCHAR(64) NOT NULL DEFAULT ''"
                    ")"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS library_share_acl ("
                    " share_id VARCHAR(128) NOT NULL,"
                    " username VARCHAR(128) NOT NULL,"
                    " role VARCHAR(16) NOT NULL DEFAULT 'viewer',"
                    " dept_label VARCHAR(256) NOT NULL DEFAULT '',"
                    " granted_by VARCHAR(128) NOT NULL DEFAULT '',"
                    " updated_at VARCHAR(64) NOT NULL DEFAULT '',"
                    " PRIMARY KEY (share_id, username)"
                    ")"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS library_share_files ("
                    " file_id VARCHAR(128) PRIMARY KEY,"
                    " share_id VARCHAR(128) NOT NULL,"
                    " rel_path TEXT NOT NULL DEFAULT '',"
                    " title VARCHAR(512) NOT NULL DEFAULT '',"
                    " ext VARCHAR(32) NOT NULL DEFAULT '',"
                    " size_bytes INTEGER NOT NULL DEFAULT 0,"
                    " collab_id VARCHAR(128) NOT NULL DEFAULT '',"
                    " storage_rel_path TEXT NOT NULL DEFAULT '',"
                    " uploaded_by VARCHAR(128) NOT NULL DEFAULT '',"
                    " updated_by VARCHAR(128) NOT NULL DEFAULT '',"
                    " created_at VARCHAR(64) NOT NULL DEFAULT '',"
                    " updated_at VARCHAR(64) NOT NULL DEFAULT '',"
                    " is_deleted INTEGER NOT NULL DEFAULT 0"
                    ")"
                )
            )
        self._ensured = True

    def _shared_file_abs_path(self, rel_path: str) -> str:
        base = os.path.abspath(get_shared_library_dir())
        full = os.path.abspath(os.path.join(base, rel_path))
        if not full.startswith(base + os.sep) and full != base:
            raise ValueError("非法的共享资料存储路径")
        return full

    def _share_acl_rows(self, share_id: str) -> list[dict[str, str]]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT username, role, dept_label, granted_by, updated_at"
                    " FROM library_share_acl WHERE share_id = :sid ORDER BY username ASC"
                ),
                {"sid": share_id},
            ).fetchall()
        return [
            {
                "username": r.username,
                "role": r.role,
                "dept_label": r.dept_label or "",
                "granted_by": r.granted_by or "",
                "updated_at": r.updated_at or "",
            }
            for r in rows
        ]

    def get_share(self, share_id: str) -> dict[str, Any] | None:
        self.ensure()
        sid = str(share_id or "").strip()
        if not sid or not _SAFE_ID_RE.match(sid):
            return None
        with self.engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT share_id, owner_username, kind, source_rel_path, title,"
                    " collab_id, revoked, created_at, updated_at"
                    " FROM library_shares WHERE share_id = :sid"
                ),
                {"sid": sid},
            ).first()
            if row is None:
                return None
            cnt_row = conn.execute(
                text(
                    "SELECT COUNT(*) AS cnt FROM library_share_files"
                    " WHERE share_id = :sid AND COALESCE(is_deleted, 0) = 0"
                ),
                {"sid": sid},
            ).first()
        return {
            "share_id": row.share_id,
            "owner_username": row.owner_username,
            "kind": row.kind or "file",
            "source_rel_path": row.source_rel_path or "",
            "title": row.title or "",
            "collab_id": row.collab_id or "",
            "revoked": bool(int(row.revoked or 0)),
            "file_count": int(cnt_row.cnt if cnt_row is not None else 0),
            "acl": self._share_acl_rows(row.share_id),
            "created_at": row.created_at or "",
            "updated_at": row.updated_at or "",
        }

    def get_share_role(self, share_id: str, username: str) -> tuple[dict[str, Any] | None, str | None]:
        """校验调用者对共享项的实时有效权限；若已收回，仅原属主可查看历史留存，其他人一律失权返回 None。"""
        share = self.get_share(share_id)
        if share is None:
            return None, None
        u = str(username or "").strip()
        if not u:
            return share, None
        if u == share["owner_username"]:
            return share, "owner"
        if share["revoked"]:
            return share, None
        for entry in share["acl"]:
            if entry["username"] == u:
                return share, entry["role"]
        return share, None

    def get_accessible_shared_spaces(self, username: str) -> list[dict[str, Any]]:
        """供资料库检索与 MCP 工具实时查询当前用户有权的共享空间（`shared:<share_id>`）。"""
        self.ensure()
        u = str(username or "").strip()
        if not u:
            return []
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT s.share_id, s.owner_username, s.kind, s.title, s.collab_id,"
                    " COALESCE(a.role, CASE WHEN s.owner_username = :u THEN 'owner' ELSE '' END) AS eff_role"
                    " FROM library_shares s"
                    " LEFT JOIN library_share_acl a ON a.share_id = s.share_id AND a.username = :u"
                    " WHERE COALESCE(s.revoked, 0) = 0"
                    "   AND (s.owner_username = :u OR a.username = :u)"
                    " ORDER BY s.updated_at DESC"
                ),
                {"u": u},
            ).fetchall()
        return [
            {
                "share_id": r.share_id,
                "space_id": f"shared:{r.share_id}",
                "owner_username": r.owner_username,
                "kind": r.kind,
                "title": r.title,
                "collab_id": r.collab_id or "",
                "role": r.eff_role or "viewer",
            }
            for r in rows
        ]

    def create_share(
        self,
        *,
        owner_username: str,
        kind: str,
        source_rel_path: str,
        title: str,
        acl_entries: list[dict[str, str]],
        raw_bytes: bytes | None = None,
        filename: str = "",
        initial_files: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        self.ensure()
        clean_kind = str(kind or "file").strip().lower()
        if clean_kind not in ("file", "folder"):
            raise ValueError("共享类型仅支持 file 或 folder")
        owner = str(owner_username or "").strip()
        if not owner:
            raise ValueError("缺少共享属主账号")

        share_id = f"shr_{uuid.uuid4().hex[:14]}"
        clean_src = str(source_rel_path or "").strip().lstrip("/")
        clean_title = _safe_filename(title or filename or clean_src or "未命名共享")
        ts = now_iso()

        # 过滤掉属主自身（属主天然拥有完全控制权），协同房间 ACL 则显式包含属主为 editor
        member_acl = [a for a in acl_entries if a["username"] != owner]
        room_acl = [{"username": owner, "role": "editor", "dept_label": ""}] + member_acl

        bound_collab_id = ""
        ext = os.path.splitext(filename or clean_title or clean_src)[1].lower()
        if clean_kind == "file" and ext in OFFICE_COLLAB_EXTS:
            created_room = self.collab.create_doc(
                title=clean_title,
                doc_type=ext.lstrip("."),
                filename=filename or clean_title,
                raw_bytes=raw_bytes,
                source_app="dsh-web-library",
                source_ref=share_id,
                visibility_scope="library",
                owner_username=owner,
                share_id=share_id,
                acl_entries=room_acl,
                actor=owner,
            )
            bound_collab_id = created_room["collab_id"]

        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO library_shares ("
                    " share_id, owner_username, kind, source_rel_path, title,"
                    " collab_id, revoked, created_at, updated_at"
                    ") VALUES (:sid, :owner, :kind, :srp, :title, :cid, 0, :ts, :ts)"
                ),
                {
                    "sid": share_id,
                    "owner": owner,
                    "kind": clean_kind,
                    "srp": clean_src,
                    "title": clean_title,
                    "cid": bound_collab_id,
                    "ts": ts,
                },
            )
            for item in member_acl:
                conn.execute(
                    text(
                        "INSERT INTO library_share_acl (share_id, username, role, dept_label, granted_by, updated_at)"
                        " VALUES (:sid, :u, :role, :dl, :gb, :ts)"
                    ),
                    {
                        "sid": share_id,
                        "u": item["username"],
                        "role": item["role"],
                        "dl": item.get("dept_label", ""),
                        "gb": owner,
                        "ts": ts,
                    },
                )

        if clean_kind == "file" and not bound_collab_id and raw_bytes is not None:
            self.add_file(
                share_id=share_id,
                actor=owner,
                filename=filename or clean_title,
                raw_bytes=raw_bytes,
            )
        elif clean_kind == "folder" and initial_files:
            for f_item in initial_files:
                if not isinstance(f_item, dict):
                    continue
                fname = str(f_item.get("filename") or f_item.get("title") or "").strip()
                b64 = str(f_item.get("content_b64") or "").strip()
                if not fname:
                    continue
                f_raw = base64.b64decode(b64) if b64 else b""
                self.add_file(
                    share_id=share_id,
                    actor=owner,
                    filename=fname,
                    raw_bytes=f_raw,
                    rel_dir=str(f_item.get("rel_dir") or "").strip(),
                )

        share = self.get_share(share_id)
        assert share is not None
        return share

    def list_for_user(self, username: str) -> dict[str, list[dict[str, Any]]]:
        """返回个人资料库「共享协同」两栏：我共享的 / 与我共享（严禁包含任何 app_isolated 协同房）。"""
        self.ensure()
        u = str(username or "").strip()
        if not u:
            return {"owned": [], "shared_with_me": []}
        with self.engine.connect() as conn:
            owned_rows = conn.execute(
                text(
                    "SELECT share_id FROM library_shares"
                    " WHERE owner_username = :u AND COALESCE(revoked, 0) = 0"
                    " ORDER BY updated_at DESC"
                ),
                {"u": u},
            ).fetchall()
            shared_rows = conn.execute(
                text(
                    "SELECT s.share_id, a.role FROM library_shares s"
                    " JOIN library_share_acl a ON a.share_id = s.share_id"
                    " WHERE a.username = :u AND s.owner_username <> :u AND COALESCE(s.revoked, 0) = 0"
                    " ORDER BY s.updated_at DESC"
                ),
                {"u": u},
            ).fetchall()

        owned = []
        for r in owned_rows:
            sh = self.get_share(r.share_id)
            if sh:
                sh["my_role"] = "owner"
                owned.append(sh)

        shared_with_me = []
        for r in shared_rows:
            sh = self.get_share(r.share_id)
            if sh:
                sh["my_role"] = r.role or "viewer"
                # 对非属主不暴露完整其他人 ACL，仅返回人数与本人权限
                sh["member_count"] = len(sh["acl"])
                sh["acl"] = [a for a in sh["acl"] if a["username"] == u]
                shared_with_me.append(sh)

        return {"owned": owned, "shared_with_me": shared_with_me}

    def _linked_collab_ids(self, share_id: str) -> list[str]:
        cids: list[str] = []
        with self.engine.connect() as conn:
            sh = conn.execute(
                text("SELECT collab_id FROM library_shares WHERE share_id = :sid"),
                {"sid": share_id},
            ).first()
            if sh and sh.collab_id:
                cids.append(sh.collab_id)
            rows = conn.execute(
                text("SELECT collab_id FROM library_share_files WHERE share_id = :sid AND collab_id <> ''"),
                {"sid": share_id},
            ).fetchall()
            for r in rows:
                if r.collab_id and r.collab_id not in cids:
                    cids.append(r.collab_id)
        return cids

    def update_acl(
        self,
        share_id: str,
        *,
        acl_entries: list[dict[str, str]],
        actor: str,
    ) -> tuple[dict[str, Any], list[str], list[str]]:
        self.ensure()
        share = self.get_share(share_id)
        if share is None:
            raise KeyError(f"共享项不存在：{share_id}")
        owner = share["owner_username"]
        old_users = {a["username"] for a in share["acl"]}
        member_acl = [a for a in acl_entries if a["username"] != owner]
        new_users = {a["username"] for a in member_acl}
        removed = sorted(old_users - new_users)
        ts = now_iso()

        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM library_share_acl WHERE share_id = :sid"), {"sid": share_id})
            for item in member_acl:
                conn.execute(
                    text(
                        "INSERT INTO library_share_acl (share_id, username, role, dept_label, granted_by, updated_at)"
                        " VALUES (:sid, :u, :role, :dl, :gb, :ts)"
                    ),
                    {
                        "sid": share_id,
                        "u": item["username"],
                        "role": item["role"],
                        "dl": item.get("dept_label", ""),
                        "gb": str(actor or owner)[:120],
                        "ts": ts,
                    },
                )
            conn.execute(
                text("UPDATE library_shares SET updated_at = :ts WHERE share_id = :sid"),
                {"ts": ts, "sid": share_id},
            )

        room_acl = [{"username": owner, "role": "editor", "dept_label": ""}] + member_acl
        linked_cids = self._linked_collab_ids(share_id)
        for cid in linked_cids:
            self.collab.update_acl(cid, acl_entries=room_acl, actor=actor)

        updated = self.get_share(share_id)
        assert updated is not None
        return updated, removed, linked_cids

    def revoke_share(self, share_id: str, *, actor: str) -> tuple[dict[str, Any], list[str], list[str]]:
        self.ensure()
        share = self.get_share(share_id)
        if share is None:
            raise KeyError(f"共享项不存在：{share_id}")
        owner = share["owner_username"]
        removed = sorted({a["username"] for a in share["acl"] if a["username"] != owner})
        ts = now_iso()

        with self.engine.begin() as conn:
            conn.execute(
                text("UPDATE library_shares SET revoked = 1, updated_at = :ts WHERE share_id = :sid"),
                {"ts": ts, "sid": share_id},
            )
            conn.execute(text("DELETE FROM library_share_acl WHERE share_id = :sid"), {"sid": share_id})

        # 收回后仅保留原属主对关联协同房的访问权，其他人立即失权，属主文件与编辑成果完好保留
        owner_only_acl = [{"username": owner, "role": "editor", "dept_label": ""}]
        linked_cids = self._linked_collab_ids(share_id)
        for cid in linked_cids:
            self.collab.update_acl(cid, acl_entries=owner_only_acl, actor=actor)

        updated = self.get_share(share_id)
        assert updated is not None
        return updated, removed, linked_cids

    def list_files(self, share_id: str) -> list[dict[str, Any]]:
        self.ensure()
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT file_id, share_id, rel_path, title, ext, size_bytes,"
                    " collab_id, storage_rel_path, uploaded_by, updated_by, created_at, updated_at"
                    " FROM library_share_files"
                    " WHERE share_id = :sid AND COALESCE(is_deleted, 0) = 0"
                    " ORDER BY updated_at DESC, title ASC"
                ),
                {"sid": share_id},
            ).fetchall()
        return [
            {
                "file_id": r.file_id,
                "share_id": r.share_id,
                "rel_path": r.rel_path,
                "title": r.title,
                "ext": r.ext or "",
                "size_bytes": int(r.size_bytes or 0),
                "collab_id": r.collab_id or "",
                "is_collab": bool(r.collab_id),
                "uploaded_by": r.uploaded_by or "",
                "updated_by": r.updated_by or "",
                "created_at": r.created_at or "",
                "updated_at": r.updated_at or "",
            }
            for r in rows
        ]

    def add_file(
        self,
        *,
        share_id: str,
        actor: str,
        filename: str,
        raw_bytes: bytes | None = None,
        rel_dir: str = "",
        create_blank_type: str = "",
    ) -> dict[str, Any]:
        self.ensure()
        share = self.get_share(share_id)
        if share is None:
            raise KeyError(f"共享项不存在：{share_id}")
        clean_name = _safe_filename(filename)
        if create_blank_type:
            dtype = normalize_doc_type(create_blank_type)
            if not clean_name.lower().endswith(f".{dtype}"):
                clean_name = f"{clean_name}.{dtype}"
            ext = f".{dtype}"
            raw_bytes = b""
        else:
            ext = os.path.splitext(clean_name)[1].lower()
            if raw_bytes is None:
                raw_bytes = b""
            if len(raw_bytes) > MAX_UPLOAD_BYTES:
                raise ValueError(f"文件超出共享上传大小上限（{MAX_UPLOAD_BYTES // (1024 * 1024)} MB）")

        clean_dir = str(rel_dir or "").strip().strip("/").replace("\\", "/")
        if clean_dir:
            clean_dir = normalize_personal_rel_path(clean_dir)
            rel_path = f"{clean_dir}/{clean_name}"
        else:
            rel_path = clean_name

        file_id = f"shf_{uuid.uuid4().hex[:14]}"
        ts = now_iso()
        owner = share["owner_username"]
        room_acl = [{"username": owner, "role": "editor", "dept_label": ""}] + [
            {"username": a["username"], "role": a["role"], "dept_label": a.get("dept_label", "")}
            for a in share["acl"]
            if a["username"] != owner
        ]

        collab_id = ""
        storage_rel = ""
        size_bytes = len(raw_bytes or b"")
        if ext in OFFICE_COLLAB_EXTS:
            room = self.collab.create_doc(
                title=clean_name,
                doc_type=ext.lstrip("."),
                filename=clean_name,
                raw_bytes=raw_bytes if raw_bytes else None,
                source_app="dsh-web-library",
                source_ref=f"{share_id}/{file_id}",
                visibility_scope="library",
                owner_username=owner,
                share_id=share_id,
                acl_entries=room_acl,
                actor=actor,
            )
            collab_id = room["collab_id"]
            exported_bytes, _ = self.collab.export_bytes(collab_id)
            size_bytes = len(exported_bytes)
        else:
            safe_ext = ext if re.match(r"^\.[a-z0-9]{1,10}$", ext) else ""
            storage_rel = f"{share_id}/{file_id}{safe_ext}"
            _atomic_write_bytes(self._shared_file_abs_path(storage_rel), raw_bytes or b"")

        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO library_share_files ("
                    " file_id, share_id, rel_path, title, ext, size_bytes,"
                    " collab_id, storage_rel_path, uploaded_by, updated_by, created_at, updated_at, is_deleted"
                    ") VALUES ("
                    " :fid, :sid, :rp, :title, :ext, :sz, :cid, :srel, :ub, :ub, :ts, :ts, 0"
                    ")"
                ),
                {
                    "fid": file_id,
                    "sid": share_id,
                    "rp": rel_path,
                    "title": clean_name,
                    "ext": ext,
                    "sz": size_bytes,
                    "cid": collab_id,
                    "srel": storage_rel,
                    "ub": str(actor or "")[:120],
                    "ts": ts,
                },
            )
            conn.execute(
                text("UPDATE library_shares SET updated_at = :ts WHERE share_id = :sid"),
                {"ts": ts, "sid": share_id},
            )

        return {
            "file_id": file_id,
            "share_id": share_id,
            "rel_path": rel_path,
            "title": clean_name,
            "ext": ext,
            "size_bytes": size_bytes,
            "collab_id": collab_id,
            "is_collab": bool(collab_id),
            "storage_rel_path": storage_rel,
            "uploaded_by": actor,
            "updated_by": actor,
            "created_at": ts,
            "updated_at": ts,
        }

    def get_file(self, share_id: str, file_id: str) -> dict[str, Any] | None:
        self.ensure()
        with self.engine.connect() as conn:
            r = conn.execute(
                text(
                    "SELECT file_id, share_id, rel_path, title, ext, size_bytes,"
                    " collab_id, storage_rel_path, uploaded_by, updated_by, created_at, updated_at"
                    " FROM library_share_files"
                    " WHERE share_id = :sid AND file_id = :fid AND COALESCE(is_deleted, 0) = 0"
                ),
                {"sid": share_id, "fid": str(file_id or "").strip()},
            ).first()
        if r is None:
            return None
        return {
            "file_id": r.file_id,
            "share_id": r.share_id,
            "rel_path": r.rel_path,
            "title": r.title,
            "ext": r.ext or "",
            "size_bytes": int(r.size_bytes or 0),
            "collab_id": r.collab_id or "",
            "storage_rel_path": r.storage_rel_path or "",
            "uploaded_by": r.uploaded_by or "",
            "updated_by": r.updated_by or "",
            "created_at": r.created_at or "",
            "updated_at": r.updated_at or "",
        }

    def read_file_bytes(self, file_rec: dict[str, Any]) -> bytes:
        if file_rec.get("collab_id"):
            raw, _ = self.collab.export_bytes(file_rec["collab_id"])
            return raw
        rel = str(file_rec.get("storage_rel_path") or "")
        if not rel:
            raise FileNotFoundError("共享文件存储路径缺失")
        abs_p = self._shared_file_abs_path(rel)
        with open(abs_p, "rb") as fp:
            return fp.read()

    def delete_file(self, share_id: str, file_id: str, *, actor: str) -> bool:
        self.ensure()
        ts = now_iso()
        with self.engine.begin() as conn:
            res = conn.execute(
                text(
                    "UPDATE library_share_files SET is_deleted = 1, updated_by = :ub, updated_at = :ts"
                    " WHERE share_id = :sid AND file_id = :fid AND COALESCE(is_deleted, 0) = 0"
                ),
                {"sid": share_id, "fid": str(file_id or "").strip(), "ub": str(actor or "")[:120], "ts": ts},
            )
            return bool(res.rowcount)


# ---- 与内部 univer-collab 同步引擎交互 ----


async def _collab_engine_request(
    engine,
    service_token: str,
    method: str,
    path: str,
    *,
    json_body: dict[str, Any] | None = None,
    extra_headers: dict[str, str] | None = None,
    timeout_sec: float = 8.0,
) -> httpx.Response | None:
    base = get_univer_collab_url(engine)
    token = get_collab_internal_token(service_token)
    headers = {"X-DSH-Internal-Token": token}
    if extra_headers:
        headers.update(extra_headers)
    cli = get_shared_async_client()
    try:
        return await cli.request(
            method,
            f"{base}{path}",
            json=json_body,
            headers=headers,
            timeout=timeout_sec,
        )
    except httpx.HTTPError as exc:
        logger.debug("univer-collab request %s %s failed: %s", method, path, exc)
        return None


async def _ensure_room_in_engine(engine, service_token: str, doc: dict[str, Any]) -> bool:
    resp = await _collab_engine_request(
        engine,
        service_token,
        "POST",
        f"/internal/rooms/{urllib.parse.quote(doc['collab_id'], safe='')}/init",
        json_body={
            "collab_id": doc["collab_id"],
            "unit_id": doc["unit_id"],
            "doc_type": doc["doc_type"],
            "title": doc["title"],
            "rev": doc["rev"],
            "locked": bool(doc["locked"]),
            "acl": [{"username": a["username"], "role": a["role"]} for a in doc.get("acl") or []],
            "state": doc.get("state") or {},
        },
    )
    return resp is not None and resp.status_code < 400


async def _pull_live_room_if_newer(
    engine,
    service_token: str,
    collab_store: CollabStore,
    collab_id: str,
) -> tuple[list[dict[str, Any]], bool]:
    """向 univer-collab 拉取最新在线成员与内存态；若远端 rev 更新则同步回平台真相库。"""
    resp = await _collab_engine_request(
        engine,
        service_token,
        "GET",
        f"/internal/rooms/{urllib.parse.quote(collab_id, safe='')}/state",
        timeout_sec=5.0,
    )
    if resp is None or resp.status_code != 200:
        return [], False
    try:
        payload = resp.json()
    except Exception:
        return [], False
    online = payload.get("online_users") if isinstance(payload.get("online_users"), list) else []
    remote_rev = int(payload.get("rev") or 0)
    remote_state = payload.get("state")
    doc = await asyncio.to_thread(collab_store.get_doc, collab_id)
    if doc and isinstance(remote_state, dict) and remote_rev > int(doc["rev"]):
        await asyncio.to_thread(
            collab_store.commit_state,
            collab_id,
            remote_state,
            actor="univer-collab",
            bypass_lock=True,
            min_rev=remote_rev,
        )
    return online, True


async def _push_room_control(
    engine,
    service_token: str,
    collab_id: str,
    *,
    locked: bool,
    acl: list[dict[str, Any]],
    removed_users: list[str],
) -> None:
    await _collab_engine_request(
        engine,
        service_token,
        "POST",
        f"/internal/rooms/{urllib.parse.quote(collab_id, safe='')}/control",
        json_body={
            "locked": bool(locked),
            "acl": [{"username": a["username"], "role": a["role"]} for a in acl],
            "removed_users": list(removed_users),
        },
        timeout_sec=4.0,
    )


async def _push_room_reset(
    engine,
    service_token: str,
    collab_id: str,
    *,
    rev: int,
    state: dict[str, Any],
) -> None:
    await _collab_engine_request(
        engine,
        service_token,
        "POST",
        f"/internal/rooms/{urllib.parse.quote(collab_id, safe='')}/reset",
        json_body={"rev": int(rev), "state": state},
        timeout_sec=5.0,
    )


async def _write_copy_to_personal_library(
    *,
    username: str,
    folder_path: str,
    filename: str,
    raw_bytes: bytes,
    hub_api_url: str,
    service_token: str,
    library_store: LibraryStore,
) -> dict[str, Any]:
    """将指定字节流另存到目标员工的个人资料库（优先热实例 API，次选本地用户卷），并立即刷新检索索引。"""
    clean_name = _safe_filename(filename)
    clean_folder = str(folder_path or "个人上传与笔记").strip().strip("/").replace("\\", "/")
    if clean_folder:
        clean_folder = normalize_personal_rel_path(clean_folder)
        rel_path = f"{clean_folder}/{clean_name}"
    else:
        rel_path = clean_name
    rel_path = normalize_personal_rel_path(rel_path)

    saved_via = ""
    # 1. 若配置了本地挂载的用户工作空间根目录（单机或单测），先检测/原子落盘
    user_data_root = (os.environ.get("DSH_USER_DATA_ROOT") or "").strip()
    local_ws_dir = os.path.join(user_data_root, username, "workspace") if user_data_root else ""

    # 2. 尝试通过 Hub 转发至运行中的用户实例 dsh-web-library/upload
    if hub_api_url and service_token:
        hub_base = resolve_hub_proxy_base(hub_api_url)
        if hub_base:
            q_u = urllib.parse.quote(username, safe="")
            inst_url = f"{hub_base}/user/{q_u}/api/dsh-web-library/upload"
            cli = get_shared_async_client()
            try:
                resp = await cli.post(
                    inst_url,
                    params={"parentPath": clean_folder, "filename": clean_name},
                    content=raw_bytes,
                    headers={
                        "Authorization": f"token {service_token}",
                        "Content-Type": "application/octet-stream",
                    },
                    timeout=20.0,
                )
                if 200 <= resp.status_code < 300:
                    saved_via = "instance_api"
            except httpx.HTTPError:
                pass

    # 3. 若实例未在线且存在本地共享用户卷，原子落盘至用户 workspace
    if not saved_via and local_ws_dir and os.path.isdir(user_data_root):
        base_abs = os.path.abspath(local_ws_dir)
        dest_abs = os.path.abspath(os.path.join(base_abs, rel_path))
        if not dest_abs.startswith(base_abs + os.sep):
            raise ValueError("非法的目标个人资料库路径")
        _atomic_write_bytes(dest_abs, raw_bytes)
        saved_via = "user_volume"

    if not saved_via:
        raise RuntimeError(
            f"目标员工 '{username}' 的个人工作台实例当前处于休眠状态，请先打开个人工作台后再执行「另存到我的资料库」。"
        )

    # 同步提取 Markdown 并刷新个人资料库索引
    ext = os.path.splitext(clean_name)[1].lower()
    try:
        md = await asyncio.to_thread(extract_structured_markdown, ext, raw_bytes)
    except Exception:
        md = ""
    await asyncio.to_thread(
        library_store.sync_personal_items,
        username,
        [
            {
                "rel_path": rel_path,
                "title": clean_name,
                "ext": ext,
                "size_bytes": len(raw_bytes),
                "content_text": md,
                "mtime_ms": int(asyncio.get_running_loop().time() * 1000),
            }
        ],
        prune_missing=False,
    )
    return {
        "username": username,
        "rel_path": rel_path,
        "filename": clean_name,
        "size_bytes": len(raw_bytes),
        "sha256": sha256_bytes(raw_bytes),
        "saved_via": saved_via,
        "synced_to_index": True,
    }


def _shared_doc_sync_to_library(
    library_store: LibraryStore,
    share_id: str,
    rel_path: str,
    title: str,
    ext: str,
    raw_bytes: bytes,
) -> None:
    """将共享文档正文增量同步到平台 library_docs（space_id = shared:<share_id>），供检索与分层索引复用。"""
    try:
        md = extract_structured_markdown(ext, raw_bytes)
    except Exception:
        md = ""
    try:
        library_store.sync_space_items(
            f"shared:{share_id}",
            [
                {
                    "rel_path": rel_path,
                    "title": title,
                    "ext": ext,
                    "size_bytes": len(raw_bytes),
                    "content_text": md,
                }
            ],
            prune_missing=False,
        )
    except AttributeError:
        # LibraryStore 在 Phase 2 将新增 sync_space_items；Phase 1 保持安全无侵入
        pass
    except Exception as exc:
        logger.debug("shared doc sync skipped: %s", exc)


def register_collab_routes(
    app: FastAPI,
    prefix: str,
    *,
    engine,
    collab_store: CollabStore,
    share_store: LibraryShareStore,
    library: LibraryStore,
    services,
    automation_keys: AutomationKeyStore,
    audit,
    identify,
    roles_of,
    display_name_fn,
    service_token: str,
    hub_api_url: str,
    service_path: str = "/services/platform",
) -> None:
    """挂载平台协同文档开放契约、同源浏览器/WSS 代理与资料库原地共享路由。"""

    def _err(status: int, msg: str, code: str = ""):
        body: dict[str, Any] = {"error": msg}
        if code:
            body["code"] = code
        return JSONResponse(body, status_code=status)

    def _auth_open(request: Request) -> tuple[dict[str, Any] | None, JSONResponse | None]:
        x_key = (request.headers.get("x-api-key") or "").strip()
        auth = (request.headers.get("authorization") or "").strip()
        auth_low = auth.lower()
        bearer = ""
        token_val = ""
        if x_key:
            bearer = x_key
        elif auth_low.startswith("bearer "):
            bearer = auth[7:].strip()
        elif auth_low.startswith("token "):
            token_val = auth[6:].strip()

        def _check_service(tok: str):
            if not tok:
                return None, None, False
            if service_token and hmac.compare_digest(tok, service_token):
                return (
                    {
                        "actor": "service:platform",
                        "source": "master_token",
                        "is_service": True,
                        "is_admin": True,
                        "username": (request.headers.get("x-dsh-user") or "").strip(),
                    },
                    None,
                    True,
                )
            svc_name = services.verify_token(tok)
            if svc_name:
                return (
                    {
                        "actor": f"service:{svc_name}",
                        "source": "scenario_service",
                        "service_name": svc_name,
                        "is_service": True,
                        "is_admin": False,
                        "username": (request.headers.get("x-dsh-user") or "").strip(),
                    },
                    None,
                    True,
                )
            return None, None, False

        if token_val:
            c, e, ok = _check_service(token_val)
            if ok:
                return c, e

        if bearer:
            c, e, ok = _check_service(bearer)
            if ok:
                return c, e
            matched = automation_keys.verify_and_touch(bearer, service_id="collab")
            if matched is None:
                return None, _err(401, "无效或已吊销的接入密钥（Bearer）")
            if matched.get("_rate_limited_reason"):
                return None, _err(429, str(matched["_rate_limited_reason"]), "rate_limited")
            if not AutomationKeyStore.allows_scope(matched, "collab"):
                return None, _err(403, f"当前接入密钥「{matched['name']}」未开通 'collab' 协同文档服务权限", "scope_denied")
            return (
                {
                    "actor": f"key:{matched['name']}",
                    "source": "api_key",
                    "is_service": True,
                    "is_admin": False,
                    "username": (request.headers.get("x-dsh-user") or "").strip(),
                    "key_record": matched,
                },
                None,
            )

        user, src = identify(request)
        if user:
            is_adm = "platform-admin" in roles_of(user)
            return (
                {
                    "actor": user,
                    "source": src or "browser",
                    "is_service": False,
                    "is_admin": is_adm,
                    "username": user,
                },
                None,
            )
        return None, _err(401, "需要有效的服务令牌、接入密钥或平台登录身份")

    def _auth_human(request: Request) -> tuple[str | None, JSONResponse | None]:
        user, src = identify(request)
        if not user or src not in ("browser", "instance"):
            return None, _err(401, "请先登录平台后再操作共享资料库")
        return user, None

    def _check_api_key_subject(
        caller: dict[str, Any],
        subject_user: str,
        *,
        allow_empty_wildcard: bool = False,
        deny_msg: str = "",
    ) -> JSONResponse | None:
        if caller.get("source") != "api_key" or not isinstance(caller.get("key_record"), dict):
            return None
        key_rec = caller["key_record"]
        subs = key_rec.get("subjects")
        is_wildcard = (not isinstance(subs, list)) or (not subs) or ("*" in subs)
        target = str(subject_user or "").strip()
        if not target:
            if allow_empty_wildcard and is_wildcard:
                return None
            return _err(
                403,
                deny_msg or f"当前接入密钥「{key_rec.get('name') or ''}」受限于指定人员边界，不可执行无属主协同操作",
                "subject_denied",
            )
        if not AutomationKeyStore.allows_subject(key_rec, target):
            return _err(
                403,
                deny_msg or f"当前接入密钥「{key_rec.get('name') or ''}」无权代 {target} 执行协同操作",
                "subject_denied",
            )
        return None

    def _check_doc_access(
        caller: dict[str, Any],
        doc: dict[str, Any],
        *,
        require_write: bool = False,
        require_manage: bool = False,
    ) -> tuple[str | None, JSONResponse | None]:
        if caller["is_service"]:
            if caller.get("source") == "api_key" and isinstance(caller.get("key_record"), dict):
                key_rec = caller["key_record"]
                target_sub = str(doc.get("owner_username") or caller.get("username") or "").strip()
                sub_err = _check_api_key_subject(
                    caller,
                    target_sub,
                    allow_empty_wildcard=True,
                    deny_msg=f"当前接入密钥「{key_rec.get('name') or ''}」无权访问该成员的协同文档",
                )
                if sub_err is not None:
                    return None, sub_err
                req_sub = str(caller.get("username") or "").strip()
                if req_sub:
                    req_err = _check_api_key_subject(caller, req_sub)
                    if req_err is not None:
                        return None, req_err
            return "service", None
        u = caller["username"]
        is_owner = bool(doc["owner_username"] and doc["owner_username"] == u)
        role = collab_store.get_user_role(doc["collab_id"], u)
        if require_manage:
            if is_owner or caller["is_admin"]:
                return "owner" if is_owner else "admin", None
            return None, _err(403, "仅文档属主、服务方或平台管理员可调整协同权限或锁定房间")
        if role is None and not is_owner:
            return None, _err(403, "您不在该协同文档的授权名单内，无权访问")
        eff_role = "editor" if (is_owner or role == "editor") else "viewer"
        if require_write:
            if doc["locked"]:
                return None, _err(403, "当前协同文档已锁定为只读，无法写入修改", "room_locked")
            if eff_role != "editor":
                return None, _err(403, "您当前仅具备只读查看权限，无法编辑该协同文档", "read_only")
        return eff_role, None

    # ---- 1. 平台开放协同文档契约 /api/open/v1/collab/* ----

    async def post_create_collab_doc(request: Request):
        caller, err = await asyncio.to_thread(_auth_open, request)
        if err:
            return err
        assert caller is not None

        ctype = (request.headers.get("content-type") or "").lower()
        raw_bytes: bytes | None = None
        initial_state: dict[str, Any] | None = None
        title = ""
        doc_type = ""
        filename = ""
        source_app = ""
        source_ref = ""
        visibility_scope = "library"
        raw_acl: list[dict[str, Any]] = []
        dept_ids: list[str] = []
        dept_role = "viewer"
        owner_username = caller["username"]

        if ctype.startswith("multipart/form-data"):
            form = await request.form()
            up_file = form.get("file")
            if up_file is not None and hasattr(up_file, "read"):
                raw_bytes = await up_file.read()
                filename = str(getattr(up_file, "filename", "") or "").strip()
            title = str(form.get("title") or filename or "").strip()
            doc_type = str(form.get("doc_type") or "").strip()
            source_app = str(form.get("source_app") or "").strip()
            source_ref = str(form.get("source_ref") or "").strip()
            visibility_scope = str(form.get("visibility_scope") or "library").strip()
            owner_username = str(form.get("owner_username") or owner_username or "").strip()
            acl_raw_str = str(form.get("acl") or "").strip()
            if acl_raw_str:
                try:
                    parsed = json.loads(acl_raw_str)
                    if isinstance(parsed, list):
                        raw_acl = parsed
                except Exception:
                    return _err(400, "表单字段 acl 必须是合法 JSON 数组")
            dept_raw_str = str(form.get("dept_ids") or "").strip()
            if dept_raw_str:
                try:
                    parsed_d = json.loads(dept_raw_str)
                    if isinstance(parsed_d, list):
                        dept_ids = [str(x) for x in parsed_d if x]
                except Exception:
                    return _err(400, "表单字段 dept_ids 必须是合法 JSON 数组")
            dept_role = str(form.get("dept_role") or "viewer").strip()
        else:
            try:
                body = await request.json()
            except Exception:
                return _err(400, "请求体必须是合法 JSON 或 multipart/form-data")
            if not isinstance(body, dict):
                return _err(400, "请求体必须是 JSON 对象")
            title = str(body.get("title") or "").strip()
            doc_type = str(body.get("doc_type") or "").strip()
            filename = str(body.get("filename") or title or "").strip()
            source_app = str(body.get("source_app") or "").strip()
            source_ref = str(body.get("source_ref") or "").strip()
            visibility_scope = str(body.get("visibility_scope") or "library").strip()
            owner_username = str(body.get("owner_username") or owner_username or "").strip()
            if isinstance(body.get("acl"), list):
                raw_acl = body["acl"]
            if isinstance(body.get("dept_ids"), list):
                dept_ids = [str(x) for x in body["dept_ids"] if x]
            dept_role = str(body.get("dept_role") or "viewer").strip()
            if isinstance(body.get("state"), dict):
                initial_state = body["state"]
            b64 = str(body.get("content_b64") or "").strip()
            if b64:
                try:
                    raw_bytes = base64.b64decode(b64, validate=True)
                except Exception:
                    return _err(400, "content_b64 不是有效的 Base64 编码")

        if not caller["is_service"]:
            owner_username = caller["username"]
        else:
            owner_err = _check_api_key_subject(
                caller,
                owner_username,
                allow_empty_wildcard=True,
            )
            if owner_err is not None:
                return owner_err
            req_sub = str(caller.get("username") or "").strip()
            if req_sub:
                req_err = _check_api_key_subject(caller, req_sub)
                if req_err is not None:
                    return req_err

        try:
            expanded_acl = await asyncio.to_thread(
                expand_acl_entries,
                engine,
                raw_acl,
                dept_ids=dept_ids,
                dept_role=dept_role,
                include_owner=owner_username if not caller["is_service"] else "",
            )
            created = await asyncio.to_thread(
                collab_store.create_doc,
                title=title or filename or "未命名协同文档",
                doc_type=doc_type,
                filename=filename,
                raw_bytes=raw_bytes,
                initial_state=initial_state,
                source_app=source_app,
                source_ref=source_ref,
                visibility_scope=visibility_scope,
                owner_username=owner_username,
                acl_entries=expanded_acl,
                actor=caller["actor"],
            )
        except ValueError as exc:
            return _err(400, str(exc))

        full_doc = await asyncio.to_thread(collab_store.get_doc, created["collab_id"], include_state=True)
        if full_doc:
            await _ensure_room_in_engine(engine, service_token, full_doc)

        await asyncio.to_thread(
            audit.record,
            caller["actor"],
            "collab_doc_create",
            created["collab_id"],
            {
                "title": created["title"],
                "doc_type": created["doc_type"],
                "source_app": created["source_app"],
                "visibility_scope": created["visibility_scope"],
                "acl_count": len(created["acl"]),
            },
        )
        return created

    async def get_collab_doc(request: Request, collab_id: str):
        caller, err = await asyncio.to_thread(_auth_open, request)
        if err:
            return err
        assert caller is not None
        doc = await asyncio.to_thread(collab_store.get_doc, collab_id)
        if doc is None:
            return _err(404, f"协同文档不存在：{collab_id}")
        caller_role, acc_err = await asyncio.to_thread(_check_doc_access, caller, doc)
        if acc_err:
            return acc_err
        online_users, _ = await _pull_live_room_if_newer(engine, service_token, collab_store, collab_id)
        doc = await asyncio.to_thread(collab_store.get_doc, collab_id)
        assert doc is not None
        return {
            "collab_id": doc["collab_id"],
            "unit_id": doc["unit_id"],
            "doc_type": doc["doc_type"],
            "title": doc["title"],
            "source_app": doc["source_app"],
            "source_ref": doc["source_ref"],
            "visibility_scope": doc["visibility_scope"],
            "owner_username": doc["owner_username"],
            "rev": doc["rev"],
            "sha256": doc["sha256"],
            "locked": doc["locked"],
            "caller_role": "viewer" if (doc["locked"] and caller_role == "editor") else caller_role,
            "online_users": online_users,
            "acl": doc["acl"] if (caller["is_service"] or caller["is_admin"] or doc["owner_username"] == caller["username"]) else [],
            "created_at": doc["created_at"],
            "updated_at": doc["updated_at"],
        }

    async def put_collab_acl(request: Request, collab_id: str):
        caller, err = await asyncio.to_thread(_auth_open, request)
        if err:
            return err
        assert caller is not None
        doc = await asyncio.to_thread(collab_store.get_doc, collab_id)
        if doc is None:
            return _err(404, f"协同文档不存在：{collab_id}")
        _, acc_err = await asyncio.to_thread(_check_doc_access, caller, doc, require_manage=True)
        if acc_err:
            return acc_err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "请求体必须是合法 JSON")
        if not isinstance(body, dict):
            return _err(400, "请求体必须是 JSON 对象")

        acl_entries: list[dict[str, str]] | None = None
        if "acl" in body or "dept_ids" in body:
            raw_acl = body.get("acl") if isinstance(body.get("acl"), list) else []
            dept_ids = [str(x) for x in (body.get("dept_ids") or []) if x] if isinstance(body.get("dept_ids"), list) else []
            dept_role = str(body.get("dept_role") or "viewer").strip()
            try:
                acl_entries = await asyncio.to_thread(
                    expand_acl_entries,
                    engine,
                    raw_acl,
                    dept_ids=dept_ids,
                    dept_role=dept_role,
                    include_owner=doc["owner_username"] if doc["owner_username"] and not caller["is_service"] else "",
                )
            except ValueError as exc:
                return _err(400, str(exc))

        locked_val = bool(body["locked"]) if "locked" in body and body["locked"] is not None else None
        updated, removed = await asyncio.to_thread(
            collab_store.update_acl,
            collab_id,
            acl_entries=acl_entries,
            locked=locked_val,
            actor=caller["actor"],
        )
        await _push_room_control(
            engine,
            service_token,
            collab_id,
            locked=updated["locked"],
            acl=updated["acl"],
            removed_users=removed,
        )
        await asyncio.to_thread(
            audit.record,
            caller["actor"],
            "collab_acl_update",
            collab_id,
            {"locked": updated["locked"], "acl_count": len(updated["acl"]), "removed": len(removed)},
        )
        return {
            "ok": True,
            "collab_id": updated["collab_id"],
            "rev": updated["rev"],
            "locked": updated["locked"],
            "acl": updated["acl"],
            "removed_users": removed,
            "updated_at": updated["updated_at"],
        }

    async def post_collab_state(request: Request, collab_id: str):
        """受控结构化状态写入接口（严格执行 editor ACL 与 locked 锁定校验，用于服务端写入与回归测试）。"""
        caller, err = await asyncio.to_thread(_auth_open, request)
        if err:
            return err
        assert caller is not None
        doc = await asyncio.to_thread(collab_store.get_doc, collab_id)
        if doc is None:
            return _err(404, f"协同文档不存在：{collab_id}")
        _, acc_err = await asyncio.to_thread(_check_doc_access, caller, doc, require_write=True)
        if acc_err:
            return acc_err
        if doc["locked"]:
            return _err(403, "当前协同文档已锁定为只读，无法写入修改", "room_locked")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "请求体必须是合法 JSON")
        state_obj = body.get("state") if isinstance(body, dict) else None
        if not isinstance(state_obj, dict):
            return _err(400, "请求体缺少合法的 state 对象")
        try:
            res = await asyncio.to_thread(collab_store.commit_state, collab_id, state_obj, actor=caller["actor"])
        except PermissionError as exc:
            return _err(403, str(exc), "room_locked")
        except ValueError as exc:
            return _err(400, str(exc))
        await _push_room_reset(engine, service_token, collab_id, rev=res["rev"], state=state_obj)
        return {"ok": True, **res}

    async def get_collab_export(request: Request, collab_id: str):
        caller, err = await asyncio.to_thread(_auth_open, request)
        if err:
            return err
        assert caller is not None
        doc = await asyncio.to_thread(collab_store.get_doc, collab_id)
        if doc is None:
            return _err(404, f"协同文档不存在：{collab_id}")
        _, acc_err = await asyncio.to_thread(_check_doc_access, caller, doc)
        if acc_err:
            return acc_err
        await _pull_live_room_if_newer(engine, service_token, collab_store, collab_id)
        try:
            raw_bytes, fresh_doc = await asyncio.to_thread(collab_store.export_bytes, collab_id)
        except KeyError as exc:
            return _err(404, str(exc))
        return Response(
            content=raw_bytes,
            media_type=_doc_mime(fresh_doc["doc_type"]),
            headers={
                "Content-Disposition": _content_disposition_attachment(fresh_doc["title"]),
                "X-Collab-Rev": str(fresh_doc["rev"]),
                "X-Collab-Sha256": fresh_doc["sha256"],
                "Cache-Control": "no-store",
            },
        )

    async def get_collab_snapshots(request: Request, collab_id: str):
        caller, err = await asyncio.to_thread(_auth_open, request)
        if err:
            return err
        assert caller is not None
        doc = await asyncio.to_thread(collab_store.get_doc, collab_id)
        if doc is None:
            return _err(404, f"协同文档不存在：{collab_id}")
        _, acc_err = await asyncio.to_thread(_check_doc_access, caller, doc)
        if acc_err:
            return acc_err
        snaps = await asyncio.to_thread(collab_store.list_snapshots, collab_id)
        return {"collab_id": collab_id, "rev": doc["rev"], "snapshots": snaps}

    async def post_collab_snapshot(request: Request, collab_id: str):
        caller, err = await asyncio.to_thread(_auth_open, request)
        if err:
            return err
        assert caller is not None
        doc = await asyncio.to_thread(collab_store.get_doc, collab_id)
        if doc is None:
            return _err(404, f"协同文档不存在：{collab_id}")
        _, acc_err = await asyncio.to_thread(_check_doc_access, caller, doc, require_write=False)
        if acc_err:
            return acc_err
        if not caller["is_service"]:
            role = collab_store.get_user_role(collab_id, caller["username"])
            if role != "editor" and doc["owner_username"] != caller["username"]:
                return _err(403, "仅具备编辑权限的成员可创建版本快照")
        label = ""
        try:
            raw_body = await request.body()
            if raw_body:
                parsed = json.loads(raw_body.decode("utf-8"))
                if isinstance(parsed, dict):
                    label = str(parsed.get("label") or "").strip()
        except Exception:
            pass
        await _pull_live_room_if_newer(engine, service_token, collab_store, collab_id)
        snap = await asyncio.to_thread(collab_store.create_snapshot, collab_id, label=label, actor=caller["actor"])
        await asyncio.to_thread(
            audit.record,
            caller["actor"],
            "collab_snapshot_create",
            collab_id,
            {"snapshot_id": snap["snapshot_id"], "rev": snap["rev"], "label": snap["label"]},
        )
        return {"ok": True, "snapshot": snap}

    async def post_collab_rollback(request: Request, collab_id: str):
        caller, err = await asyncio.to_thread(_auth_open, request)
        if err:
            return err
        assert caller is not None
        doc = await asyncio.to_thread(collab_store.get_doc, collab_id)
        if doc is None:
            return _err(404, f"协同文档不存在：{collab_id}")
        _, acc_err = await asyncio.to_thread(_check_doc_access, caller, doc, require_write=True)
        if acc_err:
            return acc_err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "请求体必须是合法 JSON")
        snap_id = str((body or {}).get("snapshot_id") or "").strip() if isinstance(body, dict) else ""
        if not snap_id:
            return _err(400, "缺少 snapshot_id 参数")
        try:
            res = await asyncio.to_thread(collab_store.rollback_snapshot, collab_id, snap_id, actor=caller["actor"])
        except PermissionError as exc:
            return _err(403, str(exc), "room_locked")
        except KeyError as exc:
            return _err(404, str(exc))
        except ValueError as exc:
            return _err(400, str(exc))
        await _push_room_reset(engine, service_token, collab_id, rev=res["rev"], state=res["state"])
        await asyncio.to_thread(
            audit.record,
            caller["actor"],
            "collab_rollback",
            collab_id,
            {"snapshot_id": snap_id, "new_rev": res["rev"]},
        )
        return {
            "ok": True,
            "collab_id": collab_id,
            "rev": res["rev"],
            "sha256": res["sha256"],
            "restored_from": res["restored_from"],
            "updated_at": res["updated_at"],
        }

    async def post_collab_save_to_library(request: Request, collab_id: str):
        caller, err = await asyncio.to_thread(_auth_open, request)
        if err:
            return err
        assert caller is not None
        doc = await asyncio.to_thread(collab_store.get_doc, collab_id)
        if doc is None:
            return _err(404, f"协同文档不存在：{collab_id}")
        _, acc_err = await asyncio.to_thread(_check_doc_access, caller, doc)
        if acc_err:
            return acc_err
        body: dict[str, Any] = {}
        try:
            raw_body = await request.body()
            if raw_body:
                parsed = json.loads(raw_body.decode("utf-8"))
                if isinstance(parsed, dict):
                    body = parsed
        except Exception:
            return _err(400, "请求体必须是合法 JSON")

        target_user = caller["username"] if not caller["is_service"] else str(
            body.get("username") or caller["username"] or ""
        ).strip()
        if not target_user:
            return _err(400, "缺少目标用户账号（请以登录用户调用或提供 username / X-DSH-User）")
        if caller["is_service"]:
            save_sub_err = _check_api_key_subject(caller, target_user, allow_empty_wildcard=False)
            if save_sub_err is not None:
                return save_sub_err

        folder_path = str(body.get("folder_path") or "个人上传与笔记").strip()
        filename = str(body.get("filename") or doc["title"]).strip()
        if not filename.lower().endswith(f".{doc['doc_type']}"):
            filename = f"{filename}.{doc['doc_type']}"

        await _pull_live_room_if_newer(engine, service_token, collab_store, collab_id)
        raw_bytes, fresh_doc = await asyncio.to_thread(collab_store.export_bytes, collab_id)
        try:
            saved = await _write_copy_to_personal_library(
                username=target_user,
                folder_path=folder_path,
                filename=filename,
                raw_bytes=raw_bytes,
                hub_api_url=hub_api_url,
                service_token=service_token,
                library_store=library,
            )
        except ValueError as exc:
            return _err(400, str(exc))
        except RuntimeError as exc:
            return _err(409, str(exc), "instance_sleeping")

        await asyncio.to_thread(
            audit.record,
            caller["actor"],
            "collab_save_to_library",
            collab_id,
            {"username": target_user, "rel_path": saved["rel_path"], "rev": fresh_doc["rev"]},
        )
        return {"ok": True, "collab_id": collab_id, "rev": fresh_doc["rev"], **saved}

    # ---- 2. 内部持久化回调（univer-collab → platform） ----

    async def post_internal_commit(request: Request, collab_id: str):
        expected = get_collab_internal_token(service_token)
        got = (request.headers.get("x-dsh-internal-token") or "").strip()
        if not expected or not got or not hmac.compare_digest(got, expected):
            return _err(403, "internal token required")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "invalid json")
        state = body.get("state") if isinstance(body, dict) else None
        actor = str((body or {}).get("actor") or "univer-collab")
        remote_rev = int((body or {}).get("rev") or 0) if isinstance(body, dict) else 0
        if not isinstance(state, dict):
            return _err(400, "state object required")
        try:
            res = await asyncio.to_thread(
                collab_store.commit_state,
                collab_id,
                state,
                actor=actor,
                min_rev=remote_rev,
            )
        except PermissionError as exc:
            return _err(403, str(exc), "room_locked")
        except KeyError as exc:
            return _err(404, str(exc))
        except ValueError as exc:
            return _err(400, str(exc))

        # 若该协同房挂在资料库共享项下，顺带刷新共享检索索引
        doc = await asyncio.to_thread(collab_store.get_doc, collab_id)
        if doc and doc.get("share_id"):
            try:
                raw_b, _ = await asyncio.to_thread(collab_store.export_bytes, collab_id)
                await asyncio.to_thread(
                    _shared_doc_sync_to_library,
                    library,
                    doc["share_id"],
                    doc["title"],
                    doc["title"],
                    f".{doc['doc_type']}",
                    raw_b,
                )
            except Exception:
                pass
        return {"ok": True, **res}

    # ---- 3. 浏览器同源反代入口 /services/platform/collab/view/{collab_id} + assets + WSS ----

    async def get_collab_view(request: Request, collab_id: str):
        user, src = await asyncio.to_thread(identify, request)
        if not user or src not in ("browser", "instance"):
            return _err(401, "请先登录平台后再打开协同文档")
        doc = await asyncio.to_thread(collab_store.get_doc, collab_id, include_state=True)
        if doc is None:
            return _err(404, f"协同文档不存在：{collab_id}")
        role = await asyncio.to_thread(collab_store.get_user_role, collab_id, user)
        if role is None:
            return _err(403, "您不在该协同文档的授权名单内，无权访问")

        read_only_param = (request.query_params.get("readOnly") or "").strip().lower() in ("1", "true", "yes")
        embedded_param = (request.query_params.get("embedded") or "").strip().lower() in ("1", "true", "yes")
        eff_role = "viewer" if (doc["locked"] or read_only_param or role != "editor") else "editor"
        real_name = (await asyncio.to_thread(display_name_fn, user)) or user

        ok_init = await _ensure_room_in_engine(engine, service_token, doc)
        if not ok_init:
            return _err(503, "平台协同同步服务（univer-collab）暂不可达，请稍后重试", "collab_engine_unavailable")

        public_base = service_path.rstrip("/") if request.url.path.startswith(service_path.rstrip("/") + "/") else ""
        resp = await _collab_engine_request(
            engine,
            service_token,
            "GET",
            f"/internal/view/{urllib.parse.quote(collab_id, safe='')}",
            extra_headers={
                "X-DSH-User": user,
                "X-DSH-Real-Name": urllib.parse.quote(real_name, safe=""),
                "X-DSH-Collab-Role": eff_role,
                "X-DSH-Collab-Locked": "1" if doc["locked"] else "0",
                "X-DSH-Public-Base": public_base,
                "X-DSH-Embedded": "1" if embedded_param else "0",
            },
            timeout_sec=10.0,
        )
        if resp is None or resp.status_code >= 500:
            return _err(502, "无法加载协同文档画布，请稍后重试", "collab_view_error")
        return HTMLResponse(
            content=resp.text,
            status_code=resp.status_code,
            headers={"Cache-Control": "no-store"},
        )

    async def get_collab_asset(request: Request, asset_path: str):
        clean_p = str(asset_path or "").strip().lstrip("/")
        if not clean_p or ".." in clean_p or not _SAFE_ASSET_RE.match(clean_p):
            return _err(400, "非法静态资源路径")
        base = get_univer_collab_url(engine)
        token = get_collab_internal_token(service_token)
        req_hdrs: dict[str, str] = {"X-DSH-Internal-Token": token}
        inm = (request.headers.get("if-none-match") or "").strip()
        if inm:
            req_hdrs["If-None-Match"] = inm
        client_ae = (request.headers.get("accept-encoding") or "").lower()
        req_hdrs["Accept-Encoding"] = "gzip" if "gzip" in client_ae else "identity"

        cli = get_shared_async_client()
        try:
            async with cli.stream(
                "GET",
                f"{base}/internal/assets/{clean_p}",
                headers=req_hdrs,
                timeout=15.0,
            ) as up_resp:
                status_code = up_resp.status_code
                etag = (up_resp.headers.get("etag") or "").strip()
                up_enc = (up_resp.headers.get("content-encoding") or "").strip().lower()
                ctype = (
                    up_resp.headers.get("content-type")
                    or mimetypes.guess_type(clean_p)[0]
                    or "application/octet-stream"
                )
                chunks: list[bytes] = []
                if status_code != 304:
                    async for chunk in up_resp.aiter_raw():
                        chunks.append(chunk)
                raw_body = b"".join(chunks)
        except httpx.HTTPError as exc:
            logger.debug("univer-collab asset %s fetch failed: %s", clean_p, exc)
            return _err(502, "协同画布静态资源服务不可达")

        resp_hdrs: dict[str, str] = {
            "Cache-Control": "public, max-age=86400" if status_code in (200, 304) else "no-store",
            "Vary": "Accept-Encoding",
        }
        if etag and status_code in (200, 304):
            resp_hdrs["ETag"] = etag
        if status_code == 304:
            return Response(status_code=304, headers=resp_hdrs)
        if up_enc == "gzip" and "gzip" in client_ae:
            resp_hdrs["Content-Encoding"] = "gzip"
        return Response(
            content=raw_body,
            status_code=status_code,
            media_type=ctype,
            headers=resp_hdrs,
        )

    async def ws_collab_proxy(websocket: WebSocket, collab_id: str):
        # 严格在 accept 前完成登录态与 collab_acl 鉴权，无权直接以 403 拒绝且绝不转发给 univer-collab
        try:
            user, src = await asyncio.to_thread(identify, websocket)
        except Exception:
            user, src = None, None
        if not user or src not in ("browser", "instance"):
            await websocket.close(code=4401)
            return
        doc = await asyncio.to_thread(collab_store.get_doc, collab_id, include_state=True)
        if doc is None:
            await websocket.close(code=4404)
            return
        role = await asyncio.to_thread(collab_store.get_user_role, collab_id, user)
        if role is None:
            await websocket.close(code=4403)
            return

        read_only_param = (websocket.query_params.get("readOnly") or "").strip().lower() in ("1", "true", "yes")
        eff_role = "viewer" if (doc["locked"] or read_only_param or role != "editor") else "editor"
        real_name = (await asyncio.to_thread(display_name_fn, user)) or user

        ok_init = await _ensure_room_in_engine(engine, service_token, doc)
        if not ok_init:
            await websocket.close(code=1013)
            return

        try:
            import websockets
        except ImportError:
            logger.error("websockets package missing; cannot proxy collab WebSocket")
            await websocket.close(code=1011)
            return

        http_base = get_univer_collab_url(engine)
        if http_base.startswith("https://"):
            ws_base = "wss://" + http_base[len("https://") :]
        elif http_base.startswith("http://"):
            ws_base = "ws://" + http_base[len("http://") :]
        else:
            ws_base = "ws://" + http_base
        ws_url = f"{ws_base}/internal/ws/{urllib.parse.quote(collab_id, safe='')}"
        hdrs = {
            "X-DSH-Internal-Token": get_collab_internal_token(service_token),
            "X-DSH-User": user,
            "X-DSH-Real-Name": urllib.parse.quote(real_name, safe=""),
            "X-DSH-Collab-Role": eff_role,
            "X-DSH-Collab-Locked": "1" if doc["locked"] else "0",
        }
        connect_params = inspect.signature(websockets.connect).parameters
        connect_kwargs: dict[str, Any] = {"max_size": 16 * 1024 * 1024}
        if "additional_headers" in connect_params:
            connect_kwargs["additional_headers"] = hdrs
        else:
            connect_kwargs["extra_headers"] = hdrs

        await websocket.accept()
        try:
            async with websockets.connect(ws_url, **connect_kwargs) as upstream:
                async def _client_to_upstream():
                    try:
                        while True:
                            msg = await websocket.receive()
                            if msg.get("type") == "websocket.disconnect":
                                break
                            if msg.get("bytes") is not None:
                                await upstream.send(msg["bytes"])
                            elif msg.get("text") is not None:
                                await upstream.send(msg["text"])
                    except WebSocketDisconnect:
                        pass
                    except Exception:
                        pass

                async def _upstream_to_client():
                    try:
                        async for payload in upstream:
                            if isinstance(payload, (bytes, bytearray)):
                                await websocket.send_bytes(bytes(payload))
                            else:
                                await websocket.send_text(str(payload))
                    except Exception:
                        pass

                t1 = asyncio.create_task(_client_to_upstream())
                t2 = asyncio.create_task(_upstream_to_client())
                done, pending = await asyncio.wait({t1, t2}, return_when=asyncio.FIRST_COMPLETED)
                for p in pending:
                    p.cancel()
                for d in done:
                    try:
                        d.result()
                    except Exception:
                        pass
        except Exception as exc:
            logger.debug("collab ws proxy error for %s: %s", collab_id, exc)
        finally:
            try:
                await websocket.close()
            except Exception:
                pass

    # ---- 4. 资料库轻量化「共享协同」路由 /api/library/shares/* ----

    async def get_library_shares(request: Request):
        user, err = await asyncio.to_thread(_auth_human, request)
        if err:
            return err
        assert user is not None
        data = await asyncio.to_thread(share_store.list_for_user, user)
        return {"ok": True, **data}

    async def post_library_shares(request: Request):
        user, err = await asyncio.to_thread(_auth_human, request)
        if err:
            return err
        assert user is not None

        ctype = (request.headers.get("content-type") or "").lower()
        kind = "file"
        source_rel_path = ""
        title = ""
        filename = ""
        raw_bytes: bytes | None = None
        raw_acl: list[dict[str, Any]] = []
        dept_ids: list[str] = []
        dept_role = "viewer"
        initial_files: list[dict[str, Any]] = []

        if ctype.startswith("multipart/form-data"):
            form = await request.form()
            kind = str(form.get("kind") or "file").strip()
            source_rel_path = str(form.get("source_rel_path") or "").strip()
            title = str(form.get("title") or "").strip()
            up_file = form.get("file")
            if up_file is not None and hasattr(up_file, "read"):
                raw_bytes = await up_file.read()
                filename = str(getattr(up_file, "filename", "") or "").strip()
            acl_s = str(form.get("acl") or "").strip()
            if acl_s:
                try:
                    raw_acl = json.loads(acl_s)
                except Exception:
                    return _err(400, "acl 必须是合法 JSON 数组")
            dept_s = str(form.get("dept_ids") or "").strip()
            if dept_s:
                try:
                    dept_ids = json.loads(dept_s)
                except Exception:
                    return _err(400, "dept_ids 必须是合法 JSON 数组")
            dept_role = str(form.get("dept_role") or "viewer").strip()
        else:
            try:
                body = await request.json()
            except Exception:
                return _err(400, "请求体必须是合法 JSON")
            if not isinstance(body, dict):
                return _err(400, "请求体必须是 JSON 对象")
            kind = str(body.get("kind") or "file").strip()
            source_rel_path = str(body.get("source_rel_path") or "").strip()
            title = str(body.get("title") or "").strip()
            filename = str(body.get("filename") or title or "").strip()
            if isinstance(body.get("acl"), list):
                raw_acl = body["acl"]
            if isinstance(body.get("dept_ids"), list):
                dept_ids = [str(x) for x in body["dept_ids"] if x]
            dept_role = str(body.get("dept_role") or "viewer").strip()
            if isinstance(body.get("initial_files"), list):
                initial_files = body["initial_files"]
            b64 = str(body.get("content_b64") or "").strip()
            if b64:
                try:
                    raw_bytes = base64.b64decode(b64, validate=True)
                except Exception:
                    return _err(400, "content_b64 不是有效的 Base64")

        try:
            expanded_acl = await asyncio.to_thread(
                expand_acl_entries,
                engine,
                raw_acl,
                dept_ids=dept_ids,
                dept_role=dept_role,
            )
            share = await asyncio.to_thread(
                share_store.create_share,
                owner_username=user,
                kind=kind,
                source_rel_path=source_rel_path,
                title=title or filename or source_rel_path,
                acl_entries=expanded_acl,
                raw_bytes=raw_bytes,
                filename=filename,
                initial_files=initial_files,
            )
        except ValueError as exc:
            return _err(400, str(exc))

        if share.get("collab_id"):
            doc = await asyncio.to_thread(collab_store.get_doc, share["collab_id"], include_state=True)
            if doc:
                await _ensure_room_in_engine(engine, service_token, doc)
                raw_b, _ = await asyncio.to_thread(collab_store.export_bytes, share["collab_id"])
                await asyncio.to_thread(
                    _shared_doc_sync_to_library,
                    library,
                    share["share_id"],
                    share["title"],
                    share["title"],
                    f".{doc['doc_type']}",
                    raw_b,
                )

        await asyncio.to_thread(
            audit.record,
            user,
            "library_share_create",
            share["share_id"],
            {"kind": share["kind"], "title": share["title"], "members": len(share["acl"])},
        )
        return {"ok": True, "share": share}

    async def get_library_share_detail(request: Request, share_id: str):
        user, err = await asyncio.to_thread(_auth_human, request)
        if err:
            return err
        assert user is not None
        share, role = await asyncio.to_thread(share_store.get_share_role, share_id, user)
        if share is None:
            return _err(404, f"共享项不存在：{share_id}")
        if role is None:
            return _err(403, "您无权访问该共享项或共享已被属主收回")
        files = await asyncio.to_thread(share_store.list_files, share_id)
        out = dict(share)
        out["my_role"] = role
        if role != "owner":
            out["member_count"] = len(out["acl"])
            out["acl"] = [a for a in out["acl"] if a["username"] == user]
        return {"ok": True, "share": out, "files": files}

    async def put_library_share_acl(request: Request, share_id: str):
        user, err = await asyncio.to_thread(_auth_human, request)
        if err:
            return err
        assert user is not None
        share = await asyncio.to_thread(share_store.get_share, share_id)
        if share is None:
            return _err(404, f"共享项不存在：{share_id}")
        if share["owner_username"] != user and "platform-admin" not in roles_of(user):
            return _err(403, "仅共享属主可修改共享成员与权限")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "请求体必须是合法 JSON")
        if not isinstance(body, dict):
            return _err(400, "请求体必须是 JSON 对象")
        raw_acl = body.get("acl") if isinstance(body.get("acl"), list) else []
        dept_ids = [str(x) for x in (body.get("dept_ids") or []) if x] if isinstance(body.get("dept_ids"), list) else []
        dept_role = str(body.get("dept_role") or "viewer").strip()
        try:
            expanded = await asyncio.to_thread(
                expand_acl_entries, engine, raw_acl, dept_ids=dept_ids, dept_role=dept_role
            )
            updated, removed, linked_cids = await asyncio.to_thread(
                share_store.update_acl, share_id, acl_entries=expanded, actor=user
            )
        except ValueError as exc:
            return _err(400, str(exc))

        for cid in linked_cids:
            doc = await asyncio.to_thread(collab_store.get_doc, cid)
            if doc:
                await _push_room_control(
                    engine,
                    service_token,
                    cid,
                    locked=doc["locked"],
                    acl=doc["acl"],
                    removed_users=removed,
                )
        await asyncio.to_thread(
            audit.record,
            user,
            "library_share_update",
            share_id,
            {"members": len(updated["acl"]), "removed": len(removed)},
        )
        return {"ok": True, "share": updated, "removed_users": removed}

    async def delete_library_share(request: Request, share_id: str):
        user, err = await asyncio.to_thread(_auth_human, request)
        if err:
            return err
        assert user is not None
        share = await asyncio.to_thread(share_store.get_share, share_id)
        if share is None:
            return _err(404, f"共享项不存在：{share_id}")
        if share["owner_username"] != user and "platform-admin" not in roles_of(user):
            return _err(403, "仅共享属主可收回共享")
        updated, removed, linked_cids = await asyncio.to_thread(share_store.revoke_share, share_id, actor=user)
        try:
            await asyncio.to_thread(library.purge_space, f"shared:{share_id}")
        except Exception:
            pass
        for cid in linked_cids:
            doc = await asyncio.to_thread(collab_store.get_doc, cid)
            if doc:
                await _push_room_control(
                    engine,
                    service_token,
                    cid,
                    locked=doc["locked"],
                    acl=doc["acl"],
                    removed_users=removed,
                )
        await asyncio.to_thread(
            audit.record,
            user,
            "library_share_revoke",
            share_id,
            {"removed": len(removed)},
        )
        return {"ok": True, "share_id": share_id, "revoked": True, "removed_users": removed}

    async def get_share_files(request: Request, share_id: str):
        user, err = await asyncio.to_thread(_auth_human, request)
        if err:
            return err
        assert user is not None
        share, role = await asyncio.to_thread(share_store.get_share_role, share_id, user)
        if share is None:
            return _err(404, f"共享项不存在：{share_id}")
        if role is None:
            return _err(403, "您无权查看该共享文件夹或权限已被收回")
        files = await asyncio.to_thread(share_store.list_files, share_id)
        return {"ok": True, "share_id": share_id, "my_role": role, "files": files}

    async def post_share_files(request: Request, share_id: str):
        user, err = await asyncio.to_thread(_auth_human, request)
        if err:
            return err
        assert user is not None
        share, role = await asyncio.to_thread(share_store.get_share_role, share_id, user)
        if share is None:
            return _err(404, f"共享项不存在：{share_id}")
        if role not in ("owner", "editor"):
            return _err(403, "您没有该共享文件夹的协同编辑权限，无法上传或新建文件")

        ctype = (request.headers.get("content-type") or "").lower()
        filename = ""
        rel_dir = ""
        create_blank_type = ""
        raw_bytes: bytes | None = None

        if ctype.startswith("multipart/form-data"):
            form = await request.form()
            up_file = form.get("file")
            if up_file is None or not hasattr(up_file, "read"):
                return _err(400, "上传请求缺少 file 字段")
            raw_bytes = await up_file.read()
            filename = str(form.get("filename") or getattr(up_file, "filename", "") or "").strip()
            rel_dir = str(form.get("rel_dir") or "").strip()
        else:
            try:
                body = await request.json()
            except Exception:
                return _err(400, "请求体必须是合法 JSON 或 multipart/form-data")
            if not isinstance(body, dict):
                return _err(400, "请求体必须是 JSON 对象")
            filename = str(body.get("filename") or body.get("title") or "").strip()
            rel_dir = str(body.get("rel_dir") or "").strip()
            if str(body.get("mode") or "").strip().lower() == "create_blank" or body.get("create_blank_type"):
                create_blank_type = str(body.get("create_blank_type") or body.get("doc_type") or "docx").strip()
            else:
                b64 = str(body.get("content_b64") or "").strip()
                if b64:
                    try:
                        raw_bytes = base64.b64decode(b64, validate=True)
                    except Exception:
                        return _err(400, "content_b64 不是有效的 Base64")
                else:
                    raw_bytes = str(body.get("text_content") or "").encode("utf-8")

        if not filename:
            return _err(400, "缺少文件名（filename/title）")

        try:
            rec = await asyncio.to_thread(
                share_store.add_file,
                share_id=share_id,
                actor=user,
                filename=filename,
                raw_bytes=raw_bytes,
                rel_dir=rel_dir,
                create_blank_type=create_blank_type,
            )
        except ValueError as exc:
            return _err(400, str(exc))

        if rec.get("collab_id"):
            doc = await asyncio.to_thread(collab_store.get_doc, rec["collab_id"], include_state=True)
            if doc:
                await _ensure_room_in_engine(engine, service_token, doc)

        try:
            file_bytes = await asyncio.to_thread(share_store.read_file_bytes, rec)
            await asyncio.to_thread(
                _shared_doc_sync_to_library,
                library,
                share_id,
                rec["rel_path"],
                rec["title"],
                rec["ext"],
                file_bytes,
            )
        except Exception:
            pass

        await asyncio.to_thread(
            audit.record,
            user,
            "library_share_file_upload",
            f"{share_id}/{rec['file_id']}",
            {"rel_path": rec["rel_path"], "is_collab": rec["is_collab"], "size_bytes": rec["size_bytes"]},
        )
        return {"ok": True, "file": rec}

    async def get_share_file_download(request: Request, share_id: str, file_id: str):
        user, err = await asyncio.to_thread(_auth_human, request)
        if err:
            return err
        assert user is not None
        share, role = await asyncio.to_thread(share_store.get_share_role, share_id, user)
        if share is None:
            return _err(404, f"共享项不存在：{share_id}")
        if role is None:
            return _err(403, "您无权访问该共享文件或权限已被收回")
        rec = await asyncio.to_thread(share_store.get_file, share_id, file_id)
        if rec is None:
            return _err(404, f"共享文件不存在：{file_id}")
        if rec.get("collab_id"):
            await _pull_live_room_if_newer(engine, service_token, collab_store, rec["collab_id"])
        try:
            raw = await asyncio.to_thread(share_store.read_file_bytes, rec)
        except FileNotFoundError:
            return _err(404, "共享文件实体已丢失")
        ext = os.path.splitext(str(rec.get("title") or "").lower())[1]
        is_active_web = ext in _ACTIVE_WEB_EXTS
        ctype = (
            "application/octet-stream"
            if is_active_web
            else (mimetypes.guess_type(rec["title"])[0] or "application/octet-stream")
        )
        inline = (not is_active_web) and (
            (request.query_params.get("inline") or "").strip().lower() in ("1", "true", "yes")
        )
        disp = "inline" if inline else _content_disposition_attachment(rec["title"])
        return Response(
            content=raw,
            media_type=ctype,
            headers={
                "Content-Disposition": disp,
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    async def delete_share_file(request: Request, share_id: str, file_id: str):
        user, err = await asyncio.to_thread(_auth_human, request)
        if err:
            return err
        assert user is not None
        share, role = await asyncio.to_thread(share_store.get_share_role, share_id, user)
        if share is None:
            return _err(404, f"共享项不存在：{share_id}")
        if role not in ("owner", "editor"):
            return _err(403, "您没有删除该共享文件的权限")
        deleted = await asyncio.to_thread(share_store.delete_file, share_id, file_id, actor=user)
        if not deleted:
            return _err(404, f"共享文件不存在：{file_id}")
        await asyncio.to_thread(
            audit.record,
            user,
            "library_share_file_delete",
            f"{share_id}/{file_id}",
            {},
        )
        return {"ok": True, "file_id": file_id}

    async def post_share_file_save_to_library(request: Request, share_id: str, file_id: str):
        user, err = await asyncio.to_thread(_auth_human, request)
        if err:
            return err
        assert user is not None
        share, role = await asyncio.to_thread(share_store.get_share_role, share_id, user)
        if share is None:
            return _err(404, f"共享项不存在：{share_id}")
        if role is None:
            return _err(403, "您无权访问该共享文件或权限已被收回")
        rec = await asyncio.to_thread(share_store.get_file, share_id, file_id)
        if rec is None:
            return _err(404, f"共享文件不存在：{file_id}")
        body: dict[str, Any] = {}
        try:
            raw_b = await request.body()
            if raw_b:
                body = json.loads(raw_b.decode("utf-8"))
        except Exception:
            pass
        if rec.get("collab_id"):
            await _pull_live_room_if_newer(engine, service_token, collab_store, rec["collab_id"])
        raw_bytes = await asyncio.to_thread(share_store.read_file_bytes, rec)
        folder_path = str(body.get("folder_path") or "个人上传与笔记").strip()
        filename = str(body.get("filename") or rec["title"]).strip()
        try:
            saved = await _write_copy_to_personal_library(
                username=user,
                folder_path=folder_path,
                filename=filename,
                raw_bytes=raw_bytes,
                hub_api_url=hub_api_url,
                service_token=service_token,
                library_store=library,
            )
        except ValueError as exc:
            return _err(400, str(exc))
        except RuntimeError as exc:
            return _err(409, str(exc), "instance_sleeping")
        await asyncio.to_thread(
            audit.record,
            user,
            "collab_save_to_library",
            f"{share_id}/{file_id}",
            {"username": user, "rel_path": saved["rel_path"]},
        )
        return {"ok": True, **saved}

    # 注册开放协同文档路由（必须在 open_gateway 通用 /{service_id}/{action_path:path} 之前挂载）
    app.add_api_route(prefix + "/api/open/v1/collab/docs", post_create_collab_doc, methods=["POST"])
    app.add_api_route(prefix + "/api/open/v1/collab/docs/{collab_id}", get_collab_doc, methods=["GET"])
    app.add_api_route(prefix + "/api/open/v1/collab/docs/{collab_id}/acl", put_collab_acl, methods=["PUT"])
    app.add_api_route(prefix + "/api/open/v1/collab/docs/{collab_id}/state", post_collab_state, methods=["POST"])
    app.add_api_route(prefix + "/api/open/v1/collab/docs/{collab_id}/export", get_collab_export, methods=["GET"])
    app.add_api_route(prefix + "/api/open/v1/collab/docs/{collab_id}/snapshots", get_collab_snapshots, methods=["GET"])
    app.add_api_route(prefix + "/api/open/v1/collab/docs/{collab_id}/snapshots", post_collab_snapshot, methods=["POST"])
    app.add_api_route(prefix + "/api/open/v1/collab/docs/{collab_id}/rollback", post_collab_rollback, methods=["POST"])
    app.add_api_route(
        prefix + "/api/open/v1/collab/docs/{collab_id}/save-to-library",
        post_collab_save_to_library,
        methods=["POST"],
    )

    # 内部持久化回调
    app.add_api_route(prefix + "/api/internal/collab/docs/{collab_id}/commit", post_internal_commit, methods=["POST"])

    # 浏览器同源反代入口 + 静态资源 + WebSocket
    app.add_api_route(prefix + "/collab/view/{collab_id}", get_collab_view, methods=["GET"])
    app.add_api_route(prefix + "/collab/assets/{asset_path:path}", get_collab_asset, methods=["GET"])
    app.add_api_websocket_route(prefix + "/collab/ws/{collab_id}", ws_collab_proxy)

    # 资料库原地共享协同路由
    app.add_api_route(prefix + "/api/library/shares", get_library_shares, methods=["GET"])
    app.add_api_route(prefix + "/api/library/shares", post_library_shares, methods=["POST"])
    app.add_api_route(prefix + "/api/library/shares/{share_id}", get_library_share_detail, methods=["GET"])
    app.add_api_route(prefix + "/api/library/shares/{share_id}/acl", put_library_share_acl, methods=["PUT"])
    app.add_api_route(prefix + "/api/library/shares/{share_id}", delete_library_share, methods=["DELETE"])
    app.add_api_route(prefix + "/api/library/shares/{share_id}/files", get_share_files, methods=["GET"])
    app.add_api_route(prefix + "/api/library/shares/{share_id}/files", post_share_files, methods=["POST"])
    app.add_api_route(
        prefix + "/api/library/shares/{share_id}/files/{file_id}/download",
        get_share_file_download,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/library/shares/{share_id}/files/{file_id}",
        delete_share_file,
        methods=["DELETE"],
    )
    app.add_api_route(
        prefix + "/api/library/shares/{share_id}/files/{file_id}/save-to-library",
        post_share_file_save_to_library,
        methods=["POST"],
    )
