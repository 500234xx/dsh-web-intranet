#!/usr/bin/env python3
"""内网组织架构与全员花名册一键导入工具（Excel .xlsx / CSV -> POST /api/idp/sync）。

同时服务平台底座（/ops 四级组织树与准入授权）及所有挂载业务应用（如督办模块调 GET /api/idp/directory）。
支持两种导入形态（Windows 离线开发包已内置 openpyxl + httpx，纯离线直接运行）：

1. 简易单表花名册（最省事，直接拿 HR/综合部 Excel 就能导）：
   只需「域账号、姓名、部门路径」三列（部门路径支持 `/` 或 `>` 分隔四级树，如
   `国网重庆市电力公司/信息通信分公司/数字平台架构中心/信息运维班`，多部门兼职用 `;` 或 `；` 分隔），
   脚本自动拆分并生成确定性稳定 `BIZORG_ID`，反复导入幂等不重复建树！

2. 标准双表（带官方 `BIZORG_ID`）：
   Excel 包含「组织机构」(orgs) 与「人员花名册」(users) 两个工作表，或通过 `--orgs` + `--users`
   传入两份 CSV，原样保留 ISC 官方 `BIZORG_ID` 与 `PARENT_BIZORG_ID`。

用法示例：
  # 1) 生成空白标准 Excel 模板（内含「简易人员花名册」和「组织机构/人员花名册」示例）
  python tools/import_org_roster.py --template roster_template.xlsx

  # 2) 本地预览转换结果（不发网络请求）
  python tools/import_org_roster.py --file 人员花名册.xlsx --dry-run --out sync_preview.json

  # 3) 推送至平台（通过环境变量传 DSH_PLATFORM_API_TOKEN，严禁在命令行写明文密钥）
  set DSH_PLATFORM_API_TOKEN=<平台服务令牌>
  python tools/import_org_roster.py --file 人员花名册.xlsx --platform-url http://127.0.0.1:18000
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# 中英文列名映射（兼容常见 HR / ISC / 通讯录导出表头）
_ORG_COL_ALIASES: dict[str, tuple[str, ...]] = {
    "BIZORG_ID": ("bizorg_id", "组织id", "部门id", "组织编号", "部门编号", "org_id", "id"),
    "BIZORG_NAME": ("bizorg_name", "组织名称", "部门名称", "名称", "org_name", "name"),
    "PARENT_BIZORG_ID": ("parent_bizorg_id", "上级组织id", "上级部门id", "父级id", "上级编号", "parent_id"),
    "BIZORG_CATLOG": ("bizorg_catlog", "组织分类", "catlog", "层级分类"),
    "BIZORG_TYPE": ("bizorg_type", "组织类型", "部门类型", "org_type", "type"),
    "BIZORG_CODE": ("bizorg_code", "单位编号", "组织代码", "org_code"),
    "SHORT_NAME": ("short_name", "简称", "部门简称"),
    "SORT_NO": ("sort_no", "排序", "排序号", "sort"),
    "BASE_ORG_CODE": ("base_org_code", "基准组织编码", "base_org_id"),
    "BIZORG_DESC": ("bizorg_desc", "描述", "说明"),
    "IS_DELETED": ("is_deleted", "是否删除"),
}

_USER_COL_ALIASES: dict[str, tuple[str, ...]] = {
    "USER_ID": ("user_id", "用户id", "人员id", "isc_user_id", "iscuserid"),
    "LOGIN_NAME": ("login_name", "域账号", "登录名", "登录账号", "账号", "iscadcode", "username"),
    "REAL_NAME": ("real_name", "姓名", "真实姓名", "中文姓名", "name"),
    "BIZORG_ID": ("bizorg_id", "部门id", "组织id", "所属部门id", "org_id", "org_ids"),
    "ORG_PATH": ("org_path", "部门路径", "组织路径", "所属部门", "单位及部门", "部门全路径", "兼职部门路径"),
    "EXTRA_ORG_PATHS": ("extra_org_paths", "兼职部门", "兼职组织路径", "其他部门"),
    "BASE_ORG_ID": ("base_org_id", "基准组织id", "baseorgid"),
    "POSITION_NAME": ("position_name", "岗位", "岗位名称", "position"),
    "POSITION_CODE": ("position_code", "岗位编码"),
    "DUTY": ("duty", "职务", "职级", "角色"),
    "EMPLOY_NO": ("employ_no", "工号", "员工编号", "employeeno"),
    "EMAIL": ("email", "邮箱", "电子邮箱", "邮件"),
    "MOBILE": ("mobile", "手机", "手机号", "联系电话", "phone"),
    "JOB": ("job", "职称", "专业"),
    "USER_STATUS": ("user_status", "状态", "账号状态"),
    "IS_DELETED": ("is_deleted", "是否删除"),
}

_COMPANY_SUFFIXES = ("公司", "分公司", "供电局", "电科院", "研究院", "电建集团", "总部", "本部")
_LEVEL_TYPES = ("省公司", "直属单位", "部门", "班组")


def _norm_header(h: Any) -> str:
    return re.sub(r"[\s_\-（）()]+", "", str(h or "").strip().lower())


def _build_col_map(headers: list[Any], aliases: dict[str, tuple[str, ...]]) -> dict[str, int]:
    norm_lookup: dict[str, str] = {}
    for canonical, alts in aliases.items():
        norm_lookup[_norm_header(canonical)] = canonical
        for a in alts:
            norm_lookup[_norm_header(a)] = canonical
    mapping: dict[str, int] = {}
    for idx, raw_h in enumerate(headers):
        key = norm_lookup.get(_norm_header(raw_h))
        if key and key not in mapping:
            mapping[key] = idx
    return mapping


def _cell_str(row: tuple[Any, ...] | list[Any], idx: int | None) -> str:
    if idx is None or idx >= len(row) or row[idx] is None:
        return ""
    val = row[idx]
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    return str(val).strip()


def _stable_org_id(canonical_path: str) -> str:
    digest = hashlib.sha1(canonical_path.encode("utf-8")).hexdigest()[:10]
    return f"org-{digest}"


def _infer_catlog_and_type(name: str, depth: int) -> tuple[str, str]:
    if depth <= 1 or (depth == 2 and name.endswith(_COMPANY_SUFFIXES)):
        cat = "1"
    else:
        cat = "2"
    typ = _LEVEL_TYPES[min(depth - 1, len(_LEVEL_TYPES) - 1)]
    return cat, typ


def _split_paths(raw: str) -> list[str]:
    if not raw:
        return []
    parts = re.split(r"[;；\n]+", raw.strip())
    return [p.strip() for p in parts if p.strip()]


def _split_segments(path_str: str) -> list[str]:
    segs = [s.strip() for s in re.split(r"[/\\>｜|]+", path_str.strip()) if s.strip()]
    return segs


def _read_csv_rows(path: Path) -> list[list[str]]:
    for enc in ("utf-8-sig", "gb18030", "utf-8"):
        try:
            with path.open("r", encoding=enc, newline="") as fh:
                return [row for row in csv.reader(fh) if any(c.strip() for c in row)]
        except UnicodeDecodeError:
            continue
    raise ValueError(f"无法解码 CSV 文件: {path}")


def _read_xlsx_sheets(path: Path) -> dict[str, list[list[Any]]]:
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    out: dict[str, list[list[Any]]] = {}
    try:
        for name in wb.sheetnames:
            ws = wb[name]
            rows: list[list[Any]] = []
            for row in ws.iter_rows(values_only=True):
                if any(c is not None and str(c).strip() != "" for c in row):
                    rows.append(list(row))
            if rows:
                out[name] = rows
    finally:
        wb.close()
    return out


def build_sync_payload_from_rows(
    *,
    org_rows: list[list[Any]] | None = None,
    user_rows: list[list[Any]],
    update_date: str = "",
) -> dict[str, list[dict[str, Any]]]:
    """将表格行转换为标准 `syncBizOrganization` + `syncUser` 同步载荷（幂等、支持自动拆四级树）。"""
    ts = update_date or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    orgs_by_id: dict[str, dict[str, Any]] = {}
    org_order = 1

    if org_rows and len(org_rows) >= 2:
        omap = _build_col_map(org_rows[0], _ORG_COL_ALIASES)
        if "BIZORG_ID" not in omap or "BIZORG_NAME" not in omap:
            raise ValueError("组织表缺少必填列：BIZORG_ID（组织ID）与 BIZORG_NAME（组织名称）")
        for row in org_rows[1:]:
            oid = _cell_str(row, omap.get("BIZORG_ID"))
            oname = _cell_str(row, omap.get("BIZORG_NAME"))
            if not oid or not oname:
                continue
            parent_id = _cell_str(row, omap.get("PARENT_BIZORG_ID"))
            catlog = _cell_str(row, omap.get("BIZORG_CATLOG"))
            if not catlog:
                catlog = "1" if (not parent_id or oname.endswith(_COMPANY_SUFFIXES)) else "2"
            orgs_by_id[oid] = {
                "BIZORG_ID": oid,
                "BIZORG_NAME": oname,
                "PARENT_BIZORG_ID": parent_id,
                "BIZORG_CATLOG": catlog,
                "BIZORG_TYPE": _cell_str(row, omap.get("BIZORG_TYPE")) or ("单位" if catlog == "1" else "部门"),
                "BIZORG_CODE": _cell_str(row, omap.get("BIZORG_CODE")),
                "SHORT_NAME": _cell_str(row, omap.get("SHORT_NAME")) or oname,
                "SORT_NO": _cell_str(row, omap.get("SORT_NO")) or str(org_order),
                "BASE_ORG_CODE": _cell_str(row, omap.get("BASE_ORG_CODE")),
                "BIZORG_DESC": _cell_str(row, omap.get("BIZORG_DESC")),
                "IS_DELETED": "1" if _cell_str(row, omap.get("IS_DELETED")) == "1" else "0",
                "UPDATE_DATE": ts,
            }
            org_order += 1

    if not user_rows or len(user_rows) < 2:
        raise ValueError("人员表为空或缺少数据行")
    umap = _build_col_map(user_rows[0], _USER_COL_ALIASES)
    if "LOGIN_NAME" not in umap or "REAL_NAME" not in umap:
        raise ValueError("人员表缺少必填列：LOGIN_NAME（域账号）与 REAL_NAME（姓名）")
    if "BIZORG_ID" not in umap and "ORG_PATH" not in umap:
        raise ValueError("人员表至少需要 BIZORG_ID（部门ID）或 ORG_PATH（部门路径）两列之一")

    users_out: list[dict[str, Any]] = []
    seen_logins: set[str] = set()

    def _ensure_path_orgs(path_str: str) -> str:
        nonlocal org_order
        segs = _split_segments(path_str)
        if not segs:
            return ""
        parent_id = ""
        cur_parts: list[str] = []
        last_id = ""
        for depth, seg in enumerate(segs, start=1):
            cur_parts.append(seg)
            canonical = "/".join(cur_parts)
            oid = _stable_org_id(canonical)
            if oid not in orgs_by_id:
                cat, typ = _infer_catlog_and_type(seg, depth)
                orgs_by_id[oid] = {
                    "BIZORG_ID": oid,
                    "BIZORG_NAME": seg,
                    "PARENT_BIZORG_ID": parent_id,
                    "BIZORG_CATLOG": cat,
                    "BIZORG_TYPE": typ,
                    "BIZORG_CODE": "",
                    "SHORT_NAME": seg,
                    "SORT_NO": str(org_order),
                    "BASE_ORG_CODE": "",
                    "BIZORG_DESC": canonical,
                    "IS_DELETED": "0",
                    "UPDATE_DATE": ts,
                }
                org_order += 1
            parent_id = oid
            last_id = oid
        return last_id

    for row in user_rows[1:]:
        login = _cell_str(row, umap.get("LOGIN_NAME"))
        real_name = _cell_str(row, umap.get("REAL_NAME"))
        if not login or not real_name:
            continue
        if login in seen_logins:
            continue
        seen_logins.add(login)

        org_ids: list[str] = []
        raw_oid = _cell_str(row, umap.get("BIZORG_ID"))
        if raw_oid:
            for item in re.split(r"[,，;；\s]+", raw_oid):
                if item.strip() and item.strip() not in org_ids:
                    org_ids.append(item.strip())

        for col_key in ("ORG_PATH", "EXTRA_ORG_PATHS"):
            raw_path = _cell_str(row, umap.get(col_key))
            for p_str in _split_paths(raw_path):
                leaf_id = _ensure_path_orgs(p_str)
                if leaf_id and leaf_id not in org_ids:
                    org_ids.append(leaf_id)

        uid = _cell_str(row, umap.get("USER_ID")) or f"u-{login}"
        base_oid = _cell_str(row, umap.get("BASE_ORG_ID")) or (org_ids[0] if org_ids else "")
        raw_status = _cell_str(row, umap.get("USER_STATUS")).lower()
        user_status = "0" if raw_status in ("0", "disabled", "停用", "离职", "禁用") else "1"
        is_del = "1" if _cell_str(row, umap.get("IS_DELETED")) == "1" else "0"

        users_out.append({
            "USER_ID": uid,
            "LOGIN_NAME": login,
            "REAL_NAME": real_name,
            "USER_STATUS": user_status,
            "BIZORG_ID": org_ids if len(org_ids) > 1 else (org_ids[0] if org_ids else ""),
            "BASE_ORG_ID": base_oid,
            "POSITION_NAME": _cell_str(row, umap.get("POSITION_NAME")),
            "POSITION_CODE": _cell_str(row, umap.get("POSITION_CODE")),
            "DUTY": _cell_str(row, umap.get("DUTY")),
            "EMPLOY_NO": _cell_str(row, umap.get("EMPLOY_NO")),
            "EMAIL": _cell_str(row, umap.get("EMAIL")),
            "MOBILE": _cell_str(row, umap.get("MOBILE")),
            "JOB": _cell_str(row, umap.get("JOB")),
            "IS_DELETED": is_del,
            "UPDATE_DATE": ts,
        })

    return {"orgs": list(orgs_by_id.values()), "users": users_out}


def load_roster_files(
    *,
    file_path: Path | None = None,
    orgs_csv: Path | None = None,
    users_csv: Path | None = None,
    update_date: str = "",
) -> dict[str, list[dict[str, Any]]]:
    """从单个 Excel（单表路径或双表）或 CSV 文件构建标准同步载荷。"""
    if orgs_csv or users_csv:
        if not users_csv:
            raise ValueError("使用 CSV 导入时必须提供 --users")
        o_rows = _read_csv_rows(orgs_csv) if orgs_csv else None
        u_rows = _read_csv_rows(users_csv)
        return build_sync_payload_from_rows(org_rows=o_rows, user_rows=u_rows, update_date=update_date)

    if not file_path:
        raise ValueError("请提供 --file（.xlsx/.csv）或 --users（.csv）")
    suffix = file_path.suffix.lower()
    if suffix == ".csv":
        return build_sync_payload_from_rows(
            org_rows=None, user_rows=_read_csv_rows(file_path), update_date=update_date
        )
    if suffix in (".xlsx", ".xlsm"):
        sheets = _read_xlsx_sheets(file_path)
        if not sheets:
            raise ValueError(f"Excel 文件无有效工作表: {file_path}")
        org_rows = None
        user_rows = None
        for sname, rows in sheets.items():
            low = sname.strip().lower()
            omap = _build_col_map(rows[0], _ORG_COL_ALIASES)
            umap = _build_col_map(rows[0], _USER_COL_ALIASES)
            if ("LOGIN_NAME" in umap and "REAL_NAME" in umap) or any(
                k in low for k in ("人员", "花名册", "user", "staff")
            ):
                if "LOGIN_NAME" in umap and "REAL_NAME" in umap and user_rows is None:
                    user_rows = rows
                    continue
            if ("BIZORG_ID" in omap and "BIZORG_NAME" in omap) or any(
                k in low for k in ("组织", "部门", "org")
            ):
                if "BIZORG_ID" in omap and "BIZORG_NAME" in omap and org_rows is None:
                    org_rows = rows
        if user_rows is None:
            raise ValueError("Excel 中未找到含「域账号(LOGIN_NAME)+姓名(REAL_NAME)」的人员工作表")
        return build_sync_payload_from_rows(org_rows=org_rows, user_rows=user_rows, update_date=update_date)
    raise ValueError(f"不支持的文件格式: {file_path.suffix}（仅支持 .xlsx / .csv）")


def generate_excel_template(out_path: Path) -> None:
    """生成开箱即用的组织与人员花名册 Excel 模板（含单表路径示例与双表标准示例）。"""
    import openpyxl

    wb = openpyxl.Workbook()
    ws_flat = wb.active
    ws_flat.title = "人员花名册"
    ws_flat.append(["域账号", "姓名", "部门路径", "兼职部门", "岗位", "职务", "工号", "邮箱", "手机号", "状态"])
    ws_flat.append([
        "dengjunlin",
        "邓钧霖",
        "国网重庆市电力公司/信息通信分公司/数字平台架构中心",
        "国网重庆市电力公司/信息通信分公司/综合管理部",
        "智能体平台系统管理员",
        "系统管理员",
        "CQ10004",
        "dengjunlin@cq.sgcc.com.cn",
        "",
        "1",
    ])
    ws_flat.append([
        "chengxiao",
        "程晓",
        "国网重庆市电力公司/信息通信分公司/数字平台架构中心/信息运维班",
        "",
        "数字平台架构中心专责",
        "专责",
        "CQ10014",
        "chengxiao@cq.sgcc.com.cn",
        "",
        "1",
    ])

    ws_org = wb.create_sheet("组织机构_可选带官方ID")
    ws_org.append(["BIZORG_ID", "BIZORG_NAME", "PARENT_BIZORG_ID", "BIZORG_CATLOG", "BIZORG_TYPE", "SORT_NO"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)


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
    p.add_argument("--users", default="", help="可选：单独的人员花名册 CSV 文件")
    p.add_argument(
        "--platform-url",
        default="http://127.0.0.1:18000",
        help="平台地址（直连 http://127.0.0.1:18000 或经门户 http://IP:8000/services/platform）",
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
