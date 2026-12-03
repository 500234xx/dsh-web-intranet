#!/usr/bin/env python3
"""内网组织架构与全员花名册一键导入工具（Excel .xlsx / CSV -> POST /api/idp/sync）。

解析与模板生成逻辑统一复用 `deploy/platform/app/roster_import.py`，同时服务：
- 运营管理台网页一键上传（`POST /api/admin/idp/import-roster`）；
- Windows/Linux 离线 CLI 批量导入与预览。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
_PLATFORM_DIR = _REPO_ROOT / "deploy" / "platform"
if str(_PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(_PLATFORM_DIR))

from app.roster_import import (  # noqa: E402
    build_sync_payload_from_rows,
    generate_excel_template,
    generate_excel_template_bytes,
    load_roster_files,
    parse_roster_bytes,
)

__all__ = [
    "build_sync_payload_from_rows",
    "generate_excel_template",
    "generate_excel_template_bytes",
    "load_roster_files",
    "parse_roster_bytes",
    "push_sync_payload",
    "build_parser",
    "main",
]


def push_sync_payload(
    payload: dict[str, list[dict[str, Any]]],
    *,
    platform_url: str,
    token: str,
    batch_size: int = 200,
    timeout: float = 30.0,
) -> dict[str, int]:
    """将转换后的组织与人员数据分批推送至平台 POST /api/idp/sync。"""
    import httpx

    base = platform_url.rstrip("/")
    endpoint = base if base.endswith("/api/idp/sync") else f"{base}/api/idp/sync"
    headers = {"Authorization": f"token {token}", "Content-Type": "application/json"}

    pushed_orgs = 0
    pushed_users = 0
    with httpx.Client(timeout=timeout) as cli:
        orgs = payload.get("orgs") or []
        for i in range(0, len(orgs), batch_size):
            batch = orgs[i : i + batch_size]
            r = cli.post(endpoint, headers=headers, json={"op": "syncBizOrganization", "records": batch})
            if r.status_code != 200:
                raise RuntimeError(f"同步组织失败（HTTP {r.status_code}）: {r.text[:300]}")
            pushed_orgs += len(batch)

        users = payload.get("users") or []
        for i in range(0, len(users), batch_size):
            batch = users[i : i + batch_size]
            r = cli.post(endpoint, headers=headers, json={"op": "syncUser", "records": batch})
            if r.status_code != 200:
                raise RuntimeError(f"同步人员失败（HTTP {r.status_code}）: {r.text[:300]}")
            pushed_users += len(batch)

    return {"orgs": pushed_orgs, "users": pushed_users}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="内网组织架构与全员花名册一键导入工具（Excel/CSV -> POST /api/idp/sync）"
    )
    p.add_argument("--template", default="", help="生成空白 Excel 花名册模板到指定路径后退出")
    p.add_argument("--file", default="", help="输入花名册路径（.xlsx 或 .csv）")
    p.add_argument("--orgs", default="", help="可选：单独的组织机构 CSV 文件")
    p.add_argument("--users", default="", help="单独的人员花名册 CSV 文件")
    p.add_argument(
        "--platform-url",
        default="http://127.0.0.1:32102",
        help="平台地址（直连 http://127.0.0.1:32102 或经门户 http://<VIP>:31081/services/platform）",
    )
    p.add_argument(
        "--token-env",
        default="DSH_PLATFORM_API_TOKEN",
        help="读取服务令牌的环境变量名（默认 DSH_PLATFORM_API_TOKEN）",
    )
    p.add_argument("--batch-size", type=int, default=200)
    p.add_argument("--dry-run", action="store_true", help="仅转换并汇总统计，不发送 HTTP 请求")
    p.add_argument("--out", default="", help="可选：将转换后的标准同步 JSON 落盘供审阅")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.template:
        out_p = Path(args.template)
        generate_excel_template(out_p)
        print(f"[OK] 已生成标准花名册模板: {out_p}")
        return 0

    payload = load_roster_files(
        file_path=Path(args.file) if args.file else None,
        orgs_csv=Path(args.orgs) if args.orgs else None,
        users_csv=Path(args.users) if args.users else None,
    )
    print(f"==> 已解析组织 {len(payload['orgs'])} 条、人员 {len(payload['users'])} 条")

    if args.out:
        out_json = Path(args.out)
        out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"    已写出预览 JSON: {out_json}")

    if args.dry_run:
        print("[DRY-RUN] 未向平台推送。确认域账号与组织层级无误后去掉 --dry-run 执行正式导入。")
        return 0

    token = os.environ.get(args.token_env, "").strip()
    if not token:
        print(f"[ERROR] 环境变量 {args.token_env} 未设置，无法鉴权调用 /api/idp/sync。", file=sys.stderr)
        return 2

    res = push_sync_payload(
        payload,
        platform_url=args.platform_url,
        token=token,
        batch_size=max(1, args.batch_size),
    )
    print(f"[OK] 同步完成：组织 {res['orgs']} 条、人员 {res['users']} 条已入库（/ops 与 GET /api/idp/directory 即刻生效）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
