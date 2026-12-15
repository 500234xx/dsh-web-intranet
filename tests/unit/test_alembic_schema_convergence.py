"""Alembic 0032 迁移与运行期 Schema 对齐单元测试。"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext

REPO_ROOT = Path(__file__).resolve().parents[2]
PLATFORM_DIR = REPO_ROOT / "deploy" / "platform"
MIGRATION_TOOL_PATH = REPO_ROOT / "deploy" / "migration-tool.py"

if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))

from app.foundation import MirrorGovernanceStore, UserStatusStore  # noqa: E402
from app.library import LibraryStore  # noqa: E402
from app.security import EgressWhitelistStore  # noqa: E402


def _load_core_tables() -> set[str]:
    spec = importlib.util.spec_from_file_location("migration_tool_schema_test", MIGRATION_TOOL_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return set(mod.CORE_TABLES)


def _alembic_cfg(db_url: str, monkeypatch) -> Config:
    monkeypatch.setenv("DATABASE_URL", db_url)
    cfg = Config(str(PLATFORM_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(PLATFORM_DIR / "alembic"))
    return cfg


def test_alembic_0001_to_head_matches_core_tables_and_stores(tmp_path: Path, monkeypatch):
    """新库从 0001 一路升级到 head(0033)：覆盖全部 26 张核心表、清零 7 张退役表、library_doc_chunks.chunk_text 可直接读写检索。"""
    db_url = f"sqlite:///{(tmp_path / 'fresh.db').as_posix()}"
    cfg = _alembic_cfg(db_url, monkeypatch)
    command.upgrade(cfg, "head")

    engine = sa.create_engine(db_url)
    try:
        with engine.connect() as conn:
            rev = MigrationContext.configure(conn).get_current_revision()
        assert rev == "0039"

        with engine.connect() as conn:
            fast_ptc_val = conn.execute(
                sa.text("SELECT value FROM platform_config WHERE key = 'fast_mode_ptc_default'")
            ).scalar()
        assert fast_ptc_val in (None, "1")

        insp = sa.inspect(engine)
        tables = set(insp.get_table_names())
        core_tables = _load_core_tables()
        assert core_tables.issubset(tables), f"缺失核心表: {core_tables - tables}"
        assert "seen_users" in tables
        assert "user_schedule_states" in tables
        assert "user_kb_tokens" in tables

        retired_tables = {
            "user_vault_credentials",
            "library_spaces",
            "library_space_members",
            "library_doc_versions",
            "library_doc_comments",
            "library_user_stars",
            "library_user_views",
        }
        assert tables.isdisjoint(retired_tables), f"新库仍残留退役表: {tables & retired_tables}"

        chunk_cols = {c["name"] for c in insp.get_columns("library_doc_chunks")}
        assert "chunk_text" in chunk_cols
        assert "content" not in chunk_cols

        doc_cols = {c["name"] for c in insp.get_columns("library_docs")}
        assert "rel_path" in doc_cols
        for dead_col in ("parent_id", "source", "artifact_path", "artifact_session_id", "blob_b64", "version_no"):
            assert dead_col not in doc_cols

        ew_cols = {c["name"] for c in insp.get_columns("egress_whitelist")}
        assert "rule_type" in ew_cols

        # 运行期各存储层直接在 Alembic 建好的库上工作（不依赖先删表重建）
        lib = LibraryStore(engine)
        sync_res = lib.sync_personal_items(
            "alice",
            [
                {
                    "rel_path": "表格对账与数据专员/迎峰度冬统计.md",
                    "title": "迎峰度冬统计.md",
                    "ext": ".md",
                    "content_text": "# 负荷概况\n城南变电站峰值负荷达到 186MW，同比上升 8%。",
                }
            ],
            prune_missing=True,
        )
        assert sync_res == {"ok": True, "synced": 1, "skipped": 0, "pruned": 0, "kb_synced": 0}
        hits = lib.search_personal("alice", "186MW")
        assert len(hits) == 1
        assert hits[0]["rel_path"] == "表格对账与数据专员/迎峰度冬统计.md"

        egress = EgressWhitelistStore(engine)
        egress.set_mode("whitelist", actor="admin")
        assert egress.get_mode() == "whitelist"
        egress.add_rule("admin", "intranet.sgcc.com.cn", port=443, rule_type="allow")
        assert any(
            r["host"] == "intranet.sgcc.com.cn" and r["rule_type"] == "allow"
            for r in egress.list_rules()
        )

        dis = UserStatusStore(engine)
        dis.set_disabled("bob", True, reason="离职", actor="admin")
        assert "bob" in dis.disabled_usernames()

        mirrors = MirrorGovernanceStore(engine)
        mirrors.upsert_package_meta(
            "admin",
            ecosystem="pypi",
            pkg_key="pandas",
            category="data",
            summary_zh="数据分析",
            featured=True,
        )
        assert "pandas" in mirrors.list_package_meta("pypi")
        req = mirrors.create_request(
            ecosystem="pypi",
            pkg_name="scipy",
            version_hint="1.14",
            reason="数值计算",
            requester="alice",
        )
        assert req["pkg_name"] == "scipy"
    finally:
        engine.dispose()


def test_alembic_0031_existing_db_with_runtime_tables_upgrades_and_roundtrips(tmp_path: Path, monkeypatch):
    """存量库处于 0031 且运行期已兜底创建 4 张表和补列、且 library_doc_chunks.content 存有历史数据时，升 0032 幂等无损且支持降级再升。"""
    db_url = f"sqlite:///{(tmp_path / 'existing.db').as_posix()}"
    cfg = _alembic_cfg(db_url, monkeypatch)
    command.upgrade(cfg, "0031")

    engine = sa.create_engine(db_url)
    try:
        # 模拟老版本平台服务启动后：已运行过 ensure() 兜底建表/补列，且 library_doc_chunks 存在 0031 列名 content 数据
        UserStatusStore(engine).ensure()
        MirrorGovernanceStore(engine).ensure()
        EgressWhitelistStore(engine).ensure()
        with engine.begin() as conn:
            conn.execute(sa.text("ALTER TABLE library_docs ADD COLUMN rel_path TEXT NOT NULL DEFAULT ''"))
            conn.execute(
                sa.text(
                    "INSERT INTO library_docs"
                    " (id, space_id, rel_path, is_folder, title, ext, mime_type, size_bytes,"
                    "  content_text, created_by, updated_by, created_at, updated_at, is_deleted)"
                    " VALUES ('doc-legacy', 'personal:alice', '通用助手/历史纪要.md', 0, '历史纪要.md',"
                    "  '.md', 'text/markdown', 64, '电力调度巡检关键结论', 'alice', 'alice',"
                    "  '2026-11-30T10:00:00Z', '2026-11-30T10:00:00Z', 0)"
                )
            )
            conn.execute(
                sa.text(
                    "INSERT INTO library_doc_chunks (doc_id, space_id, chunk_index, heading, content)"
                    " VALUES ('doc-legacy', 'personal:alice', 0, '巡检摘要', '电力调度巡检关键结论')"
                )
            )

        # 幂等升级到 0032
        command.upgrade(cfg, "head")

        insp = sa.inspect(engine)
        chunk_cols = {c["name"] for c in insp.get_columns("library_doc_chunks")}
        assert chunk_cols >= {"id", "doc_id", "space_id", "chunk_index", "heading", "chunk_text"}
        assert "content" not in chunk_cols
        assert "user_vault_credentials" not in set(insp.get_table_names())

        # 验证历史分块正文已无损保留在 chunk_text 并可被检索命中
        lib = LibraryStore(engine)
        hits = lib.search_personal("alice", "电力调度巡检")
        assert len(hits) == 1
        assert hits[0]["doc_id"] == "doc-legacy"
        assert "电力调度巡检关键结论" in hits[0]["snippet"]

        # 验证降级 0031 再升级 0032 往返无报错
        command.downgrade(cfg, "0031")
        insp_down = sa.inspect(engine)
        assert "content" in {c["name"] for c in insp_down.get_columns("library_doc_chunks")}
        assert "user_vault_credentials" in set(insp_down.get_table_names())

        command.upgrade(cfg, "0032")
        insp_up2 = sa.inspect(engine)
        assert "chunk_text" in {c["name"] for c in insp_up2.get_columns("library_doc_chunks")}
        assert "user_vault_credentials" not in set(insp_up2.get_table_names())
    finally:
        engine.dispose()


def test_library_store_ensure_self_heals_0031_chunk_content_column(tmp_path: Path):
    """即使未跑 0032 直接在 0031 表结构上调用 LibraryStore.ensure()，也能自愈将 content 重命名为 chunk_text。"""
    db_url = f"sqlite:///{(tmp_path / 'selfheal.db').as_posix()}"
    engine = sa.create_engine(db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                sa.text(
                    "CREATE TABLE library_docs ("
                    " id TEXT PRIMARY KEY,"
                    " space_id TEXT NOT NULL,"
                    " is_folder INTEGER NOT NULL DEFAULT 0,"
                    " title TEXT NOT NULL,"
                    " ext TEXT NOT NULL DEFAULT '',"
                    " mime_type TEXT NOT NULL DEFAULT '',"
                    " size_bytes INTEGER NOT NULL DEFAULT 0,"
                    " content_text TEXT NOT NULL DEFAULT '',"
                    " created_by TEXT NOT NULL DEFAULT '',"
                    " updated_by TEXT NOT NULL DEFAULT '',"
                    " created_at TEXT NOT NULL DEFAULT '',"
                    " updated_at TEXT NOT NULL DEFAULT '',"
                    " is_deleted INTEGER NOT NULL DEFAULT 0)"
                )
            )
            conn.execute(
                sa.text(
                    "CREATE TABLE library_doc_chunks ("
                    " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                    " doc_id TEXT NOT NULL,"
                    " space_id TEXT NOT NULL,"
                    " chunk_index INTEGER NOT NULL,"
                    " heading TEXT NOT NULL DEFAULT '',"
                    " content TEXT NOT NULL)"
                )
            )
            conn.execute(
                sa.text(
                    "INSERT INTO library_docs (id, space_id, title, content_text)"
                    " VALUES ('legacy-1', 'personal:alice', '旧文档.md', '旧正文信号')"
                )
            )
            conn.execute(
                sa.text(
                    "INSERT INTO library_doc_chunks (doc_id, space_id, chunk_index, heading, content)"
                    " VALUES ('legacy-1', 'personal:alice', 0, '标题', '旧正文信号')"
                )
            )

        lib = LibraryStore(engine)
        res = lib.sync_personal_items(
            "alice",
            [
                {
                    "rel_path": "通用助手/新文档.md",
                    "title": "新文档.md",
                    "ext": ".md",
                    "content_text": "新正文信号 2026",
                }
            ],
            prune_missing=False,
        )
        assert res["synced"] == 1
        assert len(lib.search_personal("alice", "旧正文信号")) == 1
        assert len(lib.search_personal("alice", "新正文信号")) == 1
    finally:
        engine.dispose()
