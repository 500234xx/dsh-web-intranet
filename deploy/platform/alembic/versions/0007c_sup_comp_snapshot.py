"""supervision completion snapshot: 销项环节按开始时配置走（S5 复审）

sup_reports.comp_cfgs：开销项步骤时快照该期 completion 配置
（steps+score）——审批中改配置（如关掉 score）不影响在途销项。
旧行 NULL 回退读当前类别配置。
"""

import sqlalchemy as sa

from alembic import op

revision = "0007c"
down_revision = "0007b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sup_reports", sa.Column("comp_cfgs", sa.Text()))


def downgrade() -> None:
    op.drop_column("sup_reports", "comp_cfgs")
