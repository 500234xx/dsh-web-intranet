#!/usr/bin/env python3
"""为全量 30 项内置能力（数字员工/技能/MCP/工作台插件）离线生成预置展陈三件套：
  1. screenshot-01.png / screenshot-02.png（1280×720 青衡品牌高清展示图，支持直接替换为真机录屏截图）
  2. manual.pdf（单页高清晰度图文操作说明书，支持内页弹窗预览与下载；--pdf-only 模式自动嵌入真机 screenshot-01.png）
  3. demo.mp4（H.264 导览/真机交互视频，支持 HTTP 206 Range 秒播，管理员可在 /ops 随时替换为自定义视频）

输出目录：deploy/platform/assets/catalog-showcase/<safe_item_key>/
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "deploy/platform") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "deploy/platform"))

ASSETS_DIR = REPO_ROOT / "deploy/platform/assets"
HELP_SHOTS_DIR = ASSETS_DIR / "help"
OUT_ROOT = ASSETS_DIR / "catalog-showcase"
LOGO_PATH = ASSETS_DIR / "brand-logo.png"

FONT_REGULAR_CANDS = [
    REPO_ROOT / "deploy/fonts/Deng.ttf",
    REPO_ROOT / "deploy/fonts/SIMHEI.TTF",
    Path("/System/Library/Fonts/STHeiti Light.ttc"),
    Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
]
FONT_BOLD_CANDS = [
    REPO_ROOT / "deploy/fonts/Dengb.ttf",
    REPO_ROOT / "deploy/fonts/Deng.ttf",
    Path("/System/Library/Fonts/STHeiti Medium.ttc"),
    Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc"),
]

# 青衡视觉令牌
C_BRAND = (0, 107, 91)          # #006B5B
C_BRAND_DARK = (0, 77, 65)      # #004D41
C_BRAND_SOFT = (232, 245, 242)  # #E8F5F2
C_BG = (247, 249, 248)          # #F7F9F8
C_WHITE = (255, 255, 255)
C_TEXT1 = (17, 24, 39)          # #111827
C_TEXT2 = (75, 85, 99)          # #4B5563
C_TEXT3 = (107, 114, 128)       # #6B7280
C_BORDER = (224, 232, 229)      # #E0E8E5
C_ACCENT = (15, 118, 110)       # #0F766E
C_AMBER_BG = (254, 243, 199)
C_AMBER_FG = (146, 64, 14)

CATEGORY_LABELS = {
    "preset": "数字员工",
    "skill": "办公技能",
    "mcp": "MCP 连接器",
    "plugin": "工作台插件",
}


def _safe_dir_name(item_key: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", str(item_key or "")).strip("_")[:100] or "item"


def _pick_font(bold: bool, size: int) -> ImageFont.FreeTypeFont:
    cands = FONT_BOLD_CANDS if bold else FONT_REGULAR_CANDS
    for p in cands:
        if p.is_file():
            return ImageFont.truetype(str(p), size=size)
    return ImageFont.load_default()


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    lines: list[str] = []
    for para in str(text or "").split("\n"):
        if not para:
            lines.append("")
            continue
        cur = ""
        for ch in para:
            cand = cur + ch
            bbox = draw.textbbox((0, 0), cand, font=font)
            if bbox[2] - bbox[0] <= max_width or not cur:
                cur = cand
            else:
                lines.append(cur)
                cur = ch
        if cur:
            lines.append(cur)
    return lines


def _draw_wrapped(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int],
    max_width: int,
    line_gap: int = 8,
    max_lines: int = 12,
) -> int:
    lines = _wrap_text(draw, text, font, max_width)[:max_lines]
    cur_y = y
    for i, ln in enumerate(lines):
        if i == max_lines - 1 and len(_wrap_text(draw, text, font, max_width)) > max_lines:
            ln = ln[:-1] + "…" if len(ln) > 1 else ln
        draw.text((x, cur_y), ln, font=font, fill=fill)
        bbox = draw.textbbox((0, 0), ln or "测", font=font)
        cur_y += (bbox[3] - bbox[1]) + line_gap
    return cur_y


def _draw_pill(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    label: str,
    font: ImageFont.FreeTypeFont,
    bg: tuple[int, int, int],
    fg: tuple[int, int, int],
    pad_x: int = 14,
    pad_y: int = 6,
) -> int:
    bbox = draw.textbbox((0, 0), label, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    w = tw + pad_x * 2
    h = th + pad_y * 2
    draw.rounded_rectangle((x, y, x + w, y + h), radius=h // 2, fill=bg)
    draw.text((x + pad_x, y + pad_y - 1), label, font=font, fill=fg)
    return x + w


def _paste_framed_shot(
    canvas: Image.Image,
    shot_file: str,
    box: tuple[int, int, int, int],
    *,
    override_path: Path | None = None,
) -> None:
    x0, y0, x1, y1 = box
    draw = ImageDraw.Draw(canvas)
    # 柔和卡片底座
    draw.rounded_rectangle((x0 + 4, y0 + 6, x1 + 4, y1 + 6), radius=16, fill=(215, 224, 221))
    draw.rounded_rectangle((x0, y0, x1, y1), radius=16, fill=C_WHITE, outline=C_BORDER, width=2)
    # 浏览器顶部小装饰栏
    bar_h = 30
    draw.rounded_rectangle((x0 + 1, y0 + 1, x1 - 1, y0 + bar_h + 10), radius=15, fill=(241, 245, 244))
    draw.rectangle((x0 + 1, y0 + bar_h, x1 - 1, y0 + bar_h + 10), fill=C_WHITE)
    draw.line((x0 + 1, y0 + bar_h, x1 - 1, y0 + bar_h), fill=C_BORDER, width=1)
    for idx, col in enumerate(((239, 68, 68), (245, 158, 11), (16, 185, 129))):
        cx = x0 + 16 + idx * 16
        cy = y0 + 15
        draw.ellipse((cx - 4, cy - 4, cx + 4, cy + 4), fill=col)
    draw.text((x0 + 70, y0 + 7), "渝电小信 · 界面预览", font=_pick_font(False, 13), fill=C_TEXT3)

    shot_path = override_path if (override_path and override_path.is_file()) else (HELP_SHOTS_DIR / shot_file)
    if shot_path.is_file():
        with Image.open(shot_path) as im:
            im = im.convert("RGB")
            inner_w = (x1 - x0) - 16
            inner_h = (y1 - y0) - bar_h - 14
            scale = min(inner_w / im.width, inner_h / im.height)
            nw, nh = max(1, int(im.width * scale)), max(1, int(im.height * scale))
            resized = im.resize((nw, nh), Image.Resampling.LANCZOS)
            px = x0 + 8 + (inner_w - nw) // 2
            py = y0 + bar_h + 7 + (inner_h - nh) // 2
            canvas.paste(resized, (px, py))


# ---------------------------------------------------------------------------
# 27 项内置能力清晰运营展陈档案（单一事实源，零定位冲突）
# ---------------------------------------------------------------------------

SHOWCASE_PROFILES: dict[str, dict] = {
    "preset-standard": {
        "shot": "01_home_hero_and_nav.png",
        "tagline": "全员默认一站式综合办公主助手，无需切换多角色即可完成 90% 日常办公。",
        "scenarios": [
            "日常政策制度检索、多文档汇总分析与跨会话连续办公",
            "起草汇报/通知并输出标准公文 Word、16:9 汇报 PPT 与中文配图",
            "Excel 批量汇总拆分与统计核对、PDF 抽表拆并、内网查信与受控网页操作",
        ],
        "steps": [
            ("选择或直入", "登录后默认即是「办公助手」，在对话框直接输入需求或拖入文件。"),
            ("按需勾配底栏", "按需点击底栏「+ 引用资料库」「网页操作」「内网邮箱」挂载实时上下文。"),
            ("在线直编交付", "生成的 Word/Excel/PPT 直接在右侧栏或资料库在线编辑并归档。"),
        ],
        "prompts": [
            "帮我起草一份季度重点工作汇报，并按单位公文模板生成标准 Word",
            "合并这 10 个处室上报的 Excel 进度表并按部门汇总完成率，输出高亮台账",
        ],
        "boundary": "核心底座常驻开启；涉及垂直专业系统（如专项业务工作台等）可在左侧「工具箱 ›」或新会话切换到对应专项数字员工。",
    },
    "preset-cordis": {
        "shot": "08_workshop_ai_generator.png",
        "tagline": "面向内网扩展与业务场景研发人员的专用助手（按需开启）。",
        "scenarios": [
            "编写符合 agentskills.io 规范的业务技能包（SKILL.md + scripts）",
            "脚手架生成原生 DSH 插件与全栈业务应用 .tgz 并对接开放能力网关",
            "提交上架前对照 8 项离线兼容性与容器形态红线逐项自检排障",
        ],
        "steps": [
            ("在工具箱开启", "进入「工具箱 → 数字员工」开启「扩展开发助手」，点击开始对话。"),
            ("描述场景形态", "说明要建纯技能、MCP 连接器还是带独立工作台的 .tgz 全栈应用。"),
            ("自测与申报上架", "在「开发者中心」完成离线自测后，直接上传试用或一键申报上架。"),
        ],
        "prompts": [
            "帮我把这套 Python 稽核脚本改造成符合渝电小信规范的标准 .zip 技能包",
            "核查我的 .tgz 业务应用是否满足 JupyterHub 子路径与零公网依赖门禁",
        ],
        "boundary": "仅面向研发与场景建设人员，默认关闭不打扰普通办公员工；与「平台扩展与业务场景研发规范」技能自动联动。",
    },
    "skill-platform-help": {
        "shot": "01_home_hero_and_nav.png",
        "tagline": "内置随身使用指南，随时用大白话解答「渝电小信怎么用」。",
        "scenarios": [
            "新员工首次上手询问资料库、协同编辑、会议纪要、工具箱在哪找",
            "排查「网页操作如何手登」「怎么绑定个人知识库 Token」「回收站恢复」",
            "查询常用功能入口、使用规范与常见问题排查方法",
        ],
        "steps": [
            ("随时发问", "核心底座默认常驻，无需任何配置，在任意对话直接问平台操作问题。"),
            ("获取图文步骤", "助手自动检索与官方手册同源的指引，给出精确入口与图文步骤。"),
            ("按指引直达", "按提示点击左侧主栏或「工具箱 ›」对应功能入口即可完成操作。"),
        ],
        "prompts": [
            "怎么把我的 Excel 共享给同事一起在线编辑，编辑完怎么收回权限？",
            "个人资料库误删的文件怎么找回？回收站保留几天？",
        ],
        "boundary": "核心底座能力常驻开启；只解答平台功能与操作问题，不替代具体业务场景知识库。",
    },
    "skill-sgcc-word": {
        "shot": "05_chat_employee_and_diff_review.png",
        "tagline": "平台唯一国网写作与公文排版合稿引擎：起草→反套话→标准 Word 一步成稿。",
        "scenarios": [
            "起草重电/数智信通信息、工作汇报、方案计划、请示通知与发言稿",
            "将已有 Word/Markdown 稿件一键套用单位公文模板规范清洗（clean）",
            "将多部门报送的零散材料按自然数序自动汇编成带目录的标准汇编（merge）",
        ],
        "steps": [
            ("交代文种与素材", "上传底稿或说明背景事实，指明是起草、套模板清洗还是多稿合册。"),
            ("确认内容骨架", "自动加载对应分文种反套话规范，守住事实数据与修改边界。"),
            ("交付标准 .docx", "自动运行单位公文脚本生成方正 _GBK 字族标准 Word 并落盘资料库。"),
        ],
        "prompts": [
            "把这 5 份处室汇报按自然顺序合并为带目录的《重点工作推进材料汇编.docx》",
            "按单位公文模板清洗这份草稿（不改原文数字和结论），输出规范版 Word",
        ],
        "boundary": "已合并原写作规范与排版引擎为唯一入口；定稿后如需跨格式（含 PPT/PDF）做去 AI 味打分与引文核验，可搭配「成品材料质检与引文核查」插件。",
    },
    "skill-excel-processor": {
        "shot": "24_library_native_preview.png",
        "tagline": "确定性 Python Excel 批量加工与数据分析引擎：多表汇总、按列拆表、清洗透视与双表对账一步到位。",
        "scenarios": [
            "把多部门报送的 10+ 份同构 Excel 一键合并汇总并保留来源文件名标记（merge）",
            "将总台账按单位/地市/专业列批量拆分为多个独立 .xlsx 文件或单簿多 Sheet（split）",
            "零误差执行空值去重、分组透视统计与双表主键差异及公式错稽核（analyze / diff）",
        ],
        "steps": [
            ("上传一份或多份表格", "在对话框上传文件/文件夹或 @引用 资料库中的 .xlsx / .csv 表格。"),
            ("下达批量加工指令", "说明要多表汇总、按哪一列拆分、按什么维度分组统计，或指定主键比对两表差异。"),
            ("直编核验交付簿", "确定性脚本生成带格式与公式体检的 .xlsx 落盘资料库，点开 Univer 即可在线微调。"),
        ],
        "prompts": [
            "把这 8 个处室的月度进度 Excel 合并成一张总表，并按「所属部门」汇总任务数和完成率",
            "以「项目编码」为主键对比 11 月和 12 月投资台账，输出差异明细与公式异常核查工作簿",
        ],
        "boundary": "专攻多表汇总、按列拆分、大表分组统计与双表核对；日常打开单份表格手工编辑或微调由内置 Univer 在线办公套件直接承接。",
    },
    "skill-pdf-toolkit": {
        "shot": "04_library_nested_search.png",
        "tagline": "将 PDF 里的跨页数据表格无损抽成 Excel，或按页码快速拆分与合并 PDF。",
        "scenarios": [
            "从财务报表、统计公报或合同附件 PDF 中精准提取线框表格为 .xlsx",
            "按页码范围把百页大 PDF 拆分为多个子文档或合并多份 PDF 附件",
            "快速检测 PDF 是原生文字层还是纯扫描图片版（辅助决定是否走 OCR）",
        ],
        "steps": [
            ("上传目标 PDF", "在对话拖入 PDF 文件或 @引用 资料库中已有 PDF 文档。"),
            ("下达抽表或拆并指令", "说明提取哪几页表格转 Excel，或指定拆分页段（如 1-3,4-8）。"),
            ("查收输出文件", "生成的 .xlsx 或拆分后的 .pdf 自动保存至资料库，右侧直接预览。"),
        ],
        "prompts": [
            "把这份年度统计公报 PDF 第 5 到 12 页的所有表格提取成一个 Excel 工作簿",
            "将这 3 份招标附件 PDF 按顺序合并成一份文件，另把第 1-4 页单独拆出",
        ],
        "boundary": "专注 PDF 文件加工（抽表转 Excel / 拆页 / 合并）；若只是让模型阅读百页制度原文回答问题，由「PDF 长文档分页精读」MCP 负责；可视化批量水印/删页也可在「资料库 → 文档批处理」操作。",
    },
    "skill-chart-report": {
        "shot": "23_chat_md_plus_mermaid_table.png",
        "tagline": "纯离线生成 300 DPI 无乱码青衡配色中文统计图 PNG，直接插入 Word/PPT。",
        "scenarios": [
            "为正式公文汇报、总结材料生成高清可打印的柱状图、折线图、饼图 PNG",
            "自动匹配内网 49 款中文字库，彻底杜绝 Linux 环境中文方块乱码",
            "输出统一青衡深青商务配色图表，与国网汇报模板视觉风格天然一致",
        ],
        "steps": [
            ("提供数据或表格", "直接贴出指标数据或 @引用 资料库中的 Excel 统计表。"),
            ("指定图表类型", "说明需要柱状图、趋势折线图、横向排名条形图或占比饼图。"),
            ("下载或嵌入材料", "生成 300 DPI 高清 PNG 存入资料库，可继续让助手直接插进 PPT/Word。"),
        ],
        "prompts": [
            "根据这张月度完成率 Excel，生成一张 300 DPI 青衡配色的各单位完成率排名条形图 PNG",
            "把 1-12 月供电可靠率趋势画成带目标警戒线的中文高清折线图，准备放进汇报 PPT",
        ],
        "boundary": "专供导出可插入 Word/PPT/印刷的静态高清 PNG 配图；若只需在对话界面直接交互查看与筛选数据，由「对话内联交互图表看板（dsh-genui）」插件承接。",
    },
    "skill-multimodal-studio": {
        "shot": "02_chat_citation_and_tools.png",
        "tagline": "一站联动内网 OCR 识图、语音转写与文生图/图生图服务，打通图文音全模态。",
        "scenarios": [
            "识别扫描件 PDF、发票票据、红头文件拍照件中的文字与结构化表格",
            "对上传的音频文件执行语音转写或说话人分离提炼纪要要点",
            "按汇报场景描述生成无版权风险的内网配图、封面图或局部改图",
        ],
        "steps": [
            ("上传图文音素材", "在对话框拖入扫描图片、照片或音频文件，或直接描述配图需求。"),
            ("自动路由内网引擎", "技能通过平台开放能力网关自动调度已对接的 OCR / ASR / 生图服务。"),
            ("二次加工交付", "识别后的文字与生成的图片可直接衔接排版 Word、做 PPT 或存资料库。"),
        ],
        "prompts": [
            "对这张扫描件照片做高精度 OCR 识别，提取表格数据整理成 Excel",
            "帮我生成一张简洁现代的「智慧电网数字化转型」浅色汇报 PPT 封面背景图",
        ],
        "boundary": "联动平台已接入的识图、语音转写与生图引擎（按实际开通服务生效）；长时会议实时录音与三栏整理推荐使用左侧「工具箱 › → 会议纪要」工作台。",
    },
    "skill-dsh-intranet-spec": {
        "shot": "16_mirrors_guide_expanded.png",
        "tagline": "面向扩展与业务场景开发者的平台底座规范知识库（按需开启）。",
        "scenarios": [
            "开发独立 .tgz 业务应用或工作台插件时查询 Cordis 接缝与子路径规范",
            "查询青衡设计令牌（--q-*）、@dsh-web/ui 共享组件与开放网关 API 契约",
            "上线前对照 P-CHECK-1~6 防撞车规范与 8 项离线预检门禁排查打包问题",
        ],
        "steps": [
            ("在工具箱按需开启", "普通办公无需开启；研发人员在「工具箱 → 技能」打开开关即可。"),
            ("与扩展开发助手联动", "开启后向「扩展开发助手」提问，模型自动遵循最新底座契约编写代码。"),
            ("对照门禁自测", "结合「工具箱 → 开发者中心」完成离线自测与打包上传。"),
        ],
        "prompts": [
            "列出接入渝电小信开放网关 /api/open/v1/collab 多人协同接口的鉴权与调用规范",
            "我的插件打包后 8 项预检提示外链和路径不合规，按底座规范给出修改方案",
        ],
        "boundary": "面向研发人员按需开启，默认关闭不占用普通员工对话上下文；完整开发实操同步收录于《业务场景开发与迁入手册》。",
    },
    "browser": {
        "shot": "06_browser_login_pause_handoff.png",
        "tagline": "内置受控 Chromium 浏览器，支持点击翻页、表单查询与登录页暂停手登接管。",
        "scenarios": [
            "登录内网业务系统查询台账、导出数据或自动翻页汇总业务待办",
            "遇到登录页或验证码时自动暂停并在右侧实时画布交由员工本人手登，口令零落盘",
            "严格遵守出站访问规则，并硬阻断访问管理后台保障系统安全",
        ],
        "steps": [
            ("点亮底栏开关", "在对话底栏点击「网页操作」胶囊即可挂载（也可在工具箱随时启停）。"),
            ("下达页面操作目标", "给出目标系统网址与查询、筛选或采集要求，右侧自动打开实时浏览画布。"),
            ("登录接管后自动续跑", "需要账号登录时在右侧画布亲自输入，登录完成后点「继续」即自动接管后续步骤。"),
        ],
        "prompts": [
            "打开这个内网门户页面，帮我筛选本月状态为「待处理」的工单并汇总成 Excel",
            "进入报表系统（登录页请暂停让我手登），导出本季度运行指标并帮我提炼异常项",
        ],
        "boundary": "适用于需要登录态、点击筛选或动态渲染的交互网页；若只需抓取免登录静态公告正文，使用「受控网页正文速抓」更快更轻量。",
    },
    "mcp-pdf": {
        "shot": "15_toolbox_mcps_4_official.png",
        "tagline": "百页制度、招标书与技术规范书按页精准精读，不丢细节、不撑爆上下文。",
        "scenarios": [
            "审阅上百页的国网管理制度、技术规范书或项目可研报告并精准定位条款",
            "按章节或页码范围逐页核查合同关键指标、评分标准与合规红线",
            "对比两份长篇 PDF 规范文件在具体页码处的修订差异",
        ],
        "steps": [
            ("放入个人资料库", "将长篇 PDF 上传至个人资料库或直接拖入对话窗口。"),
            ("提问具体条款", "直接让助手定位某项条款、指标或按页摘要（无需手动拆文件）。"),
            ("自动分页读取", "连接器按需读取对应页码内容并给出带页码出处的准确答复。"),
        ],
        "prompts": [
            "帮我通读资料库里这份 120 页的招标规范书，列出所有带星号（★）的实质性响应条款及页码",
            "定位这份安全规程 PDF 中关于高空作业审批流程的具体章节并逐条摘录",
        ],
        "boundary": "专攻「按页精读长 PDF 原文回答问题」；若需把 PDF 表格导成 Excel 或拆分合并 PDF 文件，由「PDF 表格提取与拆并」技能负责。",
    },
    "mcp-fetch": {
        "shot": "06_browser_login_pause_handoff.png",
        "tagline": "遵守出站白名单的轻量网页正文速抓工具，秒级读取免登录门户公告。",
        "scenarios": [
            "快速读取免登录的内网公告、行业政策网页或技术文档正文并提炼摘要",
            "比「网页操作（浏览器）」更轻更快，无须启动完整 Chromium 实例",
            "仅访问平台允许范围内的内网网页，保障数据与网络安全",
        ],
        "steps": [
            ("粘贴目标网址", "在对话中直接给出允许访问的网页 URL 并说明需要提取的内容。"),
            ("秒级清洗正文", "连接器受控拉取页面并自动去除杂乱导航标签，清洗为干净正文。"),
            ("汇总对比输出", "基于抓取到的真实正文直接生成要点纪要或结构化对照表。"),
        ],
        "prompts": [
            "帮我抓取这个内网技术公告页面的正文内容，提炼出升级时间窗口与注意事项",
            "读取这两个公开标准说明页，帮我对比新旧版本的核心变更条款",
        ],
        "boundary": "仅适用免登录静态/公开网页速读；若目标业务系统需要人工登录、点击翻页、填表或勾选查询，请开启底栏「网页操作」受控浏览器。",
    },
    "dsh-univer-office": {
        "shot": "24_library_native_preview.png",
        "tagline": "核心底座零水印在线办公套件：Word/Excel 实时直编，PPT/PDF/OFD 高清预览。",
        "scenarios": [
            "在资料库或对话右侧栏直接点击 .docx / .xlsx / .csv 在线编辑并自动回存",
            "无需本地安装 WPS/Office，直接高清逐页审阅 .ofd / .pdf / .pptx 及旧版 .doc/.xls",
            "支持对话中点击表格/文档卡片自动在右侧宽屏画布展开同步审阅与微调",
        ],
        "steps": [
            ("核心底座默认开启", "无需手动配置，所有员工登录后立即拥有完整在线直编与预览能力。"),
            ("单击文件直进编辑", "在资料库或对话交付卡片中单击 Word/Excel，右侧立即展开编辑画布。"),
            ("自动保存与协同", "修改自动防抖回存原文件；需多人同编时可在资料库一键发起「共享协同」。"),
        ],
        "prompts": [
            "帮我整理这份预算 Excel 后保存，我在右侧在线表格里再微调几个数字",
            "把资料库里的这份旧版 .doc 和 .ofd 文件打开预览并转成可编辑新版格式",
        ],
        "boundary": "核心底座能力常驻开启；Word/Excel 支持原位直编，.pptx/.pdf/.ofd 提供高清逐页版式预览（PPT 编辑请前往「演示文稿」工作台）。",
    },
    "dsh-ppt": {
        "shot": "07_toolbox_workbench_plugins.png",
        "tagline": "内置可视化演示文稿工作台：24 套主题 + 20 套场景蓝图，纯离线做出高颜值 PPT。",
        "scenarios": [
            "根据 Word 汇报稿、会议纪要或要点大纲一键策划生成 16:9 可编辑汇报 PPT",
            "在独立「演示文稿」工作台中逐页预览、微调排版、换主题与撤销重做",
            "纯离线导出标准 .pptx、高清 PDF/PNG 讲义及可放映 HTML，支持 7 天回收站",
        ],
        "steps": [
            ("对话生成或直入工作台", "可直接在对话交代主题，或点左侧「工具箱 › → 演示文稿」打开工作台（可星标钉选）。"),
            ("选主题与逐页精修", "内置 24 套商务主题与 6 套母版，支持局部改页、补数据图表与版式自检。"),
            ("导出归档复用", "工程统一存放在「资料库 → 演示文稿/」，随时导出 .pptx 或 PDF 汇报使用。"),
        ],
        "prompts": [
            "根据资料库里的《年度工作总结.docx》，策划一套 12 页商务青色风格的汇报 PPT",
            "把当前这套演示文稿第 4 页改成三栏对比布局，并导出可编辑 .pptx 和 PDF",
        ],
        "boundary": "核心底座能力常驻开启，为平台唯一 PPT 制作与可视化编辑入口；删除工程自动进入 7 天个人回收站防误删。",
    },
    "dsh-kill-ai-slop": {
        "shot": "05_chat_employee_and_diff_review.png",
        "tagline": "面向已成稿 Word/PPT/Excel/PDF 的三维体检与引文回溯，一眼揪出 AI 套话与空转。",
        "scenarios": [
            "上会汇报前对写好的 Word/PPT/PDF 成品做「表达、执行、决策」三维体检打分",
            "自动定位「打造闭环、全面赋能、抓实抓细」等空洞套话并给出实话改写建议",
            "逐条核对报告里引用的政策原文或数据出处，防止张冠李戴与虚假引用",
        ],
        "steps": [
            ("提交已成稿材料", "在对话中拖入待审阅的 Word、PPT、PDF 或 Markdown 成品文件。"),
            ("一键执行三维体检", "要求助手「帮我做一遍去 AI 味质检和引文核查」。"),
            ("逐条审改定稿", "查看分维评分、问题定位清单与直白改写建议，按需定向修改。"),
        ],
        "prompts": [
            "帮我对这份《数字化转型汇报.docx》做一次去 AI 味三维质检，标出空话套话并给改写建议",
            "核查这份调研报告里引用的所有数据和结论是否能在附带的原始资料中找到依据",
        ],
        "boundary": "专注「成品多格式材料的客观质检与引文核查」，与「国网公文写作与排版合稿（起草+排版）」分工互补、互不替代。",
    },
    "dsh-md-plus": {
        "shot": "23_chat_md_plus_mermaid_table.png",
        "tagline": "纯离线在对话里直接画可缩放/导出的流程图、架构图与带表头冻结的清晰长表。",
        "scenarios": [
            "梳理业务审批流程、系统架构图、时序图或状态机并直接以清晰矢量图展示",
            "一键将对话中渲染的 Mermaid 流程图放大全屏审阅或导出高清 PNG/SVG",
            "长数据表自动粘性表头与一键复制为 CSV/Markdown，查看代码日志一目了然",
        ],
        "steps": [
            ("默认自动生效", "平台基础组件默认开启，无需任何手动开关或额外语法记忆。"),
            ("要求画流程图", "直接说「把这套审批流程画成泳道流程图」或「画一张系统架构图」。"),
            ("缩放与一键导出", "鼠标悬停图表右上角即可全屏查看、放大缩小或导出 PNG/SVG 插进材料。"),
        ],
        "prompts": [
            "把这份管理办法里的物资采购审批节点梳理成一张清晰的 Mermaid 流程图",
            "用时序图画出单点登录认证与容器唤醒的完整交互步骤",
        ],
        "boundary": "负责流程图/架构图/时序图与表格增强排版；统计柱状/折线/指标交互看板由「对话内联交互图表看板」插件承接。",
    },
    "dsh-genui": {
        "shot": "23_chat_md_plus_mermaid_table.png",
        "tagline": "在对话回复中直接呈现可交互的统计图表、指标看板与多方案测算卡片。",
        "scenarios": [
            "汇报数据分析时，在回答内直接弹出可鼠标悬停看数值的折线/柱状/雷达图",
            "展示多单位 KPI 指标卡、红黄绿风险预警看板与可切换对比标签页",
            "做预算或电价测算时呈现带滑块/切换项的轻量交互对比视图",
        ],
        "steps": [
            ("默认按需省流模式", "卡片渲染器常驻就绪，日常问答零上下文占用；需要交互图表时自动按需加载完整 12 类图表规范，也可在「设置 → 偏好设置」调整常驻档位。"),
            ("自然语言要可视化", "分析数据时顺口要求「用可视化图表/指标看板呈现结果」。"),
            ("实时交互洞察", "直接在对话卡片中悬停看明细、切页签对比，直观辅助业务研判。"),
        ],
        "prompts": [
            "分析这份各单位月度指标 Excel，用交互式趋势折线图和关键指标看板展示排名与预警",
            "对比三种服务器扩容方案的成本与并发承载能力，做成可视化对比卡片",
        ],
        "boundary": "负责对话界面内的实时交互图表与看板；若需要导出 300 DPI 静态图嵌入 Word/PPT 打印，请使用「Word/PPT 高清中文配图生成」技能。",
    },
    "dsh-compaction-weave": {
        "shot": "01_chat_home_zh_clean.png",
        "tagline": "纯离线多层长上下文压缩引擎：零 LLM 历史折迭 + 中文结构化摘要 + 原文归档按需回查。",
        "scenarios": [
            "多轮长任务、批量台账分析与复杂材料编写中自动控制上下文占用，告别中途爆窗失忆",
            "阶段 1 零模型耗时自动折迭早期冗余工具输出，保护 GPU 前缀 KV 缓存命中率",
            "压缩原文同步以 zstd 无损归档，助手可随时通过 history_search/history_read 精准回查任意细节",
        ],
        "steps": [
            ("默认静默运行", "作为平台基础引擎默认开启，阈值与保留比例由运营管理台统一动态治理，无需员工手工干预。"),
            ("长任务自动接力", "上下文临近阈值自动完成中文结构化压缩与任务约束核对，持续稳定推进多步工作。"),
            ("按需回查归档原文", "若后续需要核对早期某条明细数字，直接追问即可自动从归档记录精准取回原话。"),
        ],
        "prompts": [
            "继续基于前面 15 轮分析的各单位台账，汇总生成最终整改方案并导出 Word",
            "帮我回查一下刚才最早那份材料里提到的迎峰度夏关键指标原话",
        ],
        "boundary": "平台基础上下文治理引擎，与个人长期跨会话记忆（dsh-prime-memory）正交共存、互不覆盖。",
    },
    "@deepseek-ai/dsh-session-auto-resume": {
        "shot": "01_chat_home_zh_clean.png",
        "tagline": "容器滚动升级或意外重启后自动衔接未完成长任务，中断不丢上下文、不重复返工。",
        "scenarios": [
            "平台发布新版本回收旧实例或网络波动重连后，自动续跑中断前正在执行的多步任务",
            "结合平台跨节点共享存储无缝恢复会话上下文，减少长文档与复杂批处理任务重做成本",
            "普通员工无感知启用，兼顾系统热更新平滑性与办公任务连续性",
        ],
        "steps": [
            ("平台基础默认开启", "随黄金工作台默认预装启用，无需额外配置开关。"),
            ("中断后自动续接", "工作台重启恢复连接后自动检测未完结任务状态并衔接执行。"),
            ("确认交付结果", "直接在原会话内查看续跑完成后的汇总结果与交付物卡片。"),
        ],
        "prompts": [
            "继续完成刚才中断前的多表汇总任务并核对数据完整性",
            "检查上一轮生成到一半的汇报材料并补齐剩余章节",
        ],
        "boundary": "平台官方中断恢复基础设施插件，不新增冗余 UI 菜单，与个人定时任务和会话检索正交协同。",
    },
    "@deepseek-ai/dsh-timeline": {
        "shot": "05_chat_employee_and_diff_review.png",
        "tagline": "按需开启的多步骤任务时间线视图，清晰回溯长会话中各阶段节点与工具演进过程。",
        "scenarios": [
            "深度复盘包含数十步工具调用的复杂调研、核对或研发排查会话",
            "按时间节点快速定位关键里程碑、文档改动与中间检查结果",
            "需要精细把控长链路执行节奏时在工具箱按需启用，日常保持界面极简清爽",
        ],
        "steps": [
            ("工具箱按需开启", "在左侧「工具箱 › → 更多… → 工作台插件」中一键开启「任务时间线视图」。"),
            ("浏览多步任务脉络", "在长会话中按阶段回看每一步工具调用与关键节点演进。"),
            ("按需随时开关", "轻量日常问答时可随时关闭保持极简界面，不影响已有历史会话。"),
        ],
        "prompts": [
            "帮我分步梳理这份专项检查方案的执行阶段、关键产物与核验清单",
            "回溯本轮多步数据分析过程中的各个关键中间结论",
        ],
        "boundary": "按需开启的会话时间线增强视图，与管理员专属脱敏诊断轨迹导出互为补充。",
    },
    "dsh-prime-memory": {
        "shot": "20_settings_appearance_two_options.png",
        "tagline": "纯后台异步批量沉淀您的写作风格、常用口径与部门术语，零前台卡顿且全透明可管。",
        "scenarios": [
            "后台独立记忆模型自动完成分层提取，绝不打断或阻塞当前正常聊天",
            "在个人隔离空间独立保存并内置 8 类密钥写前脱敏，绝不与其他同事串联",
            "随时在「设置 → 个人记忆」按分类/适用范围检索、编辑、删除或看记忆时间线",
        ],
        "steps": [
            ("日常对话后台自动积累", "正常办公对话结束即由后台异步提炼，也可直接说「记住以后写周报按三段式」即时落库。"),
            ("新会话无缝延续", "下次新开对话写同类型材料时，系统纯离线中文检索召回相关记忆，直接按您的习惯出稿。"),
            ("透明管理与清理", "点左下角姓名 →「个人记忆」随时增删改任意记忆条目，完全自主可控。"),
        ],
        "prompts": [
            "请记住：我负责运检专业汇报，文中涉及电压等级一律用 kV 书写，金额保留两位小数",
            "看看你目前记住了我哪些写作偏好和常用统计口径？",
        ],
        "boundary": "个人隔离存储、纯后台异步蒸馏，零前台插话；可在「设置 → 个人记忆」统一透明治理。",
    },
    "dsh-sgcc-sso-auth": {
        "shot": "11_sso_login_cq_logo.png",
        "tagline": "国网内网邮箱一体化原生插件：安全登录弹窗与纯 API 查信/下附件/发信技能合二为一。",
        "scenarios": [
            "通过独立密码框安全完成 ISC SM2/SM3 登录，凭据直通本人隔离容器、绝不进聊天记录",
            "早间一键梳理今日未读邮件、按关键词检索历史来往并批量下载附件归档至个人资料库",
            "代拟回复草稿并在您人工确认收件人与正文后再正式发送，随时在「设置 → 账户」管理登录态",
        ],
        "steps": [
            ("点击底栏入口", "点击对话底栏「内网邮箱」胶囊（未登录时自动弹出安全认证框输入域账号密码）。"),
            ("对话查信与归档附件", "亮起绿点后直接说「梳理今日未读邮件」或「把本周汇报邮件的附件存到资料库」。"),
            ("确认后发信或退出", "涉及发信、删信前均先列摘要请您确认；不需要时可在工具箱单开关整体关闭。"),
        ],
        "prompts": [
            "帮我梳理今天收件箱里的未读邮件，列出每封的核心事项和截止时间",
            "搜索本周关于「迎峰度夏」的邮件，把其中的 Word/Excel 附件下载保存到资料库",
        ],
        "boundary": "单插件原生内置认证弹窗与邮箱技能（无需重复配两项）；平台数据库零业务口令留存，发信/删信严格人工确认，遇风控验证码自动停手。",
    },
    "dsh-ask-selection": {
        "shot": "05_chat_employee_and_diff_review.png",
        "tagline": "在对话回复或右侧文档里选中任意一句话右键，精准追问、润色或核实术语。",
        "scenarios": [
            "长篇回答中只对某一段表述不满意，划词右键直接要求局部重写或精简",
            "阅读右侧栏文档预览时，选中陌生专业名词或数据条款一键发起定向追问",
            "免去手动复制粘贴整段引文，精准锚定修改范围不跑偏",
        ],
        "steps": [
            ("鼠标划选文字", "在助手回复或右侧文档预览区，用鼠标拖选需要追问或修改的段落。"),
            ("右键选择操作", "点击右键菜单中的追问/改稿项，所选原文会自动附着在输入框上方。"),
            ("输入简短指令", "只需补充一句「改成更简练的汇报口吻」或「解释这条依据」即可发送。"),
        ],
        "prompts": [
            "（划选某段正文后）把这段话压缩到 80 字以内，去掉虚词保留具体数据",
            "（划选某条制度原文后）用大白话解释这条规定的适用条件和例外情形",
        ],
        "boundary": "专注局部划词精准交互；若需撤销重发一整轮历史提问，请使用「历史消息编辑与回滚」插件。",
    },
    "@showin2333/dsh-plugin-share-image": {
        "shot": "02_chat_citation_and_tools.png",
        "tagline": "勾选精彩问答一键生成带「渝电小信」印记的高清长图，汇报分享一目了然。",
        "scenarios": [
            "将多轮核心结论、对比表格或分析过程拼成一张排版整洁的高清 PNG 长图",
            "方便在微信/i国网沟通群或汇报 PPT 中直接贴图分享，无需零散截多张屏",
            "自动过滤多余操作按钮，保留干净对话视觉与「渝电小信」水印落款",
        ],
        "steps": [
            ("点击回复操作栏", "在任意一轮助手回复下方操作条点击「生成分享长图」图标。"),
            ("勾选需导出轮次", "按需自由勾选 1 轮或多轮问答，实时预览拼接排版效果。"),
            ("一键下载高清 PNG", "确认效果后点击导出，直接保存高分辨率 PNG 图片到本地。"),
        ],
        "prompts": [
            "（完成一轮深度分析后）直接点击回复下方「分享长图」按钮勾选本轮问答导出",
            "（对比完多个方案后）勾选核心问答与结论表拼接导出 PNG 发给团队参考",
        ],
        "boundary": "专用于导出聊天记录长图分享；正式可编辑文稿请导出为 Word/Excel/PPT 文档。",
    },
    "dsh-message-rewind": {
        "shot": "14_skill_jumped_to_chat.png",
        "tagline": "随时修改已发出的历史提问并回滚到该节点重跑，思路走偏一键重来不污染上下文。",
        "scenarios": [
            "提问漏了关键约束条件导致模型答偏，直接编辑原提问原地重跑",
            "长对话中途想换一种分析角度，回滚到前面节点重新推演，避免旧错答案干扰",
            "比「再补一句纠正」更省上下文窗口，回答质量更稳、缓存命中更高",
        ],
        "steps": [
            ("悬停历史提问", "将鼠标移到您此前发送的某一条提问气泡旁，点击「编辑/回滚」按钮。"),
            ("修改提问内容", "补充或调整要求后确认，系统自动清理该节点之后的旧分支记录。"),
            ("按新思路重跑", "助手基于干净的上文上下文立即重新给出更贴合目标的回答。"),
        ],
        "prompts": [
            "（发现提问漏了时间范围时）点击原提问旁的回滚编辑按钮，补上「仅统计 2026 年 Q3」重跑",
            "（想对比不同写作口吻时）回滚至起草节点，将要求改为「面向分管领导的一页式要点」",
        ],
        "boundary": "专注会话节点回滚重推演；不会删除您已经保存到「资料库」里的正式文件。",
    },
    "@deepseek-ai/dsh-experimental-session-titles-bundle": {
        "shot": "01_home_hero_and_nav.png",
        "tagline": "随对话推进自动提炼精准中文标题，告别满屏「新对话」，历史记录一眼找到。",
        "scenarios": [
            "多轮对话主题演进后，左侧历史列表自动更新为凝练准确的业务议题标题",
            "配合左侧「按员工 | 按时间」分组与默认 3 条清爽折叠，历史管理井井有条",
            "全程后台静默运行，零打扰、不改变对话正文",
        ],
        "steps": [
            ("默认静默运行", "作为平台基础体验组件默认开启，无需任何手动设置。"),
            ("正常开展对话", "发出首轮问题并深入讨论后，系统自动提炼主旨刷新左侧标题。"),
            ("随时按需改名", "如希望自定义更贴合项目的名称，仍可在左侧会话菜单手动重命名。"),
        ],
        "prompts": [
            "（开启新会话正常提问后，左侧会话列表会自动生成如「迎峰度夏保供方案起草」等精准标题）",
            "（无需专门指令，自动配合「跨历史会话检索」提升后续回溯效率）",
        ],
        "boundary": "只自动维护左侧会话标题，不修改您的对话内容或资料库文件名。",
    },
    "@deepseek-ai/dsh-experimental-session-search": {
        "shot": "04_library_nested_search.png",
        "tagline": "跨全部历史会话全文检索过往问答与结论，几天前的讨论一秒翻出。",
        "scenarios": [
            "想找上周问过的某条政策依据或测算口径，输入关键词直接跨所有会话定位",
            "允许助手在回答新问题时主动召回您在历史会话里已确认过的背景结论",
            "配合 Ctrl/Cmd+K 全局快捷搜索，文档与对话双轨秒达",
        ],
        "steps": [
            ("全局或对话检索", "点击左侧搜索框 / 按 Ctrl+K，或直接在对话中让助手查过往讨论。"),
            ("输入业务关键词", "输入项目名、文件号或任意片断关键词，秒级列出命中历史会话。"),
            ("一键跳转回看", "点击命中结果直达对应历史会话，继续追问或复用结论。"),
        ],
        "prompts": [
            "帮我查一下之前哪次对话里讨论过「配网改造资金口径」，把当时的结论列出来",
            "搜索我历史会话中提到过「迎峰度夏指标」的记录",
        ],
        "boundary": "专注检索本人历史对话记录；检索个人文档或公司制度库请使用「资料库」搜索或底栏「引用资料库」。",
    },
    "dsh-language-guard": {
        "shot": "02_chat_citation_and_tools.png",
        "tagline": "零缓存损耗锁定模型思考、步骤说明与工具描述为规范简体中文，告别满屏英文刷屏。",
        "scenarios": [
            "解决内网开源大模型思考过程、工具调用说明（运行命令/代码）频繁夹杂英文的问题",
            "兼顾过程静噪：把规划留在可折叠思考抬头内，工具间隙不再刷屏念白",
            "严格保留代码、命令、文件路径与原始报错原文不乱翻，兼顾专业准确性",
        ],
        "steps": [
            ("默认全员生效", "平台基础组件默认常驻开启，不增加额外 LLM 调用、100% 保持显存前缀缓存。"),
            ("展开按需查看", "思考过程默认折叠为单行动态中文抬头，点击即可展开完整中文推理。"),
            ("支持临时切换", "如需撰写纯英文邮件或外文材料，直接输入 /language 命令按需临时切换。"),
        ],
        "prompts": [
            "（正常提问即可体验全程规范中文思考与安静步骤输出，无需任何附加指令）",
            "/language en（写纯英文涉外材料时可临时切换，完成后切回中文即可）",
        ],
        "boundary": "基础语言护栏插件，纯提示词级零额外推理耗时，不修改模型权重。",
    },
    "@jeffreylong/dsh-mindmap": {
        "shot": "07_toolbox_workbench_plugins.png",
        "tagline": "在右侧栏纯离线查看、展开与编辑思维导图（按需开启，支持 .xmind/.mm/.opml）。",
        "scenarios": [
            "直接在工作台右侧画布打开并交互浏览同事发来的 .xmind / .mm / .km 思维导图",
            "让助手读取思维导图大纲脉络，直接按指令增删节点、补全子分支并回存",
            "梳理复杂项目 WBS 任务拆解或会议头脑风暴结构，直观可视",
        ],
        "steps": [
            ("工具箱按需开启", "前往「工具箱 → 工作台插件」开启开关并点「立即重启工作台生效」。"),
            ("打开导图文件", "在资料库单击 .xmind / .mm 文件，右侧自动以交互思维导图展开。"),
            ("对话联动改图", "可直接让助手「按这份方案把第三分支细化出 5 个子任务并更新导图」。"),
        ],
        "prompts": [
            "读取资料库里这份《年度重点工作拆解.xmind》的大纲，帮我补齐保障措施分支",
            "帮我把这份项目推进方案整理成一份结构清晰的 .xmind 思维导图",
        ],
        "boundary": "按需开启插件，负责思维导图「在线可视化查看与节点编辑」；若要把导图一键导出为 Excel 跟踪台账，请配套开启「思维导图转推进台账」。",
    },
    "dsh-xmind-excel": {
        "shot": "24_library_native_preview.png",
        "tagline": "将 .xmind 思维导图一键无损转成大纲表、检查清单或合并矩阵 Excel 台账（按需开启）。",
        "scenarios": [
            "头脑风暴画完 XMind 任务拆解后，秒级转成带层级的 Excel 工作推进台账",
            "将制度要点或检查项导图导出为可勾选打分的检查清单表格",
            "支持自由选择大纲表、检查清单与合并单元格矩阵三种专业表格版式",
        ],
        "steps": [
            ("工具箱按需开启", "前往「工具箱 → 工作台插件」开启开关并重启工作台生效。"),
            ("上传 .xmind 文件", "拖入或 @引用 资料库中的 .xmind 思维导图文件。"),
            ("指定表式一键导出", "说明转换为大纲表、检查清单还是合并矩阵，生成的 .xlsx 立即可直编。"),
        ],
        "prompts": [
            "把这份《安全大检查要点.xmind》转换成检查清单版式的 Excel 推进台账",
            "将这份项目 WBS 导图导出为合并单元格矩阵样式的 .xlsx 并存到资料库",
        ],
        "boundary": "按需开启插件，专注 .xmind → .xlsx 结构化台账转换；若需在画布上直接看图和改节点，请配套开启「思维导图右侧栏查看与编辑」。",
    },
}


def _collect_all_builtin_items() -> list[dict]:
    from app.builtin_capabilities import (
        BUILTIN_DIGITAL_EMPLOYEES,
        BUILTIN_GENERAL_MCPS,
        BUILTIN_GENERAL_SKILLS,
    )

    manifest = json.loads((REPO_ROOT / "deploy/plugins-manifest.json").read_text("utf-8"))
    items: list[dict] = []
    for row in BUILTIN_DIGITAL_EMPLOYEES:
        items.append({
            "item": row["item"],
            "category": "preset",
            "title": row["title"],
            "description": row["description"],
            "version": row.get("version", "1.0.0"),
            "default_enabled": bool(row.get("default_enabled", True)),
        })
    for row in BUILTIN_GENERAL_SKILLS:
        items.append({
            "item": row["item"],
            "category": "skill",
            "title": row["title"],
            "description": row["description"],
            "version": row.get("version", "1.0.0"),
            "default_enabled": bool(row.get("default_enabled", True)),
        })
    for row in BUILTIN_GENERAL_MCPS:
        items.append({
            "item": row["item"],
            "category": "mcp",
            "title": row["title"],
            "description": row["description"],
            "version": row.get("version", "1.0.0"),
            "default_enabled": bool(row.get("default_enabled", True)),
        })
    for row in manifest.get("plugins") or []:
        items.append({
            "item": row["id"],
            "category": "plugin",
            "title": row["title"],
            "description": row["description"],
            "version": row.get("version", "1.0.0"),
            "default_enabled": bool(row.get("default_enabled", False)),
        })
    return items


def _draw_slide_header(canvas: Image.Image, item: dict, page_tag: str) -> None:
    draw = ImageDraw.Draw(canvas)
    w = canvas.width
    # 顶部品牌细条
    draw.rectangle((0, 0, w, 6), fill=C_BRAND)
    if LOGO_PATH.is_file():
        with Image.open(LOGO_PATH) as lg:
            lg = lg.convert("RGBA").resize((34, 34), Image.Resampling.LANCZOS)
            canvas.paste(lg, (44, 24), lg)
    draw.text((88, 29), "渝电小信 · 功能导览", font=_pick_font(True, 20), fill=C_BRAND_DARK)
    cat_zh = CATEGORY_LABELS.get(item["category"], "平台能力")
    nx = _draw_pill(draw, 370, 26, cat_zh, _pick_font(True, 15), C_BRAND_SOFT, C_BRAND)
    status_lbl = "默认开启" if item["default_enabled"] else "按需开启"
    st_bg = (220, 252, 231) if item["default_enabled"] else C_AMBER_BG
    st_fg = (21, 128, 61) if item["default_enabled"] else C_AMBER_FG
    _draw_pill(draw, nx + 10, 26, status_lbl, _pick_font(True, 15), st_bg, st_fg)
    # 右上角页标
    f_tag = _pick_font(False, 16)
    tb = draw.textbbox((0, 0), page_tag, font=f_tag)
    draw.text((w - 44 - (tb[2] - tb[0]), 30), page_tag, font=f_tag, fill=C_TEXT3)
    draw.line((44, 72, w - 44, 72), fill=C_BORDER, width=1)


def _render_slide1(item: dict, prof: dict) -> Image.Image:
    im = Image.new("RGB", (1280, 720), C_BG)
    _draw_slide_header(im, item, "01 / 功能定位与界面预览")
    draw = ImageDraw.Draw(im)

    # 左侧信息区 (x: 44..565)
    y = 94
    y = _draw_wrapped(draw, 44, y, item["title"], _pick_font(True, 34), C_TEXT1, 520, line_gap=8, max_lines=2)
    y += 10
    y = _draw_wrapped(draw, 44, y, prof["tagline"], _pick_font(False, 20), C_BRAND_DARK, 520, line_gap=7, max_lines=3)
    y += 18

    # 适用场景卡
    draw.rounded_rectangle((44, y, 566, 515), radius=14, fill=C_WHITE, outline=C_BORDER, width=1)
    draw.text((64, y + 16), "核心用途与典型场景", font=_pick_font(True, 18), fill=C_BRAND)
    sy = y + 48
    for idx, sc in enumerate(prof["scenarios"][:3], 1):
        draw.ellipse((64, sy + 5, 86, sy + 27), fill=C_BRAND_SOFT)
        draw.text((70, sy + 6), str(idx), font=_pick_font(True, 15), fill=C_BRAND)
        sy = _draw_wrapped(draw, 98, sy + 2, sc, _pick_font(False, 17), C_TEXT1, 448, line_gap=6, max_lines=2)
        sy += 12

    # 分工边界提示卡
    draw.rounded_rectangle((44, 534, 566, 668), radius=14, fill=C_BRAND_SOFT, outline=(187, 224, 217), width=1)
    draw.text((64, 548), "定位边界与配合关系", font=_pick_font(True, 16), fill=C_BRAND_DARK)
    _draw_wrapped(draw, 64, 574, prof["boundary"], _pick_font(False, 15), C_TEXT2, 482, line_gap=6, max_lines=4)

    # 右侧实机截图框
    _paste_framed_shot(im, prof["shot"], (596, 94, 1236, 668))

    # 底部栏
    draw.text((44, 686), f"能力标识：{item['item']}  ·  版本 v{item['version']}", font=_pick_font(False, 14), fill=C_TEXT3)
    return im


def _render_slide2(item: dict, prof: dict) -> Image.Image:
    im = Image.new("RGB", (1280, 720), C_BG)
    _draw_slide_header(im, item, "02 / 三步快速上手与提问示范")
    draw = ImageDraw.Draw(im)

    draw.text((44, 92), f"三步用好「{item['title']}」", font=_pick_font(True, 28), fill=C_TEXT1)

    # 3 张等宽步骤卡
    card_w = 376
    gap = 32
    y_top = 148
    y_bot = 366
    for idx, (st_title, st_body) in enumerate(prof["steps"][:3]):
        x0 = 44 + idx * (card_w + gap)
        x1 = x0 + card_w
        draw.rounded_rectangle((x0, y_top, x1, y_bot), radius=16, fill=C_WHITE, outline=C_BORDER, width=1)
        draw.rounded_rectangle((x0 + 22, y_top + 22, x0 + 62, y_top + 62), radius=12, fill=C_BRAND)
        draw.text((x0 + 34, y_top + 28), f"0{idx + 1}", font=_pick_font(True, 18), fill=C_WHITE)
        draw.text((x0 + 76, y_top + 30), st_title, font=_pick_font(True, 21), fill=C_TEXT1)
        _draw_wrapped(draw, x0 + 22, y_top + 82, st_body, _pick_font(False, 17), C_TEXT2, card_w - 44, line_gap=8, max_lines=5)

    # 典型提问示例区
    draw.text((44, 396), "直接复制可用的典型提问示例", font=_pick_font(True, 22), fill=C_BRAND_DARK)
    py = 438
    for idx, pr in enumerate(prof["prompts"][:2], 1):
        draw.rounded_rectangle((44, py, 1236, py + 94), radius=14, fill=C_WHITE, outline=(187, 224, 217), width=2)
        draw.rounded_rectangle((44, py, 52, py + 94), radius=4, fill=C_BRAND)
        draw.text((70, py + 14), f"示例 {idx}", font=_pick_font(True, 15), fill=C_BRAND)
        _draw_wrapped(draw, 70, py + 40, f"“{pr}”", _pick_font(False, 19), C_TEXT1, 1140, line_gap=6, max_lines=2)
        py += 112

    draw.text((44, 678), "提示：在「工具箱」点击卡片右上角开关可随时启用或关闭，核心底座能力常驻生效。", font=_pick_font(False, 15), fill=C_TEXT3)
    return im


def _render_slide3(item: dict, prof: dict) -> Image.Image:
    im = Image.new("RGB", (1280, 720), C_BRAND_DARK)
    draw = ImageDraw.Draw(im)
    # 柔和装饰几何
    draw.ellipse((920, -140, 1460, 400), fill=(0, 92, 78))
    draw.ellipse((-120, 420, 380, 920), fill=(0, 92, 78))

    if LOGO_PATH.is_file():
        with Image.open(LOGO_PATH) as lg:
            lg = lg.convert("RGBA").resize((68, 68), Image.Resampling.LANCZOS)
            im.paste(lg, (606, 120), lg)

    cat_zh = CATEGORY_LABELS.get(item["category"], "平台能力")
    title = item["title"]
    f_t = _pick_font(True, 42)
    tb = draw.textbbox((0, 0), title, font=f_t)
    draw.text(((1280 - (tb[2] - tb[0])) // 2, 224), title, font=f_t, fill=C_WHITE)

    sub = f"{cat_zh}  ·  {'全员默认开启' if item['default_enabled'] else '按需一键开启'}  ·  v{item['version']}"
    f_s = _pick_font(False, 22)
    sb = draw.textbbox((0, 0), sub, font=f_s)
    draw.text(((1280 - (sb[2] - sb[0])) // 2, 294), sub, font=f_s, fill=(187, 247, 208))

    # 居中简介卡
    draw.rounded_rectangle((190, 360, 1090, 520), radius=18, fill=(0, 88, 75), outline=(45, 160, 142), width=2)
    _draw_wrapped(draw, 230, 392, prof["tagline"] + "\n\n" + prof["boundary"], _pick_font(False, 20), (236, 253, 245), 820, line_gap=10, max_lines=4)

    foot = "打开左侧「工具箱」即可立即启用或查看详情"
    f_f = _pick_font(False, 17)
    fb = draw.textbbox((0, 0), foot, font=f_f)
    draw.text(((1280 - (fb[2] - fb[0])) // 2, 610), foot, font=f_f, fill=(167, 243, 208))
    return im


def _render_manual_pdf(item: dict, prof: dict, out_pdf: Path, *, shot_override: Path | None = None) -> None:
    # A4 200 DPI (1654 x 2339) 高清中文单页图文操作说明书
    w, h = 1654, 2339
    im = Image.new("RGB", (w, h), C_WHITE)
    draw = ImageDraw.Draw(im)

    # 顶部横幅
    draw.rectangle((0, 0, w, 250), fill=C_BRAND_DARK)
    draw.rectangle((0, 250, w, 260), fill=(16, 185, 129))
    if LOGO_PATH.is_file():
        with Image.open(LOGO_PATH) as lg:
            lg = lg.convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
            im.paste(lg, (84, 52), lg)
    draw.text((166, 62), "渝电小信 · 功能使用说明", font=_pick_font(True, 30), fill=(209, 250, 229))
    cat_zh = CATEGORY_LABELS.get(item["category"], "平台能力")
    nx = _draw_pill(draw, 84, 142, cat_zh, _pick_font(True, 22), (0, 130, 110), C_WHITE, pad_x=20, pad_y=8)
    nx = _draw_pill(
        draw,
        nx + 14,
        142,
        "全员默认开启" if item["default_enabled"] else "工具箱按需开启",
        _pick_font(True, 22),
        (209, 250, 229) if item["default_enabled"] else C_AMBER_BG,
        C_BRAND_DARK if item["default_enabled"] else C_AMBER_FG,
        pad_x=20,
        pad_y=8,
    )
    _draw_pill(draw, nx + 14, 142, f"版本 v{item['version']}", _pick_font(False, 20), (0, 92, 78), (226, 252, 240), pad_x=18, pad_y=9)

    y = 300
    y = _draw_wrapped(draw, 84, y, item["title"], _pick_font(True, 52), C_TEXT1, w - 168, line_gap=12, max_lines=2)
    y += 12
    y = _draw_wrapped(draw, 84, y, prof["tagline"], _pick_font(False, 28), C_BRAND, w - 168, line_gap=10, max_lines=3)
    y += 28

    # 实机预览图框
    _paste_framed_shot(im, prof["shot"], (84, y, w - 84, y + 610), override_path=shot_override)
    y += 646

    # 一、这是干嘛的 & 适用场景
    draw.text((84, y), "一、功能定位与适用场景", font=_pick_font(True, 32), fill=C_BRAND_DARK)
    y += 48
    y = _draw_wrapped(draw, 84, y, item["description"], _pick_font(False, 24), C_TEXT2, w - 168, line_gap=10, max_lines=4)
    y += 16
    for idx, sc in enumerate(prof["scenarios"][:3], 1):
        draw.ellipse((88, y + 4, 120, y + 36), fill=C_BRAND_SOFT)
        draw.text((97, y + 6), str(idx), font=_pick_font(True, 22), fill=C_BRAND)
        y = _draw_wrapped(draw, 138, y + 2, sc, _pick_font(False, 24), C_TEXT1, w - 222, line_gap=8, max_lines=2)
        y += 10

    y += 18
    # 二、三步快速上手
    draw.text((84, y), "二、三步快速上手", font=_pick_font(True, 32), fill=C_BRAND_DARK)
    y += 50
    col_w = (w - 168 - 44) // 3
    for idx, (st_t, st_b) in enumerate(prof["steps"][:3]):
        cx0 = 84 + idx * (col_w + 22)
        draw.rounded_rectangle((cx0, y, cx0 + col_w, y + 235), radius=16, fill=C_BG, outline=C_BORDER, width=2)
        draw.text((cx0 + 24, y + 20), f"步骤 {idx + 1} · {st_t}", font=_pick_font(True, 24), fill=C_BRAND)
        _draw_wrapped(draw, cx0 + 24, y + 66, st_b, _pick_font(False, 21), C_TEXT2, col_w - 48, line_gap=8, max_lines=5)
    y += 270

    # 三、典型提问示例
    draw.text((84, y), "三、典型提问示例（直接复制可用）", font=_pick_font(True, 32), fill=C_BRAND_DARK)
    y += 48
    for idx, pr in enumerate(prof["prompts"][:2], 1):
        draw.rounded_rectangle((84, y, w - 84, y + 84), radius=12, fill=C_BRAND_SOFT, outline=(187, 224, 217), width=1)
        _draw_wrapped(draw, 110, y + 22, f"示例 {idx}：{pr}", _pick_font(False, 23), C_TEXT1, w - 220, line_gap=6, max_lines=2)
        y += 100

    y += 10
    # 四、分工边界
    draw.rounded_rectangle((84, y, w - 84, min(h - 110, y + 140)), radius=14, fill=(250, 250, 249), outline=C_BORDER, width=2)
    draw.text((110, y + 18), "能力边界与分工说明", font=_pick_font(True, 24), fill=C_TEXT1)
    _draw_wrapped(draw, 110, y + 58, prof["boundary"], _pick_font(False, 21), C_TEXT2, w - 220, line_gap=8, max_lines=3)

    # 页脚
    draw.line((84, h - 82, w - 84, h - 82), fill=C_BORDER, width=1)
    draw.text(
        (84, h - 62),
        f"能力标识：{item['item']}   ·   渝电小信 · 平台使用说明",
        font=_pick_font(False, 19),
        fill=C_TEXT3,
    )

    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    im.save(out_pdf, "PDF", resolution=200.0)


def _encode_demo_mp4(s1: Path, s2: Path, s3: Path, out_mp4: Path) -> None:
    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-loop",
        "1",
        "-t",
        "4.8",
        "-i",
        str(s1),
        "-loop",
        "1",
        "-t",
        "5.2",
        "-i",
        str(s2),
        "-loop",
        "1",
        "-t",
        "3.0",
        "-i",
        str(s3),
        "-filter_complex",
        "[0:v]fps=15,format=yuv420p[v0];"
        "[1:v]fps=15,format=yuv420p[v1];"
        "[2:v]fps=15,format=yuv420p[v2];"
        "[v0][v1]xfade=transition=fade:duration=0.5:offset=4.3[v01];"
        "[v01][v2]xfade=transition=fade:duration=0.5:offset=9.0[v]",
        "-map",
        "[v]",
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "28",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(out_mp4),
    ]
    subprocess.run(cmd, check=True)


def _build_one(item: dict, *, pdf_only: bool = False) -> tuple[str, int]:
    key = item["item"]
    prof = SHOWCASE_PROFILES.get(key)
    if prof is None:
        raise KeyError(f"缺少预置展陈文案配置: {key}")
    safe_dir = _safe_dir_name(key)
    item_dir = OUT_ROOT / safe_dir
    item_dir.mkdir(parents=True, exist_ok=True)

    shot1 = item_dir / "screenshot-01.png"
    shot2 = item_dir / "screenshot-02.png"
    manual_pdf = item_dir / "manual.pdf"
    demo_mp4 = item_dir / "demo.mp4"

    if pdf_only:
        _render_manual_pdf(item, prof, manual_pdf, shot_override=shot1 if shot1.is_file() else None)
    else:
        s1_im = _render_slide1(item, prof)
        s2_im = _render_slide2(item, prof)
        s3_im = _render_slide3(item, prof)
        s1_im.save(shot1, "PNG", optimize=True)
        s2_im.save(shot2, "PNG", optimize=True)
        _render_manual_pdf(item, prof, manual_pdf)
        with tempfile.TemporaryDirectory() as td:
            s3_tmp = Path(td) / "slide3.png"
            s3_im.save(s3_tmp, "PNG")
            _encode_demo_mp4(shot1, shot2, s3_tmp, demo_mp4)

    total_b = sum(p.stat().st_size for p in (shot1, shot2, manual_pdf, demo_mp4) if p.is_file())
    return key, total_b


def main() -> int:
    parser = argparse.ArgumentParser(description="Build offline showcase assets for built-in catalog items.")
    parser.add_argument(
        "--pdf-only",
        action="store_true",
        help="Only regenerate manual.pdf for each item, embedding existing screenshot-01.png (e.g. live recordings).",
    )
    args = parser.parse_args()

    items = _collect_all_builtin_items()
    expected_dirs = {_safe_dir_name(it["item"]) for it in items}
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    # 清理已退役内置项残留展陈目录
    for child in list(OUT_ROOT.iterdir()):
        if child.is_dir() and child.name not in expected_dirs:
            import shutil
            shutil.rmtree(child)

    total_bytes = 0
    with ThreadPoolExecutor(max_workers=4) as ex:
        for key, sz in ex.map(lambda it: _build_one(it, pdf_only=args.pdf_only), items):
            total_bytes += sz
            print(f"[showcase] {key:<52} {sz / 1024:6.1f} KB")
    mode_tag = "PDF manuals (from existing shots)" if args.pdf_only else "full showcase triads"
    print(f"[showcase] Built {len(items)} built-in {mode_tag} (total {total_bytes / (1024 * 1024):.2f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
