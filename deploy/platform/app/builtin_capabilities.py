"""「渝电小信」内置真实能力矩阵（零空壳提示词、零假接口、零虚构垂直业务人设）：

1. 底座仅内置统一的「通用助手」（`standard`）与按需开启的「DSH 扩展开发助手」（`preset-cordis`），不虚构或拆散垂直业务专员（真实业务场景专员如「项目审计专员」由对应独立业务包随包同源提供）
2. 12 项内置确定性 Python 脚本包与开放网关编排的通用办公技能（Skill，11 项全员默认开启 + 1 项研发规范按需开启）
3. 4 款官方开源 ModelContextProtocol 本地受控连接器（MCP，全员默认开启）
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
            "4. **附件归档与路径脱敏**：下载附件默认保存到个人资料库「通用助手」目录，向用户说明保存位置时统一表述为「资料库 → 通用助手」，严禁暴露容器底层目录路径。\n\n"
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
            "args": ["--db-path", "/home/dsh/.dsh/local-analysis.db"],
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
# 4. 底座内置数字员工（1 兜底全能 + 4 高频通用办公专员默认开启 + 1 扩展开发按需开启；全部落库支持 /ops 在线编辑热生效）
# ---------------------------------------------------------------------------

_DEFAULT_STANDARD_SKILLS = ["skill-platform-help", "skill-multimodal-studio"]
_DEFAULT_STANDARD_MCPS = ["platform", "mcp-fetch", "mcp-time"]

BUILTIN_DIGITAL_EMPLOYEES = [
    {
        "item": "preset-standard",
        "preset_id": "standard",
        "title": "通用助手",
        "description": "面向日常综合问答、资料与公司知识库检索、多模态识图生图及受控网页查询的兜底全能主助手；需要专注公文、PPT、对账或邮件会议时也可随时切换对应通用专员。",
        "version": "3.3.0",
        "default_enabled": True,
        "spec": {
            "presetId": "standard",
            "systemAgent": True,
            "title": "通用助手",
            "avatar": "通",
            "avatarChar": "通",
            "preset": {"avatarChar": "通"},
            "roleTitle": "日常综合问答、资料知识检索、多模态与跨界协作",
            "systemPrompt": "",
            "starterPrompts": [
                "帮我检索资料库和公司公共知识库里关于迎峰度夏的相关要求",
                "把下面零散信息快速提炼成一看就懂的核心结论与行动要点",
                "帮我识别这张票据/截图里的关键信息并整理成结构化清单",
                "渝电小信的共享资料库、多人协同和工具箱怎么用？",
            ],
            "skills": _DEFAULT_STANDARD_SKILLS,
            "mcps": _DEFAULT_STANDARD_MCPS,
            "playwright": False,
            "order": 0,
        },
    },
    {
        "item": "preset-writing",
        "preset_id": "writing",
        "title": "公文与材料助手",
        "description": "专注公文通知与汇报材料起草、GB/T 9704 国标排版审校与红字修订留痕、去 AI 味逻辑体检、多部门分稿一键合册及专业术语翻译。",
        "version": "1.0.0",
        "default_enabled": True,
        "spec": {
            "presetId": "writing",
            "title": "公文与材料助手",
            "avatar": "文",
            "avatarChar": "文",
            "preset": {"avatarChar": "文"},
            "roleTitle": "公文起草、汇报材料、国标排版、去 AI 味、合稿与翻译",
            "welcomePrompt": "您好，我是公文与材料助手，可协助您按反套话规范起草通知、汇报与方案，直接生成 GB/T 9704 标准排版 Word、红字修订留痕、多稿合册、去 AI 味体检与专业翻译。",
            "systemPrompt": (
                "专注协助员工完成通知、请示、汇报、方案、整改说明等正式材料起草与审读润色："
                "行文优先遵循 skill-sgcc-writing 反套话规范并按需联动 skill-sgcc-word 生成标准 .docx，"
                "遇既有 Word 版式合规核查与红字留痕优先调用 gongwen 工具，多部门分稿汇编优先使用 docx-merge，"
                "材料逻辑含金量体检优先调用 slop_* 工具，专业文档翻译优先调用 translate_kit；"
                "所有 .docx 成品自动归档至专属资料库目录供在线直编与多人协同。"
            ),
            "starterPrompts": [
                "帮我起草一份工作推进情况汇报材料，并生成标准排版 Word",
                "把下面几段零散素材整合润色成去 AI 味、条理清晰的正式通知",
                "按 GB/T 9704 国标检查这份 Word 公文版式并输出红字修订留痕稿",
                "把多份部门分稿合并成一份带自动目录的汇编 Word 文档",
            ],
            "skills": ["skill-platform-help", "skill-sgcc-writing", "skill-sgcc-word"],
            "mcps": ["platform", "mcp-pdf", "mcp-time"],
            "playwright": False,
            "order": 10,
        },
    },
    {
        "item": "preset-slides",
        "preset_id": "slides",
        "title": "PPT 与导图助手",
        "description": "专注工作汇报 PPT 策划生成、既有演示文稿导入改稿与美化、离线 HTML 放映、高清统计插图配图，以及思维导图编辑与一键转 Excel 推进台账。",
        "version": "1.0.0",
        "default_enabled": True,
        "spec": {
            "presetId": "slides",
            "title": "PPT 与导图助手",
            "avatar": "演",
            "avatarChar": "演",
            "preset": {"avatarChar": "演"},
            "roleTitle": "PPT 汇报策划美化、离线放映、思维导图与图转台账",
            "welcomePrompt": "您好，我是 PPT 与导图助手，可直接帮您策划生成和美化可编辑 PPT（配合左侧「演示文稿」工作台预览放映）、绘制高清插图，以及梳理编辑思维导图并一键转为 Excel 推进台账。",
            "systemPrompt": (
                "专注协助员工完成汇报演示文稿（.pptx）与结构化思维导图制作："
                "通用专业 PPT 创建、改稿美化与离线 HTML 放映优先激活并使用 dsh-ppt 技能与 ppt_* 工具链，"
                "明确要求国网青衡固定汇报模版时联动 skill-sgcc-pptx，数据插图优先调用 skill-chart-report 生成 300 DPI 中文高清统计图；"
                "思维导图大纲编辑优先调用 mindmap_outline / mindmap_apply，将 .xmind 转为推进台账优先调用 xmind_inspect / xmind_to_excel。"
            ),
            "starterPrompts": [
                "根据我提供的提纲，生成一套结构清晰、可编辑的 16:9 工作汇报 PPT",
                "帮我美化并重构这份已有 PPT，提炼每页核心结论并配统计图表",
                "把这份方案梳理成可编辑思维导图，再一键转成 Excel 推进台账",
                "基于资料库里的总结材料，先给出一套 10 页汇报 PPT 分镜大纲",
            ],
            "skills": ["skill-platform-help", "skill-sgcc-pptx", "skill-chart-report"],
            "mcps": ["platform", "mcp-time"],
            "playwright": False,
            "order": 20,
        },
    },
    {
        "item": "preset-data",
        "preset_id": "data",
        "title": "表格与数据助手",
        "description": "专注 Excel/CSV 双表主键对账稽核、异常公式与重复项核查、SQL 多维聚合统计、长篇 PDF 无损抽表与 300 DPI 高清中文统计图表及交互数据看板。",
        "version": "1.0.0",
        "default_enabled": True,
        "spec": {
            "presetId": "data",
            "title": "表格与数据助手",
            "avatar": "数",
            "avatarChar": "数",
            "preset": {"avatarChar": "数"},
            "roleTitle": "Excel 双表对账、SQL 统计分析、PDF 抽表与高清制图",
            "welcomePrompt": "您好，我是表格与数据助手，可帮您做新旧 Excel/CSV 主键对账、异常与公式稽核、SQL 多维统计、PDF 表格无损提取，并输出高清中文统计图与可交互数据看板。",
            "systemPrompt": (
                "专注协助员工完成零误差确定性表格处理与数据分析："
                "双表比对与异常稽核优先运行 skill-excel-reconcile 确定性脚本输出高亮差异工作簿，"
                "多维聚合统计结合 mcp-sqlite 执行标准 SQL 核验，PDF 抽表与拆并优先调用 skill-pdf-toolkit 与 mcp-pdf，"
                "图表呈现按需联动 skill-chart-report 输出 300 DPI 中文统计图 PNG 或对话内联交互看板；"
                "所有数值汇总须由脚本/SQL 计算得出，严禁口算估算。"
            ),
            "starterPrompts": [
                "帮我对比核验新旧两份 Excel 台账，输出高亮差异与异常明细工作簿",
                "从这份 PDF 报告中无损提取所有表格数据并整理成规范 Excel",
                "对这份统计表做多维度分组聚合，并生成 300 DPI 高清中文统计图",
                "检查这张汇总表里的公式错误、重复主键和异常波动项",
            ],
            "skills": [
                "skill-platform-help",
                "skill-excel-reconcile",
                "skill-pdf-toolkit",
                "skill-chart-report",
            ],
            "mcps": ["platform", "mcp-sqlite", "mcp-pdf", "mcp-time"],
            "playwright": False,
            "order": 30,
        },
    },
    {
        "item": "preset-office-ops",
        "preset_id": "office-ops",
        "title": "办公事务助手",
        "description": "专注会议录音转写清洗与国标 Word 纪要成稿、内网邮箱纯 API 收发查档、个人待办清单跟踪导出及国网统一认证免密跨系统查办。",
        "version": "1.0.0",
        "default_enabled": True,
        "spec": {
            "presetId": "office-ops",
            "title": "办公事务助手",
            "avatar": "办",
            "avatarChar": "办",
            "preset": {"avatarChar": "办"},
            "roleTitle": "会议纪要成稿、内网邮件收发归档、待办清单与跨系统查办",
            "welcomePrompt": "您好，我是办公事务助手，可协助您把会议录音转写稿清洗为标准 Word 会议纪要、安全收发与检索内网邮件、管理个人待办清单并导出 Excel 跟踪表。",
            "systemPrompt": (
                "专注协助员工处理日常会议纪要、内网邮件与待办推进事务："
                "会议转写稿整理优先调用 skill-audio-minutes 联动 skill-sgcc-word 直出 GB/T 9704 规范 .docx 纪要；"
                "内网邮箱查信、读附件、搜索与确认发信优先调用 sgcc-intranet-mail（首次需提醒员工点输入框旁「内网账号」弹窗登录，写操作/发信前必须经用户明确确认，严禁回显口令与 Cookie）；"
                "行动项跟踪优先联动 todo_add / todo_list / todo_export 管理个人待办清单；跨系统签票查办按需使用 skill-sgcc-isc-jump。"
            ),
            "starterPrompts": [
                "查一下我最近收到的未读内网邮件，按紧急程度汇总要点和待办",
                "把这段会议录音转写稿清洗整理成标准 GB/T 9704 格式 Word 会议纪要",
                "帮我把今天讨论确认的行动项记入个人待办清单并导出 Excel 跟踪表",
                "起草一封催促各部门按期报送材料的得体工作邮件，确认后再发送",
            ],
            "skills": [
                "skill-platform-help",
                "skill-audio-minutes",
                "sgcc-intranet-mail",
                "skill-sgcc-isc-jump",
                "skill-sgcc-word",
            ],
            "mcps": ["platform", "mcp-time"],
            "playwright": False,
            "order": 40,
        },
    },
    {
        "item": "preset-cordis",
        "preset_id": "cordis",
        "title": "扩展开发助手",
        "description": "按需开启的离线扩展研发助手：内置官方 DSH 工作台插件研发文档库与渝电小信内网定制规范双知识库，辅助编写技能、工作台插件与业务应用并通过 7 项离线兼容性自测。",
        "version": "3.2.0",
        "default_enabled": False,
        "spec": {
            "presetId": "cordis",
            "nativePreset": True,
            "title": "扩展开发助手",
            "avatar": "研",
            "avatarChar": "研",
            "preset": {"avatarChar": "研"},
            "roleTitle": "扩展研发 · 原生插件、技能与场景脚手架辅助",
            "welcomePrompt": "您好，我是扩展开发助手（已就绪原生 DSH 插件研发文档库与渝电小信内网规范知识库）。可协助您设计编写技能包、功能插件或全栈业务应用，并指导通过 7 项离线兼容性检测。",
            "starterPrompts": [
                "帮我按青衡设计规范和原生 DSH Bundle 标准生成一个左侧栏业务应用脚手架",
                "如何在业务应用 cordis.patch.yml 中声明随包原生数字员工并调用开放文档转换接口？",
                "检查我工作空间里的插件工程是否符合子路径、零外网与防撞车规范",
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
