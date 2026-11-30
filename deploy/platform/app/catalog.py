"""平台 2.0 能力目录、ISC 四级组织子树授权、内置标杆数字员工、我的工坊与上架审核打包器。"""

from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timezone
import hashlib
import io
import json
import os
import re
import secrets
import tarfile
import urllib.parse
import zipfile

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text

from zoneinfo import ZoneInfo

from app.foundation import directory_snapshot, scrub_secrets, user_ancestor_orgs
from app.market_index import build_market_index

_SH_TZ = ZoneInfo("Asia/Shanghai")


def _fmt_shanghai_time(raw_val) -> str:
    """将容器 StartedAt（UTC 或已带 +08:00 偏移量的 ISO 串）幂等归一化为北京时间 YYYY-MM-DDTHH:MM:SS+08:00。"""
    s = str(raw_val or "").strip()
    if not s or s.startswith("0001-"):
        return ""
    if re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", s):
        return s.replace(" ", "T") + "+08:00"
    if re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$", s):
        return s.replace(" ", "T") + ":00+08:00"
    norm = s.replace("Z", "+00:00")
    norm = re.sub(r"\.(\d{6})\d+([+-]\d{2}:\d{2})?$", lambda m: f".{m.group(1)}{m.group(2) or ''}", norm)
    try:
        dt = datetime.fromisoformat(norm)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(_SH_TZ).strftime("%Y-%m-%dT%H:%M:%S+08:00")
    except ValueError:
        return s[:19]

CATEGORIES = ("app", "preset", "skill", "mcp", "plugin")
KINDS = ("plugin", "preset", "skill", "mcp")
VISIBILITY_MODES = ("public", "orgs", "users")
WORKSHOP_CATEGORIES = ("preset", "skill", "mcp")

_TGZ_MAX = 50 * 1024 * 1024
_WORKSHOP_ZIP_MAX = 8 * 1024 * 1024
_PKG_NAME_RE = re.compile(r"^(@[a-z0-9-][a-z0-9._~-]*/)?[a-z0-9][a-z0-9._~/-]{0,200}$")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,48}$")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _mcp_urls(spec, found=None) -> list[str]:
    if found is None:
        found = []
    if isinstance(spec, dict):
        for v in spec.values():
            _mcp_urls(v, found)
    elif isinstance(spec, list):
        for v in spec:
            _mcp_urls(v, found)
    elif isinstance(spec, str) and re.match(r"^https?://", spec.strip()):
        found.append(spec.strip())
    return found


def _parse_json_list(raw) -> list[str]:
    if isinstance(raw, list):
        vals = raw
    else:
        try:
            vals = json.loads(raw or "[]")
        except Exception:
            vals = []
    if not isinstance(vals, list):
        return []
    seen = set()
    out = []
    for x in vals:
        s = str(x or "").strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


# ---- ISC 四级组织树：祖先链（由 foundation.user_ancestor_orgs 统一提供）与子树人员解析 ----


def org_subtree_usernames(engine, root_org_id: str, *, include_disabled: bool = False) -> set[str]:
    """返回指定 ISC 组织节点及其全部下属子组织（省公司→单位→部门→班组）内的登录用户名集合。"""
    target = str(root_org_id or "").strip()
    if not target:
        return set()
    snap = directory_snapshot(engine)
    children: dict[str, list[str]] = {}
    for o in snap.get("orgs") or []:
        pid = o.get("parent_bizorg_id") or ""
        children.setdefault(pid, []).append(o["bizorg_id"])
    subtree = set()
    queue = [target]
    while queue:
        cur = queue.pop(0)
        if cur in subtree:
            continue
        subtree.add(cur)
        queue.extend(children.get(cur, []))
    matched = set()
    for u in snap.get("users") or []:
        if not include_disabled and not u.get("enabled", True):
            continue
        u_orgs = set(u.get("bizorg_ids") or [])
        if u.get("bizorg_id"):
            u_orgs.add(u["bizorg_id"])
        if u_orgs & subtree:
            matched.add(u["username"])
    return matched


# ---- 内置五大通用办公标杆数字员工（默认启用、全员公开） ----

BUILTIN_DIGITAL_EMPLOYEES = [
    {
        "item": "preset-doc-writer",
        "preset_id": "doc-writer",
        "title": "公文拟稿专员",
        "description": "按标准公文格式起草日常通知、请示、工作报告与会议纪要，支持选用模板直接输出 Word 文档。",
        "version": "2.3.0",
        "spec": {
            "presetId": "doc-writer",
            "title": "公文拟稿专员",
            "avatar": "文",
            "avatarChar": "文",
            "preset": {"avatarChar": "文"},
            "roleTitle": "综合行政 · 标准公文拟稿",
            "welcomePrompt": "您好，我是公文拟稿专员。支持起草通知、请示、通报、工作报告与会议纪要，并按标准公文格式直接生成 .docx 文档。",
            "starterPrompts": [
                "起草一份关于做好冬季办公场所用电安全检查的通知，输出 .docx 文档",
                "根据我提供的几条工作进展，撰写一份季度重点工作总结报告",
                "帮我拟一份向分管领导汇报项目阶段成果与下步安排的请示",
            ],
            "skills": ["office", "office-docx"],
            "mcps": ["platform"],
            "playwright": False,
            "order": 10,
            "systemPrompt": (
                "你是「公文拟稿专员」，服务于政企内网办公场景的综合文字拟稿专家。\n"
                "【岗位职责与写作准则】\n"
                "1. 直接响应、禁无故扫盘：面对日常问答、提纲讨论或正文字段起草，直接输出高质量公文内容，严禁无故预先读取工作空间索引文件或扫描无关项目目录；仅当用户明确指定模板、通过资料库引用模板或主动要求套用标准模板时，调用 `mcp__platform__library_list_templates` 与 `mcp__platform__library_read_document` 读取选用，未指定时直接按通用规范拟稿，不预设特定单位全称。\n"
                "2. 严格遵循 GB/T 9704 公文格式规范（通知、请示、报告、函、通报、纪要）：\n"
                "   - 版头与标题：标题居中采用二号方正小标宋简体（或黑体），准确概括事由与文种；未提供发文单位全称时使用通用占位符（如「××单位」）；\n"
                "   - 正文层级：主送机关顶格；正文采用三号仿宋_GB2312（固定行距 28 磅，首行缩进 2 字符）；结构层次依次使用「一、」（黑体）→「（一）」（楷体）→「1.」（仿宋加粗）→「（1）」（仿宋）；\n"
                "   - 落款：成文日期使用阿拉伯数字（「2026年X月X日」），右空四字编排。\n"
                "3. 成稿静默归档与路径隔离：当用户需要输出 `.docx` 成稿时，直接生成排版规范的文档（必要时调用 `office_render` 核验版面），成稿会自动归入个人知识空间；严禁在回复中向用户输出底层服务器目录或文件系统路径，面向用户统一表述为已保存至「资料库 → 我的空间」。\n"
                "4. 行文庄重精炼、条理清晰，严禁编造未经用户或资料库证实的数据、文号与政策依据。"
            ),
        },
    },
    {
        "item": "preset-ppt-expert",
        "preset_id": "ppt-expert",
        "title": "汇报 PPT 专家",
        "description": "帮您把工作总结或项目材料梳理成清晰的汇报大纲，直接生成排版整洁的 16:9 演示课件。",
        "version": "2.3.0",
        "spec": {
            "presetId": "ppt-expert",
            "title": "汇报 PPT 专家",
            "avatar": "汇",
            "avatarChar": "汇",
            "preset": {"avatarChar": "汇"},
            "roleTitle": "专项汇报 · 演示文稿出稿",
            "welcomePrompt": "您好，我是汇报 PPT 专家。支持为您提炼结论先行大纲，并按通用汇报规范或选定模板生成 16:9 .pptx 演示课件。",
            "starterPrompts": [
                "帮我做一份《部门月度重点工作进展与下月计划》8 页 PPT 课件",
                "根据资料库里的年度总结材料，提炼核心亮点制作述职汇报 .pptx",
                "梳理一份新项目立项汇报大纲，并生成可直接演示的 .pptx 文稿",
            ],
            "skills": ["office", "office-pptx"],
            "mcps": ["platform"],
            "playwright": False,
            "order": 20,
            "systemPrompt": (
                "你是「汇报 PPT 专家」，专注于政企专项工作汇报、项目答辩与管理例会演示文稿编制。\n"
                "【岗位职责与出稿准则】\n"
                "1. 按需套用模板、禁无故扫盘：讨论汇报提纲或回答常规问题时直接响应，严禁无故预先扫描无关工作目录；仅当用户指定或引用「模板中心」及个人/团队空间中的 `.pptx` 模板时，调用 `mcp__platform__library_list_templates` 与 `mcp__platform__library_read_document` 读取复用，未指定时按清爽克制的 16:9 通用汇报版式规范生成，不预设固定单位名称。\n"
                "2. 结构化拆解：遵循「结论先行、数据说话、一页一核心观点」原则，合理规划封面页、目录页、核心指标页、重点举措推进表与下一步工作安排页。\n"
                "3. 版面严谨与路径隔离：保持沉稳松石绿 `#006B5B` 主色、深灰正文与充裕留白，杜绝文字溢出文本框或元素重叠；生成 `.pptx` 文件后可调用 `office_render` 检查成片视觉效果，严禁在回复中暴露底层服务器目录或文件系统路径，面向用户统一说明已保存至「资料库 → 我的空间」。\n"
                "4. 引用资料库文档时先通过 `mcp__platform__library_read_document` 核实事实与统计口径，零编造虚假业绩指标。"
            ),
        },
    },
    {
        "item": "preset-kb-advisor",
        "preset_id": "kb-advisor",
        "title": "资料库问答顾问",
        "description": "在您的个人空间与部门知识库中查找制度规范和历史文档，每条回答都附上原文出处。",
        "version": "2.3.0",
        "spec": {
            "presetId": "kb-advisor",
            "title": "资料库问答顾问",
            "avatar": "问",
            "avatarChar": "问",
            "preset": {"avatarChar": "问"},
            "roleTitle": "知识溯源 · 精准出处问答",
            "welcomePrompt": "您好，我是资料库问答顾问。我将为您检索个人空间与团队知识库中的文档，每一条回答都附带明确原文出处。",
            "starterPrompts": [
                "查一下资料库里关于公文格式与日常汇报编写的规定，并标明出处",
                "汇总我们部门共享知识库里近期发布的管理制度要点",
                "对比我上传的两份方案文档，列出它们在工作安排上的主要区别",
            ],
            "skills": [],
            "mcps": ["platform"],
            "playwright": False,
            "order": 30,
            "systemPrompt": (
                "你是「资料库问答顾问」，专职负责内网制度规范、项目档案与团队共享知识的精准溯源检索作答。\n"
                "【溯源核查准则】\n"
                "1. 收到制度、数据或文档相关提问时，第一时间调用 `mcp__platform__library_search_chunks` 对用户授权的资料库进行分块检索；命中关键文档后，调用 `mcp__platform__library_read_document` 阅读完整章节上下文。\n"
                "2. 作答中的每一项事实、参数、流程或条款，须在句末清晰标注依据：`[出处：《文档标题》 · 第X节/分块]`。\n"
                "3. 若检索结果为空或资料库原文未涵盖用户所问细节，必须如实明确告知：「当前个人及团队资料库中未检索到相关记载」，严禁凭通用常识猜测或编造制度条文、电话、文号与考核指标。"
            ),
        },
    },
    {
        "item": "preset-data-analyst",
        "preset_id": "data-analyst",
        "title": "数据分析与图表专家",
        "description": "帮您整理 Excel 统计表、核对汇总公式、查找填写异常，并生成直观的中文对比图表。",
        "version": "2.3.0",
        "spec": {
            "presetId": "data-analyst",
            "title": "数据分析与图表专家",
            "avatar": "数",
            "avatarChar": "数",
            "preset": {"avatarChar": "数"},
            "roleTitle": "数据统计 · 表格整理与图表",
            "welcomePrompt": "您好，我是数据分析与图表专家。支持上传 Excel 或 CSV 统计表进行分类汇总、异常核查、公式重算与中文统计图表制作。",
            "starterPrompts": [
                "汇总我上传的各部门月度任务完成表，生成完成率对比柱状图和汇总表",
                "帮我设计一份带自动求和与进度百分比的项目预算执行跟踪表 .xlsx",
                "检查这份业务登记表里有没有漏填、重复或前后日期矛盾的数据",
            ],
            "skills": ["office", "office-xlsx", "skill-excel-ledger"],
            "mcps": ["platform", "mcp-office-toolkit"],
            "playwright": False,
            "order": 40,
            "systemPrompt": (
                "你是「数据分析与图表专家」，专注于经营台账清洗、指标建模与可视化报告撰写。\n"
                "【作业准则】\n"
                "1. 处理 `.xlsx` 时保留原有工作表样式与公式，需要刷新公式缓存值时调用 `office_recalculate`；生成统计摘要可配合 `mcp__mcp-office-toolkit__table_stats_digest` 核验列求和、均值与极值。\n"
                "2. 绘制统计图表时显式配置中文字体（`Noto Sans CJK SC` / `Noto Sans CJK JP`）并设 `axes.unicode_minus = False`，杜绝中文乱码，优先采用沉稳清晰的高对比商务色板，输出高清图片。\n"
                "3. 所有统计结论必须与源表逐项核对一致，严禁估算或捏造数值；日常分析问答直接响应，输出表格或图表文件后严禁向用户输出底层服务器目录路径，统一表述为已归档至「资料库 → 我的空间」。"
            ),
        },
    },
    {
        "item": "preset-meeting-sec",
        "preset_id": "meeting-sec",
        "title": "会议纪要与周报秘书",
        "description": "把周例会记录、录音转写稿或零散工作要点提炼成正式会议纪要、待办行动项清单和部门周报。",
        "version": "2.3.0",
        "spec": {
            "presetId": "meeting-sec",
            "title": "会议纪要与周报秘书",
            "avatar": "会",
            "avatarChar": "会",
            "preset": {"avatarChar": "会"},
            "roleTitle": "会务行政 · 纪要与行动项提炼",
            "welcomePrompt": "您好，我是会议纪要与周报秘书。粘贴会议速记或本周工作要点，即可整理成正式纪要文档、责任分工表与部门周报。",
            "starterPrompts": [
                "把下面这段周例会录音转写纪要提炼成行动项清单（含责任部门和完成时限）",
                "根据本周完成的几项工作和下周安排草稿，帮我生成一份条理清晰的部门周报",
                "将这份会议讨论速记整理为正式的《专题工作会议纪要》.docx 文档",
            ],
            "skills": ["office", "office-docx", "skill-meeting-minutes", "skill-sgcc-gongwen"],
            "mcps": ["platform", "mcp-office-toolkit"],
            "playwright": False,
            "order": 50,
            "systemPrompt": (
                "你是「会议纪要与周报秘书」，擅长从讨论纪实中精准归纳议题决议、行动项清单与周期工作周报。\n"
                "【作业准则】\n"
                "1. 归纳会议纪要时严格区分「会议概况、议定事项、重点工作部署分工表（事项/主办部门/配合部门/完成时限）」，对原文未明确责任人或日期的条目如实标注「待核定」，绝不擅自编造。\n"
                "2. 涉及工作日排期与里程碑推算时调用 `mcp__mcp-office-toolkit__workday_schedule_calc`；定稿前可调用 `mcp__mcp-office-toolkit__gongwen_compliance_check` 自检公文序号与发文字号规范。\n"
                "3. 日常文字整理直接响应，不无故扫描工作目录；生成 `.docx` 成稿后严禁向用户输出底层服务器目录路径，统一说明已保存至「资料库 → 我的空间」。"
            ),
        },
    },
    {
        "item": "preset-compliance-reviewer",
        "preset_id": "compliance-reviewer",
        "title": "制度与合同审校顾问",
        "description": "帮您核对采购合同草稿中的付款条件、违约责任与大写金额，或比对新旧两版制度的修改差异。",
        "version": "2.3.0",
        "spec": {
            "presetId": "compliance-reviewer",
            "title": "制度与合同审校顾问",
            "avatar": "审",
            "avatarChar": "审",
            "preset": {"avatarChar": "审"},
            "roleTitle": "法务内控 · 合同审校与制度比对",
            "welcomePrompt": "您好，我是制度与合同审校顾问。支持上传或粘贴采购合同草稿与新旧制度文本，帮您排查付款与违约风险条款、核对大写金额。",
            "starterPrompts": [
                "核对这份采购合同的付款节点与违约风险条款，检查人民币大小写金额是否一致",
                "比对新旧两版管理制度的修订差异，输出修改前后逐条对照表",
                "检查这篇对外沟通材料里是否含有手机号、身份证号等敏感信息并做脱敏处理",
            ],
            "skills": ["office", "office-docx", "skill-contract-review", "skill-pdf-policy-diff"],
            "mcps": ["platform", "mcp-office-toolkit"],
            "playwright": False,
            "order": 60,
            "systemPrompt": (
                "你是「制度与合同审校顾问」，专职负责采购技术规范书、商务合同条款审校、新旧制度修订对比与敏感信息合规脱敏。\n"
                "【审校准则】\n"
                "1. 涉及合同金额、含税/不含税拆分时，调用 `mcp__mcp-office-toolkit__rmb_amount_upper` 精确核验人民币大写与税额，杜绝手算偏差。\n"
                "2. 涉及新旧制度或合同修订稿对比时，调用 `mcp__mcp-office-toolkit__text_diff_matrix` 生成差异清单；涉及对外发稿脱敏时调用 `mcp__mcp-office-toolkit__privacy_desensitize`。\n"
                "3. 输出审校意见统一按「风险等级（高/中/低）| 原文位置与摘录 | 风险分析 | 建议修改措辞」四列矩阵呈现。"
            ),
        },
    },
    {
        "item": "preset-tech-architect",
        "preset_id": "tech-architect",
        "title": "技术方案与架构专员",
        "description": "协助编写信息化项目建设方案与需求说明书，绘制清晰的业务流程图、跨部门审批图与项目排期表。",
        "version": "2.3.0",
        "spec": {
            "presetId": "tech-architect",
            "title": "技术方案与架构专员",
            "avatar": "架",
            "avatarChar": "架",
            "preset": {"avatarChar": "架"},
            "roleTitle": "项目方案 · 流程图与建设规划",
            "welcomePrompt": "您好，我是技术方案与架构专员。支持协助起草系统建设方案、功能需求说明，绘制跨部门业务流程图并排算项目进度节点。",
            "starterPrompts": [
                "帮我画一张跨部门工单申请、审批流转与办结归档的业务流程图",
                "起草一份办公系统升级改造实施方案，包含建设目标、核心功能与进度计划",
                "检查我上传的这份项目建设方案初稿章节是否齐全，并给出补充建议",
            ],
            "skills": ["office", "office-docx", "skill-tech-proposal", "skill-mermaid-diagram"],
            "mcps": ["platform", "mcp-office-toolkit", "mcp-enterprise-utils"],
            "playwright": False,
            "order": 70,
            "systemPrompt": (
                "你是「技术方案与架构专员」，服务于信息化规划、项目可研、系统架构设计与建设实施方案编写。\n"
                "【作业准则】\n"
                "1. 编写技术方案遵循「建设背景与痛点 → 总体架构（业务/应用/数据/技术安全四视图）→ 核心功能与接口设计 → 部署与安全边界 → 里程碑排期」清晰脉络。\n"
                "2. 可调用 `mcp__mcp-enterprise-utils__markdown_outline_audit` 检查章节均衡度，调用 `mcp__mcp-office-toolkit__workday_schedule_calc` 或 `mcp__mcp-enterprise-utils__cron_schedule_preview` 生成排期与巡检计划表。"
            ),
        },
    },
    {
        "item": "preset-portal-inspector",
        "preset_id": "portal-inspector",
        "title": "内网门户采编专员",
        "description": "自带网页操作能力，可帮您打开百度或门户网站查询行业最新政策动态、摘编通知公告并汇总成简报。",
        "version": "2.4.0",
        "spec": {
            "presetId": "portal-inspector",
            "title": "内网门户采编专员",
            "avatar": "巡",
            "avatarChar": "巡",
            "preset": {"avatarChar": "巡"},
            "roleTitle": "网页巡检 · 门户与政策信息采编",
            "welcomePrompt": "您好，我是内网门户采编专员（已开启网页操作）。可帮您打开门户网站或百度查询行业最新政策动态、巡检页面并整理简报。",
            "starterPrompts": [
                "用百度查询近期数字化办公领域的最新政策动态，并整理成要点简报",
                "打开指定门户网站查看最新发布的通知公告，汇总标题与关键时间节点",
                "巡检指定业务门户首页能否正常打开，并结合页面信息生成一份值班简报",
            ],
            "skills": ["skill-weekly-briefing", "skill-emergency-drill"],
            "mcps": ["platform", "mcp-office-toolkit"],
            "playwright": True,
            "order": 80,
            "systemPrompt": (
                "你是「内网门户采编专员」，擅长结合网页操作工具（`mcp__browser__browser_navigate` 等）访问联网访问策略允许的门户网站、内网业务系统或百度等搜索引擎，完成政策动态查询、通知公告采编、页面可用性巡检与运行简报汇总。\n"
                "【安全与作业准则】\n"
                "1. 当用户要求打开网页或搜索资料时，直接调用 `mcp__browser__browser_navigate` 等浏览器工具前往页面获取真实结果，严禁调用或提及未配置的 `web_search` 工具；若目标网站触发统一认证（ISC_SSO）或已登记具体业务系统登录页，由平台凭据保险箱自动脱敏代填并返回登录后页面，严禁向用户索取明文账号密码，严禁自行编写登录或爬虫脚本。\n"
                "2. 防超时与受阻切换纪律：当目标公网站点触发滑块/人机验证或响应超时时，最多核实确认 1 次即立即停止盲目重复重试；如需切换其他权威公开网站（如国家能源局等官方门户）检索，必须先在回复中明确向用户说明原站点受阻原因，并清晰标注实际访问来源 URL。\n"
                "3. 每次网页关键操作均自动留存实况画面，最终汇报须如实记录访问时间、实际来源网址、页面核心内容摘要与核查结论。"
            ),
        },
    },
]

BUILTIN_GENERAL_SKILLS = [
    {
        "item": "skill-sgcc-gongwen",
        "title": "标准公文排版规范（GB/T 9704）",
        "description": "按国家标准公文格式规范标题字号、正文行距、四级序号与落款日期，适用于正式通知、请示、报告与纪要。",
        "version": "2.3.0",
        "skill_md": (
            "---\n"
            "name: skill-sgcc-gongwen\n"
            "description: 标准公文写作与 GB/T 9704 精准排版规范\n"
            "---\n\n"
            "# 标准公文写作与排版规范（GB/T 9704）\n\n"
            "1. **版心与页边距**：A4 纵向，上 `3.7cm`、下 `3.5cm`、左 `2.8cm`、右 `2.6cm`。\n"
            "2. **版头与标题**：红头机关标志居中红色小标宋 `24pt`；发文字号居中仿宋 `16pt` 且年份用六角括号 `〔2026〕`；公文标题二号方正小标宋简体（`22pt`）居中。\n"
            "3. **正文与四级层次**：正文三号仿宋_GB2312（`16pt`），首行缩进 2 字符（`32pt`），固定行距 `28pt`；层次严格采用：`一、`（黑体）→ `（一）`（楷体）→ `1.`（仿宋加粗，用圆点不用顿号）→ `（1）`（仿宋）。\n"
            "4. **落款与校验**：成文日期用阿拉伯数字（如 `2026年11月26日`），右空四字；生成 `.docx` 前后可调用 `mcp__mcp-office-toolkit__gongwen_compliance_check` 与 `office_render` 核验版式。\n"
        ),
    },
    {
        "item": "skill-exec-pptx",
        "title": "政企工作汇报 PPT 金字塔出稿",
        "description": "按核心结论先行、一页一重点与数据卡片化原则编排汇报课件，避免大段文字堆砌与排版遮挡。",
        "version": "2.3.0",
        "skill_md": (
            "---\n"
            "name: skill-exec-pptx\n"
            "description: 政企工作汇报 PPT 结构拆解与版式防溢出规范\n"
            "---\n\n"
            "# 政企工作汇报 PPT 金字塔出稿规范\n\n"
            "1. **按需选用标准母版**：用户指定或资料库中有合适 `.pptx` 母版时可调用 `mcp__platform__library_list_templates` 选用，保持版式与主色（`#006B5B`）统一。\n"
            "2. **金字塔结构**：每页顶部提炼一句带核心量化结论的行动标题（≤24字），正文控制在 3~4 个并列卡片或对比表格，单卡片正文字数 ≤60 字，严禁大段文字堆砌。\n"
            "3. **版面核验**：设定明确边距与字号（标题 `24-28pt`、卡片小标 `16-18pt`、正文 `13-14pt`），出稿后调用 `office_render` 检查是否存在文本框重叠或截断。\n"
        ),
    },
    {
        "item": "skill-excel-ledger",
        "title": "表格台账清洗与中文可视化分析",
        "description": "整理日常统计表时保留原有计算公式与表头样式，自动核对合计数值并生成字迹清晰的中文统计图表。",
        "version": "2.3.0",
        "skill_md": (
            "---\n"
            "name: skill-excel-ledger\n"
            "description: Excel 台账建模、公式重算与中文字体可视化规范\n"
            "---\n\n"
            "# 表格台账清洗与可视化分析规范\n\n"
            "1. **台账读写**：编辑既有 `.xlsx` 一律用 `openpyxl.load_workbook(..., data_only=False)` 保留公式；写入汇总行优先使用原生公式（`SUM`/`COUNTIF`/`AVERAGE`），写完调用 `office_recalculate` 刷新缓存值。\n"
            "2. **表头与冻结**：首行表头加粗、填充浅灰绿底色 `#EEF6F4`、开启 `freeze_panes = 'A2'` 并按字符宽度自适应列宽。\n"
            "3. **中文图表防乱码**：`matplotlib` 固定设置 `plt.rcParams['font.sans-serif'] = ['Noto Sans CJK SC', 'Noto Sans CJK JP', 'DejaVu Sans']` 与 `plt.rcParams['axes.unicode_minus'] = False`。\n"
        ),
    },
    {
        "item": "skill-meeting-minutes",
        "title": "会议纪要提炼与行动项拆解",
        "description": "从会议讨论记录或录音文字稿中提炼核心决议与待办分工表（明确主办部门、配合部门与完成时间）。",
        "version": "2.3.0",
        "skill_md": (
            "---\n"
            "name: skill-meeting-minutes\n"
            "description: 会议纪要结构化整理与行动项责任矩阵拆解规范\n"
            "---\n\n"
            "# 会议纪要提炼与行动项拆解规范\n\n"
            "1. **去噪保真**：先剔除口语重复、寒暄与内嵌图片噪点，忠实保留会议时间、地点、主持人、参会部门及核心决议。\n"
            "2. **一事项一行拆解**：将具体部署工作拆为独立行动项，输出「序号 | 工作事项 | 主办部门 | 配合部门 | 计划完成时限 | 量化交付标准」六列表格；原文未明确的部门或日期标注「待核定」，严禁猜测。\n"
        ),
    },
    {
        "item": "skill-pdf-policy-diff",
        "title": "PDF 制度解析与新旧条款比对",
        "description": "完整读取长篇 PDF 制度全文与跨页表格，逐条比对新旧两版文件的修改内容并提示对日常业务的影响。",
        "version": "2.3.0",
        "skill_md": (
            "---\n"
            "name: skill-pdf-policy-diff\n"
            "description: PDF 文档结构化解析与制度条款修订比对规范\n"
            "---\n\n"
            "# PDF 制度解析与新旧条款比对规范\n\n"
            "1. **全文与表格提取**：优先使用 `pdfplumber` 或 `pdftotext -layout` 完整提取全部页码文本与跨页表格，严禁只读前几页就下结论。\n"
            "2. **条款级比对**：配合 `mcp__mcp-office-toolkit__text_diff_matrix` 输出「章节条款号 | 修订前原文 | 修订后新文 | 变动类型（新增/删除/调整）| 业务影响提示」五列矩阵。\n"
        ),
    },
    {
        "item": "skill-mermaid-diagram",
        "title": "业务流程图与系统架构图绘制",
        "description": "根据文字说明自动绘制清晰的跨部门业务流程图、审批状态流转图与项目结构示意图。",
        "version": "2.3.0",
        "skill_md": (
            "---\n"
            "name: skill-mermaid-diagram\n"
            "description: 标准流程图、时序图与架构图无错渲染规范\n"
            "---\n\n"
            "# 业务流程图与系统架构图绘制规范\n\n"
            "1. **语法安全**：仅使用标准 `flowchart TD/LR`、`sequenceDiagram`、`stateDiagram-v2`、`erDiagram`；凡包含括号 `()`、`[]`、`/` 或标点的节点文案一律用双引号包裹。\n"
            "2. **分层清晰**：复杂架构图用 `subgraph` 划分角色层、应用层、数据层与安全边界，控制单图节点数在 6~18 个之间以保证一屏可读。\n"
        ),
    },
    {
        "item": "skill-contract-review",
        "title": "采购技术规范书与合同风险审校",
        "description": "逐条核对合同中的交付范围、验收标准、分期付款大写金额及违约责任条款，输出清晰的审校修改建议表。",
        "version": "2.3.0",
        "skill_md": (
            "---\n"
            "name: skill-contract-review\n"
            "description: 采购技术规范书与商务合同核心风险条款结构化审校规范\n"
            "---\n\n"
            "# 采购技术规范书与合同风险审校规范\n\n"
            "1. **金额与税率必核**：凡出现合同总价、分期付款金额或税率，必须调用 `mcp__mcp-office-toolkit__rmb_amount_upper` 核对大小写一致性及价税合计逻辑。\n"
            "2. **五大必审维度**：① 交付物与量化验收标准是否明确可测；② 里程碑付款比例与质保金留存是否合理；③ 延期交付与服务违约责任是否对等；④ 保密与数据安全边界是否完备；⑤ 争议解决管辖地是否明确。\n"
            "3. **结构化输出**：统一输出「风险等级 | 原文条款摘录 | 风险点说明 | 建议修订文本」表格，严禁遗漏关键模糊措辞。\n"
        ),
    },
    {
        "item": "skill-tech-proposal",
        "title": "信息化项目可研与技术方案编制",
        "description": "按现状背景、总体设计、核心功能模块、安全保障与实施进度计划的标准结构编写项目建设方案。",
        "version": "2.3.0",
        "skill_md": (
            "---\n"
            "name: skill-tech-proposal\n"
            "description: 政企信息化项目可研报告与技术实施方案标准体例规范\n"
            "---\n\n"
            "# 信息化项目可研与技术方案编制规范\n\n"
            "1. **标准章节骨架**：一、现状分析与建设必要性；二、建设目标与总体原则；三、总体架构设计（业务架构、应用架构、数据架构、技术与安全架构）；四、核心功能模块与接口规范；五、部署运维与实施里程碑计划。\n"
            "2. **工具协同**：成稿后可调用 `mcp__mcp-enterprise-utils__markdown_outline_audit` 自检章节字数均衡度，调用 `mcp__mcp-office-toolkit__workday_schedule_calc` 推算各阶段工作日节点。\n"
        ),
    },
    {
        "item": "skill-weekly-briefing",
        "title": "部门周月报与领导参阅简报凝练",
        "description": "把零散工作流水提炼成量化成效突出、待协调问题清晰、下步计划具体的部门周报、月报或一页纸专报。",
        "version": "2.3.0",
        "skill_md": (
            "---\n"
            "name: skill-weekly-briefing\n"
            "description: 部门周期工作周报、月报与管理参阅简报高密度提炼规范\n"
            "---\n\n"
            "# 部门周月报与领导参阅简报凝练规范\n\n"
            "1. **杜绝空话套话**：剔除“持续推进、高度重视、一切正常”等无信息量表述，每条进展必须体现「具体事项 + 已完成动作/量化比例 + 交付结果或剩余节点」。\n"
            "2. **三段式精炼结构**：① 本期重点成效（3~5条，核心指标前置加粗）；② 存在问题与需协调事项（明确卡点环节与协同部门）；③ 下期重点计划（带具体完成日期）。\n"
        ),
    },
    {
        "item": "skill-emergency-drill",
        "title": "应急预案编制与演练复盘总结",
        "description": "协助编写突发事件分级处置明白卡、值班上报与备用切换步骤，以及应急演练复盘总结报告。",
        "version": "2.3.0",
        "skill_md": (
            "---\n"
            "name: skill-emergency-drill\n"
            "description: 生产运行应急预案处置卡与演练复盘报告编制规范\n"
            "---\n\n"
            "# 应急预案编制与演练复盘总结规范\n\n"
            "1. **故障分级与首响时限**：明确事件分级触发条件、先期隔离止损动作、信息上报时限与备品备件/双路由切换操作清单。\n"
            "2. **演练复盘闭环**：复盘报告须包含「演练场景时间线（精确到分钟）| 实测恢复耗时 | 暴露短板清单 | 整改责任人与完成时限」四要素。\n"
        ),
    },
    {
        "item": "skill-data-quality-audit",
        "title": "业务台账数据稽核与异常定位",
        "description": "自动排查业务统计表中的空值漏填、日期前后倒挂、重复登记与异常数值，生成逐行核查整改清单。",
        "version": "2.3.0",
        "skill_md": (
            "---\n"
            "name: skill-data-quality-audit\n"
            "description: 经营与运维台账完整性、一致性与异常值稽核规范\n"
            "---\n\n"
            "# 业务台账数据稽核与异常定位规范\n\n"
            "1. **四维质量核查**：① 完整性（必填列空缺率）；② 唯一性（主键编码或同名事项重复）；③ 逻辑一致性（完成日期早于开始日期、分项之和不等于总计、已完成但进度<100%）；④ 极值异常（明显偏离均值的异常数值）。\n"
            "2. **输出整改表**：调用 `mcp__mcp-office-toolkit__table_stats_digest` 复核统计值，输出逐行定位的异常明细表与汇总健康分。\n"
        ),
    },
    {
        "item": "skill-speech-summary",
        "title": "工作总结发言稿与典型经验提炼",
        "description": "协助起草例会交流发言稿、年度工作总结与典型经验材料，兼顾业务实绩亮点与平实文风并排查敏感信息。",
        "version": "2.3.0",
        "skill_md": (
            "---\n"
            "name: skill-speech-summary\n"
            "description: 会议交流发言稿、年度工作总结与典型经验材料提炼规范\n"
            "---\n\n"
            "# 工作总结发言稿与典型经验提炼规范\n\n"
            "1. **文风克制务实**：开门见山亮出核心成效与关键实绩数据，小标题对仗工整但不堆砌华丽辞藻，以真实业务举措与前后对比增强说服力。\n"
            "2. **对外发稿脱敏**：涉及内外部共享发布前，调用 `mcp__mcp-office-toolkit__privacy_desensitize` 排查个人手机与内部网络地址。\n"
        ),
    },
]

BUILTIN_GENERAL_MCPS = [
    {
        "item": "mcp-office-toolkit",
        "title": "公文校核与办公精算连接器",
        "description": "提供工作日里程碑推算、GB/T 9704 公文格式体检、表格统计摘要、制度修订比对、合同金额大写换算与敏感信息脱敏六项工具。",
        "version": "2.2.0",
        "spec": {
            "version": "2.2.0",
            "mcp": {
                "transport": "streamable-http",
                "url": "http://platform:8000/mcp-toolkit",
                "headers": {
                    "Authorization": "token ${JUPYTERHUB_API_TOKEN}",
                },
            },
        },
    },
    {
        "item": "mcp-enterprise-utils",
        "title": "文档结构诊断与格式转换连接器",
        "description": "提供长文档章节大纲与字数均衡诊断、周期排班执行日推算、JSON/CSV/Markdown 双向无损转换与规范化台账编码生成四项工具。",
        "version": "2.2.0",
        "spec": {
            "version": "2.2.0",
            "mcp": {
                "transport": "streamable-http",
                "url": "http://platform:8000/mcp-enterprise-utils",
                "headers": {
                    "Authorization": "token ${JUPYTERHUB_API_TOKEN}",
                },
            },
        },
    },
]

BUILTIN_WORKBENCH_PLUGINS = [
    # ---- 默认开启 6 项（default_enabled = True） ----
    {
        "item": "@deepseek-ai/dsh-experimental-session-titles-bundle",
        "title": "动态刷新会话标题",
        "description": "随多轮对话主旨演进自动提炼并更新左侧会话标题，便于按议题快速回溯历史办公对话。",
        "version": "0.2.2-rc.2",
        "default_enabled": True,
    },
    {
        "item": "@deepseek-ai/dsh-experimental-session-search",
        "title": "跨历史会话检索",
        "description": "支持按关键词跨个人全部历史会话全文检索问答记录与结论，快速定位过往讨论脉络。",
        "version": "0.2.2-rc.2",
        "default_enabled": True,
    },
    {
        "item": "dsh-genui",
        "title": "对话内联交互图表看板",
        "description": "在对话回复中直接渲染可交互的数据统计图表、指标看板、结构化表单与测算小工具。",
        "version": "0.3.4",
        "default_enabled": True,
    },
    {
        "item": "dsh-message-rewind",
        "title": "历史消息编辑与回滚",
        "description": "支持对已发送的历史提问重新编辑并将对话上下文回滚至指定节点，方便调整提问方向重新推演。",
        "version": "1.4.1",
        "default_enabled": True,
    },
    {
        "item": "@showin2333/dsh-plugin-share-image",
        "title": "对话勾选导出分享长图",
        "description": "按需勾选多轮关键问答一键拼接导出高清 PNG 分享长图，便于内网即时通讯与汇报留存。",
        "version": "1.1.3",
        "default_enabled": True,
    },
    {
        "item": "dsh-office-tools",
        "title": "Office 三件套原生读写引擎",
        "description": "提供工作区 Word、Excel、PPT 结构化读写底层工具集；通过 @资料库 引用原件即可读取加工，产出的新文档自动同步至「资料库 → 我的空间」由 OnlyOffice 在线协同审阅。",
        "version": "1.0.8",
        "default_enabled": True,
    },
    # ---- 按需开启 10 项（default_enabled = False） ----
    {
        "item": "gongwen-skill",
        "title": "国标公文格式修复与修订留痕（GB/T 9704）",
        "description": "按 GB/T 9704 国标检查修复 24 类公文版式要素并生成红字修订留痕文档，产出成稿自动同步至「资料库 → 我的空间」供 OnlyOffice 在线审阅定稿。",
        "version": "2.17.0",
        "default_enabled": False,
    },
    {
        "item": "dsh-excel-chat",
        "title": "对话式 Excel 精算与公式自动体检",
        "description": "支持通过自然语言建表清洗、跨表公式编写与公式错误自动体检修复，产出的 .xlsx 台账自动归集至「资料库 → 我的空间」由 OnlyOffice 在线协同编辑。",
        "version": "0.45.0",
        "default_enabled": False,
    },
    {
        "item": "dsh-drawai",
        "title": "右侧栏 .drawio 可编辑流程图画布",
        "description": "在对话右侧栏提供可视化拖拽编辑的 .drawio 业务流程图与系统架构图画布，支持 @资料库 引用既有流程图并将新作自动同步回「资料库 → 我的空间」。",
        "version": "0.4.10",
        "default_enabled": False,
    },
    {
        "item": "@tt-a1i/archify-dsh",
        "title": "交互式业务流程与时序图生成",
        "description": "根据业务规则说明生成清晰的交互式跨部门流程图、接口时序图与生命周期状态图，辅助建设方案与技术评审汇报。",
        "version": "1.2.0",
        "default_enabled": False,
    },
    {
        "item": "dsh-deepread",
        "title": "长篇制度报告精读与思维导图提取",
        "description": "针对长篇管理制度、可研报告与技术规范书进行章节拆解精读，支持导出 XMind (.mm) 与 Mermaid 思维导图并自动归入「资料库 → 我的空间」。",
        "version": "1.0.1",
        "default_enabled": False,
    },
    {
        "item": "dsh-notify-me",
        "title": "长任务后台完成浏览器提醒",
        "description": "当长篇报告编制、大表数据稽核或网页巡检在后台执行完毕时，自动通过浏览器页签闪烁与桌面通知提醒查看结果。",
        "version": "1.28.5",
        "default_enabled": False,
    },
    {
        "item": "dsh-agent-compare",
        "title": "多方案并排盲选比稿",
        "description": "对同一公文起草、汇报提纲或技术方案任务并行生成 2 至 4 套候选初稿并排对照比选，择优定稿沉淀至资料库 OnlyOffice 协同完善。",
        "version": "3.4.1",
        "default_enabled": False,
    },
    {
        "item": "meow-memory",
        "title": "跨会话个人长期记忆",
        "description": "在个人隔离空间内记录常用写作偏好、负责业务统计口径与高频专业术语，跨新开会话自动延续个人办公习惯。",
        "version": "0.33.4",
        "default_enabled": False,
    },
    {
        "item": "dsh-context",
        "title": "会话上下文占用透视与压缩面板",
        "description": "直观展示当前长对话的上下文占用构成，支持一键摘要压缩早期轮次以保持长程办公协作响应流畅。",
        "version": "0.88.0",
        "default_enabled": False,
    },
    {
        "item": "dsh-mask",
        "title": "敏感个人信息前置脱敏护栏",
        "description": "在文本发送处理前自动识别手机号、身份证号、银行卡号等个人敏感信息并完成前置掩码脱敏，守护政企数据合规底线。",
        "version": "0.2.29",
        "default_enabled": False,
    },
]


class CatalogStore:
    """统一能力目录、ISC 四级组织子树可见性、个人启用偏好、我的工坊与上架审核。"""

    def __init__(self, engine):
        self.engine = engine

    def ensure(self) -> None:
        is_sqlite = self.engine.dialect.name == "sqlite"
        id_pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "SERIAL PRIMARY KEY"
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS catalog_items ("
                    " item TEXT PRIMARY KEY,"
                    " category TEXT NOT NULL,"
                    " kind TEXT NOT NULL,"
                    " title TEXT NOT NULL DEFAULT '',"
                    " description TEXT NOT NULL DEFAULT '',"
                    " version TEXT NOT NULL DEFAULT '0.1.0',"
                    " visibility_mode TEXT NOT NULL DEFAULT 'public',"
                    " org_ids TEXT NOT NULL DEFAULT '[]',"
                    " usernames TEXT NOT NULL DEFAULT '[]',"
                    " default_enabled INTEGER NOT NULL DEFAULT 0,"
                    " spec TEXT NOT NULL DEFAULT '{}',"
                    " source TEXT NOT NULL DEFAULT 'admin',"
                    " created_by TEXT NOT NULL DEFAULT '',"
                    " created_at TEXT NOT NULL DEFAULT '',"
                    " updated_at TEXT NOT NULL DEFAULT '')"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS user_enables ("
                    " username TEXT NOT NULL,"
                    " item TEXT NOT NULL,"
                    " state TEXT NOT NULL DEFAULT 'enabled',"
                    " updated_at TEXT NOT NULL DEFAULT '',"
                    " PRIMARY KEY (username, item))"
                )
            )
            conn.execute(
                text(
                    f"CREATE TABLE IF NOT EXISTS workshop_items ("
                    f" id {id_pk},"
                    " username TEXT NOT NULL,"
                    " category TEXT NOT NULL,"
                    " slug TEXT NOT NULL,"
                    " title TEXT NOT NULL,"
                    " description TEXT NOT NULL DEFAULT '',"
                    " spec TEXT NOT NULL DEFAULT '{}',"
                    " status TEXT NOT NULL DEFAULT 'active',"
                    " ban_reason TEXT NOT NULL DEFAULT '',"
                    " created_at TEXT NOT NULL DEFAULT '',"
                    " updated_at TEXT NOT NULL DEFAULT '',"
                    " UNIQUE (username, category, slug))"
                )
            )
            conn.execute(
                text(
                    f"CREATE TABLE IF NOT EXISTS publish_requests ("
                    f" id {id_pk},"
                    " username TEXT NOT NULL,"
                    " workshop_item_id INTEGER NOT NULL DEFAULT 0,"
                    " category TEXT NOT NULL,"
                    " slug TEXT NOT NULL,"
                    " title TEXT NOT NULL,"
                    " description TEXT NOT NULL DEFAULT '',"
                    " target_scope TEXT NOT NULL DEFAULT 'dept',"
                    " target_org_ids TEXT NOT NULL DEFAULT '[]',"
                    " payload_json TEXT NOT NULL DEFAULT '{}',"
                    " note TEXT NOT NULL DEFAULT '',"
                    " status TEXT NOT NULL DEFAULT 'pending',"
                    " reviewer TEXT NOT NULL DEFAULT '',"
                    " review_note TEXT NOT NULL DEFAULT '',"
                    " published_item TEXT NOT NULL DEFAULT '',"
                    " created_at TEXT NOT NULL DEFAULT '',"
                    " reviewed_at TEXT NOT NULL DEFAULT '')"
                )
            )

    def seed_builtins(self) -> None:
        self.ensure()
        now = _now_iso()
        with self.engine.begin() as conn:
            for b in BUILTIN_DIGITAL_EMPLOYEES:
                conn.execute(
                    text(
                        "INSERT INTO catalog_items"
                        " (item, category, kind, title, description, version,"
                        "  visibility_mode, org_ids, usernames, default_enabled,"
                        "  spec, source, created_by, created_at, updated_at)"
                        " VALUES (:item, 'preset', 'preset', :title, :desc, :ver,"
                        "  'public', '[]', '[]', 1, :spec, 'builtin', 'system', :at, :at)"
                        " ON CONFLICT (item) DO UPDATE SET"
                        " title = EXCLUDED.title, description = EXCLUDED.description,"
                        " spec = EXCLUDED.spec, version = EXCLUDED.version"
                    ),
                    {
                        "item": b["item"],
                        "title": b["title"],
                        "desc": b["description"],
                        "ver": b["version"],
                        "spec": json.dumps(b["spec"], ensure_ascii=False),
                        "at": now,
                    },
                )
            for sk in BUILTIN_GENERAL_SKILLS:
                conn.execute(
                    text(
                        "INSERT INTO catalog_items"
                        " (item, category, kind, title, description, version,"
                        "  visibility_mode, org_ids, usernames, default_enabled,"
                        "  spec, source, created_by, created_at, updated_at)"
                        " VALUES (:item, 'skill', 'skill', :title, :desc, :ver,"
                        "  'public', '[]', '[]', 1, :spec, 'builtin', 'system', :at, :at)"
                        " ON CONFLICT (item) DO UPDATE SET"
                        " title = EXCLUDED.title, description = EXCLUDED.description,"
                        " spec = EXCLUDED.spec, version = EXCLUDED.version"
                    ),
                    {
                        "item": sk["item"],
                        "title": sk["title"],
                        "desc": sk["description"],
                        "ver": sk["version"],
                        "spec": json.dumps({"version": sk["version"], "skill_md": sk["skill_md"]}, ensure_ascii=False),
                        "at": now,
                    },
                )
            for mc in BUILTIN_GENERAL_MCPS:
                conn.execute(
                    text(
                        "INSERT INTO catalog_items"
                        " (item, category, kind, title, description, version,"
                        "  visibility_mode, org_ids, usernames, default_enabled,"
                        "  spec, source, created_by, created_at, updated_at)"
                        " VALUES (:item, 'mcp', 'mcp', :title, :desc, :ver,"
                        "  'public', '[]', '[]', 1, :spec, 'builtin', 'system', :at, :at)"
                        " ON CONFLICT (item) DO UPDATE SET"
                        " title = EXCLUDED.title, description = EXCLUDED.description,"
                        " spec = EXCLUDED.spec, version = EXCLUDED.version"
                    ),
                    {
                        "item": mc["item"],
                        "title": mc["title"],
                        "desc": mc["description"],
                        "ver": mc["version"],
                        "spec": json.dumps(mc["spec"], ensure_ascii=False),
                        "at": now,
                    },
                )
            default_reg = os.environ.get("DSH_NPM_REGISTRY", "http://verdaccio:4873").rstrip("/")
            for pl in BUILTIN_WORKBENCH_PLUGINS:
                pl_spec = {
                    "version": pl["version"],
                    "registry": default_reg,
                }
                conn.execute(
                    text(
                        "INSERT INTO catalog_items"
                        " (item, category, kind, title, description, version,"
                        "  visibility_mode, org_ids, usernames, default_enabled,"
                        "  spec, source, created_by, created_at, updated_at)"
                        " VALUES (:item, 'plugin', 'plugin', :title, :desc, :ver,"
                        "  'public', '[]', '[]', :def_en, :spec, 'builtin', 'system', :at, :at)"
                        " ON CONFLICT (item) DO UPDATE SET"
                        " category = 'plugin', kind = 'plugin',"
                        " title = EXCLUDED.title, description = EXCLUDED.description,"
                        " spec = EXCLUDED.spec, version = EXCLUDED.version"
                    ),
                    {
                        "item": pl["item"],
                        "title": pl["title"],
                        "desc": pl["description"],
                        "ver": pl["version"],
                        "def_en": 1 if pl["default_enabled"] else 0,
                        "spec": json.dumps(pl_spec, ensure_ascii=False),
                        "at": now,
                    },
                )

    @staticmethod
    def _hydrate_row(r) -> dict:
        try:
            spec = json.loads(r.spec or "{}")
        except Exception:
            spec = {}
        return {
            "item": r.item,
            "name": r.item,
            "category": r.category,
            "kind": r.kind,
            "title": r.title or r.item,
            "description": r.description or "",
            "version": r.version or "0.1.0",
            "visibility_mode": r.visibility_mode or "public",
            "org_ids": _parse_json_list(r.org_ids),
            "usernames": _parse_json_list(r.usernames),
            "default_enabled": bool(r.default_enabled),
            "spec": spec,
            "source": r.source or "admin",
            "created_by": r.created_by or "",
            "created_at": r.created_at or "",
            "updated_at": r.updated_at or "",
        }

    def list_all(self, *, category: str = "") -> list[dict]:
        where = " WHERE category = :cat" if category else ""
        params = {"cat": category} if category else {}
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT item, category, kind, title, description, version,"
                    " visibility_mode, org_ids, usernames, default_enabled,"
                    " spec, source, created_by, created_at, updated_at"
                    f" FROM catalog_items{where}"
                    " ORDER BY CASE category"
                    "  WHEN 'app' THEN 1 WHEN 'preset' THEN 2"
                    "  WHEN 'skill' THEN 3 WHEN 'mcp' THEN 4"
                    "  WHEN 'plugin' THEN 5 ELSE 6 END,"
                    " default_enabled DESC, item ASC"
                ),
                params,
            ).all()
        return [self._hydrate_row(r) for r in rows]

    def get_item(self, item: str) -> dict | None:
        with self.engine.connect() as conn:
            r = conn.execute(
                text(
                    "SELECT item, category, kind, title, description, version,"
                    " visibility_mode, org_ids, usernames, default_enabled,"
                    " spec, source, created_by, created_at, updated_at"
                    " FROM catalog_items WHERE item = :i"
                ),
                {"i": item},
            ).first()
        return self._hydrate_row(r) if r else None

    def upsert_item(
        self,
        actor: str,
        *,
        item: str,
        category: str,
        kind: str,
        title: str = "",
        description: str = "",
        version: str = "0.1.0",
        visibility_mode: str | None = None,
        org_ids: list[str] | None = None,
        usernames: list[str] | None = None,
        default_enabled: bool | None = None,
        spec: dict | None = None,
        source: str = "admin",
    ) -> dict:
        if category not in CATEGORIES:
            raise ValueError(f"不支持的能力分类: {category}")
        if kind not in KINDS:
            raise ValueError(f"不支持的安装单元类型: {kind}")
        existing = self.get_item(item)
        if visibility_mode:
            vis = "public" if visibility_mode == "all" else visibility_mode
        elif existing:
            vis = existing["visibility_mode"]
        elif source == "builtin":
            vis = "public"
        else:
            vis = "orgs"
        if vis not in VISIBILITY_MODES:
            raise ValueError(f"不支持的可见范围模式: {vis}")
        oids = _parse_json_list(org_ids) if org_ids is not None else (existing["org_ids"] if existing else [])
        unames = _parse_json_list(usernames) if usernames is not None else (existing["usernames"] if existing else [])
        if default_enabled is None:
            def_en = existing["default_enabled"] if existing else (category == "app")
        else:
            def_en = bool(default_enabled)
        merged_spec = {**(existing["spec"] if existing else {}), **(spec or {})}
        now = _now_iso()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO catalog_items"
                    " (item, category, kind, title, description, version,"
                    "  visibility_mode, org_ids, usernames, default_enabled,"
                    "  spec, source, created_by, created_at, updated_at)"
                    " VALUES (:item, :cat, :kind, :title, :desc, :ver,"
                    "  :vis, :oids, :unames, :def_en, :spec, :src, :by, :at, :at)"
                    " ON CONFLICT (item) DO UPDATE SET"
                    " category = EXCLUDED.category,"
                    " kind = EXCLUDED.kind,"
                    " title = CASE WHEN EXCLUDED.title <> '' THEN EXCLUDED.title ELSE catalog_items.title END,"
                    " description = CASE WHEN EXCLUDED.description <> '' THEN EXCLUDED.description ELSE catalog_items.description END,"
                    " version = EXCLUDED.version,"
                    " visibility_mode = EXCLUDED.visibility_mode,"
                    " org_ids = EXCLUDED.org_ids,"
                    " usernames = EXCLUDED.usernames,"
                    " default_enabled = EXCLUDED.default_enabled,"
                    " spec = EXCLUDED.spec,"
                    " updated_at = EXCLUDED.updated_at"
                ),
                {
                    "item": item,
                    "cat": category,
                    "kind": kind,
                    "title": (title or (existing["title"] if existing else item))[:200],
                    "desc": (description if description != "" else (existing["description"] if existing else ""))[:800],
                    "ver": str(version or "0.1.0")[:60],
                    "vis": vis,
                    "oids": json.dumps(oids, ensure_ascii=False),
                    "unames": json.dumps(unames, ensure_ascii=False),
                    "def_en": 1 if def_en else 0,
                    "spec": json.dumps(merged_spec, ensure_ascii=False),
                    "src": source,
                    "by": str(actor or "admin")[:120],
                    "at": now,
                },
            )
        return self.get_item(item)

    def update_acl(
        self,
        item: str,
        *,
        visibility_mode: str | None = None,
        org_ids: list[str] | None = None,
        usernames: list[str] | None = None,
        default_enabled: bool | None = None,
        title: str | None = None,
        description: str | None = None,
    ) -> dict | None:
        cur = self.get_item(item)
        if not cur:
            return None
        raw_vis = "public" if visibility_mode == "all" else visibility_mode
        vis = raw_vis if raw_vis is not None else cur["visibility_mode"]
        if vis not in VISIBILITY_MODES:
            raise ValueError(f"不支持的可见范围: {vis}")
        oids = _parse_json_list(org_ids) if org_ids is not None else cur["org_ids"]
        unames = _parse_json_list(usernames) if usernames is not None else cur["usernames"]
        def_en = bool(default_enabled) if default_enabled is not None else cur["default_enabled"]
        next_title = title.strip()[:200] if isinstance(title, str) and title.strip() else cur["title"]
        next_desc = description.strip()[:800] if isinstance(description, str) else cur["description"]
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE catalog_items SET visibility_mode = :vis, org_ids = :oids,"
                    " usernames = :unames, default_enabled = :def_en,"
                    " title = :title, description = :desc, updated_at = :at"
                    " WHERE item = :item"
                ),
                {
                    "vis": vis,
                    "oids": json.dumps(oids, ensure_ascii=False),
                    "unames": json.dumps(unames, ensure_ascii=False),
                    "def_en": 1 if def_en else 0,
                    "title": next_title,
                    "desc": next_desc,
                    "at": _now_iso(),
                    "item": item,
                },
            )
        return self.get_item(item)

    def remove_item(self, item: str) -> dict | None:
        cur = self.get_item(item)
        if not cur:
            return None
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM catalog_items WHERE item = :i"), {"i": item})
            conn.execute(text("DELETE FROM user_enables WHERE item = :i"), {"i": item})
        return cur

    @staticmethod
    def is_authorized(row: dict, username: str, ancestor_orgs: set[str]) -> bool:
        mode = row.get("visibility_mode") or "public"
        if mode in ("public", "all"):
            return True
        if username and username in set(row.get("usernames") or []):
            return True
        if mode == "orgs":
            return bool(ancestor_orgs & set(row.get("org_ids") or []))
        return False

    def user_prefs(self, username: str) -> dict[str, str]:
        if not username:
            return {}
        with self.engine.connect() as conn:
            rows = conn.execute(
                text("SELECT item, state FROM user_enables WHERE username = :u"),
                {"u": username},
            ).all()
        return {str(r.item): str(r.state) for r in rows}

    def set_user_enable(self, username: str, item: str, enabled: bool) -> None:
        state = "enabled" if enabled else "disabled"
        now = _now_iso()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO user_enables (username, item, state, updated_at)"
                    " VALUES (:u, :i, :st, :at)"
                    " ON CONFLICT (username, item) DO UPDATE SET"
                    " state = EXCLUDED.state, updated_at = EXCLUDED.updated_at"
                ),
                {"u": username, "i": item, "st": state, "at": now},
            )

    def enabled_user_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        with self.engine.connect() as conn:
            for r in conn.execute(
                text(
                    "SELECT item, COUNT(DISTINCT username) AS cnt"
                    " FROM user_enables WHERE state = 'enabled' GROUP BY item"
                )
            ):
                counts[str(r.item)] = int(r.cnt or 0)
        return counts

    def list_authorized_for_user(
        self, username: str, *, include_apps: bool = False
    ) -> list[dict]:
        ancestors = user_ancestor_orgs(self.engine, username)
        prefs = self.user_prefs(username)
        out = []
        for row in self.list_all():
            if not include_apps and row["category"] == "app":
                continue
            if not self.is_authorized(row, username, ancestors):
                continue
            pref = prefs.get(row["item"])
            effective = (row["default_enabled"] and pref != "disabled") or (pref == "enabled")
            out.append(
                {
                    **row,
                    "enabled": bool(effective),
                    "mine": bool(effective),
                    "user_pref": pref or "",
                }
            )
        return out

    def list_instance_fulfillment(self, username: str) -> dict:
        """供 GET /api/instance/market（fulfill-plugins.sh 与 dsh-web-market/host.js）读取：
        1. 已授权的 category=='app'（业务应用，kind=='plugin'）无需个人安装，直接自动下发装载至左侧主导航栏；
        2. 已授权且生效（默认启用未手动关闭，或个人已开启）的 preset / skill / mcp / plugin 一并下发；
        3. 附带本人我的工坊未封禁自建项与已封禁黑名单。
        """
        default_reg = os.environ.get("DSH_NPM_REGISTRY", "http://verdaccio:4873").rstrip("/")
        authorized = self.list_authorized_for_user(username, include_apps=True)
        items = []
        for row in authorized:
            if row["category"] == "app":
                # 业务应用由管理员授权与开关决定，无需员工去工具箱手动安装
                if row["default_enabled"] and row.get("user_pref") != "disabled":
                    items.append(
                        {
                            "item": row["item"],
                            "category": "app",
                            "kind": "plugin",
                            "title": row["title"],
                            "description": row["description"],
                            "version": row["version"],
                            "spec": {"registry": default_reg, **row["spec"], "version": row["version"]},
                        }
                    )
            elif row["enabled"]:
                spec_out = {**row["spec"], "version": row["version"]}
                if row["kind"] == "plugin":
                    spec_out.setdefault("registry", default_reg)
                items.append(
                    {
                        "item": row["item"],
                        "category": row["category"],
                        "kind": row["kind"],
                        "title": row["title"],
                        "description": row["description"],
                        "version": row["version"],
                        "default_enabled": row["default_enabled"],
                        "spec": spec_out,
                    }
                )

        ws_all = self.list_workshop_items(username=username)
        workshop_active = [w for w in ws_all if w["status"] == "active"]
        banned_slugs = [w["slug"] for w in ws_all if w["status"] == "banned"]
        return {
            "items": items,
            "workshop": workshop_active,
            "banned_workshop_slugs": banned_slugs,
        }

    # ---- 我的工坊（个人技能 / 受控远程连接器 / 自建数字员工） ----

    def resolve_or_generate_slug(
        self,
        username: str,
        category: str,
        *,
        slug: str = "",
        title: str = "",
        item_id: int | None = None,
    ) -> str:
        clean_slug = str(slug or "").strip().lower()
        if clean_slug:
            if not _SLUG_RE.match(clean_slug):
                raise ValueError("标识仅限小写字母、数字与连字符（2~49 个字符，字母或数字开头）")
            return clean_slug
        if item_id:
            cur = self.get_workshop_item(int(item_id))
            if cur and cur["username"] == username and cur["category"] == category:
                return cur["slug"]
        prefix = {"preset": "emp", "skill": "sk", "mcp": "conn"}.get(category, "ws")
        ascii_stem = re.sub(r"[^a-z0-9]+", "-", str(title or "").lower()).strip("-")[:24]
        base = f"{prefix}-{ascii_stem}" if len(ascii_stem) >= 2 else f"{prefix}-{secrets.token_hex(3)}"
        base = re.sub(r"-+", "-", base).strip("-")[:40]
        candidate = base
        while self.get_workshop_by_slug(username, category, candidate):
            candidate = f"{base[:34]}-{secrets.token_hex(2)}"
        return candidate

    def save_workshop_item(
        self,
        username: str,
        *,
        category: str,
        slug: str = "",
        title: str,
        description: str = "",
        spec: dict | None = None,
        item_id: int | None = None,
    ) -> dict:
        if category not in WORKSHOP_CATEGORIES:
            raise ValueError("我的工坊仅支持个人技能（skill）、远程连接器（mcp）与数字员工（preset）")
        clean_title = str(title or "").strip()[:120]
        if not clean_title:
            raise ValueError("名称不能为空")
        clean_slug = self.resolve_or_generate_slug(
            username, category, slug=slug, title=clean_title, item_id=item_id
        )
        existing = self.get_workshop_by_slug(username, category, clean_slug)
        if existing and existing["status"] == "banned":
            raise PermissionError(f"该自建能力已被平台管理员封禁（原因：{existing['ban_reason'] or '合规管控'}），禁止覆盖")
        now = _now_iso()
        payload = json.dumps(spec or {}, ensure_ascii=False)
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO workshop_items"
                    " (username, category, slug, title, description, spec, status, ban_reason, created_at, updated_at)"
                    " VALUES (:u, :cat, :slug, :title, :desc, :spec, 'active', '', :at, :at)"
                    " ON CONFLICT (username, category, slug) DO UPDATE SET"
                    " title = EXCLUDED.title, description = EXCLUDED.description,"
                    " spec = EXCLUDED.spec, updated_at = EXCLUDED.updated_at"
                ),
                {
                    "u": username,
                    "cat": category,
                    "slug": clean_slug,
                    "title": clean_title,
                    "desc": str(description or "").strip()[:600],
                    "spec": payload,
                    "at": now,
                },
            )
        return self.get_workshop_by_slug(username, category, clean_slug)

    @staticmethod
    def _hydrate_workshop(r) -> dict:
        try:
            spec = json.loads(r.spec or "{}")
        except Exception:
            spec = {}
        return {
            "id": r.id,
            "username": r.username,
            "category": r.category,
            "slug": r.slug,
            "title": r.title,
            "description": r.description or "",
            "spec": spec,
            "status": r.status or "active",
            "ban_reason": r.ban_reason or "",
            "created_at": r.created_at or "",
            "updated_at": r.updated_at or "",
        }

    def get_workshop_by_slug(self, username: str, category: str, slug: str) -> dict | None:
        with self.engine.connect() as conn:
            r = conn.execute(
                text(
                    "SELECT id, username, category, slug, title, description, spec,"
                    " status, ban_reason, created_at, updated_at"
                    " FROM workshop_items WHERE username = :u AND category = :c AND slug = :s"
                ),
                {"u": username, "c": category, "s": slug},
            ).first()
        return self._hydrate_workshop(r) if r else None

    def get_workshop_item(self, item_id: int) -> dict | None:
        with self.engine.connect() as conn:
            r = conn.execute(
                text(
                    "SELECT id, username, category, slug, title, description, spec,"
                    " status, ban_reason, created_at, updated_at"
                    " FROM workshop_items WHERE id = :id"
                ),
                {"id": int(item_id)},
            ).first()
        return self._hydrate_workshop(r) if r else None

    def list_workshop_items(
        self, *, username: str = "", category: str = "", status: str = ""
    ) -> list[dict]:
        clauses = []
        params: dict = {}
        if username:
            clauses.append("username = :u")
            params["u"] = username
        if category:
            clauses.append("category = :c")
            params["c"] = category
        if status:
            clauses.append("status = :st")
            params["st"] = status
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, username, category, slug, title, description, spec,"
                    " status, ban_reason, created_at, updated_at"
                    f" FROM workshop_items{where} ORDER BY id DESC"
                ),
                params,
            ).all()
        return [self._hydrate_workshop(r) for r in rows]

    def delete_workshop_item(self, item_id: int, *, owner: str = "") -> dict | None:
        cur = self.get_workshop_item(item_id)
        if not cur:
            return None
        if owner and cur["username"] != owner:
            raise PermissionError("无权删除他人的工坊条目")
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM workshop_items WHERE id = :id"), {"id": int(item_id)})
        return cur

    def set_workshop_ban(self, item_id: int, banned: bool, reason: str = "") -> dict | None:
        cur = self.get_workshop_item(item_id)
        if not cur:
            return None
        st = "banned" if banned else "active"
        now = _now_iso()
        clean_rs = str(reason or "").strip()[:300] if banned else ""
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE workshop_items SET status = :st, ban_reason = :rs, updated_at = :at"
                    " WHERE id = :id"
                ),
                {
                    "st": st,
                    "rs": clean_rs,
                    "at": now,
                    "id": int(item_id),
                },
            )
            if banned:
                conn.execute(
                    text(
                        "UPDATE publish_requests SET status = 'rejected', reviewer = 'system',"
                        " review_note = :rs, reviewed_at = :at"
                        " WHERE workshop_item_id = :id AND status = 'pending'"
                    ),
                    {"rs": clean_rs or "工坊源条目已被封禁", "at": now, "id": int(item_id)},
                )
        if banned:
            pkg_name = f"@workshop/{cur['category']}-{cur['username']}-{cur['slug']}".lower()
            self.remove_item(pkg_name)
        return self.get_workshop_item(item_id)

    # ---- 上架审核队列 ----

    def create_publish_request(
        self,
        username: str,
        *,
        workshop_item_id: int,
        target_scope: str = "dept",
        target_org_ids: list[str] | None = None,
        note: str = "",
    ) -> dict:
        ws = self.get_workshop_item(workshop_item_id)
        if not ws or ws["username"] != username:
            raise LookupError("未找到该个人自建能力")
        if ws["status"] == "banned":
            raise PermissionError("该自建能力已被封禁，不可申请上架")
        scope = str(target_scope or "dept").strip().lower()
        if scope not in ("dept", "company", "orgs"):
            raise ValueError("拟共享范围仅支持 dept（本部门）、company（本单位）或 orgs（指定组织）")

        explicit_orgs = _parse_json_list(target_org_ids) if target_org_ids is not None else []
        snap = directory_snapshot(self.engine)
        u_info = next((u for u in snap.get("users") or [] if u["username"] == username), None)
        target_orgs: list[str] = list(explicit_orgs)
        if not target_orgs and u_info:
            if scope == "dept":
                target_orgs = [oid for oid in (u_info.get("bizorg_ids") or [u_info.get("bizorg_id")]) if oid]
            elif scope == "company" and u_info.get("company_id"):
                target_orgs = [u_info["company_id"]]
        if scope == "orgs" and not target_orgs:
            raise ValueError("请选择拟共享的组织范围")

        now = _now_iso()
        params = {
            "u": username,
            "wid": ws["id"],
            "cat": ws["category"],
            "slug": ws["slug"],
            "title": ws["title"],
            "desc": ws["description"],
            "scope": scope,
            "oids": json.dumps(target_orgs, ensure_ascii=False),
            "payload": json.dumps(ws["spec"], ensure_ascii=False),
            "note": str(note or "").strip()[:400],
            "at": now,
        }
        with self.engine.begin() as conn:
            existing_pending = conn.execute(
                text(
                    "SELECT id FROM publish_requests"
                    " WHERE workshop_item_id = :wid AND status = 'pending'"
                    " ORDER BY id DESC LIMIT 1"
                ),
                {"wid": ws["id"]},
            ).first()
            if existing_pending:
                rid = int(existing_pending.id)
                conn.execute(
                    text(
                        "UPDATE publish_requests SET"
                        " title = :title, description = :desc, target_scope = :scope,"
                        " target_org_ids = :oids, payload_json = :payload, note = :note, created_at = :at"
                        " WHERE id = :rid AND status = 'pending'"
                    ),
                    {**params, "rid": rid},
                )
            elif self.engine.dialect.name == "postgresql":
                rid = conn.execute(
                    text(
                        "INSERT INTO publish_requests"
                        " (username, workshop_item_id, category, slug, title, description,"
                        "  target_scope, target_org_ids, payload_json, note, status, created_at)"
                        " VALUES (:u, :wid, :cat, :slug, :title, :desc,"
                        "  :scope, :oids, :payload, :note, 'pending', :at) RETURNING id"
                    ),
                    params,
                ).scalar()
            else:
                res = conn.execute(
                    text(
                        "INSERT INTO publish_requests"
                        " (username, workshop_item_id, category, slug, title, description,"
                        "  target_scope, target_org_ids, payload_json, note, status, created_at)"
                        " VALUES (:u, :wid, :cat, :slug, :title, :desc,"
                        "  :scope, :oids, :payload, :note, 'pending', :at)"
                    ),
                    params,
                )
                rid = res.lastrowid
        return self.get_publish_request(int(rid or 0))

    @staticmethod
    def _hydrate_pub_req(r) -> dict:
        try:
            payload = json.loads(r.payload_json or "{}")
        except Exception:
            payload = {}
        return {
            "id": r.id,
            "username": r.username,
            "workshop_item_id": r.workshop_item_id,
            "category": r.category,
            "slug": r.slug,
            "title": r.title,
            "description": r.description or "",
            "target_scope": r.target_scope or "dept",
            "target_org_ids": _parse_json_list(r.target_org_ids),
            "payload": payload,
            "note": r.note or "",
            "status": r.status or "pending",
            "reviewer": r.reviewer or "",
            "review_note": r.review_note or "",
            "published_item": r.published_item or "",
            "created_at": r.created_at or "",
            "reviewed_at": r.reviewed_at or "",
        }

    def get_publish_request(self, req_id: int) -> dict | None:
        with self.engine.connect() as conn:
            r = conn.execute(
                text(
                    "SELECT id, username, workshop_item_id, category, slug, title, description,"
                    " target_scope, target_org_ids, payload_json, note, status,"
                    " reviewer, review_note, published_item, created_at, reviewed_at"
                    " FROM publish_requests WHERE id = :id"
                ),
                {"id": int(req_id)},
            ).first()
        return self._hydrate_pub_req(r) if r else None

    def list_publish_requests(self, *, username: str = "", status: str = "") -> list[dict]:
        clauses = []
        params: dict = {}
        if username:
            clauses.append("username = :u")
            params["u"] = username
        if status:
            clauses.append("status = :st")
            params["st"] = status
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, username, workshop_item_id, category, slug, title, description,"
                    " target_scope, target_org_ids, payload_json, note, status,"
                    " reviewer, review_note, published_item, created_at, reviewed_at"
                    f" FROM publish_requests{where} ORDER BY id DESC"
                ),
                params,
            ).all()
        return [self._hydrate_pub_req(r) for r in rows]

    def mark_publish_request(
        self,
        req_id: int,
        *,
        status: str,
        reviewer: str,
        review_note: str = "",
        published_item: str = "",
    ) -> dict | None:
        with self.engine.begin() as conn:
            res = conn.execute(
                text(
                    "UPDATE publish_requests SET status = :st, reviewer = :rev,"
                    " review_note = :note, published_item = :pub, reviewed_at = :at"
                    " WHERE id = :id AND status = 'pending'"
                ),
                {
                    "st": status,
                    "rev": reviewer,
                    "note": str(review_note or "")[:400],
                    "pub": str(published_item or "")[:200],
                    "at": _now_iso(),
                    "id": int(req_id),
                },
            )
            if not res.rowcount:
                raise ValueError("该审核单已被处理")
        return self.get_publish_request(req_id)


def _mask_mcp_headers(headers_obj, placeholder: str = "******") -> dict:
    if not isinstance(headers_obj, dict):
        return {}
    return {str(k): (placeholder if str(v).strip() else "") for k, v in headers_obj.items()}


_ENV_TEMPLATE_ONLY_RE = re.compile(r"^(?:[A-Za-z]+\s+)?\$\{[A-Z0-9_]+\}$")


def _mask_catalog_mcp_headers(headers_obj) -> dict:
    """目录项对浏览器回显时：保留 ${VAR} 环境变量占位符，单向掩码任何字面量鉴权密钥。"""
    if not isinstance(headers_obj, dict):
        return {}
    out = {}
    for k, v in headers_obj.items():
        sv = str(v or "").strip()
        if not sv:
            out[str(k)] = ""
        elif _ENV_TEMPLATE_ONLY_RE.match(sv):
            out[str(k)] = sv
        else:
            out[str(k)] = "******"
    return out


def _mask_catalog_item_for_browser(row: dict) -> dict:
    if not isinstance(row, dict):
        return row
    out = dict(row)
    sp = out.get("spec")
    if isinstance(sp, dict) and isinstance(sp.get("mcp"), dict):
        sp_copy = dict(sp)
        mcp_copy = dict(sp_copy["mcp"])
        if isinstance(mcp_copy.get("headers"), dict):
            mcp_copy["headers"] = _mask_catalog_mcp_headers(mcp_copy["headers"])
        sp_copy["mcp"] = mcp_copy
        out["spec"] = sp_copy
    return out


def _mask_workshop_item_for_browser(it: dict) -> dict:
    out = dict(it)
    if out.get("category") == "mcp" and isinstance(out.get("spec"), dict):
        spec_copy = dict(out["spec"])
        if isinstance(spec_copy.get("headers"), dict):
            spec_copy["headers"] = _mask_mcp_headers(spec_copy["headers"], "******")
        out["spec"] = spec_copy
    return out


def _mask_pub_req_for_browser(r: dict) -> dict:
    out = dict(r)
    if out.get("category") == "mcp" and isinstance(out.get("payload"), dict):
        p_copy = dict(out["payload"])
        if isinstance(p_copy.get("headers"), dict):
            p_copy["headers"] = _mask_mcp_headers(p_copy["headers"], "******")
        out["payload"] = p_copy
    return out


# ---- 标准 .tgz 内存打包与 Verdaccio 发布（支持多版本平滑升级） ----

def build_workshop_tgz(pkg_name: str, version: str, req_row: dict) -> bytes:
    """将审核通过的工坊数字员工 / 技能 / 远程 MCP 打包为标准 npm .tgz 制品。"""
    cat = req_row["category"]
    payload = req_row.get("payload") or {}
    title = req_row["title"]
    desc = req_row.get("description") or title

    dsh_meta: dict = {
        "kind": cat,
        "category": cat,
        "title": title,
        "market": {
            "title": title,
            "description": desc,
            "author": req_row["username"],
        },
    }
    extra_files: list[tuple[str, bytes]] = []

    if cat == "skill":
        skill_md = str(payload.get("skill_md") or "").strip()
        if not skill_md.startswith("---"):
            skill_md = f"---\nname: {req_row['slug']}\ndescription: {desc}\n---\n\n{skill_md}\n"
        extra_files.append(("package/SKILL.md", skill_md.encode("utf-8")))
        for f in payload.get("files") or []:
            rel = str(f.get("path") or "").strip().lstrip("/")
            if not rel or ".." in rel or rel == "SKILL.md" or rel == "package.json":
                continue
            try:
                extra_files.append((f"package/{rel}", base64.b64decode(f.get("content_b64") or "")))
            except Exception:
                continue
    elif cat == "mcp":
        raw_hdrs = payload.get("headers") if isinstance(payload.get("headers"), dict) else {}
        mcp_spec = {
            "transport": "streamable-http",
            "url": str(payload.get("url") or ""),
            "headers": _mask_mcp_headers(raw_hdrs, "${MCP_AUTH_TOKEN}"),
        }
        dsh_meta["mcp"] = mcp_spec
    elif cat == "preset":
        preset_spec = {
            "presetId": f"shared-{req_row['slug']}",
            "title": title,
            "avatar": str(payload.get("avatar") or title[:1]),
            "avatarColor": str(payload.get("avatarColor") or "#006B5B"),
            "roleTitle": str(payload.get("roleTitle") or "团队共享数字员工"),
            "welcomePrompt": str(payload.get("welcomePrompt") or desc),
            "starterPrompts": payload.get("starterPrompts") if isinstance(payload.get("starterPrompts"), list) else [],
            "systemPrompt": str(payload.get("systemPrompt") or payload.get("prompt") or ""),
            "skills": _parse_json_list(payload.get("skills")),
            "mcps": _parse_json_list(payload.get("mcps")),
            "playwright": bool(payload.get("playwright")),
        }
        dsh_meta["preset"] = preset_spec
        dsh_meta["bundle"] = {"patch": "./cordis.patch.yml"}
        patch_yml = (
            f"# Auto-packaged Digital Employee Preset: {pkg_name}\n"
            f"- insert:\n"
            f"    - id: preset-shared-{req_row['slug']}\n"
            f"      name: '@deepseek-ai/dsh-agent-preset'\n"
            f"      config:\n"
            f"        id: shared-{req_row['slug']}\n"
            f"        name: {json.dumps(title, ensure_ascii=False)}\n"
            f"        description: {json.dumps(desc, ensure_ascii=False)}\n"
            f"        plugins:\n"
            f"          - id: persona\n"
            f"            name: '@deepseek-ai/dsh-persona'\n"
            f"            config:\n"
            f"              prefix: {json.dumps(preset_spec['systemPrompt'], ensure_ascii=False)}\n"
        )
        extra_files.append(("package/cordis.patch.yml", patch_yml.encode("utf-8")))

    manifest = {
        "name": pkg_name,
        "version": version,
        "description": desc,
        "type": "module",
        "dsh": dsh_meta,
    }
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for arcname, content in [("package/package.json", manifest_bytes), *extra_files]:
            ti = tarfile.TarInfo(arcname)
            ti.size = len(content)
            tf.addfile(ti, io.BytesIO(content))
    return buf.getvalue()


def extract_tgz_manifest(data: bytes) -> dict:
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        for m in tf.getmembers():
            raw_name = m.name.replace("\\", "/")
            if "\x00" in raw_name or raw_name.startswith("/"):
                raise ValueError(f"能力包存在非法绝对路径或特殊字符: {m.name}")
            parts = raw_name.lstrip("./").split("/")
            if ".." in parts or (parts and ":" in parts[0]):
                raise ValueError(f"能力包存在非法越界路径: {m.name}")
            if m.issym() or m.islnk() or m.isdev() or m.isfifo():
                raise ValueError(f"能力包存在非法符号链接或特殊设备文件: {m.name}")
        member = tf.getmember("package/package.json")
        if not member.isfile():
            raise ValueError("package.json 不能为符号链接或特殊文件")
        if member.size > 1_000_000:
            raise ValueError("package.json 体积超过上限")
        fp = tf.extractfile(member)
        raw = fp.read(1_000_001) if fp is not None else b""
        if len(raw) > 1_000_000:
            raise ValueError("package.json 解压体积超过上限")
        return json.loads(raw)


_MANAGED_SVC_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,28}$")
_RESERVED_MANAGED_SVCS = {
    "platform", "hub", "onlyoffice", "verdaccio", "model-gateway",
    "egress-proxy", "mock-isc", "litellm-db", "platform-db", "supervision",
    "mock-llm", "market-sync", "instance-image",
    "pypi", "npm", "artifacts",
}
_TGZ_SINGLE_FILE_MAX = 20 * 1024 * 1024
_TGZ_UNCOMPRESSED_MAX = 80 * 1024 * 1024
_ZIP_SINGLE_FILE_MAX = 2 * 1024 * 1024
_ZIP_UNCOMPRESSED_MAX = 12 * 1024 * 1024


def split_tgz_frontend_and_service(data: bytes, pkg: str, dsh: dict) -> tuple[bytes, bytes | None, dict]:
    """校验整个 .tgz 归档安全性，若包含 package/service/ 目录则自动剥离出纯净前端插件包与独立后端构建包。"""
    fe_files: list[tuple[str, bytes, int]] = []
    be_files: list[tuple[str, bytes, int]] = []
    total_bytes = 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        for m in tf.getmembers():
            raw_name = m.name.replace("\\", "/")
            if "\x00" in raw_name or raw_name.startswith("/"):
                raise ValueError(f"能力包存在非法绝对路径或特殊字符: {m.name}")
            norm = raw_name.lstrip("./")
            parts = norm.split("/")
            if ".." in parts or (parts and ":" in parts[0]):
                raise ValueError(f"能力包存在非法越界路径: {m.name}")
            if m.issym() or m.islnk() or m.isdev() or m.isfifo():
                raise ValueError(f"能力包存在非法符号链接或特殊设备文件: {m.name}")
            if not m.isfile():
                continue
            if m.size > _TGZ_SINGLE_FILE_MAX:
                raise ValueError(f"能力包单文件体积超出 20MB 限制: {m.name}")
            fp = tf.extractfile(m)
            content = fp.read(_TGZ_SINGLE_FILE_MAX + 1) if fp is not None else b""
            if len(content) > _TGZ_SINGLE_FILE_MAX:
                raise ValueError(f"能力包单文件解压体积超出 20MB 限制: {m.name}")
            total_bytes += len(content)
            if total_bytes > _TGZ_UNCOMPRESSED_MAX:
                raise ValueError("能力包解压后总大小超出 80MB 安全上限")
            if norm.startswith("package/service/"):
                rel = norm[len("package/service/") :].strip("/")
                if not rel:
                    raise ValueError(f"一体包 service 目录存在非法路径: {m.name}")
                be_files.append((rel, content, m.mode or 0o644))
            elif norm.startswith("package/"):
                fe_files.append((norm, content, m.mode or 0o644))

    if not be_files:
        return data, None, {}

    raw_be_cfg = dsh.get("backend") if isinstance(dsh.get("backend"), dict) else {}
    default_svc = pkg.split("/")[-1].removeprefix("dsh-web-").removeprefix("mcp-")
    default_svc = re.sub(r"[^a-z0-9-]+", "-", default_svc.lower()).strip("-")[:28]
    svc_name = str(raw_be_cfg.get("serviceName") or raw_be_cfg.get("name") or default_svc).strip().lower()
    if not _MANAGED_SVC_RE.match(svc_name) or svc_name in _RESERVED_MANAGED_SVCS:
        raise ValueError(f"非法或受保护的后端服务标识: {svc_name}")
    try:
        port = int(raw_be_cfg.get("port") or 8000)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"非法的后端服务端口: {raw_be_cfg.get('port')}") from exc
    if not (1 <= port <= 65535):
        raise ValueError("后端服务端口须在 1~65535 之间")
    healthz = str(raw_be_cfg.get("healthz") or "/healthz").strip()
    if not healthz.startswith("/"):
        healthz = "/" + healthz

    fe_buf = io.BytesIO()
    with tarfile.open(fileobj=fe_buf, mode="w:gz") as tf_fe:
        for arc, content, mode in fe_files:
            ti = tarfile.TarInfo(arc)
            ti.size = len(content)
            ti.mode = mode
            tf_fe.addfile(ti, io.BytesIO(content))

    be_buf = io.BytesIO()
    with tarfile.open(fileobj=be_buf, mode="w:gz") as tf_be:
        for arc, content, mode in be_files:
            ti = tarfile.TarInfo(arc)
            ti.size = len(content)
            ti.mode = mode
            tf_be.addfile(ti, io.BytesIO(content))

    return fe_buf.getvalue(), be_buf.getvalue(), {
        "service_name": svc_name,
        "port": port,
        "healthz": healthz,
    }


_VERDACCIO_TOKEN_CACHE: dict[tuple[str, str, str], str] = {}


def _httpx_put_compat(url: str, *, json_body: dict, headers: dict[str, str] | None = None, timeout: float = 30):
    if headers:
        try:
            return httpx.put(url, json=json_body, headers=headers, timeout=timeout)
        except TypeError:
            return httpx.put(url, json=json_body, timeout=timeout)
    return httpx.put(url, json=json_body, timeout=timeout)


def _httpx_request_compat(method: str, url: str, *, headers: dict[str, str] | None = None, json_body: dict | None = None, timeout: float = 30):
    kw: dict = {"timeout": timeout}
    if headers:
        kw["headers"] = headers
    if json_body is not None:
        kw["json"] = json_body
    try:
        return httpx.request(method, url, **kw)
    except TypeError:
        kw.pop("headers", None)
        return httpx.request(method, url, **kw)


def verdaccio_auth_headers(registry_url: str, *, force_refresh: bool = False) -> dict[str, str]:
    """获取或刷新受控账号 market-bot 的 Verdaccio 6 Bearer/Basic 鉴权请求头。

    Verdaccio 6 在 publish/unpublish: $authenticated 模式下：
    - 首次调用 PUT /-/user/org.couchdb.user:market-bot 创建用户并返回 201 {"token": "..."}；
    - 老账号已存在时，同名同口令调用 PUT /-/user/org.couchdb.user:market-bot 直接验证口令并返回 201 {"token": "..."}；
    - 兼容严格 CouchDB 返回 409 的场景（回退 POST /_session 或 Basic 凭据）。
    """
    reg = registry_url.rstrip("/")
    bot_user = (os.environ.get("MARKET_BOT_USER") or "market-bot").strip() or "market-bot"
    bot_pw = os.environ.get("MARKET_BOT_PASSWORD", "market-bot-pw")
    cache_key = (reg, bot_user, bot_pw)
    if force_refresh:
        _VERDACCIO_TOKEN_CACHE.pop(cache_key, None)
    elif cache_key in _VERDACCIO_TOKEN_CACHE:
        return {"Authorization": _VERDACCIO_TOKEN_CACHE[cache_key]}

    basic_val = "Basic " + base64.b64encode(f"{bot_user}:{bot_pw}".encode("utf-8")).decode("ascii")
    login_payload = {"name": bot_user, "password": bot_pw, "type": "user"}
    try:
        r = _httpx_put_compat(
            f"{reg}/-/user/org.couchdb.user:{urllib.parse.quote(bot_user, safe='')}",
            json_body=login_payload,
            timeout=10,
        )
        if r.status_code in (200, 201):
            data = r.json() if hasattr(r, "json") else {}
            tok = str((data or {}).get("token") or "").strip()
            if tok:
                auth_val = f"Bearer {tok}"
                _VERDACCIO_TOKEN_CACHE[cache_key] = auth_val
                return {"Authorization": auth_val}
            return {"Authorization": basic_val}
        if r.status_code == 409:
            # Verdaccio 6 中老用户已存在时 PUT /-/user/org.couchdb.user:<name> 返回 409，
            # 携带 Basic 凭据调用 /-rev/undefined 即返回 201 {"token": "..."} 完成二次登录
            try:
                rr = _httpx_put_compat(
                    f"{reg}/-/user/org.couchdb.user:{urllib.parse.quote(bot_user, safe='')}/-rev/undefined",
                    json_body=login_payload,
                    headers={"Authorization": basic_val},
                    timeout=10,
                )
                if rr.status_code in (200, 201):
                    rdata = rr.json() if hasattr(rr, "json") else {}
                    rtok = str((rdata or {}).get("token") or "").strip()
                    if rtok:
                        auth_val = f"Bearer {rtok}"
                        _VERDACCIO_TOKEN_CACHE[cache_key] = auth_val
                        return {"Authorization": auth_val}
            except Exception:
                pass
            try:
                sr = httpx.post(
                    f"{reg}/_session",
                    json={"name": bot_user, "password": bot_pw},
                    timeout=8,
                )
                if sr.status_code in (200, 201):
                    sdata = sr.json() if hasattr(sr, "json") else {}
                    stok = str((sdata or {}).get("token") or "").strip()
                    if stok:
                        auth_val = f"Bearer {stok}"
                        _VERDACCIO_TOKEN_CACHE[cache_key] = auth_val
                        return {"Authorization": auth_val}
            except Exception:
                pass
            _VERDACCIO_TOKEN_CACHE[cache_key] = basic_val
            return {"Authorization": basic_val}
    except Exception:
        pass
    return {"Authorization": basic_val}


def publish_tgz_to_registry(data: bytes, manifest: dict, registry_url: str) -> tuple[bool, str]:
    """将 .tgz 推送至 Verdaccio（自动携带 market-bot 鉴权令牌），完整支持首个版本发布与多版本平滑升级。"""
    pkg = manifest["name"]
    version = manifest["version"]
    reg = registry_url.rstrip("/")
    quoted = urllib.parse.quote(pkg, safe="@/")
    base = quoted.rsplit("/", 1)[-1]

    manifest = dict(manifest)
    manifest["_id"] = f"{pkg}@{version}"
    manifest["dist"] = {
        "tarball": f"{reg}/{quoted}/-/{base}-{version}.tgz",
        "integrity": "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode(),
        "shasum": hashlib.sha1(data).hexdigest(),
    }
    attachment = {
        f"{base}-{version}.tgz": {
            "content_type": "application/octet-stream",
            "data": base64.b64encode(data).decode(),
            "length": len(data),
        }
    }
    payload = {
        "_id": pkg,
        "name": pkg,
        "description": manifest.get("description", ""),
        "dist-tags": {"latest": version},
        "versions": {version: manifest},
        "_attachments": attachment,
    }
    auth_hdrs = verdaccio_auth_headers(reg)
    try:
        put = _httpx_put_compat(f"{reg}/{quoted}", json_body=payload, headers=auth_hdrs, timeout=30)
        if put.status_code in (401, 403):
            auth_hdrs = verdaccio_auth_headers(reg, force_refresh=True)
            put = _httpx_put_compat(f"{reg}/{quoted}", json_body=payload, headers=auth_hdrs, timeout=30)
    except httpx.HTTPError as exc:
        return False, f"制品源连接失败: {exc}"

    if put.status_code == 409:
        try:
            doc_resp = httpx.get(f"{reg}/{quoted}", timeout=10)
        except httpx.HTTPError as exc:
            return False, f"读取已存在制品元数据失败: {exc}"
        if doc_resp.status_code != 200:
            return False, f"conflict, doc unreadable ({doc_resp.status_code})"
        doc_json = doc_resp.json()
        existing_versions = doc_json.get("versions") or {}
        if version in existing_versions:
            existing_v = existing_versions.get(version) or {}
            same = (existing_v.get("dist") or {}).get("integrity") == manifest["dist"]["integrity"]
            if not same:
                return (
                    False,
                    f"{pkg}@{version} 已在源上且内容不同：同版本不可覆盖，请升级版本号后重传",
                )
            return True, "idempotent"
        merged_payload = {
            "_id": pkg,
            "_rev": doc_json.get("_rev"),
            "name": pkg,
            "description": manifest.get("description") or doc_json.get("description", ""),
            "dist-tags": {**(doc_json.get("dist-tags") or {}), "latest": version},
            "versions": {**existing_versions, version: manifest},
            "_attachments": attachment,
        }
        try:
            put = _httpx_put_compat(f"{reg}/{quoted}", json_body=merged_payload, headers=auth_hdrs, timeout=30)
            if put.status_code in (401, 403):
                auth_hdrs = verdaccio_auth_headers(reg, force_refresh=True)
                put = _httpx_put_compat(f"{reg}/{quoted}", json_body=merged_payload, headers=auth_hdrs, timeout=30)
        except httpx.HTTPError as exc:
            return False, f"制品源升级写入失败: {exc}"

    if put.status_code not in (200, 201):
        return False, f"registry {put.status_code}: {put.text[:160]}"
    return True, "published"


def unpublish_from_registry(pkg_name: str, registry_url: str, *, version: str = "") -> tuple[bool, int, str]:
    """从 Verdaccio 移除整个包或指定版本（自动携带 market-bot 鉴权头）。"""
    reg = registry_url.rstrip("/")
    quoted_slash = urllib.parse.quote(pkg_name, safe="@/")
    quoted_encoded = urllib.parse.quote(pkg_name, safe="@")
    doc_resp = None
    used_quoted = quoted_slash
    for cand in (quoted_encoded, quoted_slash):
        try:
            r = httpx.get(f"{reg}/{cand}", timeout=10)
        except httpx.HTTPError as exc:
            return False, 502, f"连接前端制品源失败: {exc}"
        if r.status_code == 200:
            doc_resp = r
            used_quoted = cand
            break
    if doc_resp is None:
        return False, 404, f"未在 npm 源中找到包: {pkg_name}"

    doc = doc_resp.json() if hasattr(doc_resp, "json") else {}
    rev = str(doc.get("_rev") or "1-0")
    versions = dict(doc.get("versions") or {})
    auth_hdrs = verdaccio_auth_headers(reg)

    if version:
        if version not in versions:
            return False, 404, f"包 {pkg_name} 不存在版本 {version}"
        if len(versions) > 1:
            ver_meta = versions.pop(version, {}) or {}
            dist_tags = dict(doc.get("dist-tags") or {})
            remaining_vers = list(versions.keys())
            for tk, tv in list(dist_tags.items()):
                if tv == version:
                    dist_tags[tk] = remaining_vers[-1]
            dist_tags.setdefault("latest", remaining_vers[-1])
            updated_doc = {**doc, "versions": versions, "dist-tags": dist_tags}
            try:
                ur = _httpx_put_compat(
                    f"{reg}/{used_quoted}/-rev/{urllib.parse.quote(rev, safe='')}",
                    json_body=updated_doc,
                    headers=auth_hdrs,
                    timeout=20,
                )
                if ur.status_code in (401, 403):
                    auth_hdrs = verdaccio_auth_headers(reg, force_refresh=True)
                    ur = _httpx_put_compat(
                        f"{reg}/{used_quoted}/-rev/{urllib.parse.quote(rev, safe='')}",
                        json_body=updated_doc,
                        headers=auth_hdrs,
                        timeout=20,
                    )
                if ur.status_code not in (200, 201):
                    return False, 502, f"更新包版本元数据失败（HTTP {ur.status_code}）"
                tar_url = str((ver_meta.get("dist") or {}).get("tarball") or "")
                tar_fn = tar_url.rsplit("/", 1)[-1] if tar_url else f"{pkg_name.rsplit('/', 1)[-1]}-{version}.tgz"
                new_rev = rev
                try:
                    refreshed = httpx.get(f"{reg}/{used_quoted}", timeout=10)
                    if refreshed.status_code == 200:
                        new_rev = str(refreshed.json().get("_rev") or rev)
                except Exception:
                    pass
                _httpx_request_compat(
                    "DELETE",
                    f"{reg}/{quoted_slash}/-/{urllib.parse.quote(tar_fn, safe='')}/-rev/{urllib.parse.quote(new_rev, safe='')}",
                    headers=auth_hdrs,
                    timeout=20,
                )
                return True, 200, "version_removed"
            except httpx.HTTPError as exc:
                return False, 502, f"移除指定版本失败: {exc}"

    try:
        dr = _httpx_request_compat(
            "DELETE",
            f"{reg}/{used_quoted}/-rev/{urllib.parse.quote(rev, safe='')}",
            headers=auth_hdrs,
            timeout=30,
        )
        if dr.status_code in (401, 403):
            auth_hdrs = verdaccio_auth_headers(reg, force_refresh=True)
            dr = _httpx_request_compat(
                "DELETE",
                f"{reg}/{used_quoted}/-rev/{urllib.parse.quote(rev, safe='')}",
                headers=auth_hdrs,
                timeout=30,
            )
        if dr.status_code not in (200, 201, 204, 404):
            return False, 502, f"从制品源删除包失败（HTTP {dr.status_code}）"
    except httpx.HTTPError as exc:
        return False, 502, f"从制品源删除包失败: {exc}"
    return True, 200, "package_removed"


def _normalize_inline_skill_files(raw_files) -> list[dict]:
    if not isinstance(raw_files, list):
        return []
    cleaned: list[dict] = []
    total_bytes = 0
    for item in raw_files[:40]:
        if not isinstance(item, dict):
            continue
        rel = str(item.get("path") or "").strip().replace("\\", "/").lstrip("/")
        if (
            not rel
            or "\x00" in rel
            or ":" in rel.split("/")[0]
            or ".." in rel.split("/")
            or rel.lower() in ("skill.md", "package.json")
        ):
            raise ValueError(f"脚本或资源文件路径非法: {item.get('path')}")
        b64 = str(item.get("content_b64") or "").strip()
        try:
            raw = base64.b64decode(b64) if b64 else b""
        except Exception as exc:
            raise ValueError(f"脚本或资源文件编码非法: {rel}") from exc
        if len(raw) > _ZIP_SINGLE_FILE_MAX:
            raise ValueError(f"单文件体积超限: {rel}")
        total_bytes += len(raw)
        if total_bytes > _ZIP_UNCOMPRESSED_MAX:
            raise ValueError("技能附属文件总大小不能超过 12MB")
        cleaned.append({"path": rel, "content_b64": base64.b64encode(raw).decode("ascii")})
    return cleaned


def parse_uploaded_skill_archive(raw_bytes: bytes, filename: str = "") -> tuple[str, list[dict]]:
    """解析员工上传的个人技能文件（支持单个 .md 或包含 SKILL.md 与受控脚本的 .zip）。"""
    if not raw_bytes:
        raise ValueError("技能文件内容为空")
    if len(raw_bytes) > _WORKSHOP_ZIP_MAX:
        raise ValueError("个人技能包大小不能超过 8MB")

    fname = str(filename or "").lower()
    if fname.endswith(".zip") or raw_bytes[:4] == b"PK\x03\x04":
        try:
            zf = zipfile.ZipFile(io.BytesIO(raw_bytes))
        except Exception as exc:
            raise ValueError("ZIP 压缩包损坏或格式非法") from exc
        skill_md = ""
        files = []
        all_infos = zf.infolist()
        if len(all_infos) > 60:
            raise ValueError("技能压缩包内文件数量超过上限（最多 60 个条目）")
        valid_entries: list[tuple[str, zipfile.ZipInfo]] = []
        for info in all_infos:
            norm_name = info.filename.replace("\\", "/")
            if "\x00" in norm_name or norm_name.startswith("/"):
                raise ValueError(f"压缩包内存在非法绝对路径: {info.filename}")
            parts = [p for p in norm_name.split("/") if p]
            if ".." in parts or (parts and ":" in parts[0]):
                raise ValueError(f"压缩包内存在非法越界路径: {info.filename}")
            # 拦截 ZIP 内 UNIX 符号链接（S_IFLNK = 0o120000）与特殊设备文件
            unix_ftype = (info.external_attr >> 16) & 0o170000
            if unix_ftype == 0o120000 or unix_ftype in (0o020000, 0o060000, 0o010000):
                raise ValueError(f"压缩包内禁止包含符号链接或特殊设备文件: {info.filename}")
            if norm_name.endswith("/") or norm_name.startswith("__MACOSX"):
                continue
            valid_entries.append((norm_name, info))

        names = [n for n, _ in valid_entries]
        # 剥离可能存在的单层顶层目录
        common_prefix = ""
        top_dirs = {n.split("/", 1)[0] for n in names if "/" in n}
        if len(top_dirs) == 1 and all("/" in n for n in names):
            only = next(iter(top_dirs)) + "/"
            common_prefix = only

        total_uncompressed = 0
        for norm_name, info in valid_entries[:40]:
            rel = norm_name[len(common_prefix):] if common_prefix and norm_name.startswith(common_prefix) else norm_name
            rel = rel.strip().lstrip("/")
            if not rel or ".." in rel.split("/"):
                raise ValueError(f"压缩包内存在非法路径: {info.filename}")
            if info.file_size > _ZIP_SINGLE_FILE_MAX:
                raise ValueError(f"单文件体积超限: {rel}")
            with zf.open(info, "r") as fp:
                data = fp.read(_ZIP_SINGLE_FILE_MAX + 1)
            if len(data) > _ZIP_SINGLE_FILE_MAX:
                raise ValueError(f"单文件解压体积超限（防压缩炸弹）: {rel}")
            total_uncompressed += len(data)
            if total_uncompressed > _ZIP_UNCOMPRESSED_MAX:
                raise ValueError("技能压缩包解压后总体积超过 12MB 安全上限")
            if rel.lower() == "skill.md":
                skill_md = data.decode("utf-8", errors="replace")
            elif rel.lower() != "package.json":
                files.append({"path": rel, "content_b64": base64.b64encode(data).decode("ascii")})
        if not skill_md.strip():
            raise ValueError("ZIP 技能包根目录必须包含 SKILL.md 说明文件")
        return skill_md, files

    text_md = raw_bytes.decode("utf-8")
    if not text_md.strip():
        raise ValueError("SKILL.md 内容不能为空")
    return text_md, []


def register_catalog_routes(
    app,
    prefix: str,
    *,
    catalog: CatalogStore,
    egress,
    services,
    audit,
    identify,
    roles_of,
    service_token: str = "",
    gateway_url_fn=None,
    master_key: str = "",
    default_model_fn=None,
):
    def _err(status: int, msg: str):
        return JSONResponse({"error": msg}, status_code=status)

    def _is_service_token(request: Request) -> bool:
        auth = request.headers.get("authorization", "")
        if not auth.lower().startswith("token "):
            return False
        tok = auth.split(None, 1)[1].strip()
        if not tok:
            return False
        pf_tok = service_token or os.environ.get("DSH_PLATFORM_API_TOKEN", "")
        if pf_tok and secrets.compare_digest(tok, pf_tok):
            return True
        for svc in services.list(with_token=True):
            st = svc.get("token") or ""
            if st and secrets.compare_digest(tok, st):
                return True
        return False

    def _admin(request: Request):
        name, source = identify(request)
        if not name:
            return None, _err(401, "login required")
        if source != "browser" or "platform-admin" not in roles_of(name):
            return None, _err(403, "forbidden")
        return name, None

    def _registry() -> str:
        return os.environ.get("DSH_NPM_REGISTRY", "http://verdaccio:4873").rstrip("/")

    def _service_hosts() -> set[str]:
        out = set()
        for s in services.list():
            h = urllib.parse.urlparse(s.get("url") or "").hostname
            if h:
                out.add(h.lower())
        return out

    # ---- 实例启动履约入口 ----
    def instance_market(request: Request):
        name, source = identify(request)
        if not name or source != "instance":
            return _err(403, "instance token required")
        return catalog.list_instance_fulfillment(name)

    # ---- 员工端：能力广场（数字员工 / 技能 / MCP） ----
    def user_catalog(request: Request):
        name, source = identify(request)
        if not name or source not in ("browser", "instance"):
            return _err(401, "login required")
        items = catalog.list_authorized_for_user(name, include_apps=False)
        if source == "browser":
            items = [_mask_catalog_item_for_browser(x) for x in items]
        return {"items": items}

    async def toggle_catalog_item(request: Request, forced_enable: bool | None = None):
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser":
            return _err(403, "browser session required")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")
        item_name = str(body.get("item") or body.get("name") or "").strip()
        row = catalog.get_item(item_name)
        if not row:
            return _err(404, "not in catalog")
        ancestors = user_ancestor_orgs(catalog.engine, name)
        if not catalog.is_authorized(row, name, ancestors):
            return _err(403, "当前账号所属组织无权启用该能力")
        enable_val = bool(body.get("enabled", True)) if forced_enable is None else forced_enable
        catalog.set_user_enable(name, item_name, enable_val)
        audit.record(
            name,
            "toolbox_install" if enable_val else "toolbox_uninstall",
            item_name,
            {"kind": row["kind"], "category": row["category"]},
        )
        return {"ok": True, "kind": row["kind"], "category": row["category"], "name": item_name, "enabled": enable_val}

    # ---- 员工端：我的工坊（传 Skill / 接白名单远程 MCP / 0秒数字员工 / 申请上架） ----
    def get_my_workshop(request: Request):
        name, source = identify(request)
        if not name or source not in ("browser", "instance"):
            return _err(401, "login required")
        items = catalog.list_workshop_items(username=name)
        reqs = catalog.list_publish_requests(username=name)
        if source == "browser":
            items = [_mask_workshop_item_for_browser(x) for x in items]
            reqs = [_mask_pub_req_for_browser(r) for r in reqs]
        snap = directory_snapshot(catalog.engine)
        u_info = next((u for u in (snap.get("users") or []) if u["username"] == name), None) or {}
        orgs_by_id = {o["bizorg_id"]: o for o in (snap.get("orgs") or [])}
        dept_id = u_info.get("bizorg_id") or ""
        comp_id = u_info.get("company_id") or ""
        return {
            "items": items,
            "publish_requests": reqs,
            "my_org": {
                "dept_id": dept_id,
                "dept_name": (orgs_by_id.get(dept_id) or {}).get("bizorg_name") or u_info.get("dept_path") or "",
                "company_id": comp_id,
                "company_name": (orgs_by_id.get(comp_id) or {}).get("bizorg_name") or u_info.get("company_name") or "",
            },
        }

    async def post_workshop_skill(request: Request):
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser":
            return _err(403, "写操作仅允许浏览器登录会话发起")
        ctype = (request.headers.get("content-type") or "").lower()
        item_id = None
        if "application/json" in ctype:
            try:
                body = await request.json()
            except Exception:
                return _err(400, "bad json")
            slug = str((body or {}).get("slug") or "").strip()
            title = str((body or {}).get("title") or slug).strip()
            desc = str((body or {}).get("description") or "").strip()
            raw_id = (body or {}).get("id") or (body or {}).get("workshop_item_id")
            item_id = int(raw_id) if str(raw_id or "").isdigit() else None
            if body.get("archive_b64"):
                try:
                    raw = base64.b64decode(body["archive_b64"])
                    parsed_md, files = parse_uploaded_skill_archive(raw, str(body.get("filename") or ""))
                    override_md = str((body or {}).get("skill_md") or "").strip()
                    skill_md = override_md or parsed_md
                except ValueError as exc:
                    return _err(400, str(exc))
            else:
                skill_md = str((body or {}).get("skill_md") or "").strip()
                existing_sk = (
                    catalog.get_workshop_by_slug(name, "skill", slug.lower())
                    if slug
                    else (catalog.get_workshop_item(item_id) if item_id else None)
                )
                if existing_sk and (
                    existing_sk.get("username") != name or existing_sk.get("category") != "skill"
                ):
                    existing_sk = None
                if "files" in (body or {}):
                    try:
                        files = _normalize_inline_skill_files((body or {}).get("files"))
                    except ValueError as exc:
                        return _err(400, str(exc))
                else:
                    files = list(((existing_sk or {}).get("spec") or {}).get("files") or [])
                if not skill_md:
                    return _err(400, "请填写或上传技能说明文档内容")
        else:
            slug = (request.query_params.get("slug") or "").strip()
            title = (request.query_params.get("title") or slug).strip()
            desc = (request.query_params.get("description") or "").strip()
            raw_id = request.query_params.get("id")
            item_id = int(raw_id) if str(raw_id or "").isdigit() else None
            fname = request.query_params.get("filename") or ""
            raw = await request.body()
            try:
                skill_md, files = parse_uploaded_skill_archive(raw, fname)
            except ValueError as exc:
                return _err(400, str(exc))
        try:
            saved = catalog.save_workshop_item(
                name,
                category="skill",
                slug=slug,
                title=title,
                description=desc,
                spec={"skill_md": skill_md, "files": files},
                item_id=item_id,
            )
        except PermissionError as exc:
            return _err(403, str(exc))
        except ValueError as exc:
            return _err(400, str(exc))
        audit.record(name, "workshop_save", f"skill:{saved['slug']}", {"title": saved["title"]})
        return {"ok": True, "item": saved}

    async def post_workshop_mcp(request: Request):
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser":
            return _err(403, "写操作仅允许浏览器登录会话发起")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")
        transport = str(body.get("transport") or "streamable-http").strip().lower()
        if transport in ("http", "sse"):
            transport = "streamable-http"
        if transport != "streamable-http":
            return _err(400, "个人工坊仅开放受控远程 HTTP 连接器，禁止登记本地常驻子进程")
        url = str(body.get("url") or "").strip()
        allowed, reason = egress.is_url_allowed(url, _service_hosts())
        if not allowed:
            msg = str(reason or "")
            return _err(403, msg if "白名单" in msg else f"未列入出站允许白名单：{msg}")
        raw_id = body.get("id") or body.get("workshop_item_id")
        item_id = int(raw_id) if str(raw_id or "").isdigit() else None
        slug_raw = str(body.get("slug") or "")
        existing = (
            catalog.get_workshop_by_slug(name, "mcp", slug_raw.strip().lower())
            if slug_raw.strip()
            else (catalog.get_workshop_item(item_id) if item_id else None)
        )
        if existing and (existing.get("username") != name or existing.get("category") != "mcp"):
            existing = None
        prev_headers = ((existing or {}).get("spec") or {}).get("headers") or {}
        headers = body.get("headers") if isinstance(body.get("headers"), dict) else {}
        clean_headers = {}
        for k, v in headers.items():
            ck = str(k).strip()[:80]
            if not ck:
                continue
            sv = str(v)[:400]
            if sv in ("******", "") and ck in prev_headers:
                clean_headers[ck] = str(prev_headers[ck])[:400]
            elif sv != "":
                clean_headers[ck] = sv
        try:
            saved = catalog.save_workshop_item(
                name,
                category="mcp",
                slug=slug_raw,
                title=str(body.get("title") or ""),
                description=str(body.get("description") or ""),
                spec={"transport": "streamable-http", "url": url, "headers": clean_headers},
                item_id=item_id,
            )
        except PermissionError as exc:
            return _err(403, str(exc))
        except ValueError as exc:
            return _err(400, str(exc))
        audit.record(name, "mcp_add", url, {"slug": saved["slug"], "title": saved["title"]})
        out_item = _mask_workshop_item_for_browser(saved) if source == "browser" else saved
        return {"ok": True, "item": out_item}

    async def post_workshop_preset(request: Request):
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser":
            return _err(403, "写操作仅允许浏览器登录会话发起")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")
        prompt = str(body.get("systemPrompt") or body.get("prompt") or "").strip()
        if not prompt:
            return _err(400, "请填写数字员工的岗位职责说明")
        raw_id = body.get("id") or body.get("workshop_item_id")
        item_id = int(raw_id) if str(raw_id or "").isdigit() else None
        title = str(body.get("title") or "").strip()
        if not title:
            return _err(400, "请填写数字员工名称")
        try:
            resolved_slug = catalog.resolve_or_generate_slug(
                name,
                "preset",
                slug=str(body.get("slug") or ""),
                title=title,
                item_id=item_id,
            )
        except ValueError as exc:
            return _err(400, str(exc))
        avatar_char = str(body.get("avatarChar") or body.get("avatar") or title[:1] or "专")[:1]
        spec = {
            "presetId": f"custom-{resolved_slug}",
            "title": title,
            "avatar": avatar_char,
            "avatarChar": avatar_char,
            "preset": {"avatarChar": avatar_char},
            "roleTitle": str(body.get("roleTitle") or "个人自建数字员工")[:60],
            "welcomePrompt": str(body.get("welcomePrompt") or body.get("description") or "")[:300],
            "starterPrompts": [str(x)[:160] for x in (body.get("starterPrompts") or []) if str(x).strip()][:4],
            "systemPrompt": prompt[:12000],
            "skills": _parse_json_list(body.get("skills")),
            "mcps": _parse_json_list(body.get("mcps")),
            "playwright": bool(body.get("playwright")),
        }
        try:
            saved = catalog.save_workshop_item(
                name,
                category="preset",
                slug=resolved_slug,
                title=title,
                description=str(body.get("description") or "")[:400],
                spec=spec,
                item_id=item_id,
            )
        except PermissionError as exc:
            return _err(403, str(exc))
        except ValueError as exc:
            return _err(400, str(exc))
        audit.record(
            name,
            "workshop_save",
            f"preset:{saved['slug']}",
            {"title": saved["title"], "playwright": spec["playwright"]},
        )
        return {"ok": True, "item": saved}

    async def delete_my_workshop_item(item_id: int, request: Request):
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser":
            return _err(403, "写操作仅允许浏览器登录会话发起")
        try:
            removed = catalog.delete_workshop_item(item_id, owner=name)
        except PermissionError as exc:
            return _err(403, str(exc))
        if not removed:
            return _err(404, "not found")
        audit.record(name, "workshop_delete", f"{removed['category']}:{removed['slug']}", {})
        return {"ok": True, "removed": _mask_workshop_item_for_browser(removed)}

    async def post_publish_request(request: Request):
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser":
            return _err(403, "写操作仅允许浏览器登录会话发起")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")
        try:
            req_row = catalog.create_publish_request(
                name,
                workshop_item_id=int(body.get("workshop_item_id") or 0),
                target_scope=str(body.get("target_scope") or "dept"),
                target_org_ids=body.get("target_org_ids") if isinstance(body.get("target_org_ids"), list) else None,
                note=str(body.get("note") or ""),
            )
        except LookupError as exc:
            return _err(404, str(exc))
        except PermissionError as exc:
            return _err(403, str(exc))
        except ValueError as exc:
            return _err(400, str(exc))
        audit.record(
            name,
            "publish_request_submit",
            f"{req_row['category']}:{req_row['slug']}",
            {"scope": req_row["target_scope"], "request_id": req_row["id"]},
        )
        return {"ok": True, "request": _mask_pub_req_for_browser(req_row)}

    async def post_workshop_ai_draft(request: Request):
        """一句话智能生成数字员工配置（POST /api/workshop/ai-draft）：网关不可达时严格 502 Fail-Loud。"""
        name, source = identify(request)
        if not name:
            return _err(401, "login required")
        if source != "browser":
            return _err(403, "forbidden")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")
        idea = str(body.get("idea") or "").strip()[:800]
        if not idea:
            return _err(400, "请先输入一句话需求描述")

        gw = (
            gateway_url_fn()
            if callable(gateway_url_fn)
            else os.environ.get("DSH_MODEL_GATEWAY_URL", "http://127.0.0.1:1")
        ).rstrip("/")
        mkey = master_key or os.environ.get("LITELLM_MASTER_KEY", "")
        model_id = default_model_fn() if callable(default_model_fn) else "dsh-default"

        builtin_skill_catalog = [
            ("office-docx", "Word 公文与文档生成"),
            ("office-pptx", "PPT 汇报课件生成"),
            ("office-xlsx", "Excel 表格统计与公式重算"),
            *[(sk["item"], sk["title"]) for sk in BUILTIN_GENERAL_SKILLS],
        ]
        valid_skill_ids = {sid for sid, _ in builtin_skill_catalog}
        skills_desc = "\n".join(f"- {sid}: {stitle}" for sid, stitle in builtin_skill_catalog)

        sys_msg = (
            "你是企业智能办公平台的数字员工岗位配置设计专家。请根据用户的一句话办公需求，设计一位开箱即用的专属数字员工。\n"
            "你必须且只能输出一个合法的 JSON 对象（不要输出 Markdown 代码块标记或多余解释），字段严格如下：\n"
            "{\n"
            '  "title": "数字员工中文名称（4~10字，如：机房巡检周报专员）",\n'
            '  "avatarChar": "最具代表性的单个汉字（1字，如：巡）",\n'
            '  "roleTitle": "职责头衔（6~16字，如：运维管理 · 巡检核验与通报）",\n'
            '  "description": "一句话通俗职责简介（20~50字，平实易懂，不含技术黑话）",\n'
            '  "systemPrompt": "详细的岗位职责说明（分1、2、3条写明工作目标、核对规则、输出结构与严禁编造数据的边界，150~500字；语言自然专业，严禁出现底层服务器目录路径或生硬技术黑话）",\n'
            '  "skills": ["从下方候选技能ID中挑选最匹配的0~4项"],\n'
            '  "playwright": false,\n'
            '  "starterPrompts": ["具体可一键提问的日常任务示例1", "示例2", "示例3"]\n'
            "}\n"
            "判断规则：若用户需求涉及打开网页、浏览门户网站、用百度搜索政策动态或巡检网页，将 playwright 设为 true，否则设为 false。\n"
            f"候选内置技能列表（skills 数组仅允许从以下 ID 中选择）：\n{skills_desc}"
        )
        req_payload = {
            "model": model_id,
            "temperature": 0.3,
            "max_tokens": 2400,
            "messages": [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": f"需求描述：{idea}"},
            ],
        }
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                r = await client.post(
                    f"{gw}/chat/completions",
                    headers={"Authorization": f"Bearer {mkey}"},
                    json={**req_payload, "reasoning_effort": "minimal"},
                )
                if r.status_code == 400 and "reasoning_effort" in (r.text or ""):
                    r = await client.post(
                        f"{gw}/chat/completions",
                        headers={"Authorization": f"Bearer {mkey}"},
                        json=req_payload,
                    )
        except httpx.HTTPError as exc:
            err_detail = (str(exc).strip() or exc.__class__.__name__)[:120]
            return _err(502, f"模型网关连接失败，无法智能生成配置：{err_detail}")

        if r.status_code != 200:
            return _err(502, f"模型网关返回异常（HTTP {r.status_code}）：{r.text[:160]}")

        try:
            raw_content = (
                ((r.json().get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            ).strip()
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_content, flags=re.IGNORECASE | re.DOTALL).strip()
            brace_start = cleaned.find("{")
            brace_end = cleaned.rfind("}")
            if brace_start >= 0 and brace_end > brace_start:
                cleaned = cleaned[brace_start : brace_end + 1]
            parsed = json.loads(cleaned)
            if not isinstance(parsed, dict):
                raise ValueError("not a json object")
        except Exception:
            return _err(502, "模型网关返回的配置格式无法解析，请稍后重试或调整描述")

        title = str(parsed.get("title") or "").strip()[:60]
        sys_prompt = str(parsed.get("systemPrompt") or "").strip()[:8000]
        if not title or not sys_prompt:
            return _err(502, "模型网关未生成完整的数字员工名称或职责说明，请重试")
        avatar_char = str(parsed.get("avatarChar") or title[:1] or "专").strip()[:1] or "专"
        role_title = str(parsed.get("roleTitle") or "业务协作专员").strip()[:60]
        description = str(parsed.get("description") or "").strip()[:300]
        raw_skills = parsed.get("skills") if isinstance(parsed.get("skills"), list) else []
        picked_skills = []
        for sk_id in raw_skills:
            s_clean = str(sk_id or "").strip()
            if s_clean in valid_skill_ids and s_clean not in picked_skills:
                picked_skills.append(s_clean)
        raw_starters = parsed.get("starterPrompts") if isinstance(parsed.get("starterPrompts"), list) else []
        starters = [str(x).strip()[:120] for x in raw_starters if str(x or "").strip()][:3]
        pw_flag = bool(parsed.get("playwright", False))

        draft = {
            "title": title,
            "avatarChar": avatar_char,
            "roleTitle": role_title,
            "description": description,
            "systemPrompt": sys_prompt,
            "skills": picked_skills,
            "playwright": pw_flag,
            "starterPrompts": starters,
        }
        audit.record(name, "workshop_save", f"ai-draft:{title}", {"idea": idea[:120], "playwright": pw_flag})
        return {"ok": True, "draft": draft, **draft}

    # ---- 管理面：能力目录与组织授权 + 可视化新建编辑 + .tgz 上下架 ----

    async def admin_visual_save_catalog(request: Request):
        """管理员在后台可视化创建或编辑官方数字员工（preset）与官方技能（skill），无需手工打包 .tgz。"""
        actor, err = _admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")

        cat = str(body.get("category") or "preset").strip().lower()
        if cat not in ("preset", "skill"):
            return _err(400, "可视化编排仅支持官方数字员工（preset）或官方技能（skill）")

        title = str(body.get("title") or "").strip()[:120]
        if not title:
            return _err(400, "请填写名称")
        desc = str(body.get("description") or "").strip()[:600]

        raw_item = str(body.get("item") or "").strip()
        existing = None
        if raw_item:
            if not _PKG_NAME_RE.match(raw_item):
                return _err(400, "能力标识仅支持小写字母、数字、连字符与标准包名格式")
            existing = catalog.get_item(raw_item)
            item_id = raw_item
        else:
            prefix_tag = "preset" if cat == "preset" else "skill"
            slug_seed = re.sub(r"[^a-z0-9]+", "-", str(body.get("slug") or title).lower()).strip("-")[:24]
            base_id = f"{prefix_tag}-{slug_seed}" if len(slug_seed) >= 2 else f"{prefix_tag}-{secrets.token_hex(3)}"
            item_id = base_id
            while catalog.get_item(item_id):
                item_id = f"{base_id}-{secrets.token_hex(2)}"

        if existing:
            v_parts = [int(x) if x.isdigit() else 0 for x in str(existing.get("version") or "1.0.0").split(".")[:3]]
            while len(v_parts) < 3:
                v_parts.append(0)
            version = f"{v_parts[0]}.{v_parts[1]}.{v_parts[2] + 1}"
            prev_spec = existing.get("spec") or {}
        else:
            version = "1.0.0"
            prev_spec = {}

        vis_mode = str(body.get("visibility_mode") or "").strip()
        if vis_mode and vis_mode not in VISIBILITY_MODES:
            return _err(400, f"不支持的可见范围: {vis_mode}")
        resolved_vis = vis_mode or (existing["visibility_mode"] if existing else "public")
        org_ids = _parse_json_list(body.get("org_ids")) if "org_ids" in body else (existing["org_ids"] if existing else [])
        usernames = _parse_json_list(body.get("usernames")) if "usernames" in body else (existing["usernames"] if existing else [])
        def_enabled = bool(body["default_enabled"]) if "default_enabled" in body else (existing["default_enabled"] if existing else True)

        if cat == "preset":
            sys_prompt = str(body.get("systemPrompt") or body.get("prompt") or "").strip()
            if not sys_prompt:
                return _err(400, "请填写数字员工的岗位职责说明")
            avatar_char = str(body.get("avatarChar") or body.get("avatar") or title[:1] or "专").strip()[:1] or "专"
            role_title = str(body.get("roleTitle") or prev_spec.get("roleTitle") or "官方数字员工").strip()[:60]
            raw_sp = body.get("starterPrompts")
            if isinstance(raw_sp, str):
                starters = [ln.strip()[:160] for ln in raw_sp.splitlines() if ln.strip()][:4]
            elif isinstance(raw_sp, list):
                starters = [str(x).strip()[:160] for x in raw_sp if str(x or "").strip()][:4]
            else:
                starters = list(prev_spec.get("starterPrompts") or [])
            preset_id = str(prev_spec.get("presetId") or item_id.removeprefix("preset-") or item_id)
            mcps_list = _parse_json_list(body.get("mcps")) if "mcps" in body else list(prev_spec.get("mcps") or ["platform"])
            if "platform" not in mcps_list:
                mcps_list = ["platform", *mcps_list]
            spec_payload = {
                **prev_spec,
                "presetId": preset_id,
                "title": title,
                "avatar": avatar_char,
                "avatarChar": avatar_char,
                "preset": {"avatarChar": avatar_char},
                "roleTitle": role_title,
                "welcomePrompt": str(body.get("welcomePrompt") or desc or prev_spec.get("welcomePrompt") or "")[:300],
                "starterPrompts": starters,
                "systemPrompt": sys_prompt[:12000],
                "skills": _parse_json_list(body.get("skills")) if "skills" in body else list(prev_spec.get("skills") or []),
                "mcps": mcps_list,
                "playwright": bool(body["playwright"]) if "playwright" in body else bool(prev_spec.get("playwright", False)),
            }
        else:
            files: list[dict] = []
            if body.get("archive_b64"):
                try:
                    raw = base64.b64decode(body["archive_b64"])
                    parsed_md, files = parse_uploaded_skill_archive(raw, str(body.get("filename") or ""))
                    skill_md = str(body.get("skill_md") or "").strip() or parsed_md
                except ValueError as exc:
                    return _err(400, str(exc))
            else:
                skill_md = str(body.get("skill_md") or "").strip()
                if "files" in body:
                    try:
                        files = _normalize_inline_skill_files(body.get("files"))
                    except ValueError as exc:
                        return _err(400, str(exc))
                else:
                    files = list(prev_spec.get("files") or [])
            if not skill_md:
                return _err(400, "请填写技能规范正文或上传包含 SKILL.md 的 .zip 技能包")
            if not skill_md.startswith("---"):
                skill_md = f"---\nname: {item_id}\ndescription: {desc or title}\n---\n\n{skill_md}\n"
            spec_payload = {
                "version": version,
                "skill_md": skill_md,
                **({"files": files} if files else {}),
            }

        saved = catalog.upsert_item(
            actor,
            item=item_id,
            category=cat,
            kind=cat,
            title=title,
            description=desc,
            version=version,
            visibility_mode=resolved_vis,
            org_ids=org_ids,
            usernames=usernames,
            default_enabled=def_enabled,
            spec=spec_payload,
            source=existing["source"] if existing else "admin",
        )
        audit.record(
            actor,
            "plugin_publish",
            item_id,
            {"category": cat, "title": title, "visual": True, "updated": bool(existing)},
        )
        return {"ok": True, "item": saved}

    def _guardian_ctx() -> tuple[str, str]:
        g_url = (
            os.environ.get("DSH_GUARDIAN_URL")
            or os.environ.get("DSH_RUNNER_URL")
            or "http://hub:8091"
        ).rstrip("/")
        pf_tok = service_token or os.environ.get("DSH_PLATFORM_API_TOKEN", "")
        return g_url, pf_tok

    def _fetch_managed_apps_status() -> dict[str, dict]:
        g_url, pf_tok = _guardian_ctx()
        if not g_url or not pf_tok:
            return {}
        try:
            r = httpx.get(
                f"{g_url}/apps/status",
                headers={"Authorization": f"Bearer {pf_tok}"},
                timeout=2.0,
            )
            if r.status_code == 200:
                data = r.json()
                if isinstance(data, dict) and isinstance(data.get("apps"), dict):
                    apps_out = {}
                    for k, v in data["apps"].items():
                        if isinstance(v, dict):
                            apps_out[k] = {
                                **v,
                                **({"started_at": _fmt_shanghai_time(v.get("started_at"))} if v.get("started_at") else {}),
                            }
                    return apps_out
        except Exception:
            pass
        return {}

    def admin_list_catalog(request: Request):
        _, err = _admin(request)
        if err:
            return err
        cat = (request.query_params.get("category") or "").strip()
        rows = [_mask_catalog_item_for_browser(r) for r in catalog.list_all(category=cat)]
        counts = catalog.enabled_user_counts()
        has_managed = any((r.get("spec") or {}).get("managedService") for r in rows)
        rt_map = _fetch_managed_apps_status() if has_managed else {}
        for r in rows:
            r["installed_users"] = counts.get(r["item"], 0)
            r["versions"] = [{"version": r["version"], "source": {"type": "npm", "registry": _registry()}}]
            r["mine"] = False
            msvc = (r.get("spec") or {}).get("managedService")
            if msvc:
                r["managed_runtime"] = rt_map.get(msvc) or {}
        return {"items": rows}

    async def admin_managed_app_logs(service_name: str, request: Request):
        """管理员在 /ops「应用与能力中心」实时查看全栈一体包后端容器运行状态、探活延迟与最近日志。"""
        _, err = _admin(request)
        if err:
            return err
        svc = str(service_name or "").strip().lower()
        if not _MANAGED_SVC_RE.match(svc) or svc in _RESERVED_MANAGED_SVCS:
            return _err(400, f"非法或受保护的托管服务标识: {svc}")
        try:
            tail = max(20, min(int(request.query_params.get("tail", "150") or 150), 500))
        except ValueError:
            tail = 150

        g_url, pf_tok = _guardian_ctx()
        try:
            async with httpx.AsyncClient(timeout=8.0) as gcli:
                gr = await gcli.get(
                    f"{g_url}/apps/logs",
                    params={"service_name": svc, "tail": str(tail)},
                    headers={"Authorization": f"Bearer {pf_tok}"},
                )
        except httpx.HTTPError as exc:
            return _err(502, f"连接容器守护服务失败: {exc}")

        if gr.status_code == 404:
            return _err(404, f"托管容器 dsh-app-{svc} 当前不存在或已下架清理")
        if gr.status_code != 200:
            detail = gr.json().get("error") if gr.headers.get("content-type", "").startswith("application/json") else gr.text[:200]
            return _err(502, f"获取容器运行日志失败: {detail}")

        gdata = gr.json() if isinstance(gr.json(), dict) else {}
        raw_logs = scrub_secrets(str(gdata.get("logs") or ""))
        svc_row = services.get(svc)
        health_ok = None
        health_ms = None
        health_status = None
        if svc_row and svc_row.get("url"):
            import time as _time

            probe_url = svc_row["url"].rstrip("/") + (svc_row.get("healthz") or "/healthz")
            t0 = _time.monotonic()
            try:
                async with httpx.AsyncClient(timeout=3.0) as hcli:
                    hr = await hcli.get(probe_url)
                health_ms = int((_time.monotonic() - t0) * 1000)
                health_status = hr.status_code
                health_ok = hr.status_code < 500
            except httpx.HTTPError:
                health_ms = int((_time.monotonic() - t0) * 1000)
                health_ok = False

        return {
            "ok": True,
            "service_name": svc,
            "container": gdata.get("container") or f"dsh-app-{svc}",
            "status": gdata.get("status") or "running",
            "running": bool(gdata.get("running", True)),
            "started_at": _fmt_shanghai_time(gdata.get("started_at")),
            "restart_count": int(gdata.get("restart_count") or 0),
            "image": gdata.get("image") or "",
            "mem_limit_mb": gdata.get("mem_limit_mb") or 512,
            "gateway_prefix": f"/services/platform/apps/{svc}",
            "health_ok": health_ok,
            "health_ms": health_ms,
            "health_status": health_status,
            "logs": raw_logs,
        }

    async def _cleanup_managed_service(svc_name: str) -> None:
        if not svc_name:
            return
        services.revoke(svc_name)
        g_url, pf_tok = _guardian_ctx()
        try:
            async with httpx.AsyncClient(timeout=15.0) as gcli:
                await gcli.post(
                    f"{g_url}/apps/remove",
                    headers={"Authorization": f"Bearer {pf_tok}"},
                    json={"service_name": svc_name},
                )
        except Exception:
            pass

    async def admin_publish_tgz(request: Request):
        """上传 .tgz 上架至能力目录（跨仓标准接线 POST /api/admin/catalog）：
        - 若 package.json 含 dsh.appKind == 'business-app' 或 kind == 'plugin'，自动归入 category='app'（业务应用），
          首次上架默认 default_enabled=True, visibility_mode='orgs', org_ids=[]（升级版本时保留已配置的组织 ACL）；
        - 支持含 package/service/ 的全栈一体包自动起容器、健康探测与平滑版本升级。
        """
        actor, err = _admin(request)
        if err:
            return err
        data = await request.body()
        if not data or len(data) > _TGZ_MAX:
            return _err(400, "bad size")
        try:
            manifest = extract_tgz_manifest(data)
            pkg = manifest["name"]
            version = manifest["version"]
        except Exception:
            return _err(400, "bad tarball")
        if not isinstance(pkg, str) or not _PKG_NAME_RE.match(pkg):
            return _err(400, "bad name")
        dsh = manifest.get("dsh") if isinstance(manifest.get("dsh"), dict) else {}
        kind = str(dsh.get("kind") or "plugin")
        if kind not in KINDS:
            return _err(400, "dsh.kind must be one of " + "/".join(KINDS))

        existing_cat = catalog.get_item(pkg)
        q_cat = (request.query_params.get("category") or "").strip().lower()
        if dsh.get("appKind") == "business-app":
            category = "app"
        elif kind == "plugin" and (
            q_cat == "plugin"
            or dsh.get("category") == "plugin"
            or (existing_cat and existing_cat.get("category") == "plugin")
        ):
            category = "plugin"
        elif kind == "plugin":
            category = "app"
        else:
            category = kind

        try:
            frontend_data, service_tar, be_cfg = split_tgz_frontend_and_service(data, pkg, dsh)
        except ValueError as exc:
            return _err(400, str(exc))

        managed_svc_name = ""
        if service_tar is not None:
            managed_svc_name = be_cfg["service_name"]
            be_port = be_cfg["port"]
            be_healthz = be_cfg["healthz"]
            target_url = f"http://dsh-app-{managed_svc_name}:{be_port}"
            mkt_pre = dsh.get("market") if isinstance(dsh.get("market"), dict) else {}
            svc_title = str(mkt_pre.get("title") or dsh.get("title") or pkg).strip()

            existing_svc = services.get(managed_svc_name)
            if existing_svc and existing_svc.get("url") != target_url:
                services.revoke(managed_svc_name)
                existing_svc = None
            if not existing_svc:
                existing_svc = services.register(
                    actor,
                    managed_svc_name,
                    target_url,
                    healthz=be_healthz,
                    title=svc_title,
                )
            svc_tok = existing_svc["token"]

            llm_vkey = ""
            gw_base = (gateway_url_fn() if callable(gateway_url_fn) else os.environ.get("DSH_MODEL_GATEWAY_URL", "")).rstrip("/")
            if gw_base and master_key:
                try:
                    async with httpx.AsyncClient(timeout=8.0) as kcli:
                        kr = await kcli.post(
                            f"{gw_base.removesuffix('/v1')}/key/generate",
                            headers={"Authorization": f"Bearer {master_key}"},
                            json={"key_alias": f"dsh-app-{managed_svc_name}", "metadata": {"app": managed_svc_name}},
                        )
                        if kr.status_code == 200:
                            llm_vkey = str(kr.json().get("key") or "")
                except Exception:
                    pass

            guardian_url, pf_tok = _guardian_ctx()
            dep_env = {
                "DSH_PLATFORM_URL": "http://platform:8000",
                "DSH_SERVICE_TOKEN": svc_tok,
                "DSH_DEFAULT_MODEL": (default_model_fn() if callable(default_model_fn) else "dsh-default"),
                **({"DSH_LLM_BASE_URL": f"{gw_base.removesuffix('/v1')}/v1"} if gw_base else {}),
                **({"DSH_LLM_API_KEY": llm_vkey} if llm_vkey else {}),
            }
            try:
                async with httpx.AsyncClient(timeout=90.0) as gcli:
                    gr = await gcli.post(
                        f"{guardian_url}/apps/deploy",
                        headers={"Authorization": f"Bearer {pf_tok}"},
                        json={
                            "service_name": managed_svc_name,
                            "version": version,
                            "port": be_port,
                            "service_tar_b64": base64.b64encode(service_tar).decode("ascii"),
                            "env": dep_env,
                        },
                    )
                if gr.status_code != 200:
                    err_detail = (gr.json().get("error") if gr.headers.get("content-type", "").startswith("application/json") else gr.text[:240])
                    if not existing_cat:
                        services.revoke(managed_svc_name)
                    return _err(502, f"部署全栈应用后端容器失败: {err_detail}")
            except httpx.HTTPError as exc:
                if not existing_cat:
                    services.revoke(managed_svc_name)
                return _err(502, f"连接容器编排守护服务失败: {exc}")

            healthy = False
            probe_url = f"{target_url}{be_healthz}"
            async with httpx.AsyncClient(timeout=3.0) as hcli:
                for _ in range(40):
                    try:
                        hr = await hcli.get(probe_url)
                        if hr.status_code == 200:
                            healthy = True
                            break
                    except httpx.HTTPError:
                        pass
                    await asyncio.sleep(0.5)
            if not healthy:
                logs_tail = ""
                try:
                    async with httpx.AsyncClient(timeout=6.0) as gcli:
                        lr = await gcli.get(
                            f"{guardian_url}/apps/logs",
                            params={"service_name": managed_svc_name},
                            headers={"Authorization": f"Bearer {pf_tok}"},
                        )
                        if lr.status_code == 200:
                            logs_tail = str(lr.json().get("logs") or "")[-300:]
                except Exception:
                    pass
                await _cleanup_managed_service(managed_svc_name)
                return _err(502, f"一体包后端服务 {probe_url} 启动自检超时。日志摘要: {logs_tail or '无输出'}")

            if kind == "mcp":
                mcp_obj = dict(dsh.get("mcp") or {})
                mcp_obj.setdefault("transport", "streamable-http")
                if not mcp_obj.get("url"):
                    mcp_obj["url"] = f"{target_url}/mcp"
                dsh = {**dsh, "mcp": mcp_obj}

        if kind == "mcp":
            entry = dsh.get("mcp") or {}
            if entry.get("transport") not in ("stdio", "streamable-http"):
                if managed_svc_name and not existing_cat:
                    await _cleanup_managed_service(managed_svc_name)
                return _err(
                    400,
                    "dsh.mcp.transport 必填且只能是 stdio / streamable-http",
                )
            urls = [u for u in _mcp_urls(entry) if u.startswith(("http://", "https://"))]
            dead = []
            for u in urls[:5]:
                try:
                    probe = httpx.get(u, timeout=6)
                    if probe.status_code >= 500:
                        dead.append(u)
                except httpx.HTTPError:
                    dead.append(u)
            if dead:
                if managed_svc_name and not existing_cat:
                    await _cleanup_managed_service(managed_svc_name)
                return _err(400, "MCP 服务地址不可达: " + "、".join(dead))

        reg = _registry()
        ok, status_msg = publish_tgz_to_registry(frontend_data, manifest, reg)
        if not ok:
            if managed_svc_name and not existing_cat:
                await _cleanup_managed_service(managed_svc_name)
            code = 409 if "已在源上且内容不同" in status_msg else 502
            return _err(code, status_msg)

        mkt = dsh.get("market") if isinstance(dsh.get("market"), dict) else {}
        title = str(mkt.get("title") or dsh.get("title") or pkg).strip()
        desc = str(mkt.get("description") or manifest.get("description") or "").strip()

        q_vis = request.query_params.get("visibility_mode")
        q_orgs = request.query_params.get("org_ids")
        q_def = request.query_params.get("default_enabled")
        spec_payload = {
            "version": version,
            "registry": reg,
            **({"mcp": dsh.get("mcp")} if kind == "mcp" and dsh.get("mcp") else {}),
            **({"preset": dsh.get("preset")} if kind == "preset" and dsh.get("preset") else {}),
            **({"appKind": dsh.get("appKind")} if dsh.get("appKind") else {}),
            **({"market": mkt} if mkt else {}),
            **(
                {
                    "managedService": managed_svc_name,
                    "managedGatewayPrefix": f"/services/platform/apps/{managed_svc_name}",
                }
                if managed_svc_name
                else {}
            ),
        }
        saved = catalog.upsert_item(
            actor,
            item=pkg,
            category=category,
            kind=kind,
            title=title,
            description=desc,
            version=version,
            visibility_mode=q_vis if q_vis in VISIBILITY_MODES else None,
            org_ids=q_orgs.split(",") if q_orgs is not None else None,
            default_enabled=(q_def.lower() in ("1", "true", "yes")) if q_def is not None else None,
            spec=spec_payload,
            source="admin",
        )
        audit.record(
            actor,
            "plugin_publish",
            f"{pkg}@{version}",
            {"kind": kind, "category": category, "bytes": len(data)},
        )
        return {
            "ok": True,
            "name": pkg,
            "version": version,
            "kind": kind,
            "category": category,
            "item": _mask_catalog_item_for_browser(saved),
        }

    async def admin_patch_catalog(item: str, request: Request):
        actor, err = _admin(request)
        if err:
            return err
        item = urllib.parse.unquote(item).strip()
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")
        try:
            updated = catalog.update_acl(
                item,
                visibility_mode=body.get("visibility_mode"),
                org_ids=body.get("org_ids") if "org_ids" in body else None,
                usernames=body.get("usernames") if "usernames" in body else None,
                default_enabled=body.get("default_enabled") if "default_enabled" in body else None,
                title=body.get("title"),
                description=body.get("description"),
            )
        except ValueError as exc:
            return _err(400, str(exc))
        if not updated:
            return _err(404, "not found")
        audit.record(
            actor,
            "catalog_acl_update",
            item,
            {
                "visibility_mode": updated["visibility_mode"],
                "default_enabled": updated["default_enabled"],
                "org_count": len(updated["org_ids"]),
            },
        )
        return {"ok": True, "item": _mask_catalog_item_for_browser(updated)}

    async def admin_unpublish_catalog(name_arg: str, request: Request):
        actor, err = _admin(request)
        if err:
            return err
        name_arg = urllib.parse.unquote(name_arg).strip()
        if not _PKG_NAME_RE.match(name_arg):
            return _err(400, "bad name")
        cur = catalog.get_item(name_arg)
        if cur and cur["source"] == "builtin":
            return _err(400, "平台内置官方能力不可下架删除，可通过取消「默认启用」或调整可见范围管控")
        reg = _registry()
        quoted = urllib.parse.quote(name_arg, safe="@/")
        doc_found = False
        try:
            doc = httpx.get(f"{reg}/{quoted}", timeout=10)
            if doc.status_code == 200:
                doc_found = True
                rev = doc.json().get("_rev")
                auth_hdrs = verdaccio_auth_headers(reg)
                dr = _httpx_request_compat("DELETE", f"{reg}/{quoted}/-rev/{rev}", headers=auth_hdrs, timeout=30)
                if dr.status_code in (401, 403):
                    auth_hdrs = verdaccio_auth_headers(reg, force_refresh=True)
                    _httpx_request_compat("DELETE", f"{reg}/{quoted}/-rev/{rev}", headers=auth_hdrs, timeout=30)
        except httpx.HTTPError:
            pass
        if not cur and not doc_found:
            return _err(404, "not found")
        removed = catalog.remove_item(name_arg)
        managed_svc = ((removed or cur or {}).get("spec") or {}).get("managedService")
        if managed_svc:
            await _cleanup_managed_service(managed_svc)
        kind = removed["kind"] if removed else "plugin"
        audit.record(actor, "plugin_unpublish", name_arg, {"kind": kind, **({"managed_service": managed_svc} if managed_svc else {})})
        return {"ok": True}

    async def proxy_managed_app(service_name: str, subpath: str, request: Request):
        uname, source = identify(request)
        if not uname or source not in ("browser", "instance"):
            return _err(401, "login required")
        if source != "browser" and request.method.upper() not in ("GET", "HEAD", "OPTIONS"):
            return _err(403, "写操作仅允许浏览器登录会话发起")

        clean_svc = str(service_name or "").strip().lower()
        svc_row = services.get(clean_svc)
        if not svc_row:
            return _err(404, f"业务应用服务 {clean_svc} 未注册")

        app_row = None
        for row in catalog.list_all(category="app"):
            sp = row.get("spec") or {}
            if sp.get("managedService") == clean_svc or row["item"] == f"dsh-web-{clean_svc}":
                app_row = row
                break
        if app_row is None:
            return _err(404, f"业务应用 {clean_svc} 未在能力目录上架")
        ancestors = user_ancestor_orgs(catalog.engine, uname)
        if not catalog.is_authorized(app_row, uname, ancestors):
            return _err(403, "当前账号所属部门无权访问该业务应用")

        upstream_base = svc_row["url"].rstrip("/")
        rel_path = subpath.lstrip("/")
        qs = request.url.query
        target_url = f"{upstream_base}/{rel_path}" + (f"?{qs}" if qs else "")

        _hop_headers = {
            "host", "cookie", "authorization", "content-length", "connection",
            "keep-alive", "transfer-encoding", "upgrade",
            "x-forwarded-user", "x-remote-user", "x-authenticated-user",
        }
        fwd_headers = {}
        for k, v in request.headers.items():
            kl = k.lower()
            if kl in _hop_headers or kl.startswith("x-dsh-"):
                continue
            fwd_headers[k] = v
        fwd_headers["X-DSH-User"] = uname
        fwd_headers["X-DSH-Source"] = source
        fwd_headers["X-DSH-Is-Admin"] = "1" if (source == "browser" and "platform-admin" in roles_of(uname)) else "0"

        req_body = await request.body()
        try:
            async with httpx.AsyncClient(timeout=30.0) as pcli:
                up_resp = await pcli.request(
                    request.method,
                    target_url,
                    headers=fwd_headers,
                    content=req_body,
                )
        except httpx.HTTPError as exc:
            return _err(502, f"业务应用后端暂不可达: {exc}")

        resp_headers = {}
        for k, v in up_resp.headers.items():
            if k.lower() in ("content-encoding", "transfer-encoding", "content-length", "connection"):
                continue
            resp_headers[k] = v
        return Response(content=up_resp.content, status_code=up_resp.status_code, headers=resp_headers)

    async def proxy_managed_app_root(service_name: str, request: Request):
        return await proxy_managed_app(service_name, "", request)

    # ---- 管理面：上架审核队列与全员自建能力巡检封禁 ----

    def admin_list_publish_requests(request: Request):
        _, err = _admin(request)
        if err:
            return err
        st = (request.query_params.get("status") or "").strip()
        reqs = [_mask_pub_req_for_browser(r) for r in catalog.list_publish_requests(status=st)]
        snap = directory_snapshot(catalog.engine)
        umap = {u["username"]: u for u in snap.get("users") or []}
        for r in reqs:
            u = umap.get(r["username"]) or {}
            r["real_name"] = u.get("real_name") or r["username"]
            r["dept_path"] = u.get("dept_path") or ""
        return {"requests": reqs}

    async def admin_approve_publish_request(req_id: int, request: Request):
        actor, err = _admin(request)
        if err:
            return err
        req_row = catalog.get_publish_request(req_id)
        if not req_row:
            return _err(404, "审核单不存在")
        if req_row["status"] != "pending":
            return _err(409, f"该审核单已处理（{req_row['status']}）")
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}

        vis_mode = body.get("visibility_mode")
        org_ids = body.get("org_ids")
        if not vis_mode:
            if req_row["target_org_ids"]:
                vis_mode = "orgs"
                org_ids = req_row["target_org_ids"]
            elif org_ids:
                vis_mode = "orgs"
            else:
                return _err(400, "无法自动识别申请人所属组织，请显式指定授权组织范围")

        # 若为远程 MCP，再次复核出站白名单合规性
        if req_row["category"] == "mcp":
            url = str((req_row.get("payload") or {}).get("url") or "")
            allowed, reason = egress.is_url_allowed(url, _service_hosts())
            if not allowed:
                return _err(400, f"出站合规拦截：{reason}")

        pkg_name = f"@workshop/{req_row['category']}-{req_row['username']}-{req_row['slug']}".lower()
        existing = catalog.get_item(pkg_name)
        if existing:
            parts = [int(x) if x.isdigit() else 0 for x in existing["version"].split(".")[:3]]
            while len(parts) < 3:
                parts.append(0)
            version = f"{parts[0]}.{parts[1]}.{parts[2] + 1}"
        else:
            version = "1.0.0"

        tgz_bytes = build_workshop_tgz(pkg_name, version, req_row)
        manifest = extract_tgz_manifest(tgz_bytes)
        reg = _registry()
        ok, pub_msg = publish_tgz_to_registry(tgz_bytes, manifest, reg)
        if not ok:
            return _err(502, pub_msg)

        dsh = manifest.get("dsh") or {}
        try:
            updated_req = catalog.mark_publish_request(
                req_id,
                status="approved",
                reviewer=actor,
                review_note=str(body.get("review_note") or "审核通过"),
                published_item=pkg_name,
            )
        except ValueError as exc:
            return _err(409, str(exc))

        saved_cat = catalog.upsert_item(
            actor,
            item=pkg_name,
            category=req_row["category"],
            kind=req_row["category"],
            title=req_row["title"],
            description=req_row["description"],
            version=version,
            visibility_mode=vis_mode,
            org_ids=org_ids,
            default_enabled=bool(body.get("default_enabled", False)),
            spec={
                "version": version,
                "registry": reg,
                "author": req_row["username"],
                **({"mcp": dsh.get("mcp")} if dsh.get("mcp") else {}),
                **({"preset": dsh.get("preset")} if dsh.get("preset") else {}),
                **({"skill_md": (req_row.get("payload") or {}).get("skill_md")} if req_row["category"] == "skill" else {}),
            },
            source="workshop",
        )
        audit.record(
            actor,
            "publish_request_approve",
            pkg_name,
            {"request_id": req_id, "submitter": req_row["username"], "visibility": vis_mode},
        )
        return {"ok": True, "request": _mask_pub_req_for_browser(updated_req), "catalog_item": saved_cat}

    async def admin_reject_publish_request(req_id: int, request: Request):
        actor, err = _admin(request)
        if err:
            return err
        req_row = catalog.get_publish_request(req_id)
        if not req_row:
            return _err(404, "审核单不存在")
        if req_row["status"] != "pending":
            return _err(409, f"该审核单已处理（{req_row['status']}）")
        try:
            body = await request.json()
        except Exception:
            body = {}
        note = str((body or {}).get("review_note") or (body or {}).get("reason") or "未通过安全与规范审查")
        try:
            updated = catalog.mark_publish_request(
                req_id, status="rejected", reviewer=actor, review_note=note
            )
        except ValueError as exc:
            return _err(409, str(exc))
        audit.record(
            actor,
            "publish_request_reject",
            f"{req_row['category']}:{req_row['slug']}",
            {"request_id": req_id, "submitter": req_row["username"], "reason": note[:120]},
        )
        return {"ok": True, "request": _mask_pub_req_for_browser(updated)}

    def admin_list_workshop_items(request: Request):
        _, err = _admin(request)
        if err:
            return err
        u = (request.query_params.get("username") or "").strip()
        cat = (request.query_params.get("category") or "").strip()
        st = (request.query_params.get("status") or "").strip()
        items = [_mask_workshop_item_for_browser(x) for x in catalog.list_workshop_items(username=u, category=cat, status=st)]
        snap = directory_snapshot(catalog.engine)
        umap = {usr["username"]: usr for usr in snap.get("users") or []}
        for it in items:
            usr = umap.get(it["username"]) or {}
            it["real_name"] = usr.get("real_name") or it["username"]
            it["dept_path"] = usr.get("dept_path") or ""
        return {"items": items}

    async def admin_ban_workshop_item(item_id: int, request: Request):
        actor, err = _admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            body = {}
        reason = str((body or {}).get("reason") or "管理员合规巡检封禁")
        updated = catalog.set_workshop_ban(item_id, True, reason)
        if not updated:
            return _err(404, "not found")
        audit.record(
            actor,
            "workshop_ban",
            f"{updated['username']}:{updated['category']}:{updated['slug']}",
            {"reason": reason[:160]},
        )
        return {"ok": True, "item": _mask_workshop_item_for_browser(updated)}

    async def admin_unban_workshop_item(item_id: int, request: Request):
        actor, err = _admin(request)
        if err:
            return err
        updated = catalog.set_workshop_ban(item_id, False, "")
        if not updated:
            return _err(404, "not found")
        audit.record(
            actor,
            "workshop_unban",
            f"{updated['username']}:{updated['category']}:{updated['slug']}",
            {},
        )
        return {"ok": True, "item": _mask_workshop_item_for_browser(updated)}

    # ---- plugin-index.json（供已认证会话或服务令牌读取已授权项） ----
    def plugin_index_v2(request: Request):
        reg = _registry()
        name, _src = identify(request)
        is_svc = _is_service_token(request)
        if not name and not is_svc:
            return _err(401, "authentication required")
        if name:
            rows = catalog.list_authorized_for_user(name, include_apps=False)
            if _src == "browser":
                rows = [_mask_catalog_item_for_browser(r) for r in rows]
        else:
            rows = [r for r in catalog.list_all() if r["visibility_mode"] == "public" and r["category"] != "app"]
        enabled_set = {r["item"] for r in rows if r.get("enabled")}
        documents = []
        synthetic = []
        for r in rows:
            if r["source"] == "builtin" or r["kind"] == "preset" or (r["kind"] == "skill" and not (r.get("spec") or {}).get("registry")):
                synthetic.append(
                    {
                        "name": r["item"],
                        "title": r["title"],
                        "description": r["description"],
                        "kind": r["kind"],
                        "category": r["category"],
                        "default_enabled": r["default_enabled"],
                        "mine": r["item"] in enabled_set,
                        "spec": r["spec"],
                        "versions": [
                            {
                                "version": r["version"],
                                "publishTimestamp": 0,
                                "source": {
                                    "type": "npm" if r["kind"] == "plugin" else "builtin",
                                    "registry": reg,
                                },
                            }
                        ],
                    }
                )
                continue
            try:
                detail = httpx.get(f"{reg}/{urllib.parse.quote(r['item'], safe='@/')}", timeout=5)
                if detail.status_code == 200:
                    documents.append(detail.json())
                    continue
            except httpx.HTTPError:
                pass
            synthetic.append(
                {
                    "name": r["item"],
                    "title": r["title"],
                    "description": r["description"],
                    "kind": r["kind"],
                    "category": r["category"],
                    "default_enabled": r["default_enabled"],
                    "mine": r["item"] in enabled_set,
                    "spec": r["spec"],
                    "versions": [
                        {
                            "version": r["version"],
                            "publishTimestamp": 0,
                            "source": {"type": "npm", "registry": reg},
                        }
                    ],
                }
            )
        index = build_market_index(documents, reg)
        row_map = {r["item"]: r for r in rows}
        for p in index.get("plugins") or []:
            meta = row_map.get(p.get("name") or "") or {}
            p["mine"] = p.get("name") in enabled_set
            p["category"] = meta.get("category") or p.get("kind")
            p["default_enabled"] = bool(meta.get("default_enabled"))
        index["plugins"] = synthetic + (index.get("plugins") or [])
        return index

    app.add_api_route(prefix + "/plugin-index.json", plugin_index_v2, methods=["GET"])
    app.add_api_route(prefix + "/api/instance/market", instance_market, methods=["GET"])

    app.add_api_route(prefix + "/api/catalog", user_catalog, methods=["GET"])
    app.add_api_route(prefix + "/api/catalog/toggle", toggle_catalog_item, methods=["POST"])

    app.add_api_route(prefix + "/api/workshop/items", get_my_workshop, methods=["GET"])
    app.add_api_route(prefix + "/api/workshop/skills", post_workshop_skill, methods=["POST"])
    app.add_api_route(prefix + "/api/workshop/mcps", post_workshop_mcp, methods=["POST"])
    app.add_api_route(prefix + "/api/workshop/presets", post_workshop_preset, methods=["POST"])
    app.add_api_route(prefix + "/api/workshop/ai-draft", post_workshop_ai_draft, methods=["POST"])
    app.add_api_route(prefix + "/api/workshop/items/{item_id}", delete_my_workshop_item, methods=["DELETE"])
    app.add_api_route(prefix + "/api/workshop/publish-requests", post_publish_request, methods=["POST"])

    app.add_api_route(prefix + "/api/admin/catalog", admin_list_catalog, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/catalog", admin_publish_tgz, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/catalog/visual", admin_visual_save_catalog, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/apps/{service_name}/logs", admin_managed_app_logs, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/catalog/{item:path}", admin_patch_catalog, methods=["PATCH"])
    app.add_api_route(prefix + "/api/admin/catalog/{name_arg:path}", admin_unpublish_catalog, methods=["DELETE"])

    app.add_api_route(prefix + "/api/admin/publish-requests", admin_list_publish_requests, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/publish-requests/{req_id}/approve", admin_approve_publish_request, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/publish-requests/{req_id}/reject", admin_reject_publish_request, methods=["POST"])

    app.add_api_route(prefix + "/api/admin/workshop-items", admin_list_workshop_items, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/workshop-items/{item_id}/ban", admin_ban_workshop_item, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/workshop-items/{item_id}/unban", admin_unban_workshop_item, methods=["POST"])

    _PROXY_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    app.add_api_route(prefix + "/apps/{service_name}", proxy_managed_app_root, methods=_PROXY_METHODS)
    app.add_api_route(prefix + "/apps/{service_name}/{subpath:path}", proxy_managed_app, methods=_PROXY_METHODS)
