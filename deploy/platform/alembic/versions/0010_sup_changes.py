"""supervision change requests: 变更和延期申请（S9）

sup_changes：执行人对本部门线提出的完成标准/完成时限变更。
审批走 sup_steps（stage='change'，report_id 存 change_id）。
批过即生效，退回终止本次申请（可另起新申请）。
"""

import sqlalchemy as sa

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sup_changes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "task_id",
            sa.Integer(),
            sa.ForeignKey("sup_tasks.id"),
            nullable=False,
        ),
        sa.Column("dept_id", sa.Integer(), nullable=False),
        sa.Column("new_criteria", sa.Text()),
        sa.Column("new_deadline", sa.Text()),
        sa.Column("reason", sa.Text(), nullable=False),
        # flow 审批中 / approved 已生效 / rejected 已退回
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("submitted_by", sa.Text(), nullable=False),
        sa.Column("submitted_at", sa.Text(), nullable=False),
        sa.Column("decided_at", sa.Text()),
    )
    op.create_index(
        "sup_changes_task_dept_key",
        "sup_changes",
        ["task_id", "dept_id"],
    )


    # sup_steps.report_id 复用存 sup_changes.id——去掉
    # 0005 建的指向 sup_reports 的外键（行内数据由 stage 区分）
    op.drop_constraint(
        "sup_steps_report_id_fkey", "sup_steps",
        type_="foreignkey")

    # 同线同时只准一个在途申请（代码先查后插的并发兜底）
    op.execute(
        "CREATE UNIQUE INDEX sup_changes_one_flow"
        " ON sup_changes (task_id, dept_id) WHERE status = 'flow'")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS sup_changes_one_flow")
    op.create_foreign_key(
        "sup_steps_report_id_fkey", "sup_steps", "sup_reports",
        ["report_id"], ["id"])
    op.drop_table("sup_changes")
