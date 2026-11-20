"""平台自有内部角色分配：身份归 IdP，授权归我们。

ISC 不替 DSH 建角色——谁在 DSH 里是什么角色是平台自己的数据。
"""

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "platform_user_roles",
        sa.Column("username", sa.Text, primary_key=True),
        sa.Column("role", sa.Text, primary_key=True),
    )


def downgrade() -> None:
    op.drop_table("platform_user_roles")
