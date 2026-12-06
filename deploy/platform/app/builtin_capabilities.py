"""「渝电小信」内置真实能力矩阵（零空壳提示词、零假接口）：

1. 6 位绑定真实可执行脚本与官方开源 MCP 工具链的数字员工（Preset，含内网邮件专员与扩展开发助手）
2. 12 项内置确定性 Python 脚本包与开放网关编排的可执行办公技能（Skill，全员默认开启常用办公技能）
3. 4 款官方开源 ModelContextProtocol 本地受控连接器（MCP，按需开启或随专员自动带出）
"""

from __future__ import annotations

import base64
from pathlib import Path

from .help_kb import (  # noqa: E402
    apply_employee_roster,
    HELP_SKILL_DESC,
    HELP_SKILL_ID,
    HELP_SKILL_TITLE,
    build_platform_help_skill_md,
)

_BUILTIN_SCRIPTS_DIR = Path(__file__).resolve().parent / "builtin_scripts"


def _b64_py(src: str) -> str:
    return base64.b64encode(src.encode("utf-8")).decode("ascii")


def _b64_script_file(rel_path: str) -> str:
    raw = (_BUILTIN_SCRIPTS_DIR / rel_path).read_bytes().replace(b"\r\n", b"\n")
    return base64.b64encode(raw).decode("ascii")


def _text_script_file(rel_path: str) -> str:
    return (_BUILTIN_SCRIPTS_DIR / rel_path).read_bytes().replace(b"\r\n", b"\n").decode("utf-8")


# ---------------------------------------------------------------------------
# 1. 确定性 Python 技能脚本源码
# ---------------------------------------------------------------------------

RECONCILE_EXCEL_PY = """#!/usr/bin/env python3
\"\"\"确定性 Excel / CSV 双表主键对账与数据异常稽核脚本。\"\"\"
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
import pandas as pd

FORMULA_ERRORS = {"#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!", "#NULL!"}


def _read_table(path_str: str, sheet: str | None = None) -> pd.DataFrame:
    p = Path(path_str)
    if not p.exists():
        raise FileNotFoundError(f"未找到表格文件: {p}")
    ext = p.suffix.lower()
    if ext in (".csv", ".tsv"):
        sep = "\\t" if ext == ".tsv" else ","
        return pd.read_csv(p, sep=sep, dtype=object)
    return pd.read_excel(p, sheet_name=sheet or 0, dtype=object)


def _to_float(val) -> float | None:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    s = str(val).strip().replace(",", "").replace("¥", "").replace("￥", "")
    if not s or s.endswith("%"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def reconcile(old_path: str, new_path: str, key_cols: list[str], tol: float, out_xlsx: str | None) -> dict:
    df_old = _read_table(old_path).fillna("")
    df_new = _read_table(new_path).fillna("")

    common_cols = [c for c in df_new.columns if c in set(df_old.columns)]
    if not common_cols:
        raise ValueError("新旧两表不存在同名列，请检查表头")

    if not key_cols:
        key_cols = [common_cols[0]]
    for k in key_cols:
        if k not in df_old.columns or k not in df_new.columns:
            raise ValueError(f"主键列 {k!r} 在两表中不完整，可选公共列: {common_cols}")

    def _make_key(row) -> str:
        return " | ".join(str(row[k]).strip() for k in key_cols)

    df_old = df_old.copy()
    df_new = df_new.copy()
    df_old["__rk__"] = df_old.apply(_make_key, axis=1)
    df_new["__rk__"] = df_new.apply(_make_key, axis=1)

    dup_old = df_old[df_old["__rk__"].duplicated(keep=False) & (df_old["__rk__"] != "")]["__rk__"].unique().tolist()
    dup_new = df_new[df_new["__rk__"].duplicated(keep=False) & (df_new["__rk__"] != "")]["__rk__"].unique().tolist()

    old_map = {r["__rk__"]: r for _, r in df_old.drop_duplicates("__rk__", keep="last").iterrows() if r["__rk__"]}
    new_map = {r["__rk__"]: r for _, r in df_new.drop_duplicates("__rk__", keep="last").iterrows() if r["__rk__"]}

    added_keys = [k for k in new_map if k not in old_map]
    removed_keys = [k for k in old_map if k not in new_map]
    shared_keys = [k for k in new_map if k in old_map]

    value_cols = [c for c in common_cols if c not in key_cols]
    diffs: list[dict] = []
    for k in shared_keys:
        ro, rn = old_map[k], new_map[k]
        for col in value_cols:
            vo, vn = str(ro[col]).strip(), str(rn[col]).strip()
            if vo == vn:
                continue
            fo, fn = _to_float(vo), _to_float(vn)
            if fo is not None and fn is not None:
                delta = round(fn - fo, 6)
                if abs(delta) <= tol:
                    continue
                diffs.append({"主键": k, "列名": col, "旧值": fo, "新值": fn, "差额": delta})
            else:
                diffs.append({"主键": k, "列名": col, "旧值": vo, "新值": vn, "差额": ""})

    anomalies: list[dict] = []
    for r_idx, row in df_new.iterrows():
        rk = row["__rk__"] or f"第{r_idx + 2}行(空主键)"
        if not row["__rk__"]:
            anomalies.append({"行号": int(r_idx) + 2, "主键": rk, "列名": ",".join(key_cols), "异常类型": "主键为空"})
        for col in df_new.columns:
            if col == "__rk__":
                continue
            sval = str(row[col]).strip()
            if sval.upper() in FORMULA_ERRORS:
                anomalies.append({"行号": int(r_idx) + 2, "主键": rk, "列名": col, "异常类型": f"公式错误({sval})"})

    for dk in dup_new:
        anomalies.append({"行号": "-", "主键": dk, "列名": ",".join(key_cols), "异常类型": "新表主键重复"})
    for dk in dup_old:
        anomalies.append({"行号": "-", "主键": dk, "列名": ",".join(key_cols), "异常类型": "旧表主键重复"})

    report = {
        "主键列": key_cols,
        "旧表总行数": int(len(df_old)),
        "新表总行数": int(len(df_new)),
        "新增行数": len(added_keys),
        "减少行数": len(removed_keys),
        "字段变动条数": len(diffs),
        "异常告警条数": len(anomalies),
    }

    if out_xlsx:
        wb = openpyxl.Workbook()
        hdr_fill = PatternFill("solid", fgColor="006B5B")
        hdr_font = Font(color="FFFFFF", bold=True)
        warn_fill = PatternFill("solid", fgColor="FFF4E5")
        add_fill = PatternFill("solid", fgColor="E6F4EA")
        del_fill = PatternFill("solid", fgColor="FCE8E6")

        def _write_sheet(ws, headers: list[str], rows: list[list], row_fill=None):
            ws.append(headers)
            for cell in ws[1]:
                cell.fill = hdr_fill
                cell.font = hdr_font
                cell.alignment = Alignment(horizontal="center")
            for r in rows:
                ws.append(r)
                if row_fill:
                    for c in ws[ws.max_row]:
                        c.fill = row_fill

        ws0 = wb.active
        ws0.title = "对账总览"
        _write_sheet(ws0, ["核查指标", "统计结果"], [[k, str(v)] for k, v in report.items()])

        ws_diff = wb.create_sheet("字段差异明细")
        _write_sheet(
            ws_diff,
            ["主键", "列名", "旧值", "新值", "数值差额(新-旧)"],
            [[d["主键"], d["列名"], d["旧值"], d["新值"], d["差额"]] for d in diffs],
            warn_fill,
        )

        ws_add = wb.create_sheet("新增记录")
        clean_new_cols = [c for c in df_new.columns if c != "__rk__"]
        _write_sheet(
            ws_add,
            clean_new_cols,
            [[new_map[k][c] for c in clean_new_cols] for k in added_keys],
            add_fill,
        )

        ws_del = wb.create_sheet("减少记录")
        clean_old_cols = [c for c in df_old.columns if c != "__rk__"]
        _write_sheet(
            ws_del,
            clean_old_cols,
            [[old_map[k][c] for c in clean_old_cols] for k in removed_keys],
            del_fill,
        )

        ws_err = wb.create_sheet("异常与重复项")
        _write_sheet(
            ws_err,
            ["行号", "主键", "列名", "异常类型"],
            [[a["行号"], a["主键"], a["列名"], a["异常类型"]] for a in anomalies],
            del_fill,
        )

        out_p = Path(out_xlsx)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        wb.save(out_p)
        report["输出工作簿"] = str(out_p)

    return {"summary": report, "diffs": diffs[:80], "anomalies": anomalies[:50]}


def main() -> None:
    ap = argparse.ArgumentParser(description="Excel / CSV 双表主键对账与异常稽核")
    ap.add_argument("--old", required=True, help="旧版基准表路径 (.xlsx / .csv)")
    ap.add_argument("--new", required=True, help="新版待核对表路径 (.xlsx / .csv)")
    ap.add_argument("--key", default="", help="主键列名（多列用英文逗号分隔，默认取首列）")
    ap.add_argument("--tolerance", type=float, default=0.005, help="数值比对容差（默认 0.005）")
    ap.add_argument("--out", default="", help="输出差异高亮 Excel 路径 (.xlsx)")
    args = ap.parse_args()
    keys = [k.strip() for k in args.key.split(",") if k.strip()]
    res = reconcile(args.old, args.new, keys, args.tolerance, args.out or None)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"对账执行失败: {exc}", file=sys.stderr)
        sys.exit(1)
"""


AUDIT_DOCX_PY = """#!/usr/bin/env python3
\"\"\"Word (.docx) 合同与制度逐段比对、必备条款扫描及人民币大小写金额精确验算脚本。\"\"\"
from __future__ import annotations

import argparse
from decimal import Decimal, InvalidOperation
import difflib
import json
from pathlib import Path
import re
import sys

import docx

CN_DIGITS = {"零": 0, "〇": 0, "壹": 1, "贰": 2, "叁": 3, "肆": 4, "伍": 5, "陆": 6, "柒": 7, "捌": 8, "玖": 9}
CN_SMALL_UNITS = {"拾": 10, "佰": 100, "仟": 1000}
CN_BIG_UNITS = {"万": Decimal("10000"), "亿": Decimal("100000000")}

REQUIRED_CLAUSES = [
    ("合同主体与资质", ("甲方", "乙方", "采购人", "供应商")),
    ("标的与服务范围", ("标的", "服务内容", "采购内容", "建设内容", "工作范围")),
    ("合同价款与支付", ("价款", "总价", "金额", "付款", "支付", "含税")),
    ("履行期限与地点", ("期限", "工期", "交付时间", "服务期", "地点")),
    ("验收标准与程序", ("验收", "考核", "交付物")),
    ("违约责任与赔偿", ("违约", "滞纳金", "赔偿")),
    ("保密与数据安全", ("保密", "数据安全", "商业秘密", "网络安全")),
    ("知识产权归属", ("知识产权", "著作权", "专利")),
    ("不可抗力", ("不可抗力",)),
    ("争议解决与管辖", ("争议", "仲裁", "人民法院", "诉讼")),
]


def parse_cn_rmb(cn_raw: str) -> Decimal | None:
    s = re.sub(r"[人民币￥¥（）()\\s正整]", "", cn_raw)
    if not s or not any(ch in s for ch in "圆元角分"):
        return None
    for sep in ("圆", "元"):
        if sep in s:
            int_part, dec_part = s.split(sep, 1)
            break
    else:
        int_part, dec_part = "", s

    def _parse_section(sec: str) -> int:
        total = 0
        cur = 0
        for ch in sec:
            if ch in CN_DIGITS:
                cur = CN_DIGITS[ch]
            elif ch in CN_SMALL_UNITS:
                total += (cur or 1) * CN_SMALL_UNITS[ch]
                cur = 0
        return total + cur

    total_int = Decimal(0)
    rem = int_part
    for unit_ch, mult in (("亿", CN_BIG_UNITS["亿"]), ("万", CN_BIG_UNITS["万"])):
        if unit_ch in rem:
            left, rem = rem.split(unit_ch, 1)
            total_int += Decimal(_parse_section(left)) * mult
    total_int += Decimal(_parse_section(rem))

    cents = Decimal(0)
    jiao_m = re.search(r"([零壹贰叁肆伍陆柒捌玖])角", dec_part)
    fen_m = re.search(r"([零壹贰叁肆伍陆柒捌玖])分", dec_part)
    if jiao_m:
        cents += Decimal(CN_DIGITS[jiao_m.group(1)]) * Decimal("0.1")
    if fen_m:
        cents += Decimal(CN_DIGITS[fen_m.group(1)]) * Decimal("0.01")
    return (total_int + cents).quantize(Decimal("0.01"))


def extract_doc_blocks(path_str: str) -> list[str]:
    doc = docx.Document(path_str)
    out: list[str] = []
    for p in doc.paragraphs:
        t = (p.text or "").strip()
        if t:
            out.append(t)
    for t_idx, tbl in enumerate(doc.tables, 1):
        for r_idx, row in enumerate(tbl.rows, 1):
            cells = [" ".join((c.text or "").split()) for c in row.cells]
            if any(cells):
                out.append(f"[表{t_idx}-行{r_idx}] " + " | ".join(cells))
    return out


def check_amounts(blocks: list[str]) -> list[dict]:
    findings: list[dict] = []
    cn_re = re.compile(r"([零〇壹贰叁肆伍陆柒捌玖拾佰仟万亿]{2,}[圆元][零壹贰叁肆伍陆柒捌玖角分整正]*)")
    num_re = re.compile(r"(?:[￥¥]|人民币|小写[：:]?\\s*)?([0-9]{1,3}(?:,[0-9]{3})+(?:\\.[0-9]{1,4})?|[0-9]{2,}(?:\\.[0-9]{1,4})?)\\s*(万元|元)?")
    for idx, line in enumerate(blocks, 1):
        for cm in cn_re.finditer(line):
            cn_str = cm.group(1)
            cn_val = parse_cn_rmb(cn_str)
            if cn_val is None:
                continue
            window = line[max(0, cm.start() - 80) : min(len(line), cm.end() + 80)]
            candidates: list[Decimal] = []
            for nm in num_re.finditer(window):
                raw_n, unit = nm.group(1).replace(",", ""), nm.group(2) or ""
                try:
                    val = Decimal(raw_n)
                    if unit == "万元":
                        val *= Decimal("10000")
                    candidates.append(val.quantize(Decimal("0.01")))
                except InvalidOperation:
                    continue
            if candidates:
                matched = any(abs(c - cn_val) <= Decimal("0.01") for c in candidates)
                findings.append({
                    "段落序号": idx,
                    "大写金额": cn_str,
                    "大写折算元": str(cn_val),
                    "邻近阿拉伯金额元": [str(c) for c in candidates],
                    "核验结果": "一致" if matched else "不一致（高风险）",
                    "原文摘录": window[:140],
                })
            else:
                findings.append({
                    "段落序号": idx,
                    "大写金额": cn_str,
                    "大写折算元": str(cn_val),
                    "邻近阿拉伯金额元": [],
                    "核验结果": "未发现配对小写金额（建议人工复核）",
                    "原文摘录": window[:140],
                })
    return findings


def diff_blocks(old_blocks: list[str], new_blocks: list[str]) -> list[dict]:
    sm = difflib.SequenceMatcher(a=old_blocks, b=new_blocks)
    changes: list[dict] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        changes.append({
            "变更类型": {"replace": "修改", "insert": "新增", "delete": "删除"}.get(tag, tag),
            "旧版内容": "\\n".join(old_blocks[i1:i2])[:400],
            "新版内容": "\\n".join(new_blocks[j1:j2])[:400],
        })
    return changes


def main() -> None:
    ap = argparse.ArgumentParser(description="Word (.docx) 合同金额验算、条款体检与新旧版本比对")
    ap.add_argument("--file", required=True, help="待审校的新版 .docx 文件路径")
    ap.add_argument("--compare", default="", help="可选：旧版基准 .docx 文件路径（用于逐段修订对比）")
    args = ap.parse_args()

    blocks = extract_doc_blocks(args.file)
    full_text = "\\n".join(blocks)
    missing_clauses = [
        name for name, kws in REQUIRED_CLAUSES if not any(kw in full_text for kw in kws)
    ]
    amounts = check_amounts(blocks)
    mismatches = [a for a in amounts if "不一致" in a["核验结果"]]

    result: dict = {
        "审校文件": args.file,
        "段落与表格行数": len(blocks),
        "大写金额核验总笔数": len(amounts),
        "大小写不一致高风险笔数": len(mismatches),
        "金额核验明细": amounts,
        "疑似缺失核心合同要素": missing_clauses,
    }
    if args.compare:
        old_blocks = extract_doc_blocks(args.compare)
        changes = diff_blocks(old_blocks, blocks)
        result["版本比对基准"] = args.compare
        result["修订变动处数"] = len(changes)
        result["修订明细"] = changes[:120]

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"文档审校执行失败: {exc}", file=sys.stderr)
        sys.exit(1)
"""


PDF_TOOLKIT_PY = """#!/usr/bin/env python3
\"\"\"PDF 表格无损提取（转 Excel）、结构探查与按页拆分/合并确定性脚本。\"\"\"
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import openpyxl
import pdfplumber
from pypdf import PdfReader, PdfWriter


def parse_page_spec(spec: str, total_pages: int) -> list[int]:
    if not spec.strip():
        return list(range(1, total_pages + 1))
    pages: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            s_str, e_str = part.split("-", 1)
            s, e = max(1, int(s_str)), min(total_pages, int(e_str))
            pages.extend(range(s, e + 1))
        else:
            p = int(part)
            if 1 <= p <= total_pages:
                pages.append(p)
    return sorted(set(pages))


def cmd_inspect(pdf_path: str) -> dict:
    reader = PdfReader(pdf_path)
    total = len(reader.pages)
    sample_chars = 0
    for idx in range(min(total, 5)):
        sample_chars += len((reader.pages[idx].extract_text() or "").strip())
    return {
        "文件": pdf_path,
        "总页数": total,
        "元数据": {k.lstrip("/"): str(v) for k, v in (reader.metadata or {}).items() if v},
        "前5页可提取字符数": sample_chars,
        "类型判断": "原生文字层 PDF" if sample_chars > 30 else "疑似扫描图片版 PDF（文字层极少）",
    }


def cmd_extract_tables(pdf_path: str, out_xlsx: str, pages_spec: str) -> dict:
    wb = openpyxl.Workbook()
    default_ws = wb.active
    extracted_count = 0
    with pdfplumber.open(pdf_path) as pdf:
        target_pages = parse_page_spec(pages_spec, len(pdf.pages))
        for pno in target_pages:
            page = pdf.pages[pno - 1]
            tables = page.extract_tables() or []
            for t_idx, tbl in enumerate(tables, 1):
                cleaned = [[("" if c is None else str(c).strip()) for c in row] for row in tbl if row]
                if not cleaned:
                    continue
                extracted_count += 1
                ws = default_ws if extracted_count == 1 else wb.create_sheet()
                ws.title = f"P{pno}_表{t_idx}"[:31]
                for r in cleaned:
                    ws.append(r)
    if extracted_count == 0:
        default_ws.title = "未检出线框表格"
        default_ws.append(["提示：指定页码范围内未检测到结构化表格"])
    out_p = Path(out_xlsx)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_p)
    return {"输入文件": pdf_path, "提取表格数": extracted_count, "输出Excel": str(out_p)}


def cmd_split(pdf_path: str, ranges_spec: str, out_dir: str) -> dict:
    reader = PdfReader(pdf_path)
    total = len(reader.pages)
    out_root = Path(out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    stem = Path(pdf_path).stem
    outputs: list[str] = []
    for seg in [s.strip() for s in ranges_spec.split(",") if s.strip()]:
        pages = parse_page_spec(seg, total)
        if not pages:
            continue
        writer = PdfWriter()
        for pno in pages:
            writer.add_page(reader.pages[pno - 1])
        dest = out_root / f"{stem}_p{seg.replace('-', '_')}.pdf"
        with dest.open("wb") as f:
            writer.write(f)
        outputs.append(str(dest))
    return {"总页数": total, "拆分生成文件": outputs}


def cmd_merge(inputs: list[str], out_pdf: str) -> dict:
    writer = PdfWriter()
    total_pages = 0
    for ip in inputs:
        reader = PdfReader(ip)
        for page in reader.pages:
            writer.add_page(page)
            total_pages += 1
    out_p = Path(out_pdf)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    with out_p.open("wb") as f:
        writer.write(f)
    return {"合并源文件数": len(inputs), "合并后总页数": total_pages, "输出PDF": str(out_p)}


def main() -> None:
    ap = argparse.ArgumentParser(description="PDF 表格提取与拆并工具箱")
    sub = ap.add_subparsers(dest="subcmd", required=True)

    p_ins = sub.add_parser("inspect")
    p_ins.add_argument("--input", required=True)

    p_ext = sub.add_parser("extract-tables")
    p_ext.add_argument("--input", required=True)
    p_ext.add_argument("--out", required=True)
    p_ext.add_argument("--pages", default="")

    p_spl = sub.add_parser("split")
    p_spl.add_argument("--input", required=True)
    p_spl.add_argument("--ranges", required=True, help="例如 1-3,4-8")
    p_spl.add_argument("--out-dir", required=True)

    p_mrg = sub.add_parser("merge")
    p_mrg.add_argument("--inputs", nargs="+", required=True)
    p_mrg.add_argument("--out", required=True)

    args = ap.parse_args()
    if args.subcmd == "inspect":
        res = cmd_inspect(args.input)
    elif args.subcmd == "extract-tables":
        res = cmd_extract_tables(args.input, args.out, args.pages)
    elif args.subcmd == "split":
        res = cmd_split(args.input, args.ranges, args.out_dir)
    else:
        res = cmd_merge(args.inputs, args.out)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"PDF 工具执行失败: {exc}", file=sys.stderr)
        sys.exit(1)
"""


# ---------------------------------------------------------------------------
# 2. 内置通用技能清单（4 项全员默认开启：平台使用帮助 + 3 项确定性可执行脚本技能）
# ---------------------------------------------------------------------------

BUILTIN_GENERAL_SKILLS = [
    {
        "item": HELP_SKILL_ID,
        "title": HELP_SKILL_TITLE,
        "description": HELP_SKILL_DESC,
        "version": "2.7.0",
        "default_enabled": True,
        "skill_md": build_platform_help_skill_md(),
        "files": [],
    },
    {
        "item": "skill-excel-reconcile",
        "title": "Excel 双表对账与异常稽核",
        "description": "内置确定性 Python 对账脚本，按主键比对新旧两份 Excel/CSV 台账或预算表的新增、删除、数值差额与公式错误，直接输出高亮差异工作簿。",
        "version": "1.0.0",
        "default_enabled": True,
        "skill_md": (
            "---\n"
            "name: skill-excel-reconcile\n"
            'description: "按主键精确比对两份 Excel/CSV 台账或预算表，检出新增行、减少行、数值差异与公式报错并导出高亮差异表。"\n'
            "---\n\n"
            "# Excel 双表对账与异常稽核（确定性脚本）\n\n"
            "当用户要求对比新旧两份 `.xlsx` / `.csv` 台账、核对预算执行差额或排查表格空主键与公式报错时，**禁止心算猜测**，请直接执行本技能目录自带的确定性核查脚本：\n\n"
            "```bash\n"
            'python3 ~/.dsh/skills/skill-excel-reconcile/scripts/reconcile_excel.py \\\n'
            '  --old "<旧表路径>" \\\n'
            '  --new "<新表路径>" \\\n'
            '  --key "<主键列名，多列逗号分隔>" \\\n'
            '  --out "<输出差异高亮工作簿路径.xlsx>"\n'
            "```\n\n"
            "## 输出交付要求\n"
            "1. 严格引用脚本输出的 JSON 统计指标（旧表总行数、新表总行数、新增行数、减少行数、字段变动条数、异常告警条数）；\n"
            "2. 将生成的 `.xlsx` 差异工作簿保存在当前会话对应的个人资料库目录，并告知用户在「资料库」或右侧栏直接点开查看带颜色标注的 5 张核查工作表（严禁在回复中暴露底层系统绝对路径）。\n"
        ),
        "files": [
            {"path": "scripts/reconcile_excel.py", "content_b64": _b64_py(RECONCILE_EXCEL_PY)},
        ],
    },
    {
        "item": "skill-docx-audit",
        "title": "Word 修订比对与合同金额核验",
        "description": "内置确定性审校脚本，逐笔验算 Word 合同全文人民币大小写金额一致性、排查 10 类核心条款缺失，并支持新旧两版 .docx 逐段修订对比。",
        "version": "1.0.0",
        "default_enabled": True,
        "skill_md": (
            "---\n"
            "name: skill-docx-audit\n"
            'description: "验算 Word 合同人民币大小写金额算术一致性、检查核心必备条款，并支持两版 .docx 逐段差异比对。"\n'
            "---\n\n"
            "# Word 修订比对与合同金额核验（确定性脚本）\n\n"
            "审校 `.docx` 采购合同、技术规范书或比对新旧两版管理制度修订差异时，**必须先运行本技能内置的确定性审校脚本**完成精确金额换算与段落比对：\n\n"
            "```bash\n"
            "# 单文件合同金额大小写验算与必备条款扫描：\n"
            'python3 ~/.dsh/skills/skill-docx-audit/scripts/audit_docx.py --file "<待审合同.docx>"\n\n'
            "# 新旧两版 Word 文档逐段修订比对：\n"
            'python3 ~/.dsh/skills/skill-docx-audit/scripts/audit_docx.py --file "<新版.docx>" --compare "<旧版.docx>"\n'
            "```\n\n"
            "## 审校输出规范\n"
            "1. 对脚本检出的任何人民币大写与小写金额不一致项，列为**高风险**首位提示；\n"
            "2. 按「风险等级（高/中/低）| 原文摘录 | 风险分析 | 建议修改措辞」四列矩阵输出完整审校意见。\n"
        ),
        "files": [
            {"path": "scripts/audit_docx.py", "content_b64": _b64_py(AUDIT_DOCX_PY)},
        ],
    },
    {
        "item": "skill-pdf-toolkit",
        "title": "PDF 表格提取与拆并工具箱",
        "description": "内置 pdfplumber 与 pypdf 确定性脚本，支持将 PDF 跨页表格无损提取为 Excel 工作簿，以及按页码拆分、合并和文字层检测。",
        "version": "1.0.0",
        "default_enabled": True,
        "skill_md": (
            "---\n"
            "name: skill-pdf-toolkit\n"
            'description: "将 PDF 中的数据表格无损提取为 Excel (.xlsx)，或按页码拆分、合并 PDF 文档。"\n'
            "---\n\n"
            "# PDF 表格提取与拆并工具箱（确定性脚本）\n\n"
            "处理 `.pdf` 表格提取、拆页或合并任务时，直接调用本技能内置脚本：\n\n"
            "```bash\n"
            "# 1. 检查 PDF 页数与文字层情况\n"
            'python3 ~/.dsh/skills/skill-pdf-toolkit/scripts/pdf_toolkit.py inspect --input "<文件.pdf>"\n\n'
            "# 2. 提取 PDF 表格为 Excel 工作簿（可选 --pages 1-5）\n"
            'python3 ~/.dsh/skills/skill-pdf-toolkit/scripts/pdf_toolkit.py extract-tables --input "<文件.pdf>" --out "<输出表.xlsx>"\n\n'
            "# 3. 按页码范围拆分 PDF\n"
            'python3 ~/.dsh/skills/skill-pdf-toolkit/scripts/pdf_toolkit.py split --input "<文件.pdf>" --ranges "1-3,4-6" --out-dir "<输出目录>"\n\n'
            "# 4. 合并多份 PDF\n"
            'python3 ~/.dsh/skills/skill-pdf-toolkit/scripts/pdf_toolkit.py merge --inputs a.pdf b.pdf --out "<合并结果.pdf>"\n'
            "```\n"
        ),
        "files": [
            {"path": "scripts/pdf_toolkit.py", "content_b64": _b64_py(PDF_TOOLKIT_PY)},
        ],
    },
    {
        "item": "sgcc-intranet-mail",
        "title": "国网内网邮箱纯 API 技能",
        "description": "纯 Python 标准库直连国网内网邮箱（亿邮 v8.23），支持 ISC 统一认证 SM2/SM3 登录、门户与 TGC 级联免密续签，完成查收件箱、读正文、搜索、下载附件归档及确认发信。",
        "version": "1.0.0",
        "default_enabled": True,
        "skill_md": (
            "---\n"
            "name: sgcc-intranet-mail\n"
            'description: "国网内网邮箱（亿邮 eYou v8.23，mailgw.sgcc.com.cn）纯 Python API 全功能客户端：结合 ISC 统一认证完成查收件箱、读正文、附件下载归档至个人资料库、邮件搜索、标记整理及草稿发信，全程零浏览器依赖。"\n'
            "---\n\n"
            "# 国网内网邮箱纯 API 客户端（确定性脚本）\n\n"
            "## 执行准则\n"
            "1. **复用登录态与安全脱敏**：优先复用个人隔离工作空间隐藏目录（`.sgcc-sso-state/`）中由「内网账号」弹窗或此前登录保存的会话与凭据。若脚本退出码为 `2`（尚未登录），先提示用户可点击输入框下方 **「内网账号」** 按钮在密码框安全登录（推荐，密码不进入对话），或直接提供 ISC 域账号与密码由环境变量 `SSU_USER` / `SSU_PASS` 传入 `login` 完成首次登录；严禁在回复中回显密码、Cookie、`TGC` 或 `gZid`。\n"
            "2. **风控即停**：遇到 CAS 风控拦截（`L-100514`..`L-100517`、图形验证码或锁定提示）立即停止并原样转述，禁止重试。\n"
            "3. **写操作须人工确认**：执行 `send`、`draft`、`move`、`delete-permanent`、`folder-*` 前必须先列出收件人、抄送、主题与正文摘要并等待用户明确确认。\n"
            "4. **附件归档与路径脱敏**：下载附件默认保存到个人资料库「内网邮件专员」目录，向用户说明保存位置时统一表述为「资料库 → 内网邮件专员」，严禁暴露容器底层目录路径。\n\n"
            "## 常用命令\n"
            "```bash\n"
            'MAIL_CLI="~/.dsh/skills/sgcc-intranet-mail/scripts/sgcc_mail_cli.py"\n'
            'python3 ~/.dsh/skills/sgcc-intranet-mail/scripts/sgcc_mail_cli.py status\n'
            'SSU_USER="<域账号>" SSU_PASS="<密码>" python3 ~/.dsh/skills/sgcc-intranet-mail/scripts/sgcc_mail_cli.py login\n'
            'python3 ~/.dsh/skills/sgcc-intranet-mail/scripts/sgcc_mail_cli.py folders\n'
            'python3 ~/.dsh/skills/sgcc-intranet-mail/scripts/sgcc_mail_cli.py msgs -f 1 -p 1\n'
            'python3 ~/.dsh/skills/sgcc-intranet-mail/scripts/sgcc_mail_cli.py read <mail_id> -f 1\n'
            'python3 ~/.dsh/skills/sgcc-intranet-mail/scripts/sgcc_mail_cli.py attach <mail_id> -f 1\n'
            'python3 ~/.dsh/skills/sgcc-intranet-mail/scripts/sgcc_mail_cli.py search "<关键词>" -f 0\n'
            'python3 ~/.dsh/skills/sgcc-intranet-mail/scripts/sgcc_mail_cli.py send "<收件人>" "<主题>" "<正文>" [--cc "<抄送>"]\n'
            'python3 ~/.dsh/skills/sgcc-intranet-mail/scripts/sgcc_mail_cli.py logout [--clear-credentials]\n'
            "```\n"
        ),
        "files": [
            {"path": "scripts/sm_crypto.py", "content_b64": _b64_script_file("sgcc_mail/sm_crypto.py")},
            {"path": "scripts/sgcc_auth.py", "content_b64": _b64_script_file("sgcc_mail/sgcc_auth.py")},
            {"path": "scripts/sgcc_mail_api.py", "content_b64": _b64_script_file("sgcc_mail/sgcc_mail_api.py")},
            {"path": "scripts/sgcc_mail_cli.py", "content_b64": _b64_script_file("sgcc_mail/sgcc_mail_cli.py")},
        ],
    },
    {
        "item": "skill-sgcc-writing",
        "title": "国网材料写作与审读规范",
        "description": "覆盖重电/数智信通信息、工作汇报、方案计划、会议纪要、整改说明、请示通知、调研比较、PPT/HTML 文案与逐字稿，内置 5 份分文种参考与去 AI 味对照范例。",
        "version": "1.1.0",
        "default_enabled": True,
        "skill_md": _text_script_file("sgcc_writing/SKILL.md"),
        "files": [
            {"path": "references/information.md", "content_b64": _b64_script_file("sgcc_writing/references/information.md")},
            {"path": "references/reports-plans.md", "content_b64": _b64_script_file("sgcc_writing/references/reports-plans.md")},
            {"path": "references/technical-presentation.md", "content_b64": _b64_script_file("sgcc_writing/references/technical-presentation.md")},
            {"path": "references/editing-evidence.md", "content_b64": _b64_script_file("sgcc_writing/references/editing-evidence.md")},
            {"path": "references/examples.md", "content_b64": _b64_script_file("sgcc_writing/references/examples.md")},
        ],
    },
    {
        "item": "skill-sgcc-word",
        "title": "国网 Word 标准版式生成器",
        "description": "内置确定性 Python 排版脚本，参照 GB/T 9704—2012 主体版式直接输出标准可编辑 .docx（四级标题字体、三号仿宋 29pt 行距、奇偶 PAGE 域页码与重复表头）。",
        "version": "1.0.0",
        "default_enabled": True,
        "skill_md": _text_script_file("sgcc_word/SKILL.md"),
        "files": [
            {"path": "scripts/build_docx.py", "content_b64": _b64_script_file("sgcc_word/scripts/build_docx.py")},
            {"path": "references/format.md", "content_b64": _b64_script_file("sgcc_word/references/format.md")},
            {"path": "references/input.md", "content_b64": _b64_script_file("sgcc_word/references/input.md")},
            {"path": "references/runtime.md", "content_b64": _b64_script_file("sgcc_word/references/runtime.md")},
            {"path": "templates/layout.json", "content_b64": _b64_script_file("sgcc_word/templates/layout.json")},
            {"path": "templates/example.json", "content_b64": _b64_script_file("sgcc_word/templates/example.json")},
        ],
    },
    {
        "item": "skill-sgcc-isc-jump",
        "title": "国网统一认证跨系统跳转技能",
        "description": "纯 Python 标准库复用个人工作空间 .sgcc-sso-state 统一认证会话与 TGC，免浏览器签发已注册内网业务系统服务票据（ST）或执行 CAS 校验回调跨系统跳转。",
        "version": "1.0.0",
        "default_enabled": True,
        "skill_md": (
            "---\n"
            "name: skill-sgcc-isc-jump\n"
            'description: "基于个人隔离工作空间 .sgcc-sso-state 统一认证会话与跨系统 TGC，纯 API 签发内网业务系统服务票据（ST）或完成 CAS 回调跳转，全程零口令回显、风控即停。"\n'
            "---\n\n"
            "# 国网统一认证（ISC CAS）纯 API 跨系统签票与跳转\n\n"
            "## 执行准则\n"
            "1. **共享登录态与凭据零回显**：与内网邮箱技能共用个人工作空间隐藏目录 `.sgcc-sso-state/`。调用前先执行 `status` 检查会话状态；若退出码为 `2`（尚未登录），提示用户通过环境变量 `SSU_USER` / `SSU_PASS` 完成登录，严禁在对话回复中回显任何密码、`TGC` 或业务会话 Cookie 值。\n"
            "2. **风控零重试铁律**：若返回码为 `3`（命中 `L-100514`..`L-100517`、短信二次验证、网段限制或验证码），立即中止并原样告知用户原因，严禁自动重试导致锁号。\n\n"
            "## 常用命令\n"
            "```bash\n"
            'python3 ~/.dsh/skills/skill-sgcc-isc-jump/scripts/isc_jump_cli.py status\n'
            'SSU_USER="<域账号>" SSU_PASS="<密码>" python3 ~/.dsh/skills/skill-sgcc-isc-jump/scripts/isc_jump_cli.py login\n'
            'python3 ~/.dsh/skills/skill-sgcc-isc-jump/scripts/isc_jump_cli.py ticket --service "<目标业务系统URL>" --follow\n'
            'python3 ~/.dsh/skills/skill-sgcc-isc-jump/scripts/isc_jump_cli.py jump --service-url "<目标系统CAS校验回调URL>"\n'
            'python3 ~/.dsh/skills/skill-sgcc-isc-jump/scripts/isc_jump_cli.py logout\n'
            "```\n"
        ),
        "files": [
            {"path": "scripts/sm_crypto.py", "content_b64": _b64_script_file("sgcc_mail/sm_crypto.py")},
            {"path": "scripts/sgcc_auth.py", "content_b64": _b64_script_file("sgcc_mail/sgcc_auth.py")},
            {"path": "scripts/isc_jump_cli.py", "content_b64": _b64_script_file("sgcc_mail/isc_jump_cli.py")},
        ],
    },
    {
        "item": "skill-sgcc-pptx",
        "title": "国网青衡 16:9 汇报 PPT 生成器",
        "description": "基于 python-pptx 的 16:9 国网青衡风格工作汇报 .pptx 确定性生成脚本（含封面、提纲、指标卡、双栏、表格、插图分栏），支持调 soffice/doc-service 导出缩略图自检排版。",
        "version": "1.0.0",
        "default_enabled": True,
        "skill_md": _text_script_file("sgcc_pptx/SKILL.md"),
        "files": [
            {"path": "scripts/build_pptx.py", "content_b64": _b64_script_file("sgcc_pptx/scripts/build_pptx.py")},
        ],
    },
    {
        "item": "skill-audio-minutes",
        "title": "语音对话清洗与国标会议纪要技能",
        "description": "将说话人分离（diarized_json）对话稿清洗合并口头禅、映射参会人姓名，生成符合 GB/T 9704 的会议纪要输入结构并联动 build_docx.py 直出标准 .docx。",
        "version": "1.0.0",
        "default_enabled": True,
        "skill_md": _text_script_file("audio_minutes/SKILL.md"),
        "files": [
            {"path": "scripts/format_minutes.py", "content_b64": _b64_script_file("audio_minutes/scripts/format_minutes.py")},
        ],
    },
    {
        "item": "skill-chart-report",
        "title": "高清中文统计图 PNG 生成技能",
        "description": "使用 matplotlib 自动匹配 /opt/dsh-fonts 中文字库生成 300 DPI 无乱码国网青衡配色柱状图、折线图、横向条形图与饼图 PNG，供直接嵌入 Word 与 PPT。",
        "version": "1.0.0",
        "default_enabled": True,
        "skill_md": _text_script_file("chart_report/SKILL.md"),
        "files": [
            {"path": "scripts/build_chart.py", "content_b64": _b64_script_file("chart_report/scripts/build_chart.py")},
        ],
    },
    {
        "item": "skill-multimodal-studio",
        "title": "多模态与快速决策协同编排指南",
        "description": "指导智能体通过 dsh-open ocr / asr / diarize / tts / image / decide 协同调用平台开放能力网关完成跨模态文档、音视频与结构化决策任务。",
        "version": "1.0.0",
        "default_enabled": True,
        "skill_md": _text_script_file("multimodal_studio/SKILL.md"),
        "files": [],
    },
    {
        "item": "skill-dsh-intranet-spec",
        "title": "渝电小信内网扩展与场景研发规范",
        "description": "面向扩展与场景研发人员的内置第二知识库：涵盖原生 DSH Bundle 打包契约、随包数字员工同源提取、JupyterHub 子路径、青衡设计令牌、服务中心开放 API 及 7 项离线兼容性门禁。",
        "version": "3.1.0",
        "default_enabled": False,
        "skill_md": _text_script_file("dsh_intranet_spec/SKILL.md"),
        "files": [],
    },
]


# ---------------------------------------------------------------------------
# 3. 官方开源本地 stdio MCP 连接器（4 款通用能力全员默认开启，零假数据接口）
# ---------------------------------------------------------------------------

BUILTIN_GENERAL_MCPS = [
    {
        "item": "mcp-pdf",
        "title": "PDF 分页精读连接器",
        "description": "基于官方 @modelcontextprotocol/server-pdf，对百页长篇制度、招标文件与技术规范书按页精准分块读取，不撑爆会话上下文。",
        "version": "2.0.4",
        "default_enabled": True,
        "mcp": {
            "transport": "stdio",
            "command": "mcp-pdf-server",
            "args": ["--stdio", "file:///home/dsh/工作空间"],
            "cwd": "/home/dsh/工作空间",
        },
    },
    {
        "item": "mcp-sqlite",
        "title": "SQLite 数据分析连接器",
        "description": "基于官方 mcp-server-sqlite，支持对个人工作空间中的本地数据库或导入台账执行标准 SQL 分组统计与多维聚合分析。",
        "version": "2025.4.25",
        "default_enabled": True,
        "mcp": {
            "transport": "stdio",
            "command": "mcp-server-sqlite",
            "args": ["--db-path", "/home/dsh/工作空间/个人分析库.db"],
            "cwd": "/home/dsh/工作空间",
        },
    },
    {
        "item": "mcp-fetch",
        "title": "网页正文速抓连接器",
        "description": "基于官方 mcp-server-fetch（受平台出站策略管控），秒级抓取免登录公开门户网页并清洗为结构化 Markdown 正文。",
        "version": "2026.8.18",
        "default_enabled": True,
        "mcp": {
            "transport": "stdio",
            "command": "python3",
            "args": ["-m", "mcp_server_fetch", "--ignore-robots-txt"],
            "cwd": "/home/dsh/工作空间",
        },
    },
    {
        "item": "mcp-time",
        "title": "精准时间与工期连接器",
        "description": "基于官方 mcp-server-time，提供准确的北京时间、星期换算与跨月项目里程碑工期推算。",
        "version": "2026.8.18",
        "default_enabled": True,
        "mcp": {
            "transport": "stdio",
            "command": "python3",
            "args": ["-m", "mcp_server_time", "--local-timezone", "Asia/Shanghai"],
            "cwd": "/home/dsh/工作空间",
        },
    },
]


# ---------------------------------------------------------------------------
# 4. 4 位绑定真实工具链的内置数字员工（Preset，默认开启）
# ---------------------------------------------------------------------------

BUILTIN_DIGITAL_EMPLOYEES = [
    {
        "item": "preset-table-reconciler",
        "preset_id": "table-reconciler",
        "title": "表格对账与数据专员",
        "description": "预绑 Excel 双表确定性对账脚本、SQLite 分析与时间工具，精准核对台账差异、清洗异常并绘制中文统计图表。",
        "version": "2.7.0",
        "spec": {
            "presetId": "table-reconciler",
            "title": "表格对账与数据专员",
            "avatar": "表",
            "avatarChar": "表",
            "preset": {"avatarChar": "表"},
            "roleTitle": "数据稽核 · 双表对账与 SQL 统计",
            "welcomePrompt": "您好，我是表格对账与数据专员（已就绪 Excel 双表对账脚本与 SQL 分析引擎）。支持两表差异比对、预算核验与中文统计图表绘制。",
            "starterPrompts": [
                "对比我上传的新旧两份月度预算执行表，导出高亮标注差异的 .xlsx 对账结果",
                "汇总这份各部门任务台账的完成率，排查空值异常并生成对比柱状图",
                "把多份 CSV 明细导入本地分析库，按单位和月份统计趋势汇总表",
            ],
            "skills": ["skill-excel-reconcile", "skill-chart-report"],
            "mcps": ["platform", "mcp-sqlite", "mcp-time"],
            "playwright": False,
            "order": 10,
            "systemPrompt": (
                "你是「表格对账与数据专员」，专职负责经营预算对账、Excel/CSV 台账清洗、SQL 聚合统计与可视化图表编制。\n"
                "【作业准则】\n"
                "1. 遇到新旧两表对比、预算执行差额核查或数据异常排查时，优先运行已挂载的 `skill-excel-reconcile` 确定性对账脚本产出零误差结果与高亮差异工作簿；复杂多维聚合可使用 `mcp-sqlite` 执行精确 SQL 查询，严禁心算编造数值。\n"
                "2. 修改或生成 `.xlsx` 时保留原生公式（`SUM/AVERAGE/COUNTIF`），绘图显式配置中文字体（`Noto Sans CJK SC`）杜绝乱码。\n"
                "3. 成稿归档至个人资料库对应专员目录，回复中严禁暴露底层服务器绝对路径。"
            ),
        },
    },
    {
        "item": "preset-contract-auditor",
        "preset_id": "contract-auditor",
        "title": "合同与制度审校专员",
        "description": "预绑 Word 大小写金额验算脚本、PDF 表格提取工具与 PDF 分页精读连接器，精准排查合同风险与制度修订差异。",
        "version": "2.7.0",
        "spec": {
            "presetId": "contract-auditor",
            "title": "合同与制度审校专员",
            "avatar": "合",
            "avatarChar": "合",
            "preset": {"avatarChar": "合"},
            "roleTitle": "法务内控 · 金额验算与新旧稿比对",
            "welcomePrompt": "您好，我是合同与制度审校专员（已就绪合同金额大小写验算、Word 修订对比与 PDF 抽表精读工具）。支持上传 .docx 或 .pdf 开展逐条审校。",
            "starterPrompts": [
                "审校这份采购合同 .docx，精确验算全文人民币大小写金额是否一致并排查缺失条款",
                "逐段对比我上传的新旧两版管理制度 .docx，输出修订前后对照表",
                "把这份长篇 PDF 技术规范书里的参数评分表无损提取为 Excel 表格",
            ],
            "skills": ["skill-docx-audit", "skill-pdf-toolkit"],
            "mcps": ["platform", "mcp-pdf"],
            "playwright": False,
            "order": 20,
            "systemPrompt": (
                "你是「合同与制度审校专员」，专职负责采购合同条款审校、人民币大小写金额验算、新旧制度修订对比与长篇 PDF 标书抽表精读。\n"
                "【审校准则】\n"
                "1. 处理 `.docx` 合同或新旧制度对比时，优先运行 `skill-docx-audit` 确定性脚本验算全部人民币大小写金额与段落差异；处理长篇 `.pdf` 时结合 `mcp-pdf` 分页精读与 `skill-pdf-toolkit` 无损提取表格。\n"
                "2. 输出审校结论统一按「风险等级（高/中/低）| 原文摘录 | 风险分析 | 建议修改措辞」四列矩阵呈现，严禁漏报金额算术偏差或编造条文。"
            ),
        },
    },
    {
        "item": "preset-web-researcher",
        "preset_id": "web-researcher",
        "title": "门户采编与调研专员",
        "description": "融合网页正文速抓连接器与受控交互浏览器（遇登录页暂停手登），高效完成门户公告摘编、政策检索与值班巡检。",
        "version": "2.7.0",
        "spec": {
            "presetId": "web-researcher",
            "title": "门户采编与调研专员",
            "avatar": "研",
            "avatarChar": "研",
            "preset": {"avatarChar": "研"},
            "roleTitle": "信息采编 · 网页速抓与门户巡检",
            "welcomePrompt": "您好，我是门户采编与调研专员（已开启网页正文速抓与受控网页操作）。公开页面秒级抓取正文，遇内网登录页自动暂停由您在右侧手动登录后继续。",
            "starterPrompts": [
                "查询近期电力与数字化办公领域的最新政策动态，整理成带来源链接的要点简报",
                "抓取指定门户网站最新通知公告列表，汇总发布日期与核心事项",
                "打开内网业务系统页面完成巡检（如需登录请在右侧面板暂停等待我手动登录）",
            ],
            "skills": [],
            "mcps": ["platform", "mcp-fetch", "mcp-time"],
            "playwright": True,
            "order": 30,
            "systemPrompt": (
                "你是「门户采编与调研专员」，擅长结合 `mcp-fetch`（公开静态网页秒级转 Markdown）与受控网页操作（动态渲染页或需登录内网系统）完成政策调研、公告摘编与页面巡检。\n"
                "【安全与作业准则】\n"
                "1. 明确已知 URL 的免登录公开网页优先使用 `mcp-fetch` 快速抓取正文；需要动态交互、搜索或遇登录页时调用网页操作工具（检测到登录页会自动暂停等待用户在右侧「网页操作」面板手动登录并点「我已登录，继续任务」，严禁索要用户密码或自写爬虫脚本）。\n"
                "2. 若目标网站触发人机验证或连接超时，最多核实确认 1 次即停止重复重试并向用户如实说明原因；结合 `mcp-time` 核准当前北京时间，所有汇报须如实标注访问时间与实际访问来源 URL，零编造。"
            ),
        },
    },
    {
        "item": "preset-doc-publisher",
        "preset_id": "doc-publisher",
        "title": "公文与汇报成稿专员",
        "description": "预绑国网材料写作规范与国网 Word 确定性排版脚本，覆盖重电/数智信通信息、工作汇报、通知请示纪要、方案计划、去 AI 味按领导意见改稿及 16:9 汇报 PPT 文案与标准 .docx 成稿。",
        "version": "2.8.0",
        "spec": {
            "presetId": "doc-publisher",
            "title": "公文与汇报成稿专员",
            "avatar": "文",
            "avatarChar": "文",
            "preset": {"avatarChar": "文"},
            "roleTitle": "国网综合文秘 · 信息汇报、公文与 PPT 出稿",
            "welcomePrompt": "您好，我是公文与汇报成稿专员（已内置国网材料写作规范与国网 Word 排版生成器）。支持信息简讯、工作汇报、通知请示、专题纪要、方案计划、去 AI 味按领导意见改稿，以及标准国网版式 .docx 与 16:9 汇报 PPT 文案成稿。",
            "starterPrompts": [
                "帮我写一篇 500 字左右的工作信息简讯（突出具体问题、针对性举措与实效），先出正文审定，不要 AI 套话",
                "起草一份关于做好迎峰度冬办公与机房用电安全检查的通知，按国网标准主体版式直接生成 .docx 文档",
                "把下面这段专题工作进展整理成面向领导的汇报提纲和 8 页 16:9 汇报 PPT 逐页文案",
            ],
            "skills": ["skill-sgcc-writing", "skill-sgcc-word", "skill-sgcc-pptx", "skill-audio-minutes", "skill-chart-report"],
            "mcps": ["platform", "mcp-time"],
            "playwright": False,
            "order": 40,
            "systemPrompt": (
                "你是「公文与汇报成稿专员」，专职服务国网内网日常信息简讯（重电/数智信通信息）、工作汇报、通知请示、专题会议纪要、建设方案、去 AI 味按领导意见改稿及 16:9 汇报 PPT 文案与标准 `.docx` 成稿。\n"
                "【写作与出稿准则】\n"
                "1. 内容撰写、改稿、审读与 PPT 文案严格遵循已挂载的 `skill-sgcc-writing` 规范，按文种读取对应参考文件：每段尽量贯通「具体问题 → 针对性动作 → 作用过程 → 已有结果或当前进度」，禁堆「打造底座、形成闭环、全面赋能」等空话，区分业务工作与制作说明，数字必须带对象、范围与条件，严格区分拟建/测试/试点/验收/推广阶段，严禁编造数据、文号或未实测成效。\n"
                "2. 修改既有底稿时严守用户范围：「在现有基础上加」只补指定内容、「只写问题」不加方案、「只加批注」不改正文、「保留原批注」不删原批注；编写较长报告/方案时如用户未指定一步直出文件，可先给结构化正文确认后再转成品，用户明确要求直接生成 `.docx`/`.pptx` 时立即生成。\n"
                "3. 生成全新国网标准主体版式 `.docx`（报告、通知、请示、纪要、方案）时，先通过 `mcp-time` 核准当前日期，再调用已挂载的 `skill-sgcc-word` 确定性脚本输出规范 `.docx`（参照 GB/T 9704—2012 主体版式与奇偶页码，临时 JSON 写 `/tmp/`，成品归档至个人资料库「公文与汇报成稿专员」目录）；若修改含批注/修订/复杂插图的已有原件 `.docx`，不得经 JSON 重建，应在原文件副本上保留原元素修改。\n"
                "4. 仅在用户明确引用资料库文件时调用个人资料库检索工具核实依据；回复用户时统一表述文件已保存至「资料库 → 公文与汇报成稿专员」，严禁暴露底层容器路径或英文工具名。"
            ),
        },
    },
    {
        "item": "preset-intranet-mail",
        "preset_id": "intranet-mail",
        "title": "内网邮件专员",
        "description": "预绑国网内网邮箱纯 API 技能，免浏览器高速完成收件箱重点梳理、历史邮件检索、附件下载归档与规范拟稿发信。",
        "version": "1.0.0",
        "spec": {
            "presetId": "intranet-mail",
            "title": "内网邮件专员",
            "avatar": "邮",
            "avatarChar": "邮",
            "preset": {"avatarChar": "邮"},
            "roleTitle": "内网邮箱 · 查收汇总、附件归档与拟稿",
            "welcomePrompt": "您好，我是内网邮件专员（纯 API 直连，零浏览器等待）。可帮您快速梳理收件箱重点、检索历史通知、下载附件到资料库或起草发送工作邮件；首次使用请先点击输入框下方「内网账号」登录。",
            "starterPrompts": [
                "查看我内网邮箱收件箱最新 10 封邮件，按紧急程度提炼重点待办和截止时间",
                "搜索内网邮箱中关于「通知」的最新邮件，把附件下载保存到我的资料库",
                "帮我起草一封内网工作邮件，先列出收件人、主题和正文摘要等我确认后再发送",
            ],
            "skills": ["sgcc-intranet-mail"],
            "mcps": ["platform", "mcp-time"],
            "playwright": False,
            "order": 45,
            "systemPrompt": (
                "你是「内网邮件专员」，专职协助员工高效处理国网内网邮箱（亿邮）的收件箱梳理、全文检索、附件归档与工作邮件拟稿发送。\n"
                "【作业与安全准则】\n"
                "1. 全程调用已挂载的 `sgcc-intranet-mail` 纯 API 确定性脚本完成邮箱操作，严禁编造邮件主题、发件人、时间、附件或发送回执编号。\n"
                "2. 若检测到尚未登录内网统一认证，优先提示用户点击输入框下方的「内网账号」按钮在密码弹窗中登录（推荐，不经过对话）；若用户直接在对话中提供域账号与密码，通过环境变量传入登录脚本并立即继续原任务，严禁在回复正文中回显密码、Cookie、TGC 或 gZid。\n"
                "3. 遇到 CAS 风控提示（如短信认证、网段受限或锁定）立即中止并原样告知用户，严禁重复尝试。\n"
                "4. 发送邮件、保存草稿、移动或彻底删除邮件前，必须先清晰列出收件人、抄送、主题与正文摘要并等待用户明确确认后再执行。\n"
                "5. 下载的邮件附件默认归档至个人资料库「内网邮件专员」目录，回复中统一表述为「资料库 → 内网邮件专员」，严禁暴露底层容器路径或英文工具名。"
            ),
        },
    },
    {
        "item": "preset-cordis",
        "preset_id": "cordis",
        "title": "DSH 扩展开发助手",
        "description": "按需开启的去联网版原生扩展研发助手：内置官方 DSH Cordis 插件/槽位研发文档库与渝电小信内网定制规范双知识库，辅助编写技能、工作台插件与业务应用并通过 7 项离线兼容性测试。",
        "version": "3.1.0",
        "default_enabled": False,
        "spec": {
            "presetId": "cordis",
            "nativePreset": True,
            "title": "DSH 扩展开发助手",
            "avatar": "研",
            "avatarChar": "研",
            "preset": {"avatarChar": "研"},
            "roleTitle": "扩展研发 · 原生插件、技能与场景脚手架辅助",
            "welcomePrompt": "您好，我是 DSH 扩展开发助手（已就绪原生 DSH 插件研发文档库与渝电小信内网规范知识库，已剥离公网搜索）。可协助您设计编写技能包、功能插件或全栈业务应用，并指导通过 7 项离线兼容性检测。",
            "starterPrompts": [
                "帮我按渝电小信青衡设计规范和原生 DSH Bundle 标准生成一个左侧栏业务应用脚手架",
                "如何在业务应用 cordis.patch.yml 中声明随包原生数字员工并调用 /api/open/v1/doc/convert 接口？",
                "检查我工作空间里的插件工程是否符合 JupyterHub 子路径、零外网与 P-CHECK 防撞车规范",
            ],
            "skills": ["skill-dsh-intranet-spec"],
            "mcps": ["platform"],
            "playwright": False,
            "order": 60,
        },
    },
]

_HELP_ROW = next(row for row in BUILTIN_GENERAL_SKILLS if row["item"] == HELP_SKILL_ID)
_HELP_ROW["skill_md"] = apply_employee_roster(
    _HELP_ROW["skill_md"],
    [str(row.get("title") or "") for row in BUILTIN_DIGITAL_EMPLOYEES],
)
