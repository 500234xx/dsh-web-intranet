"""「渝电小信」底座架构升级（ADR 0009）：
1. 以用户为中心的极简能力授权与平台准入表（user_capability_grants / platform_user_access），
   并将存量 catalog_items 中 orgs / users 可见性平滑收敛为 assigned 与人员赋权明细；
2. 开放服务中心有序分类表（open_service_categories）与自动化密钥人员范围列（automation_keys.subjects_json）；
3. 能力目录旁路展陈与治理字段（demo_video_url / manual_url / screenshots_json / owner_dept /
   owner_contact / featured / ptc_enabled）；
4. 日粒度能力调用统计（usage_daily）、用户问题反馈工单（feedback_tickets）、异步智能体任务（agent_async_jobs）
   及 action_log 高频查询联合索引。
"""

from __future__ import annotations

import json
import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"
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
    existing_tables = _table_names(bind)

    # 1. 六张核心新增表（幂等创建）
    if "user_capability_grants" not in existing_tables:
        op.create_table(
            "user_capability_grants",
            sa.Column("username", sa.String(128), primary_key=True),
            sa.Column("item_id", sa.String(190), primary_key=True),
            sa.Column("granted_at", sa.String(64), nullable=True, server_default=""),
            sa.Column("granted_by", sa.String(128), nullable=True, server_default=""),
        )

    if "platform_user_access" not in existing_tables:
        op.create_table(
            "platform_user_access",
            sa.Column("username", sa.String(128), primary_key=True),
            sa.Column("allowed", sa.Boolean, nullable=False, server_default=sa.true()),
            sa.Column("note", sa.Text, nullable=True, server_default=""),
            sa.Column("updated_by", sa.String(128), nullable=True, server_default=""),
            sa.Column("updated_at", sa.String(64), nullable=True, server_default=""),
        )

    if "open_service_categories" not in existing_tables:
        op.create_table(
            "open_service_categories",
            sa.Column("category_id", sa.String(64), primary_key=True),
            sa.Column("title", sa.String(128), nullable=False),
            sa.Column("sort_order", sa.Integer, nullable=False, server_default="100"),
            sa.Column("updated_at", sa.String(64), nullable=True, server_default=""),
        )

    if "usage_daily" not in existing_tables:
        op.create_table(
            "usage_daily",
            sa.Column("day", sa.String(16), primary_key=True),
            sa.Column("item_kind", sa.String(32), primary_key=True),
            sa.Column("item_id", sa.String(190), primary_key=True),
            sa.Column("username", sa.String(128), primary_key=True),
            sa.Column("unit_name", sa.String(190), nullable=True, server_default=""),
            sa.Column("dept_name", sa.String(190), nullable=True, server_default=""),
            sa.Column("call_count", sa.Integer, nullable=False, server_default="1"),
        )

    if "feedback_tickets" not in existing_tables:
        op.create_table(
            "feedback_tickets",
            sa.Column("ticket_id", sa.String(64), primary_key=True),
            sa.Column("username", sa.String(128), nullable=False),
            sa.Column("session_id", sa.String(128), nullable=True, server_default=""),
            sa.Column("preset_id", sa.String(128), nullable=True, server_default=""),
            sa.Column("category", sa.String(64), nullable=True, server_default="general"),
            sa.Column("content", sa.Text, nullable=False),
            sa.Column("error_summary", sa.Text, nullable=True, server_default=""),
            sa.Column("status", sa.String(32), nullable=False, server_default="open"),
            sa.Column("admin_reply", sa.Text, nullable=True, server_default=""),
            sa.Column("created_at", sa.String(64), nullable=False),
            sa.Column("updated_at", sa.String(64), nullable=False),
        )

    if "agent_async_jobs" not in existing_tables:
        op.create_table(
            "agent_async_jobs",
            sa.Column("job_id", sa.String(64), primary_key=True),
            sa.Column("username", sa.String(128), nullable=False),
            sa.Column("session_id", sa.String(128), nullable=True, server_default=""),
            sa.Column("preset_id", sa.String(128), nullable=True, server_default=""),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("reply", sa.Text, nullable=True, server_default=""),
            sa.Column("deliverables_json", sa.Text, nullable=True, server_default="[]"),
            sa.Column("error", sa.Text, nullable=True, server_default=""),
            sa.Column("created_at", sa.String(64), nullable=False),
            sa.Column("finished_at", sa.String(64), nullable=True, server_default=""),
        )

    # 2. catalog_items 幂等补列 + 存量可见性收敛为 public | assigned
    if "catalog_items" in _table_names(bind):
        cat_cols = _column_names(bind, "catalog_items")
        add_specs = [
            ("demo_video_url", sa.Column("demo_video_url", sa.Text, nullable=False, server_default="")),
            ("manual_url", sa.Column("manual_url", sa.Text, nullable=False, server_default="")),
            ("screenshots_json", sa.Column("screenshots_json", sa.Text, nullable=False, server_default="[]")),
            ("owner_dept", sa.Column("owner_dept", sa.String(190), nullable=False, server_default="")),
            ("owner_contact", sa.Column("owner_contact", sa.String(190), nullable=False, server_default="")),
            ("featured", sa.Column("featured", sa.Boolean, nullable=False, server_default=sa.false())),
            ("ptc_enabled", sa.Column("ptc_enabled", sa.Boolean, nullable=False, server_default=sa.false())),
        ]
        for col_name, col_def in add_specs:
            if col_name not in cat_cols:
                op.add_column("catalog_items", col_def)

        rows = bind.execute(
            sa.text("SELECT item, visibility_mode, usernames, updated_at, created_by FROM catalog_items")
        ).fetchall()
        for r in rows:
            vmode = str(r.visibility_mode or "public").strip()
            if vmode in ("orgs", "users", "assigned"):
                try:
                    ulist = json.loads(r.usernames or "[]")
                except Exception:
                    ulist = []
                if isinstance(ulist, list):
                    for u in ulist:
                        uname = str(u or "").strip()
                        if uname:
                            bind.execute(
                                sa.text(
                                    "INSERT INTO user_capability_grants (username, item_id, granted_at, granted_by)"
                                    " VALUES (:u, :i, :at, :by)"
                                    " ON CONFLICT (username, item_id) DO NOTHING"
                                ),
                                {
                                    "u": uname,
                                    "i": str(r.item),
                                    "at": str(r.updated_at or ""),
                                    "by": str(r.created_by or "migration"),
                                },
                            )
                if vmode != "assigned":
                    bind.execute(
                        sa.text("UPDATE catalog_items SET visibility_mode = 'assigned' WHERE item = :i"),
                        {"i": str(r.item)},
                    )

    # 3. automation_keys 表幂等创建与 subjects_json 补列（平滑迁移存量 platform_config 中的密钥）
    cur_tables = _table_names(bind)
    if "automation_keys" not in cur_tables:
        op.create_table(
            "automation_keys",
            sa.Column("key_id", sa.String(64), primary_key=True),
            sa.Column("name", sa.String(190), nullable=False, server_default=""),
            sa.Column("prefix", sa.String(64), nullable=False, server_default=""),
            sa.Column("token_sha256", sa.String(128), nullable=False, server_default=""),
            sa.Column("scopes_json", sa.Text, nullable=False, server_default="[]"),
            sa.Column("subjects_json", sa.Text, nullable=False, server_default='["*"]'),
            sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.true()),
            sa.Column("created_by", sa.String(128), nullable=False, server_default=""),
            sa.Column("created_at", sa.String(64), nullable=False, server_default=""),
            sa.Column("last_used_at", sa.String(64), nullable=False, server_default=""),
            sa.Column("revoked_at", sa.String(64), nullable=False, server_default=""),
        )
        if "platform_config" in cur_tables:
            cfg_row = bind.execute(
                sa.text("SELECT value FROM platform_config WHERE key = 'automation_api_keys'")
            ).fetchone()
            if cfg_row and cfg_row[0]:
                try:
                    legacy_keys = json.loads(cfg_row[0])
                except Exception:
                    legacy_keys = []
                if isinstance(legacy_keys, list):
                    for rec in legacy_keys:
                        if not isinstance(rec, dict) or not rec.get("id"):
                            continue
                        scopes = rec.get("scopes") if isinstance(rec.get("scopes"), list) else []
                        subjects = rec.get("subjects") if isinstance(rec.get("subjects"), list) else ["*"]
                        bind.execute(
                            sa.text(
                                "INSERT INTO automation_keys"
                                " (key_id, name, prefix, token_sha256, scopes_json, subjects_json,"
                                "  enabled, created_by, created_at, last_used_at, revoked_at)"
                                " VALUES (:id, :name, :pfx, :sha, :sc, :sub, :en, :by, :cat, :lu, :rv)"
                                " ON CONFLICT (key_id) DO NOTHING"
                            ),
                            {
                                "id": str(rec.get("id")),
                                "name": str(rec.get("name") or ""),
                                "pfx": str(rec.get("prefix") or ""),
                                "sha": str(rec.get("token_sha256") or ""),
                                "sc": json.dumps(scopes, ensure_ascii=False),
                                "sub": json.dumps(subjects or ["*"], ensure_ascii=False),
                                "en": bool(rec.get("enabled", True)),
                                "by": str(rec.get("created_by") or ""),
                                "cat": str(rec.get("created_at") or ""),
                                "lu": str(rec.get("last_used_at") or ""),
                                "rv": str(rec.get("revoked_at") or ""),
                            },
                        )
    else:
        ak_cols = _column_names(bind, "automation_keys")
        if "subjects_json" not in ak_cols:
            op.add_column(
                "automation_keys",
                sa.Column("subjects_json", sa.Text, nullable=False, server_default='["*"]'),
            )

    # 4. action_log 索引补齐
    if "action_log" in _table_names(bind):
        al_indexes = _index_names(bind, "action_log")
        if "ix_action_log_action_at" not in al_indexes:
            op.create_index("ix_action_log_action_at", "action_log", ["action", "at"])
        if "ix_action_log_actor_at" not in al_indexes:
            op.create_index("ix_action_log_actor_at", "action_log", ["actor", "at"])


def downgrade() -> None:
    bind = op.get_bind()
    existing_tables = _table_names(bind)

    if "action_log" in existing_tables:
        al_indexes = _index_names(bind, "action_log")
        if "ix_action_log_actor_at" in al_indexes:
            op.drop_index("ix_action_log_actor_at", table_name="action_log")
        if "ix_action_log_action_at" in al_indexes:
            op.drop_index("ix_action_log_action_at", table_name="action_log")

    # 回写 automation_keys 至 platform_config 后删除表，恢复 0032 表集合
    if "automation_keys" in existing_tables:
        if "platform_config" in existing_tables:
            rows = bind.execute(
                sa.text(
                    "SELECT key_id, name, prefix, token_sha256, scopes_json,"
                    " enabled, created_by, created_at, last_used_at, revoked_at"
                    " FROM automation_keys ORDER BY created_at"
                )
            ).fetchall()
            if rows:
                legacy_list = []
                for r in rows:
                    try:
                        sc = json.loads(r.scopes_json or "[]")
                    except Exception:
                        sc = []
                    legacy_list.append(
                        {
                            "id": r.key_id,
                            "name": r.name,
                            "prefix": r.prefix,
                            "token_sha256": r.token_sha256,
                            "scopes": sc,
                            "enabled": bool(r.enabled),
                            "created_by": r.created_by,
                            "created_at": r.created_at,
                            "last_used_at": r.last_used_at,
                            "revoked_at": r.revoked_at,
                        }
                    )
                bind.execute(
                    sa.text(
                        "INSERT INTO platform_config (key, value, updated_by, updated_at)"
                        " VALUES ('automation_api_keys', :v, 'downgrade', '')"
                        " ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
                    ),
                    {"v": json.dumps(legacy_list, ensure_ascii=False)},
                )
        op.drop_table("automation_keys")

    if "catalog_items" in _table_names(bind):
        cat_cols = _column_names(bind, "catalog_items")
        drop_cols = [
            c
            for c in (
                "demo_video_url",
                "manual_url",
                "screenshots_json",
                "owner_dept",
                "owner_contact",
                "featured",
                "ptc_enabled",
            )
            if c in cat_cols
        ]
        if drop_cols:
            with op.batch_alter_table("catalog_items") as batch_op:
                for col in drop_cols:
                    batch_op.drop_column(col)

    for tbl in (
        "agent_async_jobs",
        "feedback_tickets",
        "usage_daily",
        "open_service_categories",
        "platform_user_access",
        "user_capability_grants",
    ):
        if tbl in _table_names(bind):
            op.drop_table(tbl)
