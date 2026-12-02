#!/usr/bin/env python3
"""dsh-open —— 渝电光明开放公共能力网关命令行客户端（同时内置 soffice 透明远端转换桥接）。

- 在个人工作台容器内默认免密钥连接本机内存令牌回环代理（http://127.0.0.1:18935/api/open/v1）；
- 在外部服务器或本地办公电脑可通过 DSH_OPEN_API_URL 与 DSH_OPEN_API_KEY (ak-...) 调用同一套开放接口。
"""

from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import sys
import httpx

DEFAULT_OPEN_URL = "http://127.0.0.1:18935/api/open/v1"


def _client_config() -> tuple[str, dict[str, str]]:
    base = (os.environ.get("DSH_OPEN_API_URL") or DEFAULT_OPEN_URL).rstrip("/")
    headers: dict[str, str] = {}
    api_key = (os.environ.get("DSH_OPEN_API_KEY") or "").strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return base, headers


def _fail(msg: str, code: int = 1) -> "NoReturn":  # type: ignore[name-defined]
    print(f"[dsh-open] {msg}", file=sys.stderr)
    sys.exit(code)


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

    parser = argparse.ArgumentParser(prog="dsh-open", description="渝电光明统一开放公共能力网关 CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("catalog", help="查询当前开放公共能力目录与在线状态")

    p_conv = sub.add_parser("convert", help="调用公共文档服务执行格式转换或 PDF/Office 逐页转 PNG")
    p_conv.add_argument("input", help="待转换本地文件路径")
    p_conv.add_argument("--to", required=True, choices=["pdf", "docx", "xlsx", "pptx", "png_pages"], help="目标格式")
    p_conv.add_argument("-o", "--output", default="", help="输出文件或目录路径")
    p_conv.add_argument("--dpi", type=int, default=150, help="png_pages 渲染 DPI（72~300）")
    p_conv.add_argument("--pages", default="", help="可选页码范围，如 1-3,5")

    p_ext = sub.add_parser("extract", help="提取文档（含旧版 .doc/.xls/.ppt/PDF）结构化 Markdown 与表格 JSON")
    p_ext.add_argument("input", help="待提取本地文件路径")
    p_ext.add_argument("--json", action="store_true", help="输出完整 JSON（含 tables 与 chunks）")
    p_ext.add_argument("-o", "--output", default="", help="可选输出文件路径")

    p_alist = sub.add_parser("archive-list", help="列出 .rar / .7z / .zip 归档包成员清单")
    p_alist.add_argument("input", help="归档文件路径")

    p_aext = sub.add_parser("archive-extract", help="从 .rar / .7z / .zip 安全流式提取单个成员")
    p_aext.add_argument("input", help="归档文件路径")
    p_aext.add_argument("member", help="归档内部成员路径")
    p_aext.add_argument("-o", "--output", required=True, help="提取保存路径")

    p_call = sub.add_parser("call", help="通用调用任意开放公共服务 REST 子路径（如 idp/directory）")
    p_call.add_argument("endpoint", help="服务路径，如 idp/directory 或 llm/models")
    p_call.add_argument("-X", "--method", default="GET", choices=["GET", "POST"])
    p_call.add_argument("-d", "--data", default="", help="可选 JSON 请求体字符串")

    args = parser.parse_args(raw_argv)
    base, headers = _client_config()

    with httpx.Client(timeout=120.0, trust_env=False) as cli:
        if args.cmd == "catalog":
            r = cli.get(f"{base}/catalog", headers=headers)
            if r.status_code != 200:
                _fail(f"查询失败 ({r.status_code})：{r.text}")
            print(json.dumps(r.json(), ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "convert":
            src = Path(args.input)
            if not src.is_file():
                _fail(f"文件不存在：{src}")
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
                _fail(f"转换失败 ({r.status_code})：{r.text}")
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
                _fail(f"文件不存在：{src}")
            with src.open("rb") as fp:
                r = cli.post(
                    f"{base}/doc/extract",
                    headers=headers,
                    files={"file": (src.name, fp, "application/octet-stream")},
                )
            if r.status_code != 200:
                _fail(f"提取失败 ({r.status_code})：{r.text}")
            payload = r.json()
            rendered = json.dumps(payload, ensure_ascii=False, indent=2) if args.json else str(payload.get("markdown") or "")
            if args.output:
                out_p = Path(args.output)
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_text(rendered, encoding="utf-8")
            else:
                print(rendered)
            return 0

        if args.cmd == "archive-list":
            src = Path(args.input)
            if not src.is_file():
                _fail(f"文件不存在：{src}")
            with src.open("rb") as fp:
                r = cli.post(
                    f"{base}/doc/archive/list",
                    headers=headers,
                    files={"file": (src.name, fp, "application/octet-stream")},
                )
            if r.status_code != 200:
                _fail(f"归档列表获取失败 ({r.status_code})：{r.text}")
            print(json.dumps(r.json(), ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "archive-extract":
            src = Path(args.input)
            if not src.is_file():
                _fail(f"文件不存在：{src}")
            with src.open("rb") as fp:
                r = cli.post(
                    f"{base}/doc/archive/extract",
                    headers=headers,
                    data={"member": args.member, "response_mode": "binary"},
                    files={"file": (src.name, fp, "application/octet-stream")},
                )
            if r.status_code != 200:
                _fail(f"归档提取失败 ({r.status_code})：{r.text}")
            dst = Path(args.output)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(r.content)
            print(json.dumps({"ok": True, "output": str(dst), "size_bytes": len(r.content)}, ensure_ascii=False))
            return 0

        if args.cmd == "call":
            ep = args.endpoint.lstrip("/")
            if args.method == "GET":
                r = cli.get(f"{base}/{ep}", headers=headers)
            else:
                body = json.loads(args.data) if args.data else {}
                r = cli.post(f"{base}/{ep}", headers=headers, json=body)
            if r.status_code >= 400:
                _fail(f"调用失败 ({r.status_code})：{r.text}")
            print(json.dumps(r.json(), ensure_ascii=False, indent=2))
            return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
