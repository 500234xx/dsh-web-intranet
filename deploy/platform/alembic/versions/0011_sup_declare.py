"""supervision self-declare: 部门自行申报与纳入督办（S10）

sup_tasks.self_declared：经"dept"来源由部门管理员申报的任务。
sup_tasks.included：是否纳入督办统计；主要负责人在落实审批时
可指定不纳入（默认纳入）。未纳入任务仍可填报/审批，列表可
按 included=0 过滤。
"""

import sqlalchemy as sa

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sup_tasks",
        sa.Column(
            "self_declared",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "sup_tasks",
        sa.Column(
            "included",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )


def downgrade() -> None:
    op.drop_column("sup_tasks", "included")
    op.drop_column("sup_tasks", "self_declared")
