"""国网材料写作规范（skill-sgcc-writing）、国网 Word 排版生成器（skill-sgcc-word）与「公文与汇报成稿专员」回归测试。"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
from pathlib import Path

from docx import Document

REPO_ROOT = Path(__file__).resolve().parents[2]
PLATFORM_DIR = REPO_ROOT / "deploy" / "platform"
if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))

from app.builtin_capabilities import BUILTIN_DIGITAL_EMPLOYEES, BUILTIN_GENERAL_SKILLS  # noqa: E402


def test_sgcc_writing_and_word_skills_offline_clean_and_bound_to_doc_publisher():
    """验证两项国网特化技能纯离线零泄漏、不与已退役 ID 冲突，且与公文与汇报成稿专员（前后端）准确绑定。"""
    manifest = json.loads((REPO_ROOT / "deploy/plugins-manifest.json").read_text("utf-8"))
    retired = set(manifest.get("retired_builtin_ids") or [])
    assert "skill-sgcc-writing" not in retired
    assert "skill-sgcc-word" not in retired

    skills_by_id = {s["item"]: s for s in BUILTIN_GENERAL_SKILLS}
    writing = skills_by_id["skill-sgcc-writing"]
    word = skills_by_id["skill-sgcc-word"]

    assert writing["default_enabled"] is True
    assert word["default_enabled"] is True
    assert {f["path"] for f in writing["files"]} == {
        "references/information.md",
        "references/reports-plans.md",
        "references/technical-presentation.md",
        "references/editing-evidence.md",
        "references/examples.md",
    }
    assert {f["path"] for f in word["files"]} == {
        "scripts/build_docx.py",
        "references/format.md",
        "references/input.md",
        "references/runtime.md",
        "templates/layout.json",
        "templates/example.json",
    }

    # 全量内容严禁包含第三方宿主名、公网链接或个人本机路径
    for sk in (writing, word):
        blobs = [sk["skill_md"]] + [
            base64.b64decode(f["content_b64"]).decode("utf-8") for f in sk["files"]
        ]
        for text in blobs:
            for forbidden in ("WorkBuddy", "workbuddy", "https://", "http://", "C:/Users", "D:\\objects"):
                assert forbidden not in text, f"{sk['item']} leaked forbidden token {forbidden!r}"

    # 校验虚构公文专员已清退，两项国网写作/Word 技能全员默认开启并收口归入通用助手（standard）
    assert "preset-doc-publisher" in retired
    assert all(e["item"] != "preset-doc-publisher" for e in BUILTIN_DIGITAL_EMPLOYEES)

    defaults_js = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/defaults.js").read_text("utf-8")
    presets_mjs = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/presets.mjs").read_text("utf-8")
    assert "'skill-sgcc-writing'" in defaults_js and "'skill-sgcc-word'" in defaults_js
    assert "'skill-sgcc-writing'" in presets_mjs and "'skill-sgcc-word'" in presets_mjs


def test_sgcc_word_build_docx_cli_doctor_and_generate(tmp_path):
    """实测 skill-sgcc-word 的 build_docx.py doctor 与 build 端到端产出合法可编辑 .docx，且默认不在目录残留 .layout.json。"""
    word_root = REPO_ROOT / "deploy/platform/app/builtin_scripts/sgcc_word"
    script = word_root / "scripts/build_docx.py"
    sample_json = word_root / "templates/example.json"

    r_doc = subprocess.run(
        [sys.executable, str(script), "doctor"],
        capture_output=True,
        text=True,
        check=True,
    )
    info = json.loads(r_doc.stdout)
    assert info["python_docx"] is True
    assert "方正小标宋简体" in info["requested_fonts"]

    out_docx = tmp_path / "国网材料测试稿.docx"
    r_build = subprocess.run(
        [sys.executable, str(script), "build", "--input", str(sample_json), "--output", str(out_docx)],
        capture_output=True,
        text=True,
        check=True,
    )
    res = json.loads(r_build.stdout)
    assert Path(res["output"]) == out_docx.resolve()
    assert out_docx.is_file()
    # 默认不污染输出目录（不生成旁路 .layout.json）
    assert not (tmp_path / "国网材料测试稿.docx.layout.json").exists()

    # 校验生成的 docx 真实内容：标题、四级标题、正文与表格
    doc = Document(str(out_docx))
    para_texts = [p.text for p in doc.paragraphs if p.text.strip()]
    assert para_texts[0] == "国网工作材料 Word 排版示例"
    assert "一、内容核对" in para_texts
    assert "（一）保持数据口径" in para_texts
    assert "1. 保留完整内容" in para_texts
    assert "（1）确认输出文件" in para_texts
    assert len(doc.tables) == 1
    assert doc.tables[0].rows[0].cells[0].text == "检查对象"

    # 显式传入 --report 与 --overwrite 可写出诊断 JSON 并覆盖
    report_path = tmp_path / "diag" / "layout-report.json"
    r_build2 = subprocess.run(
        [
            sys.executable,
            str(script),
            "build",
            "--input",
            str(sample_json),
            "--output",
            str(out_docx),
            "--report",
            str(report_path),
            "--overwrite",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert r_build2.returncode == 0
    assert report_path.is_file()
    rep = json.loads(report_path.read_text("utf-8"))
    assert rep["layout"]["body_font"] == "仿宋"
    assert rep["layout"]["line_spacing_pt"] == 29
