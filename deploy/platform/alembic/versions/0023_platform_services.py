"""服务接入注册表：场景服务的接入登记处（名字/URL/令牌/健康路径）。

hub 启动时拉这张表构建 services 和访问 scope；实例启动时拉名单
放行 internal 网。令牌明文存库：hub 需要它配置 api_token。
"""

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "platform_services",
        sa.Column("name", sa.Text, primary_key=True),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column(
            "healthz", sa.Text, nullable=False, server_default="/healthz"
        ),
        sa.Column("token", sa.Text, nullable=False),
        sa.Column(
            "enabled", sa.Integer, nullable=False, server_default="1"
        ),
        sa.Column("created_by", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", sa.Text, nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_table("platform_services")
