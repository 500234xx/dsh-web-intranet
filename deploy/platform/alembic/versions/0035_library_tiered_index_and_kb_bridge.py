"""资料库三层树状索引（L0/L1/L2）与公司级知识服务底座对接 Schema（ADR 0010）。

新增 2 张索引表并扩展 library_doc_chunks 章节定位列（零复活 ADR 0006 退役表）：
1. library_folder_index（L0 文件夹级业务导览摘要）；
2. library_doc_index（L1 文档级摘要、关键词、完整章节树与知识底座同步哈希）；
3. library_doc_chunks 扩展 section_id / section_path / start_char / end_char（L2 章节语义切块）。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def _table_names(bind) -> set[str]:
    return set(sa.inspect(bind).get_table_names())


def _column_names(bind, table_name: str) -> set[str]:
    insp = sa.inspect(bind)
    if table_name not in insp.get_table_names():
        return set()
    return {c["name"] for c in insp.get_columns(table_name)}


def _index_names(bind, table_name: str) -> set[str]:
    insp = sa.inspect(bind)
    if table_name not in insp.get_table_names():
        return set()
    return {ix["name"] for ix in insp.get_indexes(table_name) if ix.get("name")}


def upgrade() -> None:
    bind = op.get_bind()
    existing = _table_names(bind)

    if "library_folder_index" not in existing:
        op.create_table(
            "library_folder_index",
            sa.Column("space_id", sa.String(160), primary_key=True),
            sa.Column("folder_path", sa.String(500), primary_key=True),
            sa.Column("doc_count", sa.Integer, nullable=False, server_default="0"),
            sa.Column("summary", sa.Text, nullable=False, server_default=""),
            sa.Column("keywords_json", sa.Text, nullable=False, server_default="[]"),
            sa.Column("source_hash", sa.String(64), nullable=False, server_default=""),
            sa.Column("updated_at", sa.String(64), nullable=False, server_default=""),
        )
    if "ix_library_folder_index_space" not in _index_names(bind, "library_folder_index"):
        op.create_index("ix_library_folder_index_space", "library_folder_index", ["space_id"])

    if "library_doc_index" not in existing:
        op.create_table(
            "library_doc_index",
            sa.Column("doc_id", sa.String(128), primary_key=True),
            sa.Column("space_id", sa.String(160), nullable=False, server_default=""),
            sa.Column("rel_path", sa.Text, nullable=False, server_default=""),
            sa.Column("folder_path", sa.String(500), nullable=False, server_default=""),
            sa.Column("content_hash", sa.String(64), nullable=False, server_default=""),
            sa.Column("index_status", sa.String(32), nullable=False, server_default="pending"),
            sa.Column("index_error", sa.Text, nullable=False, server_default=""),
            sa.Column("summary", sa.Text, nullable=False, server_default=""),
            sa.Column("keywords_json", sa.Text, nullable=False, server_default="[]"),
            sa.Column("outline_json", sa.Text, nullable=False, server_default="[]"),
            sa.Column("kb_synced_hash", sa.String(64), nullable=False, server_default=""),
            sa.Column("indexed_at", sa.String(64), nullable=False, server_default=""),
            sa.Column("updated_at", sa.String(64), nullable=False, server_default=""),
        )
    if "ix_library_doc_index_space_status" not in _index_names(bind, "library_doc_index"):
        op.create_index("ix_library_doc_index_space_status", "library_doc_index", ["space_id", "index_status"])

    chunk_cols = _column_names(bind, "library_doc_chunks")
    if chunk_cols:
        with op.batch_alter_table("library_doc_chunks") as batch_op:
            if "section_id" not in chunk_cols:
                batch_op.add_column(sa.Column("section_id", sa.String(64), nullable=False, server_default=""))
            if "section_path" not in chunk_cols:
                batch_op.add_column(sa.Column("section_path", sa.Text, nullable=False, server_default=""))
            if "start_char" not in chunk_cols:
                batch_op.add_column(sa.Column("start_char", sa.Integer, nullable=False, server_default="0"))
            if "end_char" not in chunk_cols:
                batch_op.add_column(sa.Column("end_char", sa.Integer, nullable=False, server_default="0"))
        if "ix_library_doc_chunks_section" not in _index_names(bind, "library_doc_chunks"):
            op.create_index("ix_library_doc_chunks_section", "library_doc_chunks", ["doc_id", "section_id"])


def downgrade() -> None:
    bind = op.get_bind()
    existing = _table_names(bind)

    if "library_doc_chunks" in existing:
        if "ix_library_doc_chunks_section" in _index_names(bind, "library_doc_chunks"):
            op.drop_index("ix_library_doc_chunks_section", table_name="library_doc_chunks")
        chunk_cols = _column_names(bind, "library_doc_chunks")
        drop_cols = [c for c in ("end_char", "start_char", "section_path", "section_id") if c in chunk_cols]
        if drop_cols:
            with op.batch_alter_table("library_doc_chunks") as batch_op:
                for col in drop_cols:
                    batch_op.drop_column(col)

    for tbl in ("library_doc_index", "library_folder_index"):
        if tbl in existing:
            op.drop_table(tbl)
