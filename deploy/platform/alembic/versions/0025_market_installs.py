"""统一市场安装记录：技能/MCP 的市场安装由平台记账，
实例启动时 dsh-web-market 插件按表履约（解包技能、注册 MCP）。
插件/套件走实例内 pluginManager 直装，不进这张表。
"""

import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_installs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("username", sa.Text, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("item", sa.Text, nullable=False),
        sa.Column("spec", sa.Text, nullable=False, server_default=""),
        sa.Column("created_by", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", sa.Text, nullable=False, server_default=""),
        sa.UniqueConstraint("username", "kind", "item"),
    )


def downgrade() -> None:
    op.drop_table("market_installs")
