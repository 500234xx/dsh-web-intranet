"""员工个人专属知识服务底座多令牌表（user_kb_tokens）。

支持每名员工自助绑定 1..N 个部门/项目专属知识服务底座（sgcc-bdc v1.7.3）Bearer Token，
采用 DSH_PLATFORM_SECRET 认证加密落库、按 username 严格隔离，与平台公共多 Token 池合并检索。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0037"
down_revision = "0036"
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

    if "user_kb_tokens" not in existing:
        op.create_table(
            "user_kb_tokens",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("username", sa.String(128), nullable=False),
            sa.Column("name", sa.String(128), nullable=False),
            sa.Column("token_cipher", sa.Text, nullable=False),
            sa.Column("enabled", sa.Integer, nullable=False, server_default="1"),
            sa.Column("created_at", sa.String(64), nullable=False, server_default=""),
            sa.Column("updated_at", sa.String(64), nullable=False, server_default=""),
        )
    if "ix_user_kb_tokens_username" not in _index_names(bind, "user_kb_tokens"):
        op.create_index("ix_user_kb_tokens_username", "user_kb_tokens", ["username"])


def downgrade() -> None:
    bind = op.get_bind()
    existing = _table_names(bind)
    if "user_kb_tokens" in existing:
        if "ix_user_kb_tokens_username" in _index_names(bind, "user_kb_tokens"):
            op.drop_index("ix_user_kb_tokens_username", table_name="user_kb_tokens")
        op.drop_table("user_kb_tokens")
