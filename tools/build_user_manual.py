#!/usr/bin/env python3
"""从单一事实源 docs/user-manual.md 同源生成《渝电小信-普通员工办公使用手册.docx》。"""
from __future__ import annotations

from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[1]
TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from build_scenario_onboarding import render_markdown_manual_docx  # noqa: E402

SRC_MD = REPO / "docs" / "user-manual.md"
OUT_DOCX = REPO / "docs" / "渝电小信-普通员工办公使用手册.docx"


def build_user_manual_docx() -> Path:
    return render_markdown_manual_docx(
        src_md=SRC_MD,
        out_docx=OUT_DOCX,
        banner_text="STATE GRID QINGHENG  ·  EMPLOYEE GENERAL OFFICE WORKBENCH GUIDE",
        title_text="「渝电小信」普通员工办公使用手册",
        subtitle_text="办公助手与双档对话 · 资料库与公司知识库 · Univer 在线直编与多人协同 · 演示文稿 / 会议纪要 / 受控网页",
        header_text="「渝电小信」人工智能平台底座 · 普通员工通用办公使用手册",
        footer_text="全体内网员工通用办公操作指南  |  与 docs/user-manual.md 单一事实同源",
        log_tag="user-manual",
    )


if __name__ == "__main__":
    build_user_manual_docx()
