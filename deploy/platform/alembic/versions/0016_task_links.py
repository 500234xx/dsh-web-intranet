"""supervision similar-task linking（S18）

sup_similar：模型比对出的相似候选（pending→confirmed/dismissed）
+ 手工绑定（origin=manual 即确认态）。绑定不自动同步。
"""

import sqlalchemy as sa

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sup_similar",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("task_id", sa.Integer, nullable=False),
        sa.Column("other_id", sa.Integer, nullable=False),
        sa.Column("reason", sa.Text),
        # pending / confirmed / dismissed
        sa.Column("status", sa.Text, nullable=False,
                  server_default="pending"),
        sa.Column("origin", sa.Text, nullable=False,
                  server_default="model"),  # model / manual
        sa.Column("created_by", sa.Text),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.UniqueConstraint("task_id", "other_id",
                            name="uq_sup_similar_pair"),
    )


def downgrade() -> None:
    op.drop_table("sup_similar")
