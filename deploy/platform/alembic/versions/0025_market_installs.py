"""工具箱声明与目录记录（ADR 0001）：技能/MCP 的用户安装声明由平台记账，
实例启动时 dsh-web-market 插件按表履约（解包技能、注册 MCP）；
插件类声明同样落此表，由启动前 fulfill-plugins.sh 用 dsh plugin add/remove 履约。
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
