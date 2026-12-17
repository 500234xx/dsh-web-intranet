"""「渝电小信」内置真实能力矩阵（零空壳提示词、零假接口、零虚构垂直业务人设）：

1. 底座仅内置统一的「办公助手」（`standard`）与按需开启的「扩展开发助手」（`preset-cordis`），不虚构或拆散垂直业务专员（真实业务场景专员由对应独立业务包随包同源提供）
2. 7 项内置确定性 Python 脚本包与开放网关编排的通用技能（Skill，6 项全员默认开启 + 1 项研发规范按需开启；国网内网邮箱技能已直接并入唯一插件 dsh-sgcc-sso-auth v2.0.0）
3. 3 款核心受控连接器（MCP，全员默认开启：网页操作受控浏览器 + PDF 长文档分页精读 + 受控网页正文速抓）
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
        "item": "skill-excel-processor",
        "title": "Excel 表格批处理与数据分析",
        "description": "通用 Excel/CSV 批量处理与分析确定性脚本：一站完成多表合并汇总、大表按列拆分、数据清洗去重与分组统计、公式体检及新旧双表差异核对，与 Univer 日常单表在线编辑清晰互补。",
        "version": "1.0.0",
        "default_enabled": True,
        "skill_md": _text_script_file("excel_processor/SKILL.md"),
        "files": [
            {"path": "scripts/excel_processor.py", "content_b64": _b64_script_file("excel_processor/scripts/excel_processor.py")},
        ],
    },
    {
        "item": "skill-pdf-toolkit",
        "title": "PDF 表格提取与拆并",
        "description": "内置 pdfplumber 与 pypdf 确定性脚本，将 PDF 跨页数据表无损提取为电子表格，或按页码拆分、合并与检查文字层（长篇阅读原文请配合「PDF 长文档分页精读」连接器）。",
        "version": "1.0.2",
        "default_enabled": True,
        "skill_md": (
            "---\n"
            "name: skill-pdf-toolkit\n"
            'description: "将 PDF 中的数据表格无损提取为电子表格 (.xlsx)，或按页码拆分、合并 PDF 文档。"\n'
            "---\n\n"
            "# PDF 表格提取与拆并技能（确定性脚本）\n\n"
            "处理 `.pdf` 表格提取、拆页或合并任务时，直接调用本技能内置脚本：\n\n"
            "```bash\n"
            "# 1. 检查 PDF 页数与文字层情况\n"
            'python3 ~/.dsh/skills/skill-pdf-toolkit/scripts/pdf_toolkit.py inspect --input "<文件.pdf>"\n\n'
            "# 2. 提取 PDF 表格为工作簿（可选 --pages 1-5）\n"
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
        "item": "skill-sgcc-word",
        "title": "国网公文写作与排版合稿",
        "description": "平台唯一国网材料写作、审读改稿与公文 Word 排版合稿全链路技能：内置 5 份分文种反套话写作参考，并用确定性脚本按单位公文模板一站完成新建（build）、已有稿件套模板清洗（clean）与多部门材料带目录合稿（merge）。",
        "version": "3.0.0",
        "default_enabled": True,
        "skill_md": _text_script_file("sgcc_word/SKILL.md"),
        "files": [
            {"path": "scripts/build_docx.py", "content_b64": _b64_script_file("sgcc_word/scripts/build_docx.py")},
            {"path": "references/format.md", "content_b64": _b64_script_file("sgcc_word/references/format.md")},
            {"path": "references/input.md", "content_b64": _b64_script_file("sgcc_word/references/input.md")},
            {"path": "references/runtime.md", "content_b64": _b64_script_file("sgcc_word/references/runtime.md")},
            {"path": "references/writing-information.md", "content_b64": _b64_script_file("sgcc_word/references/writing-information.md")},
            {"path": "references/writing-reports-plans.md", "content_b64": _b64_script_file("sgcc_word/references/writing-reports-plans.md")},
            {"path": "references/writing-technical-presentation.md", "content_b64": _b64_script_file("sgcc_word/references/writing-technical-presentation.md")},
            {"path": "references/writing-editing-evidence.md", "content_b64": _b64_script_file("sgcc_word/references/writing-editing-evidence.md")},
            {"path": "references/writing-examples.md", "content_b64": _b64_script_file("sgcc_word/references/writing-examples.md")},
            {"path": "templates/layout.json", "content_b64": _b64_script_file("sgcc_word/templates/layout.json")},
            {"path": "templates/example.json", "content_b64": _b64_script_file("sgcc_word/templates/example.json")},
        ],
    },
    {
        "item": "skill-chart-report",
        "title": "Word/PPT 高清中文配图生成",
        "description": "使用 matplotlib 自动匹配内网 49 款中文字库输出 300 DPI 无乱码青衡配色柱状图、折线图、条形图与饼图 PNG，专供嵌入 Word 公文与 PPT 汇报（对话内交互图表由「对话内联交互图表看板」插件承接）。",
        "version": "1.0.0",
        "default_enabled": True,
        "skill_md": _text_script_file("chart_report/SKILL.md"),
        "files": [
            {"path": "scripts/build_chart.py", "content_b64": _b64_script_file("chart_report/scripts/build_chart.py")},
        ],
    },
    {
        "item": "skill-multimodal-studio",
        "title": "识图 OCR、语音转写与图像生成",
        "description": "通过平台开放能力网关统一调度扫描件与票据 OCR 识图、录音转写分人、文生图/图生图与结构化快判，让智能体一站处理图片、扫描 PDF 与音视频素材。",
        "version": "1.0.0",
        "default_enabled": True,
        "skill_md": _text_script_file("multimodal_studio/SKILL.md"),
        "files": [],
    },
    {
        "item": "skill-dsh-intranet-spec",
        "title": "平台扩展与业务场景研发规范",
        "description": "面向扩展与场景研发人员的内置规范库（按需开启）：涵盖原生 DSH Bundle 打包契约、随包数字员工提取、JupyterHub 子路径、青衡设计令牌、开放接口及 8 项离线兼容性门禁。",
        "version": "3.1.0",
        "default_enabled": False,
        "skill_md": _text_script_file("dsh_intranet_spec/SKILL.md"),
        "files": [],
    },
]


# ---------------------------------------------------------------------------
# 3. 核心受控 MCP 连接器（3 款通用刚需能力全员默认开启，零假数据接口）
# ---------------------------------------------------------------------------

BUILTIN_GENERAL_MCPS = [
    {
        "item": "browser",
        "title": "网页操作（受控浏览器）",
        "description": "在个人隔离容器内按需拉起持久会话受控浏览器，自动浏览已放行的内网门户与业务系统；遇登录页或人机验证自动暂停并切换右侧实时画布由本人手登，全程零密码进对话（底栏「网页操作」一键开关，停用后即时隐去）。",
        "version": "1.0.0",
        "default_enabled": True,
        "mcp": {
            "transport": "streamable-http",
            "url": "http://127.0.0.1:8931/mcp",
        },
    },
    {
        "item": "mcp-pdf",
        "title": "PDF 长文档分页精读",
        "description": "基于官方 @modelcontextprotocol/server-pdf，对百页制度、招标文件与技术规范书按页精准分块读取原文，不撑爆会话上下文（表格提取与拆并由「PDF 表格提取与拆并」技能承接）。",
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
        "item": "mcp-fetch",
        "title": "受控网页正文速抓",
        "description": "基于官方 mcp-server-fetch（严格遵守平台出站白名单策略），秒级抓取免登录公开门户与内网公告正文并清洗为结构化 Markdown。",
        "version": "2026.8.18",
        "default_enabled": True,
        "mcp": {
            "transport": "stdio",
            "command": "python3",
            "args": ["-m", "mcp_server_fetch", "--ignore-robots-txt"],
            "cwd": "/home/dsh/工作空间",
        },
    },
]


# ---------------------------------------------------------------------------
# 4. 底座内置数字员工（1 位全能办公主助手默认开启 + 1 位扩展开发助手按需开启；全部落库支持 /ops 在线编辑热生效）
# ---------------------------------------------------------------------------

_DEFAULT_STANDARD_SKILLS = [
    "skill-platform-help",
    "skill-multimodal-studio",
    "skill-sgcc-word",
    "skill-excel-processor",
    "skill-pdf-toolkit",
    "skill-chart-report",
]
_DEFAULT_STANDARD_MCPS = ["platform", "mcp-pdf", "mcp-fetch"]

BUILTIN_DIGITAL_EMPLOYEES = [
    {
        "item": "preset-standard",
        "preset_id": "standard",
        "title": "办公助手",
        "description": "面向日常综合办公的全能默认主助手：一站承接知识库与资料检索、公文起草与 GB/T 9704 国标排版、去 AI 味质检与多稿合册、PPT 策划美化、Excel 批量合并/拆分/分析与对账、PDF 表格提取拆并、300 DPI 中文统计图、国网内网邮箱收发归档及多模态识图生图（内网邮箱随工作台插件默认开启；网页操作可在底栏按需开启）。",
        "version": "4.0.0",
        "default_enabled": True,
        "spec": {
            "presetId": "standard",
            "systemAgent": True,
            "title": "办公助手",
            "avatar": "办",
            "avatarChar": "办",
            "preset": {"avatarChar": "办"},
            "roleTitle": "日常办公、资料检索、公文排版、PPT、表格分析与内网邮箱",
            "welcomePrompt": "您好，我是办公助手，已默认装配知识库检索、公文写作与 GB/T 9704 国标排版、PPT 制作、Excel 批处理与在线编辑、PDF 拆并、高清统计图、国网内网邮箱及多模态识图生图能力，直接交代任务即可开始。",
            "systemPrompt": (
                "面向日常综合办公的全能主助手，按用户真实任务意图直接选用对应确定性工具链："
                "查资料或制度优先走资料库与公司知识库检索；"
                "起草通知、汇报与方案并执行公文排版、已有 Word 套模板清洗与多材料合稿成册统一使用 skill-sgcc-word（内置反套话写作参考与单位标准模板脚本），定稿可配合 slop_* 执行多格式成品去 AI 味质检；"
                "制作或改稿美化演示文稿优先使用 dsh-ppt（ppt_*）工具链并搭配 skill-chart-report 中文统计图；"
                "日常单个表格读写编辑走内置 Univer（office-xlsx / univer-sheet），多表汇总合并、按列拆分、清洗统计与双表核对优先运行 skill-excel-processor，PDF 拆并抽表与长文档精读配合 skill-pdf-toolkit 与 mcp-pdf（严禁口算估算）；"
                "查询内网收件箱、下载邮件附件归档与起草发信调用随插件内置的 sgcc-intranet-mail 技能（首次未登录引导用户点击底栏「内网邮箱」弹窗安全认证，发信/删信须人工确认）；"
                "多模态识图生图与快判联动 skill-multimodal-studio。回答准确务实、条理清晰，默认使用规范简体中文。"
            ),
            "starterPrompts": [
                "帮我起草一份工作推进情况汇报材料，并生成 GB/T 9704 标准排版 Word",
                "根据资料库里的总结材料，生成一套结构清晰、可编辑的 16:9 汇报 PPT",
                "帮我合并汇总多份部门 Excel 台账并按部门做分组统计，输出带样式总表",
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
