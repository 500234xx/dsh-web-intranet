"""supervision directives: 领导追加最新要求（S15）

sup_directives：牵头领导/下达领导/主要负责人在可见任务上追加
的最新要求。督办专责"知晓"（acked_at）前一直挂在他的待办；
详情保留历次记录，执行人填报时看到最新一条及提出人/时间。
"""

import sqlalchemy as sa

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sup_directives",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "task_id",
            sa.Integer(),
            sa.ForeignKey("sup_tasks.id"),
            nullable=False,
        ),
        sa.Column("author", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        # 专责知晓后从待办消失；记录仍留详情
        sa.Column("acked_by", sa.Text()),
        sa.Column("acked_at", sa.Text()),
        sa.Column("created_at", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("sup_directives")
