"""supervision monthly reports（S19）

sup_mreport_templates：模板（正文章节 + 附表定义）。
sup_mreport_issues：一期月报（某月）。
sup_mreports：每部门一份：sections 正文 json、tables 附表 json、
status（draft/submitted/rejected→editing 复用 draft）、
editor 编辑锁（同一时间只一人编辑）。
"""

import sqlalchemy as sa

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sup_mreport_templates",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("config", sa.Text, nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False,
                  server_default="true"),
        sa.Column("created_by", sa.Text),
        sa.Column("created_at", sa.Text, nullable=False),
    )
    op.create_table(
        "sup_mreport_issues",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("month", sa.Text, nullable=False),  # YYYY-MM
        sa.Column("template_id", sa.Integer, nullable=False),
        sa.Column("created_by", sa.Text, nullable=False),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.UniqueConstraint("month", name="uq_mreport_issue_month"),
    )
    op.create_table(
        "sup_mreports",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("issue_id", sa.Integer, nullable=False),
        sa.Column("dept_id", sa.Integer, nullable=False),
        sa.Column("sections", sa.Text, nullable=False,
                  server_default="'{}'"),
        sa.Column("tables", sa.Text, nullable=False,
                  server_default="'[]'"),
        sa.Column("status", sa.Text, nullable=False,
                  server_default="draft"),
        sa.Column("editor", sa.Text),
        sa.Column("editor_at", sa.Text),
        sa.Column("submitted_by", sa.Text),
        sa.Column("submitted_at", sa.Text),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.UniqueConstraint("issue_id", "dept_id",
                            name="uq_mreport_dept"),
    )


def downgrade() -> None:
    op.drop_table("sup_mreports")
    op.drop_table("sup_mreport_issues")
    op.drop_table("sup_mreport_templates")
