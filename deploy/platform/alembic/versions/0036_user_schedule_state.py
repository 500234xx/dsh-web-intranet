"""用户定时任务休眠唤醒状态表（user_schedule_states）。

记录每位用户的下次定时任务触发时间、待执行任务数、正在执行数、最近人工访问时间、
最近任务完成时间及守护进程按时唤醒时间戳，支撑实例休眠期自动唤醒、执行完成自动关闭闭环。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0036"
down_revision = "0035"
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

    if "user_schedule_states" not in existing:
        op.create_table(
            "user_schedule_states",
            sa.Column("username", sa.String(128), primary_key=True),
            sa.Column("next_run_at", sa.String(64), nullable=True),
            sa.Column("pending_count", sa.Integer, nullable=False, server_default="0"),
            sa.Column("active_run_count", sa.Integer, nullable=False, server_default="0"),
            sa.Column("running_agents_count", sa.Integer, nullable=False, server_default="0"),
            sa.Column("last_human_activity_at", sa.String(64), nullable=True),
            sa.Column("last_run_completed_at", sa.String(64), nullable=True),
            sa.Column("woken_for_schedule_at", sa.String(64), nullable=True),
            sa.Column("wake_reason", sa.String(64), nullable=False, server_default=""),
            sa.Column("updated_at", sa.String(64), nullable=False, server_default=""),
        )
    if "ix_user_schedule_states_next_run" not in _index_names(bind, "user_schedule_states"):
        op.create_index("ix_user_schedule_states_next_run", "user_schedule_states", ["next_run_at"])


def downgrade() -> None:
    bind = op.get_bind()
    existing = _table_names(bind)
    if "user_schedule_states" in existing:
        if "ix_user_schedule_states_next_run" in _index_names(bind, "user_schedule_states"):
            op.drop_index("ix_user_schedule_states_next_run", table_name="user_schedule_states")
        op.drop_table("user_schedule_states")
