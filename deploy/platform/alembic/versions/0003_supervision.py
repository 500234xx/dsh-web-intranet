"""supervision: 督办类别配置与任务（S1）

类别是一份数据库配置（为 S5 配置面板做准备），不写死在代码分支里。
任务行按周月会台账的列展开；编号/流水号由平台生成。
"""

from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sup_categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False, unique=True),
        # 编号前缀（编号 = <code>-<年>-<流水号4位>）
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column(
            "enabled", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        # 类别配置 JSON：字段显隐/必填、任务来源、填报周期、各环节审批
        # 步骤、是否评分、分类层级——S5 起由配置面板维护
        sa.Column("config", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
    )
    op.create_table(
        "sup_tasks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "category_id",
            sa.Integer(),
            sa.ForeignKey("sup_categories.id"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False, unique=True),
        sa.Column("assign_date", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("lead_leader", sa.Text(), nullable=True),
        sa.Column(
            "dept_id",
            sa.Integer(),
            sa.ForeignKey("departments.id"),
            nullable=False,
        ),
        sa.Column("dept_admin", sa.Text(), nullable=True),
        sa.Column("dept_head", sa.Text(), nullable=True),
        sa.Column("issue_leader", sa.Text(), nullable=True),
        sa.Column("principal", sa.Text(), nullable=True),
        sa.Column("executor", sa.Text(), nullable=True),
        sa.Column("deadline", sa.Text(), nullable=False),
        sa.Column("progress", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "status", sa.Text(), nullable=False, server_default="推进中"
        ),
        sa.Column("remark", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
    )
    # 出厂预置：周月会部署任务（流程图配置；S8 起补齐全部类别）
    op.execute(
        sa.text(
            "INSERT INTO sup_categories (name, code, enabled, config,"
            " created_at) VALUES (:name, :code, true, :config,"
            " now())"
        ).bindparams(
            name="周月会部署任务",
            code="ZYH",
            config=(
                '{"columns": ["交办时间","任务内容","牵头领导","责任部门",'
                '"完成时限","完成情况","完成状态","备注"],'
                '"sources": ["upload","manual"],'
                '"classify": [],'
                '"accept": {"approvers": ["lead_leader","issue_leader"]},'
                '"report": {"weekly": {"approvers": ["dept_head",'
                '"lead_leader"]}},'
                '"completion": {"approver": "issue_leader", "score": true},'
                '"change": {"approvers": ["dept_head","lead_leader",'
                '"issue_leader"]}}'
            ),
        )
    )


def downgrade() -> None:
    op.drop_table("sup_tasks")
    op.drop_table("sup_categories")
