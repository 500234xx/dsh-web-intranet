"""升级存量平台库默认关闭极速档 PTC（0038_reset_seeded_ptc_default）。

针对从 v1.1.x / v1.2.0 升级至 v1.2.1+ 的存量环境，一次性将历史种子开启的
`fast_mode_ptc_default` 重置为 `'0'`，并将已持久化 `model_tier_defs` 中内置
`dsh-fast` / `dsh-default` 的 `ptc_enabled` 复位为 `False`，避免非 DeepSeek
内网模型（如 Qwen）在 TypeScript `run_code` 沙箱写出 Python `:` 语法反复报错；
升级后管理员仍可在 `/ops → 路由与编排` 按需手动开启任意档位的 `ptc_enabled`。
"""

from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "platform_config" not in tables:
        return

    bind.execute(
        sa.text("UPDATE platform_config SET value = '0' WHERE key = 'fast_mode_ptc_default'")
    )

    row = bind.execute(
        sa.text("SELECT value FROM platform_config WHERE key = 'model_tier_defs'")
    ).fetchone()
    if row and row[0]:
        try:
            tiers = json.loads(row[0])
            if isinstance(tiers, list):
                changed = False
                for item in tiers:
                    if (
                        isinstance(item, dict)
                        and item.get("id") in ("dsh-fast", "dsh-default")
                        and item.get("ptc_enabled") is True
                    ):
                        item["ptc_enabled"] = False
                        changed = True
                if changed:
                    bind.execute(
                        sa.text("UPDATE platform_config SET value = :v WHERE key = 'model_tier_defs'"),
                        {"v": json.dumps(tiers, ensure_ascii=False)},
                    )
        except Exception:
            pass


def downgrade() -> None:
    pass
