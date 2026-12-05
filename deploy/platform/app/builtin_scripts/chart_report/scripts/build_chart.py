#!/usr/bin/env python3
"""自动匹配中文字库的 300 DPI 高分统计图 PNG 确定性生成脚本（优先 matplotlib，轻量环境平滑回退 Pillow）。"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

PALETTE_HEX = ["#006B5B", "#2563EB", "#D97706", "#0D9488", "#7C3AED", "#DC2626", "#475569"]

FONT_FILE_CANDIDATES = (
    "/opt/dsh-fonts/msyh.ttc",
    "/opt/dsh-fonts/FZHTK.ttf",
    "/opt/dsh-fonts/simhei.ttf",
    "/opt/dsh-fonts/Deng.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
)

FONT_FAMILY_CANDIDATES = (
    "Microsoft YaHei",
    "FZHei-B01",
    "方正黑体_GBK",
    "SimHei",
    "DengXian",
    "Noto Sans CJK SC",
    "WenQuanYi Zen Hei",
    "PingFang SC",
    "Heiti TC",
)


def _discover_cjk_font_file() -> Path | None:
    repo_fonts = Path(__file__).resolve().parents[4] / "fonts"
    extra = [
        repo_fonts / "msyh.ttc",
        repo_fonts / "FZHTK.ttf",
        repo_fonts / "simhei.ttf",
    ]
    for p in [*(Path(c) for c in FONT_FILE_CANDIDATES), *extra]:
        if p.is_file():
            return p
    return None


def _render_with_matplotlib(spec: dict, out_path: Path, dpi: int) -> dict:
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import font_manager
    import matplotlib.pyplot as plt

    font_file = _discover_cjk_font_file()
    chosen_family = ""
    if font_file is not None:
        try:
            font_manager.fontManager.addfont(str(font_file))
            chosen_family = font_manager.FontProperties(fname=str(font_file)).get_name()
        except Exception:
            chosen_family = ""
    if not chosen_family:
        avail = {f.name for f in font_manager.fontManager.ttflist}
        chosen_family = next((n for n in FONT_FAMILY_CANDIDATES if n in avail), "sans-serif")

    plt.rcParams["font.sans-serif"] = [chosen_family, *FONT_FAMILY_CANDIDATES, "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    ctype = str(spec.get("type") or "bar").strip().lower()
    title = str(spec.get("title") or "").strip()
    categories = [str(x) for x in (spec.get("categories") or [])]
    series = [s for s in (spec.get("series") or []) if isinstance(s, dict)]
    if not categories or not series:
        raise ValueError("图表配置必须包含非空的 categories 与 series")

    fig, ax = plt.subplots(figsize=(9.6, 5.4), dpi=dpi)
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#F8FAFC")

    if ctype == "pie":
        vals = [float(v) for v in (series[0].get("values") or [])]
        colors = [PALETTE_HEX[i % len(PALETTE_HEX)] for i in range(len(vals))]
        ax.pie(vals, labels=categories[: len(vals)], autopct="%1.1f%%", startangle=140, colors=colors)
        ax.axis("equal")
    elif ctype == "hbar":
        vals = [float(v) for v in (series[0].get("values") or [])]
        y_pos = list(range(len(categories)))
        bars = ax.barh(y_pos, vals, color=PALETTE_HEX[0], height=0.56)
        ax.set_yticks(y_pos)
        ax.set_yticklabels(categories)
        ax.invert_yaxis()
        ax.grid(axis="x", linestyle="-", alpha=0.25, color="#94A3B8")
        for b in bars:
            w = b.get_width()
            ax.text(w, b.get_y() + b.get_height() / 2, f" {w:g}", va="center", ha="left", fontsize=9.5, color="#0F172A")
    elif ctype == "line":
        x_pos = list(range(len(categories)))
        for idx, s in enumerate(series):
            vals = [float(v) for v in (s.get("values") or [])]
            clr = PALETTE_HEX[idx % len(PALETTE_HEX)]
            ax.plot(x_pos[: len(vals)], vals, marker="o", linewidth=2.2, color=clr, label=str(s.get("name") or f"系列{idx + 1}"))
            for xi, yv in zip(x_pos[: len(vals)], vals):
                ax.annotate(f"{yv:g}", (xi, yv), textcoords="offset points", xytext=(0, 6), ha="center", fontsize=8.5)
        ax.set_xticks(x_pos)
        ax.set_xticklabels(categories)
        ax.grid(axis="y", linestyle="-", alpha=0.25, color="#94A3B8")
        if len(series) > 1:
            ax.legend(frameon=False)
    else:
        n_ser = len(series)
        x_pos = list(range(len(categories)))
        total_w = 0.68
        bar_w = total_w / max(1, n_ser)
        for idx, s in enumerate(series):
            vals = [float(v) for v in (s.get("values") or [])]
            offset = (idx - (n_ser - 1) / 2.0) * bar_w
            xs = [x + offset for x in x_pos[: len(vals)]]
            clr = PALETTE_HEX[idx % len(PALETTE_HEX)]
            bars = ax.bar(xs, vals, width=bar_w * 0.92, color=clr, label=str(s.get("name") or f"系列{idx + 1}"))
            for b in bars:
                hv = b.get_height()
                ax.annotate(f"{hv:g}", (b.get_x() + b.get_width() / 2, hv), textcoords="offset points", xytext=(0, 4), ha="center", fontsize=8.5)
        ax.set_xticks(x_pos)
        ax.set_xticklabels(categories)
        ax.grid(axis="y", linestyle="-", alpha=0.25, color="#94A3B8")
        if n_ser > 1:
            ax.legend(frameon=False)

    if title:
        ax.set_title(title, fontsize=14, fontweight="bold", pad=14, color="#0F172A")
    if ctype != "pie":
        if spec.get("x_label"):
            ax.set_xlabel(str(spec["x_label"]), fontsize=10.5, color="#334155")
        if spec.get("y_label"):
            ax.set_ylabel(str(spec["y_label"]), fontsize=10.5, color="#334155")
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(out_path), dpi=dpi, format="png")
    plt.close(fig)
    return {"engine": "matplotlib", "font": chosen_family}


def _hex_rgb(h: str) -> tuple[int, int, int]:
    s = h.lstrip("#")
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def _render_with_pillow(spec: dict, out_path: Path, dpi: int) -> dict:
    from PIL import Image, ImageDraw, ImageFont

    scale = max(1.0, dpi / 150.0)
    w, h = int(1440 * scale), int(810 * scale)
    im = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(im)

    font_file = _discover_cjk_font_file()
    def _fnt(pt: int):
        px = max(12, int(pt * scale))
        if font_file is not None:
            try:
                return ImageFont.truetype(str(font_file), px)
            except Exception:
                pass
        return ImageFont.load_default()

    f_title = _fnt(24)
    f_lbl = _fnt(15)
    f_val = _fnt(13)

    ctype = str(spec.get("type") or "bar").strip().lower()
    title = str(spec.get("title") or "").strip()
    categories = [str(x) for x in (spec.get("categories") or [])]
    series = [s for s in (spec.get("series") or []) if isinstance(s, dict)]
    if not categories or not series:
        raise ValueError("图表配置必须包含非空的 categories 与 series")

    if title:
        draw.text((int(70 * scale), int(34 * scale)), title, fill=(15, 23, 42), font=f_title)

    pad_l, pad_r, pad_t, pad_b = int(110 * scale), int(70 * scale), int(110 * scale), int(110 * scale)
    plot_w, plot_h = w - pad_l - pad_r, h - pad_t - pad_b
    draw.rectangle([pad_l, pad_t, pad_l + plot_w, pad_t + plot_h], fill=(248, 250, 252), outline=(203, 213, 225))

    if ctype == "pie":
        vals = [max(0.0, float(v)) for v in (series[0].get("values") or [])]
        tot = sum(vals) or 1.0
        cx, cy = pad_l + plot_w // 2, pad_t + plot_h // 2
        radius = min(plot_w, plot_h) // 3
        ang = -90.0
        for idx, val in enumerate(vals):
            span = 360.0 * (val / tot)
            clr = _hex_rgb(PALETTE_HEX[idx % len(PALETTE_HEX)])
            draw.pieslice([cx - radius, cy - radius, cx + radius, cy + radius], start=ang, end=ang + span, fill=clr, outline=(255, 255, 255))
            mid = math.radians(ang + span / 2.0)
            lx = int(cx + math.cos(mid) * (radius * 1.25))
            ly = int(cy + math.sin(mid) * (radius * 1.25))
            cat_name = categories[idx] if idx < len(categories) else f"项{idx + 1}"
            draw.text((lx - int(35 * scale), ly), f"{cat_name} {val / tot * 100:.1f}%", fill=(15, 23, 42), font=f_val)
            ang += span
    else:
        all_vals = [float(v) for s in series for v in (s.get("values") or [0])]
        max_v = max(max(all_vals, default=1.0) * 1.15, 1e-6)
        n_cats = len(categories)
        n_ser = len(series)
        slot_w = plot_w / max(1, n_cats)
        for g in range(5):
            gy = int(pad_t + plot_h - (g / 4.0) * plot_h)
            draw.line([(pad_l, gy), (pad_l + plot_w, gy)], fill=(226, 232, 240), width=1)
            gv = max_v * (g / 4.0)
            draw.text((int(22 * scale), gy - int(10 * scale)), f"{gv:g}", fill=(71, 85, 105), font=f_val)

        if ctype == "line":
            for s_idx, s in enumerate(series):
                vals = [float(v) for v in (s.get("values") or [])]
                clr = _hex_rgb(PALETTE_HEX[s_idx % len(PALETTE_HEX)])
                pts = [
                    (int(pad_l + (i + 0.5) * slot_w), int(pad_t + plot_h - (v / max_v) * plot_h))
                    for i, v in enumerate(vals[:n_cats])
                ]
                if len(pts) >= 2:
                    draw.line(pts, fill=clr, width=max(2, int(3 * scale)))
                for (px, py), v in zip(pts, vals[:n_cats]):
                    r = max(4, int(5 * scale))
                    draw.ellipse([px - r, py - r, px + r, py + r], fill=clr)
                    draw.text((px - int(14 * scale), py - int(24 * scale)), f"{v:g}", fill=(15, 23, 42), font=f_val)
        else:
            bw = (slot_w * 0.68) / max(1, n_ser)
            for s_idx, s in enumerate(series):
                vals = [float(v) for v in (s.get("values") or [])]
                clr = _hex_rgb(PALETTE_HEX[s_idx % len(PALETTE_HEX)])
                for i, v in enumerate(vals[:n_cats]):
                    x0 = int(pad_l + i * slot_w + slot_w * 0.16 + s_idx * bw)
                    x1 = int(x0 + bw * 0.9)
                    y1 = pad_t + plot_h
                    y0 = int(y1 - (max(0.0, v) / max_v) * plot_h)
                    draw.rectangle([x0, y0, x1, y1], fill=clr)
                    draw.text((x0, y0 - int(22 * scale)), f"{v:g}", fill=(15, 23, 42), font=f_val)

        for i, cat in enumerate(categories):
            cx = int(pad_l + (i + 0.5) * slot_w - len(cat) * 7 * scale)
            draw.text((max(pad_l, cx), pad_t + plot_h + int(18 * scale)), cat, fill=(30, 41, 59), font=f_lbl)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    im.save(str(out_path), format="PNG", dpi=(dpi, dpi))
    return {"engine": "pillow", "font": font_file.name if font_file else "default"}


def main() -> int:
    ap = argparse.ArgumentParser(description="高清中文统计图 PNG 确定性生成脚本")
    ap.add_argument("--input", required=True, help="图表配置 JSON 路径")
    ap.add_argument("--output", required=True, help="输出 PNG 路径")
    ap.add_argument("--dpi", type=int, default=300, help="输出分辨率 DPI（默认 300）")
    args = ap.parse_args()

    spec = json.loads(Path(args.input).expanduser().read_text(encoding="utf-8-sig"))
    out_path = Path(args.output).expanduser().resolve()
    if out_path.suffix.lower() != ".png":
        raise ValueError("输出文件后缀必须为 .png")
    dpi = max(96, min(600, int(args.dpi or 300)))

    try:
        meta = _render_with_matplotlib(spec, out_path, dpi)
    except ImportError:
        meta = _render_with_pillow(spec, out_path, dpi)

    print(
        json.dumps(
            {
                "output": str(out_path),
                "size_bytes": out_path.stat().st_size,
                "dpi": dpi,
                **meta,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"统计图表生成失败: {exc}", file=sys.stderr)
        sys.exit(1)
