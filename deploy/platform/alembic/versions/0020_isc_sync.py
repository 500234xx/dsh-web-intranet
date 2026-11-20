"""ISC 同步落地表：实体和字段照搬手册 WSDL（字段名小写化 + raw 原文）。

替换掉 0019 的自造格式——ISC 推什么就落什么。
"""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def _isc_table(name, *cols):
    return op.create_table(
        name,
        *cols,
        sa.Column(
            "is_deleted", sa.Integer, nullable=False, server_default="0"
        ),
        sa.Column("update_date", sa.Text, nullable=False, server_default=""),
        sa.Column("raw", sa.JSON, nullable=True),
    )


def upgrade() -> None:
    for t in (
        "idp_user_roles",
        "idp_user_plugins",
        "idp_users",
        "idp_orgs",
    ):
        op.drop_table(t)
    _isc_table(
        "isc_users",  # syncUser → UserType
        sa.Column("user_id", sa.Text, primary_key=True),
        sa.Column("login_name", sa.Text, nullable=False, server_default=""),
        sa.Column("real_name", sa.Text, nullable=False, server_default=""),
        sa.Column("user_status", sa.Text, nullable=False, server_default=""),
        sa.Column("bizorg_id", sa.Text, nullable=False, server_default=""),
        sa.Column("position_name", sa.Text, nullable=False, server_default=""),
    )
    _isc_table(
        "isc_bizorgs",  # syncBizOrganization → BizOrgType
        sa.Column("bizorg_id", sa.Text, primary_key=True),
        sa.Column("bizorg_name", sa.Text, nullable=False, server_default=""),
        sa.Column(
            "parent_bizorg_id", sa.Text, nullable=False, server_default=""
        ),
        sa.Column("bizorg_type", sa.Text, nullable=False, server_default=""),
    )
    _isc_table(
        "isc_bizroles",  # syncBizRole
        sa.Column("bizrole_id", sa.Text, primary_key=True),
        sa.Column("bizrole_name", sa.Text, nullable=False, server_default=""),
        sa.Column(
            "bizrolegroup_id", sa.Text, nullable=False, server_default=""
        ),
    )
    _isc_table(
        "isc_bizrolegroups",  # syncBizRoleGroup
        sa.Column("bizrolegroup_id", sa.Text, primary_key=True),
        sa.Column(
            "bizrolegroup_name", sa.Text, nullable=False, server_default=""
        ),
    )
    _isc_table(
        "isc_bizorgroles",  # syncBizOrgRole
        sa.Column("bizorgrole_id", sa.Text, primary_key=True),
        sa.Column(
            "bizorgrole_name", sa.Text, nullable=False, server_default=""
        ),
        sa.Column("bizrole_id", sa.Text, nullable=False, server_default=""),
        sa.Column("bizorg_id", sa.Text, nullable=False, server_default=""),
    )
    op.create_table(  # syncBizRoleOfUser：按用户全量
        "isc_user_bizroles",
        sa.Column("user_id", sa.Text, primary_key=True),
        sa.Column("bizrole_id", sa.Text, primary_key=True),
        sa.Column("update_date", sa.Text, nullable=False, server_default=""),
    )
    op.create_table(  # syncBizOrgRoleOfUser：按用户全量
        "isc_user_bizorgroles",
        sa.Column("user_id", sa.Text, primary_key=True),
        sa.Column("bizorgrole_id", sa.Text, primary_key=True),
        sa.Column("bizorg_id", sa.Text, nullable=False, server_default=""),
        sa.Column("update_date", sa.Text, nullable=False, server_default=""),
    )


def downgrade() -> None:
    for t in (
        "isc_user_bizorgroles",
        "isc_user_bizroles",
        "isc_bizorgroles",
        "isc_bizrolegroups",
        "isc_bizroles",
        "isc_bizorgs",
        "isc_users",
    ):
        op.drop_table(t)
