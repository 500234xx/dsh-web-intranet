"""操作审计升级为轨迹粒度：action_log 补齐会话/轮次/步骤/工具/耗时/错误态结构化字段与索引。

严守不存对话原文原则，仅存轨迹骨架与脱敏摘要，支持按操作人 SQL 下推过滤与按会话下钻。
"""

import sqlalchemy as sa
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "action_log",
        sa.Column("session_id", sa.Text, nullable=False, server_default=""),
    )
    op.add_column(
        "action_log",
        sa.Column("turn", sa.Integer, nullable=True),
    )
    op.add_column(
        "action_log",
        sa.Column("step", sa.Integer, nullable=True),
    )
    op.add_column(
        "action_log",
        sa.Column("call_id", sa.Text, nullable=False, server_default=""),
    )
    op.add_column(
        "action_log",
        sa.Column("tool_name", sa.Text, nullable=False, server_default=""),
    )
    op.add_column(
        "action_log",
        sa.Column("duration_ms", sa.Integer, nullable=True),
    )
    op.add_column(
        "action_log",
        sa.Column("is_error", sa.Integer, nullable=False, server_default="0"),
    )
    op.create_index("idx_action_log_actor_id", "action_log", ["actor", "id"])
    op.create_index("idx_action_log_session", "action_log", ["session_id", "id"])


def downgrade() -> None:
    op.drop_index("idx_action_log_session", table_name="action_log")
    op.drop_index("idx_action_log_actor_id", table_name="action_log")
    for col in (
        "is_error", "duration_ms", "tool_name",
        "call_id", "step", "turn", "session_id",
    ):
        op.drop_column("action_log", col)
