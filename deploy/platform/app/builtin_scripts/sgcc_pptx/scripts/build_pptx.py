#!/usr/bin/env python3
"""国网青衡风格 16:9 宽屏汇报 PPT (.pptx) 确定性构建与缩略图自检脚本。"""
from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

# 国网青衡标准视觉色板（PPTX 实体文档排版常量）
CLR_BRAND = RGBColor(0x00, 0x6B, 0x5B)
CLR_BRAND_DARK = RGBColor(0x0B, 0x4F, 0x44)
CLR_BRAND_TINT = RGBColor(0xE8, 0xF3, 0xF1)
CLR_BG_LIGHT = RGBColor(0xF8, 0xFA, 0xFC)
CLR_SURFACE = RGBColor(0xFF, 0xFF, 0xFF)
CLR_TEXT_MAIN = RGBColor(0x0F, 0x17, 0x2A)
CLR_TEXT_SUB = RGBColor(0x47, 0x55, 0x69)
CLR_LINE = RGBColor(0xCB, 0xD5, 0xE1)

FONT_HEADING = "微软雅黑"
FONT_BODY = "微软雅黑"


def _set_run_font(run, size_pt: float, *, bold: bool = False, color: RGBColor = CLR_TEXT_MAIN, font_name: str = FONT_BODY) -> None:
    run.font.name = font_name
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    run.font.color.rgb = color


def _add_rect(slide, left: float, top: float, width: float, height: float, fill_rgb: RGBColor, line_rgb: RGBColor | None = None):
    shape = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE,
        Inches(left),
        Inches(top),
        Inches(width),
        Inches(height),
    )
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill_rgb
    if line_rgb is None:
        shape.line.fill.background()
    else:
        shape.line.color.rgb = line_rgb
        shape.line.width = Pt(0.75)
    return shape


def _add_textbox(
    slide,
    left: float,
    top: float,
    width: float,
    height: float,
    text: str,
    *,
    size_pt: float = 16,
    bold: bool = False,
    color: RGBColor = CLR_TEXT_MAIN,
    align=PP_ALIGN.LEFT,
) -> None:
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.05)
    tf.margin_right = Inches(0.05)
    tf.margin_top = Inches(0.03)
    tf.margin_bottom = Inches(0.03)
    p = tf.paragraphs[0]
    p.alignment = align
    r = p.add_run()
    r.text = str(text or "").strip()
    _set_run_font(r, size_pt, bold=bold, color=color, font_name=FONT_HEADING if bold else FONT_BODY)


def _decorate_content_chrome(slide, title: str, subtitle: str, page_no: int, total_pages: int, doc_title: str) -> None:
    # 浅灰底板 + 顶部青衡色饰条 + 页眉标题 + 页脚页码
    _add_rect(slide, 0.0, 0.0, 13.333, 7.5, CLR_BG_LIGHT)
    _add_rect(slide, 0.0, 0.0, 13.333, 0.12, CLR_BRAND)
    _add_rect(slide, 0.65, 0.42, 0.10, 0.46, CLR_BRAND)
    _add_textbox(slide, 0.88, 0.36, 11.2, 0.56, title, size_pt=24, bold=True, color=CLR_TEXT_MAIN)
    if subtitle:
        _add_textbox(slide, 0.88, 0.92, 11.2, 0.36, subtitle, size_pt=13, color=CLR_TEXT_SUB)
    _add_rect(slide, 0.65, 1.32, 12.03, 0.02, CLR_LINE)
    _add_textbox(slide, 0.65, 7.05, 8.5, 0.32, doc_title, size_pt=10.5, color=CLR_TEXT_SUB)
    _add_textbox(slide, 11.2, 7.05, 1.48, 0.32, f"{page_no} / {total_pages}", size_pt=10.5, color=CLR_TEXT_SUB, align=PP_ALIGN.RIGHT)


def _write_bullet_list(slide, left: float, top: float, width: float, height: float, items: list[str], *, size_pt: float = 16) -> int:
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    overflow_warnings = 0
    for idx, raw_item in enumerate(items):
        txt = str(raw_item or "").strip()
        if not txt:
            continue
        if len(txt) > 95:
            overflow_warnings += 1
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.space_after = Pt(11)
        p.line_spacing = 1.35
        r_dot = p.add_run()
        r_dot.text = "▪  "
        _set_run_font(r_dot, size_pt, bold=True, color=CLR_BRAND)
        r_txt = p.add_run()
        r_txt.text = txt
        _set_run_font(r_txt, size_pt, bold=False, color=CLR_TEXT_MAIN)
    return overflow_warnings


def build_presentation(spec: dict, out_path: Path) -> dict:
    title = str(spec.get("title") or "").strip()
    if not title:
        raise ValueError("PPT 规范 JSON 缺少必填顶层字段 'title'")
    subtitle = str(spec.get("subtitle") or "").strip()
    presenter = str(spec.get("presenter") or "").strip()
    slides_spec = spec.get("slides")
    if not isinstance(slides_spec, list) or not slides_spec:
        raise ValueError("PPT 规范 JSON 必须包含非空的 'slides' 数组")

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]

    total_slides = 1 + len(slides_spec)
    warnings: list[str] = []

    # 1. 封面页
    cover = prs.slides.add_slide(blank_layout)
    _add_rect(cover, 0.0, 0.0, 13.333, 7.5, CLR_BRAND_DARK)
    _add_rect(cover, 0.0, 0.0, 0.36, 7.5, CLR_BRAND)
    _add_rect(cover, 0.95, 2.05, 1.4, 0.08, CLR_BRAND_TINT)
    _add_textbox(cover, 0.95, 2.35, 11.2, 1.6, title, size_pt=36, bold=True, color=CLR_SURFACE)
    if subtitle:
        _add_textbox(cover, 0.95, 4.15, 10.5, 0.7, subtitle, size_pt=18, color=CLR_BRAND_TINT)
    if presenter:
        _add_textbox(cover, 0.95, 6.25, 10.5, 0.5, presenter, size_pt=14, color=CLR_BRAND_TINT)

    # 2. 内容页
    for idx, s_cfg in enumerate(slides_spec, start=2):
        if not isinstance(s_cfg, dict):
            raise ValueError(f"第 {idx - 1} 项 slide 配置必须为 JSON 对象")
        layout = str(s_cfg.get("layout") or "bullets").strip().lower()
        s_title = str(s_cfg.get("title") or f"章节 {idx - 1}").strip()
        s_sub = str(s_cfg.get("subtitle") or "").strip()
        slide = prs.slides.add_slide(blank_layout)
        _decorate_content_chrome(slide, s_title, s_sub, idx, total_slides, title)

        body_top = 1.58
        if layout == "agenda":
            items = [str(x).strip() for x in (s_cfg.get("items") or s_cfg.get("bullets") or []) if str(x).strip()]
            for i_idx, item_txt in enumerate(items[:6], start=1):
                row_y = body_top + (i_idx - 1) * 0.82
                _add_rect(slide, 0.85, row_y, 11.6, 0.66, CLR_SURFACE, CLR_LINE)
                badge = _add_rect(slide, 0.85, row_y, 0.78, 0.66, CLR_BRAND)
                badge.text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER
                r_b = badge.text_frame.paragraphs[0].add_run()
                r_b.text = f"{i_idx:02d}"
                _set_run_font(r_b, 16, bold=True, color=CLR_SURFACE)
                _add_textbox(slide, 1.82, row_y + 0.12, 10.4, 0.42, item_txt, size_pt=17, bold=True, color=CLR_TEXT_MAIN)

        elif layout == "kpi":
            metrics = [m for m in (s_cfg.get("metrics") or []) if isinstance(m, dict)][:4]
            if not metrics:
                raise ValueError(f"幻灯片《{s_title}》使用 kpi 版式但 metrics 为空")
            n_cards = len(metrics)
            gap = 0.28
            card_w = (12.03 - gap * (n_cards - 1)) / n_cards
            for m_idx, m_obj in enumerate(metrics):
                cx = 0.65 + m_idx * (card_w + gap)
                _add_rect(slide, cx, body_top + 0.1, card_w, 2.75, CLR_SURFACE, CLR_LINE)
                _add_rect(slide, cx, body_top + 0.1, card_w, 0.08, CLR_BRAND)
                _add_textbox(slide, cx + 0.22, body_top + 0.35, card_w - 0.44, 0.45, str(m_obj.get("label") or ""), size_pt=14, bold=True, color=CLR_TEXT_SUB)
                _add_textbox(slide, cx + 0.22, body_top + 0.98, card_w - 0.44, 0.85, str(m_obj.get("value") or "-"), size_pt=32, bold=True, color=CLR_BRAND)
                _add_textbox(slide, cx + 0.22, body_top + 2.02, card_w - 0.44, 0.65, str(m_obj.get("note") or ""), size_pt=12.5, color=CLR_TEXT_SUB)
            summary_txt = str(s_cfg.get("summary") or "").strip()
            if summary_txt:
                _add_rect(slide, 0.65, 4.72, 12.03, 1.85, CLR_BRAND_TINT, CLR_LINE)
                _add_textbox(slide, 0.92, 4.92, 11.5, 1.45, summary_txt, size_pt=15.5, color=CLR_TEXT_MAIN)

        elif layout == "two_column":
            _add_rect(slide, 0.65, body_top, 5.85, 5.15, CLR_SURFACE, CLR_LINE)
            _add_rect(slide, 6.83, body_top, 5.85, 5.15, CLR_SURFACE, CLR_LINE)
            _add_rect(slide, 0.65, body_top, 5.85, 0.52, CLR_BRAND_TINT)
            _add_rect(slide, 6.83, body_top, 5.85, 0.52, CLR_BRAND)
            _add_textbox(slide, 0.85, body_top + 0.08, 5.45, 0.38, str(s_cfg.get("left_title") or "现状与问题"), size_pt=16, bold=True, color=CLR_BRAND_DARK)
            _add_textbox(slide, 7.03, body_top + 0.08, 5.45, 0.38, str(s_cfg.get("right_title") or "举措与成效"), size_pt=16, bold=True, color=CLR_SURFACE)
            ov1 = _write_bullet_list(slide, 0.85, body_top + 0.72, 5.45, 4.2, list(s_cfg.get("left_bullets") or []), size_pt=15)
            ov2 = _write_bullet_list(slide, 7.03, body_top + 0.72, 5.45, 4.2, list(s_cfg.get("right_bullets") or []), size_pt=15)
            if ov1 + ov2 > 0:
                warnings.append(f"第 {idx} 页双栏单条文字偏长（建议精简至 90 字内）")

        elif layout == "table":
            headers = [str(h) for h in (s_cfg.get("headers") or [])]
            rows = [[str(c) for c in r] for r in (s_cfg.get("rows") or []) if isinstance(r, list)]
            if not headers:
                raise ValueError(f"幻灯片《{s_title}》使用 table 版式但缺少 headers")
            n_rows = min(len(rows), 10) + 1
            n_cols = len(headers)
            tbl_shape = slide.shapes.add_table(
                n_rows,
                n_cols,
                Inches(0.65),
                Inches(body_top + 0.08),
                Inches(12.03),
                Inches(min(5.0, 0.52 * n_rows)),
            )
            tbl = tbl_shape.table
            for c_i, h_txt in enumerate(headers):
                cell = tbl.cell(0, c_i)
                cell.fill.solid()
                cell.fill.fore_color.rgb = CLR_BRAND
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                p = cell.text_frame.paragraphs[0]
                p.alignment = PP_ALIGN.CENTER
                r = p.add_run()
                r.text = h_txt
                _set_run_font(r, 13.5, bold=True, color=CLR_SURFACE)
            for r_i, row_vals in enumerate(rows[:10], start=1):
                bg = CLR_SURFACE if r_i % 2 == 1 else CLR_BRAND_TINT
                for c_i in range(n_cols):
                    cell = tbl.cell(r_i, c_i)
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = bg
                    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                    p = cell.text_frame.paragraphs[0]
                    p.alignment = PP_ALIGN.LEFT if c_i > 0 else PP_ALIGN.CENTER
                    r = p.add_run()
                    r.text = row_vals[c_i] if c_i < len(row_vals) else ""
                    _set_run_font(r, 12.5, color=CLR_TEXT_MAIN)

        elif layout == "image_split":
            _add_rect(slide, 0.65, body_top, 5.35, 5.15, CLR_SURFACE, CLR_LINE)
            _write_bullet_list(slide, 0.85, body_top + 0.25, 4.95, 4.65, list(s_cfg.get("bullets") or []), size_pt=15)
            img_path = Path(str(s_cfg.get("image_path") or "")).expanduser()
            if not img_path.is_file():
                raise FileNotFoundError(f"image_split 版式指定的图片不存在：{img_path}")
            _add_rect(slide, 6.22, body_top, 6.46, 5.15, CLR_SURFACE, CLR_LINE)
            slide.shapes.add_picture(str(img_path), Inches(6.38), Inches(body_top + 0.2), width=Inches(6.14))

        elif layout == "summary":
            _add_rect(slide, 0.65, body_top + 0.4, 12.03, 4.2, CLR_BRAND_TINT, CLR_LINE)
            _add_textbox(
                slide,
                1.1,
                body_top + 1.5,
                11.1,
                1.2,
                str(s_cfg.get("text") or s_title),
                size_pt=28,
                bold=True,
                color=CLR_BRAND_DARK,
                align=PP_ALIGN.CENTER,
            )
            if s_cfg.get("note"):
                _add_textbox(
                    slide,
                    1.1,
                    body_top + 2.75,
                    11.1,
                    0.8,
                    str(s_cfg.get("note")),
                    size_pt=15,
                    color=CLR_TEXT_SUB,
                    align=PP_ALIGN.CENTER,
                )

        else:
            _add_rect(slide, 0.65, body_top, 12.03, 5.15, CLR_SURFACE, CLR_LINE)
            bullets = list(s_cfg.get("bullets") or s_cfg.get("items") or [])
            if len(bullets) > 7:
                warnings.append(f"第 {idx} 页要点条数过多（{len(bullets)} 条，建议拆页保持 <= 6 条）")
            ov = _write_bullet_list(slide, 0.95, body_top + 0.32, 11.4, 4.55, bullets, size_pt=16.5)
            if ov > 0:
                warnings.append(f"第 {idx} 页存在超长段落（建议精简至 90 字内）")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_path))
    return {
        "output": str(out_path),
        "slide_count": len(prs.slides),
        "warnings": warnings,
    }


def render_thumbnails(pptx_path: Path, thumb_dir: Path) -> dict:
    """优先调用公共 doc-service /doc/convert(png_pages) 或本机 soffice 导出缩略图核验版式。"""
    thumb_dir.mkdir(parents=True, exist_ok=True)
    open_api = (os.environ.get("DSH_OPEN_API_URL") or "").strip().rstrip("/")
    if open_api:
        try:
            payload = json.dumps(
                {
                    "filename": pptx_path.name,
                    "content_base64": base64.b64encode(pptx_path.read_bytes()).decode("ascii"),
                    "target_format": "png_pages",
                    "dpi": 120,
                    "response_mode": "json",
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                f"{open_api}/doc/convert",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            saved: list[str] = []
            for p in data.get("pages") or []:
                dest = thumb_dir / f"slide-{int(p['page']):02d}.png"
                dest.write_bytes(base64.b64decode(p["content_base64"]))
                saved.append(str(dest))
            if saved:
                return {"rendered": True, "engine": "doc-service", "thumbnails": saved}
        except Exception:
            pass

    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice:
        with tempfile.TemporaryDirectory(prefix="pptx-check-") as td:
            prof = Path(td) / "prof"
            subprocess.run(
                [
                    soffice,
                    f"-env:UserInstallation={prof.resolve().as_uri()}",
                    "--headless",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    td,
                    str(pptx_path),
                ],
                check=True,
                timeout=60,
            )
            pdf_cand = next(Path(td).glob("*.pdf"), None)
            if pdf_cand and shutil.which("pdftoppm"):
                subprocess.run(
                    ["pdftoppm", "-png", "-r", "120", str(pdf_cand), str(thumb_dir / "slide")],
                    check=True,
                    timeout=60,
                )
                saved = [str(p) for p in sorted(thumb_dir.glob("slide*.png"))]
                return {"rendered": True, "engine": "soffice+pdftoppm", "thumbnails": saved}
    return {"rendered": False, "engine": "structure_only", "thumbnails": []}


def main() -> int:
    ap = argparse.ArgumentParser(description="国网青衡风格 16:9 汇报 PPT (.pptx) 确定性构建脚本")
    ap.add_argument("--input", required=True, help="汇报结构 JSON 路径")
    ap.add_argument("--output", required=True, help="输出 .pptx 文件路径")
    ap.add_argument("--check-render", default="", help="可选：缩略图输出目录，自动调 doc-service/soffice 导出各页 PNG 自检")
    ap.add_argument("--overwrite", action="store_true", help="允许覆盖已有同名 .pptx")
    args = ap.parse_args()

    in_path = Path(args.input).expanduser().resolve()
    out_path = Path(args.output).expanduser().resolve()
    if out_path.suffix.lower() != ".pptx":
        raise ValueError("输出文件后缀必须为 .pptx")
    if out_path.exists() and not args.overwrite:
        raise ValueError(f"目标文件已存在（如需覆盖请加 --overwrite）：{out_path}")

    spec = json.loads(in_path.read_text(encoding="utf-8-sig"))
    res = build_presentation(spec, out_path)
    if args.check_render:
        res["render_check"] = render_thumbnails(out_path, Path(args.check_render).expanduser().resolve())
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"PPT 构建失败: {exc}", file=sys.stderr)
        sys.exit(1)
