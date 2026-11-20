"""org: 部门名单、用户部门、部门三类角色、公司级角色（P2）"""

from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "departments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False, unique=True),
        sa.Column(
            "enabled", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
    )
    # 每个用户属于一个部门；user 可换部门，username 是稳定标识
    op.create_table(
        "user_departments",
        sa.Column("username", sa.Text(), primary_key=True),
        sa.Column(
            "dept_id",
            sa.Integer(),
            sa.ForeignKey("departments.id"),
            nullable=False,
        ),
    )
    # 每部门三个角色各一人：admin 部门管理员 / head 部门负责人 / leader 分管领导
    op.create_table(
        "dept_roles",
        sa.Column("dept_id", sa.Integer(), sa.ForeignKey("departments.id"),
                  nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("username", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("dept_id", "role"),
    )
    # 公司级角色：principal 主要负责人（一人）/ inspector 督办专责（多人）
    op.create_table(
        "platform_roles",
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("username", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("role", "username"),
    )


def downgrade() -> None:
    op.drop_table("platform_roles")
    op.drop_table("dept_roles")
    op.drop_table("user_departments")
    op.drop_table("departments")
