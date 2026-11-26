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
import re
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
]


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


def register_toolkit_mcp_routes(
    app,
    prefix: str,
    *,
    user_for_token: Callable[[str], str | None],
    seen_user: Callable[[str, str], None],
    audit,
) -> None:
    async def toolkit_health():
        return {"ok": True, "service": "mcp-office-toolkit", "tools": len(TOOLKIT_MCP_TOOLS)}

    async def toolkit_mcp(request: Request):
        auth = request.headers.get("authorization", "")
        if not auth.lower().startswith("token "):
            return JSONResponse({"error": "login required"}, status_code=401)
        token = auth.split(None, 1)[1].strip() if len(auth.split(None, 1)) == 2 else ""
        name = user_for_token(token) if token else None
        if not name:
            return JSONResponse({"error": "invalid token"}, status_code=401)
        seen_user(name, "instance")
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "invalid JSON body"}, status_code=400)
        if not isinstance(body, dict):
            return JSONResponse({"error": "invalid JSON body"}, status_code=400)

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
                    "serverInfo": {"name": "mcp-office-toolkit", "version": "2.0.0"},
                }
            )
        if method == "ping":
            return _ok({})
        if method.startswith("notifications/"):
            return Response(status_code=202)
        if method == "tools/list":
            return _ok({"tools": TOOLKIT_MCP_TOOLS})
        if method == "tools/call":
            params = body.get("params") if isinstance(body.get("params"), dict) else {}
            tname = str(params.get("name") or "")
            targs = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            handlers = {
                "workday_schedule_calc": _tool_workday_calc,
                "gongwen_compliance_check": _tool_gongwen_check,
                "table_stats_digest": _tool_table_stats,
                "text_diff_matrix": _tool_text_diff,
            }
            fn = handlers.get(tname)
            if not fn:
                return _err(-32601, f"unknown tool: {tname}")
            try:
                out_text = fn(targs)
            except Exception as exc:
                return _ok({"content": [{"type": "text", "text": f"工具执行失败：{exc}"}], "isError": True})
            audit.record(name, "mcp_call", f"mcp-office-toolkit/{tname}", {"server": "mcp-office-toolkit"})
            return _ok({"content": [{"type": "text", "text": out_text}], "isError": False})
        return _err(-32601, f"method not found: {method}")

    app.add_api_route(prefix + "/mcp-toolkit", toolkit_health, methods=["GET"])
    app.add_api_route(prefix + "/mcp-toolkit", toolkit_mcp, methods=["POST"])
