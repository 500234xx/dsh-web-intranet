"""supervision: 分类层级与自定义字段（S6）

sup_tasks 加 classify（分类层级值，对齐类别 config.levels 的位置）和
extra（自定义字段值，key 对应 config.custom_fields[].key）。种子类别
config 补空 levels/custom_fields——周月会台账本来就没有分类层级。
"""

import json

from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sup_tasks",
        sa.Column(
            "classify", sa.Text(), nullable=False, server_default="[]"
        ),
    )
    op.add_column(
        "sup_tasks",
        sa.Column(
            "extra", sa.Text(), nullable=False, server_default="{}"
        ),
    )
    # 种子 config 补新键（已有库可能还停在更老的结构，逐个补幂等）
    conn = op.get_bind()
    rows = conn.execute(
        sa.text("SELECT id, config FROM sup_categories")
    ).all()
    for r in rows:
        cfg = json.loads(r.config)
        cfg.setdefault("levels", [])
        cfg.setdefault("custom_fields", [])
        conn.execute(
            sa.text(
                "UPDATE sup_categories SET config = :cfg WHERE id = :i"
            ),
            {"cfg": json.dumps(cfg, ensure_ascii=False), "i": r.id},
        )


def downgrade() -> None:
    op.drop_column("sup_tasks", "extra")
    op.drop_column("sup_tasks", "classify")
