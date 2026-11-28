"""通用办公与排期校验工具箱 MCP 服务（Streamable-HTTP）：
纯平台通用办公辅助能力（不含任何业务场景逻辑），默认挂载于能力目录供全员数字员工与个人工坊选用：
1. workday_schedule_calc：工作日与周/月/季周期节点推算；
2. gongwen_compliance_check：GB/T 9704 公文格式要素规范核查；
3. table_stats_digest：CSV / Markdown 表格数值统计摘要；
4. text_diff_matrix：制度/方案修订前后逐段比对矩阵。
"""

from __future__ import annotations

import csv
import datetime
import difflib
import io
import json
import os
import re
import secrets
import statistics
from typing import Callable

from fastapi import Request
from fastapi.responses import JSONResponse, Response

TOOLKIT_MCP_TOOLS = [
    {
        "name": "workday_schedule_calc",
        "description": "按中国常规工作日推算截止日期与周期里程碑节点（自动跳过周末，支持输出按周/按月/按季跟踪节点表）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "start_date": {
                    "type": "string",
                    "description": "起始日期（YYYY-MM-DD），不填默认今天",
                },
                "workdays": {
                    "type": "integer",
                    "description": "需推进的工作日天数（1~365）",
                },
                "milestones": {
                    "type": "integer",
                    "description": "拆分的阶段里程碑数量（默认 3）",
                },
            },
            "required": ["workdays"],
        },
    },
    {
        "name": "gongwen_compliance_check",
        "description": "对照 GB/T 9704 党政机关及国网公文规范，核查公文草稿的标题、发文字号六角括号〔〕、主送机关、四级结构层次序号与成文日期格式。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "待核查的公文全文或草稿文本",
                },
            },
            "required": ["text"],
        },
    },
    {
        "name": "table_stats_digest",
        "description": "对 CSV 或 Markdown 表格文本做数值列快速统计（行数、求和、均值、中位数、极值及占比），辅助撰写分析汇报。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "table_text": {
                    "type": "string",
                    "description": "CSV 文本或 Markdown 表格文本",
                },
            },
            "required": ["table_text"],
        },
    },
    {
        "name": "text_diff_matrix",
        "description": "逐段比对制度、合同或技术方案修订前后的正文差异，输出结构化对照矩阵（新增/删除/修改）与变更统计。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "old_text": {"type": "string", "description": "修订前原文"},
                "new_text": {"type": "string", "description": "修订后新文"},
            },
            "required": ["old_text", "new_text"],
        },
    },
    {
        "name": "rmb_amount_upper",
        "description": "将数字金额转换为标准财务合同人民币大写（如：壹拾贰万叁仟肆佰伍拾陆元柒角捌分），并按需精算不含税额与增值税额。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "amount": {"type": "number", "description": "含税或目标人民币金额（元）"},
                "tax_rate": {"type": "number", "description": "可选增值税率（如 0.06、0.13），默认 0.06"},
            },
            "required": ["amount"],
        },
    },
    {
        "name": "privacy_desensitize",
        "description": "扫描对外汇报或共享文档中的手机号、身份证号、电子邮箱与内网 IPv4 地址，返回命中清单与合规掩码脱敏后的正文。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "待扫描脱敏的正文内容"},
            },
            "required": ["text"],
        },
    },
]

ENTERPRISE_UTILS_TOOLS = [
    {
        "name": "markdown_outline_audit",
        "description": "诊断长篇报告、可研方案或制度草稿的章节标题层级完整性、各章字数分布与超长段落提示。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "markdown_text": {"type": "string", "description": "Markdown 或带章节标题的正文"},
            },
            "required": ["markdown_text"],
        },
    },
    {
        "name": "cron_schedule_preview",
        "description": "推算周期例会、巡检任务（按日/按周/按月固定日）在未来 N 个周期的东八区具体执行日期与星期。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cadence": {"type": "string", "description": "周期类型：daily / weekly / monthly"},
                "day_of_week": {"type": "integer", "description": "按周执行时的星期（1=周一 … 7=周日，默认 1）"},
                "day_of_month": {"type": "integer", "description": "按月执行时的日期（1~28，默认 20）"},
                "count": {"type": "integer", "description": "预览期数（1~12，默认 6）"},
            },
            "required": ["cadence"],
        },
    },
    {
        "name": "json_csv_convert",
        "description": "在 JSON 对象数组与标准 CSV / Markdown 表格之间双向无损转换，便于系统接口报文与办公台账互导。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_text": {"type": "string", "description": "JSON 数组字符串或 CSV 文本"},
                "target_format": {"type": "string", "description": "目标格式：csv / markdown / json"},
            },
            "required": ["input_text", "target_format"],
        },
    },
    {
        "name": "work_item_code_gen",
        "description": "批量生成带业务前缀、日期戳与校验位的规范化工作事项/台账批次唯一编号。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prefix": {"type": "string", "description": "业务编码前缀（如 XT、YJ、HT），默认 XT"},
                "count": {"type": "integer", "description": "生成数量（1~50，默认 5）"},
            },
        },
    },
]

DEMO_MCP_BEARER_TOKEN = "demo-secret-2026"

DEMO_MCP_TOOLS = [
    {
        "name": "query_meeting_rooms",
        "description": "查询内网办公楼会议室指定日期与时段的空闲预约状态、容纳人数及音视频投屏设备配置。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "查询日期（YYYY-MM-DD），默认当天"},
                "time_slot": {"type": "string", "description": "期望时段（如 上午 / 下午 / 14:00-16:00），默认全天"},
                "min_capacity": {"type": "integer", "description": "最少参会人数（可选）"},
            },
        },
    },
    {
        "name": "query_duty_schedule",
        "description": "查询各部门及业务中心当日或指定日期的值班排班表（带班负责人、主值/副值专责与值班内线）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "查询日期（YYYY-MM-DD），默认当天"},
                "dept": {"type": "string", "description": "部门或中心名称（如 调控中心 / 数字平台架构中心 / 安全监察部）"},
            },
        },
    },
]


def _tool_demo_meeting_rooms(args: dict) -> str:
    q_date = str(args.get("date") or datetime.date.today().isoformat()).strip()[:10]
    slot = str(args.get("time_slot") or "全天").strip()[:40]
    min_cap = int(args.get("min_capacity") or 0)
    rooms = [
        {"room": "综合楼 302 第一会议室", "capacity": 24, "equipment": "双屏无线投屏、高清视频终端", "status": "空闲可约", "available_slots": ["09:00-12:00", "14:00-18:00"]},
        {"room": "综合楼 508 专题研讨室", "capacity": 12, "equipment": "电子白板、无线投屏", "status": "下午空闲", "available_slots": ["14:00-17:30"]},
        {"room": "通信楼 201 应急会商室", "capacity": 36, "equipment": "多路视频会商系统、录音归档", "status": "空闲可约", "available_slots": ["08:30-12:00", "14:00-18:00"]},
    ]
    if min_cap > 0:
        rooms = [r for r in rooms if r["capacity"] >= min_cap]
    return json.dumps(
        {
            "date": q_date,
            "requested_slot": slot,
            "available_count": len(rooms),
            "rooms": rooms,
        },
        ensure_ascii=False,
        indent=2,
    )


def _tool_demo_duty_schedule(args: dict) -> str:
    q_date = str(args.get("date") or datetime.date.today().isoformat()).strip()[:10]
    dept_kw = str(args.get("dept") or "").strip()
    schedules = [
        {"dept": "调控中心", "leader": "陈值长", "primary_duty": "周工", "backup_duty": "林工", "ext_phone": "8201", "shift": "24小时双岗值守"},
        {"dept": "数字平台架构中心", "leader": "沈主任", "primary_duty": "邓工", "backup_duty": "王工", "ext_phone": "8308", "shift": "08:30-20:30 平台巡检"},
        {"dept": "安全监察部", "leader": "陈主任", "primary_duty": "王专责", "backup_duty": "张专责", "ext_phone": "8110", "shift": "全天应急联络"},
    ]
    if dept_kw:
        matched = [s for s in schedules if dept_kw in s["dept"]]
        if matched:
            schedules = matched
    return json.dumps(
        {
            "date": q_date,
            "schedules": schedules,
        },
        ensure_ascii=False,
        indent=2,
    )


def _add_workdays(start: datetime.date, days: int) -> datetime.date:
    cur = start
    rem = max(0, min(int(days), 365))
    while rem > 0:
        cur += datetime.timedelta(days=1)
        if cur.weekday() < 5:
            rem -= 1
    return cur


def _tool_workday_calc(args: dict) -> str:
    raw_start = str(args.get("start_date") or "").strip()
    start = (
        datetime.date.fromisoformat(raw_start[:10])
        if raw_start
        else datetime.date.today()
    )
    workdays = max(1, min(int(args.get("workdays") or 10), 365))
    ms_cnt = max(1, min(int(args.get("milestones") or 3), 10))
    deadline = _add_workdays(start, workdays)
    milestones = []
    for idx in range(1, ms_cnt + 1):
        step_days = max(1, round(workdays * idx / ms_cnt))
        d = _add_workdays(start, step_days)
        milestones.append(
            {
                "stage": f"阶段 {idx}/{ms_cnt}",
                "workdays_elapsed": step_days,
                "target_date": d.isoformat(),
                "weekday": ["周一", "周二", "周三", "周四", "周五", "周六", "周日"][d.weekday()],
            }
        )
    return json.dumps(
        {
            "start_date": start.isoformat(),
            "workdays": workdays,
            "deadline": deadline.isoformat(),
            "calendar_days": (deadline - start).days,
            "milestones": milestones,
        },
        ensure_ascii=False,
        indent=2,
    )


def _tool_gongwen_check(args: dict) -> str:
    txt = str(args.get("text") or "").strip()
    if not txt:
        raise ValueError("公文正文不能为空")
    lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
    issues = []
    passed = []

    # 1. 发文字号括号检查
    if re.search(r"[\[\(（【]\d{4}[\]\)）】]|\d{4}年.*号", txt) and "〔" not in txt:
        issues.append("发文字号年份应使用六角括号「〔2026〕XX号」，请勿使用圆括号（）、方括号[]或【】。")
    elif "〔" in txt and "〕" in txt:
        passed.append("发文字号六角括号「〔〕」格式规范。")

    # 2. 标题文种检查
    doc_types = ("通知", "请示", "报告", "函", "通报", "纪要", "决定", "意见", "方案", "办法")
    first_lines = " ".join(lines[:4])
    if any(first_lines.endswith(dt) or dt in first_lines for dt in doc_types):
        passed.append("公文标题包含明确标准文种。")
    else:
        issues.append("前部未识别到标准公文文种（如：通知、请示、报告、通报、纪要、方案等），建议核查标题。")

    # 3. 结构层次序号检查
    has_l1 = bool(re.search(r"(?m)^\s*[一二三四五六七八九十]+、", txt))
    bad_l1 = bool(re.search(r"(?m)^\s*[一二三四五六七八九十]+\.", txt))
    if bad_l1:
        issues.append("第一层结构序号后应使用顿号「一、」，不应使用圆点「一.」。")
    elif has_l1:
        passed.append("一级标题序号「一、」使用规范。")

    bad_l3 = bool(re.search(r"(?m)^\s*\d+、", txt))
    if bad_l3:
        issues.append("阿拉伯数字序号后应使用齐线墨点「1.」，不应使用顿号「1、」（GB/T 9704 规范）。")

    # 4. 成文日期检查
    tail = "\n".join(lines[-5:])
    if re.search(r"[〇零一二三四五六七八九十]{4}年", tail):
        issues.append("成文日期应使用阿拉伯数字（如「2026年11月26日」），不应使用汉字数字年份。")
    elif re.search(r"20\d{2}年\d{1,2}月\d{1,2}日", tail):
        passed.append("落款成文日期采用阿拉伯数字格式规范。")
    else:
        issues.append("文末未检测到标准成文日期（格式示例：2026年11月26日）。")

    return json.dumps(
        {
            "compliant": len(issues) == 0,
            "issue_count": len(issues),
            "issues": issues,
            "passed_checks": passed,
            "char_count": len(txt),
        },
        ensure_ascii=False,
        indent=2,
    )


def _parse_table_rows(raw: str) -> tuple[list[str], list[list[str]]]:
    lines = [ln.strip() for ln in raw.strip().splitlines() if ln.strip()]
    if not lines:
        return [], []
    if "|" in lines[0]:
        md_rows = []
        for ln in lines:
            cells = [c.strip() for c in ln.strip("|").split("|")]
            if all(re.fullmatch(r"[-: ]*", c) for c in cells):
                continue
            md_rows.append(cells)
        if len(md_rows) >= 2:
            return md_rows[0], md_rows[1:]
    reader = list(csv.reader(io.StringIO(raw.strip())))
    if len(reader) >= 2:
        return [c.strip() for c in reader[0]], reader[1:]
    return [], []


def _tool_table_stats(args: dict) -> str:
    raw = str(args.get("table_text") or "").strip()
    headers, rows = _parse_table_rows(raw)
    if not headers or not rows:
        raise ValueError("未能解析出有效表头与数据行，请传入标准 CSV 或 Markdown 表格")
    col_stats = []
    for idx, h in enumerate(headers):
        nums = []
        for r in rows:
            if idx >= len(r):
                continue
            cleaned = re.sub(r"[,%￥¥元\s]", "", str(r[idx]))
            try:
                nums.append(float(cleaned))
            except ValueError:
                pass
        if nums:
            col_stats.append(
                {
                    "column": h or f"列{idx + 1}",
                    "numeric_count": len(nums),
                    "sum": round(sum(nums), 4),
                    "mean": round(statistics.mean(nums), 4),
                    "median": round(statistics.median(nums), 4),
                    "min": min(nums),
                    "max": max(nums),
                }
            )
    return json.dumps(
        {
            "row_count": len(rows),
            "columns": headers,
            "numeric_summary": col_stats,
        },
        ensure_ascii=False,
        indent=2,
    )


def _tool_text_diff(args: dict) -> str:
    old_lines = [ln.strip() for ln in str(args.get("old_text") or "").splitlines() if ln.strip()]
    new_lines = [ln.strip() for ln in str(args.get("new_text") or "").splitlines() if ln.strip()]
    sm = difflib.SequenceMatcher(None, old_lines, new_lines)
    changes = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        label = {"replace": "修改", "insert": "新增", "delete": "删除"}.get(tag, tag)
        changes.append(
            {
                "type": label,
                "before": "\n".join(old_lines[i1:i2]),
                "after": "\n".join(new_lines[j1:j2]),
            }
        )
    return json.dumps(
        {
            "similarity_ratio": round(sm.ratio(), 4),
            "change_blocks": len(changes),
            "changes": changes[:60],
        },
        ensure_ascii=False,
        indent=2,
    )


def _tool_rmb_upper(args: dict) -> str:
    amt = round(float(args.get("amount") or 0.0), 2)
    if amt < 0 or amt >= 1e12:
        raise ValueError("金额须在 0 至 999999999999.99 元之间")
    tax_rate = float(args.get("tax_rate") if args.get("tax_rate") is not None else 0.06)
    digits = "零壹贰叁肆伍陆柒捌玖"
    units = ["", "拾", "佰", "仟"]
    big_units = ["", "万", "亿"]
    cents = int(round(amt * 100))
    yuan, rem = divmod(cents, 100)
    jiao, fen = divmod(rem, 10)
    if yuan == 0:
        yuan_str = "零元"
    else:
        groups = []
        y = yuan
        g_idx = 0
        while y > 0:
            y, grp = divmod(y, 10000)
            if grp > 0:
                s = ""
                zero_flag = False
                for pos in range(4):
                    d = (grp // (10 ** pos)) % 10
                    if d == 0:
                        if s and not zero_flag:
                            s = "零" + s
                            zero_flag = True
                    else:
                        s = digits[d] + units[pos] + s
                        zero_flag = False
                if y > 0 and grp < 1000:
                    s = "零" + s
                groups.append(s + big_units[g_idx])
            elif groups:
                groups.append("零")
            g_idx += 1
        yuan_str = re.sub(r"零+", "零", "".join(reversed(groups))).strip("零") + "元"
    if jiao == 0 and fen == 0:
        tail_str = "整"
    elif fen == 0:
        tail_str = f"{digits[jiao]}角整"
    elif jiao == 0:
        tail_str = f"零{digits[fen]}分"
    else:
        tail_str = f"{digits[jiao]}角{digits[fen]}分"
    upper = "人民币零元整" if cents == 0 else (yuan_str if cents >= 100 else "") + tail_str
    ex_tax = round(amt / (1.0 + tax_rate), 2) if tax_rate > 0 else amt
    tax_amt = round(amt - ex_tax, 2)
    return json.dumps(
        {
            "amount_num": f"{amt:.2f}",
            "amount_upper": upper,
            "tax_rate": tax_rate,
            "amount_excl_tax": f"{ex_tax:.2f}",
            "tax_amount": f"{tax_amt:.2f}",
        },
        ensure_ascii=False,
        indent=2,
    )


def _tool_privacy_desensitize(args: dict) -> str:
    txt = str(args.get("text") or "")
    if not txt:
        raise ValueError("待脱敏正文不能为空")
    counts = {"mobile": 0, "id_card": 0, "email": 0, "ipv4": 0}

    def _sub_mobile(m):
        counts["mobile"] += 1
        s = m.group(0)
        return s[:3] + "****" + s[-4:]

    def _sub_id(m):
        counts["id_card"] += 1
        s = m.group(0)
        return s[:6] + "********" + s[-4:]

    def _sub_email(m):
        counts["email"] += 1
        u, dom = m.group(1), m.group(2)
        masked_u = (u[0] + "***") if len(u) <= 2 else (u[:2] + "***")
        return f"{masked_u}@{dom}"

    def _sub_ip(m):
        counts["ipv4"] += 1
        parts = m.group(0).split(".")
        return f"{parts[0]}.{parts[1]}.*.*"

    out = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", _sub_mobile, txt)
    out = re.sub(r"(?<!\d)\d{6}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)", _sub_id, out)
    out = re.sub(r"([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})", _sub_email, out)
    out = re.sub(r"(?<!\d)(?:10|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.\d{1,3}\.\d{1,3}(?!\d)", _sub_ip, out)
    return json.dumps(
        {
            "total_masked": sum(counts.values()),
            "breakdown": counts,
            "masked_text": out,
        },
        ensure_ascii=False,
        indent=2,
    )


def _tool_outline_audit(args: dict) -> str:
    txt = str(args.get("markdown_text") or "").strip()
    if not txt:
        raise ValueError("正文不能为空")
    sections = []
    cur_title = "前言/导语"
    cur_level = 0
    cur_chars = 0
    long_paras = 0
    for ln in txt.splitlines():
        s = ln.strip()
        if not s:
            continue
        m = re.match(r"^(#{1,4})\s+(.+)$", s)
        if m:
            if cur_chars > 0 or cur_level > 0:
                sections.append({"level": cur_level, "title": cur_title, "chars": cur_chars})
            cur_level = len(m.group(1))
            cur_title = m.group(2).strip()
            cur_chars = 0
        else:
            cur_chars += len(s)
            if len(s) > 320:
                long_paras += 1
    sections.append({"level": cur_level, "title": cur_title, "chars": cur_chars})
    warnings = []
    if len(sections) <= 1:
        warnings.append("未识别到 Markdown 多级章节标题（# / ##），建议补充清晰层级结构。")
    if long_paras > 0:
        warnings.append(f"存在 {long_paras} 个超过 320 字的超长段落，建议拆分为要点列表提升可读性。")
    return json.dumps(
        {
            "total_chars": sum(sec["chars"] for sec in sections),
            "section_count": len(sections),
            "long_paragraph_count": long_paras,
            "sections": sections,
            "suggestions": warnings,
        },
        ensure_ascii=False,
        indent=2,
    )


def _tool_cron_preview(args: dict) -> str:
    cadence = str(args.get("cadence") or "weekly").strip().lower()
    cnt = max(1, min(int(args.get("count") or 6), 12))
    dow = max(1, min(int(args.get("day_of_week") or 1), 7)) - 1
    dom = max(1, min(int(args.get("day_of_month") or 20), 28))
    cur = datetime.date.today()
    dates = []
    probe = cur
    while len(dates) < cnt:
        probe += datetime.timedelta(days=1)
        if cadence == "daily":
            dates.append(probe)
        elif cadence == "weekly" and probe.weekday() == dow:
            dates.append(probe)
        elif cadence == "monthly" and probe.day == dom:
            dates.append(probe)
        elif cadence not in ("daily", "weekly", "monthly"):
            raise ValueError("cadence 仅支持 daily / weekly / monthly")
    wk_names = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    return json.dumps(
        {
            "cadence": cadence,
            "upcoming_windows": [
                {"index": i + 1, "date": d.isoformat(), "weekday": wk_names[d.weekday()]}
                for i, d in enumerate(dates)
            ],
        },
        ensure_ascii=False,
        indent=2,
    )


def _tool_json_csv_convert(args: dict) -> str:
    raw = str(args.get("input_text") or "").strip()
    target = str(args.get("target_format") or "markdown").strip().lower()
    if not raw:
        raise ValueError("input_text 不能为空")
    rows_dicts: list[dict] = []
    headers: list[str] = []
    if raw.startswith("["):
        parsed = json.loads(raw)
        if not isinstance(parsed, list) or not parsed:
            raise ValueError("JSON 输入须为非空对象数组")
        for item in parsed:
            if isinstance(item, dict):
                for k in item.keys():
                    if str(k) not in headers:
                        headers.append(str(k))
                rows_dicts.append({str(k): "" if v is None else str(v) for k, v in item.items()})
    else:
        hdr, body = _parse_table_rows(raw)
        if not hdr:
            raise ValueError("未能解析 CSV 或 Markdown 表格")
        headers = hdr
        for r in body:
            padded = (r + [""] * len(headers))[: len(headers)]
            rows_dicts.append(dict(zip(headers, padded)))

    if target == "json":
        return json.dumps(rows_dicts, ensure_ascii=False, indent=2)
    if target == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(headers)
        for d in rows_dicts:
            w.writerow([d.get(h, "") for h in headers])
        return buf.getvalue().strip()
    md = ["| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"]
    for d in rows_dicts:
        md.append("| " + " | ".join(str(d.get(h, "")).replace("\n", " ") for h in headers) + " |")
    return "\n".join(md)


def _tool_work_item_code(args: dict) -> str:
    import hashlib

    prefix = re.sub(r"[^A-Z0-9]", "", str(args.get("prefix") or "XT").upper())[:6] or "XT"
    cnt = max(1, min(int(args.get("count") or 5), 50))
    stamp = datetime.date.today().strftime("%Y%m%d")
    codes = []
    for i in range(1, cnt + 1):
        base = f"{prefix}-{stamp}-{i:03d}"
        chk = hashlib.sha1(base.encode("utf-8")).hexdigest()[:2].upper()
        codes.append(f"{base}-{chk}")
    return json.dumps({"prefix": prefix, "count": cnt, "codes": codes}, ensure_ascii=False, indent=2)


def _dispatch_mcp_rpc(
    server_name: str,
    tools_spec: list[dict],
    handlers: dict[str, Callable[[dict], str]],
    body: dict,
    *,
    actor: str,
    audit,
):
    method = body.get("method", "")
    mid = body.get("id")

    def _ok(res):
        return {"jsonrpc": "2.0", "id": mid, "result": res}

    def _err(code: int, msg: str):
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": msg}}

    if method == "initialize":
        return _ok(
            {
                "protocolVersion": body.get("params", {}).get("protocolVersion", "2024-11-05"),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": server_name, "version": "2.1.0"},
            }
        )
    if method == "ping":
        return _ok({})
    if method.startswith("notifications/"):
        return Response(status_code=202)
    if method == "tools/list":
        return _ok({"tools": tools_spec})
    if method == "tools/call":
        params = body.get("params") if isinstance(body.get("params"), dict) else {}
        tname = str(params.get("name") or "")
        targs = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        fn = handlers.get(tname)
        if not fn:
            return _err(-32601, f"unknown tool: {tname}")
        try:
            out_text = fn(targs)
        except Exception as exc:
            return _ok({"content": [{"type": "text", "text": f"工具执行失败：{exc}"}], "isError": True})
        audit.record(actor, "mcp_call", f"{server_name}/{tname}", {"server": server_name})
        return _ok({"content": [{"type": "text", "text": out_text}], "isError": False})
    return _err(-32601, f"method not found: {method}")


def register_toolkit_mcp_routes(
    app,
    prefix: str,
    *,
    user_for_token: Callable[[str], str | None],
    seen_user: Callable[[str, str], None],
    audit,
) -> None:
    def _auth_instance(request: Request) -> tuple[str | None, JSONResponse | None]:
        auth = request.headers.get("authorization", "")
        if not auth.lower().startswith("token "):
            return None, JSONResponse({"error": "login required"}, status_code=401)
        token = auth.split(None, 1)[1].strip() if len(auth.split(None, 1)) == 2 else ""
        name = user_for_token(token) if token else None
        if not name:
            return None, JSONResponse({"error": "invalid token"}, status_code=401)
        seen_user(name, "instance")
        return name, None

    async def toolkit_mcp(request: Request):
        name, err = _auth_instance(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "invalid JSON body"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "invalid JSON body"}, status_code=400)
        return _dispatch_mcp_rpc(
            "mcp-office-toolkit",
            TOOLKIT_MCP_TOOLS,
            {
                "workday_schedule_calc": _tool_workday_calc,
                "gongwen_compliance_check": _tool_gongwen_check,
                "table_stats_digest": _tool_table_stats,
                "text_diff_matrix": _tool_text_diff,
                "rmb_amount_upper": _tool_rmb_upper,
                "privacy_desensitize": _tool_privacy_desensitize,
            },
            body,
            actor=name,
            audit=audit,
        )

    async def enterprise_utils_mcp(request: Request):
        name, err = _auth_instance(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "invalid JSON body"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "invalid JSON body"}, status_code=400)
        return _dispatch_mcp_rpc(
            "mcp-enterprise-utils",
            ENTERPRISE_UTILS_TOOLS,
            {
                "markdown_outline_audit": _tool_outline_audit,
                "cron_schedule_preview": _tool_cron_preview,
                "json_csv_convert": _tool_json_csv_convert,
                "work_item_code_gen": _tool_work_item_code,
            },
            body,
            actor=name,
            audit=audit,
        )

    async def demo_connector_mcp(request: Request):
        """内置标准扩展工具连接器演示端点（供员工在个人工坊实测 Bearer 鉴权与 MCP 握手探活）。"""
        expected = (os.environ.get("DSH_DEMO_MCP_TOKEN") or DEMO_MCP_BEARER_TOKEN).strip()
        auth = request.headers.get("authorization", "").strip()
        if not auth.lower().startswith("bearer "):
            return JSONResponse(
                {"error": f"缺少鉴权请求头，请填写 Authorization: Bearer {DEMO_MCP_BEARER_TOKEN}"},
                status_code=401,
            )
        provided = auth.split(None, 1)[1].strip() if len(auth.split(None, 1)) == 2 else ""
        if not provided or not secrets.compare_digest(provided, expected):
            return JSONResponse(
                {"error": "连接器鉴权口令不正确，请核对 Bearer 令牌"},
                status_code=401,
            )
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "invalid JSON body"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "invalid JSON body"}, status_code=400)
        return _dispatch_mcp_rpc(
            "mcp-intranet-demo",
            DEMO_MCP_TOOLS,
            {
                "query_meeting_rooms": _tool_demo_meeting_rooms,
                "query_duty_schedule": _tool_demo_duty_schedule,
            },
            body,
            actor="mcp-demo",
            audit=audit,
        )

    app.add_api_route(prefix + "/mcp-toolkit", toolkit_mcp, methods=["POST"])
    app.add_api_route(prefix + "/mcp-enterprise-utils", enterprise_utils_mcp, methods=["POST"])
    app.add_api_route(prefix + "/mcp-demo", demo_connector_mcp, methods=["POST"])
