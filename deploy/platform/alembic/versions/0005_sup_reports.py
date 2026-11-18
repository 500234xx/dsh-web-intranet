"""supervision reports: 周期填报（S3）

sup_reports：每条生效任务按类别配置的周期生成一条填报；
(task_id, period_start) 唯一——定时任务重复跑/重启不重复生成。
审批复用 sup_steps（stage='report'）。种子类别 config 补 report 段。
"""

import json

from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sup_reports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "task_id",
            sa.Integer(),
            sa.ForeignKey("sup_tasks.id"),
            nullable=False,
        ),
        sa.Column("period_start", sa.Text(), nullable=False),
        sa.Column("period_end", sa.Text(), nullable=False),
        # open（待填）/ flow（审批中）/ done（通过）
        sa.Column("status", sa.Text(), nullable=False),
        # 截止未提交由周期任务置 True（提交/审批中不算逾期）
        sa.Column(
            "late",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        # 填报内容：完成状态 / 完成情况 / 形象进度% / 延期情况
        sa.Column("report_status", sa.Text()),
        sa.Column("progress_note", sa.Text()),
        sa.Column("progress_pct", sa.Integer()),
        sa.Column("delay_note", sa.Text()),
        sa.Column("submitted_by", sa.Text()),
        sa.Column("submitted_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.UniqueConstraint("task_id", "period_start"),
    )
    # 步骤可归属到一条填报（落实环节步骤 report_id 为空）
    op.add_column(
        "sup_steps",
        sa.Column(
            "report_id",
            sa.Integer(),
            sa.ForeignKey("sup_reports.id"),
            nullable=True,
        ),
    )
    # 种子类别补填报周期：每周一生成、周五截止
    # （report.weekly.approvers 已在 0003 种子里：部门负责人→牵头领导）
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
    # 先去掉 sup_steps 指向 sup_reports 的列（含 FK），
    # 否则 Postgres 以外键依赖拒 drop_table
    op.drop_column("sup_steps", "report_id")
    op.drop_table("sup_reports")
