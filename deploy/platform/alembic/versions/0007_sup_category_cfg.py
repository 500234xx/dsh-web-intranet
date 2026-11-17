"""supervision category config: 规范化配置结构与多周期（S5）

环节步骤统一为 steps: [{role, kind}]（kind=approve/read），填报
环节支持多个周期（periods 列表）。sup_reports 加 period_kind
区分是哪个周期生成的；唯一键扩为 (task_id, period_kind,
period_start)。种子类别整体转为新结构——在途环节不受影响
（步骤在环节开始时已物化到 sup_steps）。
"""

import json

from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

_OLD_CFG = {
    "columns": [
        "交办时间", "任务内容", "牵头领导", "责任部门",
        "完成时限", "完成情况", "完成状态", "备注",
    ],
    "sources": ["upload", "manual"],
    "classify": [],
    "accept": {"approvers": ["lead_leader", "issue_leader"]},
    "report": {
        "gen_day": 1,
        "due_day": 5,
        "weekly": {"approvers": ["dept_head", "lead_leader"]},
    },
    "completion": {
        "approver": "issue_leader",
        "score": True,
        "read": ["principal"],
    },
    "change": {
        "approvers": ["dept_head", "lead_leader", "issue_leader"],
    },
}

_NEW_CFG = {
    "columns": [
        "交办时间", "任务内容", "牵头领导", "责任部门",
        "完成时限", "完成情况", "完成状态", "备注",
    ],
    # 流程必需字段（不能从显示里关掉）
    "required": ["任务内容", "责任部门", "完成时限", "完成状态"],
    "sources": ["upload", "manual"],
    "classify": [],
    "accept": {
        "steps": [
            {"role": "lead_leader", "kind": "approve"},
            {"role": "issue_leader", "kind": "approve"},
        ],
    },
    "report": {
        "periods": [
            {
                "period": "weekly",
                "gen_day": 1,
                "due_day": 5,
                "steps": [
                    {"role": "dept_head", "kind": "approve"},
                    {"role": "lead_leader", "kind": "approve"},
                ],
            },
        ],
    },
    "completion": {
        "steps": [
            {"role": "issue_leader", "kind": "approve"},
            {"role": "principal", "kind": "read"},
        ],
        "score": True,
    },
    "change": {
        "steps": [
            {"role": "dept_head", "kind": "approve"},
            {"role": "lead_leader", "kind": "approve"},
            {"role": "issue_leader", "kind": "approve"},
        ],
    },
}


def upgrade() -> None:
    op.add_column(
        "sup_reports",
        sa.Column(
            "period_kind",
            sa.Text(),
            nullable=False,
            server_default="weekly",
        ),
    )
    op.drop_constraint(
        "sup_reports_task_id_period_start_key", "sup_reports"
    )
    op.create_unique_constraint(
        "sup_reports_task_period_key",
        "sup_reports",
        ["task_id", "period_kind", "period_start"],
    )
    op.execute(
        sa.text(
            "UPDATE sup_categories SET config = :cfg WHERE code = 'ZYH'"
        ).bindparams(cfg=json.dumps(_NEW_CFG, ensure_ascii=False))
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE sup_categories SET config = :cfg WHERE code = 'ZYH'"
        ).bindparams(cfg=json.dumps(_OLD_CFG, ensure_ascii=False))
    )
    op.drop_constraint("sup_reports_task_period_key", "sup_reports")
    op.create_unique_constraint(
        "sup_reports_task_id_period_start_key",
        "sup_reports",
        ["task_id", "period_start"],
    )
    op.drop_column("sup_reports", "period_kind")
