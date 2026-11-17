"""supervision completion: 完成销项与评分、查阅步骤（S4）

sup_steps.kind：approve（卡流程）/ read（查阅——进对方待阅，
不阻塞流转，看过后消失）。sup_tasks.score 存评分结果。
种子类别 completion 补 read:["principal"]（主要负责人查阅）。
"""

import json

from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sup_steps",
        sa.Column(
            "kind",
            sa.Text(),
            nullable=False,
            server_default="approve",
        ),
    )
    op.add_column("sup_tasks", sa.Column("score", sa.Text()))
    op.execute(
        sa.text(
            "UPDATE sup_categories SET config = :cfg WHERE code = 'ZYH'"
        ).bindparams(
            cfg=json.dumps(
                {
                    "columns": [
                        "交办时间", "任务内容", "牵头领导", "责任部门",
                        "完成时限", "完成情况", "完成状态", "备注",
                    ],
                    "sources": ["upload", "manual"],
                    "classify": [],
                    "accept": {
                        "approvers": ["lead_leader", "issue_leader"],
                    },
                    "report": {
                        "gen_day": 1,
                        "due_day": 5,
                        "weekly": {
                            "approvers": ["dept_head", "lead_leader"],
                        },
                    },
                    "completion": {
                        "approver": "issue_leader",
                        "score": True,
                        "read": ["principal"],
                    },
                    "change": {
                        "approvers": [
                            "dept_head", "lead_leader", "issue_leader",
                        ],
                    },
                },
                ensure_ascii=False,
            )
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE sup_categories SET config = :cfg WHERE code = 'ZYH'"
        ).bindparams(
            cfg=json.dumps(
                {
                    "columns": [
                        "交办时间", "任务内容", "牵头领导", "责任部门",
                        "完成时限", "完成情况", "完成状态", "备注",
                    ],
                    "sources": ["upload", "manual"],
                    "classify": [],
                    "accept": {
                        "approvers": ["lead_leader", "issue_leader"],
                    },
                    "report": {
                        "gen_day": 1,
                        "due_day": 5,
                        "weekly": {
                            "approvers": ["dept_head", "lead_leader"],
                        },
                    },
                    "completion": {
                        "approver": "issue_leader",
                        "score": True,
                    },
                    "change": {
                        "approvers": [
                            "dept_head", "lead_leader", "issue_leader",
                        ],
                    },
                },
                ensure_ascii=False,
            )
        )
    )
    op.drop_column("sup_tasks", "score")
    op.drop_column("sup_steps", "kind")
