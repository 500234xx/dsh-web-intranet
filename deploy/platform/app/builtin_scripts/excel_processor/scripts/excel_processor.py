#!/usr/bin/env python3
"""通用 Excel / CSV 表格批处理与数据分析确定性脚本。

子命令：
  merge   - 多份 .xlsx/.csv 或整目录同构表格一键合并汇总（自动对齐列名、可选「来源文件」列）
  split   - 单张总表按指定列值拆分为多份带样式独立 .xlsx 工作簿
  analyze - 清洗空白行/首尾空格、可选按键去重、排查公式报错并输出分组汇总统计工作簿
  diff    - 按主键比对新旧两份台账的新增、删除、数值差额与公式异常，输出 5 张高亮差异工作表
"""
from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from decimal import Decimal, InvalidOperation
import io
import json
from pathlib import Path
import re
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

_FORMULA_ERRORS = {"#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!", "#NULL!"}

_THIN = Side(style="thin", color="CBD5E1")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_HEADER_FILL = PatternFill("solid", fgColor="006B5B")
_HEADER_FONT = Font(name="Microsoft YaHei", size=10, bold=True, color="FFFFFF")
_TOTAL_FILL = PatternFill("solid", fgColor="EDF6F4")
_TOTAL_FONT = Font(name="Microsoft YaHei", size=10, bold=True, color="141A19")
_BODY_FONT = Font(name="Microsoft YaHei", size=10, color="141A19")
_FILL_ADDED = PatternFill("solid", fgColor="DCFCE7")
_FILL_REMOVED = PatternFill("solid", fgColor="FEE2E2")
_FILL_CHANGED = PatternFill("solid", fgColor="FEF3C7")
_FILL_ANOMALY = PatternFill("solid", fgColor="FCE7F3")


def _to_decimal(val: Any) -> Decimal | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float, Decimal)):
        try:
            return Decimal(str(val))
        except InvalidOperation:
            return None
    s = str(val).strip().replace(",", "").replace("￥", "").replace("¥", "")
    if not s:
        return None
    pct = s.endswith("%")
    if pct:
        s = s[:-1].strip()
    try:
        d = Decimal(s)
        return (d / Decimal("100")) if pct else d
    except InvalidOperation:
        return None


def _display_width(text: str) -> int:
    w = 0
    for ch in text:
        w += 2 if ord(ch) > 127 else 1
    return w


def _style_sheet(ws, *, freeze: str = "A2", total_last_row: bool = False) -> None:
    ws.freeze_panes = freeze
    max_row = ws.max_row
    max_col = ws.max_column
    if max_row < 1 or max_col < 1:
        return
    widths: list[int] = [8] * max_col
    for r_idx, row in enumerate(ws.iter_rows(min_row=1, max_row=max_row, max_col=max_col), start=1):
        is_header = r_idx == 1
        is_total = total_last_row and r_idx == max_row and max_row > 1
        for c_idx, cell in enumerate(row):
            cell.border = _BORDER
            if is_header:
                cell.fill = _HEADER_FILL
                cell.font = _HEADER_FONT
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            elif is_total:
                cell.fill = _TOTAL_FILL
                cell.font = _TOTAL_FONT
                cell.alignment = Alignment(vertical="center")
            else:
                if cell.font is None or cell.font.name == "Calibri":
                    cell.font = _BODY_FONT
                cell.alignment = Alignment(vertical="center")
            txt = "" if cell.value is None else str(cell.value)
            widths[c_idx] = max(widths[c_idx], min(44, _display_width(txt) + 4))
    ws.row_dimensions[1].height = 24
    for c_idx, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(c_idx)].width = max(10, w)
    if max_row >= 1 and max_col >= 1:
        ws.auto_filter.ref = f"A1:{get_column_letter(max_col)}{max_row}"


def _cell_str(v: Any) -> str:
    """将单元格值安全转为去首尾空白的字符串，严禁把数值 0 / 0.0 或 False 误判为空。"""
    if v is None:
        return ""
    return str(v).strip()


def _dedup_headers(raw_headers: list[Any] | tuple[Any, ...]) -> list[str]:
    headers: list[str] = []
    seen_h: dict[str, int] = {}
    for i, c in enumerate(raw_headers):
        base = _cell_str(c) or f"列{i + 1}"
        cnt = seen_h.get(base, 0)
        seen_h[base] = cnt + 1
        headers.append(base if cnt == 0 else f"{base}_{cnt + 1}")
    return headers


def _read_table(path: Path, sheet_name: str = "") -> tuple[list[str], list[dict[str, Any]], list[dict[str, Any]]]:
    """读取 .xlsx / .csv 为 (headers, rows, anomalies)。"""
    anomalies: list[dict[str, Any]] = []
    suffix = path.suffix.lower()
    if suffix not in (".xlsx", ".csv"):
        raise ValueError(f"暂仅支持 .xlsx 或 .csv 表格输入，收到不支持的格式: {path.name}（旧版 .xls 请先通过文档批处理升级为 .xlsx）")
    if suffix == ".csv":
        raw_bytes = path.read_bytes()
        text = None
        for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
            try:
                text = raw_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            text = raw_bytes.decode("utf-8", errors="replace")
        raw_rows = list(csv.reader(io.StringIO(text)))
        if not raw_rows:
            return [], [], []
        head_idx = -1
        for i, r in enumerate(raw_rows):
            if any(_cell_str(c) != "" for c in r):
                head_idx = i
                break
        if head_idx < 0:
            return [], [], []
        headers = _dedup_headers(raw_rows[head_idx])
        rows: list[dict[str, Any]] = []
        for idx, r in enumerate(raw_rows[head_idx + 1 :], start=head_idx + 2):
            vals = [v.strip() if isinstance(v, str) else v for v in r]
            if not any(_cell_str(v) != "" for v in vals):
                continue
            item: dict[str, Any] = {}
            for ci, h in enumerate(headers):
                v = vals[ci] if ci < len(vals) else ""
                if _cell_str(v) in _FORMULA_ERRORS:
                    anomalies.append({"row": idx, "column": h, "value": v, "issue": "公式错误值"})
                item[h] = v
            rows.append(item)
        return headers, rows, anomalies

    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        if sheet_name:
            if sheet_name not in wb.sheetnames:
                raise ValueError(f"工作表「{sheet_name}」不存在于 {path.name}，可选工作表: {wb.sheetnames}")
            ws = wb[sheet_name]
        else:
            ws = wb.active
        raw_iter = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()
    if not raw_iter:
        return [], [], []
    # 自动跳过前导全空行；若整张表全为空白则返回空表
    head_idx = -1
    for i, r in enumerate(raw_iter):
        if any(_cell_str(c) != "" for c in r):
            head_idx = i
            break
    if head_idx < 0:
        return [], [], []
    headers = _dedup_headers(raw_iter[head_idx])
    rows = []
    for r_offset, r in enumerate(raw_iter[head_idx + 1 :], start=head_idx + 2):
        vals = [v.strip() if isinstance(v, str) else v for v in r]
        if not any(_cell_str(v) != "" for v in vals):
            continue
        item = {}
        for ci, h in enumerate(headers):
            v = vals[ci] if ci < len(vals) else None
            if isinstance(v, str) and v.strip() in _FORMULA_ERRORS:
                anomalies.append({"row": r_offset, "column": h, "value": v, "issue": "公式错误值"})
            item[h] = v
        rows.append(item)
    return headers, rows, anomalies


def _collect_input_files(raw_inputs: list[str]) -> list[Path]:
    files: list[Path] = []
    for item in raw_inputs:
        p = Path(item).expanduser()
        if p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file() and child.suffix.lower() in (".xlsx", ".csv") and not child.name.startswith("~$"):
                    files.append(child)
        elif p.is_file():
            files.append(p)
        else:
            raise FileNotFoundError(f"输入路径不存在: {item}")
    if not files:
        raise ValueError("未找到可处理的 .xlsx 或 .csv 文件")
    return files


def cmd_merge(args: argparse.Namespace) -> dict[str, Any]:
    files = _collect_input_files(args.inputs)
    union_headers: list[str] = []
    if args.add_source:
        union_headers.append("来源文件")
    merged_rows: list[dict[str, Any]] = []
    file_stats: list[dict[str, Any]] = []
    total_anomalies = 0

    for fp in files:
        headers, rows, anomalies = _read_table(fp, sheet_name=args.sheet or "")
        total_anomalies += len(anomalies)
        for h in headers:
            if h not in union_headers:
                union_headers.append(h)
        for r in rows:
            rec = dict(r)
            if args.add_source:
                rec["来源文件"] = fp.name
            merged_rows.append(rec)
        file_stats.append({"file": fp.name, "rows": len(rows), "columns": len(headers)})

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "合并汇总"
    ws.append(union_headers)
    for r in merged_rows:
        ws.append([r.get(h) for h in union_headers])
    _style_sheet(ws)

    ws_meta = wb.create_sheet("来源清单")
    ws_meta.append(["文件名", "有效行数", "列数"])
    for st in file_stats:
        ws_meta.append([st["file"], st["rows"], st["columns"]])
    _style_sheet(ws_meta)

    out_path = Path(args.out).expanduser()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    return {
        "ok": True,
        "command": "merge",
        "files_merged": len(files),
        "total_rows": len(merged_rows),
        "total_columns": len(union_headers),
        "formula_anomalies": total_anomalies,
        "out": str(out_path),
        "sources": file_stats,
    }


def _safe_file_stem(raw: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\[\]\x00-\x1f]', "_", str(raw or "").strip()).strip(". '")
    return (cleaned or "未分类")[:80]


def _safe_sheet_title(raw: str) -> str:
    cleaned = re.sub(r'[\\*?:/\[\]]', "_", str(raw or "").strip()).strip("'")
    return (cleaned[:31].strip("'") or "明细")


def cmd_split(args: argparse.Namespace) -> dict[str, Any]:
    in_path = Path(args.input).expanduser()
    if not in_path.is_file():
        raise FileNotFoundError(f"输入文件不存在: {in_path}")
    headers, rows, anomalies = _read_table(in_path, sheet_name=args.sheet or "")
    by_col = str(args.by or "").strip()
    if by_col not in headers:
        raise ValueError(f"拆分列「{by_col}」不在表头中，可选列: {headers}")

    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        key = _cell_str(r.get(by_col)) or "未填写"
        groups[key].append(r)

    out_dir = Path(args.out_dir).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    outputs: list[dict[str, Any]] = []
    used_stems: set[str] = set()

    for gval, grows in groups.items():
        stem = _safe_file_stem(gval)
        cand = stem
        seq = 2
        while cand.lower() in used_stems:
            cand = f"{stem}_{seq}"
            seq += 1
        used_stems.add(cand.lower())
        out_fp = out_dir / f"{cand}.xlsx"
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = _safe_sheet_title(cand)
        ws.append(headers)
        for r in grows:
            ws.append([r.get(h) for h in headers])
        _style_sheet(ws)
        wb.save(out_fp)
        outputs.append({"group": gval, "file": out_fp.name, "rows": len(grows)})

    return {
        "ok": True,
        "command": "split",
        "input_rows": len(rows),
        "split_by": by_col,
        "groups_created": len(outputs),
        "formula_anomalies": len(anomalies),
        "out_dir": str(out_dir),
        "files": outputs,
    }


def cmd_analyze(args: argparse.Namespace) -> dict[str, Any]:
    in_path = Path(args.input).expanduser()
    if not in_path.is_file():
        raise FileNotFoundError(f"输入文件不存在: {in_path}")
    headers, rows, anomalies = _read_table(in_path, sheet_name=args.sheet or "")

    dedup_cols = [c.strip() for c in str(args.dedup_keys or "").split(",") if c.strip()]
    removed_dups = 0
    cleaned_rows: list[dict[str, Any]] = []
    if dedup_cols:
        for c in dedup_cols:
            if c not in headers:
                raise ValueError(f"去重列「{c}」不在表头中，可选列: {headers}")
        seen_keys: set[tuple[str, ...]] = set()
        for r in rows:
            k = tuple(_cell_str(r.get(c)) for c in dedup_cols)
            if k in seen_keys:
                removed_dups += 1
                continue
            seen_keys.add(k)
            cleaned_rows.append(r)
    else:
        cleaned_rows = rows

    group_cols = [c.strip() for c in str(args.group_by or "").split(",") if c.strip()]
    for c in group_cols:
        if c not in headers:
            raise ValueError(f"分组列「{c}」不在表头中，可选列: {headers}")

    explicit_sum_cols = [c.strip() for c in str(args.sum_cols or "").split(",") if c.strip()]
    for c in explicit_sum_cols:
        if c not in headers:
            raise ValueError(f"汇总列「{c}」不在表头中，可选列: {headers}")

    if explicit_sum_cols:
        num_cols = explicit_sum_cols
    else:
        num_cols = []
        for h in headers:
            if h in group_cols:
                continue
            non_empty = [r.get(h) for r in cleaned_rows if r.get(h) not in (None, "")]
            if not non_empty:
                continue
            dec_hits = sum(1 for v in non_empty if _to_decimal(v) is not None)
            if dec_hits >= max(1, int(len(non_empty) * 0.8)):
                num_cols.append(h)

    summary_rows: list[dict[str, Any]] = []
    totals: dict[str, Decimal] = {c: Decimal("0") for c in num_cols}
    if group_cols:
        buckets: dict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
        for r in cleaned_rows:
            k = tuple(_cell_str(r.get(c)) or "未填写" for c in group_cols)
            buckets[k].append(r)
        for k, items in sorted(buckets.items(), key=lambda kv: kv[0]):
            srec: dict[str, Any] = {}
            for ci, gc in enumerate(group_cols):
                srec[gc] = k[ci]
            srec["记录条数"] = len(items)
            for nc in num_cols:
                vals = [d for d in (_to_decimal(x.get(nc)) for x in items) if d is not None]
                s_val = sum(vals, Decimal("0"))
                totals[nc] += s_val
                srec[f"{nc}(合计)"] = float(s_val)
            summary_rows.append(srec)
    else:
        srec = {"记录条数": len(cleaned_rows)}
        for nc in num_cols:
            vals = [d for d in (_to_decimal(x.get(nc)) for x in cleaned_rows) if d is not None]
            s_val = sum(vals, Decimal("0"))
            totals[nc] = s_val
            srec[f"{nc}(合计)"] = float(s_val)
            srec[f"{nc}(均值)"] = round(float(s_val / len(vals)), 4) if vals else 0.0
        summary_rows.append(srec)

    out_path_str = str(args.out or "").strip()
    if out_path_str:
        out_path = Path(out_path_str).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        wb = openpyxl.Workbook()
        ws_sum = wb.active
        ws_sum.title = "汇总统计"
        sum_headers = list(summary_rows[0].keys()) if summary_rows else ["记录条数"]
        ws_sum.append(sum_headers)
        for sr in summary_rows:
            ws_sum.append([sr.get(h) for h in sum_headers])
        if group_cols and summary_rows:
            total_row = []
            for idx_h, h in enumerate(sum_headers):
                if idx_h == 0:
                    total_row.append("合计")
                elif h in group_cols:
                    total_row.append("")
                elif h == "记录条数":
                    total_row.append(len(cleaned_rows))
                elif h.endswith("(合计)"):
                    orig = h[:-4]
                    total_row.append(float(totals.get(orig, Decimal("0"))))
                else:
                    total_row.append("")
            ws_sum.append(total_row)
        _style_sheet(ws_sum, total_last_row=bool(group_cols and summary_rows))

        ws_clean = wb.create_sheet("清洗后明细")
        ws_clean.append(headers)
        for r in cleaned_rows:
            ws_clean.append([r.get(h) for h in headers])
        _style_sheet(ws_clean)

        if anomalies:
            ws_an = wb.create_sheet("异常体检")
            ws_an.append(["原行号", "列名", "异常值", "说明"])
            for an in anomalies:
                ws_an.append([an["row"], an["column"], an["value"], an["issue"]])
            _style_sheet(ws_an)
        wb.save(out_path)
    else:
        out_path = None

    return {
        "ok": True,
        "command": "analyze",
        "input_rows": len(rows),
        "cleaned_rows": len(cleaned_rows),
        "duplicates_removed": removed_dups,
        "group_by": group_cols,
        "numeric_columns": num_cols,
        "totals": {k: float(v) for k, v in totals.items()},
        "formula_anomalies": len(anomalies),
        "summary_preview": summary_rows[:20],
        "out": str(out_path) if out_path else "",
    }


def cmd_diff(args: argparse.Namespace) -> dict[str, Any]:
    old_path = Path(args.old).expanduser()
    new_path = Path(args.new).expanduser()
    if not old_path.is_file():
        raise FileNotFoundError(f"旧表不存在: {old_path}")
    if not new_path.is_file():
        raise FileNotFoundError(f"新表不存在: {new_path}")

    old_h, old_rows, old_an = _read_table(old_path, sheet_name=args.sheet or "")
    new_h, new_rows, new_an = _read_table(new_path, sheet_name=args.sheet or "")
    key_cols = [k.strip() for k in str(args.key or "").split(",") if k.strip()]
    if not key_cols:
        raise ValueError("必须通过 --key 指定至少一个主键列名")
    for k in key_cols:
        if k not in old_h:
            raise ValueError(f"旧表缺少主键列「{k}」，可选列: {old_h}")
        if k not in new_h:
            raise ValueError(f"新表缺少主键列「{k}」，可选列: {new_h}")

    all_cols = list(dict.fromkeys([*old_h, *new_h]))
    anomalies: list[dict[str, Any]] = [
        {**a, "source": "旧表"} for a in old_an
    ] + [
        {**a, "source": "新表"} for a in new_an
    ]

    def _index_rows(rows: list[dict[str, Any]], label: str) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for idx, r in enumerate(rows, start=2):
            parts = [_cell_str(r.get(k)) for k in key_cols]
            if not any(parts):
                anomalies.append({"source": label, "row": idx, "column": ",".join(key_cols), "value": "", "issue": "空主键行"})
                continue
            kstr = " | ".join(parts)
            if kstr in out:
                anomalies.append({"source": label, "row": idx, "column": ",".join(key_cols), "value": kstr, "issue": "主键重复"})
            out[kstr] = r
        return out

    old_map = _index_rows(old_rows, "旧表")
    new_map = _index_rows(new_rows, "新表")

    added = [new_map[k] for k in new_map if k not in old_map]
    removed = [old_map[k] for k in old_map if k not in new_map]
    diffs: list[dict[str, Any]] = []
    for k, old_r in old_map.items():
        if k not in new_map:
            continue
        new_r = new_map[k]
        for col in all_cols:
            if col in key_cols:
                continue
            ov = old_r.get(col)
            nv = new_r.get(col)
            od = _to_decimal(ov)
            nd = _to_decimal(nv)
            if od is not None and nd is not None:
                if od != nd:
                    diffs.append({
                        "主键": k,
                        "变动列": col,
                        "旧值": float(od),
                        "新值": float(nd),
                        "数值差额": float(nd - od),
                    })
            elif _cell_str(ov) != _cell_str(nv):
                diffs.append({
                    "主键": k,
                    "变动列": col,
                    "旧值": "" if ov is None else str(ov),
                    "新值": "" if nv is None else str(nv),
                    "数值差额": "",
                })

    wb = openpyxl.Workbook()
    ws0 = wb.active
    ws0.title = "核对摘要"
    ws0.append(["核对指标", "统计值"])
    for k_lbl, val in [
        ("旧表有效行数", len(old_rows)),
        ("新表有效行数", len(new_rows)),
        ("新增行数", len(added)),
        ("减少行数", len(removed)),
        ("字段变动条数", len(diffs)),
        ("异常告警条数", len(anomalies)),
    ]:
        ws0.append([k_lbl, val])
    _style_sheet(ws0)

    ws1 = wb.create_sheet("字段差异明细")
    ws1.append(["主键", "变动列", "旧值", "新值", "数值差额"])
    for d in diffs:
        ws1.append([d["主键"], d["变动列"], d["旧值"], d["新值"], d["数值差额"]])
        for cell in ws1[ws1.max_row]:
            cell.fill = _FILL_CHANGED
    _style_sheet(ws1)

    ws2 = wb.create_sheet("新增行")
    ws2.append(all_cols)
    for r in added:
        ws2.append([r.get(c) for c in all_cols])
        for cell in ws2[ws2.max_row]:
            cell.fill = _FILL_ADDED
    _style_sheet(ws2)

    ws3 = wb.create_sheet("减少行")
    ws3.append(all_cols)
    for r in removed:
        ws3.append([r.get(c) for c in all_cols])
        for cell in ws3[ws3.max_row]:
            cell.fill = _FILL_REMOVED
    _style_sheet(ws3)

    ws4 = wb.create_sheet("异常与公式告警")
    ws4.append(["来源", "行号", "列名", "异常值", "说明"])
    for an in anomalies:
        ws4.append([an.get("source", ""), an.get("row", ""), an.get("column", ""), an.get("value", ""), an.get("issue", "")])
        for cell in ws4[ws4.max_row]:
            cell.fill = _FILL_ANOMALY
    _style_sheet(ws4)

    out_path = Path(args.out).expanduser()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    return {
        "ok": True,
        "command": "diff",
        "old_rows": len(old_rows),
        "new_rows": len(new_rows),
        "added_rows": len(added),
        "removed_rows": len(removed),
        "changed_cells": len(diffs),
        "anomalies": len(anomalies),
        "out": str(out_path),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="通用 Excel/CSV 表格批处理与数据分析工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_merge = sub.add_parser("merge", help="合并多个表格或目录为一张总表")
    p_merge.add_argument("--inputs", nargs="+", required=True, help="输入文件或目录列表")
    p_merge.add_argument("--out", required=True, help="输出汇总 .xlsx 路径")
    p_merge.add_argument("--sheet", default="", help="可选指定工作表名")
    p_merge.add_argument("--add-source", action="store_true", help="自动附加「来源文件」列")

    p_split = sub.add_parser("split", help="按指定列值拆分大表为多份独立工作簿")
    p_split.add_argument("--input", required=True, help="输入总表路径")
    p_split.add_argument("--by", required=True, help="按该列名拆分")
    p_split.add_argument("--out-dir", required=True, help="输出目录")
    p_split.add_argument("--sheet", default="", help="可选指定工作表名")

    p_an = sub.add_parser("analyze", help="清洗去重、公式体检与分组统计汇总")
    p_an.add_argument("--input", required=True, help="输入表格路径")
    p_an.add_argument("--group-by", default="", help="分组列名（多列逗号分隔）")
    p_an.add_argument("--sum-cols", default="", help="汇总数值列（留空自动识别）")
    p_an.add_argument("--dedup-keys", default="", help="可选去重主键列（多列逗号分隔）")
    p_an.add_argument("--out", default="", help="可选输出统计结果 .xlsx 路径")
    p_an.add_argument("--sheet", default="", help="可选指定工作表名")

    p_diff = sub.add_parser("diff", help="按主键比对新旧两份表格并输出高亮差异工作簿")
    p_diff.add_argument("--old", required=True, help="旧表路径")
    p_diff.add_argument("--new", required=True, help="新表路径")
    p_diff.add_argument("--key", required=True, help="主键列名（多列逗号分隔）")
    p_diff.add_argument("--out", required=True, help="输出差异工作簿 .xlsx 路径")
    p_diff.add_argument("--sheet", default="", help="可选指定工作表名")

    args = parser.parse_args(argv)
    dispatch = {
        "merge": cmd_merge,
        "split": cmd_split,
        "analyze": cmd_analyze,
        "diff": cmd_diff,
    }
    res = dispatch[args.cmd](args)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
