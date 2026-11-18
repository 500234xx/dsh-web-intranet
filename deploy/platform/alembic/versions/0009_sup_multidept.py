"""S7：一条任务多个责任部门。

sup_task_depts：每个责任/配合部门一条进展线（各自执行人、各自
落实/填报/审批、各自状态）。sup_tasks 上的 dept_* 列保留作
"主责任部门"冗余（列表展示和旧逻辑兼容）。

sup_steps/sup_reports 加 dept_id 标识属于哪条部门线；
销项等任务级步骤 dept_id 为空。

回填：既有任务每个生成一条 resp 线（取任务上的部门字段），
reports.dept_id 回填任务主部门；唯一键换成
(task_id, dept_id, period_kind, period_start)。
"""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "sup_task_depts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("task_id", sa.Integer,
                  sa.ForeignKey("sup_tasks.id"), nullable=False),
        sa.Column("dept_id", sa.Integer,
                  sa.ForeignKey("departments.id"), nullable=False),
        sa.Column("kind", sa.Text, nullable=False,
                  server_default="resp"),
        sa.Column("dept_admin", sa.Text),
        sa.Column("dept_head", sa.Text),
        sa.Column("lead_leader", sa.Text),
        sa.Column("executor", sa.Text),
        # fill=待落实 flow=落实审批 active=填报中 done=已完成
        sa.Column("status", sa.Text, nullable=False,
                  server_default="fill"),
        sa.Column("accept_criteria", sa.Text),
        sa.Column("deadline", sa.Text),
        sa.Column("feedback_freq", sa.Text),
        sa.Column("notes", sa.JSON, nullable=False,
                  server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now()),
        sa.UniqueConstraint("task_id", "dept_id",
                            name="uq_task_dept"),
    )
    op.add_column("sup_steps", sa.Column("dept_id", sa.Integer))
    op.add_column("sup_reports", sa.Column("dept_id", sa.Integer))
    # 回填部门线：单部门任务一条 resp 线，状态映射任务当前环节
    op.execute(
        "INSERT INTO sup_task_depts (task_id, dept_id, kind,"
        " dept_admin, dept_head, lead_leader, executor, status,"
        " accept_criteria, deadline, feedback_freq)"
        " SELECT id, dept_id, 'resp', dept_admin, dept_head,"
        " lead_leader, executor,"
        " CASE stage WHEN 'accept_fill' THEN 'fill'"
        " WHEN 'accept_flow' THEN 'flow'"
        " WHEN 'archived' THEN 'done' ELSE 'active' END,"
        " accept_criteria, deadline, feedback_freq"
        " FROM sup_tasks WHERE dept_id IS NOT NULL"
    )
    op.execute(
        "UPDATE sup_reports r SET dept_id = t.dept_id"
        " FROM sup_tasks t WHERE r.task_id = t.id"
        " AND r.dept_id IS NULL"
    )
    op.execute(
        "UPDATE sup_steps s SET dept_id = t.dept_id"
        " FROM sup_tasks t WHERE s.task_id = t.id"
        " AND s.stage IN ('accept','report')"
        " AND s.dept_id IS NULL"
    )
    op.execute(
        "UPDATE sup_steps s SET dept_id = r.dept_id"
        " FROM sup_reports r WHERE s.report_id = r.id"
        " AND s.stage = 'report' AND s.dept_id IS NULL"
    )
    op.alter_column("sup_reports", "dept_id", nullable=False)
    op.drop_constraint("sup_reports_task_period_key",
                       "sup_reports")
    op.create_unique_constraint(
        "sup_reports_task_dept_period_key",
        "sup_reports",
        ["task_id", "dept_id", "period_kind", "period_start"])


def downgrade():
    op.drop_constraint("sup_reports_task_dept_period_key",
                       "sup_reports")
    op.create_unique_constraint(
        "sup_reports_task_period_key",
        "sup_reports", ["task_id", "period_kind", "period_start"])
    op.drop_column("sup_reports", "dept_id")
    op.drop_column("sup_steps", "dept_id")
    op.drop_table("sup_task_depts")
