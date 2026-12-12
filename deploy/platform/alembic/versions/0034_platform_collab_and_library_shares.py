"""平台级 Univer 多人实时协同与资料库原地协同共享 Schema（ADR 0010）。

新增 6 张独立表（绝不复活 ADR 0006 已退役黑名单表）：
1. collab_docs / collab_acl / collab_snapshots：平台级协同文档房间、动态成员 ACL 与版本快照；
2. library_shares / library_share_acl / library_share_files：资料库单文件/文件夹原地共享与受控共享目录文件清单。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def _table_names(bind) -> set[str]:
    return set(sa.inspect(bind).get_table_names())


def _index_names(bind, table_name: str) -> set[str]:
    insp = sa.inspect(bind)
    if table_name not in insp.get_table_names():
        return set()
    return {ix["name"] for ix in insp.get_indexes(table_name) if ix.get("name")}


def upgrade() -> None:
    bind = op.get_bind()
    existing = _table_names(bind)

    if "collab_docs" not in existing:
        op.create_table(
            "collab_docs",
            sa.Column("collab_id", sa.String(128), primary_key=True),
            sa.Column("unit_id", sa.String(128), nullable=False, server_default=""),
            sa.Column("doc_type", sa.String(16), nullable=False, server_default="docx"),
            sa.Column("title", sa.String(512), nullable=False, server_default="未命名协同文稿"),
            sa.Column("source_app", sa.String(128), nullable=False, server_default=""),
            sa.Column("source_ref", sa.String(256), nullable=False, server_default=""),
            sa.Column("visibility_scope", sa.String(32), nullable=False, server_default="library"),
            sa.Column("owner_username", sa.String(128), nullable=False, server_default=""),
            sa.Column("share_id", sa.String(128), nullable=False, server_default=""),
            sa.Column("rev", sa.Integer, nullable=False, server_default="1"),
            sa.Column("sha256", sa.String(64), nullable=False, server_default=""),
            sa.Column("locked", sa.Integer, nullable=False, server_default="0"),
            sa.Column("state_json", sa.Text, nullable=False, server_default="{}"),
            sa.Column("storage_rel_path", sa.Text, nullable=False, server_default=""),
            sa.Column("created_at", sa.String(64), nullable=False, server_default=""),
            sa.Column("updated_at", sa.String(64), nullable=False, server_default=""),
        )
    if "ix_collab_docs_scope_owner" not in _index_names(bind, "collab_docs"):
        op.create_index("ix_collab_docs_scope_owner", "collab_docs", ["visibility_scope", "owner_username"])
    if "ix_collab_docs_source" not in _index_names(bind, "collab_docs"):
        op.create_index("ix_collab_docs_source", "collab_docs", ["source_app", "source_ref"])

    if "collab_acl" not in existing:
        op.create_table(
            "collab_acl",
            sa.Column("collab_id", sa.String(128), primary_key=True),
            sa.Column("username", sa.String(128), primary_key=True),
            sa.Column("role", sa.String(16), nullable=False, server_default="viewer"),
            sa.Column("dept_label", sa.String(256), nullable=False, server_default=""),
            sa.Column("granted_by", sa.String(128), nullable=False, server_default=""),
            sa.Column("updated_at", sa.String(64), nullable=False, server_default=""),
        )
    if "ix_collab_acl_user" not in _index_names(bind, "collab_acl"):
        op.create_index("ix_collab_acl_user", "collab_acl", ["username"])

    if "collab_snapshots" not in existing:
        op.create_table(
            "collab_snapshots",
            sa.Column("snapshot_id", sa.String(128), primary_key=True),
            sa.Column("collab_id", sa.String(128), nullable=False),
            sa.Column("rev", sa.Integer, nullable=False, server_default="1"),
            sa.Column("label", sa.String(256), nullable=False, server_default=""),
            sa.Column("sha256", sa.String(64), nullable=False, server_default=""),
            sa.Column("state_json", sa.Text, nullable=False, server_default="{}"),
            sa.Column("file_rel_path", sa.Text, nullable=False, server_default=""),
            sa.Column("created_by", sa.String(128), nullable=False, server_default=""),
            sa.Column("created_at", sa.String(64), nullable=False, server_default=""),
        )
    if "ix_collab_snapshots_doc" not in _index_names(bind, "collab_snapshots"):
        op.create_index("ix_collab_snapshots_doc", "collab_snapshots", ["collab_id", "created_at"])

    if "library_shares" not in existing:
        op.create_table(
            "library_shares",
            sa.Column("share_id", sa.String(128), primary_key=True),
            sa.Column("owner_username", sa.String(128), nullable=False),
            sa.Column("kind", sa.String(16), nullable=False, server_default="file"),
            sa.Column("source_rel_path", sa.Text, nullable=False, server_default=""),
            sa.Column("title", sa.String(512), nullable=False, server_default=""),
            sa.Column("collab_id", sa.String(128), nullable=False, server_default=""),
            sa.Column("revoked", sa.Integer, nullable=False, server_default="0"),
            sa.Column("created_at", sa.String(64), nullable=False, server_default=""),
            sa.Column("updated_at", sa.String(64), nullable=False, server_default=""),
        )
    if "ix_library_shares_owner" not in _index_names(bind, "library_shares"):
        op.create_index("ix_library_shares_owner", "library_shares", ["owner_username", "revoked"])

    if "library_share_acl" not in existing:
        op.create_table(
            "library_share_acl",
            sa.Column("share_id", sa.String(128), primary_key=True),
            sa.Column("username", sa.String(128), primary_key=True),
            sa.Column("role", sa.String(16), nullable=False, server_default="viewer"),
            sa.Column("dept_label", sa.String(256), nullable=False, server_default=""),
            sa.Column("granted_by", sa.String(128), nullable=False, server_default=""),
            sa.Column("updated_at", sa.String(64), nullable=False, server_default=""),
        )
    if "ix_library_share_acl_user" not in _index_names(bind, "library_share_acl"):
        op.create_index("ix_library_share_acl_user", "library_share_acl", ["username"])

    if "library_share_files" not in existing:
        op.create_table(
            "library_share_files",
            sa.Column("file_id", sa.String(128), primary_key=True),
            sa.Column("share_id", sa.String(128), nullable=False),
            sa.Column("rel_path", sa.Text, nullable=False, server_default=""),
            sa.Column("title", sa.String(512), nullable=False, server_default=""),
            sa.Column("ext", sa.String(32), nullable=False, server_default=""),
            sa.Column("size_bytes", sa.Integer, nullable=False, server_default="0"),
            sa.Column("collab_id", sa.String(128), nullable=False, server_default=""),
            sa.Column("storage_rel_path", sa.Text, nullable=False, server_default=""),
            sa.Column("uploaded_by", sa.String(128), nullable=False, server_default=""),
            sa.Column("updated_by", sa.String(128), nullable=False, server_default=""),
            sa.Column("created_at", sa.String(64), nullable=False, server_default=""),
            sa.Column("updated_at", sa.String(64), nullable=False, server_default=""),
            sa.Column("is_deleted", sa.Integer, nullable=False, server_default="0"),
        )
    if "ix_library_share_files_share" not in _index_names(bind, "library_share_files"):
        op.create_index("ix_library_share_files_share", "library_share_files", ["share_id", "is_deleted"])


def downgrade() -> None:
    bind = op.get_bind()
    existing = _table_names(bind)
    for tbl in (
        "library_share_files",
        "library_share_acl",
        "library_shares",
        "collab_snapshots",
        "collab_acl",
        "collab_docs",
    ):
        if tbl in existing:
            op.drop_table(tbl)
