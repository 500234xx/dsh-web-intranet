#!/usr/bin/env python3
"""dsh-open —— 渝电小信 Agent-Native CLI 2.0（同时内置 soffice 透明远端转换桥接）。

- 在个人工作台容器内默认免密钥连接本机内存令牌回环代理（http://127.0.0.1:18935/api/open/v1）；
- 在外部服务器或本地办公电脑可通过 DSH_OPEN_API_URL 与 DSH_OPEN_API_KEY (ak-...) 调用同一套开放接口；
- 全命令支持 --json 结构化输出，覆盖：
  catalog / directory（employees, capabilities）/ library（list, search, upload, download）/
  agent（run, job, sessions）/ convert / extract / archive-list / archive-extract /
  ocr / asr / diarize / tts / image / embed / rerank / decide / call（全 HTTP 方法、头、文件与表单）。
"""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
from pathlib import Path
import sys
from typing import Any, NoReturn
import httpx

DEFAULT_OPEN_URL = "http://127.0.0.1:18935/api/open/v1"


def _client_config() -> tuple[str, dict[str, str]]:
    base = (os.environ.get("DSH_OPEN_API_URL") or DEFAULT_OPEN_URL).rstrip("/")
    headers: dict[str, str] = {}
    api_key = (os.environ.get("DSH_OPEN_API_KEY") or "").strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return base, headers


def _fail(msg: str, code: int = 1, *, as_json: bool = False) -> NoReturn:
    if as_json:
        print(json.dumps({"ok": False, "error": msg, "exit_code": code}, ensure_ascii=False))
    else:
        print(f"[dsh-open] {msg}", file=sys.stderr)
    sys.exit(code)


def _write_or_print(text: str, output_path: str = "") -> None:
    if output_path:
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(text, encoding="utf-8")
    else:
        print(text)


def _read_arg_or_file(raw: str) -> str:
    val = str(raw or "")
    if val.startswith("@") and len(val) > 1:
        fp = Path(val[1:])
        if not fp.is_file():
            _fail(f"参数引用文件不存在：{fp}")
        return fp.read_text(encoding="utf-8")
    return val


def _parse_json_or_raw(raw: str) -> Any:
    val = _read_arg_or_file(raw).strip()
    if not val:
        return {}
    if (val.startswith("{") and val.endswith("}")) or (val.startswith("[") and val.endswith("]")):
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return val
    return val


def _normalize_decision_questions(questions_json: str, q_items: list[str] | None) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if questions_json:
        parsed = _parse_json_or_raw(questions_json)
        if not isinstance(parsed, dict):
            _fail("--questions 必须是 JSON 对象（如 '{\"q1\":{\"type\":\"noul\",\"instructions\":\"...\"}}'）")
        for k, v in parsed.items():
            if isinstance(v, dict):
                out[str(k)] = dict(v)
    for idx, item in enumerate(q_items or [], start=1):
        s = str(item or "").strip()
        if not s:
            continue
        if s.startswith("{") and s.endswith("}"):
            try:
                obj = json.loads(s)
                if isinstance(obj, dict):
                    if "type" in obj and ("instructions" in obj or "choices" in obj):
                        out[f"q_{idx}"] = obj
                    else:
                        for ok_k, ok_v in obj.items():
                            if isinstance(ok_v, dict):
                                out[str(ok_k)] = ok_v
                    continue
            except json.JSONDecodeError:
                pass
        key = f"q_{idx}"
        rest = s
        if "=" in s and not s.split("=", 1)[0].strip().startswith("{"):
            cand_k, cand_rest = s.split("=", 1)
            if cand_k.strip() and cand_rest.strip():
                key = cand_k.strip()
                rest = cand_rest.strip()
        if ":" in rest:
            inst_part, choices_part = rest.rsplit(":", 1)
            choices = [c.strip() for c in choices_part.split(",") if c.strip()]
            if len(choices) >= 2:
                out[key] = {"type": "choice", "instructions": inst_part.strip() or key, "choices": choices}
                continue
        out[key] = {"type": "noul", "instructions": rest}
    if not out:
        _fail("请通过 --questions '<JSON>' 或 -q '<问题描述>' 提供至少 1 个待判定问题")
    return out


def _add_out_and_json_args(p: argparse.ArgumentParser, *, out_required: bool = False, out_help: str = "可选输出文件路径") -> None:
    p.add_argument("-o", "--output", "--out", dest="output", required=out_required, default="", help=out_help)
    p.add_argument("--json", action="store_true", help="强制输出机器可读 JSON")


def run_soffice_shim(argv: list[str]) -> int:
    """当以 /opt/dsh-runtime/office/program/soffice 身份被调用时，透明转发至公共 doc-service。"""
    if "--version" in argv or "-h" in argv or "--help" in argv:
        print("LibreOffice 7.4 (dsh-open remote doc-service bridge)")
        return 0
    fmt = ""
    outdir = Path.cwd()
    inputs: list[Path] = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--convert-to" and i + 1 < len(argv):
            fmt = argv[i + 1].split(":", 1)[0].strip().lower()
            i += 2
            continue
        if arg == "--outdir" and i + 1 < len(argv):
            outdir = Path(argv[i + 1])
            i += 2
            continue
        if arg.startswith("-"):
            i += 1
            continue
        inputs.append(Path(arg))
        i += 1
    if not fmt or not inputs:
        _fail("soffice 桥接调用缺少 --convert-to <格式> 或输入文件路径", 2)
    outdir.mkdir(parents=True, exist_ok=True)
    base, headers = _client_config()
    with httpx.Client(timeout=120.0, trust_env=False) as cli:
        for src in inputs:
            if not src.is_file():
                _fail(f"输入文件不存在：{src}", 2)
            with src.open("rb") as fp:
                resp = cli.post(
                    f"{base}/doc/convert",
                    headers=headers,
                    data={"target_format": fmt, "response_mode": "binary"},
                    files={"file": (src.name, fp, "application/octet-stream")},
                )
            if resp.status_code != 200:
                _fail(f"公共文档服务转换失败 ({resp.status_code})：{resp.text[:500]}", 1)
            dst = outdir / f"{src.stem}.{fmt}"
            dst.write_bytes(resp.content)
    return 0


def main(argv: list[str] | None = None) -> int:
    prog_name = os.path.basename(sys.argv[0])
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if prog_name in {"soffice", "soffice.bin", "libreoffice"}:
        return run_soffice_shim(raw_argv)

    parser = argparse.ArgumentParser(prog="dsh-open", description="渝电小信统一开放公共能力网关 Agent-Native CLI 2.0")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_cat = sub.add_parser("catalog", help="查询当前开放公共能力目录与在线状态")
    _add_out_and_json_args(p_cat)

    p_dir = sub.add_parser("directory", help="查询平台实名人员名录或当前可用数字员工/技能目录")
    dir_sub = p_dir.add_subparsers(dest="dir_cmd", required=True)
    p_dir_emp = dir_sub.add_parser("employees", help="查询平台实名人员名录（支持姓名/账号/单位/部门过滤）")
    p_dir_emp.add_argument("-q", "--query", default="", help="按姓名、账号、单位或部门关键词筛选")
    p_dir_emp.add_argument("-n", "--limit", type=int, default=50, help="返回条数上限（默认 50）")
    _add_out_and_json_args(p_dir_emp)

    p_dir_cap = dir_sub.add_parser("capabilities", help="查询当前授权可用的数字员工（presets）与技能（skills）")
    p_dir_cap.add_argument("-t", "--type", choices=["all", "presets", "skills"], default="all", help="能力类别")
    p_dir_cap.add_argument("--username", default="", help="可选目标员工账号（持 ak-* 跨人查询时指定）")
    _add_out_and_json_args(p_dir_cap)

    p_lib = sub.add_parser("library", help="操作个人多级资料库（目录列举、全文检索、流式上传与下载）")
    lib_sub = p_lib.add_subparsers(dest="lib_cmd", required=True)
    p_lib_ls = lib_sub.add_parser("list", help="列举个人资料库目录树或指定子目录")
    p_lib_ls.add_argument("path", nargs="?", default="", help="可选相对目录路径")
    p_lib_ls.add_argument("--username", default="", help="可选目标员工账号（持 ak-* 密钥时指定）")
    p_lib_ls.add_argument("--wake", action="store_true", help="若实例休眠则按需唤醒")
    _add_out_and_json_args(p_lib_ls)

    p_lib_srch = lib_sub.add_parser("search", help="跨个人资料库多级目录执行全文分块检索")
    p_lib_srch.add_argument("query", help="检索关键词")
    p_lib_srch.add_argument("--path", default="", help="限定子目录前缀")
    p_lib_srch.add_argument("-n", "--limit", type=int, default=20, help="返回条数上限")
    p_lib_srch.add_argument("--username", default="", help="可选目标员工账号")
    _add_out_and_json_args(p_lib_srch)

    p_lib_up = lib_sub.add_parser("upload", help="流式上传本地文件至个人资料库目录")
    p_lib_up.add_argument("input", help="本地待上传文件路径")
    p_lib_up.add_argument("-d", "--dir", default="", help="目标资料库相对目录（如 个人上传与笔记）")
    p_lib_up.add_argument("--filename", default="", help="可选保存文件名（默认原文件名）")
    p_lib_up.add_argument("--username", default="", help="可选目标员工账号")
    p_lib_up.add_argument("--wake", action="store_true", help="若实例休眠则按需唤醒后上传")
    _add_out_and_json_args(p_lib_up)

    p_lib_dl = lib_sub.add_parser("download", help="从个人资料库流式下载文件到本地路径")
    p_lib_dl.add_argument("remote_path", help="资料库内相对文件路径")
    p_lib_dl.add_argument("--username", default="", help="可选目标员工账号")
    p_lib_dl.add_argument("--wake", action="store_true", help="若实例休眠则按需唤醒后下载")
    _add_out_and_json_args(p_lib_dl, out_required=True, out_help="本地输出保存路径")

    p_kb = sub.add_parser("kb", help="查询公司公共与个人专属多令牌知识服务底座（空间发现与条文检索）")
    kb_sub = p_kb.add_subparsers(dest="kb_cmd", required=True)
    p_kb_sp = kb_sub.add_parser("spaces", help="列举当前有权访问的公司公共与个人专属知识空间")
    p_kb_sp.add_argument("--refresh", action="store_true", help="强制刷新空间缓存")
    p_kb_sp.add_argument("--token", default="", help="可选外部透传 X-KB-Token")
    p_kb_sp.add_argument("--username", default="", help="可选目标员工账号（持 ak-* 密钥时指定）")
    _add_out_and_json_args(p_kb_sp)

    p_kb_srch = kb_sub.add_parser("search", help="跨多令牌知识空间执行条文检索与 ReRank 精排")
    p_kb_srch.add_argument("query", help="检索问题或关键词")
    p_kb_srch.add_argument("-s", "--space", dest="spaces", action="append", default=[], help="限定知识空间 ID（可多次传入）")
    p_kb_srch.add_argument("-n", "--top-k", type=int, default=10, help="返回条数上限（默认 10）")
    p_kb_srch.add_argument("--token", default="", help="可选外部透传 X-KB-Token")
    p_kb_srch.add_argument("--username", default="", help="可选目标员工账号")
    _add_out_and_json_args(p_kb_srch)

    p_ag = sub.add_parser("agent", help="调用平台智能体对话、异步任务状态轮询与历史会话查询")
    ag_sub = p_ag.add_subparsers(dest="ag_cmd", required=True)
    p_ag_run = ag_sub.add_parser("run", help="发起或续接数字员工任务（支持同步返回或 --async 异步作业）")
    p_ag_run.add_argument("message", help="发送给智能体的任务指令文本")
    p_ag_run.add_argument("--preset", default="standard", help="数字员工标识（默认 standard）")
    p_ag_run.add_argument("--session", default="", help="可选续接会话 session_id")
    p_ag_run.add_argument("-f", "--file", dest="files", action="append", default=[], help="关联资料库相对文件路径（可多次传入）")
    p_ag_run.add_argument("--username", default="", help="可选目标员工账号（外部密钥调用必填）")
    p_ag_run.add_argument("--async", dest="is_async", action="store_true", help="异步提交并立即返回 job_id")
    p_ag_run.add_argument("--timeout", type=int, default=180, help="同步等待超时秒数（15~600）")
    _add_out_and_json_args(p_ag_run)

    p_ag_job = ag_sub.add_parser("job", help="查询异步智能体任务（job_id）执行状态与产出交付物")
    p_ag_job.add_argument("job_id", help="异步任务 ID（如 job-...）")
    _add_out_and_json_args(p_ag_job)

    p_ag_sess = ag_sub.add_parser("sessions", help="查询个人智能体历史会话列表")
    p_ag_sess.add_argument("--preset", default="", help="按数字员工过滤")
    p_ag_sess.add_argument("-q", "--query", default="", help="按标题关键词过滤")
    p_ag_sess.add_argument("-n", "--limit", type=int, default=20, help="返回条数上限")
    p_ag_sess.add_argument("--username", default="", help="可选目标员工账号")
    _add_out_and_json_args(p_ag_sess)

    p_conv = sub.add_parser("convert", help="调用公共文档服务执行格式转换（含 OFD 转 PDF）或逐页转 PNG")
    p_conv.add_argument("input", help="待转换本地文件路径")
    p_conv.add_argument("--to", required=True, choices=["pdf", "docx", "xlsx", "pptx", "png_pages"], help="目标格式")
    p_conv.add_argument("--dpi", type=int, default=150, help="png_pages 渲染 DPI（72~300）")
    p_conv.add_argument("--pages", default="", help="可选页码范围，如 1-3,5")
    _add_out_and_json_args(p_conv, out_help="输出文件或目录路径")

    p_ext = sub.add_parser("extract", help="提取文档（含旧版 .doc/.xls/.ppt/PDF/OFD）结构化 Markdown 与表格 JSON")
    p_ext.add_argument("input", help="待提取本地文件路径")
    _add_out_and_json_args(p_ext)

    p_alist = sub.add_parser("archive-list", help="列出 .rar / .7z / .zip 归档包成员清单")
    p_alist.add_argument("input", help="归档文件路径")
    _add_out_and_json_args(p_alist)

    p_aext = sub.add_parser("archive-extract", help="从 .rar / .7z / .zip 安全流式提取单个成员")
    p_aext.add_argument("input", help="归档文件路径")
    p_aext.add_argument("member", help="归档内部成员路径")
    _add_out_and_json_args(p_aext, out_required=True, out_help="提取保存路径")

    p_ocr = sub.add_parser("ocr", help="调用光学字符识别（OCR）提取扫描件或图片文字")
    p_ocr.add_argument("input", help="待识别图片或扫描 PDF 路径")
    _add_out_and_json_args(p_ocr)

    p_asr = sub.add_parser("asr", help="调用短语音识别（ASR）将音频转写为文字")
    p_asr.add_argument("input", help="待转写音频文件路径")
    p_asr.add_argument("-m", "--model", default="whisper-1", help="语音识别模型标识")
    p_asr.add_argument("--language", default="", help="可选语种代码，如 zh")
    _add_out_and_json_args(p_asr)

    p_diarize = sub.add_parser("diarize", help="调用长会议多人声纹分离转写接口")
    p_diarize.add_argument("input", help="会议音频文件路径（.mp3/.m4a/.wav/.webm）")
    _add_out_and_json_args(p_diarize)

    p_tts = sub.add_parser("tts", help="调用语音合成（TTS）将文本合成为音频文件")
    p_tts.add_argument("text_pos", nargs="?", default="", help="待合成播报的文本内容")
    p_tts.add_argument("--text", dest="text_opt", default="", help="待合成播报的文本内容（等价于位置参数）")
    p_tts.add_argument("--voice", default="alloy", help="音色标识")
    p_tts.add_argument("-m", "--model", default="tts-1", help="语音合成模型标识")
    p_tts.add_argument("--format", default="mp3", choices=["mp3", "wav", "opus", "aac", "flac"], help="音频编码格式")
    _add_out_and_json_args(p_tts, out_required=True, out_help="输出音频文件路径（如 speech.mp3）")

    p_img = sub.add_parser("image", help="调用内网文生图或图生图能力生成/编辑配图")
    p_img.add_argument("prompt_pos", nargs="?", default="", help="图像画面或改图描述词")
    p_img.add_argument("--prompt", dest="prompt_opt", default="", help="图像画面或改图描述词（等价于位置参数）")
    p_img.add_argument("-i", "--input", dest="input_image", default="", help="可选原图路径（传入即启用图生图 / 图像编辑模式）")
    p_img.add_argument("--size", default="", help="图像尺寸，如 1024x1024 或 512x512")
    p_img.add_argument("--width", type=int, default=0, help="可选输出宽度像素（如 512 / 1024）")
    p_img.add_argument("--height", type=int, default=0, help="可选输出高度像素（如 512 / 1024）")
    p_img.add_argument("--steps", type=int, default=0, help="可选采样步数 num_inference_steps（如 28）")
    p_img.add_argument("--guidance", type=float, default=0.0, help="可选引导系数 guidance_scale（如 4.0）")
    p_img.add_argument("-m", "--model", default="image-default", help="生图模型标识")
    _add_out_and_json_args(p_img, out_help="可选 PNG 输出路径（自动解码 b64_json 落盘）")

    p_emb = sub.add_parser("embed", help="调用文本向量化（Embedding）接口")
    p_emb.add_argument("text", help="待向量化文本或 JSON 字符串数组")
    p_emb.add_argument("-m", "--model", default="embedding-default", help="向量模型标识")
    _add_out_and_json_args(p_emb)

    p_rerank = sub.add_parser("rerank", help="调用语义重排序（Rerank）接口对候选片段打分排序")
    p_rerank.add_argument("query", help="查询问题")
    p_rerank.add_argument("documents", nargs="+", help="待重排的候选文档文本列表")
    p_rerank.add_argument("-n", "--top-n", type=int, default=5, help="返回前 N 条结果")
    p_rerank.add_argument("-m", "--model", default="rerank-default", help="重排模型标识")
    _add_out_and_json_args(p_rerank)

    p_decide = sub.add_parser("decide", help="调用 System-One 快速结构化是非/分类决策网关")
    p_decide.add_argument("--state", required=True, help="当前上下文状态（JSON 字符串、@file 或描述文本）")
    p_decide.add_argument("--questions", default="", help="标准问题字典 JSON（或 @file）")
    p_decide.add_argument("-q", "--question", dest="q_items", action="append", default=[], help="快捷问题表达式（如 '是否紧急' 或 'urgency=紧急度:危急,严重,一般'）")
    _add_out_and_json_args(p_decide)

    p_call = sub.add_parser("call", help="通用调用任意开放公共服务或已接入外部系统 REST 路径")
    p_call.add_argument("endpoint", help="服务子路径，如 idp/directory 或 ext-erp/orders")
    p_call.add_argument("-X", "--method", default="GET", choices=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"])
    p_call.add_argument("-q", "--query", dest="queries", action="append", default=[], help="URL 查询参数 key=value（可多次传入）")
    p_call.add_argument("-H", "--header", dest="extra_headers", action="append", default=[], help="附加业务请求头 'Key: Value'（可多次传入）")
    p_call.add_argument("-d", "--data", default="", help="JSON 请求体字符串或 @filepath")
    p_call.add_argument("-F", "--form", dest="forms", action="append", default=[], help="multipart 表单字段 key=val 或 key=@filepath（可多次传入）")
    p_call.add_argument("--timeout", type=float, default=180.0, help="请求超时秒数")
    _add_out_and_json_args(p_call)

    args = parser.parse_args(raw_argv)
    want_json = bool(getattr(args, "json", False))
    base, headers = _client_config()
    req_timeout = float(getattr(args, "timeout", 180.0) or 180.0)

    with httpx.Client(timeout=max(req_timeout + 15.0, 60.0), trust_env=False) as cli:
        if args.cmd == "catalog":
            r = cli.get(f"{base}/catalog", headers=headers)
            if r.status_code != 200:
                _fail(f"查询失败 ({r.status_code})：{r.text}", as_json=want_json)
            _write_or_print(json.dumps(r.json(), ensure_ascii=False, indent=2), args.output)
            return 0

        if args.cmd == "directory":
            if args.dir_cmd == "employees":
                r = cli.get(f"{base}/idp/directory", headers=headers)
                if r.status_code != 200:
                    _fail(f"查询人员名录失败 ({r.status_code})：{r.text}", as_json=want_json)
                payload = r.json()
                users = list(payload.get("users") or [])
                kw = str(args.query or "").strip().lower()
                if kw:
                    users = [
                        u for u in users
                        if any(
                            kw in str(u.get(f) or "").lower()
                            for f in ("username", "real_name", "company_name", "dept", "dept_path", "position")
                        )
                    ]
                total = len(users)
                sliced = users[: max(1, int(args.limit or 50))]
                out_obj = {"ok": True, "total": total, "count": len(sliced), "users": sliced}
                if want_json or args.output:
                    _write_or_print(json.dumps(out_obj, ensure_ascii=False, indent=2), args.output)
                else:
                    lines = [
                        f"{u.get('username', '')}\t{u.get('real_name', '')}\t{u.get('company_name', '')}\t{u.get('dept', '')}\t{u.get('position', '')}"
                        for u in sliced
                    ]
                    print("\n".join(lines) if lines else "（无匹配人员）")
                return 0

            if args.dir_cmd == "capabilities":
                kinds = ["presets", "skills"] if args.type == "all" else [args.type]
                params = {"username": args.username} if args.username else {}
                merged: dict[str, Any] = {"ok": True}
                for k in kinds:
                    r = cli.get(f"{base}/directory/{k}", params=params, headers=headers)
                    if r.status_code != 200:
                        _fail(f"查询能力目录 {k} 失败 ({r.status_code})：{r.text}", as_json=want_json)
                    merged[k] = r.json().get("items") or []
                _write_or_print(json.dumps(merged, ensure_ascii=False, indent=2), args.output)
                return 0

        if args.cmd == "library":
            if args.lib_cmd == "list":
                params: dict[str, str] = {}
                if args.path:
                    params["path"] = args.path
                if args.username:
                    params["username"] = args.username
                if args.wake:
                    params["wake"] = "1"
                r = cli.get(f"{base}/library/list", params=params, headers=headers)
                if r.status_code != 200:
                    _fail(f"列举资料库失败 ({r.status_code})：{r.text}", as_json=want_json)
                _write_or_print(json.dumps(r.json(), ensure_ascii=False, indent=2), args.output)
                return 0

            if args.lib_cmd == "search":
                params = {"q": args.query, "limit": str(args.limit)}
                if args.path:
                    params["path"] = args.path
                if args.username:
                    params["username"] = args.username
                r = cli.get(f"{base}/library/search", params=params, headers=headers)
                if r.status_code != 200:
                    _fail(f"检索资料库失败 ({r.status_code})：{r.text}", as_json=want_json)
                _write_or_print(json.dumps(r.json(), ensure_ascii=False, indent=2), args.output)
                return 0

            if args.lib_cmd == "upload":
                src = Path(args.input)
                if not src.is_file():
                    _fail(f"本地文件不存在：{src}", as_json=want_json)
                params = {}
                if args.username:
                    params["username"] = args.username
                if args.wake:
                    params["wake"] = "1"
                form_data: dict[str, str] = {}
                if args.dir:
                    form_data["parentPath"] = args.dir
                form_data["filename"] = args.filename or src.name
                with src.open("rb") as fp:
                    r = cli.post(
                        f"{base}/library/upload",
                        params=params,
                        headers=headers,
                        data=form_data,
                        files={"file": (form_data["filename"], fp, "application/octet-stream")},
                    )
                if r.status_code >= 400:
                    _fail(f"上传资料库失败 ({r.status_code})：{r.text}", as_json=want_json)
                _write_or_print(json.dumps(r.json(), ensure_ascii=False, indent=2), args.output)
                return 0

            if args.lib_cmd == "download":
                params = {"path": args.remote_path}
                if args.username:
                    params["username"] = args.username
                if args.wake:
                    params["wake"] = "1"
                dst = Path(args.output)
                dst.parent.mkdir(parents=True, exist_ok=True)
                total_bytes = 0
                with cli.stream("GET", f"{base}/library/download", params=params, headers=headers) as sr:
                    if sr.status_code != 200:
                        err_body = sr.read().decode("utf-8", errors="replace")
                        _fail(f"下载资料库文件失败 ({sr.status_code})：{err_body}", as_json=want_json)
                    with dst.open("wb") as out_fp:
                        for chunk in sr.iter_bytes():
                            out_fp.write(chunk)
                            total_bytes += len(chunk)
                print(json.dumps({"ok": True, "remote_path": args.remote_path, "output": str(dst), "size_bytes": total_bytes}, ensure_ascii=False))
                return 0

        if args.cmd == "kb":
            kb_hdrs = dict(headers)
            if getattr(args, "token", ""):
                kb_hdrs["X-KB-Token"] = str(args.token).strip()
            if args.kb_cmd == "spaces":
                params = {}
                if args.refresh:
                    params["refresh"] = "1"
                if args.username:
                    params["username"] = args.username
                r = cli.get(f"{base}/kb/spaces", params=params, headers=kb_hdrs)
                if r.status_code != 200:
                    _fail(f"查询知识空间失败 ({r.status_code})：{r.text}", as_json=want_json)
                _write_or_print(json.dumps(r.json(), ensure_ascii=False, indent=2), args.output)
                return 0
            if args.kb_cmd == "search":
                req_b: dict[str, Any] = {"query": args.query, "top_k": int(args.top_k)}
                if args.spaces:
                    req_b["space_ids"] = list(args.spaces)
                if args.username:
                    req_b["username"] = args.username
                r = cli.post(f"{base}/kb/search", headers=kb_hdrs, json=req_b)
                if r.status_code != 200:
                    _fail(f"知识空间检索失败 ({r.status_code})：{r.text}", as_json=want_json)
                _write_or_print(json.dumps(r.json(), ensure_ascii=False, indent=2), args.output)
                return 0

        if args.cmd == "agent":
            if args.ag_cmd == "run":
                req_body: dict[str, Any] = {
                    "message": args.message,
                    "preset_id": args.preset,
                    "async": bool(args.is_async),
                    "timeout_sec": int(args.timeout),
                }
                if args.session:
                    req_body["session_id"] = args.session
                if args.files:
                    req_body["files"] = list(args.files)
                if args.username:
                    req_body["username"] = args.username
                r = cli.post(f"{base}/agent/chat", headers=headers, json=req_body)
                if r.status_code >= 400:
                    _fail(f"智能体任务调用失败 ({r.status_code})：{r.text}", as_json=want_json)
                payload = r.json()
                rendered = (
                    json.dumps(payload, ensure_ascii=False, indent=2)
                    if (want_json or args.is_async or not payload.get("reply"))
                    else str(payload.get("reply") or "")
                )
                _write_or_print(rendered, args.output)
                return 0

            if args.ag_cmd == "job":
                r = cli.get(f"{base}/agent/jobs/{args.job_id}", headers=headers)
                if r.status_code != 200:
                    _fail(f"查询异步任务失败 ({r.status_code})：{r.text}", as_json=want_json)
                _write_or_print(json.dumps(r.json(), ensure_ascii=False, indent=2), args.output)
                return 0

            if args.ag_cmd == "sessions":
                params = {"limit": str(args.limit)}
                if args.preset:
                    params["preset_id"] = args.preset
                if args.query:
                    params["q"] = args.query
                if args.username:
                    params["username"] = args.username
                r = cli.get(f"{base}/agent/sessions", params=params, headers=headers)
                if r.status_code != 200:
                    _fail(f"查询会话列表失败 ({r.status_code})：{r.text}", as_json=want_json)
                _write_or_print(json.dumps(r.json(), ensure_ascii=False, indent=2), args.output)
                return 0

        if args.cmd == "convert":
            src = Path(args.input)
            if not src.is_file():
                _fail(f"文件不存在：{src}", as_json=want_json)
            is_png = args.to == "png_pages"
            with src.open("rb") as fp:
                r = cli.post(
                    f"{base}/doc/convert",
                    headers=headers,
                    data={
                        "target_format": args.to,
                        "dpi": str(args.dpi),
                        "pages": args.pages,
                        "response_mode": "json" if is_png else "binary",
                    },
                    files={"file": (src.name, fp, "application/octet-stream")},
                )
            if r.status_code != 200:
                _fail(f"转换失败 ({r.status_code})：{r.text}", as_json=want_json)
            if is_png:
                payload = r.json()
                if args.output:
                    out_dir = Path(args.output)
                    out_dir.mkdir(parents=True, exist_ok=True)
                    saved = []
                    for pg in payload.get("pages") or []:
                        pfile = out_dir / f"page-{int(pg['page']):04d}.png"
                        pfile.write_bytes(base64.b64decode(pg["content_base64"]))
                        saved.append(str(pfile))
                    print(json.dumps({"ok": True, "page_count": payload.get("page_count"), "saved_files": saved}, ensure_ascii=False, indent=2))
                else:
                    print(json.dumps(payload, ensure_ascii=False, indent=2))
                return 0
            dst = Path(args.output) if args.output else src.with_suffix(f".{args.to}")
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(r.content)
            print(json.dumps({"ok": True, "output": str(dst), "size_bytes": len(r.content)}, ensure_ascii=False))
            return 0

        if args.cmd == "extract":
            src = Path(args.input)
            if not src.is_file():
                _fail(f"文件不存在：{src}", as_json=want_json)
            with src.open("rb") as fp:
                r = cli.post(
                    f"{base}/doc/extract",
                    headers=headers,
                    files={"file": (src.name, fp, "application/octet-stream")},
                )
            if r.status_code != 200:
                _fail(f"提取失败 ({r.status_code})：{r.text}", as_json=want_json)
            payload = r.json()
            rendered = json.dumps(payload, ensure_ascii=False, indent=2) if want_json else str(payload.get("markdown") or "")
            _write_or_print(rendered, args.output)
            return 0

        if args.cmd == "archive-list":
            src = Path(args.input)
            if not src.is_file():
                _fail(f"文件不存在：{src}", as_json=want_json)
            with src.open("rb") as fp:
                r = cli.post(
                    f"{base}/doc/archive/list",
                    headers=headers,
                    files={"file": (src.name, fp, "application/octet-stream")},
                )
            if r.status_code != 200:
                _fail(f"归档列表获取失败 ({r.status_code})：{r.text}", as_json=want_json)
            _write_or_print(json.dumps(r.json(), ensure_ascii=False, indent=2), args.output)
            return 0

        if args.cmd == "archive-extract":
            src = Path(args.input)
            if not src.is_file():
                _fail(f"文件不存在：{src}", as_json=want_json)
            with src.open("rb") as fp:
                r = cli.post(
                    f"{base}/doc/archive/extract",
                    headers=headers,
                    data={"member": args.member, "response_mode": "binary"},
                    files={"file": (src.name, fp, "application/octet-stream")},
                )
            if r.status_code != 200:
                _fail(f"归档提取失败 ({r.status_code})：{r.text}", as_json=want_json)
            dst = Path(args.output)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(r.content)
            print(json.dumps({"ok": True, "output": str(dst), "size_bytes": len(r.content)}, ensure_ascii=False))
            return 0

        if args.cmd == "ocr":
            src = Path(args.input)
            if not src.is_file():
                _fail(f"文件不存在：{src}", as_json=want_json)
            with src.open("rb") as fp:
                r = cli.post(
                    f"{base}/vision/ocr",
                    headers=headers,
                    files={"file": (src.name, fp, "application/octet-stream")},
                )
            if r.status_code == 404:
                with src.open("rb") as fp:
                    r = cli.post(
                        f"{base}/ocr/extract",
                        headers=headers,
                        files={"file": (src.name, fp, "application/octet-stream")},
                    )
            if r.status_code != 200:
                _fail(f"OCR 识别失败 ({r.status_code})：{r.text}", as_json=want_json)
            payload = r.json()
            rendered = (
                json.dumps(payload, ensure_ascii=False, indent=2)
                if (want_json or args.output.endswith(".json"))
                else str(payload.get("markdown") or payload.get("text") or json.dumps(payload, ensure_ascii=False))
            )
            _write_or_print(rendered, args.output)
            return 0

        if args.cmd == "asr":
            src = Path(args.input)
            if not src.is_file():
                _fail(f"音频文件不存在：{src}", as_json=want_json)
            form_data = {"model": args.model}
            if args.language:
                form_data["language"] = args.language
            with src.open("rb") as fp:
                r = cli.post(
                    f"{base}/speech/v1/audio/transcriptions",
                    headers=headers,
                    data=form_data,
                    files={"file": (src.name, fp, "application/octet-stream")},
                )
            if r.status_code != 200:
                _fail(f"语音转写失败 ({r.status_code})：{r.text}", as_json=want_json)
            payload = r.json()
            rendered = (
                json.dumps(payload, ensure_ascii=False, indent=2)
                if (want_json or args.output.endswith(".json"))
                else str(payload.get("text") or "")
            )
            _write_or_print(rendered, args.output)
            return 0

        if args.cmd == "diarize":
            src = Path(args.input)
            if not src.is_file():
                _fail(f"会议音频文件不存在：{src}", as_json=want_json)
            with src.open("rb") as fp:
                r = cli.post(
                    f"{base}/speech/diarize",
                    headers=headers,
                    files={"file": (src.name, fp, "application/octet-stream")},
                )
            if r.status_code != 200:
                _fail(f"多人声纹分离转写失败 ({r.status_code})：{r.text}", as_json=want_json)
            payload = r.json()
            if want_json or args.output.endswith(".json"):
                rendered = json.dumps(payload, ensure_ascii=False, indent=2)
            else:
                segs = payload.get("segments") or []
                if segs:
                    lines = [
                        f"[{float(s.get('start', 0)):.1f}s - {float(s.get('end', 0)):.1f}s] {s.get('speaker', '发言人')}：{str(s.get('text', '')).strip()}"
                        for s in segs
                    ]
                    rendered = "\n".join(lines)
                else:
                    rendered = str(payload.get("text") or "")
            _write_or_print(rendered, args.output)
            return 0

        if args.cmd == "tts":
            tts_text = str(args.text_opt or args.text_pos or "").strip()
            if not tts_text:
                _fail("请提供待合成文本（位置参数或 --text）", as_json=want_json)
            r = cli.post(
                f"{base}/speech/v1/audio/speech",
                headers=headers,
                json={
                    "model": args.model,
                    "input": tts_text,
                    "voice": args.voice,
                    "response_format": args.format,
                },
            )
            if r.status_code != 200:
                _fail(f"语音合成失败 ({r.status_code})：{r.text[:500]}", as_json=want_json)
            dst = Path(args.output)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(r.content)
            print(json.dumps({"ok": True, "output": str(dst), "size_bytes": len(r.content)}, ensure_ascii=False))
            return 0

        if args.cmd == "image":
            img_prompt = str(args.prompt_opt or args.prompt_pos or "").strip()
            if not img_prompt:
                _fail("请提供图像画面描述词（位置参数或 --prompt）", as_json=want_json)
            req_body = {
                "model": args.model,
                "prompt": img_prompt,
                "response_format": "b64_json",
            }
            if args.size:
                req_body["size"] = args.size
            if args.width > 0:
                req_body["width"] = args.width
            if args.height > 0:
                req_body["height"] = args.height
            if args.steps > 0:
                req_body["num_inference_steps"] = args.steps
            if args.guidance > 0:
                req_body["guidance_scale"] = args.guidance
            endpoint_path = "/image/v1/images/generations"
            if args.input_image:
                src_p = Path(args.input_image)
                if not src_p.is_file():
                    _fail(f"找不到输入原图文件：{src_p}", as_json=want_json)
                req_body["image_base64"] = base64.b64encode(src_p.read_bytes()).decode("ascii")
                req_body["image_mime"] = mimetypes.guess_type(src_p.name)[0] or "image/png"
                endpoint_path = "/image/v1/images/edits"
            r = cli.post(f"{base}{endpoint_path}", headers=headers, json=req_body)
            if r.status_code == 404:
                if args.input_image:
                    r = cli.post(f"{base}/image_edit/v1/images/edits", headers=headers, json=req_body)
                else:
                    r = cli.post(f"{base}/images/v1/images/generations", headers=headers, json=req_body)
            if r.status_code != 200:
                _fail(f"图像生成失败 ({r.status_code})：{r.text}", as_json=want_json)
            payload = r.json()
            if args.output:
                items = payload.get("data") or []
                first_item = items[0] if items and isinstance(items[0], dict) else {}
                b64_val = first_item.get("b64_json") or payload.get("b64_json")
                if not b64_val:
                    _fail("图像生成响应未包含 b64_json 数据", as_json=want_json)
                img_bytes = base64.b64decode(b64_val)
                dst = Path(args.output)
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(img_bytes)
                print(json.dumps({"ok": True, "output": str(dst), "size_bytes": len(img_bytes)}, ensure_ascii=False))
                return 0
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "embed":
            inp_val = _parse_json_or_raw(args.text)
            req_body = {"model": args.model, "input": inp_val}
            r = cli.post(f"{base}/embedding/v1/embeddings", headers=headers, json=req_body)
            if r.status_code == 404:
                r = cli.post(f"{base}/llm/v1/embeddings", headers=headers, json=req_body)
            if r.status_code != 200:
                _fail(f"向量化调用失败 ({r.status_code})：{r.text}", as_json=want_json)
            rendered = json.dumps(r.json(), ensure_ascii=False, indent=2)
            _write_or_print(rendered, args.output)
            return 0

        if args.cmd == "rerank":
            req_body = {
                "model": args.model,
                "query": args.query,
                "documents": args.documents,
                "top_n": args.top_n,
            }
            r = cli.post(f"{base}/rerank/v1/rerank", headers=headers, json=req_body)
            if r.status_code == 404:
                r = cli.post(f"{base}/embedding/v1/rerank", headers=headers, json=req_body)
            if r.status_code != 200:
                _fail(f"重排序调用失败 ({r.status_code})：{r.text}", as_json=want_json)
            rendered = json.dumps(r.json(), ensure_ascii=False, indent=2)
            _write_or_print(rendered, args.output)
            return 0

        if args.cmd == "decide":
            state_val = _parse_json_or_raw(args.state)
            qs_dict = _normalize_decision_questions(args.questions, args.q_items)
            r = cli.post(
                f"{base}/decision/evaluate",
                headers=headers,
                json={
                    "state": state_val,
                    "questions": qs_dict,
                },
            )
            if r.status_code != 200:
                _fail(f"快速决策调用失败 ({r.status_code})：{r.text}", as_json=want_json)
            rendered = json.dumps(r.json(), ensure_ascii=False, indent=2)
            _write_or_print(rendered, args.output)
            return 0

        if args.cmd == "call":
            ep = args.endpoint.lstrip("/")
            req_headers = dict(headers)
            for h_item in args.extra_headers or []:
                if ":" not in h_item:
                    _fail(f"请求头格式非法（应为 'Key: Value'）：{h_item}", as_json=want_json)
                hk, hv = h_item.split(":", 1)
                if hk.strip():
                    req_headers[hk.strip()] = hv.strip()

            q_params: list[tuple[str, str]] = []
            for q_item in args.queries or []:
                if "=" in q_item:
                    qk, qv = q_item.split("=", 1)
                    q_params.append((qk.strip(), qv))
                elif q_item.strip():
                    q_params.append((q_item.strip(), ""))

            method = args.method.upper()
            open_files = []
            try:
                if args.forms:
                    form_data_map: dict[str, str] = {}
                    files_map: dict[str, tuple[str, Any, str]] = {}
                    for f_item in args.forms:
                        if "=" not in f_item:
                            _fail(f"表单字段格式非法（应为 key=val 或 key=@file）：{f_item}", as_json=want_json)
                        fk, fv = f_item.split("=", 1)
                        fk = fk.strip()
                        if fv.startswith("@") and len(fv) > 1:
                            f_path = Path(fv[1:])
                            if not f_path.is_file():
                                _fail(f"上传文件不存在：{f_path}", as_json=want_json)
                            f_obj = f_path.open("rb")
                            open_files.append(f_obj)
                            files_map[fk] = (f_path.name, f_obj, "application/octet-stream")
                        else:
                            form_data_map[fk] = fv
                    r = cli.request(
                        method,
                        f"{base}/{ep}",
                        params=q_params or None,
                        headers=req_headers,
                        data=form_data_map or None,
                        files=files_map or None,
                    )
                elif args.data:
                    raw_str = _read_arg_or_file(args.data)
                    try:
                        json_body = json.loads(raw_str)
                        r = cli.request(method, f"{base}/{ep}", params=q_params or None, headers=req_headers, json=json_body)
                    except json.JSONDecodeError:
                        req_headers.setdefault("Content-Type", "text/plain; charset=utf-8")
                        r = cli.request(
                            method,
                            f"{base}/{ep}",
                            params=q_params or None,
                            headers=req_headers,
                            content=raw_str.encode("utf-8"),
                        )
                else:
                    r = cli.request(method, f"{base}/{ep}", params=q_params or None, headers=req_headers)
            finally:
                for f_obj in open_files:
                    f_obj.close()

            if r.status_code >= 400:
                _fail(f"调用失败 ({r.status_code})：{r.text[:1000]}", as_json=want_json)

            ctype = (r.headers.get("content-type") or "").lower()
            is_json_resp = "json" in ctype
            if args.output and not is_json_resp and not want_json:
                dst = Path(args.output)
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(r.content)
                print(json.dumps({"ok": True, "status_code": r.status_code, "output": str(dst), "size_bytes": len(r.content)}, ensure_ascii=False))
                return 0
            try:
                parsed_resp = r.json()
                _write_or_print(json.dumps(parsed_resp, ensure_ascii=False, indent=2), args.output)
            except Exception:
                if want_json:
                    envelope = {
                        "ok": True,
                        "status_code": r.status_code,
                        "content_type": ctype,
                        "text": r.text,
                    }
                    _write_or_print(json.dumps(envelope, ensure_ascii=False, indent=2), args.output)
                else:
                    _write_or_print(r.text, args.output)
            return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
