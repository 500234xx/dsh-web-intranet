"""「渝电小信」内置真实能力矩阵（零空壳提示词、零假接口、零虚构垂直业务人设）：

1. 底座仅内置统一的「通用助手」（`standard`）与按需开启的「DSH 扩展开发助手」（`preset-cordis`），不虚构或拆散垂直业务专员（真实业务场景专员如「项目审计专员」由对应独立业务包随包同源提供）
2. 9 项内置确定性 Python 脚本包与开放网关编排的通用技能（Skill，8 项全员默认开启 + 1 项研发规范按需开启）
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
        "title": "PDF 表格提取与拆页技能",
        "description": "内置 pdfplumber 与 pypdf 确定性脚本，供智能体在对话中将 PDF 跨页表格无损提取为 Excel 工作簿，以及按页码拆分、合并和文字层检测。",
        "version": "1.0.1",
        "default_enabled": True,
        "skill_md": (
            "---\n"
            "name: skill-pdf-toolkit\n"
            'description: "将 PDF 中的数据表格无损提取为 Excel (.xlsx)，或按页码拆分、合并 PDF 文档。"\n'
            "---\n\n"
            "# PDF 表格提取与拆页技能（确定性脚本）\n\n"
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
        "title": "国网公文排版与合稿引擎",
        "description": "平台唯一确定性公文 Word 引擎（新建 build / 套模板清洗 clean / 多材料自然序合稿 merge）：严格执行单位公文模板（方正小标宋/仿宋/黑体/楷体_GBK、上3.7/下3.5/左2.8/右2.6cm、页眉1.5/页脚2.5cm、29磅行距、四号单倍灰底表头、附件规范与宋体奇偶页码）。",
        "version": "2.0.0",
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
        "description": "面向扩展与场景研发人员的内置第二知识库：涵盖原生 DSH Bundle 打包契约、随包数字员工同源提取、JupyterHub 子路径、青衡设计令牌、服务中心开放 API 及 8 项离线与容器形态兼容性门禁。",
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
# 4. 底座内置数字员工（1 位全能通用主助手默认开启 + 1 位扩展开发助手按需开启；全部落库支持 /ops 在线编辑热生效）
# ---------------------------------------------------------------------------

_DEFAULT_STANDARD_SKILLS = [
    "skill-platform-help",
    "skill-multimodal-studio",
    "skill-sgcc-writing",
    "skill-sgcc-word",
    "skill-excel-reconcile",
    "skill-pdf-toolkit",
    "skill-chart-report",
]
_DEFAULT_STANDARD_MCPS = ["platform", "mcp-pdf", "mcp-sqlite", "mcp-fetch", "mcp-time"]

BUILTIN_DIGITAL_EMPLOYEES = [
    {
        "item": "preset-standard",
        "preset_id": "standard",
        "title": "通用助手",
        "description": "面向日常综合办公的全能默认主助手：一站承接知识库与资料检索、公文起草与 GB/T 9704 国标排版、去 AI 味质检与多稿合册、PPT 策划美化、Excel/CSV 主键对账与 SQL 统计、PDF 抽表拆并、300 DPI 中文统计图及多模态识图生图；内网邮箱与网页操作可在对话底栏按需一键开启。",
        "version": "3.4.0",
        "default_enabled": True,
        "spec": {
            "presetId": "standard",
            "systemAgent": True,
            "title": "通用助手",
            "avatar": "通",
            "avatarChar": "通",
            "preset": {"avatarChar": "通"},
            "roleTitle": "综合问答、资料检索、公文排版、PPT 与数据分析",
            "welcomePrompt": "您好，我是通用助手，已默认装配知识库检索、公文写作与 GB/T 9704 国标排版、PPT 制作、Excel 对账分析、PDF 抽表、高清统计图与多模态识图生图能力，直接交代任务即可开始。",
            "systemPrompt": (
                "面向日常综合办公的全能主助手，按用户真实任务意图直接选用对应确定性工具链："
                "查资料或制度优先走资料库与公司知识库检索；"
                "起草通知、汇报与方案优先遵循 skill-sgcc-writing 反套话规范并统一使用 skill-sgcc-word 完成公文排版、已有 Word 套模板清洗与多材料合稿成册，定稿可配合 slop_* 执行去 AI 味质检；"
                "制作或改稿美化演示文稿优先使用 dsh-ppt（ppt_*）工具链并搭配 skill-chart-report 中文统计图；"
                "双表对账、异常公式排查、SQL 统计与 PDF 抽表优先运行 skill-excel-reconcile、mcp-sqlite、skill-pdf-toolkit 与 mcp-pdf（严禁口算估算）；"
                "多模态识图生图与快判联动 skill-multimodal-studio。回答准确务实、条理清晰，默认使用规范简体中文。"
            ),
            "starterPrompts": [
                "帮我起草一份工作推进情况汇报材料，并生成 GB/T 9704 标准排版 Word",
                "根据资料库里的总结材料，生成一套结构清晰、可编辑的 16:9 汇报 PPT",
                "帮我对比核验新旧两份 Excel 台账，输出高亮差异与异常明细工作簿",
                "帮我检索资料库和公司公共知识库里关于迎峰度夏的相关要求",
            ],
            "skills": _DEFAULT_STANDARD_SKILLS,
            "mcps": _DEFAULT_STANDARD_MCPS,
            "playwright": False,
            "order": 0,
        },
    },
    {
        "item": "preset-cordis",
        "preset_id": "cordis",
        "title": "扩展开发助手",
        "description": "按需开启的离线扩展研发助手：内置官方 DSH 工作台插件研发文档库与渝电小信内网定制规范双知识库，辅助编写技能、工作台插件与业务应用并通过 8 项离线与容器形态自测。",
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
            "welcomePrompt": "您好，我是扩展开发助手（已就绪原生 DSH 插件研发文档库与渝电小信内网规范知识库）。可协助您设计编写技能包、功能插件或全栈业务应用，并指导通过 8 项离线与容器形态兼容性检测。",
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
    [
        str(row.get("title") or "")
        for row in BUILTIN_DIGITAL_EMPLOYEES
        if row.get("item") != "preset-standard"
    ],
)
