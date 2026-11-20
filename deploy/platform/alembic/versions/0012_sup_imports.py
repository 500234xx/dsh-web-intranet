"""supervision excel import: 台账导入暂存（S11）

sup_imports：一次"表格导入"会话——专责上传 Excel，平台规整后
存 normalized；智能体（实例身份）读规整结果、提交候选任务表
存 candidates；专责页面增删改后 confirm 才真正建任务。
"""

import sqlalchemy as sa

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sup_imports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "category_id",
            sa.Integer(),
            sa.ForeignKey("sup_categories.id"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        # normalized：规整后的表格 [{sheet, headers, rows}]
        sa.Column("normalized", sa.Text(), nullable=False),
        # candidates：智能体/专责提交的候选任务表（可编辑替换）
        sa.Column("candidates", sa.Text()),
        # pending → candidates → confirmed / discarded
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("sup_imports")
