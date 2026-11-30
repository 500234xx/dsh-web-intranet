"""平台 2.0 资料库（Library）：个人与团队协同知识空间、公文/PPT 母版沉淀、Office 免下载高清预览、AI 改稿（Fail-Loud）与分块全文检索 MCP。"""

from __future__ import annotations

import base64
import csv
from datetime import datetime, timezone
import hashlib
import hmac
import html as _html
import io
import json
import os
import re
import secrets
import shlex
import urllib.parse

import httpx
from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from sqlalchemy import text

from app.foundation import directory_snapshot

COMPANY_TEMPLATE_SPACE_ID = "sp-company-templates"
_MAX_DOC_BYTES = 25 * 1024 * 1024
_BASE64_DATA_URI_RE = re.compile(r"data:[a-zA-Z0-9.+/-]+;base64,[A-Za-z0-9+/=\s]+")
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def strip_base64_noise(raw_text: str) -> str:
    """剥离内嵌 Base64 数据噪音，完整保留业务正文（严禁硬编码短截断）。"""
    return _BASE64_DATA_URI_RE.sub("[内嵌Base64媒体已剥离]", str(raw_text or ""))


_KNOWN_DOC_EXTS = (
    ".docx",
    ".pptx",
    ".xlsx",
    ".doc",
    ".ppt",
    ".xls",
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".html",
    ".htm",
    ".csv",
    ".tsv",
    ".md",
    ".txt",
    ".json",
    ".py",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".sql",
    ".sh",
    ".log",
    ".xml",
    ".drawio",
    ".mm",
    ".zip",
)
_TEXT_EXTRACT_EXTS = {
    ".md",
    ".txt",
    ".json",
    ".py",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".sql",
    ".sh",
    ".log",
    ".tsv",
    ".xml",
    ".drawio",
    ".mm",
}
_AI_ARTIFACT_SOURCES = ("ai_artifact", "chat_artifact")
_PERSONAL_MINE_SOURCES = ("manual", "online", "upload", "template_copy", "copy", "chat_upload")


def _ext_of(title_or_name: str) -> str:
    lower = str(title_or_name or "").strip().lower()
    for ext in _KNOWN_DOC_EXTS:
        if lower.endswith(ext):
            return ".html" if ext == ".htm" else ext
    return ""


def _any_safe_ext(title_or_name: str) -> str:
    _, ext = os.path.splitext(str(title_or_name or "").strip().lower())
    if ext and re.match(r"^\.[a-z0-9]{1,10}$", ext):
        return ".html" if ext == ".htm" else ext
    return ""


def _sanitize_artifact_rel_path(raw_path: str) -> str:
    s = str(raw_path or "").strip().replace("\\", "/")
    if not s:
        return ""
    s = re.sub(r"^/home/dsh/\.dsh/attachments/v1/files/+", ".chat_attachments/", s)
    s = re.sub(r"^/home/dsh/工作空间/+", "", s)
    s = re.sub(r"^/home/dsh/+", ".home_root/", s)
    return s.lstrip("/")[:400]


def _is_ai_artifact_row(source: str | None, artifact_path: str | None) -> bool:
    src = str(source or "").strip().lower()
    if src == "chat_upload":
        return False
    if src in _AI_ARTIFACT_SOURCES:
        return True
    return bool(artifact_path) and src not in (*_PERSONAL_MINE_SOURCES, "builtin")


def _mime_of(ext: str) -> str:
    return {
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".doc": "application/msword",
        ".ppt": "application/vnd.ms-powerpoint",
        ".xls": "application/vnd.ms-excel",
        ".pdf": "application/pdf",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".webp": "image/webp",
        ".svg": "image/svg+xml",
        ".html": "text/html; charset=utf-8",
        ".csv": "text/csv; charset=utf-8",
        ".tsv": "text/tab-separated-values; charset=utf-8",
        ".md": "text/markdown; charset=utf-8",
        ".txt": "text/plain; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".py": "text/x-python; charset=utf-8",
        ".yaml": "text/plain; charset=utf-8",
        ".yml": "text/plain; charset=utf-8",
        ".toml": "text/plain; charset=utf-8",
        ".ini": "text/plain; charset=utf-8",
        ".sql": "text/plain; charset=utf-8",
        ".sh": "text/plain; charset=utf-8",
        ".log": "text/plain; charset=utf-8",
        ".xml": "application/xml; charset=utf-8",
        ".drawio": "application/vnd.jgraph.mxfile",
        ".mm": "application/x-freemind",
        ".zip": "application/zip",
    }.get(ext, "application/octet-stream")


# ---- 内置标准公文 .docx 与汇报 .pptx 母版生成器 ----

def build_standard_gongwen_docx() -> bytes:
    """按 GB/T 9704 规范生成去单位化的通用标准公文母版 .docx。"""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    doc = Document()
    sec = doc.sections[0]
    sec.top_margin = Cm(3.7)
    sec.bottom_margin = Cm(3.5)
    sec.left_margin = Cm(2.8)
    sec.right_margin = Cm(2.6)

    def _font(run, font_zh: str, size_pt: float, *, bold: bool = False, color: RGBColor | None = None):
        run.font.name = font_zh
        run._element.rPr.rFonts.set(qn("w:eastAsia"), font_zh)
        run.font.size = Pt(size_pt)
        run.font.bold = bold
        if color is not None:
            run.font.color.rgb = color

    # 红头发文机关标志（通用占位，不绑定特定单位名）
    p_head = doc.add_paragraph()
    p_head.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _font(
        p_head.add_run("××单位文件"),
        "方正小标宋简体",
        24,
        bold=True,
        color=RGBColor(0xC4, 0x1E, 0x1E),
    )

    # 发文字号与红线提示
    p_no = doc.add_paragraph()
    p_no.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _font(p_no.add_run("××字〔2026〕XX号"), "仿宋_GB2312", 16)

    p_rule = doc.add_paragraph()
    p_rule.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _font(p_rule.add_run("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"), "宋体", 12, bold=True, color=RGBColor(0xC4, 0x1E, 0x1E))

    # 公文标题（二号小标宋）
    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_title.paragraph_format.space_before = Pt(12)
    p_title.paragraph_format.space_after = Pt(12)
    _font(p_title.add_run("关于开展【请填写公文事项】的通知"), "方正小标宋简体", 22, bold=True)

    # 主送机关
    p_to = doc.add_paragraph()
    _font(p_to.add_run("各部门、各业务中心："), "仿宋_GB2312", 16)

    # 正文与各级标题示例
    p_intro = doc.add_paragraph()
    p_intro.paragraph_format.first_line_indent = Pt(32)
    p_intro.paragraph_format.line_spacing = Pt(28)
    _font(
        p_intro.add_run(
            "为深入贯彻落实年度重点工作与安全质量管理总体部署，进一步压实各级管理责任，现就有关工作事项通知如下："
        ),
        "仿宋_GB2312",
        16,
    )

    for h_text, body_text in (
        ("一、总体目标与工作原则", "（一）坚持统筹推进、务求实效。围绕重点业务运行边界，严格落实访问授权与变更审批制度。"),
        ("二、重点任务安排", "1. 全面开展隐患排查治理。各中心须于每月 25 日前完成台账核对并报送阶段性成效。"),
        ("三、工作要求", "各部门要高度重视，明确专责联络人，确保各项任务闭环落地、按期见效。"),
    ):
        ph = doc.add_paragraph()
        ph.paragraph_format.first_line_indent = Pt(32)
        ph.paragraph_format.line_spacing = Pt(28)
        _font(ph.add_run(h_text), "黑体", 16, bold=True)

        pb = doc.add_paragraph()
        pb.paragraph_format.first_line_indent = Pt(32)
        pb.paragraph_format.line_spacing = Pt(28)
        _font(pb.add_run(body_text), "仿宋_GB2312", 16)

    p_sign = doc.add_paragraph()
    p_sign.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p_sign.paragraph_format.space_before = Pt(24)
    p_sign.paragraph_format.right_indent = Pt(48)
    _font(p_sign.add_run("××单位\n2026年11月25日"), "仿宋_GB2312", 16)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_standard_report_pptx() -> bytes:
    """生成去单位化的 16:9 专项工作汇报通用母版 .pptx。"""
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Inches, Pt

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    GREEN = RGBColor(0x00, 0x6B, 0x5B)
    DARK = RGBColor(0x11, 0x1B, 0x19)
    MUTED = RGBColor(0x5A, 0x69, 0x66)
    LIGHT_BG = RGBColor(0xF4, 0xF8, 0xF7)
    WHITE = RGBColor(0xFF, 0xFF, 0xFF)

    # Slide 1: 封面页
    s1 = prs.slides.add_slide(blank)
    band = s1.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(2.6))
    band.fill.solid()
    band.fill.fore_color.rgb = GREEN
    band.line.fill.background()

    tb1 = s1.shapes.add_textbox(Inches(1.0), Inches(0.85), Inches(11.3), Inches(1.2))
    p1 = tb1.text_frame.paragraphs[0]
    p1.text = "××单位 · 专项工作汇报"
    p1.font.size = Pt(18)
    p1.font.bold = True
    p1.font.color.rgb = WHITE

    tb_title = s1.shapes.add_textbox(Inches(1.0), Inches(3.2), Inches(11.3), Inches(2.2))
    tf = tb_title.text_frame
    p_main = tf.paragraphs[0]
    p_main.text = "【在此填入专项汇报主标题】"
    p_main.font.size = Pt(34)
    p_main.font.bold = True
    p_main.font.color.rgb = DARK
    p_sub = tf.add_paragraph()
    p_sub.text = "汇报部门：【部门/中心名称】   |   汇报日期：2026年11月"
    p_sub.font.size = Pt(16)
    p_sub.font.color.rgb = MUTED

    # Slide 2: 目录与总体逻辑页
    s2 = prs.slides.add_slide(blank)
    top2 = s2.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.95))
    top2.fill.solid()
    top2.fill.fore_color.rgb = GREEN
    top2.line.fill.background()
    t2 = s2.shapes.add_textbox(Inches(0.7), Inches(0.22), Inches(11.5), Inches(0.55))
    t2.text_frame.paragraphs[0].text = "目录  CONTENTS"
    t2.text_frame.paragraphs[0].font.size = Pt(22)
    t2.text_frame.paragraphs[0].font.bold = True
    t2.text_frame.paragraphs[0].font.color.rgb = WHITE

    sections = [
        ("01", "工作背景与总体目标", "政策依据、业务痛点与阶段里程碑指标"),
        ("02", "核心建设进展与亮点成效", "关键能力落地、量化指标对比与典型案例"),
        ("03", "存在问题与风险研判", "跨专业协同难点、资源瓶颈与应对预案"),
        ("04", "下一步重点工作计划", "责任分解表、时间节点与保障措施"),
    ]
    for idx, (num, stitle, sdesc) in enumerate(sections):
        y = Inches(1.45 + idx * 1.32)
        card = s2.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.9), y, Inches(11.5), Inches(1.08))
        card.fill.solid()
        card.fill.fore_color.rgb = LIGHT_BG
        card.line.color.rgb = GREEN
        tf_c = card.text_frame
        p_c = tf_c.paragraphs[0]
        p_c.text = f"{num}  {stitle} —— {sdesc}"
        p_c.font.size = Pt(17)
        p_c.font.bold = True
        p_c.font.color.rgb = DARK

    # Slide 3: 核心指标与双栏汇报母版页
    s3 = prs.slides.add_slide(blank)
    top3 = s3.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.95))
    top3.fill.solid()
    top3.fill.fore_color.rgb = GREEN
    top3.line.fill.background()
    t3 = s3.shapes.add_textbox(Inches(0.7), Inches(0.22), Inches(11.5), Inches(0.55))
    t3.text_frame.paragraphs[0].text = "02  核心建设进展与关键指标（母版版式页）"
    t3.text_frame.paragraphs[0].font.size = Pt(21)
    t3.text_frame.paragraphs[0].font.bold = True
    t3.text_frame.paragraphs[0].font.color.rgb = WHITE

    tbl_shape = s3.shapes.add_table(4, 4, Inches(0.8), Inches(1.5), Inches(11.7), Inches(4.8))
    tbl = tbl_shape.table
    headers = ["重点任务模块", "责任部门/班组", "当前完成率", "阶段性交付成果"]
    rows_data = [
        ["统一身份与组织权限接入", "平台架构组", "100%", "完成四级组织树与单点登录"],
        ["标准母版与协同资料库建设", "综合管理部", "100%", "沉淀公文与汇报统一母版库"],
        ["出站白名单与静态合规审计", "安全监察部", "100%", "实现容器默认拒绝与逐帧留痕"],
    ]
    for c_idx, h in enumerate(headers):
        tbl.cell(0, c_idx).text = h
    for r_idx, r_vals in enumerate(rows_data, start=1):
        for c_idx, val in enumerate(r_vals):
            tbl.cell(r_idx, c_idx).text = val

    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def build_standard_minutes_docx() -> bytes:
    """生成通用《专题工作会议纪要》标准母版 .docx（含议定事项与行动项责任矩阵表）。"""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    doc = Document()
    sec = doc.sections[0]
    sec.top_margin = Cm(3.7)
    sec.bottom_margin = Cm(3.5)
    sec.left_margin = Cm(2.8)
    sec.right_margin = Cm(2.6)

    def _font(run, font_zh: str, size_pt: float, *, bold: bool = False, color: RGBColor | None = None):
        run.font.name = font_zh
        run._element.rPr.rFonts.set(qn("w:eastAsia"), font_zh)
        run.font.size = Pt(size_pt)
        run.font.bold = bold
        if color is not None:
            run.font.color.rgb = color

    p_head = doc.add_paragraph()
    p_head.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _font(p_head.add_run("专题工作会议纪要"), "方正小标宋简体", 24, bold=True, color=RGBColor(0xC4, 0x1E, 0x1E))

    p_no = doc.add_paragraph()
    p_no.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _font(p_no.add_run("第〔XX〕期"), "仿宋_GB2312", 16)

    p_meta = doc.add_paragraph()
    p_meta.paragraph_format.line_spacing = Pt(28)
    _font(
        p_meta.add_run("会议时间：2026年XX月XX日    会议地点：XX会议室    主持人：【姓名】\n参会部门：综合管理部、技术发展部、各业务中心"),
        "仿宋_GB2312",
        15,
    )

    for h_txt, b_txt in (
        ("一、会议概况", "会议听取了近期重点项目推进与安全运行保障情况汇报，研究部署了下一阶段跨部门协同攻坚举措。"),
        ("二、议定事项", "（一）强化核心业务系统运行监测与双路容灾演练，确保问题隐患闭环清零。\n（二）规范公文与专题汇报材料母版应用，压减重复材料报送负担。"),
    ):
        ph = doc.add_paragraph()
        ph.paragraph_format.first_line_indent = Pt(32)
        ph.paragraph_format.line_spacing = Pt(28)
        _font(ph.add_run(h_txt), "黑体", 16, bold=True)
        pb = doc.add_paragraph()
        pb.paragraph_format.first_line_indent = Pt(32)
        pb.paragraph_format.line_spacing = Pt(28)
        _font(pb.add_run(b_txt), "仿宋_GB2312", 16)

    tbl = doc.add_table(rows=3, cols=5)
    tbl.style = "Table Grid"
    for j, h in enumerate(["序号", "重点部署事项", "主办部门", "配合部门", "计划完成时限"]):
        tbl.cell(0, j).text = h
    for i, row in enumerate([
        ["1", "【示例】完成核心系统双路容灾切换演练与复盘归档", "技术发展部", "安全监察部", "2026-12-20"],
        ["2", "【示例】建立月度台账自动核验与通报机制", "综合管理部", "各业务中心", "2026-12-25"],
    ], start=1):
        for j, v in enumerate(row):
            tbl.cell(i, j).text = v

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_standard_project_xlsx() -> bytes:
    """生成带原生汇总公式的《重点项目里程碑与预算执行跟踪母版.xlsx》。"""
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "项目里程碑与预算跟踪"
    headers = ["项目编码", "工作模块", "责任部门", "年度预算(万元)", "已执行(万元)", "完成进度(%)", "计划节点", "当前状态"]
    ws.append(headers)
    head_fill = PatternFill("solid", fgColor="EDF6F4")
    for col_idx in range(1, len(headers) + 1):
        c = ws.cell(1, col_idx)
        c.font = Font(bold=True, color="141A19")
        c.fill = head_fill
        c.alignment = Alignment(horizontal="center")

    sample_rows = [
        ["XM-2026-01", "统一身份与单点登录底座改造", "平台架构组", 48.0, 48.0, 100, "2026-10-30", "已完成"],
        ["XM-2026-02", "企业协同资料库与母版检索服务", "技术发展部", 65.0, 52.0, 80, "2026-12-15", "推进中"],
        ["XM-2026-03", "受控网页自动化与合规审计留痕", "安全监察部", 42.0, 35.7, 85, "2026-12-20", "推进中"],
    ]
    for r in sample_rows:
        ws.append(r)
    ws.append(["合计/均值", "汇总行（含原生公式）", "—", "=SUM(D2:D4)", "=SUM(E2:E4)", "=ROUND(AVERAGE(F2:F4),1)", "—", "正常"])
    ws.freeze_panes = "A2"
    for col_letter, width in [("A", 16), ("B", 30), ("C", 16), ("D", 16), ("E", 16), ("F", 15), ("G", 15), ("H", 12)]:
        ws.column_dimensions[col_letter].width = width
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_blank_docx(title: str, content_text: str = "") -> bytes:
    """生成干净规范的初始空白 Word 文档（.docx），供在线新建后直接进入 OnlyOffice 协同编辑。"""
    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    doc = Document()
    sec = doc.sections[0]
    sec.top_margin = Cm(2.8)
    sec.bottom_margin = Cm(2.6)
    sec.left_margin = Cm(2.8)
    sec.right_margin = Cm(2.6)

    clean_stem = str(title or "新建文档").strip()
    if clean_stem.lower().endswith(".docx"):
        clean_stem = clean_stem[:-5]

    if content_text and content_text.strip():
        for line in content_text.strip().splitlines():
            s = line.strip()
            if s.startswith("# "):
                h = doc.add_heading(s[2:].strip(), level=1)
                for r in h.runs:
                    r.font.name = "微软雅黑"
                    r._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
            elif s.startswith("## "):
                h = doc.add_heading(s[3:].strip(), level=2)
                for r in h.runs:
                    r.font.name = "微软雅黑"
                    r._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
            else:
                p = doc.add_paragraph(s)
                for r in p.runs:
                    r.font.name = "仿宋_GB2312"
                    r._element.rPr.rFonts.set(qn("w:eastAsia"), "仿宋_GB2312")
                    r.font.size = Pt(14)
    else:
        h = doc.add_heading(clean_stem or "新建文档", level=1)
        for r in h.runs:
            r.font.name = "微软雅黑"
            r._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
        doc.add_paragraph("")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_blank_xlsx(title: str) -> bytes:
    """生成带规范表头样式的初始空白 Excel 工作簿（.xlsx），供在线新建后直接进入 OnlyOffice 协同编辑。"""
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = openpyxl.Workbook()
    ws = wb.active
    clean_stem = re.sub(r"[:\\/?*\[\]]", " ", str(title or "工作表1")).strip()
    if clean_stem.lower().endswith(".xlsx"):
        clean_stem = clean_stem[:-5].strip()
    ws.title = (clean_stem[:28] or "工作表1")

    headers = ["序号", "事项名称", "责任人", "当前进展", "备注"]
    ws.append(headers)
    head_fill = PatternFill("solid", fgColor="EDF6F4")
    for col_idx in range(1, len(headers) + 1):
        c = ws.cell(1, col_idx)
        c.font = Font(bold=True, color="141A19")
        c.fill = head_fill
        c.alignment = Alignment(horizontal="center")
    ws.append([1, "", "", "", ""])
    ws.freeze_panes = "A2"
    for col_letter, width in [("A", 10), ("B", 30), ("C", 16), ("D", 18), ("E", 24)]:
        ws.column_dimensions[col_letter].width = width

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_blank_pptx(title: str) -> bytes:
    """生成 16:9 宽屏初始空白演示文稿（.pptx），供在线新建后直接进入 OnlyOffice 协同编辑。"""
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Inches, Pt

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    slide = prs.slides.add_slide(prs.slide_layouts[6])

    clean_stem = str(title or "新建演示文稿").strip()
    if clean_stem.lower().endswith(".pptx"):
        clean_stem = clean_stem[:-5]

    band = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.28))
    band.fill.solid()
    band.fill.fore_color.rgb = RGBColor(0x00, 0x6B, 0x5B)
    band.line.fill.background()

    tb = slide.shapes.add_textbox(Inches(1.1), Inches(2.5), Inches(11.1), Inches(2.2))
    tf = tb.text_frame
    p1 = tf.paragraphs[0]
    p1.text = clean_stem or "新建演示文稿"
    p1.font.size = Pt(34)
    p1.font.bold = True
    p1.font.color.rgb = RGBColor(0x14, 0x1A, 0x19)

    p2 = tf.add_paragraph()
    p2.text = "点击页面可直接在线编辑幻灯片内容与图表版式"
    p2.font.size = Pt(16)
    p2.font.color.rgb = RGBColor(0x56, 0x61, 0x60)

    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


_BUILTIN_TEMPLATE_META: dict[str, tuple[str, str]] = {
    "doc-tpl-gongwen": (
        "红头通知与请示标准公文模板",
        "预设红头标题、发文字号、三级标题字号与标准落款行距，日常发通知、写请示、拟通报可直接套用。",
    ),
    "doc-tpl-ppt": (
        "专项工作汇报宽屏演示模板",
        "16:9 清晰商务版式，内置封面、目录逻辑页与关键指标进展对比表，适合周月度例会与专题汇报。",
    ),
    "doc-tpl-minutes": (
        "会议纪要与待办分工模板",
        "包含会议概况、议定结论与责任部门完成时限表，开完会即可快速整理待办事项下发跟进。",
    ),
    "doc-tpl-milestone-xlsx": (
        "项目进度与预算跟踪表模板",
        "自带里程碑节点、责任部门、预算执行进度与自动求和均值公式，适合日常台账与项目督办。",
    ),
    "doc-tpl-guide": (
        "公文排版与汇报写作速查指南",
        "一页查清公文字号行距、标题层级序号与汇报提炼规范，也可在对话中引用让助手照此标准改稿。",
    ),
}


def _template_meta_for(doc_id: str, title: str, ext: str, space_id: str) -> tuple[str, str]:
    if doc_id in _BUILTIN_TEMPLATE_META:
        return _BUILTIN_TEMPLATE_META[doc_id]
    e = str(ext or _ext_of(title)).lower()
    stem = title[:-len(e)] if (e and str(title or "").lower().endswith(e)) else str(title or "")
    if space_id == COMPANY_TEMPLATE_SPACE_ID:
        hint_by_ext = {
            ".docx": "公共 Word 文档模板，可一键让助手按此格式起草初稿，或复制到我的空间在线编辑。",
            ".xlsx": "公共 Excel 表格模板，可复制到我的空间在线填写数据与公式，或在对话中引用分析。",
            ".pptx": "公共 PPT 演示模板，可基于此版式生成汇报幻灯片，或复制到我的空间在线调整排版。",
            ".md": "公共写作规范与参考模板，可在对话中引用作为起草依据，或复制为个人云文档编辑。",
        }
        return stem or title, hint_by_ext.get(e, "公共标准模板，支持一键用于对话起草或复制到个人空间编辑。")
    return stem or title, ""


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _jwt_hs256_encode(payload: dict, secret: str) -> str:
    """纯 Python 标准库实现 HS256 JWT 签名，供 OnlyOffice Document Server 校验编辑器配置与回调请求。"""
    header_b64 = _b64url_encode(
        json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8")
    )
    payload_b64 = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    )
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(str(secret or "").encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"


def _oo_secret() -> str:
    return os.environ.get("DSH_PLATFORM_SECRET") or "dsh-onlyoffice-dev-secret"


def _sign_oo_access(doc_id: str, extra: str = "") -> str:
    """使用 DSH_PLATFORM_SECRET 为 OnlyOffice 容器内部拉取原件与保存回调生成 HMAC 访问签名。"""
    secret = _oo_secret()
    msg = f"oo:{doc_id}:{extra}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def _verify_oo_access(doc_id: str, sig: str, allowed_extras: tuple[str, ...] = ("",)) -> bool:
    clean_sig = str(sig or "").strip()
    if not clean_sig:
        return False
    return any(hmac.compare_digest(clean_sig, _sign_oo_access(doc_id, ex)) for ex in allowed_extras)


def _rewrite_onlyoffice_download_url(raw_url: str) -> str:
    """将 OnlyOffice 回调返回的外部子路径缓存 URL 归一化为容器内网直连 http://onlyoffice:80/... 地址。"""
    url = str(raw_url or "").strip()
    if not url:
        return url
    oo_prefix = (os.environ.get("DSH_ONLYOFFICE_PUBLIC_PREFIX") or "/services/onlyoffice").rstrip("/")
    pub_origin = (os.environ.get("DSH_PUBLIC_ORIGIN") or "").rstrip("/")
    if pub_origin and oo_prefix and url.startswith(pub_origin + oo_prefix + "/"):
        return "http://onlyoffice:80" + url[len(pub_origin) + len(oo_prefix) :]
    try:
        u = urllib.parse.urlparse(url)
        if oo_prefix and u.path.startswith(oo_prefix + "/") and (
            u.hostname in ("127.0.0.1", "localhost", "hub", "onlyoffice")
        ):
            stripped_path = u.path[len(oo_prefix) :]
            return urllib.parse.urlunparse(("http", "onlyoffice:80", stripped_path, u.params, u.query, u.fragment))
    except Exception:
        pass
    return url


def _download_oo_bytes(raw_url: str) -> bytes:
    fetch_url = _rewrite_onlyoffice_download_url(raw_url)
    parsed = urllib.parse.urlparse(fetch_url)
    oo_internal = (os.environ.get("DSH_ONLYOFFICE_INTERNAL_URL") or "http://onlyoffice:80").strip()
    allowed_oo_host = (urllib.parse.urlparse(oo_internal).hostname or "onlyoffice").lower()
    if parsed.scheme not in ("http", "https") or (parsed.hostname or "").lower() != allowed_oo_host:
        raise PermissionError("非法的协同文档回调下载源，已阻断内网探测请求")
    resp = httpx.get(fetch_url, timeout=30)
    if resp.status_code != 200:
        raise RuntimeError(f"OnlyOffice 文件拉取返回 HTTP {resp.status_code}")
    data = getattr(resp, "content", b"")
    if not isinstance(data, (bytes, bytearray)) or len(data) == 0:
        raise RuntimeError("OnlyOffice 返回空文件内容")
    return bytes(data)


STANDARD_GUIDE_MD = """# 公文行文与专项汇报材料编写规范要点

## 一、公文版式规范（GB/T 9704 国家标准）

1. **发文机关标志与字号**：红头采用方正小标宋简体居中排布（如 `××单位文件`），发文字号采用 3 号仿宋_GB2312，年份使用六角括号 `〔2026〕` 标注（如 `××字〔2026〕XX号`）。
2. **公文标题**：采用 **2 号方正小标宋简体** 居中编排，准确概括发文机关、事由与公文文种（如通知、请示、报告、通报、函、纪要），标题除法规规章名称加书名号外一般不使用标点符号。
3. **正文排版与层级序号**：
   - 正文统一使用 **3 号仿宋_GB2312**，每自然段左空二字（首行缩进 2 字符），行距固定值 **28 磅**；
   - 第一层为「一、」，使用 **3 号黑体**；
   - 第二层为「（一）」，使用 **3 号楷体_GB2312**；
   - 第三层为「1.」，使用 **3 号仿宋_GB2312 加粗**；
   - 第四层为「（1）」，使用 **3 号仿宋_GB2312**。
4. **成文日期与落款**：成文日期用右空四字阿拉伯数字标注（如 `2026年11月25日`），请示类公文须在附注处注明联系人及内网办公电话。

## 二、专项工作汇报 PPT 编制准则

1. **金字塔结论先行**：每页幻灯片顶部标题直接给出本页核心结论与关键量化指标，不写无信息量的笼统名词。
2. **配色与视觉秩序**：统一采用沉稳松石绿（`#006B5B`）为主色调，搭配浅灰白底与高对比度深灰文字，单页字号不小于 14pt，严禁大段公文原样贴满屏幕。
3. **数据口径溯源**：引用的运行率、工单闭环率、预算执行率等指标须与资料库正式报表一致，确保零虚构、可核查。
"""


# ---- 文档解析提取全文 Markdown 与分块切片 ----

def _preview_mode_of(ext: str, is_folder: bool = False) -> str:
    if is_folder:
        return "folder"
    e = (ext or "").lower()
    if e in (".html", ".htm"):
        return "card_only"
    if e in (".md", ".csv", ".txt"):
        return "editor"
    return "iframe"


def extract_structured_markdown(ext: str, raw_bytes: bytes, text_fallback: str = "") -> str:
    """将上传或同步的各类办公文档提取为结构化 Markdown，供 PG 分块全文检索与 AI 问答溯源。"""
    ext = (ext or "").lower()
    if ext in (".html", ".htm"):
        txt = raw_bytes.decode("utf-8", errors="replace") if raw_bytes else text_fallback
        txt = strip_base64_noise(txt)
        txt = re.sub(r"(?is)<(script|style).*?>.*?</\1>", "", txt)
        txt = re.sub(r"(?i)</(p|div|h[1-6]|li|tr)>", "\n", txt)
        txt = _HTML_TAG_RE.sub("", txt)
        return _html.unescape(txt).strip()

    if ext in _TEXT_EXTRACT_EXTS or (not raw_bytes and text_fallback):
        txt = raw_bytes.decode("utf-8", errors="replace") if raw_bytes else text_fallback
        return strip_base64_noise(txt).strip()

    if ext == ".csv":
        txt = raw_bytes.decode("utf-8-sig", errors="replace") if raw_bytes else text_fallback
        reader = list(csv.reader(io.StringIO(txt)))
        if not reader:
            return ""
        lines = []
        hdr = [c.strip() for c in reader[0]]
        lines.append("| " + " | ".join(hdr) + " |")
        lines.append("| " + " | ".join(["---"] * len(hdr)) + " |")
        for row in reader[1:500]:
            padded = (row + [""] * len(hdr))[: len(hdr)]
            lines.append("| " + " | ".join(c.strip().replace("\n", " ") for c in padded) + " |")
        return "\n".join(lines)

    if ext == ".docx" and raw_bytes:
        from docx import Document

        try:
            doc = Document(io.BytesIO(raw_bytes))
        except Exception as exc:
            raise ValueError(f"无法解析 .docx 文档，请确认文件未损坏：{exc}") from exc
        parts: list[str] = []
        for p in doc.paragraphs:
            t = p.text.strip()
            if not t:
                continue
            st_name = (p.style.name if p.style else "").lower()
            if "heading 1" in st_name:
                parts.append(f"# {t}")
            elif "heading 2" in st_name:
                parts.append(f"## {t}")
            elif "heading 3" in st_name:
                parts.append(f"### {t}")
            else:
                parts.append(t)
        for tbl in doc.tables:
            rows = [[cell.text.strip().replace("\n", " ") for cell in r.cells] for r in tbl.rows]
            if rows:
                parts.append("| " + " | ".join(rows[0]) + " |")
                parts.append("| " + " | ".join(["---"] * len(rows[0])) + " |")
                for r in rows[1:]:
                    parts.append("| " + " | ".join(r) + " |")
        return "\n\n".join(parts).strip()

    if ext == ".xlsx" and raw_bytes:
        import openpyxl

        try:
            wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True, read_only=True)
        except Exception as exc:
            raise ValueError(f"无法解析 .xlsx 表格，请确认文件未损坏：{exc}") from exc
        parts = []
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            parts.append(f"## 工作表：{sheet_name}")
            rows = []
            for row in ws.iter_rows(values_only=True):
                vals = ["" if v is None else str(v).strip().replace("\n", " ") for v in row]
                if any(vals):
                    rows.append(vals)
                if len(rows) >= 300:
                    break
            if rows:
                cols = max(len(r) for r in rows)
                norm = [r + [""] * (cols - len(r)) for r in rows]
                parts.append("| " + " | ".join(norm[0]) + " |")
                parts.append("| " + " | ".join(["---"] * cols) + " |")
                for r in norm[1:]:
                    parts.append("| " + " | ".join(r) + " |")
        return "\n\n".join(parts).strip()

    if ext == ".pptx" and raw_bytes:
        from pptx import Presentation

        try:
            prs = Presentation(io.BytesIO(raw_bytes))
        except Exception as exc:
            raise ValueError(f"无法解析 .pptx 演示文稿，请确认文件未损坏：{exc}") from exc
        parts = []
        for idx, slide in enumerate(prs.slides, start=1):
            slide_lines = [f"## 第 {idx} 页幻灯片"]
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False):
                    txt = "\n".join(p.text.strip() for p in shape.text_frame.paragraphs if p.text.strip())
                    if txt:
                        slide_lines.append(txt)
                if getattr(shape, "has_table", False):
                    rows = [
                        [c.text.strip().replace("\n", " ") for c in r.cells]
                        for r in shape.table.rows
                    ]
                    if rows:
                        slide_lines.append("| " + " | ".join(rows[0]) + " |")
                        slide_lines.append("| " + " | ".join(["---"] * len(rows[0])) + " |")
                        for r in rows[1:]:
                            slide_lines.append("| " + " | ".join(r) + " |")
            parts.append("\n".join(slide_lines))
        return "\n\n".join(parts).strip()

    if ext == ".pdf" and raw_bytes:
        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(raw_bytes))
            parts = []
            for idx, page in enumerate(reader.pages, start=1):
                t = (page.extract_text() or "").strip()
                if t:
                    parts.append(f"## 第 {idx} 页\n{t}")
            return "\n\n".join(parts).strip()
        except Exception:
            # 扫描件或非标准流 PDF 保留原始字节以支持浏览器原生嵌入预览
            return strip_base64_noise(text_fallback).strip()

    return strip_base64_noise(text_fallback).strip()


def split_into_chunks(markdown_text: str, max_chars: int = 560) -> list[tuple[str, str]]:
    """按标题章节切分为结构化检索分块，返回 [(heading, chunk_content), ...]。"""
    cleaned = strip_base64_noise(markdown_text).strip()
    if not cleaned:
        return []
    heading = "正文"
    chunks: list[tuple[str, str]] = []
    buf: list[str] = []
    buf_len = 0

    def _flush():
        nonlocal buf, buf_len
        if buf:
            text_block = "\n".join(buf).strip()
            if text_block:
                chunks.append((heading, text_block))
            buf = []
            buf_len = 0

    for line in cleaned.splitlines():
        stripped = line.strip()
        if re.match(r"^#{1,4}\s+", stripped) or re.match(r"^[一二三四五六七八九十]+、", stripped):
            _flush()
            heading = re.sub(r"^#{1,4}\s+", "", stripped)[:120]
            buf.append(stripped)
            buf_len += len(stripped)
            continue
        if buf_len + len(line) > max_chars and buf:
            _flush()
        buf.append(line)
        buf_len += len(line) + 1
    _flush()
    return chunks[:200]


# ---- 免下载浏览器高清 HTML 预览渲染器（零重型第三方容器） ----

def render_doc_preview_html(doc_row: dict, raw_path_url: str) -> str:
    ext = (doc_row.get("ext") or "").lower()
    if ext in (".html", ".htm"):
        return ""
    title = _html.escape(doc_row["title"])
    if doc_row.get("blob_b64"):
        try:
            raw_bytes = base64.b64decode(doc_row["blob_b64"], validate=True)
        except Exception as exc:
            raise ValueError("文档二进制内容损坏（无效的 Base64 数据）") from exc
    else:
        raw_bytes = b""
    content_text = doc_row.get("content_text") or ""

    base_css = """
    *{box-sizing:border-box}
    body{margin:0;padding:24px;background:#F3F6F5;color:#182220;
      font:14px/1.7 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}
    .paper{max-width:860px;margin:0 auto;background:#FFF;border:1px solid #E2EAE7;
      border-radius:10px;padding:42px 52px;box-shadow:0 4px 18px rgba(17,27,25,.05)}
    .slide{max-width:920px;margin:0 auto 20px;aspect-ratio:16/9;background:#FFF;
      border:1px solid #DCE5E2;border-radius:12px;padding:28px 36px;display:flex;
      flex-direction:column;gap:12px;box-shadow:0 4px 16px rgba(17,27,25,.05);overflow:auto}
    .slide-hd{display:flex;justify-content:space-between;align-items:center;
      border-bottom:2px solid #006B5B;padding-bottom:8px;color:#006B5B;font-weight:600;font-size:13px}
    table{border-collapse:collapse;width:100%;margin:12px 0;font-size:13px}
    th,td{border:1px solid #D5DFDC;padding:7px 10px;text-align:left;vertical-align:top}
    th{background:#F4F8F7;color:#111B19;font-weight:600}
    .tabs{display:flex;gap:6px;max-width:980px;margin:0 auto 12px;flex-wrap:wrap}
    .tab{padding:5px 14px;border-radius:7px;border:1px solid #D5DFDC;background:#FFF;cursor:pointer;font-size:12.5px}
    .tab.on{background:#006B5B;color:#FFF;border-color:#006B5B}
    pre{white-space:pre-wrap;word-break:break-word;background:#F8FAFA;padding:12px;border-radius:8px;border:1px solid #E5ECEA}
    """

    body_html = ""
    if ext == ".docx" and raw_bytes:
        from docx import Document

        d = Document(io.BytesIO(raw_bytes))
        blocks = []
        for p in d.paragraphs:
            txt = p.text
            if not txt.strip():
                continue
            align = "center" if str(p.alignment or "").endswith("CENTER") else (
                "right" if str(p.alignment or "").endswith("RIGHT") else "left"
            )
            is_red = any(
                r.font.color and r.font.color.rgb and str(r.font.color.rgb).startswith(("C4", "B9", "DC", "FF00"))
                for r in p.runs
            )
            is_bold = any(bool(r.font.bold) for r in p.runs)
            color_css = "#C41E1E" if is_red else "#182220"
            size_px = 21 if (align == "center" and is_bold) else 15
            indent = "2em" if align == "left" and not is_bold else "0"
            blocks.append(
                f'<p style="margin:8px 0;text-align:{align};color:{color_css};'
                f'font-weight:{600 if is_bold else 400};font-size:{size_px}px;text-indent:{indent}">'
                f"{_html.escape(txt)}</p>"
            )
        for tbl in d.tables:
            t_rows = []
            for r_i, row in enumerate(tbl.rows):
                tag = "th" if r_i == 0 else "td"
                cells = "".join(f"<{tag}>{_html.escape(c.text.strip())}</{tag}>" for c in row.cells)
                t_rows.append(f"<tr>{cells}</tr>")
            blocks.append("<table>" + "".join(t_rows) + "</table>")
        body_html = f'<div class="paper">{"".join(blocks) or "<p>（空白 Word 文档）</p>"}</div>'

    elif ext == ".pptx" and raw_bytes:
        from pptx import Presentation

        prs = Presentation(io.BytesIO(raw_bytes))
        slides_html = []
        for idx, slide in enumerate(prs.slides, start=1):
            items = [f'<div class="slide-hd"><span>幻灯片 {idx} / {len(prs.slides)}</span><span>{title}</span></div>']
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False):
                    paras = [p.text.strip() for p in shape.text_frame.paragraphs if p.text.strip()]
                    if paras:
                        first_sz = 18 if len(items) == 1 else 14.5
                        items.append(
                            f'<div style="font-size:{first_sz}px;font-weight:{600 if len(items)==1 else 400}">'
                            + "<br>".join(_html.escape(x) for x in paras)
                            + "</div>"
                        )
                if getattr(shape, "has_table", False):
                    t_rows = []
                    for r_i, r in enumerate(shape.table.rows):
                        tag = "th" if r_i == 0 else "td"
                        t_rows.append(
                            "<tr>" + "".join(f"<{tag}>{_html.escape(c.text.strip())}</{tag}>" for c in r.cells) + "</tr>"
                        )
                    items.append("<table>" + "".join(t_rows) + "</table>")
            slides_html.append(f'<div class="slide">{"".join(items)}</div>')
        body_html = "".join(slides_html) or '<div class="paper">（空白演示文稿）</div>'

    elif ext == ".xlsx" and raw_bytes:
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True, read_only=True)
        tabs = []
        panes = []
        for idx, sname in enumerate(wb.sheetnames):
            ws = wb[sname]
            tabs.append(
                f'<button type="button" class="tab {"on" if idx==0 else ""}" '
                f'onclick="showSheet({idx})" id="tb-{idx}">{_html.escape(sname)}</button>'
            )
            rows_html = []
            for r_i, row in enumerate(ws.iter_rows(values_only=True)):
                vals = ["" if v is None else str(v) for v in row]
                if not any(vals):
                    continue
                tag = "th" if r_i == 0 else "td"
                rows_html.append(
                    "<tr>" + "".join(f"<{tag}>{_html.escape(v)}</{tag}>" for v in vals) + "</tr>"
                )
                if len(rows_html) >= 250:
                    break
            panes.append(
                f'<div class="paper sheet-pane" id="sp-{idx}" style="max-width:980px;padding:20px;'
                f'{"display:none" if idx>0 else ""}">'
                + (f"<table>{''.join(rows_html)}</table>" if rows_html else "<p>（空工作表）</p>")
                + "</div>"
            )
        script = (
            "<script>function showSheet(i){"
            "document.querySelectorAll('.sheet-pane').forEach((el,k)=>el.style.display=k===i?'':'none');"
            "document.querySelectorAll('.tab').forEach((el,k)=>el.classList.toggle('on',k===i));"
            "}</script>"
        )
        body_html = f'<div class="tabs">{"".join(tabs)}</div>{"".join(panes)}{script}'

    elif ext == ".pdf" and raw_bytes:
        body_html = (
            f'<div style="max-width:960px;margin:0 auto">'
            f'<embed src="{_html.escape(raw_path_url)}?inline=1" type="application/pdf" '
            f'style="width:100%;height:72vh;border:1px solid #DCE5E2;border-radius:10px;background:#FFF" />'
            f'<div class="paper" style="margin-top:14px;max-width:960px;padding:22px 28px">'
            f'<div style="font-size:12.5px;color:#64726F;font-weight:600;margin-bottom:8px">文本提取视图（供检索引擎与无插件环境阅读）</div>'
            f'<pre>{_html.escape(content_text or "（扫描件或无文本层）")}</pre></div></div>'
        )
    elif ext in (".png", ".jpg", ".jpeg", ".gif", ".webp") and raw_bytes:
        body_html = (
            f'<div class="paper" style="text-align:center;max-width:960px">'
            f'<h3 style="margin-top:0;font-size:15px;color:#182220">{title}</h3>'
            f'<img src="{_html.escape(raw_path_url)}?inline=1" alt="{title}" '
            f'style="max-width:100%;max-height:74vh;border-radius:8px;border:1px solid #DCE5E2" />'
            f'</div>'
        )
    elif ext == ".svg" and raw_bytes:
        svg_b64 = base64.b64encode(raw_bytes).decode("ascii")
        body_html = (
            f'<div class="paper" style="text-align:center;max-width:960px">'
            f'<h3 style="margin-top:0;font-size:15px;color:#182220">{title}</h3>'
            f'<img src="data:image/svg+xml;base64,{svg_b64}" alt="{title}" '
            f'style="max-width:100%;max-height:74vh;border-radius:8px;border:1px solid #DCE5E2" />'
            f'</div>'
        )
    else:
        body_html = f'<div class="paper"><h2 style="margin-top:0">{title}</h2><pre>{_html.escape(content_text)}</pre></div>'

    return f"<!DOCTYPE html><html lang='zh'><head><meta charset='utf-8'><title>{title} · 在线预览</title><style>{base_css}</style></head><body>{body_html}</body></html>"


class LibraryStore:
    """资料库存储引擎：空间权限（个人/部门/公司标准母版库/跨部门项目组）、版本控制、划词评论与 PG 分块全文检索。"""

    def __init__(self, engine):
        self.engine = engine

    def ensure(self) -> None:
        is_sqlite = self.engine.dialect.name == "sqlite"
        id_pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "SERIAL PRIMARY KEY"
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS library_spaces ("
                    " id TEXT PRIMARY KEY,"
                    " kind TEXT NOT NULL,"
                    " name TEXT NOT NULL,"
                    " description TEXT NOT NULL DEFAULT '',"
                    " org_id TEXT NOT NULL DEFAULT '',"
                    " owner TEXT NOT NULL DEFAULT '',"
                    " readonly_for_members INTEGER NOT NULL DEFAULT 0,"
                    " created_at TEXT NOT NULL DEFAULT '',"
                    " updated_at TEXT NOT NULL DEFAULT '')"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS library_space_members ("
                    " space_id TEXT NOT NULL,"
                    " username TEXT NOT NULL,"
                    " role TEXT NOT NULL DEFAULT 'can_edit',"
                    " added_at TEXT NOT NULL DEFAULT '',"
                    " PRIMARY KEY (space_id, username))"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS library_docs ("
                    " id TEXT PRIMARY KEY,"
                    " space_id TEXT NOT NULL,"
                    " parent_id TEXT NOT NULL DEFAULT '',"
                    " is_folder INTEGER NOT NULL DEFAULT 0,"
                    " title TEXT NOT NULL,"
                    " ext TEXT NOT NULL DEFAULT '',"
                    " mime_type TEXT NOT NULL DEFAULT '',"
                    " size_bytes INTEGER NOT NULL DEFAULT 0,"
                    " source TEXT NOT NULL DEFAULT 'online',"
                    " artifact_path TEXT NOT NULL DEFAULT '',"
                    " artifact_session_id TEXT NOT NULL DEFAULT '',"
                    " content_text TEXT NOT NULL DEFAULT '',"
                    " blob_b64 TEXT NOT NULL DEFAULT '',"
                    " version_no INTEGER NOT NULL DEFAULT 1,"
                    " created_by TEXT NOT NULL DEFAULT '',"
                    " updated_by TEXT NOT NULL DEFAULT '',"
                    " created_at TEXT NOT NULL DEFAULT '',"
                    " updated_at TEXT NOT NULL DEFAULT '',"
                    " is_deleted INTEGER NOT NULL DEFAULT 0)"
                )
            )
            conn.execute(
                text(
                    f"CREATE TABLE IF NOT EXISTS library_doc_versions ("
                    f" id {id_pk},"
                    " doc_id TEXT NOT NULL,"
                    " version_no INTEGER NOT NULL,"
                    " content_text TEXT NOT NULL DEFAULT '',"
                    " blob_b64 TEXT NOT NULL DEFAULT '',"
                    " size_bytes INTEGER NOT NULL DEFAULT 0,"
                    " note TEXT NOT NULL DEFAULT '',"
                    " editor TEXT NOT NULL DEFAULT '',"
                    " created_at TEXT NOT NULL DEFAULT '')"
                )
            )
            conn.execute(
                text(
                    f"CREATE TABLE IF NOT EXISTS library_doc_comments ("
                    f" id {id_pk},"
                    " doc_id TEXT NOT NULL,"
                    " author TEXT NOT NULL,"
                    " quote_text TEXT NOT NULL DEFAULT '',"
                    " comment_text TEXT NOT NULL,"
                    " resolved INTEGER NOT NULL DEFAULT 0,"
                    " created_at TEXT NOT NULL DEFAULT '')"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS library_user_stars ("
                    " username TEXT NOT NULL,"
                    " doc_id TEXT NOT NULL,"
                    " created_at TEXT NOT NULL DEFAULT '',"
                    " PRIMARY KEY (username, doc_id))"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS library_user_views ("
                    " username TEXT NOT NULL,"
                    " doc_id TEXT NOT NULL,"
                    " viewed_at TEXT NOT NULL DEFAULT '',"
                    " PRIMARY KEY (username, doc_id))"
                )
            )
            conn.execute(
                text(
                    f"CREATE TABLE IF NOT EXISTS library_doc_chunks ("
                    f" id {id_pk},"
                    " doc_id TEXT NOT NULL,"
                    " space_id TEXT NOT NULL,"
                    " chunk_index INTEGER NOT NULL,"
                    " heading TEXT NOT NULL DEFAULT '',"
                    " content TEXT NOT NULL)"
                )
            )

    def seed_company_templates(self) -> None:
        """自动播种只读「公文与 PPT 母版库」及常用办公模板/写作指南（含历史 v1 母版原地升级）。"""
        self.ensure()
        now = _now_iso()
        space_desc = "常用红头通知公文、专项汇报 PPT、会议纪要与项目进度表模板，全员可一键套用起草或复制到个人空间在线编辑"
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO library_spaces"
                    " (id, kind, name, description, org_id, owner, readonly_for_members, created_at, updated_at)"
                    " VALUES (:id, 'company_templates', '公文与 PPT 母版库',"
                    "  :desc, '', 'system', 1, :at, :at)"
                    " ON CONFLICT (id) DO NOTHING"
                ),
                {"id": COMPANY_TEMPLATE_SPACE_ID, "desc": space_desc, "at": now},
            )
            conn.execute(
                text(
                    "UPDATE library_spaces"
                    " SET name = '公文与 PPT 母版库', description = :desc, updated_at = :at"
                    " WHERE id = :id AND (name = '公司标准公文与 PPT 母版库' OR description <> :desc)"
                ),
                {"id": COMPANY_TEMPLATE_SPACE_ID, "desc": space_desc, "at": now},
            )
            existing_rows = {
                r.id: r
                for r in conn.execute(
                    text(
                        "SELECT id, title, content_text, version_no, is_deleted"
                        " FROM library_docs WHERE space_id = :sid"
                    ),
                    {"sid": COMPANY_TEMPLATE_SPACE_ID},
                )
            }

        seed_specs = [
            (
                "doc-tpl-gongwen",
                "标准公文母版（GB-T-9704）.docx",
                ".docx",
                build_standard_gongwen_docx,
                "",
                None,
            ),
            (
                "doc-tpl-ppt",
                "专项工作汇报母版.pptx",
                ".pptx",
                build_standard_report_pptx,
                "",
                None,
            ),
            (
                "doc-tpl-minutes",
                "会议纪要与待办分工模板.docx",
                ".docx",
                build_standard_minutes_docx,
                "",
                None,
            ),
            (
                "doc-tpl-milestone-xlsx",
                "项目进度与预算跟踪表模板.xlsx",
                ".xlsx",
                build_standard_project_xlsx,
                "",
                None,
            ),
            (
                "doc-tpl-guide",
                "公文行文与汇报写作速查指南.md",
                ".md",
                lambda: b"",
                STANDARD_GUIDE_MD,
                len(STANDARD_GUIDE_MD.encode("utf-8")),
            ),
        ]

        legacy_titles = {
            "专题工作会议纪要标准母版.docx",
            "重点项目里程碑与预算执行跟踪母版.xlsx",
            "公文行文与专项汇报材料编写规范要点.md",
        }

        for doc_id, title, ext, bytes_fn, text_fb, sz_override in seed_specs:
            cur_row = existing_rows.get(doc_id)
            if cur_row is None:
                raw_bytes = bytes_fn()
                self._insert_seed_doc(
                    doc_id=doc_id,
                    space_id=COMPANY_TEMPLATE_SPACE_ID,
                    title=title,
                    ext=ext,
                    raw_bytes=raw_bytes,
                    text_fallback=text_fb,
                    size_override=sz_override,
                )
            elif (
                int(cur_row.version_no or 1) == 1
                and not int(cur_row.is_deleted or 0)
                and (
                    any(kw in f"{cur_row.title or ''} {cur_row.content_text or ''}" for kw in ("国网", "信通"))
                    or (cur_row.title in legacy_titles and cur_row.title != title)
                )
            ):
                raw_bytes = bytes_fn()
                extracted = extract_structured_markdown(ext, raw_bytes, text_fb)
                b64 = base64.b64encode(raw_bytes).decode("ascii") if raw_bytes else ""
                sz = sz_override if sz_override is not None else len(raw_bytes)
                with self.engine.begin() as conn:
                    conn.execute(
                        text(
                            "UPDATE library_docs"
                            " SET title = :title, content_text = :txt, blob_b64 = :b64,"
                            "     size_bytes = :sz, updated_at = :at"
                            " WHERE id = :id AND version_no = 1"
                        ),
                        {
                            "id": doc_id,
                            "title": title,
                            "txt": extracted,
                            "b64": b64,
                            "sz": sz,
                            "at": now,
                        },
                    )
                    conn.execute(
                        text(
                            "UPDATE library_doc_versions"
                            " SET content_text = :txt, blob_b64 = :b64, size_bytes = :sz, created_at = :at"
                            " WHERE doc_id = :id AND version_no = 1"
                        ),
                        {"id": doc_id, "txt": extracted, "b64": b64, "sz": sz, "at": now},
                    )
                    self._reindex_doc_conn(conn, doc_id, COMPANY_TEMPLATE_SPACE_ID, extracted)

    def _insert_seed_doc(
        self,
        *,
        doc_id: str,
        space_id: str,
        title: str,
        ext: str,
        raw_bytes: bytes,
        text_fallback: str,
        size_override: int | None = None,
    ) -> None:
        now = _now_iso()
        extracted = extract_structured_markdown(ext, raw_bytes, text_fallback)
        b64 = base64.b64encode(raw_bytes).decode("ascii") if raw_bytes else ""
        sz = size_override if size_override is not None else len(raw_bytes)
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO library_docs"
                    " (id, space_id, parent_id, is_folder, title, ext, mime_type, size_bytes,"
                    "  source, content_text, blob_b64, version_no, created_by, updated_by, created_at, updated_at)"
                    " VALUES (:id, :sid, '', 0, :title, :ext, :mime, :sz,"
                    "  'builtin', :txt, :b64, 1, 'system', 'system', :at, :at)"
                    " ON CONFLICT (id) DO NOTHING"
                ),
                {
                    "id": doc_id,
                    "sid": space_id,
                    "title": title,
                    "ext": ext,
                    "mime": _mime_of(ext),
                    "sz": sz,
                    "txt": extracted,
                    "b64": b64,
                    "at": now,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO library_doc_versions"
                    " (doc_id, version_no, content_text, blob_b64, size_bytes, note, editor, created_at)"
                    " VALUES (:id, 1, :txt, :b64, :sz, '系统初始化标准母版', 'system', :at)"
                ),
                {"id": doc_id, "txt": extracted, "b64": b64, "sz": sz, "at": now},
            )
            self._reindex_doc_conn(conn, doc_id, space_id, extracted)

    def _reindex_doc_conn(self, conn, doc_id: str, space_id: str, content_text: str) -> None:
        conn.execute(text("DELETE FROM library_doc_chunks WHERE doc_id = :id"), {"id": doc_id})
        for idx, (heading, chunk) in enumerate(split_into_chunks(content_text)):
            conn.execute(
                text(
                    "INSERT INTO library_doc_chunks (doc_id, space_id, chunk_index, heading, content)"
                    " VALUES (:id, :sid, :idx, :hd, :ct)"
                ),
                {"id": doc_id, "sid": space_id, "idx": idx, "hd": heading, "ct": chunk},
            )

    def ensure_user_spaces(self, username: str) -> str:
        """幂等创建员工个人「我的资料」空间，并按 ISC 归属自动挂载所属部门共享空间。返回个人空间 ID。"""
        uname = str(username or "").strip()
        personal_id = f"sp-personal-{uname}"
        now = _now_iso()
        snap = directory_snapshot(self.engine)
        orgs_by_id = {o["bizorg_id"]: o for o in snap.get("orgs") or []}
        u_info = next((u for u in snap.get("users") or [] if u["username"] == uname), None)
        user_org_ids = []
        if u_info:
            user_org_ids = [oid for oid in (u_info.get("bizorg_ids") or [u_info.get("bizorg_id")]) if oid]

        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO library_spaces"
                    " (id, kind, name, description, org_id, owner, readonly_for_members, created_at, updated_at)"
                    " VALUES (:id, 'personal', '我的资料', '个人私有知识库与个人常用模板（仅本人及本人会话可见）',"
                    "  '', :u, 0, :at, :at)"
                    " ON CONFLICT (id) DO NOTHING"
                ),
                {"id": personal_id, "u": uname, "at": now},
            )
            for oid in user_org_ids:
                org = orgs_by_id.get(oid)
                if not org:
                    continue
                dept_space_id = f"sp-dept-{oid}"
                comp_short = str(org.get("company_short_name") or org.get("company_name") or "").strip()
                org_nm = str(org["bizorg_name"] or "").strip()
                if comp_short and oid != org.get("company_id") and not org_nm.startswith(comp_short):
                    dept_title = f"{comp_short} · {org_nm}"
                else:
                    dept_title = f"{org_nm} · 部门空间"
                conn.execute(
                    text(
                        "INSERT INTO library_spaces"
                        " (id, kind, name, description, org_id, owner, readonly_for_members, created_at, updated_at)"
                        " VALUES (:id, 'dept', :nm, :desc, :oid, 'isc', 0, :at, :at)"
                        " ON CONFLICT (id) DO UPDATE SET"
                        " name = EXCLUDED.name, description = EXCLUDED.description"
                        " WHERE library_spaces.owner = 'isc'"
                    ),
                    {
                        "id": dept_space_id,
                        "nm": dept_title,
                        "desc": f"ISC 部门（{org.get('path') or org_nm}）全员协同知识空间",
                        "oid": oid,
                        "at": now,
                    },
                )
        return personal_id

    def accessible_spaces(self, username: str, *, is_admin: bool = False) -> list[dict]:
        """返回当前用户可访问的全部资料空间及对应角色（can_edit / view_only）。"""
        self.ensure_user_spaces(username)
        from app.catalog import user_ancestor_orgs

        ancestors = user_ancestor_orgs(self.engine, username)
        # 加上用户直接归属组织（部门级共享）
        snap = directory_snapshot(self.engine)
        u_info = next((u for u in snap.get("users") or [] if u["username"] == username), None)
        direct_orgs = set(u_info.get("bizorg_ids") or []) if u_info else set()
        if u_info and u_info.get("bizorg_id"):
            direct_orgs.add(u_info["bizorg_id"])
        # 反向继承：若部门在某组织下，也允许上级或本部门成员访问本部门空间
        member_roles: dict[str, str] = {}
        with self.engine.connect() as conn:
            for r in conn.execute(
                text("SELECT space_id, role FROM library_space_members WHERE username = :u"),
                {"u": username},
            ):
                member_roles[str(r.space_id)] = str(r.role or "view_only")
            spaces = conn.execute(
                text(
                    "SELECT id, kind, name, description, org_id, owner,"
                    " readonly_for_members, created_at, updated_at"
                    " FROM library_spaces ORDER BY"
                    " CASE kind WHEN 'personal' THEN 1 WHEN 'company_templates' THEN 2"
                    "  WHEN 'dept' THEN 3 ELSE 4 END, name ASC"
                )
            ).all()

        out = []
        for s in spaces:
            role = None
            if s.kind == "personal":
                if s.owner == username:
                    role = "can_edit"
            elif s.kind == "company_templates":
                role = "can_edit" if is_admin else "view_only"
            elif s.kind == "dept":
                if s.org_id and (s.org_id in direct_orgs or s.org_id in ancestors):
                    role = "can_edit"
                elif s.id in member_roles:
                    role = member_roles[s.id]
            elif s.kind == "team":
                if s.owner == username:
                    role = "can_edit"
                elif s.id in member_roles:
                    role = "view_only" if int(s.readonly_for_members or 0) else member_roles[s.id]
            if role:
                out.append(
                    {
                        "id": s.id,
                        "kind": s.kind,
                        "name": s.name,
                        "description": s.description or "",
                        "org_id": s.org_id or "",
                        "owner": s.owner or "",
                        "readonly_for_members": bool(s.readonly_for_members),
                        "my_role": role,
                        "can_edit": role == "can_edit",
                        "can_manage_members": bool(is_admin or s.owner == username),
                        "created_at": s.created_at or "",
                    }
                )
        return out

    def space_permission(self, username: str, space_id: str, *, is_admin: bool = False) -> dict | None:
        for sp in self.accessible_spaces(username, is_admin=is_admin):
            if sp["id"] == space_id:
                return sp
        return None

    def create_team_space(
        self, username: str, *, name: str, description: str = "", members: list[dict] | None = None
    ) -> dict:
        clean_name = str(name or "").strip()[:120]
        if not clean_name:
            raise ValueError("团队空间名称不能为空")
        sid = "sp-team-" + secrets.token_hex(6)
        now = _now_iso()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO library_spaces"
                    " (id, kind, name, description, org_id, owner, readonly_for_members, created_at, updated_at)"
                    " VALUES (:id, 'team', :nm, :desc, '', :owner, 0, :at, :at)"
                ),
                {"id": sid, "nm": clean_name, "desc": str(description or "").strip()[:400], "owner": username, "at": now},
            )
            conn.execute(
                text(
                    "INSERT INTO library_space_members (space_id, username, role, added_at)"
                    " VALUES (:sid, :u, 'can_edit', :at)"
                ),
                {"sid": sid, "u": username, "at": now},
            )
            for m in members or []:
                if not isinstance(m, dict):
                    continue
                mu = str(m.get("username") or "").strip()
                mrole = str(m.get("role") or "can_edit")
                if mu and mu != username and mrole in ("can_edit", "view_only"):
                    conn.execute(
                        text(
                            "INSERT INTO library_space_members (space_id, username, role, added_at)"
                            " VALUES (:sid, :u, :r, :at) ON CONFLICT (space_id, username)"
                            " DO UPDATE SET role = EXCLUDED.role"
                        ),
                        {"sid": sid, "u": mu, "r": mrole, "at": now},
                    )
        return self.space_permission(username, sid, is_admin=False)

    def list_space_members(self, space_id: str) -> list[dict]:
        snap = directory_snapshot(self.engine)
        umap = {u["username"]: u for u in snap.get("users") or []}
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT username, role, added_at FROM library_space_members"
                    " WHERE space_id = :sid ORDER BY added_at ASC"
                ),
                {"sid": space_id},
            ).all()
        return [
            {
                "username": r.username,
                "real_name": (umap.get(r.username) or {}).get("real_name") or r.username,
                "dept_path": (umap.get(r.username) or {}).get("dept_path") or "",
                "role": r.role,
                "added_at": r.added_at,
            }
            for r in rows
        ]

    def upsert_space_member(self, space_id: str, member_user: str, role: str) -> None:
        if role not in ("can_edit", "view_only"):
            raise ValueError("成员权限仅支持 can_edit（可编辑）或 view_only（仅查看）")
        mu = str(member_user or "").strip()
        if not mu:
            raise ValueError("成员账号不能为空")
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO library_space_members (space_id, username, role, added_at)"
                    " VALUES (:sid, :u, :r, :at)"
                    " ON CONFLICT (space_id, username) DO UPDATE SET role = EXCLUDED.role"
                ),
                {"sid": space_id, "u": mu, "r": role, "at": _now_iso()},
            )

    def remove_space_member(self, space_id: str, member_user: str) -> bool:
        with self.engine.begin() as conn:
            n = conn.execute(
                text("DELETE FROM library_space_members WHERE space_id = :sid AND username = :u"),
                {"sid": space_id, "u": member_user},
            ).rowcount
        return bool(n)

    # ---- 文档 CRUD、版本控制、评论与检索 ----

    def create_doc(
        self,
        username: str,
        *,
        space_id: str,
        parent_id: str = "",
        is_folder: bool = False,
        title: str,
        ext: str = "",
        raw_bytes: bytes = b"",
        content_text: str = "",
        source: str = "online",
        artifact_path: str = "",
        artifact_session_id: str = "",
        is_admin: bool = False,
    ) -> dict:
        perm = self.space_permission(username, space_id, is_admin=is_admin)
        if not perm:
            raise PermissionError("无权访问该资料空间")
        if not perm["can_edit"]:
            raise PermissionError("当前空间为只读权限，无法新建或上传文档")
        clean_title = str(title or "").strip()[:240]
        if not clean_title:
            raise ValueError("文档或目录名称不能为空")
        if len(raw_bytes) > _MAX_DOC_BYTES:
            raise ValueError("单文件大小不能超过 25MB")

        if is_folder:
            doc_ext = ""
            extracted = ""
            b64 = ""
            sz = 0
        else:
            doc_ext = (ext or _ext_of(clean_title) or ".md").lower()
            if not clean_title.lower().endswith(doc_ext):
                clean_title = clean_title + doc_ext
            if doc_ext in (".docx", ".xlsx", ".pptx") and not raw_bytes:
                stem = clean_title[: -len(doc_ext)]
                if doc_ext == ".docx":
                    raw_bytes = build_blank_docx(stem, content_text)
                elif doc_ext == ".xlsx":
                    raw_bytes = build_blank_xlsx(stem)
                else:
                    raw_bytes = build_blank_pptx(stem)
            extracted = extract_structured_markdown(doc_ext, raw_bytes, content_text)
            if doc_ext in (".html", ".htm") and not raw_bytes and content_text:
                raw_html_bytes = content_text.encode("utf-8")
                sz = len(raw_html_bytes)
                b64 = base64.b64encode(raw_html_bytes).decode("ascii")
            elif doc_ext == ".csv" and (raw_bytes or content_text):
                raw_csv = strip_base64_noise(
                    raw_bytes.decode("utf-8-sig", errors="replace") if raw_bytes else content_text
                ).strip()
                extracted = raw_csv
                raw_csv_bytes = raw_csv.encode("utf-8")
                sz = len(raw_csv_bytes)
                b64 = base64.b64encode(raw_csv_bytes).decode("ascii")
            elif doc_ext in (".md", ".csv", ".txt", ".html", ".htm") and not raw_bytes:
                sz = len(extracted.encode("utf-8"))
                b64 = ""
            else:
                sz = len(raw_bytes)
                b64 = base64.b64encode(raw_bytes).decode("ascii") if raw_bytes else ""

        doc_id = "doc-" + secrets.token_hex(8)
        now = _now_iso()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO library_docs"
                    " (id, space_id, parent_id, is_folder, title, ext, mime_type, size_bytes,"
                    "  source, artifact_path, artifact_session_id, content_text, blob_b64,"
                    "  version_no, created_by, updated_by, created_at, updated_at, is_deleted)"
                    " VALUES (:id, :sid, :pid, :isf, :title, :ext, :mime, :sz,"
                    "  :src, :apath, :asid, :txt, :b64, 1, :u, :u, :at, :at, 0)"
                ),
                {
                    "id": doc_id,
                    "sid": space_id,
                    "pid": str(parent_id or "").strip(),
                    "isf": 1 if is_folder else 0,
                    "title": clean_title,
                    "ext": doc_ext,
                    "mime": "" if is_folder else _mime_of(doc_ext),
                    "sz": sz,
                    "src": source,
                    "apath": _sanitize_artifact_rel_path(artifact_path),
                    "asid": str(artifact_session_id or "")[:120],
                    "txt": extracted,
                    "b64": b64,
                    "u": username,
                    "at": now,
                },
            )
            if not is_folder:
                ver_note = (
                    "对话生成归档"
                    if source in _AI_ARTIFACT_SOURCES
                    else ("对话上传附件" if source == "chat_upload" else "初始创建")
                )
                conn.execute(
                    text(
                        "INSERT INTO library_doc_versions"
                        " (doc_id, version_no, content_text, blob_b64, size_bytes, note, editor, created_at)"
                        " VALUES (:id, 1, :txt, :b64, :sz, :note, :u, :at)"
                    ),
                    {
                        "id": doc_id,
                        "txt": extracted,
                        "b64": b64,
                        "sz": sz,
                        "note": ver_note,
                        "u": username,
                        "at": now,
                    },
                )
                index_md = (
                    extract_structured_markdown(".csv", extracted.encode("utf-8"), "")
                    if doc_ext == ".csv"
                    else extracted
                )
                self._reindex_doc_conn(conn, doc_id, space_id, index_md)
        return self.get_doc(username, doc_id, is_admin=is_admin, record_view=False)

    def sync_chat_artifact(
        self,
        username: str,
        *,
        artifact_path: str,
        title: str,
        raw_bytes: bytes,
        session_id: str = "",
        source: str = "ai_artifact",
    ) -> dict:
        """幂等归集实例工作空间/工作根目录生成的 AI 对话产物（ai_artifact）或对话框上传附件（chat_upload）。"""
        raw_src = str(source or "ai_artifact").strip().lower() or "ai_artifact"
        if raw_src not in (*_AI_ARTIFACT_SOURCES, "chat_upload"):
            raise ValueError("不支持的同步来源类型")
        sync_source = "chat_upload" if raw_src == "chat_upload" else "ai_artifact"

        personal_id = self.ensure_user_spaces(username)
        clean_title = os.path.basename(str(title or "").replace("\\", "/").strip()) or "未命名文件"
        apath = _sanitize_artifact_rel_path(artifact_path or clean_title) or clean_title[:400]
        ext = _ext_of(clean_title) or _ext_of(apath)
        if not ext and sync_source == "chat_upload":
            ext = _any_safe_ext(clean_title) or _any_safe_ext(apath) or ".txt"
        if not ext:
            raise ValueError("不支持的对话产物扩展名")

        with self.engine.connect() as conn:
            if sync_source == "chat_upload":
                existing = conn.execute(
                    text(
                        "SELECT id, size_bytes, blob_b64 FROM library_docs"
                        " WHERE space_id = :sid AND source = 'chat_upload'"
                        " AND artifact_path = :ap AND is_deleted = 0"
                    ),
                    {"sid": personal_id, "ap": apath},
                ).first()
            else:
                existing = conn.execute(
                    text(
                        "SELECT id, size_bytes, blob_b64 FROM library_docs"
                        " WHERE space_id = :sid AND source IN ('ai_artifact', 'chat_artifact')"
                        " AND artifact_path = :ap AND is_deleted = 0"
                    ),
                    {"sid": personal_id, "ap": apath},
                ).first()

        b64 = base64.b64encode(raw_bytes).decode("ascii")
        csv_norm_b64 = ""
        if ext == ".csv" and raw_bytes:
            norm_csv = strip_base64_noise(raw_bytes.decode("utf-8-sig", errors="replace")).strip()
            csv_norm_b64 = base64.b64encode(norm_csv.encode("utf-8")).decode("ascii")

        if existing:
            if existing.blob_b64 == b64 or (csv_norm_b64 and existing.blob_b64 == csv_norm_b64):
                return self.get_doc(username, existing.id, record_view=False)
            return self.update_doc(
                username,
                existing.id,
                raw_bytes=raw_bytes,
                note="对话上传附件更新" if sync_source == "chat_upload" else "对话产物更新",
            )
        return self.create_doc(
            username,
            space_id=personal_id,
            title=clean_title,
            ext=ext,
            raw_bytes=raw_bytes,
            source=sync_source,
            artifact_path=apath,
            artifact_session_id=session_id,
        )

    def copy_doc(
        self,
        username: str,
        doc_id: str,
        *,
        title: str | None = None,
        is_admin: bool = False,
    ) -> dict:
        """将任意已授权可读文档（如母版库或团队空间文档）复制为本人「我的资料」中的独立可编辑 v1 副本。"""
        src = self.get_doc(username, doc_id, is_admin=is_admin, include_blob=True, record_view=False)
        if not src:
            raise LookupError("文档不存在")
        if src["is_folder"]:
            raise ValueError("不支持直接复制文件夹")

        personal_id = self.ensure_user_spaces(username)
        doc_ext = src["ext"] or _ext_of(src["title"]) or ".md"
        if isinstance(title, str) and title.strip():
            clean_title = title.strip()[:240]
            if not clean_title.lower().endswith(doc_ext):
                clean_title = clean_title + doc_ext
        else:
            base_title = src["title"]
            stem = base_title[: -len(doc_ext)] if base_title.lower().endswith(doc_ext) else base_title
            with self.engine.connect() as conn:
                exists_same = conn.execute(
                    text(
                        "SELECT 1 FROM library_docs"
                        " WHERE space_id = :sid AND title = :t AND is_deleted = 0"
                    ),
                    {"sid": personal_id, "t": base_title},
                ).first()
            clean_title = f"{stem}（副本）{doc_ext}" if (src["space_id"] == personal_id or exists_same) else base_title

        new_id = "doc-" + secrets.token_hex(8)
        now = _now_iso()
        b64 = src.get("blob_b64") or ""
        txt = src.get("content_text") or ""
        sz = int(src.get("size_bytes") or 0)
        index_md = (
            extract_structured_markdown(".csv", txt.encode("utf-8"), "")
            if doc_ext == ".csv"
            else txt
        )
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO library_docs"
                    " (id, space_id, parent_id, is_folder, title, ext, mime_type, size_bytes,"
                    "  source, artifact_path, artifact_session_id, content_text, blob_b64,"
                    "  version_no, created_by, updated_by, created_at, updated_at, is_deleted)"
                    " VALUES (:id, :sid, '', 0, :title, :ext, :mime, :sz,"
                    "  'copy', '', '', :txt, :b64, 1, :u, :u, :at, :at, 0)"
                ),
                {
                    "id": new_id,
                    "sid": personal_id,
                    "title": clean_title,
                    "ext": doc_ext,
                    "mime": src.get("mime_type") or _mime_of(doc_ext),
                    "sz": sz,
                    "txt": txt,
                    "b64": b64,
                    "u": username,
                    "at": now,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO library_doc_versions"
                    " (doc_id, version_no, content_text, blob_b64, size_bytes, note, editor, created_at)"
                    " VALUES (:id, 1, :txt, :b64, :sz, :note, :u, :at)"
                ),
                {
                    "id": new_id,
                    "txt": txt,
                    "b64": b64,
                    "sz": sz,
                    "note": f"复制自《{src['title']}》"[:200],
                    "u": username,
                    "at": now,
                },
            )
            self._reindex_doc_conn(conn, new_id, personal_id, index_md)
        return self.get_doc(username, new_id, is_admin=is_admin, record_view=False)

    def get_doc(
        self,
        username: str,
        doc_id: str,
        *,
        is_admin: bool = False,
        include_blob: bool = False,
        record_view: bool = True,
    ) -> dict | None:
        with self.engine.connect() as conn:
            r = conn.execute(
                text(
                    "SELECT id, space_id, parent_id, is_folder, title, ext, mime_type,"
                    " size_bytes, source, artifact_path, artifact_session_id,"
                    " content_text, blob_b64, version_no, created_by, updated_by,"
                    " created_at, updated_at, is_deleted"
                    " FROM library_docs WHERE id = :id AND is_deleted = 0"
                ),
                {"id": doc_id},
            ).first()
            if not r:
                return None
        perm = self.space_permission(username, r.space_id, is_admin=is_admin)
        if not perm:
            raise PermissionError("无权访问该文档")

        now = _now_iso()
        if record_view and not r.is_folder:
            with self.engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO library_user_views (username, doc_id, viewed_at)"
                        " VALUES (:u, :d, :at) ON CONFLICT (username, doc_id)"
                        " DO UPDATE SET viewed_at = EXCLUDED.viewed_at"
                    ),
                    {"u": username, "d": doc_id, "at": now},
                )

        with self.engine.connect() as conn:
            starred = bool(
                conn.execute(
                    text("SELECT 1 FROM library_user_stars WHERE username = :u AND doc_id = :d"),
                    {"u": username, "d": doc_id},
                ).first()
            )
            versions = [
                {
                    "version_no": vr.version_no,
                    "size_bytes": vr.size_bytes,
                    "note": vr.note or "",
                    "editor": vr.editor or "",
                    "created_at": vr.created_at or "",
                }
                for vr in conn.execute(
                    text(
                        "SELECT version_no, size_bytes, note, editor, created_at"
                        " FROM library_doc_versions WHERE doc_id = :d ORDER BY version_no DESC LIMIT 30"
                    ),
                    {"d": doc_id},
                )
            ]
            comments = [
                {
                    "id": cr.id,
                    "author": cr.author,
                    "quote_text": cr.quote_text or "",
                    "comment_text": cr.comment_text,
                    "resolved": bool(cr.resolved),
                    "created_at": cr.created_at or "",
                }
                for cr in conn.execute(
                    text(
                        "SELECT id, author, quote_text, comment_text, resolved, created_at"
                        " FROM library_doc_comments WHERE doc_id = :d ORDER BY id ASC"
                    ),
                    {"d": doc_id},
                )
            ]

        pmode = _preview_mode_of(r.ext or "", bool(r.is_folder))
        disp_title, tpl_desc = _template_meta_for(r.id, r.title, r.ext or "", r.space_id)
        out = {
            "id": r.id,
            "space_id": r.space_id,
            "space_name": perm["name"],
            "space_kind": perm["kind"],
            "space_type": perm["kind"],
            "can_edit": perm["can_edit"],
            "parent_id": r.parent_id or "",
            "is_folder": bool(r.is_folder),
            "title": r.title,
            "display_title": disp_title,
            "description": tpl_desc,
            "ext": r.ext or "",
            "mime_type": r.mime_type or "",
            "preview_mode": pmode,
            "size_bytes": int(r.size_bytes or 0),
            "source": r.source or "online",
            "artifact_path": _sanitize_artifact_rel_path(r.artifact_path or ""),
            "is_artifact": _is_ai_artifact_row(r.source, r.artifact_path),
            "artifact_session_id": r.artifact_session_id or "",
            "content_text": r.content_text or "",
            "version_no": int(r.version_no or 1),
            "created_by": r.created_by or "",
            "updated_by": r.updated_by or "",
            "created_at": r.created_at or "",
            "updated_at": r.updated_at or "",
            "starred": starred,
            "versions": versions,
            "comments": comments,
        }
        if pmode == "card_only":
            out["preview_html"] = ""
        if include_blob:
            out["blob_b64"] = r.blob_b64 or ""
        return out

    def update_doc(
        self,
        username: str,
        doc_id: str,
        *,
        title: str | None = None,
        content_text: str | None = None,
        raw_bytes: bytes | None = None,
        base_version: int | None = None,
        note: str = "",
        auto_save: bool = False,
        is_admin: bool = False,
    ) -> dict:
        cur = self.get_doc(username, doc_id, is_admin=is_admin, include_blob=True, record_view=False)
        if not cur:
            raise LookupError("文档不存在")
        if not cur["can_edit"]:
            raise PermissionError("当前空间仅查看权限，不可修改文档")
        if base_version is not None and int(base_version) != cur["version_no"]:
            raise ValueError(
                f"检测到团队成员刚刚保存了新版本（v{cur['version_no']}），请先刷新合并最新内容后再提交"
            )

        next_title = title.strip()[:240] if isinstance(title, str) and title.strip() else cur["title"]
        ext = cur["ext"]
        if raw_bytes is not None:
            if len(raw_bytes) > _MAX_DOC_BYTES:
                raise ValueError("替换文件大小超过 25MB")
            if ext == ".csv":
                raw_csv = strip_base64_noise(raw_bytes.decode("utf-8-sig", errors="replace")).strip()
                raw_csv_bytes = raw_csv.encode("utf-8")
                next_b64 = base64.b64encode(raw_csv_bytes).decode("ascii")
                next_text = raw_csv
                next_size = len(raw_csv_bytes)
            else:
                next_b64 = base64.b64encode(raw_bytes).decode("ascii")
                next_text = extract_structured_markdown(ext, raw_bytes, "")
                next_size = len(raw_bytes)
        elif content_text is not None:
            next_text = extract_structured_markdown(ext, b"", content_text)
            if ext == ".csv":
                # CSV 在线表格保持原始 CSV 文本可回读编辑，同时用 Markdown 表格建分块索引
                raw_csv = strip_base64_noise(content_text).strip()
                next_b64 = base64.b64encode(raw_csv.encode("utf-8")).decode("ascii")
                next_text = raw_csv
                next_size = len(raw_csv.encode("utf-8"))
            else:
                next_b64 = ""
                next_size = len(next_text.encode("utf-8"))
        else:
            next_text = cur["content_text"]
            next_b64 = cur["blob_b64"]
            next_size = cur["size_bytes"]

        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        clean_note = str(note or ("自动保存" if auto_save else "在线协同保存"))[:200]
        is_continuous_auto = bool(auto_save or clean_note.startswith(("自动保存", "自动暂存")))
        index_md = (
            extract_structured_markdown(".csv", next_text.encode("utf-8"), "")
            if ext == ".csv"
            else next_text
        )
        with self.engine.begin() as conn:
            latest_ver = None
            if not cur["is_folder"]:
                latest_ver = conn.execute(
                    text(
                        "SELECT version_no, content_text, blob_b64, editor, created_at"
                        " FROM library_doc_versions WHERE doc_id = :id"
                        " ORDER BY version_no DESC LIMIT 1"
                    ),
                    {"id": doc_id},
                ).first()
                if latest_ver is None:
                    init_ver = max(1, int(cur["version_no"] or 1))
                    conn.execute(
                        text(
                            "INSERT INTO library_doc_versions"
                            " (doc_id, version_no, content_text, blob_b64, size_bytes, note, editor, created_at)"
                            " VALUES (:id, :ver, :txt, :b64, :sz, '初始创建', :u, :at)"
                        ),
                        {
                            "id": doc_id,
                            "ver": init_ver,
                            "txt": cur["content_text"] or "",
                            "b64": cur["blob_b64"] or "",
                            "sz": int(cur["size_bytes"] or 0),
                            "u": cur["created_by"] or username,
                            "at": cur["created_at"] or now,
                        },
                    )
                    latest_ver = conn.execute(
                        text(
                            "SELECT version_no, content_text, blob_b64, editor, created_at"
                            " FROM library_doc_versions WHERE doc_id = :id"
                            " ORDER BY version_no DESC LIMIT 1"
                        ),
                        {"id": doc_id},
                    ).first()

            # 若云文档正文、二进制内容与标题均未发生任何变化，直接幂等返回当前版本（不刷冗余空版本）
            if (
                not cur["is_folder"]
                and latest_ver is not None
                and raw_bytes is None
                and content_text is not None
                and next_text == (latest_ver.content_text or "")
                and next_title == cur["title"]
            ):
                return self.get_doc(username, doc_id, is_admin=is_admin, record_view=False)

            # 连续自动保存合并（<15 秒且最新已产生 >=v2，永不覆盖 v1 初始版本以保可回滚）
            merge_into_latest = False
            if (
                not cur["is_folder"]
                and is_continuous_auto
                and raw_bytes is None
                and content_text is not None
                and latest_ver is not None
                and int(latest_ver.version_no or 1) >= 2
                and (latest_ver.editor or "") == username
                and latest_ver.created_at
            ):
                try:
                    prev_dt = datetime.fromisoformat(str(latest_ver.created_at).replace("Z", "+00:00"))
                    if prev_dt.tzinfo is None:
                        prev_dt = prev_dt.replace(tzinfo=timezone.utc)
                    if 0 <= (now_dt - prev_dt).total_seconds() < 15.0:
                        merge_into_latest = True
                except ValueError:
                    merge_into_latest = False

            if base_version is not None:
                expected_ver = int(base_version)
                next_ver = expected_ver if merge_into_latest else (expected_ver + 1)
                upd = conn.execute(
                    text(
                        "UPDATE library_docs SET title = :title, content_text = :txt,"
                        " blob_b64 = :b64, size_bytes = :sz, version_no = :ver,"
                        " updated_by = :u, updated_at = :at"
                        " WHERE id = :id AND is_deleted = 0 AND version_no = :base"
                    ),
                    {
                        "title": next_title,
                        "txt": next_text,
                        "b64": next_b64,
                        "sz": next_size,
                        "ver": next_ver,
                        "u": username,
                        "at": now,
                        "id": doc_id,
                        "base": expected_ver,
                    },
                )
                if upd.rowcount == 0:
                    latest_row = conn.execute(
                        text("SELECT version_no, is_deleted FROM library_docs WHERE id = :id"),
                        {"id": doc_id},
                    ).first()
                    if not latest_row or int(latest_row.is_deleted or 0):
                        raise LookupError("文档不存在")
                    raise ValueError(
                        f"检测到团队成员刚刚保存了新版本（v{int(latest_row.version_no or 1)}），请先刷新合并最新内容后再提交"
                    )
            else:
                cur_row = conn.execute(
                    text("SELECT version_no, is_deleted FROM library_docs WHERE id = :id"),
                    {"id": doc_id},
                ).first()
                if not cur_row or int(cur_row.is_deleted or 0):
                    raise LookupError("文档不存在")
                cur_ver_no = int(cur_row.version_no or 1)
                next_ver = cur_ver_no if merge_into_latest else (cur_ver_no + 1)
                conn.execute(
                    text(
                        "UPDATE library_docs SET title = :title, content_text = :txt,"
                        " blob_b64 = :b64, size_bytes = :sz, version_no = :ver,"
                        " updated_by = :u, updated_at = :at WHERE id = :id AND is_deleted = 0"
                    ),
                    {
                        "title": next_title,
                        "txt": next_text,
                        "b64": next_b64,
                        "sz": next_size,
                        "ver": next_ver,
                        "u": username,
                        "at": now,
                        "id": doc_id,
                    },
                )
            if not cur["is_folder"]:
                if merge_into_latest:
                    conn.execute(
                        text(
                            "UPDATE library_doc_versions"
                            " SET content_text = :txt, blob_b64 = :b64, size_bytes = :sz,"
                            "     note = :note, editor = :u, created_at = :at"
                            " WHERE doc_id = :id AND version_no = :ver"
                        ),
                        {
                            "id": doc_id,
                            "ver": next_ver,
                            "txt": next_text,
                            "b64": next_b64,
                            "sz": next_size,
                            "note": clean_note,
                            "u": username,
                            "at": now,
                        },
                    )
                else:
                    conn.execute(
                        text(
                            "INSERT INTO library_doc_versions"
                            " (doc_id, version_no, content_text, blob_b64, size_bytes, note, editor, created_at)"
                            " VALUES (:id, :ver, :txt, :b64, :sz, :note, :u, :at)"
                        ),
                        {
                            "id": doc_id,
                            "ver": next_ver,
                            "txt": next_text,
                            "b64": next_b64,
                            "sz": next_size,
                            "note": clean_note,
                            "u": username,
                            "at": now,
                        },
                    )
                self._reindex_doc_conn(conn, doc_id, cur["space_id"], index_md)
        return self.get_doc(username, doc_id, is_admin=is_admin, record_view=False)

    def rollback_doc(self, username: str, doc_id: str, target_version: int, *, is_admin: bool = False) -> dict:
        cur = self.get_doc(username, doc_id, is_admin=is_admin, record_view=False)
        if not cur:
            raise LookupError("文档不存在")
        if not cur["can_edit"]:
            raise PermissionError("无编辑回滚权限")
        with self.engine.connect() as conn:
            vr = conn.execute(
                text(
                    "SELECT content_text, blob_b64, size_bytes FROM library_doc_versions"
                    " WHERE doc_id = :d AND version_no = :v"
                ),
                {"d": doc_id, "v": int(target_version)},
            ).first()
        if not vr:
            raise LookupError(f"未找到历史版本 v{target_version}")
        next_ver = cur["version_no"] + 1
        now = _now_iso()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE library_docs SET content_text = :txt, blob_b64 = :b64,"
                    " size_bytes = :sz, version_no = :ver, updated_by = :u, updated_at = :at"
                    " WHERE id = :id"
                ),
                {
                    "txt": vr.content_text,
                    "b64": vr.blob_b64,
                    "sz": vr.size_bytes,
                    "ver": next_ver,
                    "u": username,
                    "at": now,
                    "id": doc_id,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO library_doc_versions"
                    " (doc_id, version_no, content_text, blob_b64, size_bytes, note, editor, created_at)"
                    " VALUES (:id, :ver, :txt, :b64, :sz, :note, :u, :at)"
                ),
                {
                    "id": doc_id,
                    "ver": next_ver,
                    "txt": vr.content_text,
                    "b64": vr.blob_b64,
                    "sz": vr.size_bytes,
                    "note": f"从 v{target_version} 回滚恢复",
                    "u": username,
                    "at": now,
                },
            )
            self._reindex_doc_conn(conn, doc_id, cur["space_id"], vr.content_text)
        return self.get_doc(username, doc_id, is_admin=is_admin, record_view=False)

    def delete_doc(self, username: str, doc_id: str, *, is_admin: bool = False) -> dict:
        cur = self.get_doc(username, doc_id, is_admin=is_admin, record_view=False)
        if not cur:
            raise LookupError("文档不存在")
        if not cur["can_edit"]:
            raise PermissionError("无删除权限")
        now = _now_iso()
        with self.engine.begin() as conn:
            to_delete = [doc_id]
            if cur["is_folder"]:
                children_map: dict[str, list[str]] = {}
                for r in conn.execute(
                    text(
                        "SELECT id, parent_id FROM library_docs"
                        " WHERE space_id = :sid AND is_deleted = 0"
                    ),
                    {"sid": cur["space_id"]},
                ):
                    pid = str(r.parent_id or "")
                    children_map.setdefault(pid, []).append(str(r.id))
                queue = list(children_map.get(doc_id, []))
                seen_ids = set(to_delete)
                while queue:
                    cid = queue.pop(0)
                    if cid in seen_ids:
                        continue
                    seen_ids.add(cid)
                    to_delete.append(cid)
                    queue.extend(children_map.get(cid, []))

            ph = ", ".join(f":d_{i}" for i in range(len(to_delete)))
            d_params = {f"d_{i}": did for i, did in enumerate(to_delete)}
            conn.execute(
                text(f"UPDATE library_docs SET is_deleted = 1, updated_at = :at WHERE id IN ({ph})"),
                {"at": now, **d_params},
            )
            conn.execute(
                text(f"DELETE FROM library_doc_chunks WHERE doc_id IN ({ph})"),
                d_params,
            )
        return {**cur, "deleted_count": len(to_delete)}

    def add_comment(
        self, username: str, doc_id: str, *, quote_text: str = "", comment_text: str, is_admin: bool = False
    ) -> dict:
        cur = self.get_doc(username, doc_id, is_admin=is_admin, record_view=False)
        if not cur:
            raise LookupError("文档不存在")
        body = str(comment_text or "").strip()[:1000]
        if not body:
            raise ValueError("评论内容不能为空")
        now = _now_iso()
        params = {
            "d": doc_id,
            "u": username,
            "qt": str(quote_text or "").strip()[:400],
            "ct": body,
            "at": now,
        }
        with self.engine.begin() as conn:
            if self.engine.dialect.name == "postgresql":
                cid = conn.execute(
                    text(
                        "INSERT INTO library_doc_comments"
                        " (doc_id, author, quote_text, comment_text, resolved, created_at)"
                        " VALUES (:d, :u, :qt, :ct, 0, :at) RETURNING id"
                    ),
                    params,
                ).scalar()
            else:
                res = conn.execute(
                    text(
                        "INSERT INTO library_doc_comments"
                        " (doc_id, author, quote_text, comment_text, resolved, created_at)"
                        " VALUES (:d, :u, :qt, :ct, 0, :at)"
                    ),
                    params,
                )
                cid = res.lastrowid
        return {
            "id": int(cid or 0),
            "author": username,
            "quote_text": params["qt"],
            "comment_text": body,
            "resolved": False,
            "created_at": now,
        }

    def set_comment_resolved(self, username: str, comment_id: int, resolved: bool, *, is_admin: bool = False) -> bool:
        with self.engine.connect() as conn:
            cr = conn.execute(
                text("SELECT doc_id FROM library_doc_comments WHERE id = :id"),
                {"id": int(comment_id)},
            ).first()
        if not cr:
            return False
        cur = self.get_doc(username, cr.doc_id, is_admin=is_admin, record_view=False)
        if not cur:
            raise PermissionError("无权操作该评论")
        with self.engine.begin() as conn:
            conn.execute(
                text("UPDATE library_doc_comments SET resolved = :r WHERE id = :id"),
                {"r": 1 if resolved else 0, "id": int(comment_id)},
            )
        return True

    def set_star(self, username: str, doc_id: str, starred: bool, *, is_admin: bool = False) -> bool:
        cur = self.get_doc(username, doc_id, is_admin=is_admin, record_view=False)
        if not cur:
            raise LookupError("文档不存在")
        with self.engine.begin() as conn:
            if starred:
                conn.execute(
                    text(
                        "INSERT INTO library_user_stars (username, doc_id, created_at)"
                        " VALUES (:u, :d, :at) ON CONFLICT (username, doc_id) DO NOTHING"
                    ),
                    {"u": username, "d": doc_id, "at": _now_iso()},
                )
            else:
                conn.execute(
                    text("DELETE FROM library_user_stars WHERE username = :u AND doc_id = :d"),
                    {"u": username, "d": doc_id},
                )
        return starred

    def list_docs(
        self,
        username: str,
        *,
        view: str = "space",
        space_id: str = "",
        parent_id: str | None = None,
        source_filter: str = "all",
        q: str = "",
        ext_filter: str = "",
        is_admin: bool = False,
        limit: int = 200,
    ) -> list[dict]:
        spaces = self.accessible_spaces(username, is_admin=is_admin)
        space_map = {s["id"]: s for s in spaces}
        if not space_map:
            return []

        sids = list(space_map.keys())
        ph = ", ".join(f":s_{i}" for i in range(len(sids)))
        params: dict = {f"s_{i}": sid for i, sid in enumerate(sids)}
        params["u"] = username
        params["n"] = max(1, min(int(limit), 500))

        clauses = [f"d.space_id IN ({ph})", "d.is_deleted = 0"]
        order_by = "d.is_folder DESC, d.updated_at DESC"

        if view == "space":
            target_sid = space_id or f"sp-personal-{username}"
            if target_sid not in space_map:
                raise PermissionError("无权访问该空间")
            params["target_sid"] = target_sid
            is_personal = space_map[target_sid]["kind"] == "personal"
            sf = (source_filter or "all").strip().lower()
            if is_personal and sf == "artifacts":
                clauses.append("d.space_id = :target_sid")
                clauses.append("d.source <> 'chat_upload'")
                clauses.append("(d.source IN ('ai_artifact', 'chat_artifact') OR d.artifact_path <> '')")
                clauses.append("d.is_folder = 0")
                order_by = "d.updated_at DESC"
            elif is_personal and sf == "mine":
                personal_mine_conds = [
                    "d.space_id = :target_sid",
                    "d.source NOT IN ('ai_artifact', 'chat_artifact', 'builtin')",
                    "NOT (d.artifact_path <> '' AND d.source NOT IN ('chat_upload', 'manual', 'online', 'upload', 'template_copy', 'copy'))",
                ]
                if parent_id:
                    if not q:
                        personal_mine_conds.append("d.parent_id = :pid")
                        params["pid"] = parent_id
                    clauses.append("(" + " AND ".join(personal_mine_conds) + ")")
                else:
                    if parent_id is not None and not q:
                        personal_mine_conds.append("(d.parent_id = '' OR d.source = 'chat_upload')")
                    personal_branch = "(" + " AND ".join(personal_mine_conds) + ")"
                    shared_team_sids = [
                        sid for sid, sp in space_map.items() if sp["kind"] in ("dept", "team")
                    ]
                    if shared_team_sids:
                        sh_ph = ", ".join(f":sh_{i}" for i in range(len(shared_team_sids)))
                        for i, sid in enumerate(shared_team_sids):
                            params[f"sh_{i}"] = sid
                        shared_branch = (
                            f"(d.space_id IN ({sh_ph}) AND d.created_by = :u AND d.is_folder = 0)"
                        )
                        clauses.append(f"({personal_branch} OR {shared_branch})")
                    else:
                        clauses.append(personal_branch)
            else:
                clauses.append("d.space_id = :target_sid")
                if parent_id is not None and not q:
                    if is_personal and parent_id == "":
                        clauses.append(
                            "(d.parent_id = '' OR d.artifact_path <> '' OR d.source IN ('ai_artifact', 'chat_artifact', 'chat_upload'))"
                        )
                    else:
                        clauses.append("d.parent_id = :pid")
                        params["pid"] = parent_id
        elif view == "artifacts":
            clauses.append("d.source <> 'chat_upload'")
            clauses.append("(d.source IN ('ai_artifact', 'chat_artifact') OR d.artifact_path <> '')")
            clauses.append("d.is_folder = 0")
            order_by = "d.updated_at DESC"
        elif view == "starred":
            clauses.append("EXISTS (SELECT 1 FROM library_user_stars st WHERE st.username = :u AND st.doc_id = d.id)")
            order_by = "d.updated_at DESC"
        elif view == "shared":
            clauses.append("d.space_id <> :my_sp")
            clauses.append("d.is_folder = 0")
            params["my_sp"] = f"sp-personal-{username}"
            order_by = "d.updated_at DESC"
        elif view == "recent":
            clauses.append("d.is_folder = 0")
            order_by = "COALESCE((SELECT v.viewed_at FROM library_user_views v WHERE v.username = :u AND v.doc_id = d.id), d.updated_at) DESC"
        elif view == "templates":
            clauses.append("d.is_folder = 0")
            clauses.append("d.ext IN ('.docx', '.pptx', '.xlsx', '.md')")
            order_by = "CASE WHEN d.space_id = 'sp-company-templates' THEN 0 ELSE 1 END, d.updated_at DESC"

        if ext_filter:
            clauses.append("d.ext = :ext")
            params["ext"] = ext_filter.lower()

        if q:
            clauses.append("(LOWER(d.title) LIKE :q OR LOWER(d.content_text) LIKE :q)")
            params["q"] = f"%{q.lower()}%"

        where_sql = " WHERE " + " AND ".join(clauses)
        with self.engine.connect() as conn:
            starred_ids = {
                r.doc_id
                for r in conn.execute(
                    text("SELECT doc_id FROM library_user_stars WHERE username = :u"),
                    {"u": username},
                )
            }
            rows = conn.execute(
                text(
                    "SELECT d.id, d.space_id, d.parent_id, d.is_folder, d.title, d.ext,"
                    " d.size_bytes, d.source, d.artifact_path, d.artifact_session_id, d.version_no,"
                    " d.created_by, d.updated_by, d.created_at, d.updated_at"
                    f" FROM library_docs d{where_sql} ORDER BY {order_by} LIMIT :n"
                ),
                params,
            ).all()

        out = []
        for r in rows:
            disp_title, tpl_desc = _template_meta_for(r.id, r.title, r.ext or "", r.space_id)
            out.append(
                {
                    "id": r.id,
                    "space_id": r.space_id,
                    "space_name": space_map[r.space_id]["name"],
                    "space_kind": space_map[r.space_id]["kind"],
                    "space_type": space_map[r.space_id]["kind"],
                    "can_edit": space_map[r.space_id]["can_edit"],
                    "parent_id": r.parent_id or "",
                    "is_folder": bool(r.is_folder),
                    "title": r.title,
                    "display_title": disp_title,
                    "description": tpl_desc,
                    "ext": r.ext or "",
                    "preview_mode": _preview_mode_of(r.ext or "", bool(r.is_folder)),
                    "size_bytes": int(r.size_bytes or 0),
                    "source": r.source or "online",
                    "artifact_path": _sanitize_artifact_rel_path(r.artifact_path or ""),
                    "is_artifact": _is_ai_artifact_row(r.source, r.artifact_path),
                    "artifact_session_id": r.artifact_session_id or "",
                    "version_no": int(r.version_no or 1),
                    "created_by": r.created_by or "",
                    "updated_by": r.updated_by or "",
                    "created_at": r.created_at or "",
                    "updated_at": r.updated_at or "",
                    "starred": r.id in starred_ids,
                }
            )
        return out

    def get_raw_doc_for_onlyoffice(self, doc_id: str) -> dict | None:
        with self.engine.connect() as conn:
            r = conn.execute(
                text(
                    "SELECT id, space_id, is_folder, title, ext, mime_type,"
                    " size_bytes, content_text, blob_b64, version_no"
                    " FROM library_docs WHERE id = :id AND is_deleted = 0"
                ),
                {"id": doc_id},
            ).first()
        if not r or bool(r.is_folder):
            return None
        return {
            "id": r.id,
            "space_id": r.space_id,
            "title": r.title,
            "ext": (r.ext or _ext_of(r.title) or "").lower(),
            "mime_type": r.mime_type or _mime_of(r.ext or ""),
            "size_bytes": int(r.size_bytes or 0),
            "content_text": r.content_text or "",
            "blob_b64": r.blob_b64 or "",
            "version_no": int(r.version_no or 1),
        }

    def apply_onlyoffice_save(
        self,
        doc_id: str,
        *,
        raw_bytes: bytes,
        editor: str = "onlyoffice",
        is_forcesave: bool = False,
    ) -> dict:
        if len(raw_bytes) > _MAX_DOC_BYTES:
            raise ValueError("OnlyOffice 保存文件超过 25MB 上限")
        cur = self.get_raw_doc_for_onlyoffice(doc_id)
        if not cur:
            raise LookupError("文档不存在")
        ext = cur["ext"]
        next_b64 = base64.b64encode(raw_bytes).decode("ascii")
        next_size = len(raw_bytes)
        if ext == ".csv":
            raw_csv = strip_base64_noise(raw_bytes.decode("utf-8-sig", errors="replace")).strip()
            next_text = raw_csv
            index_md = extract_structured_markdown(".csv", raw_csv.encode("utf-8"), "")
        else:
            next_text = extract_structured_markdown(ext, raw_bytes, "")
            index_md = next_text

        now = _now_iso()
        editor_name = str(editor or "onlyoffice").strip()[:120] or "onlyoffice"
        note = "在线协同自动保存" if is_forcesave else "在线协同编辑保存"
        with self.engine.begin() as conn:
            row = conn.execute(
                text("SELECT version_no, is_deleted FROM library_docs WHERE id = :id"),
                {"id": doc_id},
            ).first()
            if not row or int(row.is_deleted or 0):
                raise LookupError("文档不存在")
            next_ver = int(row.version_no or 1) + 1
            conn.execute(
                text(
                    "UPDATE library_docs SET content_text = :txt, blob_b64 = :b64,"
                    " size_bytes = :sz, version_no = :ver, updated_by = :u, updated_at = :at"
                    " WHERE id = :id AND is_deleted = 0"
                ),
                {
                    "txt": next_text,
                    "b64": next_b64,
                    "sz": next_size,
                    "ver": next_ver,
                    "u": editor_name,
                    "at": now,
                    "id": doc_id,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO library_doc_versions"
                    " (doc_id, version_no, content_text, blob_b64, size_bytes, note, editor, created_at)"
                    " VALUES (:id, :ver, :txt, :b64, :sz, :note, :u, :at)"
                ),
                {
                    "id": doc_id,
                    "ver": next_ver,
                    "txt": next_text,
                    "b64": next_b64,
                    "sz": next_size,
                    "note": note,
                    "u": editor_name,
                    "at": now,
                },
            )
            self._reindex_doc_conn(conn, doc_id, cur["space_id"], index_md)
        return {
            "id": doc_id,
            "title": cur["title"],
            "space_id": cur["space_id"],
            "version_no": next_ver,
            "size_bytes": next_size,
        }

    def admin_spaces_summary(self) -> list[dict]:
        """返回公共模板库与全部部门/项目团队知识库的文档统计摘要，供运营管理台知识治理面板展示。"""
        self.ensure()
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT s.id, s.name, s.kind, s.description, s.org_id, s.owner, s.created_at,"
                    " COALESCE(SUM(CASE WHEN d.id IS NOT NULL THEN 1 ELSE 0 END), 0) AS doc_count,"
                    " COALESCE(SUM(CASE WHEN d.id IS NOT NULL THEN d.size_bytes ELSE 0 END), 0) AS total_bytes"
                    " FROM library_spaces s"
                    " LEFT JOIN library_docs d"
                    "   ON d.space_id = s.id AND d.is_deleted = 0 AND d.is_folder = 0"
                    " WHERE s.kind IN ('company_templates', 'dept', 'team')"
                    " GROUP BY s.id, s.name, s.kind, s.description, s.org_id, s.owner, s.created_at"
                    " ORDER BY CASE s.kind"
                    "   WHEN 'company_templates' THEN 0"
                    "   WHEN 'dept' THEN 1"
                    "   ELSE 2"
                    " END, s.created_at DESC, s.name ASC"
                )
            ).all()
        return [
            {
                "id": r.id,
                "name": r.name,
                "kind": r.kind,
                "description": r.description or "",
                "org_id": r.org_id or "",
                "owner": r.owner or "",
                "doc_count": int(r.doc_count or 0),
                "total_bytes": int(r.total_bytes or 0),
                "created_at": r.created_at or "",
            }
            for r in rows
        ]

    def search_chunks(
        self, username: str, query: str, *, space_id: str = "", limit: int = 8, is_admin: bool = False
    ) -> list[dict]:
        """在用户授权可见的所有空间分块中执行关键词 + PostgreSQL FTS 融合检索。"""
        spaces = self.accessible_spaces(username, is_admin=is_admin)
        space_map = {s["id"]: s for s in spaces}
        if space_id:
            if space_id not in space_map:
                raise PermissionError("无权检索该资料空间")
            target_sids = [space_id]
        else:
            target_sids = list(space_map.keys())
        if not target_sids:
            return []

        raw_q = str(query or "").strip()
        if not raw_q:
            return []
        tokens = [t.lower() for t in re.split(r"[\s,，。；;、/|]+", raw_q) if t.strip()][:8]
        if not tokens:
            tokens = [raw_q.lower()]

        ph = ", ".join(f":s_{i}" for i in range(len(target_sids)))
        params: dict = {f"s_{i}": sid for i, sid in enumerate(target_sids)}
        tok_ors = []
        for idx, tok in enumerate(tokens):
            params[f"t_{idx}"] = f"%{tok}%"
            tok_ors.append(
                f"(LOWER(c.heading) LIKE :t_{idx} OR LOWER(c.content) LIKE :t_{idx} OR LOWER(d.title) LIKE :t_{idx})"
            )
        if self.engine.dialect.name == "postgresql":
            params["raw_q"] = raw_q
            tok_ors.append(
                "to_tsvector('simple', coalesce(c.heading, '') || ' ' || coalesce(c.content, ''))"
                " @@ plainto_tsquery('simple', :raw_q)"
            )

        sql = (
            "SELECT c.id, c.doc_id, c.space_id, c.chunk_index, c.heading, c.content, d.title AS doc_title, d.ext"
            " FROM library_doc_chunks c"
            " JOIN library_docs d ON d.id = c.doc_id"
            f" WHERE c.space_id IN ({ph}) AND d.is_deleted = 0"
            f" AND ({' OR '.join(tok_ors)})"
            " LIMIT 80"
        )
        with self.engine.connect() as conn:
            rows = conn.execute(text(sql), params).all()

        scored = []
        for r in rows:
            hay = f"{r.doc_title} {r.heading} {r.content}".lower()
            score = sum(3 if tok in (r.doc_title or "").lower() else (2 if tok in (r.heading or "").lower() else 1)
                        for tok in tokens if tok in hay)
            if raw_q.lower() in hay:
                score += 4
            scored.append(
                (
                    score,
                    {
                        "chunk_id": r.id,
                        "doc_id": r.doc_id,
                        "doc_title": r.doc_title,
                        "ext": r.ext or "",
                        "space_id": r.space_id,
                        "space_name": space_map[r.space_id]["name"],
                        "chunk_index": int(r.chunk_index),
                        "heading": r.heading or "正文",
                        "content": r.content,
                        "snippet": r.content,
                        "citation": f"[出处：《{r.doc_title}》· {r.heading or f'第{r.chunk_index+1}节'}]",
                    },
                )
            )
        scored.sort(key=lambda x: (-x[0], x[1]["doc_id"], x[1]["chunk_index"]))
        return [item for _sc, item in scored[: max(1, min(int(limit), 20))]]


# ---- 平台 MCP 资料库工具集定义 ----

LIBRARY_MCP_TOOLS = [
    {
        "name": "library_search_chunks",
        "description": "在当前员工已授权的「我的资料」、「部门/团队空间」及「公文与 PPT 母版库」中按关键词执行分块全文检索，返回带标准引用出处的原文段落。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "检索关键词或问题短语"},
                "space_id": {"type": "string", "description": "可选：指定资料空间 ID 过滤"},
                "limit": {"type": "integer", "description": "返回最大分块条数（默认 8）"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "library_read_document",
        "description": "读取资料库中某篇已授权文档的完整结构化 Markdown 正文、元信息及容器内部原始文件拉取地址（供公文/PPT 母版下载填充或长文详读）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "doc_id": {"type": "string", "description": "文档 ID（如 doc-tpl-gongwen、doc-tpl-ppt 或检索返回的 doc_id）"},
            },
            "required": ["doc_id"],
        },
    },
    {
        "name": "library_list_templates",
        "description": "列出当前员工可用的「公文与 PPT 母版库」及个人/团队空间内的 .docx / .pptx / .xlsx 标准母版清单与下载方式。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ext": {"type": "string", "description": "可选过滤扩展名，如 .docx 或 .pptx"},
            },
        },
    },
]


def handle_library_mcp_call(
    library: LibraryStore,
    audit,
    username: str,
    tool_name: str,
    arguments: dict,
    platform_internal_url: str = "http://platform:8000",
    *,
    is_admin: bool = False,
) -> dict:
    """执行资料库工具调用，严格按实例令牌属主做权限隔离并记录静态审计。"""
    args = arguments if isinstance(arguments, dict) else {}
    try:
        if tool_name == "library_search_chunks":
            q = str(args.get("query") or "").strip()
            if not q:
                return {"content": [{"type": "text", "text": "错误：query 检索词不能为空"}], "isError": True}
            hits = library.search_chunks(
                username,
                q,
                space_id=str(args.get("space_id") or "").strip(),
                limit=int(args.get("limit") or 8),
                is_admin=is_admin,
            )
            audit.record(username, "library_search", q[:200], {"hits": len(hits)})
            return {
                "content": [{"type": "text", "text": json.dumps({"query": q, "hits": hits}, ensure_ascii=False, indent=2)}],
                "isError": False,
            }

        if tool_name == "library_read_document":
            doc_id = str(args.get("doc_id") or "").strip()
            if doc_id.startswith("sp-"):
                sp_perm = library.space_permission(username, doc_id, is_admin=is_admin)
                if not sp_perm:
                    return {"content": [{"type": "text", "text": f"无权访问或未找到资料空间: {doc_id}"}], "isError": True}
                sp_docs = [
                    {"doc_id": d["id"], "title": d["title"], "ext": d["ext"], "updated_at": d["updated_at"]}
                    for d in library.list_docs(username, view="space", space_id=doc_id, limit=60, is_admin=is_admin)
                    if not d["is_folder"]
                ]
                audit.record(username, "library_read", sp_perm["name"], {"space_id": doc_id, "docs": len(sp_docs)})
                return {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(
                                {
                                    "space_id": doc_id,
                                    "space_name": sp_perm["name"],
                                    "hint": f"请使用 library_search_chunks(query=..., space_id='{doc_id}') 检索段落，或用 library_read_document 读取下方具体 doc_id。",
                                    "docs": sp_docs,
                                },
                                ensure_ascii=False,
                                indent=2,
                            ),
                        }
                    ],
                    "isError": False,
                }
            doc = library.get_doc(username, doc_id, is_admin=is_admin, record_view=True)
            if not doc:
                return {"content": [{"type": "text", "text": f"未找到文档: {doc_id}"}], "isError": True}
            audit.record(username, "library_read", doc["title"], {"doc_id": doc_id, "space_id": doc["space_id"]})
            raw_url = f"{platform_internal_url.rstrip('/')}/api/instance/library/docs/{urllib.parse.quote(doc['id'], safe='')}/raw"
            local_raw_url = f"http://127.0.0.1:18932/library-raw/{urllib.parse.quote(doc['id'], safe='')}"
            safe_fname = os.path.basename(str(doc.get("title") or "").strip()) or f"{doc['id']}{doc['ext']}"
            payload = {
                "doc_id": doc["id"],
                "title": doc["title"],
                "space_name": doc["space_name"],
                "ext": doc["ext"],
                "version_no": doc["version_no"],
                "raw_download_url": raw_url,
                "local_proxy_url": local_raw_url,
                "curl_hint": f"curl -fsSL {shlex.quote(local_raw_url)} -o {shlex.quote('/tmp/' + safe_fname)}",
                "content_markdown": doc["content_text"],
            }
            return {
                "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
                "isError": False,
            }

        if tool_name == "library_list_templates":
            ext_f = str(args.get("ext") or "").strip()
            docs = library.list_docs(username, view="templates", ext_filter=ext_f, limit=50, is_admin=is_admin)
            out = [
                {
                    "doc_id": d["id"],
                    "title": d["title"],
                    "ext": d["ext"],
                    "space_name": d["space_name"],
                    "raw_download_url": f"{platform_internal_url.rstrip('/')}/api/instance/library/docs/{d['id']}/raw",
                }
                for d in docs
            ]
            return {
                "content": [{"type": "text", "text": json.dumps({"templates": out}, ensure_ascii=False, indent=2)}],
                "isError": False,
            }
    except PermissionError as exc:
        return {"content": [{"type": "text", "text": f"权限拒绝：{exc}"}], "isError": True}
    except Exception as exc:
        return {"content": [{"type": "text", "text": f"资料库工具调用异常：{exc}"}], "isError": True}
    return {"content": [{"type": "text", "text": f"未知工具：{tool_name}"}], "isError": True}


# ---- AI 划词润色 / 改稿（严格遵守 Fail-Loud 铁律：零正则/模板假兜底！） ----

def ai_polish_document_text(
    *,
    gateway_url: str,
    master_key: str,
    model_id: str,
    text_input: str,
    instruction: str,
) -> str:
    cleaned = strip_base64_noise(text_input).strip()
    if not cleaned:
        raise ValueError("待改稿正文不能为空")
    inst = str(instruction or "请按规范公文与专业企业书面语润色优化，保持原意准确、条理清晰").strip()
    sys_msg = (
        "你是企业级文档协同编辑助手。请严格按照用户的改稿指令处理给定正文，"
        "直接输出修改后的正文内容（Markdown 或纯文本），不要添加多余寒暄或解释。"
        "严禁编造原文未提及的机构、日期、金额或事实数据。"
    )
    endpoint = (
        f"{gateway_url.rstrip('/')}/v1/chat/completions"
        if not gateway_url.rstrip("/").endswith("/v1")
        else f"{gateway_url.rstrip('/')}/chat/completions"
    )
    base_payload = {
        "model": model_id or "dsh-default",
        "messages": [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": f"【改稿要求】\n{inst}\n\n【原文内容】\n{cleaned}"},
        ],
        "temperature": 0.2,
    }
    try:
        resp = httpx.post(
            endpoint,
            headers={"Authorization": f"Bearer {master_key}"},
            json={**base_payload, "reasoning_effort": "minimal"},
            timeout=60,
        )
        if resp.status_code == 400 and "reasoning_effort" in (resp.text or ""):
            resp = httpx.post(
                endpoint,
                headers={"Authorization": f"Bearer {master_key}"},
                json=base_payload,
                timeout=60,
            )
    except httpx.HTTPError as exc:
        raise RuntimeError(f"模型网关请求异常（Fail-Loud）：{exc}") from exc

    if resp.status_code != 200:
        raise RuntimeError(f"模型网关返回错误 HTTP {resp.status_code}：{resp.text[:240]}")

    try:
        data = resp.json()
        out = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    except Exception as exc:
        raise RuntimeError(f"模型响应格式解析失败：{exc}") from exc

    out = str(out).strip()
    if not out:
        raise RuntimeError("模型返回内容为空，未执行任何修改")
    return out


async def async_ai_polish_document_text(
    *,
    gateway_url: str,
    master_key: str,
    model_id: str,
    text_input: str,
    instruction: str,
) -> str:
    cleaned = strip_base64_noise(text_input).strip()
    if not cleaned:
        raise ValueError("待改稿正文不能为空")
    inst = str(instruction or "请按规范公文与专业企业书面语润色优化，保持原意准确、条理清晰").strip()
    sys_msg = (
        "你是企业级文档协同编辑助手。请严格按照用户的改稿指令处理给定正文，"
        "直接输出修改后的正文内容（Markdown 或纯文本），不要添加多余寒暄或解释。"
        "严禁编造原文未提及的机构、日期、金额或事实数据。"
    )
    endpoint = (
        f"{gateway_url.rstrip('/')}/v1/chat/completions"
        if not gateway_url.rstrip("/").endswith("/v1")
        else f"{gateway_url.rstrip('/')}/chat/completions"
    )
    base_payload = {
        "model": model_id or "dsh-default",
        "messages": [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": f"【改稿要求】\n{inst}\n\n【原文内容】\n{cleaned}"},
        ],
        "temperature": 0.2,
    }
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(
                endpoint,
                headers={"Authorization": f"Bearer {master_key}"},
                json={**base_payload, "reasoning_effort": "minimal"},
            )
            if resp.status_code == 400 and "reasoning_effort" in (resp.text or ""):
                resp = await client.post(
                    endpoint,
                    headers={"Authorization": f"Bearer {master_key}"},
                    json=base_payload,
                )
    except httpx.HTTPError as exc:
        raise RuntimeError(f"模型网关请求异常（Fail-Loud）：{exc}") from exc

    if resp.status_code != 200:
        raise RuntimeError(f"模型网关返回错误 HTTP {resp.status_code}：{resp.text[:240]}")

    try:
        data = resp.json()
        out = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    except Exception as exc:
        raise RuntimeError(f"模型响应格式解析失败：{exc}") from exc

    out = str(out).strip()
    if not out:
        raise RuntimeError("模型返回内容为空，未执行任何修改")
    return out


# ---- HTTP 路由挂载 ----

def register_library_routes(
    app,
    prefix: str,
    *,
    library: LibraryStore,
    audit,
    identify,
    roles_of,
    gateway_url_fn,
    master_key: str,
    default_model_fn,
):
    def _err(status: int, msg: str):
        return JSONResponse({"error": msg}, status_code=status)

    def _auth_user(request: Request):
        name, source = identify(request)
        if not name or source not in ("browser", "instance"):
            return None, False, _err(401, "login required")
        is_adm = (source == "browser") and ("platform-admin" in roles_of(name))
        return name, is_adm, None

    def _auth_browser_user(request: Request):
        name, source = identify(request)
        if not name:
            return None, False, _err(401, "login required")
        if source != "browser":
            return None, False, _err(403, "写操作仅允许浏览器登录会话发起")
        is_adm = "platform-admin" in roles_of(name)
        return name, is_adm, None

    def get_spaces(request: Request):
        name, is_adm, err = _auth_user(request)
        if err:
            return err
        spaces = library.accessible_spaces(name, is_admin=is_adm)
        snap = directory_snapshot(library.engine)
        return {
            "spaces": spaces,
            "directory_users": [
                {"username": u["username"], "real_name": u["real_name"], "dept": u["dept_path"]}
                for u in (snap.get("users") or [])
                if u.get("enabled", True)
            ],
        }

    async def post_space(request: Request):
        name, _is_adm, err = _auth_browser_user(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")
        try:
            sp = library.create_team_space(
                name,
                name=str(body.get("name") or ""),
                description=str(body.get("description") or ""),
                members=body.get("members") if isinstance(body.get("members"), list) else [],
            )
        except ValueError as exc:
            return _err(400, str(exc))
        audit.record(name, "library_space_create", sp["name"], {"space_id": sp["id"]})
        return {"ok": True, "space": sp}

    def get_space_members(space_id: str, request: Request):
        name, is_adm, err = _auth_user(request)
        if err:
            return err
        if not library.space_permission(name, space_id, is_admin=is_adm):
            return _err(403, "无权查看该空间成员")
        return {"members": library.list_space_members(space_id)}

    async def post_space_member(space_id: str, request: Request):
        name, is_adm, err = _auth_browser_user(request)
        if err:
            return err
        perm = library.space_permission(name, space_id, is_admin=is_adm)
        if not perm or (perm.get("owner") != name and not is_adm):
            return _err(403, "仅空间创建者或平台管理员可管理协作者")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        member_u = str((body or {}).get("username") or "").strip()
        member_role = str((body or {}).get("role") or "can_edit")
        try:
            library.upsert_space_member(
                space_id,
                member_u,
                member_role,
            )
        except ValueError as exc:
            return _err(400, str(exc))
        audit.record(
            name,
            "library_member_change",
            space_id,
            {"member": member_u, "role": member_role, "op": "upsert"},
        )
        return {"ok": True, "members": library.list_space_members(space_id)}

    def delete_space_member(space_id: str, member_username: str, request: Request):
        name, is_adm, err = _auth_browser_user(request)
        if err:
            return err
        perm = library.space_permission(name, space_id, is_admin=is_adm)
        if not perm or (perm.get("owner") != name and not is_adm):
            return _err(403, "仅空间创建者或平台管理员可管理协作者")
        removed = library.remove_space_member(space_id, member_username)
        if removed:
            audit.record(
                name,
                "library_member_change",
                space_id,
                {"member": member_username, "op": "remove"},
            )
        return {"ok": True}

    def list_docs(request: Request):
        name, is_adm, err = _auth_user(request)
        if err:
            return err
        view = (request.query_params.get("view") or "space").strip()
        space_id = (request.query_params.get("space_id") or "").strip()
        parent_id = request.query_params.get("parent_id")
        source_filter = (request.query_params.get("source_filter") or "all").strip()
        q = (request.query_params.get("q") or "").strip()
        ext_f = (request.query_params.get("ext") or "").strip()
        try:
            docs = library.list_docs(
                name,
                view=view,
                space_id=space_id,
                parent_id=parent_id,
                source_filter=source_filter,
                q=q,
                ext_filter=ext_f,
                is_admin=is_adm,
            )
        except PermissionError as exc:
            return _err(403, str(exc))
        return {"docs": docs}

    async def post_doc(request: Request):
        name, is_adm, err = _auth_browser_user(request)
        if err:
            return err
        ctype = (request.headers.get("content-type") or "").lower()
        if "application/json" in ctype:
            try:
                body = await request.json()
            except Exception:
                return _err(400, "bad json")
            if not isinstance(body, dict):
                return _err(400, "bad json")
            raw_bytes = base64.b64decode(body["blob_b64"]) if body.get("blob_b64") else b""
            space_id = str(body.get("space_id") or f"sp-personal-{name}")
            parent_id = str(body.get("parent_id") or "")
            is_folder = bool(body.get("is_folder", False))
            title = str(body.get("title") or "")
            ext = str(body.get("ext") or "")
            content_text = str(body.get("content_text") or "")
            source = "upload" if raw_bytes else str(body.get("source") or "online")
        else:
            raw_bytes = await request.body()
            space_id = (request.query_params.get("space_id") or f"sp-personal-{name}").strip()
            parent_id = (request.query_params.get("parent_id") or "").strip()
            is_folder = False
            title = (request.query_params.get("title") or "未命名文件").strip()
            ext = (request.query_params.get("ext") or _ext_of(title)).strip()
            content_text = ""
            source = "upload"

        try:
            doc = library.create_doc(
                name,
                space_id=space_id,
                parent_id=parent_id,
                is_folder=is_folder,
                title=title,
                ext=ext,
                raw_bytes=raw_bytes,
                content_text=content_text,
                source=source,
                is_admin=is_adm,
            )
        except PermissionError as exc:
            return _err(403, str(exc))
        except ValueError as exc:
            return _err(400, str(exc))
        audit.record(
            name,
            "library_write",
            doc["title"],
            {"doc_id": doc["id"], "space_id": doc["space_id"], "source": source},
        )
        return {"ok": True, "doc": doc}

    async def get_doc_detail(doc_id: str, request: Request):
        name, is_adm, err = _auth_user(request)
        if err:
            return err
        try:
            doc = library.get_doc(name, doc_id, is_admin=is_adm, record_view=True)
        except PermissionError as exc:
            return _err(403, str(exc))
        if not doc:
            return _err(404, "文档不存在")
        return {"doc": doc}

    async def put_doc_detail(doc_id: str, request: Request):
        name, is_adm, err = _auth_browser_user(request)
        if err:
            return err
        ctype = (request.headers.get("content-type") or "").lower()
        if "application/json" in ctype:
            try:
                body = await request.json()
            except Exception:
                return _err(400, "bad json")
            if not isinstance(body, dict):
                return _err(400, "bad json")
            raw_bytes = base64.b64decode(body["blob_b64"]) if body.get("blob_b64") else None
            content_text = (
                body.get("content_text")
                if "content_text" in body
                else (body.get("content") if "content" in body else None)
            )
            title = body.get("title")
            base_version = body.get("base_version")
            auto_save = bool(body.get("auto_save", False))
            note = str(body.get("note") or ("自动保存" if auto_save else "在线协同保存"))
        else:
            raw_bytes = await request.body()
            content_text = None
            title = request.query_params.get("title")
            base_version = None
            auto_save = False
            note = request.query_params.get("note") or "上传替换新版本"
        try:
            doc = library.update_doc(
                name,
                doc_id,
                title=title,
                content_text=content_text,
                raw_bytes=raw_bytes,
                base_version=base_version,
                note=note,
                auto_save=auto_save,
                is_admin=is_adm,
            )
        except LookupError as exc:
            return _err(404, str(exc))
        except PermissionError as exc:
            return _err(403, str(exc))
        except ValueError as exc:
            status = 409 if "新版本" in str(exc) else 400
            return _err(status, str(exc))
        audit.record(
            name,
            "library_write",
            doc["title"],
            {"doc_id": doc["id"], "version_no": doc["version_no"]},
        )
        return {"ok": True, "doc": doc}

    async def delete_doc_route(doc_id: str, request: Request):
        name, is_adm, err = _auth_browser_user(request)
        if err:
            return err
        try:
            removed = library.delete_doc(name, doc_id, is_admin=is_adm)
        except LookupError as exc:
            return _err(404, str(exc))
        except PermissionError as exc:
            return _err(403, str(exc))
        audit.record(name, "library_delete", removed["title"], {"doc_id": doc_id})
        return {"ok": True}

    async def post_doc_rollback(doc_id: str, request: Request):
        name, is_adm, err = _auth_browser_user(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        try:
            doc = library.rollback_doc(
                name, doc_id, int((body or {}).get("version_no") or 1), is_admin=is_adm
            )
        except LookupError as exc:
            return _err(404, str(exc))
        except PermissionError as exc:
            return _err(403, str(exc))
        audit.record(
            name,
            "library_write",
            doc["title"],
            {"doc_id": doc_id, "rollback_to": (body or {}).get("version_no"), "new_version": doc["version_no"]},
        )
        return {"ok": True, "doc": doc}

    async def post_doc_comment(doc_id: str, request: Request):
        name, is_adm, err = _auth_browser_user(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        try:
            cm = library.add_comment(
                name,
                doc_id,
                quote_text=str((body or {}).get("quote_text") or ""),
                comment_text=str((body or {}).get("comment_text") or ""),
                is_admin=is_adm,
            )
        except LookupError as exc:
            return _err(404, str(exc))
        except PermissionError as exc:
            return _err(403, str(exc))
        except ValueError as exc:
            return _err(400, str(exc))
        return {"ok": True, "comment": cm}

    async def patch_comment(comment_id: int, request: Request):
        name, is_adm, err = _auth_browser_user(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            body = {}
        try:
            ok = library.set_comment_resolved(
                name, comment_id, bool((body or {}).get("resolved", True)), is_admin=is_adm
            )
        except PermissionError as exc:
            return _err(403, str(exc))
        if not ok:
            return _err(404, "not found")
        return {"ok": True}

    async def post_doc_star(doc_id: str, request: Request):
        name, is_adm, err = _auth_browser_user(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            body = {}
        try:
            st = library.set_star(name, doc_id, bool((body or {}).get("starred", True)), is_admin=is_adm)
        except LookupError as exc:
            return _err(404, str(exc))
        except PermissionError as exc:
            return _err(403, str(exc))
        return {"ok": True, "starred": st}

    async def post_doc_copy(doc_id: str, request: Request):
        name, is_adm, err = _auth_browser_user(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            body = {}
        custom_title = body.get("title") if isinstance(body, dict) else None
        try:
            copied = library.copy_doc(name, doc_id, title=custom_title, is_admin=is_adm)
        except LookupError as exc:
            return _err(404, str(exc))
        except PermissionError as exc:
            return _err(403, str(exc))
        except ValueError as exc:
            return _err(400, str(exc))
        audit.record(
            name,
            "library_doc_copy",
            copied["title"],
            {"source_doc_id": doc_id, "new_doc_id": copied["id"], "space_id": copied["space_id"]},
        )
        return {"ok": True, "doc": copied}

    _SAFE_INLINE_MIMES = {
        "application/pdf",
        "image/png",
        "image/jpeg",
        "image/gif",
        "image/webp",
        "text/plain",
    }
    _UNSAFE_INLINE_EXTS = {".html", ".htm", ".svg", ".xml", ".drawio", ".mm", ".xhtml", ".js", ".mjs"}

    def preview_doc(doc_id: str, request: Request):
        name, is_adm, err = _auth_user(request)
        if err:
            return err
        try:
            doc = library.get_doc(name, doc_id, is_admin=is_adm, include_blob=True, record_view=True)
        except PermissionError as exc:
            return _err(403, str(exc))
        if not doc:
            return _err(404, "文档不存在")
        if str(doc.get("ext") or "").lower() in (".html", ".htm") or doc.get("preview_mode") == "card_only":
            return JSONResponse({"preview_mode": "card_only", "preview_html": ""})
        raw_url = f"{prefix}/api/library/docs/{urllib.parse.quote(doc_id, safe='')}/raw"
        try:
            html_out = render_doc_preview_html(doc, raw_url)
        except Exception as exc:
            return _err(400, f"文档内容损坏或无法解析预览：{exc}")
        return HTMLResponse(html_out)

    def download_doc_raw(doc_id: str, request: Request):
        name, is_adm, err = _auth_user(request)
        if err:
            return err
        try:
            doc = library.get_doc(name, doc_id, is_admin=is_adm, include_blob=True, record_view=False)
        except PermissionError as exc:
            return _err(403, str(exc))
        if not doc:
            return _err(404, "文档不存在")
        if doc.get("is_folder"):
            return _err(400, "文件夹不支持直接下载字节流")
        if doc.get("blob_b64"):
            try:
                raw = base64.b64decode(doc["blob_b64"], validate=True)
            except Exception:
                return _err(400, "文档二进制内容损坏（无效的 Base64 数据）")
        else:
            raw = (doc.get("content_text") or "").encode("utf-8")
        inline = request.query_params.get("inline") == "1"
        ext_low = str(doc.get("ext") or _ext_of(doc.get("title") or "")).lower()
        base_mime = str(doc.get("mime_type") or "application/octet-stream").split(";")[0].strip().lower()
        allow_inline = (ext_low not in _UNSAFE_INLINE_EXTS) and (base_mime in _SAFE_INLINE_MIMES)
        if inline and not allow_inline:
            disp = "attachment"
            media_type = "text/plain; charset=utf-8" if ext_low in _UNSAFE_INLINE_EXTS else "application/octet-stream"
        else:
            disp = "inline" if (inline and allow_inline) else "attachment"
            media_type = doc.get("mime_type") or "application/octet-stream"
        audit.record(name, "library_read", doc["title"], {"doc_id": doc_id, "bytes": len(raw)})
        return Response(
            content=raw,
            media_type=media_type,
            headers={
                "Content-Disposition": f"{disp}; filename*=UTF-8''{urllib.parse.quote(doc['title'])}",
                "X-Doc-Title": urllib.parse.quote(doc["title"]),
                "X-Doc-Ext": str(doc.get("ext") or ext_low or ""),
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; sandbox",
            },
        )

    def search_library(request: Request):
        name, is_adm, err = _auth_user(request)
        if err:
            return err
        q = (request.query_params.get("q") or "").strip()
        sid = (request.query_params.get("space_id") or "").strip()
        try:
            hits = library.search_chunks(name, q, space_id=sid, limit=12, is_admin=is_adm)
        except PermissionError as exc:
            return _err(403, str(exc))
        return {"hits": hits}

    async def post_ai_polish(request: Request):
        name, _is_adm, err = _auth_browser_user(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")
        try:
            polished = await async_ai_polish_document_text(
                gateway_url=gateway_url_fn(),
                master_key=master_key,
                model_id=default_model_fn(),
                text_input=str(body.get("text") or ""),
                instruction=str(body.get("instruction") or ""),
            )
        except ValueError as exc:
            return _err(400, str(exc))
        except RuntimeError as exc:
            # Fail-Loud：直接返回明确可读错误，严禁编造模板兜底
            return _err(502, str(exc))
        audit.record(
            name,
            "library_ai_polish",
            str(body.get("doc_id") or "selection")[:120],
            {"instruction": str(body.get("instruction") or "")[:120], "chars": len(polished)},
        )
        return {"ok": True, "text": polished}

    async def instance_sync_artifact(request: Request):
        name, source = identify(request)
        if not name or source != "instance":
            return _err(403, "instance token required")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict) or not body.get("blob_b64"):
            return _err(400, "blob_b64 required")
        try:
            raw = base64.b64decode(body["blob_b64"])
            req_source = str(body.get("source") or "ai_artifact").strip() or "ai_artifact"
            raw_apath = str(
                body.get("artifact_path")
                or body.get("artifact_rel_path")
                or body.get("title")
                or ""
            )
            doc = library.sync_chat_artifact(
                name,
                artifact_path=raw_apath,
                title=str(body.get("title") or "对话生成文件"),
                raw_bytes=raw,
                session_id=str(body.get("session_id") or ""),
                source=req_source,
            )
        except ValueError as exc:
            return _err(400, str(exc))
        audit.record(
            name,
            "library_write",
            doc["title"],
            {"doc_id": doc["id"], "source": doc["source"], "bytes": len(raw)},
            session_id=str(body.get("session_id") or ""),
        )
        return {"ok": True, "doc": doc}

    def get_onlyoffice_config(doc_id: str, request: Request):
        name, is_adm, err = _auth_user(request)
        if err:
            return err
        try:
            doc = library.get_doc(name, doc_id, is_admin=is_adm, record_view=True)
        except PermissionError as exc:
            return _err(403, str(exc))
        if not doc:
            return _err(404, "文档不存在")
        ext = str(doc.get("ext") or _ext_of(doc.get("title") or "")).lower()
        if doc.get("is_folder") or ext not in (".docx", ".xlsx", ".pptx", ".csv"):
            return _err(400, "当前文件格式暂不支持在线 Office 编辑器")

        snap = directory_snapshot(library.engine)
        u_row = next((u for u in (snap.get("users") or []) if u.get("username") == name), None)
        display_name = (u_row.get("real_name") if u_row else None) or name

        can_edit = bool(doc.get("can_edit"))
        doc_type = "word" if ext == ".docx" else ("cell" if ext in (".xlsx", ".csv") else "slide")
        raw_sig = _sign_oo_access(doc_id, "raw")
        cb_sig = _sign_oo_access(doc_id, f"cb:{name}")
        oo_prefix = (os.environ.get("DSH_ONLYOFFICE_PUBLIC_PREFIX") or "/services/onlyoffice").rstrip("/")
        q_doc_id = urllib.parse.quote(doc_id, safe="")

        config: dict = {
            "documentType": doc_type,
            "document": {
                "fileType": ext.lstrip("."),
                "key": f"{doc_id}-v{doc['version_no']}",
                "title": doc["title"],
                "url": f"http://platform:8000/api/onlyoffice/raw/{q_doc_id}?sig={raw_sig}",
                "permissions": {
                    "edit": bool(can_edit),
                    "comment": True,
                    "download": True,
                    "print": True,
                },
            },
            "editorConfig": {
                "mode": "edit" if can_edit else "view",
                "lang": "zh-CN",
                "callbackUrl": (
                    f"http://platform:8000/api/onlyoffice/callback/{q_doc_id}"
                    f"?actor={urllib.parse.quote(name, safe='')}&sig={cb_sig}"
                ),
                "user": {
                    "id": name,
                    "name": display_name,
                },
                "customization": {
                    "forcesave": True,
                    "autosave": True,
                    "compactHeader": True,
                },
            },
        }
        config["token"] = _jwt_hs256_encode(config, _oo_secret())
        return {
            "api_js": f"{oo_prefix}/web-apps/apps/api/documents/api.js",
            "config": config,
            "can_edit": bool(can_edit),
        }

    def onlyoffice_raw(doc_id: str, request: Request):
        sig = (request.query_params.get("sig") or "").strip()
        if not _verify_oo_access(doc_id, sig, allowed_extras=("raw", "")):
            return _err(403, "invalid signature")
        row = library.get_raw_doc_for_onlyoffice(doc_id)
        if not row:
            return _err(404, "文档不存在")
        if row.get("blob_b64"):
            try:
                raw = base64.b64decode(row["blob_b64"], validate=True)
            except Exception:
                return _err(400, "文档二进制内容损坏")
        else:
            raw = (row.get("content_text") or "").encode("utf-8")
        return Response(
            content=raw,
            media_type=row.get("mime_type") or "application/octet-stream",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{urllib.parse.quote(row['title'])}",
                "X-Content-Type-Options": "nosniff",
            },
        )

    async def onlyoffice_callback(doc_id: str, request: Request):
        import asyncio

        sig = (request.query_params.get("sig") or "").strip()
        actor = (request.query_params.get("actor") or "").strip()
        if not _verify_oo_access(doc_id, sig, allowed_extras=(f"cb:{actor}", "cb", "")):
            return JSONResponse({"error": 1, "message": "invalid signature"}, status_code=403)
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": 1, "message": "bad json"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": 1, "message": "bad json"}, status_code=400)

        status = int(body.get("status") or 0)
        dl_url = str(body.get("url") or "").strip()
        if status in (2, 6) and dl_url:
            try:
                updated_bytes = await asyncio.to_thread(_download_oo_bytes, dl_url)
                users_list = body.get("users") if isinstance(body.get("users"), list) else []
                editor_name = str((users_list[0] if users_list else "") or actor or "onlyoffice")
                saved = library.apply_onlyoffice_save(
                    doc_id,
                    raw_bytes=updated_bytes,
                    editor=editor_name,
                    is_forcesave=(status == 6),
                )
            except PermissionError as exc:
                return JSONResponse({"error": 1, "message": str(exc)}, status_code=403)
            except LookupError:
                return JSONResponse({"error": 1, "message": "not found"}, status_code=404)
            except Exception as exc:
                return JSONResponse({"error": 1, "message": str(exc)}, status_code=502)
            audit.record(
                editor_name,
                "library_write",
                saved["title"],
                {"doc_id": doc_id, "version_no": saved["version_no"], "via": "onlyoffice", "status": status},
            )
            return {"error": 0}
        return {"error": 0}

    def get_admin_spaces_summary(request: Request):
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser" or "platform-admin" not in roles_of(name):
            return _err(403, "platform-admin browser session required")
        return {"spaces": library.admin_spaces_summary()}

    def _add_route_once(route_path: str, endpoint, methods: list[str]):
        method_set = set(methods)
        for existing in app.routes:
            if getattr(existing, "path", None) == route_path and (
                getattr(existing, "methods", set()) & method_set
            ):
                return
        app.add_api_route(route_path, endpoint, methods=methods)

    app.add_api_route(prefix + "/api/library/spaces", get_spaces, methods=["GET"])
    app.add_api_route(prefix + "/api/library/spaces", post_space, methods=["POST"])
    app.add_api_route(prefix + "/api/library/spaces/{space_id}/members", get_space_members, methods=["GET"])
    app.add_api_route(prefix + "/api/library/spaces/{space_id}/members", post_space_member, methods=["POST"])
    app.add_api_route(
        prefix + "/api/library/spaces/{space_id}/members/{member_username}",
        delete_space_member,
        methods=["DELETE"],
    )

    app.add_api_route(prefix + "/api/library/docs", list_docs, methods=["GET"])
    app.add_api_route(prefix + "/api/library/docs", post_doc, methods=["POST"])
    app.add_api_route(prefix + "/api/library/docs/{doc_id}", get_doc_detail, methods=["GET"])
    app.add_api_route(prefix + "/api/library/docs/{doc_id}", put_doc_detail, methods=["PUT"])
    app.add_api_route(prefix + "/api/library/docs/{doc_id}/content", put_doc_detail, methods=["PUT"])
    app.add_api_route(prefix + "/api/library/docs/{doc_id}", delete_doc_route, methods=["DELETE"])
    app.add_api_route(prefix + "/api/library/docs/{doc_id}/rollback", post_doc_rollback, methods=["POST"])
    app.add_api_route(prefix + "/api/library/docs/{doc_id}/comments", post_doc_comment, methods=["POST"])
    app.add_api_route(prefix + "/api/library/comments/{comment_id}", patch_comment, methods=["PATCH"])
    app.add_api_route(prefix + "/api/library/docs/{doc_id}/star", post_doc_star, methods=["POST"])
    app.add_api_route(prefix + "/api/library/docs/{doc_id}/copy", post_doc_copy, methods=["POST"])
    app.add_api_route(prefix + "/api/library/docs/{doc_id}/preview", preview_doc, methods=["GET"])
    app.add_api_route(prefix + "/api/library/docs/{doc_id}/onlyoffice-config", get_onlyoffice_config, methods=["GET"])
    app.add_api_route(prefix + "/api/library/docs/{doc_id}/raw", download_doc_raw, methods=["GET"])
    app.add_api_route(prefix + "/api/instance/library/docs/{doc_id}/raw", download_doc_raw, methods=["GET"])
    app.add_api_route(prefix + "/api/instance/library/sync-artifact", instance_sync_artifact, methods=["POST"])
    app.add_api_route(prefix + "/api/library/search", search_library, methods=["GET"])
    app.add_api_route(prefix + "/api/library/ai-polish", post_ai_polish, methods=["POST"])
    _add_route_once(prefix + "/api/admin/library/spaces-summary", get_admin_spaces_summary, ["GET"])
    for oo_pfx in ({""} | ({prefix} if prefix else set())):
        _add_route_once(oo_pfx + "/api/onlyoffice/raw/{doc_id}", onlyoffice_raw, ["GET"])
        _add_route_once(oo_pfx + "/api/onlyoffice/callback/{doc_id}", onlyoffice_callback, ["POST"])
