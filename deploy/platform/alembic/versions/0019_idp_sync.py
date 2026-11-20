"""IdP 同步落地表：组织树、用户归属、用户插件组、用户角色。

外部 IdP（ISC 统一权限等）把组织/授权同步进来，平台以组名契约
吐回给预装和 profile 解析。Casdoor 时代这些表是空的。
"""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "idp_orgs",
        sa.Column("org_id", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("parent_id", sa.Text, nullable=False, server_default=""),
        sa.Column("nature", sa.Text, nullable=False, server_default=""),
    )
    op.create_table(
        "idp_users",
        sa.Column("username", sa.Text, primary_key=True),
        sa.Column("display", sa.Text, nullable=False, server_default=""),
        sa.Column("org_id", sa.Text, nullable=False, server_default=""),
        sa.Column("enabled", sa.Integer, nullable=False, server_default="1"),
    )
    op.create_table(
        "idp_user_plugins",
        sa.Column("username", sa.Text, nullable=False),
        sa.Column("plugin", sa.Text, nullable=False),
    )
    op.create_table(
        "idp_user_roles",
        sa.Column("username", sa.Text, nullable=False),
        sa.Column("role", sa.Text, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("idp_user_roles")
    op.drop_table("idp_user_plugins")
    op.drop_table("idp_users")
    op.drop_table("idp_orgs")
