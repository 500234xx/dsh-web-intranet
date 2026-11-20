"""supervision flow: 任务环节/落实字段/审批步骤（S2）

通用审批机制：每个环节（accept/report/completion/change/evaluation）
按类别配置解析出步骤列表存进 sup_steps；退回重提开新一轮（round）。
"""

from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 任务所处环节：accept_fill（待部门管理员落实）→ accept_flow（逐级
    # 审批）→ active（生效）；变更/完成等后续环节沿同一列推进
    op.add_column(
        "sup_tasks",
        sa.Column(
            "stage", sa.Text(), nullable=False, server_default="accept_fill"
        ),
    )
    op.add_column("sup_tasks", sa.Column("accept_criteria", sa.Text()))
    op.add_column("sup_tasks", sa.Column("feedback_freq", sa.Text()))
    op.create_table(
        "sup_steps",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "task_id",
            sa.Integer(),
            sa.ForeignKey("sup_tasks.id"),
            nullable=False,
        ),
        sa.Column("stage", sa.Text(), nullable=False),
        sa.Column("round", sa.Integer(), nullable=False),
        sa.Column("step_no", sa.Integer(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("approver", sa.Text(), nullable=False),
        # pending（未到步）/ active（轮到）/ approved / rejected / read
        # （查阅步骤用 read 记录已阅）
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("acted_at", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("sup_steps")
    op.drop_column("sup_tasks", "feedback_freq")
    op.drop_column("sup_tasks", "accept_criteria")
    op.drop_column("sup_tasks", "stage")
