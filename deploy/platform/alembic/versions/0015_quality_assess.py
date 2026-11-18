"""supervision quality check + assessment（S17）

sup_report_checks：填报提交后的模型质检结果（有无问题/类别/
诊断），只对督办专责可见。
sup_assessments：督办专责对任务发起的考核（说明 + 佐证文件），
是否审批按类别 assess.steps 配置——空链录入即归档。
"""

import sqlalchemy as sa

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sup_report_checks",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("report_id", sa.Integer, nullable=False),
        sa.Column("task_id", sa.Integer, nullable=False),
        sa.Column("has_issue", sa.Boolean, nullable=False,
                  server_default="false"),
        sa.Column("category", sa.Text),
        sa.Column("opinion", sa.Text),
        sa.Column("created_at", sa.Text, nullable=False),
    )
    op.create_table(
        "sup_assessments",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("task_id", sa.Integer, nullable=False),
        sa.Column("note", sa.Text, nullable=False),
        sa.Column("file_name", sa.Text),
        sa.Column("file_data", sa.Text),  # base64 佐证文件
        sa.Column("status", sa.Text, nullable=False,
                  server_default="flow"),
        sa.Column("created_by", sa.Text, nullable=False),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.Column("decided_at", sa.Text),
    )


def downgrade() -> None:
    op.drop_table("sup_assessments")
    op.drop_table("sup_report_checks")
