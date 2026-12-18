#!/usr/bin/env python3
"""渝电小信（dsh-web-intranet）版本平滑数据导出与导入迁移工具。

支持两种数据库访问模式：
1. 显式传入 `--db-url <sqlalchemy_url>`（适用于跨机直连 PostgreSQL 或离线/单测验证）；
2. 未传 `--db-url` 时自动探测运行中的 `platform-db` 容器完成逻辑表 JSONL + SQL 快照导出与幂等恢复。

安全与跨版本兼容保障：
- 生成并强校验 `manifest.json`（`schema_version: "2.1.0"`、各表行数、全归档成员字节数与 SHA256）；
- 解包与读取阶段严格拦截路径穿越（`..`、绝对路径、反斜杠、空字节）与软硬链接/特殊设备（防 Tar-Slip）；
- 导入阶段动态反射目标库当前真实表结构，自动忽略旧版已废弃列并兼容新增可空/默认列，按主键幂等 Upsert。
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import decimal
import fnmatch
import hashlib
import hmac
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

SCHEMA_VERSION = "2.2.0"
PROJECT_NAME = os.environ.get("DSH_COMPOSE_PROJECT", "dsh-web")

# 按外键/业务依赖拓扑排序的 36 张平台核心逻辑表
CORE_TABLES: tuple[str, ...] = (
    "isc_bizorgs",
    "isc_users",
    "isc_user_orgs",
    "platform_user_roles",
    "platform_disabled_users",
    "platform_user_access",
    "platform_config",
    "platform_services",
    "open_service_categories",
    "automation_keys",
    "catalog_items",
    "user_capability_grants",
    "user_enables",
    "workshop_items",
    "publish_requests",
    "mirror_package_meta",
    "mirror_requests",
    "egress_settings",
    "egress_whitelist",
    "library_docs",
    "library_doc_chunks",
    "collab_docs",
    "collab_acl",
    "collab_snapshots",
    "library_shares",
    "library_share_acl",
    "library_share_files",
    "library_folder_index",
    "library_doc_index",
    "user_schedule_states",
    "user_kb_tokens",
    "usage_daily",
    "feedback_tickets",
    "agent_async_jobs",
    "action_log",
    "audit_browser_frames",
)

INFRA_LOGICAL_VOLUMES: tuple[str, ...] = (
    "pypi-data",
    "verdaccio-data",
    "hub-data",
    "dsh-catalog-media",
    "dsh-workshop-bundles",
    "univer-collab-data",
    "dsh-shared-library",
)

MEDIA_LOGICAL_VOLUMES: frozenset[str] = frozenset({"dsh-catalog-media"})

_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_USER_VOL_RE = re.compile(r"^dsh-web-[A-Za-z0-9._-]+$")
_APP_VOL_RE = re.compile(r"^dsh-app-data-[A-Za-z0-9._-]+$")
_BYTES_TAG = "__bytes_b64__"


class MigrationError(RuntimeError):
    """迁移工具基础异常。"""


class MigrationSecurityError(MigrationError):
    """归档路径穿越（Tar-Slip）或危险链接安全拦截异常。"""


class MigrationIntegrityError(MigrationError):
    """归档清单缺失、损坏、未登记文件或 SHA256 校验不匹配异常。"""


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _is_tar_archive_path(path: Path) -> bool:
    lower_name = path.name.lower()
    return lower_name.endswith(".tar.gz") or lower_name.endswith(".tgz")


def _sha256_file(path: Path) -> tuple[int, str]:
    h = hashlib.sha256()
    total = 0
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            h.update(chunk)
    return total, h.hexdigest()


def _validate_safe_rel_path(rel_path: str) -> PurePosixPath:
    """校验归档内相对路径，拒绝空路径、绝对路径、盘符、反斜杠与 '..' 穿越。"""
    if not isinstance(rel_path, str) or not rel_path.strip():
        raise MigrationSecurityError("检测到非法空归档成员路径")
    if "\x00" in rel_path or "\\" in rel_path:
        raise MigrationSecurityError(f"检测到非法路径字符 (Tar-Slip): {rel_path!r}")
    norm = rel_path.strip()
    while norm.startswith("./"):
        norm = norm[2:]
    if norm in ("", "."):
        return PurePosixPath(".")
    if norm.startswith("/") or norm.startswith("~") or re.match(r"^[A-Za-z]:", norm):
        raise MigrationSecurityError(f"检测到绝对或盘符路径 (Tar-Slip): {rel_path!r}")
    raw_parts = norm.split("/")
    if any(part == ".." for part in raw_parts):
        raise MigrationSecurityError(f"检测到上级目录路径穿越 (Tar-Slip): {rel_path!r}")
    posix_path = PurePosixPath(norm)
    if posix_path.is_absolute() or ".." in posix_path.parts:
        raise MigrationSecurityError(f"检测到路径穿越 (Tar-Slip): {rel_path!r}")
    return posix_path


def _verify_and_extract_tar(archive_path: Path, dest_dir: Path) -> None:
    """严格逐成员校验并安全解包 tar.gz，严禁直接调用不带审查的 extractall。"""
    dest_resolved = dest_dir.resolve()
    try:
        tf_ctx = tarfile.open(archive_path, mode="r:*")
    except (tarfile.TarError, OSError) as exc:
        raise MigrationIntegrityError(f"无法打开迁移归档 {archive_path}: {exc}") from exc

    with tf_ctx as tf:
        members = tf.getmembers()
        if not members:
            raise MigrationIntegrityError(f"迁移归档为空: {archive_path}")

        for member in members:
            rel_posix = _validate_safe_rel_path(member.name)
            if (
                member.issym()
                or member.islnk()
                or member.ischr()
                or member.isblk()
                or member.isfifo()
                or member.isdev()
            ):
                raise MigrationSecurityError(
                    f"检测到危险软/硬链接或特殊设备成员 (Tar-Slip): {member.name!r}"
                )
            if str(rel_posix) == ".":
                continue

            target_path = (dest_resolved / Path(*rel_posix.parts)).resolve()
            if not target_path.is_relative_to(dest_resolved):
                raise MigrationSecurityError(
                    f"成员解析后越出目标根目录 (Tar-Slip): {member.name!r}"
                )

            if member.isdir():
                target_path.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                target_path.parent.mkdir(parents=True, exist_ok=True)
                extracted = tf.extractfile(member)
                if extracted is None:
                    raise MigrationIntegrityError(f"无法读取归档文件内容: {member.name!r}")
                with extracted, target_path.open("wb") as out_fh:
                    shutil.copyfileobj(extracted, out_fh, length=1024 * 1024)
                os.chmod(target_path, 0o600)
            else:
                raise MigrationSecurityError(
                    f"拒绝未知类型的归档成员: {member.name!r}"
                )


def _verify_tar_safe_only(archive_path: Path) -> None:
    """对嵌套持久卷归档包做纯内存安全扫描（防卷 tar 夹带 Tar-Slip 或危险链接）。"""
    try:
        tf_ctx = tarfile.open(archive_path, mode="r:*")
    except (tarfile.TarError, OSError) as exc:
        raise MigrationIntegrityError(f"持久卷归档损坏 {archive_path.name}: {exc}") from exc

    with tf_ctx as tf:
        for member in tf.getmembers():
            _validate_safe_rel_path(member.name)
            if member.ischr() or member.isblk() or member.isfifo() or member.isdev():
                raise MigrationSecurityError(
                    f"持久卷归档含非法设备节点: {archive_path.name}:{member.name}"
                )
            if member.issym() or member.islnk():
                link_target = member.linkname or ""
                if link_target.startswith("/") or ".." in link_target.split("/"):
                    raise MigrationSecurityError(
                        f"持久卷归档含越界链接 (Tar-Slip): {archive_path.name}:{member.name} -> {link_target}"
                    )


def _scan_directory_no_symlinks(root_dir: Path) -> list[str]:
    """扫描迁移目录中的全部实际文件，若存在任何软链接立即抛安全异常。"""
    root_resolved = root_dir.resolve()
    if root_dir.is_symlink():
        raise MigrationSecurityError(f"输入根目录不允许为软链接: {root_dir}")

    found_files: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root_resolved, followlinks=False):
        cur_dir = Path(dirpath)
        for dname in dirnames:
            cand = cur_dir / dname
            if cand.is_symlink():
                raise MigrationSecurityError(f"检测到危险目录软链接: {cand}")
        for fname in filenames:
            cand = cur_dir / fname
            if cand.is_symlink():
                raise MigrationSecurityError(f"检测到危险文件软链接: {cand}")
            if not cand.is_file():
                raise MigrationSecurityError(f"检测到非常规文件: {cand}")
            rel = cand.relative_to(root_resolved).as_posix()
            found_files.append(rel)
    found_files.sort()
    return found_files


def _verify_manifest_and_files(staging_dir: Path) -> dict[str, Any]:
    """核验 manifest.json 结构及全部成员文件的字节数、SHA256 与未登记附加文件。"""
    actual_rel_files = _scan_directory_no_symlinks(staging_dir)
    manifest_path = staging_dir / "manifest.json"
    if not manifest_path.is_file():
        raise MigrationIntegrityError("迁移包缺少 manifest.json 清单文件")

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise MigrationIntegrityError(f"manifest.json 解析失败: {exc}") from exc

    if not isinstance(manifest, dict):
        raise MigrationIntegrityError("manifest.json 顶层必须为 JSON 对象")

    schema_ver = str(manifest.get("schema_version") or "").strip()
    if not schema_ver or not re.match(r"^\d+\.\d+\.\d+$", schema_ver):
        raise MigrationIntegrityError(f"manifest.json schema_version 非法: {schema_ver!r}")

    files_meta = manifest.get("files")
    tables_meta = manifest.get("tables")
    if not isinstance(files_meta, dict) or not files_meta:
        raise MigrationIntegrityError("manifest.json 缺少有效的 files 校验字典")
    if not isinstance(tables_meta, dict):
        raise MigrationIntegrityError("manifest.json 缺少有效的 tables 行数字典")

    root_resolved = staging_dir.resolve()
    expected_paths: set[str] = set()

    for rel_key, meta in files_meta.items():
        rel_posix = _validate_safe_rel_path(rel_key)
        norm_rel = rel_posix.as_posix()
        if norm_rel in ("", ".", "manifest.json"):
            raise MigrationIntegrityError(f"manifest.json 包含非法文件条目: {rel_key!r}")
        if not isinstance(meta, dict):
            raise MigrationIntegrityError(f"manifest.json 文件元数据损坏: {norm_rel}")

        expected_sha = str(meta.get("sha256") or "").strip().lower()
        expected_size = meta.get("size_bytes")
        if len(expected_sha) != 64 or not isinstance(expected_size, int) or expected_size < 0:
            raise MigrationIntegrityError(f"manifest.json 校验摘要格式非法: {norm_rel}")

        file_path = (root_resolved / Path(*rel_posix.parts)).resolve()
        if not file_path.is_relative_to(root_resolved) or not file_path.is_file():
            raise MigrationIntegrityError(f"迁移包缺失清单登记文件: {norm_rel}")

        actual_size, actual_sha = _sha256_file(file_path)
        if actual_size != expected_size:
            raise MigrationIntegrityError(
                f"文件字节数不匹配（疑似损坏或篡改）[{norm_rel}]: "
                f"期望 {expected_size}, 实际 {actual_size}"
            )
        if not hmac.compare_digest(actual_sha.lower(), expected_sha):
            raise MigrationIntegrityError(
                f"文件 SHA256 校验失败（检测到篡改或损坏）[{norm_rel}]: "
                f"期望 {expected_sha}, 实际 {actual_sha}"
            )
        expected_paths.add(norm_rel)

    actual_non_manifest = {p for p in actual_rel_files if p != "manifest.json"}
    unexpected = sorted(actual_non_manifest - expected_paths)
    if unexpected:
        raise MigrationIntegrityError(
            f"迁移包内存在未在 manifest.json 登记的可疑文件: {', '.join(unexpected)}"
        )

    return manifest


def _serialize_cell(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool, list, dict)):
        return value
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {_BYTES_TAG: base64.b64encode(bytes(value)).decode("ascii")}
    return str(value)


def _coerce_for_sa_column(raw_val: Any, col: Any) -> Any:
    """将 JSONL 反序列化值安全适配为目标库 SQLAlchemy 列类型所需 Python 对象。"""
    import sqlalchemy as sa

    if isinstance(raw_val, dict) and set(raw_val.keys()) == {_BYTES_TAG}:
        return base64.b64decode(raw_val[_BYTES_TAG])

    if raw_val is None:
        return None

    col_type = col.type
    if isinstance(col_type, sa.JSON):
        if isinstance(raw_val, str):
            try:
                return json.loads(raw_val)
            except ValueError:
                return raw_val
        return raw_val

    if isinstance(col_type, sa.Boolean):
        if isinstance(raw_val, bool):
            return raw_val
        if isinstance(raw_val, (int, float)):
            return bool(raw_val)
        if isinstance(raw_val, str):
            return raw_val.strip().lower() in ("1", "true", "t", "yes")
        return bool(raw_val)

    if isinstance(col_type, sa.DateTime):
        if isinstance(raw_val, dt.datetime):
            return raw_val
        if isinstance(raw_val, str) and raw_val.strip():
            return dt.datetime.fromisoformat(raw_val.strip().replace("Z", "+00:00"))
        return None

    if isinstance(col_type, sa.Date) and not isinstance(col_type, sa.DateTime):
        if isinstance(raw_val, dt.date):
            return raw_val
        if isinstance(raw_val, str) and raw_val.strip():
            return dt.date.fromisoformat(raw_val.strip()[:10])
        return None

    if isinstance(col_type, (sa.String, sa.Text)):
        if isinstance(raw_val, (dict, list)):
            return json.dumps(raw_val, ensure_ascii=False)
        if not isinstance(raw_val, str):
            return str(raw_val)
        return raw_val

    if isinstance(col_type, sa.Integer):
        if isinstance(raw_val, bool):
            return int(raw_val)
        if isinstance(raw_val, int):
            return raw_val
        if isinstance(raw_val, str) and raw_val.strip() == "":
            return None if col.nullable else 0
        return int(raw_val)

    return raw_val


def _fallback_not_null_default(col: Any) -> Any:
    """当目标表新增了既无 DEFAULT 又为 NOT NULL 的非主键列时提供类型零值兜底。"""
    import sqlalchemy as sa

    col_type = col.type
    if isinstance(col_type, sa.Boolean):
        return False
    if isinstance(col_type, (sa.Integer, sa.Numeric, sa.Float)):
        return 0
    if isinstance(col_type, sa.JSON):
        return {}
    if isinstance(col_type, sa.DateTime):
        return dt.datetime.now(dt.timezone.utc)
    if isinstance(col_type, sa.Date):
        return dt.date.today()
    return ""


def _export_tables_sqlalchemy(
    db_url: str | None,
    tables_dir: Path,
    *,
    sa_engine: Any = None,
) -> dict[str, int]:
    import sqlalchemy as sa

    own_engine = sa_engine is None
    engine = sa.create_engine(str(db_url)) if own_engine else sa_engine
    counts: dict[str, int] = {}
    try:
        insp = sa.inspect(engine)
        existing_tables = set(insp.get_table_names())
        with engine.connect() as conn:
            for table_name in CORE_TABLES:
                jsonl_path = tables_dir / f"{table_name}.jsonl"
                if table_name not in existing_tables:
                    jsonl_path.write_text("", encoding="utf-8")
                    counts[table_name] = 0
                    continue

                tbl = sa.Table(table_name, sa.MetaData(), autoload_with=conn)
                pk_cols = [tbl.c[c.name] for c in tbl.primary_key.columns]
                stmt = sa.select(tbl)
                if pk_cols:
                    stmt = stmt.order_by(*pk_cols)
                rows = conn.execute(stmt).mappings().all()

                row_count = 0
                with jsonl_path.open("w", encoding="utf-8", newline="\n") as fh:
                    for row in rows:
                        payload = {k: _serialize_cell(v) for k, v in row.items()}
                        fh.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
                        row_count += 1
                counts[table_name] = row_count
    finally:
        if own_engine:
            engine.dispose()
    return counts


def _load_and_validate_jsonl(
    jsonl_path: Path, table_name: str, expected_rows: int | None
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with jsonl_path.open("r", encoding="utf-8") as fh:
        for line_no, raw_line in enumerate(fh, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                item = json.loads(stripped)
            except ValueError as exc:
                raise MigrationIntegrityError(
                    f"表数据 JSONL 损坏 [{table_name}.jsonl:{line_no}]: {exc}"
                ) from exc
            if not isinstance(item, dict):
                raise MigrationIntegrityError(
                    f"表数据行必须为 JSON 对象 [{table_name}.jsonl:{line_no}]"
                )
            rows.append(item)

    if expected_rows is not None and len(rows) != expected_rows:
        raise MigrationIntegrityError(
            f"表行数与 manifest.json 不一致 [{table_name}]: "
            f"期望 {expected_rows}, 实际 {len(rows)}"
        )
    return rows


def _import_tables_sqlalchemy(
    db_url: str, tables_dir: Path, manifest_tables: dict[str, Any]
) -> dict[str, int]:
    import sqlalchemy as sa
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert

    # 先在事务开始前完成全部 JSONL 解析与行数校验，确保任何格式损坏零写库
    parsed_by_table: dict[str, list[dict[str, Any]]] = {}
    for table_name in CORE_TABLES:
        jsonl_path = tables_dir / f"{table_name}.jsonl"
        if not jsonl_path.is_file():
            continue
        expected_n = manifest_tables.get(table_name)
        expected_int = int(expected_n) if isinstance(expected_n, int) else None
        parsed_by_table[table_name] = _load_and_validate_jsonl(
            jsonl_path, table_name, expected_int
        )

    engine = sa.create_engine(db_url)
    restored_counts: dict[str, int] = {}
    try:
        dialect_name = engine.dialect.name
        with engine.begin() as conn:
            insp = sa.inspect(conn)
            existing_tables = set(insp.get_table_names())

            for table_name, rows in parsed_by_table.items():
                if table_name not in existing_tables:
                    restored_counts[table_name] = 0
                    continue
                if not rows:
                    restored_counts[table_name] = 0
                    continue

                tbl = sa.Table(table_name, sa.MetaData(), autoload_with=conn)
                target_cols = {c.name: c for c in tbl.columns}
                pk_cols = [c.name for c in tbl.primary_key.columns]
                unique_sets = [
                    tuple(u["column_names"])
                    for u in insp.get_unique_constraints(table_name)
                    if u.get("column_names") and list(u["column_names"]) != pk_cols
                ]

                upserted = 0
                for raw_row in rows:
                    row_values: dict[str, Any] = {}
                    for col_name, col_obj in target_cols.items():
                        if col_name in raw_row:
                            val = _coerce_for_sa_column(raw_row[col_name], col_obj)
                            if val is None and not col_obj.nullable:
                                if (
                                    col_obj.server_default is not None
                                    or col_obj.default is not None
                                ):
                                    continue
                                val = _fallback_not_null_default(col_obj)
                            row_values[col_name] = val
                        elif (
                            not col_obj.nullable
                            and col_obj.server_default is None
                            and col_obj.default is None
                            and col_name not in pk_cols
                        ):
                            row_values[col_name] = _fallback_not_null_default(col_obj)

                    if not row_values:
                        continue

                    if pk_cols and all(pk in row_values for pk in pk_cols):
                        # 若存在次级唯一约束（如 egress_whitelist.target），清理主键不同但唯一键冲突的种子旧行
                        for uq_cols in unique_sets:
                            if all(
                                uc in row_values and row_values[uc] is not None
                                for uc in uq_cols
                            ):
                                uq_cond = sa.and_(
                                    *[tbl.c[uc] == row_values[uc] for uc in uq_cols]
                                )
                                pk_diff = sa.or_(
                                    *[tbl.c[pk] != row_values[pk] for pk in pk_cols]
                                )
                                conn.execute(sa.delete(tbl).where(sa.and_(uq_cond, pk_diff)))

                        if dialect_name == "postgresql":
                            ins_stmt = pg_insert(tbl).values(**row_values)
                        elif dialect_name == "sqlite":
                            ins_stmt = sqlite_insert(tbl).values(**row_values)
                        else:
                            ins_stmt = None

                        update_cols = [c for c in row_values if c not in pk_cols]
                        if ins_stmt is not None:
                            if update_cols:
                                stmt = ins_stmt.on_conflict_do_update(
                                    index_elements=pk_cols,
                                    set_={c: ins_stmt.excluded[c] for c in update_cols},
                                )
                            else:
                                stmt = ins_stmt.on_conflict_do_nothing(
                                    index_elements=pk_cols
                                )
                            conn.execute(stmt)
                        else:
                            pk_where = sa.and_(
                                *[tbl.c[pk] == row_values[pk] for pk in pk_cols]
                            )
                            exists = conn.execute(
                                sa.select(sa.literal(1)).select_from(tbl).where(pk_where)
                            ).first()
                            if exists and update_cols:
                                conn.execute(
                                    sa.update(tbl)
                                    .where(pk_where)
                                    .values(**{c: row_values[c] for c in update_cols})
                                )
                            elif not exists:
                                conn.execute(sa.insert(tbl).values(**row_values))
                    else:
                        conn.execute(sa.insert(tbl).values(**row_values))
                    upserted += 1

                if (
                    dialect_name == "postgresql"
                    and len(pk_cols) == 1
                    and isinstance(target_cols[pk_cols[0]].type, sa.Integer)
                ):
                    pk_ident = pk_cols[0]
                    if _SAFE_IDENT_RE.match(table_name) and _SAFE_IDENT_RE.match(pk_ident):
                        conn.execute(
                            sa.text(
                                "SELECT CASE WHEN pg_get_serial_sequence(:tbl, :pk) IS NOT NULL THEN "
                                "setval(pg_get_serial_sequence(:tbl, :pk), "
                                f"COALESCE((SELECT MAX(\"{pk_ident}\") FROM \"{table_name}\"), 1), "
                                f"(SELECT COUNT(*) > 0 FROM \"{table_name}\")) END"
                            ),
                            {"tbl": table_name, "pk": pk_ident},
                        )

                restored_counts[table_name] = upserted
    finally:
        engine.dispose()
    return restored_counts


def _detect_platform_db_container() -> str:
    """探测当前宿主机正在运行的 platform-db 容器名。"""
    for flt in (
        ["--filter", "label=com.docker.compose.service=platform-db", "--filter", "status=running"],
        ["--filter", "name=platform-db", "--filter", "status=running"],
    ):
        proc = subprocess.run(
            ["docker", "ps", *flt, "--format", "{{.Names}}"],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            names = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
            if names:
                return names[0]
    raise MigrationError(
        "未检测到运行中的 platform-db 容器；请先执行 './dshctl.sh up data' 启动数据库子栈，或显式传入 '--db-url'"
    )


def _psql_exec(container: str, sql: str) -> str:
    proc = subprocess.run(
        [
            "docker",
            "exec",
            "-i",
            container,
            "psql",
            "-X",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            "platform",
            "-d",
            "platform",
            "-At",
        ],
        input=sql,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise MigrationError(f"容器数据库执行 SQL 失败: {proc.stderr.strip()}")
    return proc.stdout


def _psql_primary_keys(container: str, table_name: str) -> list[str]:
    assert _SAFE_IDENT_RE.match(table_name)
    pk_out = _psql_exec(
        container,
        "SELECT a.attname FROM pg_index i "
        "JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
        f"WHERE i.indrelid = '\"{table_name}\"'::regclass AND i.indisprimary "
        "ORDER BY array_position(i.indkey, a.attnum);",
    )
    return [
        c.strip()
        for c in pk_out.splitlines()
        if c.strip() and _SAFE_IDENT_RE.match(c.strip())
    ]


def _pg_sql_literal(val: Any, pg_udt: str) -> str:
    if isinstance(val, dict) and set(val.keys()) == {_BYTES_TAG}:
        hex_str = base64.b64decode(val[_BYTES_TAG]).hex()
        return f"'\\x{hex_str}'::bytea"
    if val is None:
        return "NULL"
    if pg_udt in ("bool", "boolean"):
        if isinstance(val, str):
            bval = val.strip().lower() in ("1", "true", "t", "yes")
        else:
            bval = bool(val)
        return "TRUE" if bval else "FALSE"
    if pg_udt in ("int2", "int4", "int8", "float4", "float8", "numeric"):
        if isinstance(val, bool):
            return "1" if val else "0"
        if isinstance(val, (int, float)):
            return str(val)
        s = str(val).strip()
        if re.match(r"^-?\d+(\.\d+)?$", s):
            return s
    if pg_udt in ("json", "jsonb"):
        raw_json = val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)
        escaped = raw_json.replace("'", "''")
        return f"'{escaped}'::{pg_udt}"
    text_val = (
        json.dumps(val, ensure_ascii=False)
        if isinstance(val, (dict, list))
        else str(val)
    )
    return "'" + text_val.replace("'", "''") + "'"


def _export_from_container(container: str, staging_dir: Path, tables_dir: Path) -> dict[str, int]:
    sql_dump_path = staging_dir / "platform-db.sql"
    with sql_dump_path.open("wb") as dump_fh:
        proc = subprocess.run(
            [
                "docker",
                "exec",
                container,
                "pg_dump",
                "-U",
                "platform",
                "-d",
                "platform",
                "--clean",
                "--if-exists",
            ],
            stdout=dump_fh,
            stderr=subprocess.PIPE,
            check=False,
        )
    if proc.returncode != 0:
        raise MigrationError(
            f"导出 platform-db.sql 失败: {proc.stderr.decode('utf-8', errors='replace').strip()}"
        )

    existing_out = _psql_exec(
        container,
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public';",
    )
    existing_tables = {line.strip() for line in existing_out.splitlines() if line.strip()}

    counts: dict[str, int] = {}
    for table_name in CORE_TABLES:
        assert _SAFE_IDENT_RE.match(table_name)
        jsonl_path = tables_dir / f"{table_name}.jsonl"
        if table_name not in existing_tables:
            jsonl_path.write_text("", encoding="utf-8")
            counts[table_name] = 0
            continue

        pk_cols = _psql_primary_keys(container, table_name)
        order_clause = (
            " ORDER BY " + ", ".join(f'"{c}"' for c in pk_cols) if pk_cols else ""
        )
        rows_out = _psql_exec(
            container,
            f'SELECT row_to_json(t)::text FROM (SELECT * FROM "{table_name}"{order_clause}) t;',
        )
        lines = [ln for ln in rows_out.splitlines() if ln.strip()]
        with jsonl_path.open("w", encoding="utf-8", newline="\n") as fh:
            for ln in lines:
                obj = json.loads(ln)
                fh.write(json.dumps(obj, ensure_ascii=False, sort_keys=True) + "\n")
        counts[table_name] = len(lines)
    return counts


def _import_into_container(
    container: str, tables_dir: Path, manifest_tables: dict[str, Any]
) -> dict[str, int]:
    parsed_by_table: dict[str, list[dict[str, Any]]] = {}
    for table_name in CORE_TABLES:
        jsonl_path = tables_dir / f"{table_name}.jsonl"
        if not jsonl_path.is_file():
            continue
        expected_n = manifest_tables.get(table_name)
        expected_int = int(expected_n) if isinstance(expected_n, int) else None
        parsed_by_table[table_name] = _load_and_validate_jsonl(
            jsonl_path, table_name, expected_int
        )

    meta_out = _psql_exec(
        container,
        "SELECT table_name || '|' || column_name || '|' || udt_name || '|' || is_nullable || '|' || COALESCE(column_default, '') "
        "FROM information_schema.columns WHERE table_schema = 'public' ORDER BY table_name, ordinal_position;",
    )
    cols_by_table: dict[str, dict[str, tuple[str, bool, bool]]] = {}
    for line in meta_out.splitlines():
        parts = line.split("|", 4)
        if len(parts) != 5:
            continue
        tname, cname, udt, is_null, col_def = parts
        if _SAFE_IDENT_RE.match(tname) and _SAFE_IDENT_RE.match(cname):
            cols_by_table.setdefault(tname, {})[cname] = (
                udt,
                is_null == "YES",
                bool(col_def),
            )

    sql_lines = ["BEGIN;"]
    restored_counts: dict[str, int] = {}

    for table_name, rows in parsed_by_table.items():
        if table_name not in cols_by_table or not rows:
            restored_counts[table_name] = 0
            continue

        tcols = cols_by_table[table_name]
        pk_cols = [
            c for c in _psql_primary_keys(container, table_name) if c in tcols
        ]

        upserted = 0
        for raw_row in rows:
            ins_cols: list[str] = []
            ins_vals: list[str] = []
            for cname, (udt, is_nullable, has_default) in tcols.items():
                if cname in raw_row:
                    val = raw_row[cname]
                    if val is None and not is_nullable and has_default:
                        continue
                    ins_cols.append(cname)
                    ins_vals.append(_pg_sql_literal(val, udt))
                elif not is_nullable and not has_default and cname not in pk_cols:
                    fallback: Any = ""
                    if udt in ("int2", "int4", "int8", "float4", "float8", "numeric"):
                        fallback = 0
                    elif udt in ("bool", "boolean"):
                        fallback = False
                    elif udt in ("json", "jsonb"):
                        fallback = {}
                    ins_cols.append(cname)
                    ins_vals.append(_pg_sql_literal(fallback, udt))

            if not ins_cols:
                continue

            col_sql = ", ".join(f'"{c}"' for c in ins_cols)
            val_sql = ", ".join(ins_vals)
            if pk_cols and all(pk in ins_cols for pk in pk_cols):
                pk_sql = ", ".join(f'"{pk}"' for pk in pk_cols)
                upd_cols = [c for c in ins_cols if c not in pk_cols]
                if upd_cols:
                    set_sql = ", ".join(f'"{c}" = EXCLUDED."{c}"' for c in upd_cols)
                    sql_lines.append(
                        f'INSERT INTO "{table_name}" ({col_sql}) VALUES ({val_sql}) '
                        f"ON CONFLICT ({pk_sql}) DO UPDATE SET {set_sql};"
                    )
                else:
                    sql_lines.append(
                        f'INSERT INTO "{table_name}" ({col_sql}) VALUES ({val_sql}) '
                        f"ON CONFLICT ({pk_sql}) DO NOTHING;"
                    )
            else:
                sql_lines.append(
                    f'INSERT INTO "{table_name}" ({col_sql}) VALUES ({val_sql});'
                )
            upserted += 1

        if len(pk_cols) == 1 and tcols[pk_cols[0]][0] in ("int2", "int4", "int8"):
            pk_ident = pk_cols[0]
            sql_lines.append(
                f"SELECT CASE WHEN pg_get_serial_sequence('{table_name}', '{pk_ident}') IS NOT NULL THEN "
                f"setval(pg_get_serial_sequence('{table_name}', '{pk_ident}'), "
                f'COALESCE((SELECT MAX("{pk_ident}") FROM "{table_name}"), 1), '
                f'(SELECT COUNT(*) > 0 FROM "{table_name}")) END;'
            )
        restored_counts[table_name] = upserted

    sql_lines.append("COMMIT;")
    _psql_exec(container, "\n".join(sql_lines))
    return restored_counts


def _pick_volume_helper_image() -> str:
    custom = os.environ.get("DSH_MIGRATION_TAR_IMAGE", "").strip()
    if custom:
        return custom
    for candidate in ("postgres:16-alpine", "alpine:latest", "alpine"):
        proc = subprocess.run(
            ["docker", "image", "inspect", candidate],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            return candidate
    return "postgres:16-alpine"


def _export_volumes(
    volumes_dir: Path,
    *,
    exclude_media: bool = False,
) -> list[dict[str, Any]]:
    proc = subprocess.run(
        ["docker", "volume", "ls", "--format", "{{.Name}}"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise MigrationError(f"查询 Docker 持久卷失败: {proc.stderr.strip()}")

    existing_vols = {ln.strip() for ln in proc.stdout.splitlines() if ln.strip()}
    targets: list[tuple[str, str, str]] = []  # (kind, logical_name, docker_volume)

    infra_exclude = {
        "platform-db-data",
        "litellm-db-data",
        *INFRA_LOGICAL_VOLUMES,
        *(f"{PROJECT_NAME}_{v}" for v in INFRA_LOGICAL_VOLUMES),
        f"{PROJECT_NAME}_platform-db-data",
        f"{PROJECT_NAME}_litellm-db-data",
    }

    for logical in INFRA_LOGICAL_VOLUMES:
        if exclude_media and logical in MEDIA_LOGICAL_VOLUMES:
            continue
        prefixed = f"{PROJECT_NAME}_{logical}"
        if prefixed in existing_vols:
            targets.append(("infra", logical, prefixed))
        elif logical in existing_vols:
            targets.append(("infra", logical, logical))

    for vol_name in sorted(existing_vols):
        if vol_name in infra_exclude:
            continue
        if _APP_VOL_RE.match(vol_name):
            targets.append(("app", vol_name, vol_name))
        elif _USER_VOL_RE.match(vol_name):
            targets.append(("user", vol_name, vol_name))

    if not targets:
        return []

    volumes_dir.mkdir(parents=True, exist_ok=True)
    helper_img = _pick_volume_helper_image()
    exported_meta: list[dict[str, Any]] = []

    for kind, logical_name, docker_vol in targets:
        fname = f"{logical_name}.tar.gz"
        run_proc = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "-v",
                f"{docker_vol}:/volume_data:ro",
                "-v",
                f"{volumes_dir.resolve()}:/backup",
                helper_img,
                "tar",
                "-C",
                "/volume_data",
                "-czf",
                f"/backup/{fname}",
                ".",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if run_proc.returncode != 0:
            raise MigrationError(
                f"打包持久卷 {docker_vol} 失败: {run_proc.stderr.strip()}"
            )
        exported_meta.append(
            {
                "kind": kind,
                "logical_name": logical_name,
                "docker_volume": docker_vol,
                "archive": f"volumes/{fname}",
            }
        )
    return exported_meta


def _import_volumes(staging_dir: Path, volumes_meta: list[dict[str, Any]]) -> int:
    if not volumes_meta:
        return 0

    helper_img = _pick_volume_helper_image()
    restored = 0
    for item in volumes_meta:
        if not isinstance(item, dict):
            raise MigrationIntegrityError("manifest.json volumes 条目格式非法")
        rel_archive = str(item.get("archive") or "")
        rel_posix = _validate_safe_rel_path(rel_archive)
        tar_path = (staging_dir / Path(*rel_posix.parts)).resolve()
        if not tar_path.is_relative_to(staging_dir.resolve()) or not tar_path.is_file():
            raise MigrationIntegrityError(f"持久卷归档不存在: {rel_archive}")

        _verify_tar_safe_only(tar_path)

        kind = str(item.get("kind") or "user")
        logical_name = str(item.get("logical_name") or "")
        if not logical_name or not re.match(r"^[A-Za-z0-9._-]+$", logical_name):
            raise MigrationSecurityError(f"非法的持久卷标识: {logical_name!r}")

        target_vol = (
            f"{PROJECT_NAME}_{logical_name}" if kind == "infra" else logical_name
        )
        create_proc = subprocess.run(
            ["docker", "volume", "create", target_vol],
            capture_output=True,
            text=True,
            check=False,
        )
        if create_proc.returncode != 0:
            raise MigrationError(
                f"创建持久卷 {target_vol} 失败: {create_proc.stderr.strip()}"
            )

        restore_proc = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "-v",
                f"{target_vol}:/volume_data",
                "-v",
                f"{tar_path.parent}:/backup:ro",
                helper_img,
                "tar",
                "-C",
                "/volume_data",
                "-xzf",
                f"/backup/{tar_path.name}",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if restore_proc.returncode != 0:
            raise MigrationError(
                f"恢复持久卷 {target_vol} 失败: {restore_proc.stderr.strip()}"
            )
        restored += 1
    return restored


def _build_manifest(
    staging_dir: Path,
    table_counts: dict[str, int],
    volumes_meta: list[dict[str, Any]],
    skip_volumes: bool,
    exclude_media: bool = False,
) -> dict[str, Any]:
    rel_files = _scan_directory_no_symlinks(staging_dir)
    files_manifest: dict[str, dict[str, Any]] = {}
    for rel in rel_files:
        if rel == "manifest.json":
            continue
        size_bytes, sha256_hex = _sha256_file(staging_dir / Path(*PurePosixPath(rel).parts))
        files_manifest[rel] = {
            "size_bytes": size_bytes,
            "sha256": sha256_hex,
        }

    user_data_root_raw = str(os.environ.get("DSH_USER_DATA_ROOT") or "").strip()
    user_data_root_meta: dict[str, Any] | None = None
    if user_data_root_raw:
        udr_path = Path(user_data_root_raw)
        if udr_path.is_dir():
            user_dirs = sum(1 for item in udr_path.iterdir() if item.is_dir() and not item.name.startswith("."))
            user_data_root_meta = {"path": user_data_root_raw, "exists": True, "user_dir_count": user_dirs}
        else:
            user_data_root_meta = {"path": user_data_root_raw, "exists": False, "user_dir_count": 0}

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "exported_at": _utc_now_iso(),
        "skip_volumes": bool(skip_volumes),
        "exclude_media": bool(exclude_media),
        "tables": table_counts,
        "volumes": volumes_meta,
        "files": files_manifest,
    }
    if user_data_root_meta is not None:
        manifest["user_data_root"] = user_data_root_meta
    manifest_path = staging_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


def _pack_directory_to_tar_gz(staging_dir: Path, output_tar: Path) -> None:
    output_tar.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=".dsh-mig-", suffix=".tar.gz", dir=str(output_tar.parent)
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        rel_files = _scan_directory_no_symlinks(staging_dir)
        ordered = ["manifest.json"] + [r for r in rel_files if r != "manifest.json"]
        with tarfile.open(tmp_path, mode="w:gz") as tf:
            for rel in ordered:
                full = staging_dir / Path(*PurePosixPath(rel).parts)
                if full.is_file():
                    tf.add(full, arcname=rel, recursive=False)
        os.replace(tmp_path, output_tar)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def prune_backup_archives(archive_path: str | Path, keep: int) -> list[Path]:
    """扫描归档所在目录中的 dsh-backup-*.tar.gz 与 dsh-auto-backup-*.tar.gz，按修改时间倒序保留最新 keep 份。"""
    if int(keep) < 1:
        raise MigrationError(f"--keep 必须为不小于 1 的正整数，当前值: {keep}")
    target = Path(archive_path)
    parent = target.parent
    if not parent.is_dir():
        return []
    target_resolved = target.resolve() if target.exists() else None

    matched: list[tuple[int, str, Path]] = []
    for item in parent.iterdir():
        if item.is_symlink() or not item.is_file():
            continue
        if fnmatch.fnmatch(item.name, "dsh-backup-*.tar.gz") or fnmatch.fnmatch(
            item.name, "dsh-auto-backup-*.tar.gz"
        ):
            try:
                st = item.stat()
            except OSError:
                continue
            matched.append((int(st.st_mtime_ns), item.name, item))

    matched.sort(key=lambda t: (t[0], t[1]), reverse=True)
    if len(matched) <= keep:
        return []

    kept_paths = {t[2].resolve() for t in matched[:keep]}
    if target_resolved is not None and any(t[2].resolve() == target_resolved for t in matched):
        if target_resolved not in kept_paths and kept_paths:
            # 确保本次刚刚生成的归档不会因文件系统秒级时钟颗粒度而被误删
            oldest_kept = matched[keep - 1][2].resolve()
            kept_paths.discard(oldest_kept)
            kept_paths.add(target_resolved)

    removed: list[Path] = []
    for _, _, cand in matched:
        if cand.resolve() not in kept_paths:
            cand.unlink(missing_ok=True)
            removed.append(cand)
    return removed


def export_migration(
    output_path: str | Path,
    *,
    db_url: str | None = None,
    sa_engine: Any = None,
    skip_volumes: bool = False,
    exclude_media: bool = False,
    keep: int | None = None,
) -> dict[str, Any]:
    """执行完整迁移导出，返回生成的 manifest 字典。"""
    if keep is not None and int(keep) < 1:
        raise MigrationError(f"--keep 必须为不小于 1 的正整数，当前值: {keep}")
    out = Path(output_path)
    as_tar = _is_tar_archive_path(out)

    with tempfile.TemporaryDirectory(prefix="dsh-mig-export-") as tmp_dir_str:
        staging_dir = Path(tmp_dir_str) if as_tar else out
        if not as_tar:
            if staging_dir.exists() and any(staging_dir.iterdir()):
                raise MigrationError(
                    f"导出目标目录非空，为防混淆旧文件请指定新目录或 .tar.gz: {staging_dir}"
                )
            staging_dir.mkdir(parents=True, exist_ok=True)

        tables_dir = staging_dir / "tables"
        tables_dir.mkdir(parents=True, exist_ok=True)

        if sa_engine is not None or db_url:
            table_counts = _export_tables_sqlalchemy(
                db_url, tables_dir, sa_engine=sa_engine
            )
        else:
            container = _detect_platform_db_container()
            table_counts = _export_from_container(container, staging_dir, tables_dir)

        volumes_meta: list[dict[str, Any]] = []
        if not skip_volumes:
            volumes_meta = _export_volumes(
                staging_dir / "volumes", exclude_media=bool(exclude_media)
            )

        manifest = _build_manifest(
            staging_dir,
            table_counts,
            volumes_meta,
            skip_volumes,
            exclude_media=bool(exclude_media),
        )
        if as_tar:
            _pack_directory_to_tar_gz(staging_dir, out)

    if keep is not None:
        prune_backup_archives(out, int(keep))

    return manifest


def import_migration(
    input_path: str | Path,
    *,
    db_url: str | None = None,
    skip_volumes: bool = False,
) -> dict[str, Any]:
    """核验归档安全性与 SHA256 完整性后，执行跨版本自适应幂等恢复。"""
    src = Path(input_path)
    if not src.exists():
        raise MigrationError(f"输入迁移路径不存在: {src}")

    with tempfile.TemporaryDirectory(prefix="dsh-mig-import-") as tmp_dir_str:
        if src.is_dir():
            staging_dir = src
        else:
            staging_dir = Path(tmp_dir_str)
            _verify_and_extract_tar(src, staging_dir)

        manifest = _verify_manifest_and_files(staging_dir)
        tables_dir = staging_dir / "tables"
        manifest_tables = manifest.get("tables") or {}

        if db_url:
            restored_tables = _import_tables_sqlalchemy(
                db_url, tables_dir, manifest_tables
            )
        else:
            container = _detect_platform_db_container()
            restored_tables = _import_into_container(
                container, tables_dir, manifest_tables
            )

        restored_volumes = 0
        if not skip_volumes:
            volumes_meta = manifest.get("volumes") or []
            if isinstance(volumes_meta, list) and volumes_meta:
                restored_volumes = _import_volumes(staging_dir, volumes_meta)

        return {
            "schema_version": manifest["schema_version"],
            "restored_tables": restored_tables,
            "restored_volumes": restored_volumes,
        }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="migration-tool.py",
        description="渝电小信（dsh-web-intranet）跨版本平滑数据导出与导入迁移工具",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    exp = sub.add_parser("export", help="导出核心业务表、持久卷与 SHA256 校验清单")
    exp.add_argument(
        "output_pos",
        nargs="?",
        default="",
        help="可选位置参数输出路径（等价于 --output）",
    )
    exp.add_argument(
        "--output",
        default="",
        help="输出目录或 .tar.gz / .tgz 归档路径",
    )
    exp.add_argument(
        "--db-url",
        default="",
        help="可选 SQLAlchemy 数据库连接串（未传时自动探测运行中的 platform-db 容器）",
    )
    exp.add_argument(
        "--skip-volumes",
        action="store_true",
        help="仅导出逻辑数据库表，跳过容器持久卷打包",
    )
    exp.add_argument(
        "--exclude-media",
        action="store_true",
        help="导出持久卷时跳过 dsh-catalog-media 展陈媒体卷（防止大体积视频归档膨胀）",
    )
    exp.add_argument(
        "--keep",
        type=int,
        default=None,
        help="导出成功后在归档同目录保留最新 N 份 dsh-backup-*.tar.gz 归档（N >= 1）",
    )

    imp = sub.add_parser("import", help="校验 SHA256 与路径安全后跨版本幂等导入数据")
    imp.add_argument(
        "--input",
        required=True,
        help="输入迁移目录或 .tar.gz / .tgz 归档路径",
    )
    imp.add_argument(
        "--db-url",
        default="",
        help="可选 SQLAlchemy 数据库连接串（未传时自动探测运行中的 platform-db 容器）",
    )
    imp.add_argument(
        "--skip-volumes",
        action="store_true",
        help="仅导入逻辑数据库表，跳过容器持久卷恢复",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    db_url = (args.db_url or "").strip() or None

    try:
        if args.command == "export":
            resolved_out = (args.output or args.output_pos or "").strip()
            if not resolved_out:
                raise MigrationError("export 必须通过 --output 或位置参数指定输出归档路径")
            manifest = export_migration(
                resolved_out,
                db_url=db_url,
                skip_volumes=bool(args.skip_volumes),
                exclude_media=bool(getattr(args, "exclude_media", False)),
                keep=args.keep,
            )
            total_rows = sum(manifest["tables"].values())
            print(
                f"[migration] 导出成功 -> {resolved_out} "
                f"(schema={manifest['schema_version']}, "
                f"tables={len(manifest['tables'])}, rows={total_rows}, "
                f"files={len(manifest['files'])})"
            )
            return 0

        if args.command == "import":
            result = import_migration(
                args.input,
                db_url=db_url,
                skip_volumes=bool(args.skip_volumes),
            )
            total_rows = sum(result["restored_tables"].values())
            print(
                f"[migration] 导入成功 <- {args.input} "
                f"(schema={result['schema_version']}, "
                f"rows={total_rows}, volumes={result['restored_volumes']})"
            )
            return 0
    except MigrationError as exc:
        print(f"[migration] 错误: {exc}", file=sys.stderr)
        return 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
