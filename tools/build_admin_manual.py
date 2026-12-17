#!/usr/bin/env python3
"""从单一事实源 docs/admin-manual.md 同源生成《渝电小信-运营管理员治理手册.docx》。"""
from __future__ import annotations

from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[1]
TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from build_scenario_onboarding import render_markdown_manual_docx  # noqa: E402

SRC_MD = REPO / "docs" / "admin-manual.md"
OUT_DOCX = REPO / "docs" / "渝电小信-运营管理员治理手册.docx"


def build_admin_manual_docx() -> Path:
    return render_markdown_manual_docx(
        src_md=SRC_MD,
        out_docx=OUT_DOCX,
        banner_text="STATE GRID QINGHENG  ·  PLATFORM OPERATIONS & GOVERNANCE MANUAL",
        title_text="「渝电小信」运营管理员治理手册",
        subtitle_text="/ops 七大治理面板 · 模型与知识底座多令牌池 · 人员授权与 Excel 导入 · 能力审批与只读审计",
        header_text="「渝电小信」人工智能平台底座 · 运营管理员治理手册（/ops）",
        footer_text="平台运营管理员日常治理与审计规程  |  与 docs/admin-manual.md 单一事实同源",
        log_tag="admin-manual",
    )


if __name__ == "__main__":
    build_admin_manual_docx()
