"""三合一「内网软件与依赖源中心」底层制品存储与只读门面微服务（deploy/pypi/app.py）。

物理双端口隔离架构（单进程 asyncio 并发托管）：
- 0.0.0.0:8080（public_app，物理只读）：
  * 仅放行 GET / HEAD，任何 POST / PUT / DELETE / PATCH 一律直接返回 403；
  * PEP 503 Python Simple Index（兼容 /simple/*、/pypi/simple/*、/services/pypi/simple/*）；
  * Node npm 同源只读反向代理（/npm/* -> verdaccio:4873，保留 @scope%2fname 编码并动态重写 tarball 地址）；
  * 通用驱动与离线工具直链下载（/artifacts/{category}/{filename}）。
- 0.0.0.0:8081（admin_app，仅 dsh-web-internal 内网受控管理口）：
  * 强制常量时间校验 Authorization: Bearer ${DSH_PLATFORM_API_TOKEN}，缺失或错误一律 403；
  * 提供 Python 轮子/源码包与四类通用驱动工具包的原子校验入库、元数据索引与移除接口。
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from email.parser import Parser as EmailHeaderParser
import hashlib
import html
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import tarfile
import tempfile
import threading
import urllib.parse
import zipfile

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from packaging.version import InvalidVersion, Version

READONLY_FORBIDDEN_MSG = "只读制品源端口禁止写入，请由平台管理员在运营管理台操作"

MAX_PYPI_FILE_BYTES = 200 * 1024 * 1024
MAX_ARTIFACT_FILE_BYTES = 300 * 1024 * 1024
_META_ENTRY_MAX_BYTES = 2 * 1024 * 1024

_PYPI_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,180}\.(whl|tar\.gz)$")
_PKG_DIST_NAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$")
_ARTIFACT_FILENAME_RE = re.compile(r"^[A-Za-z0-9\u4e00-\u9fa5][A-Za-z0-9._+\u4e00-\u9fa5-]{0,119}$")

ARTIFACT_CATEGORIES = [
    {"id": "db-drivers", "label": "数据库客户端与驱动"},
    {"id": "runtimes", "label": "开发运行时与安装包"},
    {"id": "cli-tools", "label": "命令行与编辑器插件"},
    {"id": "fonts-docs", "label": "字体与办公组件"},
]
ARTIFACT_CATEGORY_MAP = {c["id"]: c["label"] for c in ARTIFACT_CATEGORIES}

_SEED_ARTIFACT_META = {
    "dsh-offline-helper-1.0.0.tar.gz": {
        "version": "1.0.0",
        "description": "信通千问内网 pip / npm 软件源本机终端一键配置脚本与离线排障说明",
    }
}


def normalize_pep503(name: str) -> str:
    """PEP 503 项目名称归一化：连续的 - / _ / . 折叠为单个 - 并转小写。"""
    return re.sub(r"[-_.]+", "-", str(name or "").strip()).lower().strip("-")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_version_key(ver_str: str):
    try:
        return (1, Version(str(ver_str or "0")))
    except InvalidVersion:
        return (0, str(ver_str or ""))


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        while True:
            chunk = fp.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def validate_pypi_filename(filename: str) -> str:
    clean = str(filename or "").strip()
    if (
        not clean
        or "/" in clean
        or "\\" in clean
        or ".." in clean
        or "\x00" in clean
        or not _PYPI_FILENAME_RE.match(clean)
    ):
        raise ValueError(f"非法的 Python 包文件名: {filename!r}（仅允许标准 .whl 或 .tar.gz 文件）")
    return clean


def validate_artifact_filename(filename: str) -> str:
    clean = str(filename or "").strip()
    if (
        not clean
        or clean in (".", "..")
        or "/" in clean
        or "\\" in clean
        or ".." in clean
        or "\x00" in clean
        or not _ARTIFACT_FILENAME_RE.match(clean)
    ):
        raise ValueError(f"非法的离线工具文件名: {filename!r}")
    return clean


def extract_python_pkg_metadata(filename: str, data: bytes) -> dict:
    """校验并提取 .whl（*.dist-info/METADATA）或 .tar.gz（PKG-INFO）核心元数据。"""
    clean_name = validate_pypi_filename(filename)
    if not data:
        raise ValueError("上传的 Python 包文件为空")
    if len(data) > MAX_PYPI_FILE_BYTES:
        raise ValueError("单个 Python 包体积不能超过 200MB")

    raw_meta_text = ""
    lower_fn = clean_name.lower()
    if lower_fn.endswith(".whl"):
        # PEP 427: {distribution}-{version}(-{build tag})?-{python tag}-{abi tag}-{platform tag}.whl
        stem = clean_name[:-4]
        parts = stem.split("-")
        if len(parts) < 5:
            raise ValueError(f"非法的 Wheel 命名格式（不符合 PEP 427 五段式规范）: {clean_name}")
        try:
            zf = zipfile.ZipFile(io.BytesIO(data))
        except Exception as exc:
            raise ValueError(f"损坏或非法的 .whl ZIP 归档: {clean_name}") from exc
        with zf:
            meta_candidates: list[zipfile.ZipInfo] = []
            for info in zf.infolist():
                entry = info.filename.replace("\\", "/")
                if "\x00" in entry or entry.startswith("/") or ".." in entry.split("/"):
                    raise ValueError(f"Wheel 归档内包含越界路径: {info.filename}")
                segs = [s for s in entry.split("/") if s]
                if len(segs) == 2 and segs[0].endswith(".dist-info") and segs[1] == "METADATA":
                    meta_candidates.append(info)
            if not meta_candidates:
                raise ValueError(f"Wheel 包缺少标准 *.dist-info/METADATA 元数据文件: {clean_name}")
            chosen = meta_candidates[0]
            if chosen.file_size > _META_ENTRY_MAX_BYTES:
                raise ValueError("Wheel METADATA 体积异常超限")
            with zf.open(chosen, "r") as fp:
                raw_bytes = fp.read(_META_ENTRY_MAX_BYTES + 1)
            if len(raw_bytes) > _META_ENTRY_MAX_BYTES:
                raise ValueError("Wheel METADATA 解压体积超限")
            raw_meta_text = raw_bytes.decode("utf-8", errors="replace")
    elif lower_fn.endswith(".tar.gz"):
        try:
            tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")
        except Exception as exc:
            raise ValueError(f"损坏或非法的 .tar.gz 源码包归档: {clean_name}") from exc
        with tf:
            pkg_info_member = None
            best_depth = 999
            for m in tf.getmembers():
                entry = m.name.replace("\\", "/").lstrip("./")
                if (
                    "\x00" in m.name
                    or m.name.startswith("/")
                    or ".." in m.name.replace("\\", "/").split("/")
                    or m.issym()
                    or m.islnk()
                    or m.isdev()
                    or m.isfifo()
                ):
                    raise ValueError(f"源码包内存在非法路径或特殊链接: {m.name}")
                if not m.isfile():
                    continue
                segs = [s for s in entry.split("/") if s]
                if segs and segs[-1] == "PKG-INFO" and len(segs) <= 2 and len(segs) < best_depth:
                    pkg_info_member = m
                    best_depth = len(segs)
            if pkg_info_member is None:
                raise ValueError(f"源码包缺少标准 PKG-INFO 元数据文件: {clean_name}")
            if pkg_info_member.size > _META_ENTRY_MAX_BYTES:
                raise ValueError("PKG-INFO 体积异常超限")
            fp = tf.extractfile(pkg_info_member)
            raw_bytes = fp.read(_META_ENTRY_MAX_BYTES + 1) if fp is not None else b""
            if len(raw_bytes) > _META_ENTRY_MAX_BYTES:
                raise ValueError("PKG-INFO 解压体积超限")
            raw_meta_text = raw_bytes.decode("utf-8", errors="replace")
    else:
        raise ValueError(f"仅支持 .whl 或 .tar.gz 格式: {clean_name}")

    headers = EmailHeaderParser().parsestr(raw_meta_text)
    pkg_name = str(headers.get("Name") or "").strip()
    pkg_ver = str(headers.get("Version") or "").strip()
    if not pkg_name or not _PKG_DIST_NAME_RE.match(pkg_name):
        raise ValueError(f"包元数据缺少合法的 Name 字段: {clean_name}")
    norm_name = normalize_pep503(pkg_name)
    if not norm_name:
        raise ValueError(f"包名称归一化为空: {clean_name}")
    try:
        parsed_ver = Version(pkg_ver)
    except InvalidVersion as exc:
        raise ValueError(f"包元数据 Version 字段不符合 PEP 440 规范 ({pkg_ver!r}): {clean_name}") from exc

    if lower_fn.endswith(".whl"):
        dist_seg = normalize_pep503(clean_name[:-4].split("-", 1)[0])
        if dist_seg != norm_name:
            raise ValueError(
                f"Wheel 文件名前缀 ({dist_seg}) 与内部 METADATA Name ({norm_name}) 不一致"
            )

    summary = str(headers.get("Summary") or "").strip()
    if summary.upper() == "UNKNOWN":
        summary = ""
    req_py = str(headers.get("Requires-Python") or "").strip()
    if req_py.upper() == "UNKNOWN":
        req_py = ""

    return {
        "filename": clean_name,
        "name": pkg_name,
        "normalized_name": norm_name,
        "version": str(parsed_ver),
        "summary": summary[:400],
        "requires_python": req_py[:120],
    }


class MirrorStorage:
    """线程安全的本地持久卷（/data）制品与元数据存储。"""

    def __init__(
        self,
        data_dir: str | Path,
        *,
        seed_pypi_dir: str | Path | None = None,
        seed_artifacts_dir: str | Path | None = None,
    ):
        self.data_dir = Path(data_dir).resolve()
        self.packages_dir = self.data_dir / "packages"
        self.artifacts_dir = self.data_dir / "artifacts"
        self.metadata_path = self.data_dir / "metadata.json"
        self.seed_pypi_dir = Path(seed_pypi_dir) if seed_pypi_dir else Path("/opt/pypi-seed")
        self.seed_artifacts_dir = (
            Path(seed_artifacts_dir) if seed_artifacts_dir else Path("/opt/artifacts-seed")
        )
        self._lock = threading.RLock()
        self._ensure_dirs()
        self.ensure_seeded()

    def _ensure_dirs(self) -> None:
        self.packages_dir.mkdir(parents=True, exist_ok=True)
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        for cat in ARTIFACT_CATEGORY_MAP:
            (self.artifacts_dir / cat).mkdir(parents=True, exist_ok=True)

    def _load_meta_unlocked(self) -> dict:
        if self.metadata_path.is_file():
            try:
                raw = json.loads(self.metadata_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    raw.setdefault("pypi_files", {})
                    raw.setdefault("artifacts", {})
                    if not isinstance(raw.get("deleted_seeds"), list):
                        raw["deleted_seeds"] = []
                    if not isinstance(raw.get("deleted_artifact_seeds"), list):
                        raw["deleted_artifact_seeds"] = []
                    return raw
            except Exception:
                pass
        return {
            "pypi_files": {},
            "artifacts": {},
            "deleted_seeds": [],
            "deleted_artifact_seeds": [],
        }

    def _save_meta_unlocked(self, meta: dict) -> None:
        fd, tmp = tempfile.mkstemp(dir=str(self.data_dir), prefix=".metadata-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fp:
                json.dump(meta, fp, ensure_ascii=False, indent=2)
            os.replace(tmp, self.metadata_path)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def ensure_seeded(self) -> None:
        """启动期按文件名差量同步镜像内置种子轮子与离线工具至持久卷（跳过 deleted_seeds），并与磁盘文件对齐索引。"""
        with self._lock:
            meta = self._load_meta_unlocked()
            changed = False

            deleted_seeds = {
                str(fn).strip()
                for fn in (meta.get("deleted_seeds") or [])
                if str(fn or "").strip()
            }
            pypi_marker = self.packages_dir / ".seeded_v1"
            if self.seed_pypi_dir.is_dir():
                for src in sorted(self.seed_pypi_dir.iterdir()):
                    if not src.is_file() or src.name.startswith("."):
                        continue
                    if not (src.name.endswith(".whl") or src.name.endswith(".tar.gz")):
                        continue
                    if src.name in deleted_seeds:
                        continue
                    dst = self.packages_dir / src.name
                    if not dst.exists():
                        shutil.copy2(src, dst)
                        changed = True
            if not pypi_marker.exists():
                pypi_marker.write_text(_now_iso() + "\n", encoding="utf-8")

            # 对齐 /data/packages 磁盘文件与 metadata.json
            pypi_files: dict[str, dict] = meta.get("pypi_files") or {}
            disk_pkg_names = set()
            for p in sorted(self.packages_dir.iterdir()):
                if not p.is_file() or p.name.startswith("."):
                    continue
                if not _PYPI_FILENAME_RE.match(p.name):
                    continue
                disk_pkg_names.add(p.name)
                st = p.stat()
                existing = pypi_files.get(p.name)
                if existing and existing.get("size") == st.st_size and existing.get("sha256"):
                    continue
                try:
                    raw = p.read_bytes()
                    parsed = extract_python_pkg_metadata(p.name, raw)
                    pypi_files[p.name] = {
                        **parsed,
                        "size": len(raw),
                        "sha256": _sha256_bytes(raw),
                        "uploaded_by": (existing or {}).get("uploaded_by") or "system-seed",
                        "uploaded_at": (existing or {}).get("uploaded_at") or _now_iso(),
                    }
                    changed = True
                except Exception:
                    continue

            for stale in list(pypi_files.keys()):
                if stale not in disk_pkg_names:
                    pypi_files.pop(stale, None)
                    changed = True
            meta["pypi_files"] = pypi_files

            deleted_art_seeds = {
                str(k).strip()
                for k in (meta.get("deleted_artifact_seeds") or [])
                if str(k or "").strip()
            }
            art_marker = self.artifacts_dir / ".seeded_v1"
            if self.seed_artifacts_dir.is_dir():
                for cat in ARTIFACT_CATEGORY_MAP:
                    cat_src = self.seed_artifacts_dir / cat
                    if not cat_src.is_dir():
                        continue
                    for src in sorted(cat_src.iterdir()):
                        if not src.is_file() or src.name.startswith("."):
                            continue
                        if f"{cat}/{src.name}" in deleted_art_seeds:
                            continue
                        dst = self.artifacts_dir / cat / src.name
                        if not dst.exists():
                            shutil.copy2(src, dst)
                            changed = True
            if not art_marker.exists():
                art_marker.write_text(_now_iso() + "\n", encoding="utf-8")

            artifacts_meta: dict[str, dict] = meta.get("artifacts") or {}
            disk_art_keys = set()
            for cat in ARTIFACT_CATEGORY_MAP:
                cat_dir = self.artifacts_dir / cat
                for p in sorted(cat_dir.iterdir()):
                    if not p.is_file() or p.name.startswith("."):
                        continue
                    if not _ARTIFACT_FILENAME_RE.match(p.name):
                        continue
                    key = f"{cat}/{p.name}"
                    disk_art_keys.add(key)
                    st = p.stat()
                    existing = artifacts_meta.get(key)
                    if existing and existing.get("size") == st.st_size and existing.get("sha256"):
                        continue
                    preset = _SEED_ARTIFACT_META.get(p.name) or {}
                    artifacts_meta[key] = {
                        "category": cat,
                        "filename": p.name,
                        "version": (existing or {}).get("version") or preset.get("version") or "1.0.0",
                        "description": (existing or {}).get("description") or preset.get("description") or "",
                        "size": st.st_size,
                        "sha256": _sha256_file(p),
                        "uploaded_by": (existing or {}).get("uploaded_by") or "system-seed",
                        "uploaded_at": (existing or {}).get("uploaded_at") or _now_iso(),
                    }
                    changed = True

            for stale_k in list(artifacts_meta.keys()):
                if stale_k not in disk_art_keys:
                    artifacts_meta.pop(stale_k, None)
                    changed = True
            meta["artifacts"] = artifacts_meta

            if changed or not self.metadata_path.exists():
                self._save_meta_unlocked(meta)

    def counts(self) -> tuple[int, int]:
        with self._lock:
            meta = self._load_meta_unlocked()
            return len(meta.get("pypi_files") or {}), len(meta.get("artifacts") or {})

    def save_pypi_package(self, filename: str, data: bytes, uploaded_by: str = "admin") -> dict:
        parsed = extract_python_pkg_metadata(filename, data)
        clean_fn = parsed["filename"]
        digest = _sha256_bytes(data)

        with self._lock:
            meta = self._load_meta_unlocked()
            pypi_files = meta.setdefault("pypi_files", {})
            existing = pypi_files.get(clean_fn)
            dest = (self.packages_dir / clean_fn).resolve()
            if dest.parent != self.packages_dir.resolve():
                raise ValueError("非法文件路径")
            if existing and dest.is_file():
                if existing.get("sha256") == digest:
                    return existing
                raise FileExistsError(
                    f"包文件 {clean_fn} 已存在且内容哈希不一致；同文件名禁止静默覆盖，请升级版本号或先移除旧文件"
                )

            fd, tmp = tempfile.mkstemp(dir=str(self.packages_dir), prefix=".pkg-", suffix=".tmp")
            try:
                with os.fdopen(fd, "wb") as fp:
                    fp.write(data)
                os.replace(tmp, dest)
            except Exception:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise

            entry = {
                **parsed,
                "size": len(data),
                "sha256": digest,
                "uploaded_by": str(uploaded_by or "admin")[:80],
                "uploaded_at": _now_iso(),
            }
            pypi_files[clean_fn] = entry
            if isinstance(meta.get("deleted_seeds"), list) and clean_fn in meta["deleted_seeds"]:
                meta["deleted_seeds"] = [x for x in meta["deleted_seeds"] if x != clean_fn]
            self._save_meta_unlocked(meta)
            return entry

    def delete_pypi_package(self, filename: str) -> dict | None:
        clean_fn = validate_pypi_filename(filename)
        with self._lock:
            dest = (self.packages_dir / clean_fn).resolve()
            if dest.parent != self.packages_dir.resolve():
                raise ValueError("非法文件路径")
            meta = self._load_meta_unlocked()
            pypi_files = meta.get("pypi_files") or {}
            existed_meta = pypi_files.pop(clean_fn, None)
            existed_file = dest.is_file()
            if existed_file:
                dest.unlink()
            if not existed_meta and not existed_file:
                return None
            is_seed = (self.seed_pypi_dir / clean_fn).is_file() or (
                (existed_meta or {}).get("uploaded_by") == "system-seed"
            )
            if is_seed:
                del_seeds = [str(x) for x in (meta.get("deleted_seeds") or []) if str(x or "").strip()]
                if clean_fn not in del_seeds:
                    del_seeds.append(clean_fn)
                meta["deleted_seeds"] = del_seeds
            self._save_meta_unlocked(meta)
            return existed_meta or {"filename": clean_fn}

    def list_pypi_projects(self) -> dict:
        with self._lock:
            meta = self._load_meta_unlocked()
            pypi_files = list((meta.get("pypi_files") or {}).values())

        grouped: dict[str, list[dict]] = {}
        total_bytes = 0
        for f in pypi_files:
            norm = f.get("normalized_name") or normalize_pep503(f.get("name") or "")
            if not norm:
                continue
            grouped.setdefault(norm, []).append(f)
            total_bytes += int(f.get("size") or 0)

        projects = []
        for norm in sorted(grouped.keys()):
            files = sorted(
                grouped[norm],
                key=lambda x: (_safe_version_key(x.get("version", "")), x.get("filename", "")),
                reverse=True,
            )
            latest = files[0]
            proj_bytes = sum(int(x.get("size") or 0) for x in files)
            updated_at = max((str(x.get("uploaded_at") or "") for x in files), default="")
            projects.append(
                {
                    "name": latest.get("name") or norm,
                    "normalized_name": norm,
                    "latest_version": latest.get("version") or "",
                    "summary": next((x.get("summary") for x in files if x.get("summary")), ""),
                    "requires_python": latest.get("requires_python") or "",
                    "file_count": len(files),
                    "total_bytes": proj_bytes,
                    "updated_at": updated_at,
                    "files": [
                        {
                            "filename": x["filename"],
                            "version": x.get("version") or "",
                            "summary": x.get("summary") or "",
                            "requires_python": x.get("requires_python") or "",
                            "size": int(x.get("size") or 0),
                            "sha256": x.get("sha256") or "",
                            "uploaded_by": x.get("uploaded_by") or "",
                            "uploaded_at": x.get("uploaded_at") or "",
                        }
                        for x in files
                    ],
                }
            )

        return {
            "stats": {
                "project_count": len(projects),
                "file_count": len(pypi_files),
                "total_bytes": total_bytes,
            },
            "projects": projects,
        }

    def list_project_files(self, project: str) -> tuple[str, list[dict]]:
        norm = normalize_pep503(project)
        if not norm:
            return "", []
        with self._lock:
            meta = self._load_meta_unlocked()
            matched = [
                x
                for x in (meta.get("pypi_files") or {}).values()
                if (x.get("normalized_name") or normalize_pep503(x.get("name") or "")) == norm
            ]
        matched.sort(key=lambda x: (_safe_version_key(x.get("version", "")), x.get("filename", "")))
        return norm, matched

    def resolve_pypi_file(self, filename: str) -> Path | None:
        clean_fn = validate_pypi_filename(filename)
        target = (self.packages_dir / clean_fn).resolve()
        if target.parent != self.packages_dir.resolve() or not target.is_file():
            return None
        return target

    def save_artifact_stream(
        self,
        *,
        category: str,
        filename: str,
        chunks,
        version: str = "",
        description: str = "",
        uploaded_by: str = "admin",
    ) -> dict:
        cat = str(category or "").strip()
        if cat not in ARTIFACT_CATEGORY_MAP:
            raise ValueError(f"不支持的离线工具分类: {cat!r}")
        clean_fn = validate_artifact_filename(filename)
        cat_dir = (self.artifacts_dir / cat).resolve()
        dest = (cat_dir / clean_fn).resolve()
        if dest.parent != cat_dir:
            raise ValueError("非法文件路径")

        fd, tmp = tempfile.mkstemp(dir=str(cat_dir), prefix=".art-", suffix=".tmp")
        h = hashlib.sha256()
        total = 0
        try:
            with os.fdopen(fd, "wb") as fp:
                for chunk in chunks:
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > MAX_ARTIFACT_FILE_BYTES:
                        raise ValueError("单个驱动或工具包体积不能超过 300MB")
                    h.update(chunk)
                    fp.write(chunk)
            if total == 0:
                raise ValueError("上传的离线工具包文件为空")
            with self._lock:
                os.replace(tmp, dest)
                meta = self._load_meta_unlocked()
                artifacts = meta.setdefault("artifacts", {})
                key = f"{cat}/{clean_fn}"
                entry = {
                    "category": cat,
                    "filename": clean_fn,
                    "version": str(version or "").strip()[:64],
                    "description": str(description or "").strip()[:500],
                    "size": total,
                    "sha256": h.hexdigest(),
                    "uploaded_by": str(uploaded_by or "admin")[:80],
                    "uploaded_at": _now_iso(),
                }
                artifacts[key] = entry
                if isinstance(meta.get("deleted_artifact_seeds"), list) and key in meta["deleted_artifact_seeds"]:
                    meta["deleted_artifact_seeds"] = [x for x in meta["deleted_artifact_seeds"] if x != key]
                self._save_meta_unlocked(meta)
                return {**entry, "category_label": ARTIFACT_CATEGORY_MAP[cat]}
        except Exception:
            try:
                if os.path.exists(tmp):
                    os.unlink(tmp)
            except OSError:
                pass
            raise

    def list_artifacts(self) -> dict:
        with self._lock:
            meta = self._load_meta_unlocked()
            raw_items = list((meta.get("artifacts") or {}).values())
        raw_items.sort(
            key=lambda x: (str(x.get("uploaded_at") or ""), str(x.get("filename") or "")),
            reverse=True,
        )
        total_bytes = sum(int(x.get("size") or 0) for x in raw_items)
        items = [
            {
                "category": x["category"],
                "category_label": ARTIFACT_CATEGORY_MAP.get(x["category"], x["category"]),
                "filename": x["filename"],
                "description": x.get("description") or "",
                "version": x.get("version") or "",
                "size": int(x.get("size") or 0),
                "sha256": x.get("sha256") or "",
                "uploaded_by": x.get("uploaded_by") or "",
                "uploaded_at": x.get("uploaded_at") or "",
            }
            for x in raw_items
            if x.get("category") in ARTIFACT_CATEGORY_MAP
        ]
        return {
            "categories": ARTIFACT_CATEGORIES,
            "stats": {
                "file_count": len(items),
                "total_bytes": total_bytes,
            },
            "items": items,
        }

    def delete_artifact(self, category: str, filename: str) -> dict | None:
        cat = str(category or "").strip()
        if cat not in ARTIFACT_CATEGORY_MAP:
            raise ValueError(f"不支持的离线工具分类: {cat!r}")
        clean_fn = validate_artifact_filename(filename)
        cat_dir = (self.artifacts_dir / cat).resolve()
        dest = (cat_dir / clean_fn).resolve()
        if dest.parent != cat_dir:
            raise ValueError("非法文件路径")
        with self._lock:
            meta = self._load_meta_unlocked()
            artifacts = meta.get("artifacts") or {}
            key = f"{cat}/{clean_fn}"
            existed_meta = artifacts.pop(key, None)
            existed_file = dest.is_file()
            if existed_file:
                dest.unlink()
            if not existed_meta and not existed_file:
                return None
            is_art_seed = (self.seed_artifacts_dir / cat / clean_fn).is_file() or (
                (existed_meta or {}).get("uploaded_by") == "system-seed"
            )
            if is_art_seed:
                del_arts = [str(x) for x in (meta.get("deleted_artifact_seeds") or []) if str(x or "").strip()]
                if key not in del_arts:
                    del_arts.append(key)
                meta["deleted_artifact_seeds"] = del_arts
            self._save_meta_unlocked(meta)
            return existed_meta or {"category": cat, "filename": clean_fn}

    def resolve_artifact_file(self, category: str, filename: str) -> Path | None:
        cat = str(category or "").strip()
        if cat not in ARTIFACT_CATEGORY_MAP:
            raise ValueError(f"不支持的离线工具分类: {cat!r}")
        clean_fn = validate_artifact_filename(filename)
        cat_dir = (self.artifacts_dir / cat).resolve()
        target = (cat_dir / clean_fn).resolve()
        if target.parent != cat_dir or not target.is_file():
            return None
        return target


def _has_traversal_in_raw_path(request: Request) -> bool:
    raw_bytes = request.scope.get("raw_path") or b""
    raw_str = raw_bytes.decode("latin-1") if raw_bytes else request.url.path
    decoded = urllib.parse.unquote(raw_str)
    if "\x00" in decoded or "\\" in decoded:
        return True
    return ".." in decoded.split("/")


def _derive_public_origin(request: Request, configured_origin: str = "") -> str:
    cfg = str(configured_origin or os.environ.get("DSH_PUBLIC_ORIGIN") or "").strip().rstrip("/")
    if cfg:
        return cfg
    proto = (
        request.headers.get("x-forwarded-proto") or request.url.scheme or "http"
    ).split(",")[0].strip()
    host = (
        request.headers.get("x-forwarded-host")
        or request.headers.get("host")
        or request.url.netloc
        or "127.0.0.1:8000"
    ).split(",")[0].strip()
    return f"{proto}://{host}".rstrip("/")


def create_apps(
    *,
    data_dir: str | Path | None = None,
    seed_pypi_dir: str | Path | None = None,
    seed_artifacts_dir: str | Path | None = None,
    npm_registry: str | None = None,
    admin_token: str | None = None,
    public_origin: str | None = None,
    npm_transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[FastAPI, FastAPI, MirrorStorage]:
    """构建 (:8080 public_app, :8081 admin_app, storage)，支持单测隔离注入。"""
    resolved_data = data_dir or os.environ.get("DSH_PYPI_DATA_DIR", "/data")
    storage = MirrorStorage(
        resolved_data,
        seed_pypi_dir=seed_pypi_dir,
        seed_artifacts_dir=seed_artifacts_dir,
    )

    def _npm_reg() -> str:
        return (
            npm_registry
            if npm_registry is not None
            else os.environ.get("DSH_NPM_REGISTRY", "http://verdaccio:4873")
        ).rstrip("/")

    def _expected_token() -> str:
        return (
            admin_token
            if admin_token is not None
            else os.environ.get("DSH_PLATFORM_API_TOKEN", "")
        ).strip()

    # =========================================================================
    # 1) :8080 物理只读门面（PEP 503 + /npm 只读反代 + /artifacts 直链下载）
    # =========================================================================
    pub = FastAPI(title="dsh-web-pypi-readonly", docs_url=None, redoc_url=None, openapi_url=None)

    @pub.middleware("http")
    async def _readonly_and_path_guard(request: Request, call_next):
        if request.method.upper() not in ("GET", "HEAD"):
            return JSONResponse({"error": READONLY_FORBIDDEN_MSG}, status_code=403)
        if _has_traversal_in_raw_path(request):
            return JSONResponse({"error": "非法路径请求"}, status_code=400)
        return await call_next(request)

    async def pub_healthz():
        pkg_cnt, art_cnt = storage.counts()
        return {"ok": True, "packages": pkg_cnt, "artifacts": art_cnt}

    for hp in ("/healthz", "/pypi/healthz", "/services/pypi/healthz"):
        pub.add_api_route(hp, pub_healthz, methods=["GET", "HEAD"])

    async def pep503_root(request: Request):
        summary = storage.list_pypi_projects()
        path = request.url.path
        trailing = path.endswith("/")
        last_seg = path.rstrip("/").rsplit("/", 1)[-1] or "simple"
        lines = [
            "<!DOCTYPE html>",
            "<html>",
            "<head><meta charset=\"utf-8\"><title>Simple Index</title></head>",
            "<body>",
            "<h1>Simple Index</h1>",
        ]
        for proj in summary["projects"]:
            norm = html.escape(proj["normalized_name"], quote=True)
            href = f"{norm}/" if trailing else f"{html.escape(last_seg, quote=True)}/{norm}/"
            lines.append(f'<a href="{href}">{norm}</a><br/>')
        lines.extend(["</body>", "</html>", ""])
        return HTMLResponse("\n".join(lines))

    for sp in (
        "/simple",
        "/simple/",
        "/pypi/simple",
        "/pypi/simple/",
        "/services/pypi/simple",
        "/services/pypi/simple/",
    ):
        pub.add_api_route(sp, pep503_root, methods=["GET", "HEAD"])

    async def pep503_project(project: str, request: Request):
        norm, files = storage.list_project_files(project)
        if not norm or not files:
            return HTMLResponse("<!DOCTYPE html><html><body>Not Found</body></html>", status_code=404)
        trailing = request.url.path.endswith("/")
        rel_prefix = "../../packages/" if trailing else "../packages/"
        esc_proj = html.escape(norm, quote=True)
        lines = [
            "<!DOCTYPE html>",
            "<html>",
            f"<head><meta charset=\"utf-8\"><title>Links for {esc_proj}</title></head>",
            "<body>",
            f"<h1>Links for {esc_proj}</h1>",
        ]
        for f in files:
            esc_fn = html.escape(f["filename"], quote=True)
            url_fn = urllib.parse.quote(f["filename"], safe="._+-")
            sha = html.escape(f.get("sha256") or "", quote=True)
            req_py = str(f.get("requires_python") or "").strip()
            req_attr = (
                f' data-requires-python="{html.escape(req_py, quote=True)}"'
                if req_py
                else ""
            )
            lines.append(
                f'<a href="{rel_prefix}{url_fn}#sha256={sha}"{req_attr}>{esc_fn}</a><br/>'
            )
        lines.extend(["</body>", "</html>", ""])
        return HTMLResponse("\n".join(lines))

    for pp in (
        "/simple/{project}",
        "/simple/{project}/",
        "/pypi/simple/{project}",
        "/pypi/simple/{project}/",
        "/services/pypi/simple/{project}",
        "/services/pypi/simple/{project}/",
    ):
        pub.add_api_route(pp, pep503_project, methods=["GET", "HEAD"])

    async def pep503_download(filename: str):
        try:
            target = storage.resolve_pypi_file(filename)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        if target is None:
            return JSONResponse({"error": "package file not found"}, status_code=404)
        media = "application/zip" if target.name.endswith(".whl") else "application/gzip"
        return FileResponse(target, media_type=media, filename=target.name)

    for dp in (
        "/packages/{filename:path}",
        "/pypi/packages/{filename:path}",
        "/services/pypi/packages/{filename:path}",
    ):
        pub.add_api_route(dp, pep503_download, methods=["GET", "HEAD"])

    async def npm_readonly_proxy(request: Request):
        raw_path_bytes = request.scope.get("raw_path") or request.url.path.encode("utf-8")
        raw_path = raw_path_bytes.decode("latin-1")
        for pfx in ("/services/pypi/npm/", "/services/pypi/npm", "/npm/", "/npm"):
            if raw_path.startswith(pfx):
                raw_rest = raw_path[len(pfx) :].lstrip("/")
                break
        else:
            raw_rest = ""

        decoded_rest = urllib.parse.unquote(raw_rest)
        if "\x00" in decoded_rest or "\\" in decoded_rest or ".." in decoded_rest.split("/"):
            return JSONResponse({"error": "非法 npm 请求路径"}, status_code=400)

        reg = _npm_reg()
        qs_bytes = request.scope.get("query_string") or b""
        qs_str = f"?{qs_bytes.decode('latin-1')}" if qs_bytes else ""
        upstream_url = httpx.URL(f"{reg}/{raw_rest}{qs_str}")

        fwd_headers = {}
        for k in ("accept", "if-none-match", "if-modified-since", "npm-command", "user-agent"):
            val = request.headers.get(k)
            if val:
                fwd_headers[k] = val
        # 禁止上游压缩 JSON 以便精确替换 tarball URL
        fwd_headers["accept-encoding"] = "identity"

        client = httpx.AsyncClient(timeout=30.0, transport=npm_transport)
        try:
            req = client.build_request(request.method.upper(), upstream_url, headers=fwd_headers)
            up_resp = await client.send(req, stream=True)
        except httpx.HTTPError as exc:
            await client.aclose()
            return JSONResponse({"error": f"上游 npm 源暂不可达: {exc}"}, status_code=502)

        ctype = (up_resp.headers.get("content-type") or "").lower()
        is_json = (
            "application/json" in ctype
            or "application/vnd.npm.install-v1+json" in ctype
            or "+json" in ctype.split(";", 1)[0]
        )

        safe_headers = {}
        for hk, hv in up_resp.headers.items():
            hl = hk.lower()
            if hl in (
                "content-encoding",
                "transfer-encoding",
                "content-length",
                "connection",
                "keep-alive",
                "www-authenticate",
            ):
                continue
            safe_headers[hk] = hv

        if is_json or request.method.upper() == "HEAD":
            try:
                body_bytes = await up_resp.aread()
            finally:
                await up_resp.aclose()
                await client.aclose()

            if is_json and body_bytes:
                pub_orig = _derive_public_origin(request, public_origin or "")
                text_body = body_bytes.decode("utf-8", errors="replace")
                rewritten = text_body.replace(reg, f"{pub_orig}/npm").encode("utf-8")
                safe_headers["Content-Length"] = str(len(rewritten))
                return Response(
                    content=b"" if request.method.upper() == "HEAD" else rewritten,
                    status_code=up_resp.status_code,
                    headers=safe_headers,
                )
            if up_resp.headers.get("content-length"):
                safe_headers["Content-Length"] = up_resp.headers["content-length"]
            return Response(
                content=b"" if request.method.upper() == "HEAD" else body_bytes,
                status_code=up_resp.status_code,
                headers=safe_headers,
            )

        if up_resp.headers.get("content-length"):
            safe_headers["Content-Length"] = up_resp.headers["content-length"]

        async def _stream_tgz():
            try:
                async for chunk in up_resp.aiter_bytes(chunk_size=65536):
                    yield chunk
            finally:
                await up_resp.aclose()
                await client.aclose()

        return StreamingResponse(
            _stream_tgz(),
            status_code=up_resp.status_code,
            headers=safe_headers,
        )

    for np in ("/npm", "/npm/{rest:path}", "/services/pypi/npm", "/services/pypi/npm/{rest:path}"):
        pub.add_api_route(np, npm_readonly_proxy, methods=["GET", "HEAD"])

    async def artifact_download(category: str, filename: str):
        try:
            target = storage.resolve_artifact_file(category, filename)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        if target is None:
            return JSONResponse({"error": "artifact not found"}, status_code=404)
        quoted_fn = urllib.parse.quote(target.name, safe="")
        ascii_fn = re.sub(r"[^A-Za-z0-9._+-]", "_", target.name)
        headers = {
            "Content-Disposition": f"attachment; filename=\"{ascii_fn}\"; filename*=UTF-8''{quoted_fn}",
            "X-Content-Type-Options": "nosniff",
        }
        return FileResponse(target, media_type="application/octet-stream", headers=headers)

    for ap in (
        "/artifacts/{category}/{filename:path}",
        "/pypi/artifacts/{category}/{filename:path}",
        "/services/pypi/artifacts/{category}/{filename:path}",
    ):
        pub.add_api_route(ap, artifact_download, methods=["GET", "HEAD"])

    # =========================================================================
    # 2) :8081 内网受控管理口（强制常量时间校验 Bearer ${DSH_PLATFORM_API_TOKEN}）
    # =========================================================================
    adm = FastAPI(title="dsh-web-pypi-admin", docs_url=None, redoc_url=None, openapi_url=None)

    @adm.middleware("http")
    async def _admin_bearer_guard(request: Request, call_next):
        expected = _expected_token()
        auth = request.headers.get("authorization") or ""
        if not expected or not auth.startswith("Bearer "):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        provided = auth[len("Bearer ") :].strip()
        if not provided or not secrets.compare_digest(provided, expected):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        if _has_traversal_in_raw_path(request):
            return JSONResponse({"error": "非法路径请求"}, status_code=400)
        return await call_next(request)

    async def internal_list_pypi():
        return storage.list_pypi_projects()

    async def internal_upload_pypi(request: Request):
        ctype = (request.headers.get("content-type") or "").lower()
        saved_files = []
        if "multipart/form-data" in ctype:
            form = await request.form()
            actor = str(form.get("uploaded_by") or request.headers.get("x-uploaded-by") or "admin").strip()
            uploads = [*form.getlist("files"), *form.getlist("file")]
            file_objs = [u for u in uploads if hasattr(u, "read") and getattr(u, "filename", None)]
            if not file_objs:
                return JSONResponse({"error": "请选择至少一个 .whl 或 .tar.gz 包文件"}, status_code=400)
            for uf in file_objs:
                raw = await uf.read(MAX_PYPI_FILE_BYTES + 1)
                if len(raw) > MAX_PYPI_FILE_BYTES:
                    return JSONResponse({"error": f"文件 {uf.filename} 超出 200MB 大小上限"}, status_code=413)
                try:
                    entry = storage.save_pypi_package(str(uf.filename or ""), raw, uploaded_by=actor)
                    saved_files.append(entry)
                except FileExistsError as exc:
                    return JSONResponse({"error": str(exc)}, status_code=409)
                except ValueError as exc:
                    return JSONResponse({"error": str(exc)}, status_code=400)
        else:
            fname = (
                request.headers.get("x-filename")
                or request.query_params.get("filename")
                or ""
            ).strip()
            actor = (
                request.headers.get("x-uploaded-by")
                or request.query_params.get("uploaded_by")
                or "admin"
            ).strip()
            raw = await request.body()
            if len(raw) > MAX_PYPI_FILE_BYTES:
                return JSONResponse({"error": "单个 Python 包体积不能超过 200MB"}, status_code=413)
            try:
                entry = storage.save_pypi_package(fname, raw, uploaded_by=actor)
                saved_files.append(entry)
            except FileExistsError as exc:
                return JSONResponse({"error": str(exc)}, status_code=409)
            except ValueError as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)

        return {"ok": True, "files": saved_files, "count": len(saved_files)}

    async def internal_delete_pypi(filename: str):
        try:
            removed = storage.delete_pypi_package(filename)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        if removed is None:
            return JSONResponse({"error": f"未找到包文件: {filename}"}, status_code=404)
        return {"ok": True, "removed": removed}

    for lp in ("/internal/pypi/packages", "/internal/packages"):
        adm.add_api_route(lp, internal_list_pypi, methods=["GET"])
        adm.add_api_route(lp, internal_upload_pypi, methods=["POST"])
    for dp in ("/internal/pypi/packages/{filename:path}", "/internal/packages/{filename:path}"):
        adm.add_api_route(dp, internal_delete_pypi, methods=["DELETE"])

    async def internal_list_artifacts():
        return storage.list_artifacts()

    async def internal_upload_artifacts(request: Request):
        ctype = (request.headers.get("content-type") or "").lower()
        saved_items = []
        if "multipart/form-data" in ctype:
            form = await request.form()
            category = str(form.get("category") or "").strip()
            version = str(form.get("version") or "").strip()
            description = str(form.get("description") or "").strip()
            actor = str(form.get("uploaded_by") or request.headers.get("x-uploaded-by") or "admin").strip()
            explicit_fn = str(form.get("filename") or "").strip()
            uploads = [*form.getlist("files"), *form.getlist("file")]
            file_objs = [u for u in uploads if hasattr(u, "read") and getattr(u, "filename", None)]
            if not file_objs:
                return JSONResponse({"error": "请选择要上传的驱动或离线工具包文件"}, status_code=400)
            for idx, uf in enumerate(file_objs):
                chosen_fn = explicit_fn if (explicit_fn and len(file_objs) == 1 and idx == 0) else str(uf.filename or "")
                chunks = []
                total = 0
                while True:
                    piece = await uf.read(1024 * 1024)
                    if not piece:
                        break
                    total += len(piece)
                    if total > MAX_ARTIFACT_FILE_BYTES:
                        return JSONResponse(
                            {"error": f"文件 {chosen_fn} 超出 300MB 大小上限"},
                            status_code=413,
                        )
                    chunks.append(piece)
                try:
                    entry = storage.save_artifact_stream(
                        category=category,
                        filename=chosen_fn,
                        chunks=chunks,
                        version=version,
                        description=description,
                        uploaded_by=actor,
                    )
                    saved_items.append(entry)
                except ValueError as exc:
                    return JSONResponse({"error": str(exc)}, status_code=400)
        else:
            category = (
                request.headers.get("x-category")
                or request.query_params.get("category")
                or ""
            ).strip()
            fname = (
                request.headers.get("x-filename")
                or request.query_params.get("filename")
                or ""
            ).strip()
            version = (
                request.headers.get("x-version")
                or request.query_params.get("version")
                or ""
            ).strip()
            description = (
                urllib.parse.unquote(request.headers.get("x-description") or "")
                or request.query_params.get("description")
                or ""
            ).strip()
            actor = (
                request.headers.get("x-uploaded-by")
                or request.query_params.get("uploaded_by")
                or "admin"
            ).strip()
            raw = await request.body()
            if len(raw) > MAX_ARTIFACT_FILE_BYTES:
                return JSONResponse({"error": "单个驱动或工具包体积不能超过 300MB"}, status_code=413)
            try:
                entry = storage.save_artifact_stream(
                    category=category,
                    filename=fname,
                    chunks=[raw],
                    version=version,
                    description=description,
                    uploaded_by=actor,
                )
                saved_items.append(entry)
            except ValueError as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)

        return {"ok": True, "items": saved_items, "count": len(saved_items)}

    async def internal_delete_artifact(category: str, filename: str):
        try:
            removed = storage.delete_artifact(category, filename)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        if removed is None:
            return JSONResponse({"error": f"未找到离线工具包: {category}/{filename}"}, status_code=404)
        return {"ok": True, "removed": removed}

    adm.add_api_route("/internal/artifacts", internal_list_artifacts, methods=["GET"])
    adm.add_api_route("/internal/artifacts", internal_upload_artifacts, methods=["POST"])
    adm.add_api_route(
        "/internal/artifacts/{category}/{filename:path}",
        internal_delete_artifact,
        methods=["DELETE"],
    )

    return pub, adm, storage


async def _serve_dual_ports() -> None:
    import uvicorn

    pub_app, adm_app, _ = create_apps()
    pub_port = int(os.environ.get("DSH_PYPI_READONLY_PORT", "8080"))
    adm_port = int(os.environ.get("DSH_PYPI_ADMIN_PORT", "8081"))
    srv_pub = uvicorn.Server(
        uvicorn.Config(pub_app, host="0.0.0.0", port=pub_port, access_log=False, log_level="info")
    )
    srv_adm = uvicorn.Server(
        uvicorn.Config(adm_app, host="0.0.0.0", port=adm_port, access_log=False, log_level="info")
    )
    await asyncio.gather(srv_pub.serve(), srv_adm.serve())


if __name__ == "__main__":
    asyncio.run(_serve_dual_ports())
