"""F7 按组织预装下线：圈选式预装规则表退役。

预装只剩 DSH_PLUGINS 全员通道（镜像层，docs/plugins.md）；
按公司/部门路径/层级/名单圈选的规则引擎连同这张表一并移除。
"""

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_table("plugin_presets")


def downgrade() -> None:
    # 建回 0018 的原表结构
    op.create_table(
        "plugin_presets",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("plugin", sa.Text, nullable=False),
        sa.Column("company", sa.Text, nullable=False, server_default=""),
        sa.Column("dept_path", sa.Text, nullable=False, server_default=""),
        sa.Column("level", sa.Text, nullable=False, server_default=""),
        sa.Column("usernames", sa.Text, nullable=False, server_default="[]"),
        sa.Column("created_by", sa.Text, nullable=False),
        sa.Column("created_at", sa.Text, nullable=False),
    )
