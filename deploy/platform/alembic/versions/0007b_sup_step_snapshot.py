"""supervision step snapshot: 在途环节按开始时配置走（S5 审查）

sup_tasks.accept_steps：建单时快照类别 accept.steps，落实提交
按快照解析审批链——配置改动不影响在途任务。
sup_reports.step_cfgs：周期生成时快照该期 steps，填报提交按
快照审批——配置改动不影响已开填报。旧行 NULL 回退读当前配置。
"""

import sqlalchemy as sa

from alembic import op

revision = "0007b"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sup_tasks", sa.Column("accept_steps", sa.Text()))
    op.add_column("sup_reports", sa.Column("step_cfgs", sa.Text()))


def downgrade() -> None:
    op.drop_column("sup_reports", "step_cfgs")
    op.drop_column("sup_tasks", "accept_steps")
