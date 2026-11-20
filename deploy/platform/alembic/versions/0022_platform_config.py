"""配置中心：实例启动时拉取的运行配置（产品名、欢迎抑制、默认模型等）。

原来写死在实例构建期补丁里的值改成库表 + /ops 可改。
"""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "platform_config",
        sa.Column("key", sa.Text, primary_key=True),
        sa.Column("value", sa.Text, nullable=False),
        sa.Column("updated_by", sa.Text, nullable=False, server_default=""),
        sa.Column("updated_at", sa.Text, nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_table("platform_config")
