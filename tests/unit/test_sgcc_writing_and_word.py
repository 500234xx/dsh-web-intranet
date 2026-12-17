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
    """实测 skill-sgcc-word 的 build_docx.py doctor/build 端到端产出 100% 对齐单位公文模板规范的可编辑 .docx。"""
    from docx.oxml.ns import qn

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
    for font_name in ("方正小标宋_GBK", "方正仿宋_GBK", "方正黑体_GBK", "方正楷体_GBK", "宋体"):
        assert font_name in info["requested_fonts"]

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

    doc = Document(str(out_docx))
    sec = doc.sections[0]
    assert abs(sec.page_width.mm - 210.0) < 0.5
    assert abs(sec.page_height.mm - 297.0) < 0.5
    assert abs(sec.top_margin.mm - 37.0) < 0.5
    assert abs(sec.bottom_margin.mm - 35.0) < 0.5
    assert abs(sec.left_margin.mm - 28.0) < 0.5
    assert abs(sec.right_margin.mm - 26.0) < 0.5
    assert abs(sec.header_distance.mm - 15.0) < 0.5
    assert abs(sec.footer_distance.mm - 25.0) < 0.5
    doc_grid = sec._sectPr.find(qn("w:docGrid"))
    assert doc_grid is not None
    assert doc_grid.get(qn("w:type")) == "linesAndChars"
    assert doc_grid.get(qn("w:linePitch")) == "579"
    assert doc_grid.get(qn("w:charSpace")) == "-1025"

    # 校验标题（22pt 方正小标宋_GBK、不加粗、28pt 行距、标题后空1行）
    title_p = doc.paragraphs[0]
    assert title_p.text == "关于规范公文与工作材料排版输出的通知"
    assert title_p.paragraph_format.line_spacing.pt == 28.0
    t_run = title_p.runs[0]
    assert t_run.font.size.pt == 22.0
    assert t_run.bold is False
    assert t_run._r.rPr.rFonts.get(qn("w:eastAsia")) == "方正小标宋_GBK"
    assert doc.paragraphs[1].text == ""
    assert doc.paragraphs[1].paragraph_format.line_spacing.pt == 29.0

    # 校验四级标题字体与不加粗约束 + 正文首行缩进 2 字符与 29pt 行距
    by_text = {p.text: p for p in doc.paragraphs if p.text.strip()}
    h1 = by_text["一、结构层次与字体规范"]
    assert h1.runs[0]._r.rPr.rFonts.get(qn("w:eastAsia")) == "方正黑体_GBK"
    assert h1.runs[0].bold is False and h1.runs[0].font.size.pt == 16.0
    assert h1.paragraph_format.keep_with_next is True

    h2 = by_text["（一）各级标题层级示例"]
    assert h2.runs[0]._r.rPr.rFonts.get(qn("w:eastAsia")) == "方正楷体_GBK"
    assert h2.runs[0].bold is False and h2.runs[0].font.size.pt == 16.0

    h3 = by_text["1. 第三层结构层次标题不加粗"]
    assert h3.runs[0]._r.rPr.rFonts.get(qn("w:eastAsia")) == "方正仿宋_GBK"
    assert h3.runs[0].bold is False and h3.runs[0].font.size.pt == 16.0

    h4 = by_text["（1）第四层结构层次标题不加粗"]
    assert h4.runs[0]._r.rPr.rFonts.get(qn("w:eastAsia")) == "方正仿宋_GBK"
    assert h4.runs[0].bold is False and h4.runs[0].font.size.pt == 16.0

    body_p = next(p for p in doc.paragraphs if p.text.startswith("本文用于验证国网公文"))
    assert body_p.paragraph_format.line_spacing.pt == 29.0
    assert body_p.runs[0]._r.rPr.rFonts.get(qn("w:eastAsia")) == "方正仿宋_GBK"
    assert body_p._p.pPr.find(qn("w:ind")).get(qn("w:firstLineChars")) == "200"

    # 校验表题与表格（四号 14pt 方正仿宋_GBK、单倍行距、表头 #D7D7D7 加粗跨页重复）
    assert "表1 公文排版要素核对清单" in by_text
    assert len(doc.tables) == 1
    tbl = doc.tables[0]
    hdr_tr = tbl.rows[0]._tr
    assert hdr_tr.trPr.find(qn("w:tblHeader")) is not None
    assert hdr_tr.trPr.find(qn("w:cantSplit")) is not None
    hdr_cell = tbl.rows[0].cells[0]
    assert hdr_cell.text == "序号"
    assert hdr_cell._tc.tcPr.find(qn("w:shd")).get(qn("w:fill")).upper() == "D7D7D7"
    assert hdr_cell.paragraphs[0].runs[0].bold is True
    assert hdr_cell.paragraphs[0].runs[0].font.size.pt == 14.0
    assert hdr_cell.paragraphs[0]._p.pPr.find(qn("w:spacing")).get(qn("w:lineRule")) == "auto"

    body_cell = tbl.rows[1].cells[1]
    assert body_cell.paragraphs[0].runs[0].bold is False
    assert body_cell.paragraphs[0].runs[0].font.size.pt == 14.0
    assert body_cell.paragraphs[0]._p.pPr.find(qn("w:spacing")).get(qn("w:lineRule")) == "auto"

    # 校验正文末尾附件清单悬挂对齐 + 另页附件标识（顶格黑体）
    att1 = by_text["附件：1.公文排版要素复核表"]
    att2 = by_text["2.单位常用文种版式口径说明"]
    assert att1._p.pPr.find(qn("w:ind")).get(qn("w:firstLineChars")) == "200"
    assert att2._p.pPr.find(qn("w:ind")).get(qn("w:leftChars")) == "300"
    assert att2._p.pPr.find(qn("w:ind")).get(qn("w:firstLineChars")) == "200"
    att_label = by_text["附件："]
    assert att_label.runs[0]._r.rPr.rFonts.get(qn("w:eastAsia")) == "方正黑体_GBK"
    assert att_label.paragraph_format.first_line_indent.pt == 0.0

    # 校验奇偶页页脚（宋体 14pt、一字线 PAGE 域）
    assert doc.settings.odd_and_even_pages_header_footer is True
    odd_ftr_xml = sec.footer._element.xml
    even_ftr_xml = sec.even_page_footer._element.xml
    assert "宋体" in odd_ftr_xml and "PAGE" in odd_ftr_xml
    assert "宋体" in even_ftr_xml and "PAGE" in even_ftr_xml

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
    assert rep["layout"]["body_font"] == "方正仿宋_GBK"
    assert rep["layout"]["line_spacing_pt"] == 29


def test_sgcc_word_clean_and_merge_subcommands(tmp_path):
    """验证 build_docx.py clean（旧稿清洗）与 merge（自然排序合册、目录、容错隔离与 dry-run）均按单位公文模板规范输出。"""
    from docx.oxml.ns import qn
    from docx.shared import Pt

    script = REPO_ROOT / "deploy/platform/app/builtin_scripts/sgcc_word/scripts/build_docx.py"

    # 1) 构造一份格式混乱的草稿 .docx（Calibri 11pt、窄边距）执行 clean
    messy_docx = tmp_path / "messy.docx"
    d = Document()
    d.add_paragraph("关于春季安全大检查情况的汇报")
    p1 = d.add_paragraph("一、总体推进情况")
    p1.runs[0].font.name = "Calibri"
    p1.runs[0].font.size = Pt(11)
    d.add_paragraph("截至目前，已完成全部 12 座变电站例行巡视。")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text = "单位"
    t.cell(0, 1).text = "进度"
    t.cell(1, 0).text = "信通公司"
    t.cell(1, 1).text = "100%"
    d.save(str(messy_docx))

    cleaned_docx = tmp_path / "cleaned.docx"
    r_clean = subprocess.run(
        [sys.executable, str(script), "clean", "--input", str(messy_docx), "--output", str(cleaned_docx)],
        capture_output=True,
        text=True,
        check=True,
    )
    c_info = json.loads(r_clean.stdout)
    assert Path(c_info["output"]) == cleaned_docx.resolve()
    assert c_info["blocks"] >= 3
    cd = Document(str(cleaned_docx))
    assert abs(cd.sections[0].top_margin.mm - 37.0) < 0.5
    assert cd.paragraphs[0].runs[0]._r.rPr.rFonts.get(qn("w:eastAsia")) == "方正小标宋_GBK"
    assert cd.tables[0].rows[0].cells[0]._tc.tcPr.find(qn("w:shd")).get(qn("w:fill")).upper() == "D7D7D7"

    # 2) 验证 clean 支持 Markdown 源文件
    md_src = tmp_path / "draft.md"
    md_src.write_text("# 季度运维简报\n\n## 一、核心指标\n\n系统可用率达到 99.98%。\n", encoding="utf-8")
    md_out = tmp_path / "md_cleaned.docx"
    subprocess.run(
        [sys.executable, str(script), "clean", "--input", str(md_src), "--output", str(md_out)],
        capture_output=True,
        text=True,
        check=True,
    )
    mdd = Document(str(md_out))
    assert mdd.paragraphs[0].text == "季度运维简报"
    assert any(p.text == "一、核心指标" for p in mdd.paragraphs)

    # 3) 验证 merge：自然排序（1 < 2 < 10）、dry-run、目录、单文件容错退出码 1 与无坏文件退出码 0
    src_dir = tmp_path / "merge_src"
    src_dir.mkdir()
    (src_dir / "10-第十份.docx").write_bytes(messy_docx.read_bytes())
    (src_dir / "2-第二份.md").write_text("# 调度处汇报\n\n一、电网运行情况\n\n全网运行平稳。\n", encoding="utf-8")
    (src_dir / "1-第一份.txt").write_text("办公室汇报\n\n一、综合保障\n\n各项保障措施已落实。\n", encoding="utf-8")
    (src_dir / "99-损坏文档.docx").write_bytes(b"NOT_A_VALID_DOCX_ZIP")

    merged_out = tmp_path / "合集.docx"
    r_dry = subprocess.run(
        [sys.executable, str(script), "merge", str(src_dir), "--output", str(merged_out), "--dry-run"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_dry.returncode == 1
    dry_info = json.loads(r_dry.stdout)
    assert dry_info["dry_run"] is True
    assert not merged_out.exists()
    assert [Path(p).name for p in dry_info["files"]] == [
        "1-第一份.txt",
        "2-第二份.md",
        "10-第十份.docx",
        "99-损坏文档.docx",
    ]
    assert dry_info["toc_entries"] == ["1-第一份", "2-第二份", "10-第十份"]

    r_merge_partial = subprocess.run(
        [
            sys.executable,
            str(script),
            "merge",
            str(src_dir),
            "--output",
            str(merged_out),
            "--title",
            "各部门工作材料汇编",
            "--toc",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_merge_partial.returncode == 1
    m_info = json.loads(r_merge_partial.stdout)
    assert m_info["merged_count"] == 3
    assert len(m_info["skipped"]) == 1 and m_info["skipped"][0]["file"].endswith("99-损坏文档.docx")
    md_doc = Document(str(merged_out))
    all_text = "\n".join(p.text for p in md_doc.paragraphs)
    assert "各部门工作材料汇编" in all_text
    assert "目\u3000录" in all_text
    assert all_text.index("1-第一份") < all_text.index("2-第二份") < all_text.index("10-第十份")
    assert abs(md_doc.sections[0].footer_distance.mm - 25.0) < 0.5

    # 移除坏文件后，merge 退出码应为 0
    (src_dir / "99-损坏文档.docx").unlink()
    r_merge_ok = subprocess.run(
        [
            sys.executable,
            str(script),
            "merge",
            str(src_dir),
            "--output",
            str(merged_out),
            "--overwrite",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_merge_ok.returncode == 0


def test_dynamic_intranet_mail_visibility_frontend_contract():
    """验证对话底栏内网邮箱胶囊与设置页内网邮箱认证行均由实时授权/启用态动态驱动，关闭即隐且自动解除装备。"""
    eq_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/composer/EquipmentBar.jsx").read_text("utf-8")
    bus_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-market/src/runtimeBus.js").read_text("utf-8")
    acc_src = (REPO_ROOT / "deploy/instance/plugins/dsh-web-nav/src/AccountSection.jsx").read_text("utf-8")

    assert "dsh:runtime-roster-updated" in bus_src
    assert "__dshRuntimeRosterSnapshot" in bus_src
    assert "mailAvailable" in eq_src and "sgcc-intranet-mail" in eq_src
    assert "COMPOSER_QUICK_TOOLS.filter" in eq_src
    assert "readSgccSsoStatus" in eq_src and "readSgccSsoStatus" in acc_src
    assert "dsh:runtime-roster-updated" in acc_src
    assert "dsh-sgcc-sso-auth" in acc_src and "sgcc-intranet-mail" in acc_src
    assert "api/dsh-web-market/runtime-state" in acc_src
    assert "notFoundFallback" in acc_src


def test_blind_review_v126_ooxml_edge_cases(tmp_path):
    """盲审回归：XML 控制字符清洗、Markdown 围栏/空行/粗体保留、附件编号防误伤与 merge 防自覆盖。"""
    script = REPO_ROOT / "deploy/platform/app/builtin_scripts/sgcc_word/scripts/build_docx.py"
    md_edge = tmp_path / "edge.md"
    md_edge.write_text(
        "# 2026年春季检查汇报\x0c\n\n"
        "- ** **\n"
        "**重点结论：**发现隐患 2 项。\n\n"
        "```python\n# 这不是一级标题\nprint(1)\n```\n\n"
        "附件：2026.12安全检查表\n"
        "1. 后续工作要求\n",
        encoding="utf-8",
    )
    out_clean = tmp_path / "edge_clean.docx"
    subprocess.run(
        [sys.executable, str(script), "clean", "--input", str(md_edge), "--output", str(out_clean)],
        capture_output=True,
        text=True,
        check=True,
    )
    cd = Document(str(out_clean))
    texts = [p.text for p in cd.paragraphs if p.text.strip()]
    assert "2026年春季检查汇报" in texts[0]
    assert any("2026.12安全检查表" in t for t in texts)
    assert any("1. 后续工作要求" in t for t in texts)
    bold_p = next(p for p in cd.paragraphs if "重点结论：" in p.text)
    assert any(r.bold and "重点结论：" in r.text for r in bold_p.runs)
    # 围栏内 # 注释不应识别为 H1（方正黑体_GBK）
    code_p = next(p for p in cd.paragraphs if "# 这不是一级标题" in p.text)
    assert code_p.style.name == "Normal"

    # merge 自覆盖拦截（输出文件不可在输入目录内且同名）
    r_self = subprocess.run(
        [sys.executable, str(script), "merge", str(tmp_path), "--output", str(out_clean), "--overwrite"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_self.returncode == 2
    assert "不可与输入文件相同" in r_self.stderr
