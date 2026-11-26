"""平台 2.0 核心架构升级（ADR 0003）：
1. 能力目录与 ISC 四级组织子树授权（catalog_items / user_enables / workshop_items / publish_requests），清零旧 market_installs；
2. 协同资料库与 PostgreSQL 分块全文检索（library_spaces / library_space_members / library_docs / library_doc_versions / library_doc_comments / library_user_stars / library_user_views / library_doc_chunks）；
3. 容器出站默认拒绝白名单（egress_whitelist）、个人 AES-256-GCM 凭据保险箱（user_vault_credentials）与受控浏览器逐帧高亮截图归档（audit_browser_frames）；
4. action_log 增补 preset_id 字段与静态检索索引。
"""

import json
import sqlalchemy as sa
from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    # 1. action_log 增加数字员工标识列（静态合规审计按数字员工筛选）
    op.add_column(
        "action_log",
        sa.Column("preset_id", sa.Text, nullable=False, server_default=""),
    )
    op.create_index("ix_action_log_at", "action_log", ["at"])
    op.create_index("ix_action_log_preset", "action_log", ["preset_id"])

    # 2. 统一能力目录与组织子树授权表
    op.create_table(
        "catalog_items",
        sa.Column("item", sa.Text, primary_key=True),
        sa.Column("category", sa.Text, nullable=False),          # app | preset | skill | mcp
        sa.Column("kind", sa.Text, nullable=False),              # plugin | preset | skill | mcp
        sa.Column("title", sa.Text, nullable=False, server_default=""),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("version", sa.Text, nullable=False, server_default="0.1.0"),
        sa.Column("visibility_mode", sa.Text, nullable=False, server_default="public"),  # public | orgs | users
        sa.Column("org_ids", sa.Text, nullable=False, server_default="[]"),
        sa.Column("usernames", sa.Text, nullable=False, server_default="[]"),
        sa.Column("default_enabled", sa.Integer, nullable=False, server_default="0"),
        sa.Column("spec", sa.Text, nullable=False, server_default="{}"),
        sa.Column("source", sa.Text, nullable=False, server_default="admin"),            # builtin | admin | workshop
        sa.Column("created_by", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", sa.Text, nullable=False, server_default=""),
        sa.Column("updated_at", sa.Text, nullable=False, server_default=""),
    )

    op.create_table(
        "user_enables",
        sa.Column("username", sa.Text, primary_key=True),
        sa.Column("item", sa.Text, primary_key=True),
        sa.Column("state", sa.Text, nullable=False, server_default="enabled"),  # enabled | disabled
        sa.Column("updated_at", sa.Text, nullable=False, server_default=""),
    )

    op.create_table(
        "workshop_items",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("username", sa.Text, nullable=False),
        sa.Column("category", sa.Text, nullable=False),          # preset | skill | mcp
        sa.Column("slug", sa.Text, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("spec", sa.Text, nullable=False, server_default="{}"),
        sa.Column("status", sa.Text, nullable=False, server_default="active"),   # active | banned
        sa.Column("ban_reason", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", sa.Text, nullable=False, server_default=""),
        sa.Column("updated_at", sa.Text, nullable=False, server_default=""),
        sa.UniqueConstraint("username", "category", "slug", name="uq_workshop_user_cat_slug"),
    )

    op.create_table(
        "publish_requests",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("username", sa.Text, nullable=False),
        sa.Column("workshop_item_id", sa.Integer, nullable=False, server_default="0"),
        sa.Column("category", sa.Text, nullable=False),          # preset | skill | mcp
        sa.Column("slug", sa.Text, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("target_scope", sa.Text, nullable=False, server_default="dept"),  # dept | company
        sa.Column("target_org_ids", sa.Text, nullable=False, server_default="[]"),
        sa.Column("payload_json", sa.Text, nullable=False, server_default="{}"),
        sa.Column("note", sa.Text, nullable=False, server_default=""),
        sa.Column("status", sa.Text, nullable=False, server_default="pending"),     # pending | approved | rejected
        sa.Column("reviewer", sa.Text, nullable=False, server_default=""),
        sa.Column("review_note", sa.Text, nullable=False, server_default=""),
        sa.Column("published_item", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", sa.Text, nullable=False, server_default=""),
        sa.Column("reviewed_at", sa.Text, nullable=False, server_default=""),
    )

    # 迁移存量 market_installs 后彻底删除历史旧表
    insp = sa.inspect(bind)
    if "market_installs" in insp.get_table_names():
        rows = bind.execute(
            sa.text("SELECT username, kind, item, spec, created_by, created_at FROM market_installs")
        ).all()
        for r in rows:
            try:
                spec_obj = json.loads(r.spec or "{}")
            except Exception:
                spec_obj = {}
            ver = str(spec_obj.get("version") or "0.1.0")
            if r.username == "*":
                cat = "app" if r.kind == "plugin" else r.kind
                def_en = 1 if cat == "app" else 0
                bind.execute(
                    sa.text(
                        "INSERT INTO catalog_items"
                        " (item, category, kind, title, description, version,"
                        "  visibility_mode, org_ids, usernames, default_enabled,"
                        "  spec, source, created_by, created_at, updated_at)"
                        " VALUES (:item, :cat, :kind, :title, '', :ver,"
                        "  'public', '[]', '[]', :def_en, :spec, 'admin', :by, :at, :at)"
                        " ON CONFLICT (item) DO NOTHING"
                    ),
                    {
                        "item": r.item,
                        "cat": cat,
                        "kind": r.kind,
                        "title": spec_obj.get("title") or r.item,
                        "ver": ver,
                        "def_en": def_en,
                        "spec": json.dumps(spec_obj, ensure_ascii=False),
                        "by": r.created_by or "admin",
                        "at": r.created_at or "",
                    },
                )
            elif r.username:
                bind.execute(
                    sa.text(
                        "INSERT INTO user_enables (username, item, state, updated_at)"
                        " VALUES (:u, :i, 'enabled', :at)"
                        " ON CONFLICT (username, item) DO NOTHING"
                    ),
                    {"u": r.username, "i": r.item, "at": r.created_at or ""},
                )
        op.drop_table("market_installs")

    # 3. 资料库（Library）与分块全文索引表
    op.create_table(
        "library_spaces",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("kind", sa.Text, nullable=False),              # personal | dept | company_templates | team
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("org_id", sa.Text, nullable=False, server_default=""),
        sa.Column("owner", sa.Text, nullable=False, server_default=""),
        sa.Column("readonly_for_members", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.Text, nullable=False, server_default=""),
        sa.Column("updated_at", sa.Text, nullable=False, server_default=""),
    )

    op.create_table(
        "library_space_members",
        sa.Column("space_id", sa.Text, primary_key=True),
        sa.Column("username", sa.Text, primary_key=True),
        sa.Column("role", sa.Text, nullable=False, server_default="can_edit"),  # can_edit | view_only
        sa.Column("added_at", sa.Text, nullable=False, server_default=""),
    )

    op.create_table(
        "library_docs",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("space_id", sa.Text, nullable=False),
        sa.Column("parent_id", sa.Text, nullable=False, server_default=""),
        sa.Column("is_folder", sa.Integer, nullable=False, server_default="0"),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("ext", sa.Text, nullable=False, server_default=""),
        sa.Column("mime_type", sa.Text, nullable=False, server_default=""),
        sa.Column("size_bytes", sa.Integer, nullable=False, server_default="0"),
        sa.Column("source", sa.Text, nullable=False, server_default="online"),   # online | upload | chat_artifact | builtin
        sa.Column("artifact_path", sa.Text, nullable=False, server_default=""),
        sa.Column("artifact_session_id", sa.Text, nullable=False, server_default=""),
        sa.Column("content_text", sa.Text, nullable=False, server_default=""),
        sa.Column("blob_b64", sa.Text, nullable=False, server_default=""),
        sa.Column("version_no", sa.Integer, nullable=False, server_default="1"),
        sa.Column("created_by", sa.Text, nullable=False, server_default=""),
        sa.Column("updated_by", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", sa.Text, nullable=False, server_default=""),
        sa.Column("updated_at", sa.Text, nullable=False, server_default=""),
        sa.Column("is_deleted", sa.Integer, nullable=False, server_default="0"),
    )
    op.create_index("ix_library_docs_space", "library_docs", ["space_id", "is_deleted"])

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

    op.create_table(
        "library_user_stars",
        sa.Column("username", sa.Text, primary_key=True),
        sa.Column("doc_id", sa.Text, primary_key=True),
        sa.Column("created_at", sa.Text, nullable=False, server_default=""),
    )

    op.create_table(
        "library_user_views",
        sa.Column("username", sa.Text, primary_key=True),
        sa.Column("doc_id", sa.Text, primary_key=True),
        sa.Column("viewed_at", sa.Text, nullable=False, server_default=""),
    )

    op.create_table(
        "library_doc_chunks",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("doc_id", sa.Text, nullable=False),
        sa.Column("space_id", sa.Text, nullable=False),
        sa.Column("chunk_index", sa.Integer, nullable=False),
        sa.Column("heading", sa.Text, nullable=False, server_default=""),
        sa.Column("content", sa.Text, nullable=False),
    )
    op.create_index("ix_library_doc_chunks_doc", "library_doc_chunks", ["doc_id"])
    op.create_index("ix_library_doc_chunks_space", "library_doc_chunks", ["space_id"])
    if is_pg:
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_library_doc_chunks_fts"
            " ON library_doc_chunks USING GIN (to_tsvector('simple', coalesce(heading, '') || ' ' || coalesce(content, '')))"
        )

    # 4. 容器出站白名单、凭据保险箱与受控浏览器关键帧留痕
    op.create_table(
        "egress_whitelist",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("target", sa.Text, nullable=False, unique=True),
        sa.Column("port", sa.Integer, nullable=True),
        sa.Column("protocol", sa.Text, nullable=False, server_default="tcp"),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("enabled", sa.Integer, nullable=False, server_default="1"),
        sa.Column("created_by", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", sa.Text, nullable=False, server_default=""),
    )

    op.create_table(
        "user_vault_credentials",
        sa.Column("username", sa.Text, primary_key=True),
        sa.Column("isc_username", sa.Text, nullable=False, server_default=""),
        sa.Column("ciphertext_b64", sa.Text, nullable=False),
        sa.Column("updated_at", sa.Text, nullable=False, server_default=""),
    )

    op.create_table(
        "audit_browser_frames",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("actor", sa.Text, nullable=False),
        sa.Column("session_id", sa.Text, nullable=False, server_default=""),
        sa.Column("turn", sa.Integer, nullable=True),
        sa.Column("step", sa.Integer, nullable=True),
        sa.Column("call_id", sa.Text, nullable=False, server_default=""),
        sa.Column("action_type", sa.Text, nullable=False, server_default=""),
        sa.Column("target_url", sa.Text, nullable=False, server_default=""),
        sa.Column("target_selector", sa.Text, nullable=False, server_default=""),
        sa.Column("step_summary", sa.Text, nullable=False, server_default=""),
        sa.Column("bbox_json", sa.Text, nullable=False, server_default="{}"),
        sa.Column("image_b64", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", sa.Text, nullable=False, server_default=""),
    )
    op.create_index("ix_audit_browser_frames_session", "audit_browser_frames", ["session_id", "id"])
    op.create_index("ix_audit_browser_frames_actor", "audit_browser_frames", ["actor", "id"])


def downgrade() -> None:
    op.drop_table("audit_browser_frames")
    op.drop_table("user_vault_credentials")
    op.drop_table("egress_whitelist")
    op.drop_table("library_doc_chunks")
    op.drop_table("library_user_views")
    op.drop_table("library_user_stars")
    op.drop_table("library_doc_comments")
    op.drop_table("library_doc_versions")
    op.drop_table("library_docs")
    op.drop_table("library_space_members")
    op.drop_table("library_spaces")
    op.drop_table("publish_requests")
    op.drop_table("workshop_items")
    op.drop_table("user_enables")
    op.drop_table("catalog_items")
    op.drop_index("ix_action_log_preset", table_name="action_log")
    op.drop_index("ix_action_log_at", table_name="action_log")
    op.drop_column("action_log", "preset_id")
    op.create_table(
        "market_installs",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("username", sa.Text, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("item", sa.Text, nullable=False),
        sa.Column("spec", sa.Text, nullable=False, server_default=""),
        sa.Column("created_by", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", sa.Text, nullable=False, server_default=""),
        sa.UniqueConstraint("username", "kind", "item"),
    )
