"""补齐 ISC 手册组织/人员核心字段 + 多组织关系表 + 清理无消费方角色死表。

- isc_bizorgs 补齐: bizorg_code, short_name, bizorg_catlog (1=单位, 2=部门),
  sort_no, base_org_code, bizorg_desc
- isc_users 补齐: position_code, duty, employ_no, base_org_id, email, mobile, job
- 新增 isc_user_orgs: 支持手册 BIZORG_ID (0..n) 多组织/兼职关系
- 删除 5 张无任何消费方的 isc_*role* 死表
"""

import sqlalchemy as sa
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. isc_bizorgs 补齐手册字段
    for col_name, col_type in (
        ("bizorg_code", sa.Text),
        ("short_name", sa.Text),
        ("bizorg_catlog", sa.Text),
        ("sort_no", sa.Text),
        ("base_org_code", sa.Text),
        ("bizorg_desc", sa.Text),
    ):
        op.add_column(
            "isc_bizorgs",
            sa.Column(col_name, col_type, nullable=False, server_default=""),
        )

    # 2. isc_users 补齐手册字段
    for col_name, col_type in (
        ("position_code", sa.Text),
        ("duty", sa.Text),
        ("employ_no", sa.Text),
        ("base_org_id", sa.Text),
        ("email", sa.Text),
        ("mobile", sa.Text),
        ("job", sa.Text),
    ):
        op.add_column(
            "isc_users",
            sa.Column(col_name, col_type, nullable=False, server_default=""),
        )

    # 3. 多组织关系表（支持手册 BIZORG_ID 0..n）
    op.create_table(
        "isc_user_orgs",
        sa.Column("user_id", sa.Text, primary_key=True),
        sa.Column("bizorg_id", sa.Text, primary_key=True),
        sa.Column("is_primary", sa.Integer, nullable=False, server_default="0"),
        sa.Column("update_date", sa.Text, nullable=False, server_default=""),
    )

    # 4. 清理无任何读取方的 5 张 ISC 角色死表
    for dead_table in (
        "isc_user_bizorgroles",
        "isc_user_bizroles",
        "isc_bizorgroles",
        "isc_bizrolegroups",
        "isc_bizroles",
    ):
        op.execute(f"DROP TABLE IF EXISTS {dead_table}")


def downgrade() -> None:
    op.drop_table("isc_user_orgs")
    for col_name in (
        "job", "mobile", "email", "base_org_id",
        "employ_no", "duty", "position_code",
    ):
        op.drop_column("isc_users", col_name)
    for col_name in (
        "bizorg_desc", "base_org_code", "sort_no",
        "bizorg_catlog", "short_name", "bizorg_code",
    ):
        op.drop_column("isc_bizorgs", col_name)
