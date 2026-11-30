#!/usr/bin/env python3
"""生成独立可打印的《DSH平台快速上手与常见问答》（.md + .docx）交付物。

严格复用 deploy/platform/app/help_kb.py 单一事实源，确保离线打印速查手册与平台全员默认开启的内置技能
「平台使用帮助」（skill-platform-help）内容、配图与排障 FAQ 完全同源一致，零业务场景词条与内测口令污染。
"""

from __future__ import annotations

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
PLATFORM_DIR = REPO_ROOT / "deploy" / "platform"
if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))

from app.help_kb import build_platform_quickstart_docx, build_platform_quickstart_markdown  # noqa: E402

OUT_MD = REPO_ROOT / "docs" / "DSH平台快速上手与常见问答.md"
OUT_DOCX = REPO_ROOT / "docs" / "DSH平台快速上手与常见问答.docx"


def main() -> None:
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    md_text = build_platform_quickstart_markdown(image_mode="docs_rel").strip() + "\n"
    docx_bytes = build_platform_quickstart_docx()

    OUT_MD.write_text(md_text, encoding="utf-8")
    OUT_DOCX.write_bytes(docx_bytes)
    print(f"[quickstart] {OUT_MD.relative_to(REPO_ROOT)} ({len(md_text.encode('utf-8')) / 1024:.1f} KB)")
    print(f"[quickstart] {OUT_DOCX.relative_to(REPO_ROOT)} ({len(docx_bytes) / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
