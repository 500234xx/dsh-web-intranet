#!/usr/bin/env python3
"""成品材料原文定位提取、逐字引文核查与占位符/套话线索扫描脚本（纯离线零新增依赖）。

支持格式：.docx / .pptx / .xlsx / .pdf / .md / .txt / .csv / .json / .html
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import html
import json
from pathlib import Path
import re
import sys
from typing import Any


@dataclass
class DocLine:
    line_no: int
    anchor: str
    text: str


_CLICHE_PATTERNS: tuple[tuple[str, str], ...] = (
    ("空泛赋能/闭环套话", r"(?:全面赋能|深度赋能|强力赋能|打造[一-龥]{1,8}底座|形成[一-龥]{0,4}闭环|强化统筹协调|形成工作合力|持续深化[一-龥]{1,8}建设)"),
    ("自我辩护/空转过渡", r"(?:这充分说明|为后续[一-龥]{1,10}奠定(?:了)?(?:坚实)?基础|总体来看[，,]?成效显著|不是要说明.{1,20}而是要)"),
    ("未落事实程度词堆砌", r"(?:全方位|全链条|全周期|立体化|多维度|高质量发展新格局|再上新台阶|迈出坚实步伐)"),
)

_PLACEHOLDER_RE = re.compile(
    r"(?:\*{2,}|待补|待定|待核|TBD|TODO|XXX|［待[一-龥]{0,6}］|【待[一-龥]{0,6}】|\[待[一-龥]{0,6}\])",
    re.IGNORECASE,
)


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def extract_lines(file_path: Path) -> list[DocLine]:
    if not file_path.is_file():
        raise FileNotFoundError(f"文件不存在：{file_path}")
    ext = file_path.suffix.lower()
    raw_items: list[tuple[str, str]] = []

    if ext in {".md", ".txt", ".csv", ".json", ".log", ".yaml", ".yml"}:
        content = file_path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        for idx, line in enumerate(content.split("\n"), 1):
            raw_items.append((f"行{idx}", line))
    elif ext in {".html", ".htm"}:
        content = file_path.read_text(encoding="utf-8", errors="replace")
        cleaned = re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1>", "\n", content)
        cleaned = re.sub(r"(?is)<br\s*/?>|</(?:p|div|li|tr|h[1-6]|section|article)>", "\n", cleaned)
        cleaned = html.unescape(re.sub(r"(?is)<[^>]+>", " ", cleaned))
        for idx, line in enumerate(cleaned.splitlines(), 1):
            s = re.sub(r"[ \t]+", " ", line).strip()
            if s:
                raw_items.append((f"HTML段{idx}", s))
    elif ext == ".docx":
        from docx import Document  # type: ignore

        doc = Document(str(file_path))
        p_idx = 0
        for p in doc.paragraphs:
            txt = (p.text or "").strip()
            if txt:
                p_idx += 1
                raw_items.append((f"段落{p_idx}", txt))
        for t_idx, tbl in enumerate(doc.tables, 1):
            for r_idx, row in enumerate(tbl.rows, 1):
                cells = [re.sub(r"\s+", " ", (c.text or "").strip()) for c in row.cells]
                line = " | ".join(cells).strip(" |")
                if line:
                    raw_items.append((f"表{t_idx}-行{r_idx}", line))
    elif ext == ".pptx":
        from pptx import Presentation  # type: ignore

        prs = Presentation(str(file_path))
        for s_idx, slide in enumerate(prs.slides, 1):
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False) and shape.text_frame is not None:
                    for p in shape.text_frame.paragraphs:
                        txt = (p.text or "").strip()
                        if txt:
                            raw_items.append((f"第{s_idx}页", txt))
                if getattr(shape, "has_table", False) and shape.table is not None:
                    for r_idx, row in enumerate(shape.table.rows, 1):
                        cells = [re.sub(r"\s+", " ", (c.text or "").strip()) for c in row.cells]
                        line = " | ".join(cells).strip(" |")
                        if line:
                            raw_items.append((f"第{s_idx}页-表行{r_idx}", line))
    elif ext == ".xlsx":
        import openpyxl  # type: ignore

        wb = openpyxl.load_workbook(str(file_path), data_only=True, read_only=True)
        try:
            for ws in wb.worksheets:
                for r_idx, row in enumerate(ws.iter_rows(values_only=True), 1):
                    vals = [("" if v is None else str(v).strip()) for v in row]
                    if any(vals):
                        raw_items.append((f"{ws.title}!R{r_idx}", " | ".join(vals)))
        finally:
            wb.close()
    elif ext == ".pdf":
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(file_path))
        for p_idx, page in enumerate(reader.pages, 1):
            txt = (page.extract_text() or "").strip()
            for sub in txt.splitlines():
                s = sub.strip()
                if s:
                    raw_items.append((f"第{p_idx}页", s))
    else:
        raise ValueError(f"暂不支持的文件格式：{ext}（支持 .docx/.pptx/.xlsx/.pdf/.md/.txt/.csv/.json/.html）")

    return [DocLine(line_no=i, anchor=anc, text=txt) for i, (anc, txt) in enumerate(raw_items, 1)]


def cmd_extract(file_path: Path, start_line: int, max_lines: int) -> dict[str, Any]:
    lines = extract_lines(file_path)
    total = len(lines)
    start = max(1, int(start_line or 1))
    limit = max(1, min(2000, int(max_lines or 400)))
    sliced = lines[start - 1 : start - 1 + limit]
    return {
        "ok": True,
        "file": str(file_path),
        "total_lines": total,
        "range": [start, start + len(sliced) - 1] if sliced else [0, 0],
        "truncated": (start - 1 + len(sliced)) < total,
        "next_start_line": (start + len(sliced)) if (start - 1 + len(sliced)) < total else None,
        "lines": [
            {"line": ln.line_no, "anchor": ln.anchor, "text": ln.text}
            for ln in sliced
        ],
    }


def _parse_quotes_arg(raw: str) -> list[dict[str, Any]]:
    raw_s = str(raw or "").strip()
    if not raw_s:
        raise ValueError("缺少 --quotes 参数（传 JSON 数组或 @文件路径）")
    if raw_s.startswith("@"):
        payload = json.loads(Path(raw_s[1:]).read_text(encoding="utf-8"))
    elif Path(raw_s).is_file():
        payload = json.loads(Path(raw_s).read_text(encoding="utf-8"))
    else:
        payload = json.loads(raw_s)
    if isinstance(payload, dict) and isinstance(payload.get("quotes"), list):
        payload = payload["quotes"]
    if not isinstance(payload, list):
        raise ValueError("--quotes 必须为 JSON 数组（字符串或 {quote, line?, label?} 对象）")
    items: list[dict[str, Any]] = []
    for idx, item in enumerate(payload, 1):
        if isinstance(item, str):
            items.append({"id": idx, "quote": item, "line": None, "label": ""})
        elif isinstance(item, dict):
            q = str(item.get("quote") or item.get("text") or "").strip()
            line_val = item.get("line")
            items.append(
                {
                    "id": item.get("id", idx),
                    "quote": q,
                    "line": int(line_val) if isinstance(line_val, int) and line_val > 0 else None,
                    "label": str(item.get("label") or item.get("cell") or "").strip(),
                }
            )
        else:
            raise ValueError(f"第 {idx} 条引文格式非法")
    return items


def cmd_verify(file_path: Path, quotes_arg: str) -> dict[str, Any]:
    lines = extract_lines(file_path)
    items = _parse_quotes_arg(quotes_arg)
    full_joined = "\n".join(ln.text for ln in lines)
    full_norm = _norm_ws(full_joined)

    results: list[dict[str, Any]] = []
    passed = 0
    for it in items:
        q = it["quote"]
        q_norm = _norm_ws(q)
        if len(q_norm) < 4:
            results.append(
                {
                    "id": it["id"],
                    "label": it["label"],
                    "quote": q,
                    "status": "invalid",
                    "reason": "引文有效非空白字符少于 4 字，无法作为可回溯证据",
                }
            )
            continue

        matched_lines = [ln for ln in lines if q in ln.text or (q_norm and q_norm in _norm_ws(ln.text))]
        cross_line_match = False
        if not matched_lines and (q in full_joined or q_norm in full_norm):
            cross_line_match = True

        expected_line = it["line"]
        if matched_lines:
            line_nums = [ln.line_no for ln in matched_lines]
            anchors = [ln.anchor for ln in matched_lines[:5]]
            line_ok = expected_line is None or expected_line in line_nums
            if line_ok:
                passed += 1
            results.append(
                {
                    "id": it["id"],
                    "label": it["label"],
                    "quote": q,
                    "status": "verified" if line_ok else "line_mismatch",
                    "expected_line": expected_line,
                    "matched_lines": line_nums[:10],
                    "matched_anchors": anchors,
                    **(
                        {}
                        if line_ok
                        else {
                            "reason": f"引文原文存在，但标注行号 L{expected_line} 与实际位置 {line_nums[:5]} 不符"
                        }
                    ),
                }
            )
        elif cross_line_match:
            passed += 1
            results.append(
                {
                    "id": it["id"],
                    "label": it["label"],
                    "quote": q,
                    "status": "verified_cross_line",
                    "expected_line": expected_line,
                }
            )
        else:
            results.append(
                {
                    "id": it["id"],
                    "label": it["label"],
                    "quote": q,
                    "status": "not_found",
                    "expected_line": expected_line,
                    "reason": "原文中未逐字找到该引文，禁止带入正式质检报告",
                }
            )

    return {
        "ok": passed == len(items),
        "file": str(file_path),
        "total_quotes": len(items),
        "verified_count": passed,
        "failed_count": len(items) - passed,
        "results": results,
    }


def cmd_scan(file_path: Path) -> dict[str, Any]:
    lines = extract_lines(file_path)
    placeholders: list[dict[str, Any]] = []
    cliches: list[dict[str, Any]] = []
    for ln in lines:
        for m in _PLACEHOLDER_RE.finditer(ln.text):
            placeholders.append(
                {"line": ln.line_no, "anchor": ln.anchor, "token": m.group(0), "snippet": ln.text[:100]}
            )
        for cat, pat in _CLICHE_PATTERNS:
            for m in re.finditer(pat, ln.text):
                cliches.append(
                    {
                        "line": ln.line_no,
                        "anchor": ln.anchor,
                        "category": cat,
                        "hit": m.group(0),
                        "snippet": ln.text[:100],
                    }
                )
    return {
        "ok": True,
        "file": str(file_path),
        "total_lines": len(lines),
        "placeholder_count": len(placeholders),
        "placeholders": placeholders[:60],
        "cliche_clue_count": len(cliches),
        "cliche_clues": cliches[:80],
        "note": "以上仅为可定位线索，需结合上下文与四条件扣分闸（C1-C4）逐条核实，禁止直接折算为“AI 生成率”。",
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="成品材料原文提取、逐字引文核查与套话/占位符线索扫描工具")
    sub = ap.add_subparsers(dest="subcmd", required=True)

    p_ext = sub.add_parser("extract")
    p_ext.add_argument("--input", required=True)
    p_ext.add_argument("--start-line", type=int, default=1)
    p_ext.add_argument("--max-lines", type=int, default=400)

    p_ver = sub.add_parser("verify")
    p_ver.add_argument("--input", required=True)
    p_ver.add_argument("--quotes", required=True, help="JSON 数组或 @文件路径")

    p_scn = sub.add_parser("scan")
    p_scn.add_argument("--input", required=True)

    args = ap.parse_args()
    target = Path(args.input)
    if args.subcmd == "extract":
        res = cmd_extract(target, args.start_line, args.max_lines)
    elif args.subcmd == "verify":
        res = cmd_verify(target, args.quotes)
    else:
        res = cmd_scan(target)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"材料质检与引文核查失败: {exc}", file=sys.stderr)
        sys.exit(1)
