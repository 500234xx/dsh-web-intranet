"""恢复极速档默认开启 PTC 代码编排并发加速（0039_restore_fast_ptc_default）。

配合实例侧 `ptc-syntax-guard.mjs`（TypeScript 对象花括号传参纪律 + `Expected ',', got ':'` 等语法手滑中文自愈提示），
将 `fast_mode_ptc_default` 默认恢复为 `'1'`，并将内置 `dsh-fast` 档位的 `ptc_enabled` 恢复为 `True`
（保持 `dsh-default` 思考档 `ptc_enabled = False`），兼顾内网慢模型单轮并发提速与语法一步自愈；
管理员仍可在 `/ops → 路由与编排` 按档位随时在线切换。
"""

from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "platform_config" not in tables:
        return

    res = bind.execute(
        sa.text("UPDATE platform_config SET value = '1' WHERE key = 'fast_mode_ptc_default'")
    )
    if (res.rowcount or 0) == 0:
        cols = {c["name"] for c in sa.inspect(bind).get_columns("platform_config")}
        if "updated_by" in cols and "updated_at" in cols:
            bind.execute(
                sa.text(
                    "INSERT INTO platform_config (key, value, updated_by, updated_at)"
                    " VALUES ('fast_mode_ptc_default', '1', 'alembic_0039', '2026-12-15T00:00:00+00:00')"
                )
            )
        else:
            bind.execute(
                sa.text("INSERT INTO platform_config (key, value) VALUES ('fast_mode_ptc_default', '1')")
            )

    row = bind.execute(
        sa.text("SELECT value FROM platform_config WHERE key = 'model_tier_defs'")
    ).fetchone()
    if row and row[0]:
        try:
            tiers = json.loads(row[0])
        except (TypeError, ValueError):
            tiers = None
        if isinstance(tiers, list):
            changed = False
            for item in tiers:
                if not isinstance(item, dict):
                    continue
                tid = item.get("id")
                if tid == "dsh-fast" and item.get("ptc_enabled") is not True:
                    item["ptc_enabled"] = True
                    changed = True
                if tid in ("dsh-fast", "dsh-default") and item.get("routing_strategy") in (None, "", "simple-shuffle"):
                    item["routing_strategy"] = "prefix-affinity"
                    changed = True
            if changed:
                bind.execute(
                    sa.text("UPDATE platform_config SET value = :v WHERE key = 'model_tier_defs'"),
                    {"v": json.dumps(tiers, ensure_ascii=False)},
                )


def downgrade() -> None:
    pass
