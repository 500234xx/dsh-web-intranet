"""supervision report draft: 智能体起草进展（S16）

sup_reports.draft：填报草稿 JSON（report_status/progress_note/
progress_pct/delay_note）。执行人的智能体（实例身份=执行人
本人）可写；提交填报时清空。草稿不是提交——提交仍走 browser
的 submit 端点。
"""

import sqlalchemy as sa

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sup_reports",
        sa.Column("draft", sa.Text()),
    )


def downgrade() -> None:
    op.drop_column("sup_reports", "draft")
