"""ADR 0006 数据模型收敛与运行时 Schema 对齐（0032）。

1. 修复 library_doc_chunks 正文列断层（0031 建表列名为 content，运行时读写 chunk_text），
   并重建 PostgreSQL 全文检索 GIN 索引与复合索引；
2. 对齐 library_docs（补齐 rel_path 并清零已退役的多人协同/大对象旧列）与 egress_whitelist（补齐 rule_type）；
3. 将运行期兜底建表的 4 张核心表纳入 Alembic 正式迁移链：
   platform_disabled_users / mirror_package_meta / mirror_requests / egress_settings；
4. 删除 0031 遗留的 7 张已退役表（user_vault_credentials 与 6 张团队协同资料库表），
   使 Alembic 升级终点与核心业务表契约及运行期存储层完全一致。
"""

import sqlalchemy as sa
from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None

_RETIRED_LIBRARY_DOC_COLS = (
    "parent_id",
    "source",
    "artifact_path",
    "artifact_session_id",
    "blob_b64",
    "version_no",
)

_RETIRED_TABLES = (
    "user_vault_credentials",
    "library_user_views",
    "library_user_stars",
    "library_doc_comments",
    "library_doc_versions",
    "library_space_members",
    "library_spaces",
)


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    insp = sa.inspect(bind)
    existing_tables = set(insp.get_table_names())
    ts_type = sa.DateTime(timezone=True) if is_pg else sa.Text

    # 1. 补全运行期创建的 4 张核心表（兼容存量已建表环境）
    if "platform_disabled_users" not in existing_tables:
        op.create_table(
            "platform_disabled_users",
            sa.Column("username", sa.Text, primary_key=True),
            sa.Column("reason", sa.Text, nullable=False, server_default=""),
            sa.Column("disabled_by", sa.Text, nullable=False, server_default=""),
            sa.Column("disabled_at", sa.Text, nullable=False, server_default=""),
        )

    if "mirror_package_meta" not in existing_tables:
        op.create_table(
            "mirror_package_meta",
            sa.Column("ecosystem", sa.Text, primary_key=True),
            sa.Column("pkg_key", sa.Text, primary_key=True),
            sa.Column("category", sa.Text, nullable=False, server_default="deps"),
            sa.Column("summary_zh", sa.Text, nullable=False, server_default=""),
            sa.Column("featured", sa.Boolean, nullable=False, server_default=sa.false()),
            sa.Column("updated_by", sa.Text, nullable=False, server_default=""),
            sa.Column("updated_at", ts_type, nullable=True),
        )

    if "mirror_requests" not in existing_tables:
        op.create_table(
            "mirror_requests",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("ecosystem", sa.Text, nullable=False),
            sa.Column("pkg_name", sa.Text, nullable=False),
            sa.Column("version_hint", sa.Text, nullable=False, server_default=""),
            sa.Column("reason", sa.Text, nullable=False, server_default=""),
            sa.Column("status", sa.Text, nullable=False, server_default="pending"),
            sa.Column("requester", sa.Text, nullable=False),
            sa.Column("requester_name", sa.Text, nullable=False, server_default=""),
            sa.Column("admin_note", sa.Text, nullable=False, server_default=""),
            sa.Column("handled_by", sa.Text, nullable=False, server_default=""),
            sa.Column("created_at", ts_type, nullable=True),
            sa.Column("updated_at", ts_type, nullable=True),
        )

    if "egress_settings" not in existing_tables:
        op.create_table(
            "egress_settings",
            sa.Column("key", sa.Text, primary_key=True),
            sa.Column("value", sa.Text, nullable=False, server_default=""),
            sa.Column("updated_by", sa.Text, nullable=False, server_default=""),
            sa.Column("updated_at", sa.Text, nullable=False, server_default=""),
        )

    # 2. 对齐 egress_whitelist.rule_type
    if "egress_whitelist" in existing_tables:
        ew_cols = {c["name"] for c in insp.get_columns("egress_whitelist")}
        if "rule_type" not in ew_cols:
            op.add_column(
                "egress_whitelist",
                sa.Column("rule_type", sa.Text, nullable=False, server_default="allow"),
            )

    # 3. 对齐 library_docs（补 rel_path，清理 0031 退役列）
    if "library_docs" in existing_tables:
        ld_cols = {c["name"] for c in insp.get_columns("library_docs")}
        if "rel_path" not in ld_cols:
            op.add_column(
                "library_docs",
                sa.Column("rel_path", sa.Text, nullable=False, server_default=""),
            )
        dead_ld_cols = [c for c in _RETIRED_LIBRARY_DOC_COLS if c in ld_cols]
        if dead_ld_cols:
            with op.batch_alter_table("library_docs") as batch_op:
                for col_name in dead_ld_cols:
                    batch_op.drop_column(col_name)
        op.execute(
            "CREATE INDEX IF NOT EXISTS idx_library_docs_space"
            " ON library_docs (space_id)"
        )

    # 4. 修复 library_doc_chunks：content -> chunk_text 并重建 PG 全文检索 GIN 索引
    if "library_doc_chunks" in existing_tables:
        if is_pg:
            op.execute("DROP INDEX IF EXISTS ix_library_doc_chunks_fts")
        chunk_cols = {c["name"] for c in insp.get_columns("library_doc_chunks")}
        if "content" in chunk_cols and "chunk_text" not in chunk_cols:
            op.execute(
                "ALTER TABLE library_doc_chunks RENAME COLUMN content TO chunk_text"
            )
        elif "content" in chunk_cols and "chunk_text" in chunk_cols:
            op.execute(
                "UPDATE library_doc_chunks"
                " SET chunk_text = content"
                " WHERE (chunk_text IS NULL OR chunk_text = '')"
                "   AND content IS NOT NULL AND content != ''"
            )
            with op.batch_alter_table("library_doc_chunks") as batch_op:
                batch_op.drop_column("content")
        elif "chunk_text" not in chunk_cols:
            op.add_column(
                "library_doc_chunks",
                sa.Column("chunk_text", sa.Text, nullable=False, server_default=""),
            )

        if is_pg:
            op.execute(
                "UPDATE library_doc_chunks SET chunk_text = '' WHERE chunk_text IS NULL"
            )
            op.execute(
                "ALTER TABLE library_doc_chunks ALTER COLUMN chunk_text SET DEFAULT ''"
            )
            op.execute(
                "ALTER TABLE library_doc_chunks ALTER COLUMN chunk_index SET DEFAULT 0"
            )
            op.execute(
                "CREATE INDEX IF NOT EXISTS ix_library_doc_chunks_fts"
                " ON library_doc_chunks USING GIN"
                " (to_tsvector('simple', coalesce(heading, '') || ' ' || coalesce(chunk_text, '')))"
            )

        op.execute(
            "CREATE INDEX IF NOT EXISTS idx_library_chunks_space_doc"
            " ON library_doc_chunks (space_id, doc_id)"
        )

    # 5. 删除 7 张 ADR 0006 已退役表（凭据保险箱与团队协同空间）
    for dead_table in _RETIRED_TABLES:
        op.execute(f"DROP TABLE IF EXISTS {dead_table}")


def downgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    insp = sa.inspect(bind)
    existing_tables = set(insp.get_table_names())

    # 恢复 0031 退役表
    if "library_spaces" not in existing_tables:
        op.create_table(
            "library_spaces",
            sa.Column("id", sa.Text, primary_key=True),
            sa.Column("kind", sa.Text, nullable=False),
            sa.Column("name", sa.Text, nullable=False),
            sa.Column("description", sa.Text, nullable=False, server_default=""),
            sa.Column("org_id", sa.Text, nullable=False, server_default=""),
            sa.Column("owner", sa.Text, nullable=False, server_default=""),
            sa.Column("readonly_for_members", sa.Integer, nullable=False, server_default="0"),
            sa.Column("created_at", sa.Text, nullable=False, server_default=""),
            sa.Column("updated_at", sa.Text, nullable=False, server_default=""),
        )
    if "library_space_members" not in existing_tables:
        op.create_table(
            "library_space_members",
            sa.Column("space_id", sa.Text, primary_key=True),
            sa.Column("username", sa.Text, primary_key=True),
            sa.Column("role", sa.Text, nullable=False, server_default="can_edit"),
            sa.Column("added_at", sa.Text, nullable=False, server_default=""),
        )
    if "library_doc_versions" not in existing_tables:
        op.create_table(
            "library_doc_versions",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("doc_id", sa.Text, nullable=False),
            sa.Column("version_no", sa.Integer, nullable=False),
            sa.Column("content_text", sa.Text, nullable=False, server_default=""),
            sa.Column("blob_b64", sa.Text, nullable=False, server_default=""),
            sa.Column("size_bytes", sa.Integer, nullable=False, server_default="0"),
            sa.Column("note", sa.Text, nullable=False, server_default=""),
            sa.Column("editor", sa.Text, nullable=False, server_default=""),
            sa.Column("created_at", sa.Text, nullable=False, server_default=""),
        )
        op.create_index("ix_library_doc_versions_doc", "library_doc_versions", ["doc_id", "version_no"])
    if "library_doc_comments" not in existing_tables:
        op.create_table(
            "library_doc_comments",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("doc_id", sa.Text, nullable=False),
            sa.Column("author", sa.Text, nullable=False),
            sa.Column("quote_text", sa.Text, nullable=False, server_default=""),
            sa.Column("comment_text", sa.Text, nullable=False),
            sa.Column("resolved", sa.Integer, nullable=False, server_default="0"),
            sa.Column("created_at", sa.Text, nullable=False, server_default=""),
        )
        op.create_index("ix_library_doc_comments_doc", "library_doc_comments", ["doc_id"])
    if "library_user_stars" not in existing_tables:
        op.create_table(
            "library_user_stars",
            sa.Column("username", sa.Text, primary_key=True),
            sa.Column("doc_id", sa.Text, primary_key=True),
            sa.Column("created_at", sa.Text, nullable=False, server_default=""),
        )
    if "library_user_views" not in existing_tables:
        op.create_table(
            "library_user_views",
            sa.Column("username", sa.Text, primary_key=True),
            sa.Column("doc_id", sa.Text, primary_key=True),
            sa.Column("viewed_at", sa.Text, nullable=False, server_default=""),
        )
    if "user_vault_credentials" not in existing_tables:
        op.create_table(
            "user_vault_credentials",
            sa.Column("username", sa.Text, primary_key=True),
            sa.Column("isc_username", sa.Text, nullable=False, server_default=""),
            sa.Column("ciphertext_b64", sa.Text, nullable=False),
            sa.Column("updated_at", sa.Text, nullable=False, server_default=""),
        )

    # 回退 library_doc_chunks: chunk_text -> content
    if "library_doc_chunks" in existing_tables:
        if is_pg:
            op.execute("DROP INDEX IF EXISTS ix_library_doc_chunks_fts")
        op.execute("DROP INDEX IF EXISTS idx_library_chunks_space_doc")
        chunk_cols = {c["name"] for c in insp.get_columns("library_doc_chunks")}
        if "chunk_text" in chunk_cols and "content" not in chunk_cols:
            op.execute(
                "ALTER TABLE library_doc_chunks RENAME COLUMN chunk_text TO content"
            )
        if is_pg:
            op.execute(
                "CREATE INDEX IF NOT EXISTS ix_library_doc_chunks_fts"
                " ON library_doc_chunks USING GIN"
                " (to_tsvector('simple', coalesce(heading, '') || ' ' || coalesce(content, '')))"
            )

    # 回退 library_docs
    if "library_docs" in existing_tables:
        op.execute("DROP INDEX IF EXISTS idx_library_docs_space")
        ld_cols = {c["name"] for c in insp.get_columns("library_docs")}
        with op.batch_alter_table("library_docs") as batch_op:
            if "rel_path" in ld_cols:
                batch_op.drop_column("rel_path")
            for col_name, col_type, default_val in (
                ("parent_id", sa.Text, ""),
                ("source", sa.Text, "online"),
                ("artifact_path", sa.Text, ""),
                ("artifact_session_id", sa.Text, ""),
                ("blob_b64", sa.Text, ""),
                ("version_no", sa.Integer, "1"),
            ):
                if col_name not in ld_cols:
                    batch_op.add_column(
                        sa.Column(col_name, col_type, nullable=False, server_default=default_val)
                    )

    if "egress_whitelist" in existing_tables:
        ew_cols = {c["name"] for c in insp.get_columns("egress_whitelist")}
        if "rule_type" in ew_cols:
            with op.batch_alter_table("egress_whitelist") as batch_op:
                batch_op.drop_column("rule_type")

    for tbl in (
        "egress_settings",
        "mirror_requests",
        "mirror_package_meta",
        "platform_disabled_users",
    ):
        op.execute(f"DROP TABLE IF EXISTS {tbl}")
