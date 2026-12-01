#!/usr/bin/env python3
"""Portable Word body formatter. No network access or host-specific paths."""
import argparse
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def layout_config(path=None):
    config = read_json(ROOT / "templates" / "layout.json")
    if path:
        patch = read_json(path)
        if not isinstance(patch, dict) or set(patch) - set(config):
            raise ValueError("layout 含未知字段或不是对象")
        config.update(patch)
    for key, value in config.items():
        if key.endswith("_font"):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"字体名称无效: {key}")
        elif key == "page_numbers":
            if not isinstance(value, bool):
                raise ValueError("page_numbers 必须为布尔值")
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value < 1000:
            raise ValueError(f"尺寸无效: {key}")
        elif ("size_pt" in key or "spacing_pt" in key) and value == 0:
            raise ValueError(f"字号与行距须大于零: {key}")
    for axis, sides in [("width", ("left", "right")), ("height", ("top", "bottom"))]:
        if config[f"page_{axis}_mm"] <= sum(config[f"margin_{s}_mm"] for s in sides):
            raise ValueError("页边距超过纸张尺寸")
    return config


def font_inventory():
    if sys.platform == "win32":
        import winreg
        names = []
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts") as key:
                    for i in range(winreg.QueryInfoKey(key)[1]):
                        names.append(winreg.EnumValue(key, i)[0])
            except OSError:
                pass
        return "\n".join(names) or None
    if shutil.which("fc-list"):
        result = subprocess.run(["fc-list", "--format=%{family}\n"], capture_output=True, text=True, timeout=20)
        return result.stdout if result.returncode == 0 else None
    return None


def doctor(config):
    inventory = font_inventory()
    aliases = {"仿宋": "FangSong", "黑体": "SimHei", "楷体": "KaiTi", "宋体": "SimSun"}
    requested = list(dict.fromkeys(v for k, v in config.items() if k.endswith("_font")))
    missing = None if inventory is None else [n for n in requested if n.casefold() not in inventory.casefold() and aliases.get(n, n).casefold() not in inventory.casefold()]
    return {"python": sys.version.split()[0], "python_docx": importlib.util.find_spec("docx") is not None,
            "font_check": "unknown" if inventory is None else "checked", "requested_fonts": requested,
            "missing_fonts": missing, "visual_check": "not_performed"}


def fields(obj, allowed, required):
    if not isinstance(obj, dict) or set(obj) - set(allowed) or set(required) - set(obj):
        raise ValueError(f"字段错误: 允许 {allowed}，必填 {required}")


def string(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("标题和段落文本必须为非空字符串")


def validate(data):
    fields(data, ["title", "blocks"], ["title", "blocks"])
    string(data["title"])
    if not isinstance(data["blocks"], list) or not data["blocks"]:
        raise ValueError("blocks 必须是非空数组")
    for b in data["blocks"]:
        if not isinstance(b, dict):
            raise ValueError("每个内容块必须是对象")
        kind = b.get("type")
        if kind == "paragraph":
            fields(b, ["type", "text", "runs", "align", "indent"], ["type"])
            if ("text" in b) == ("runs" in b):
                raise ValueError("paragraph 必须且只能使用 text 或 runs")
            if "text" in b:
                string(b["text"])
            else:
                if not isinstance(b["runs"], list) or not b["runs"]:
                    raise ValueError("runs 必须为非空数组")
                for r in b["runs"]:
                    fields(r, ["text", "bold"], ["text"])
                    string(r["text"])
                    if "bold" in r and not isinstance(r["bold"], bool):
                        raise ValueError("bold 必须是布尔值")
            if b.get("align", "justify") not in ["left", "right", "center", "justify"]:
                raise ValueError("align 无效")
            indent = b.get("indent", 2)
            if isinstance(indent, bool) or not isinstance(indent, (int, float)) or not 0 <= indent <= 10:
                raise ValueError("indent 应为 0–10 字")
        elif kind == "heading":
            fields(b, ["type", "level", "text"], ["type", "level", "text"])
            string(b["text"])
            if type(b["level"]) is not int or b["level"] not in range(1, 5):
                raise ValueError("heading level 必须为 1–4")
        elif kind == "table":
            fields(b, ["type", "headers", "rows", "widths"], ["type", "headers", "rows"])
            if not isinstance(b["headers"], list) or not b["headers"] or not isinstance(b["rows"], list):
                raise ValueError("table headers/rows 必须为数组，headers 不得为空")
            n = len(b["headers"])
            for row in [b["headers"]] + b["rows"]:
                if not isinstance(row, list) or len(row) != n or not all(isinstance(s, str) for s in row):
                    raise ValueError("表格各行列数须一致，单元格须为字符串")
            if "widths" in b and (not isinstance(b["widths"], list) or len(b["widths"]) != n or not all(type(v) in (int, float) and 0 < v < 1000 for v in b["widths"])):
                raise ValueError("widths 须为各列正数比例")
        elif kind == "page_break":
            fields(b, ["type"], ["type"])
        else:
            raise ValueError(f"不支持的块类型: {kind}")


def build(data, output, cfg):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt, RGBColor

    def element(tag, **attrs):
        item = OxmlElement("w:" + tag)
        for key, value in attrs.items():
            item.set(qn("w:" + key), str(value))
        return item

    def font(obj, family, size, bold=False):
        obj.font.name, obj.font.size, obj.font.bold = family, Pt(size), bold
        obj.font.color.rgb = RGBColor(0, 0, 0)
        obj.font.italic = False
        rpr = obj._element.get_or_add_rPr()
        rf = rpr.find(qn("w:rFonts"))
        if rf is None:
            rf = element("rFonts")
            rpr.insert(0, rf)
        for key in list(rf.attrib):
            if "Theme" in key or "theme" in key:
                del rf.attrib[key]
        for key in ("ascii", "hAnsi", "eastAsia", "cs"):
            rf.set(qn("w:" + key), family)

    def para(p, indent=2, align="justify", line=None):
        pf = p.paragraph_format
        pf.first_line_indent = Pt(cfg["body_size_pt"] * indent)
        pf.space_before = pf.space_after = Pt(0)
        pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        pf.line_spacing = Pt(line or cfg["line_spacing_pt"])
        pf.widow_control = True
        p.alignment = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER,
                       "right": WD_ALIGN_PARAGRAPH.RIGHT, "justify": WD_ALIGN_PARAGRAPH.JUSTIFY}[align]
        p._p.get_or_add_pPr().append(element("snapToGrid", val="0"))

    doc = Document()
    # Some packaged default templates put a blue border on Title/Normal.
    # A new body-only document must not inherit decorative paragraph rules.
    for border in list(doc.styles.element.iter(qn("w:pBdr"))):
        border.getparent().remove(border)
    doc.core_properties.title = data["title"]
    doc.core_properties.author = ""
    doc.core_properties.comments = ""
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(cfg["page_width_mm"]), Mm(cfg["page_height_mm"])
    for side in ("top", "bottom", "left", "right"):
        setattr(sec, side + "_margin", Mm(cfg[f"margin_{side}_mm"]))
    sec.footer_distance = Mm(cfg["footer_distance_mm"])
    font(doc.styles["Normal"], cfg["body_font"], cfg["body_size_pt"])
    font(doc.styles["Title"], cfg["title_font"], cfg["title_size_pt"])
    for level in range(1, 5):
        style = doc.styles[f"Heading {level}"]
        font(style, cfg["h1_font"] if level == 1 else cfg["h2_font"] if level == 2 else cfg["body_font"], cfg["body_size_pt"])
        style.paragraph_format.keep_with_next = True
        style.paragraph_format.keep_together = True
    doc.settings.element.append(element("updateFields", val="true"))
    if cfg["page_numbers"]:
        doc.settings.odd_and_even_pages_header_footer = True
        for footer, alignment in [(sec.footer, "right"), (sec.even_page_footer, "left")]:
            p = footer.paragraphs[0]
            para(p, 0, alignment, cfg["page_size_pt"] + 3)
            p.paragraph_format.left_indent = Pt(cfg["page_size_pt"] if alignment == "left" else 0)
            p.paragraph_format.right_indent = Pt(cfg["page_size_pt"] if alignment == "right" else 0)
            for text in ["— ", None, " —"]:
                r = p.add_run()
                font(r, cfg["page_font"], cfg["page_size_pt"])
                if text is not None:
                    r.text = text
                else:
                    r._r.append(element("fldChar", fldCharType="begin"))
                    instr = element("instrText")
                    instr.set(qn("xml:space"), "preserve")
                    instr.text = " PAGE "
                    r._r.append(instr)
                    r._r.append(element("fldChar", fldCharType="end"))
    p = doc.add_paragraph(style="Title")
    para(p, 0, "center", cfg["title_size_pt"] * 1.4)
    p.paragraph_format.space_after = Pt(cfg["title_after_pt"])
    p.paragraph_format.keep_with_next = True
    p.paragraph_format.keep_together = True
    font(p.add_run(data["title"]), cfg["title_font"], cfg["title_size_pt"])
    for b in data["blocks"]:
        kind = b["type"]
        if kind == "page_break":
            doc.add_page_break()
        elif kind == "table":
            t = doc.add_table(rows=1, cols=len(b["headers"]))
            t.style = "Table Grid"
            t.autofit = False
            weights = b.get("widths", [1] * len(b["headers"]))
            width = cfg["page_width_mm"] - cfg["margin_left_mm"] - cfg["margin_right_mm"]
            widths = [Mm(width * n / sum(weights)) for n in weights]
            for col, w in zip(t.columns, widths):
                col.width = w
            for idx, values in enumerate([b["headers"]] + b["rows"]):
                row = t.rows[0] if idx == 0 else t.add_row()
                row._tr.get_or_add_trPr().append(element("cantSplit"))
                if idx == 0:
                    row._tr.get_or_add_trPr().append(element("tblHeader"))
                for cell, value, w in zip(row.cells, values, widths):
                    cell.width = w
                    p = cell.paragraphs[0]
                    para(p, 0, "center" if idx == 0 else "left", cfg["table_line_spacing_pt"])
                    p.paragraph_format.keep_with_next = idx == 0
                    font(p.add_run(value), cfg["body_font"], cfg["table_size_pt"], idx == 0)
        else:
            heading = kind == "heading"
            p = doc.add_paragraph(style=f'Heading {b["level"]}' if heading else "Normal")
            para(p, b.get("indent", 2), b.get("align", "justify"))
            family = cfg["h1_font"] if heading and b["level"] == 1 else cfg["h2_font"] if heading and b["level"] == 2 else cfg["body_font"]
            for r in b.get("runs", [{"text": b.get("text", "")} ]):
                font(p.add_run(r["text"]), family, cfg["body_size_pt"], r.get("bold", False))
    doc.save(str(output))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    d = sub.add_parser("doctor")
    d.add_argument("--layout")
    b = sub.add_parser("build")
    b.add_argument("--input", required=True)
    b.add_argument("--output", required=True)
    b.add_argument("--layout")
    b.add_argument("--report", help="可选：将版式与环境自检 JSON 写入指定路径（默认仅打印标准输出，不在资料库残留杂文件）")
    b.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    cfg = layout_config(args.layout)
    env = doctor(cfg)
    if args.command == "doctor":
        print(json.dumps(env, ensure_ascii=False, indent=2))
        return 0 if env["python_docx"] else 2
    if not env["python_docx"]:
        raise ValueError("缺少 python-docx；请确认运行环境已安装 python-docx")
    data = read_json(args.input)
    validate(data)
    out = Path(args.output).resolve()
    report = Path(args.report).resolve() if args.report else None
    if out.suffix.lower() != ".docx":
        raise ValueError("输出扩展名必须为 .docx")
    if out == Path(args.input).resolve():
        raise ValueError("输入与输出不可相同")
    if not args.overwrite and (out.exists() or (report is not None and report.exists())):
        raise ValueError("输出已存在；请选择新文件名，或明确替换时使用 --overwrite")
    out.parent.mkdir(parents=True, exist_ok=True)
    build(data, out, cfg)
    result = {"output": str(out), "blocks": len(data["blocks"]), "layout": cfg, "environment": env}
    if report is not None:
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except (ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(2)
