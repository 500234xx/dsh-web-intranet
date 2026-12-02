#!/usr/bin/env python3
"""重庆内网统一门户通讯录（信通分公司）组织树与人员只读同步 CLI（纯 Windows 离线直跑，无需 Docker）。

复用 deploy/platform/app/portal_org_sync.py（严格按 ADR 0007 附注处理 pId 陷阱与 400 抖动重试，
默认拉取信通分公司可见子树并过滤「项目厂商」，绝不拉取 extendInfo 手机等敏感列）。

用法示例：
  # 1) 交互输入 ISC 域账号口令（不回显不落盘），预览信通组织树与人员（不推库）
  python tools/sync_portal_org.py --dry-run --out xintong_preview.json

  # 2) 使用门户浏览器已登录的 JSESSIONID（从环境变量读取，严禁写命令行参数）
  set PORTAL_COOKIE=JSESSIONID=xxxx
  python tools/sync_portal_org.py --cookie-env PORTAL_COOKIE --dry-run

  # 3) 确认无误后推送至平台 POST /api/idp/sync（幂等按 ID 更新，不删其他手动维护组织/人员）
  set DSH_PLATFORM_API_TOKEN=<平台服务令牌>
  python tools/sync_portal_org.py --platform-url http://127.0.0.1:18000
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PLAT_DIR = REPO_ROOT / "deploy" / "platform"
if str(PLAT_DIR) not in sys.path:
    sys.path.insert(0, str(PLAT_DIR))

from app.portal_org_sync import (  # noqa: E402
    DEFAULT_ISC_BASE,
    DEFAULT_PORTAL_BASE,
    PortalSyncError,
    fetch_portal_org_tree_and_users,
)


def _push_to_platform(payload: dict, *, platform_url: str, token: str, batch_size: int = 200) -> dict[str, int]:
    import httpx

    base = platform_url.rstrip("/")
    endpoint = base if base.endswith("/api/idp/sync") else f"{base}/api/idp/sync"
    headers = {"Authorization": f"token {token}", "Content-Type": "application/json"}
    pushed_orgs = 0
    pushed_users = 0
    with httpx.Client(timeout=30.0) as cli:
        orgs = payload.get("orgs") or []
        for i in range(0, len(orgs), batch_size):
            batch = orgs[i : i + batch_size]
            r = cli.post(endpoint, headers=headers, json={"op": "syncBizOrganization", "records": batch})
            if r.status_code != 200:
                raise RuntimeError(f"推送组织失败（HTTP {r.status_code}）: {r.text[:300]}")
            pushed_orgs += len(batch)

        users = payload.get("users") or []
        for i in range(0, len(users), batch_size):
            batch = users[i : i + batch_size]
            r = cli.post(endpoint, headers=headers, json={"op": "syncUser", "records": batch})
            if r.status_code != 200:
                raise RuntimeError(f"推送人员失败（HTTP {r.status_code}）: {r.text[:300]}")
            pushed_users += len(batch)
    return {"orgs": pushed_orgs, "users": pushed_users}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="重庆内网门户通讯录（信通分公司）组织树与人员一键同步工具（纯只读、零敏感列、不覆写手动维护组织）"
    )
    p.add_argument("--portal-base", default=DEFAULT_PORTAL_BASE, help=f"内网门户根地址（默认 {DEFAULT_PORTAL_BASE}）")
    p.add_argument("--isc-base", default=DEFAULT_ISC_BASE, help=f"ISC 认证根地址（默认 {DEFAULT_ISC_BASE}）")
    p.add_argument("--cookie-env", default="", help="可选：存放门户 JSESSIONID/Cookie 的环境变量名（跳过 CAS 登录）")
    p.add_argument("--include-vendors", action="store_true", help="包含「项目厂商」子树（默认排除，仅同步信通单位）")
    p.add_argument("--orgs-only", action="store_true", help="仅同步组织树，暂不拉取人员分页")
    p.add_argument("--max-depth", type=int, default=6, help="组织树最大展开层级（默认 6）")
    p.add_argument("--dry-run", action="store_true", help="仅拉取并预览统计结果，不推送至平台")
    p.add_argument("--out", default="", help="可选：将转换后的标准同步 JSON 写出到本地文件供核对")
    p.add_argument("--platform-url", default="http://127.0.0.1:18000", help="平台地址（直连或经 /services/platform）")
    p.add_argument("--token-env", default="DSH_PLATFORM_API_TOKEN", help="平台服务令牌环境变量名")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    portal_cookie = os.environ.get(args.cookie_env, "").strip() if args.cookie_env else ""
    username = ""
    password = ""
    if not portal_cookie:
        username = os.environ.get("ISC_PROBE_USER", "").strip() or input("请输入 ISC 域账号: ").strip()
        password = os.environ.get("ISC_PROBE_PASS", "") or getpass.getpass("请输入 ISC 口令（不回显、不落盘）: ")

    print(f"==> 正在只读拉取门户通讯录组织树（{args.portal_base}，include_vendors={args.include_vendors}）...")
    try:
        res = fetch_portal_org_tree_and_users(
            portal_base=args.portal_base,
            isc_base=args.isc_base,
            portal_cookie=portal_cookie,
            username=username,
            password=password,
            include_vendors=bool(args.include_vendors),
            fetch_users=not bool(args.orgs_only),
            max_depth=max(1, args.max_depth),
        )
    except PortalSyncError as exc:
        print(f"[FAILED] 同步中止: {exc}", file=sys.stderr)
        return 1
    finally:
        password = ""
        portal_cookie = ""

    st = res["stats"]
    print(
        f"[OK] 拉取完成：组织 {st['orgs_count']} 个、人员 {st['users_count']} 人"
        f"（400 抖动重试 {st['retried_400_count']} 次，权限越界跳过 {st['skipped_branches_count']} 枝，"
        f"无域账号跳过 {st['skipped_users_no_login']} 人）"
    )
    if st["raw_user_keys_sample"]:
        print(f"    人员非敏感字段样例键：{st['raw_user_keys_sample']}")
    for o in res["orgs"][:15]:
        print(f"    - [{o['BIZORG_ID']}] {o['BIZORG_NAME']} (parent={o['PARENT_BIZORG_ID'] or 'ROOT'})")
    if len(res["orgs"]) > 15:
        print(f"    ... 其余 {len(res['orgs']) - 15} 个组织节点略")

    if args.out:
        out_p = Path(args.out)
        out_p.write_text(json.dumps({"orgs": res["orgs"], "users": res["users"]}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"    已写出预览 JSON: {out_p}")

    if args.dry_run:
        print("[DRY-RUN] 未写入平台库。核对无误后去掉 --dry-run 即可推送入库。")
        return 0

    token = os.environ.get(args.token_env, "").strip()
    if not token:
        print(f"[ERROR] 环境变量 {args.token_env} 未设置，无法推送 /api/idp/sync。", file=sys.stderr)
        return 2
    pushed = _push_to_platform(res, platform_url=args.platform_url, token=token)
    print(f"[OK] 已幂等写入平台库：组织 {pushed['orgs']} 条、人员 {pushed['users']} 条（其余手动维护组织与人员均完好保留）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
