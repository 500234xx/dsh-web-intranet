"""服务接入注册表补中文显示名：场景经 DSH_SEED_SERVICES 自报 title
（ADR 0002），运营台健康墙与侧栏直达显示「督办 · 组织管理」而不是
裸英文服务名。缺省空串 = 无 title 的服务照旧显示 name。"""

import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "platform_services",
        sa.Column("title", sa.Text, nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("platform_services", "title")
