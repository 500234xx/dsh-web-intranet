"""共享组织架构与人员花名册（Excel .xlsx / CSV）解析与标准模板生成层。

供平台 Web 运营管理台（`POST /api/admin/idp/import-roster`、`GET /api/admin/idp/roster-template`）
与离线命令行脚本（`tools/import_org_roster.py`）同源复用，零重复解析逻辑。
"""

from __future__ import annotations

import csv
import hashlib
import io
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# 共享模板视觉常量（支持通过环境变量 DSH_BRAND_PRIMARY_HEX 动态覆盖品牌主色）
DEFAULT_TEMPLATE_HEADER_HEX = "006B5B"
DEFAULT_TEMPLATE_NOTE_BG_HEX = "EEF6F4"
DEFAULT_TEMPLATE_FONT_NAME = "Microsoft YaHei"

VALID_USERNAME_RE = re.compile(r"^[A-Za-z0-9._@-]{1,128}$")
CLEAR_GRANT_TOKENS = frozenset({"清空", "clear", "none"})
_DELIMITED_SPLIT_RE = re.compile(r"[,，;；\s\n]+")
_DELIMITED_PIPE_SPLIT_RE = re.compile(r"[,，;；|\s\n]+")


def split_delimited_tokens(raw: str, *, include_pipe: bool = False) -> list[str]:
    """按半角/全角逗号、分号、空白及换行切分标识符并保序去重（供 Excel 导入与开放网关共用）。"""
    text_val = str(raw or "").strip()
    if not text_val:
        return []
    pat = _DELIMITED_PIPE_SPLIT_RE if include_pipe else _DELIMITED_SPLIT_RE
    out: list[str] = []
    seen: set[str] = set()
    for tok in pat.split(text_val):
        clean = tok.strip()
        if clean and clean not in seen:
            seen.add(clean)
            out.append(clean)
    return out


def _resolve_template_hex(color_hex: str | None = None, fallback: str = DEFAULT_TEMPLATE_HEADER_HEX) -> str:
    raw = str(color_hex or os.environ.get("DSH_BRAND_PRIMARY_HEX") or fallback).strip().lstrip("#")
    if re.fullmatch(r"[0-9A-Fa-f]{6}", raw):
        return raw.upper()
    return fallback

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


def _strip_header_hint(h: Any) -> str:
    no_hint = re.sub(r"[（(][^）)]*[）)]", "", str(h or "").strip())
    return _norm_header(no_hint)


def _build_col_map(headers: list[Any], aliases: dict[str, tuple[str, ...]]) -> dict[str, int]:
    norm_lookup: dict[str, str] = {}
    for canonical, alts in aliases.items():
        norm_lookup[_norm_header(canonical)] = canonical
        for a in alts:
            norm_lookup[_norm_header(a)] = canonical
    mapping: dict[str, int] = {}
    for idx, raw_h in enumerate(headers):
        key = norm_lookup.get(_norm_header(raw_h)) or norm_lookup.get(_strip_header_hint(raw_h))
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
    return [s.strip() for s in re.split(r"[/\\>｜|]+", path_str.strip()) if s.strip()]


def _read_csv_bytes(raw_bytes: bytes) -> list[list[str]]:
    for enc in ("utf-8-sig", "gb18030", "utf-8"):
        try:
            text_body = raw_bytes.decode(enc)
            return [row for row in csv.reader(io.StringIO(text_body, newline="")) if any(c.strip() for c in row)]
        except UnicodeDecodeError:
            continue
    raise ValueError("无法解码 CSV 文件（请保存为 UTF-8 或 GB18030 编码）")


def _read_xlsx_bytes(raw_bytes: bytes) -> dict[str, list[list[Any]]]:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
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


def parse_roster_bytes(
    *,
    filename: str,
    content: bytes,
    update_date: str = "",
) -> dict[str, list[dict[str, Any]]]:
    """从上传的 `.xlsx` / `.xlsm` / `.csv` 原始字节构建标准同步载荷。"""
    if not content:
        raise ValueError("上传的花名册文件为空")
    suffix = Path(str(filename or "roster.xlsx")).suffix.lower()
    if suffix == ".csv":
        return build_sync_payload_from_rows(
            org_rows=None, user_rows=_read_csv_bytes(content), update_date=update_date
        )
    if suffix in (".xlsx", ".xlsm"):
        sheets = _read_xlsx_bytes(content)
        if not sheets:
            raise ValueError("Excel 文件无有效工作表")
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
    raise ValueError(f"不支持的文件格式: {suffix or '未知'}（仅支持 .xlsx / .csv）")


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
        o_rows = _read_csv_bytes(orgs_csv.read_bytes()) if orgs_csv else None
        u_rows = _read_csv_bytes(users_csv.read_bytes())
        return build_sync_payload_from_rows(org_rows=o_rows, user_rows=u_rows, update_date=update_date)

    if not file_path:
        raise ValueError("请提供 --file（.xlsx/.csv）或 --users（.csv）")
    return parse_roster_bytes(
        filename=file_path.name,
        content=file_path.read_bytes(),
        update_date=update_date,
    )


def generate_excel_template_bytes() -> bytes:
    """生成开箱即用的组织与人员花名册 Excel 模板二进制字节流。"""
    import openpyxl

    wb = openpyxl.Workbook()
    ws_flat = wb.active
    ws_flat.title = "人员花名册"
    ws_flat.append(["域账号", "姓名", "部门路径", "兼职部门", "岗位", "职务", "工号", "邮箱", "手机号", "状态"])
    ws_flat.append([
        "zhangsan",
        "张三",
        "示例电力公司/示例分公司/数字平台中心",
        "示例电力公司/示例分公司/综合管理部",
        "智能体平台系统管理员",
        "系统管理员",
        "EMP10001",
        "zhangsan@example.local",
        "",
        "1",
    ])
    ws_flat.append([
        "lisi",
        "李四",
        "示例电力公司/示例分公司/数字平台中心/信息运维班",
        "",
        "数字平台中心专责",
        "专责",
        "EMP10002",
        "lisi@example.local",
        "",
        "1",
    ])

    ws_org = wb.create_sheet("组织机构_可选带官方ID")
    ws_org.append(["BIZORG_ID", "BIZORG_NAME", "PARENT_BIZORG_ID", "BIZORG_CATLOG", "BIZORG_TYPE", "SORT_NO"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def generate_excel_template(out_path: Path) -> None:
    """写出标准组织与人员花名册 Excel 模板到指定路径。"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(generate_excel_template_bytes())


# ---- 「渝电小信」以用户为中心的一表批量导入与双 Sheet 模板 ----

_USER_PERM_COL_ALIASES: dict[str, tuple[str, ...]] = {
    "USERNAME": ("登录账号", "域账号", "账号", "用户名", "login_name", "username", "iscadcode"),
    "REAL_NAME": ("姓名", "真实姓名", "中文姓名", "real_name", "name"),
    "UNIT_NAME": ("所属单位", "单位", "公司", "单位名称", "company_name", "unit_name"),
    "DEPT_NAME": ("所属部门", "部门", "部门名称", "处室", "班组", "dept", "dept_name"),
    "POSITION": ("岗位", "岗位名称", "职务", "position", "position_name", "duty"),
    "ALLOWED": (
        "允许登录平台(是/否)",
        "允许登录平台（是/否）",
        "允许登录平台",
        "允许登录",
        "登录准入",
        "是否允许登录",
        "allowed",
    ),
    "GRANTED_ITEMS": (
        "授权能力id清单",
        "授权能力清单",
        "授权能力id",
        "可用能力id清单",
        "授权场景与能力",
        "granted_items",
        "items",
    ),
}

_VALID_USERNAME_RE = VALID_USERNAME_RE
_TRUE_TOKENS = {"是", "1", "true", "yes", "y", "允许", "开通", "启用"}
_FALSE_TOKENS = {"否", "0", "false", "no", "n", "禁止", "拦截", "关闭", "停用"}


def generate_user_permissions_template_bytes(
    catalog_items: list[dict[str, Any]] | None = None,
    *,
    header_color: str | None = None,
) -> bytes:
    """生成『以用户为中心』双 Sheet 标准授权导入模板（.xlsx）：
    - Sheet 1：用户与权限导入表（登录账号 | 姓名 | 所属单位 | 所属部门 | 岗位 | 允许登录平台(是/否) | 授权能力ID清单）
    - Sheet 2：只读参考表《当前平台已接入场景与能力字典》与填写规则说明
    """
    import openpyxl
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = openpyxl.Workbook()
    ws_users = wb.active
    ws_users.title = "用户与权限导入"

    primary_hex = _resolve_template_hex(header_color)
    hdr_fill = PatternFill(fill_type="solid", start_color=primary_hex, end_color=primary_hex)
    note_fill = PatternFill(
        fill_type="solid",
        start_color=DEFAULT_TEMPLATE_NOTE_BG_HEX,
        end_color=DEFAULT_TEMPLATE_NOTE_BG_HEX,
    )
    hdr_font = Font(name=DEFAULT_TEMPLATE_FONT_NAME, size=11, bold=True, color="FFFFFF")
    body_font = Font(name=DEFAULT_TEMPLATE_FONT_NAME, size=10)
    note_font = Font(name=DEFAULT_TEMPLATE_FONT_NAME, size=10, bold=True, color=primary_hex)

    headers_s1 = [
        "登录账号",
        "姓名",
        "所属单位",
        "所属部门",
        "岗位",
        "允许登录平台(是/否)",
        "授权能力ID清单（留空=保留原授权，填「清空」=清除全部）",
    ]
    ws_users.append(headers_s1)
    for col_idx in range(1, len(headers_s1) + 1):
        cell = ws_users.cell(row=1, column=col_idx)
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws_users.cell(row=1, column=7).comment = Comment(
        "填写规则：\n"
        "1. 留空 = 保留该员工原有授权不变；\n"
        "2. 填写「清空」（或 CLEAR / NONE）= 清除全部指定授权；\n"
        "3. 填写能力ID（可用逗号/分号/空格分隔，对照 Sheet 2 字典）= 覆写替换为所填能力ID清单。",
        "平台模板说明",
    )

    sample_item_id = ""
    for it in catalog_items or []:
        if str(it.get("visibility_mode") or "") != "public" and it.get("item"):
            sample_item_id = str(it["item"])
            break
    if not sample_item_id and catalog_items:
        sample_item_id = str(catalog_items[0].get("item") or "")

    sample_rows = [
        [
            "zhangsan",
            "张三",
            "示例单位A",
            "示例业务部门",
            "业务专责",
            "是",
            sample_item_id,
        ],
        [
            "lisi",
            "李四",
            "示例单位B",
            "示例职能部门",
            "数据分析师",
            "是",
            "",
        ],
        [
            "wangwu",
            "王五",
            "示例单位B",
            "示例运维部门",
            "运维专责",
            "是",
            "清空",
        ],
    ]
    for r_vals in sample_rows:
        ws_users.append(r_vals)
        for col_idx in range(1, len(headers_s1) + 1):
            ws_users.cell(row=ws_users.max_row, column=col_idx).font = body_font

    widths_s1 = [18, 14, 24, 22, 18, 22, 54]
    for idx, w in enumerate(widths_s1, start=1):
        ws_users.column_dimensions[openpyxl.utils.get_column_letter(idx)].width = w

    ws_dict = wb.create_sheet("当前平台已接入场景与能力字典")
    headers_s2 = ["能力ID", "能力名称", "能力分类", "可见范围", "默认启用", "归口部门", "功能说明"]
    ws_dict.append(headers_s2)
    for col_idx in range(1, len(headers_s2) + 1):
        cell = ws_dict.cell(row=1, column=col_idx)
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    cat_labels = {
        "app": "业务应用",
        "plugin": "工作台插件",
        "preset": "数字员工",
        "skill": "专业技能",
        "mcp": "连接器(MCP)",
    }
    for it in catalog_items or []:
        vis = "全员公开(public)" if str(it.get("visibility_mode") or "public") == "public" else "指定人员授权(assigned)"
        ws_dict.append(
            [
                str(it.get("item") or ""),
                str(it.get("title") or ""),
                cat_labels.get(str(it.get("category") or ""), str(it.get("category") or "")),
                vis,
                "是" if it.get("default_enabled") else "否",
                str(it.get("owner_dept") or ""),
                str(it.get("description") or "")[:200],
            ]
        )
        for col_idx in range(1, len(headers_s2) + 1):
            ws_dict.cell(row=ws_dict.max_row, column=col_idx).font = body_font

    ws_dict.append([])
    ws_dict.append(
        [
            "填写规则说明",
            "留空=保留原有授权不变；填写「清空」（或 CLEAR / NONE）=清除全部指定授权；填写能力ID清单（逗号/分号/空格分隔）=覆写替换为所填授权。",
            "",
            "",
            "",
            "",
            "",
        ]
    )
    note_row_idx = ws_dict.max_row
    ws_dict.merge_cells(start_row=note_row_idx, start_column=2, end_row=note_row_idx, end_column=7)
    ws_dict.cell(row=note_row_idx, column=1).font = note_font
    ws_dict.cell(row=note_row_idx, column=1).fill = note_fill
    for col_idx in range(2, len(headers_s2) + 1):
        nc = ws_dict.cell(row=note_row_idx, column=col_idx)
        nc.font = body_font
        nc.fill = note_fill

    widths_s2 = [34, 24, 16, 22, 12, 22, 52]
    for idx, w in enumerate(widths_s2, start=1):
        ws_dict.column_dimensions[openpyxl.utils.get_column_letter(idx)].width = w
    ws_dict.protection.sheet = True

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def parse_user_permissions_excel_bytes(
    *,
    filename: str,
    content: bytes,
    valid_item_ids: set[str] | None = None,
) -> dict[str, Any]:
    """解析『用户与权限导入』Excel/CSV，严格不自动派生任何假 orgs，返回有效行与逐行错误明细。"""
    if not content:
        raise ValueError("上传的导入文件为空")
    suffix = Path(str(filename or "users.xlsx")).suffix.lower()
    target_rows: list[list[Any]] | None = None
    if suffix == ".csv":
        target_rows = _read_csv_bytes(content)
    elif suffix in (".xlsx", ".xlsm"):
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        try:
            for sname in wb.sheetnames:
                if "字典" in sname or "参考" in sname:
                    continue
                ws = wb[sname]
                raw_rows = [list(r) for r in ws.iter_rows(values_only=True)]
                if not raw_rows:
                    continue
                cmap_try = _build_col_map(raw_rows[0], _USER_PERM_COL_ALIASES)
                if "USERNAME" in cmap_try:
                    target_rows = raw_rows
                    break
        finally:
            wb.close()
    else:
        raise ValueError(f"不支持的文件格式: {suffix or '未知'}（仅支持 .xlsx / .csv）")

    if not target_rows:
        raise ValueError("未找到包含『登录账号』列的有效工作表，请下载标准模板填写后重试")

    cmap = _build_col_map(target_rows[0], _USER_PERM_COL_ALIASES)
    if "USERNAME" not in cmap:
        raise ValueError("表头缺少必填列：登录账号")

    records: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    seen_users: dict[str, int] = {}

    for offset, row in enumerate(target_rows[1:], start=2):
        if not row or not any(c is not None and str(c).strip() != "" for c in row):
            continue
        username = _cell_str(row, cmap.get("USERNAME"))
        real_name = _cell_str(row, cmap.get("REAL_NAME"))
        unit_name = _cell_str(row, cmap.get("UNIT_NAME"))
        dept_name = _cell_str(row, cmap.get("DEPT_NAME"))
        position = _cell_str(row, cmap.get("POSITION"))
        raw_allowed = _cell_str(row, cmap.get("ALLOWED"))
        raw_grants = _cell_str(row, cmap.get("GRANTED_ITEMS"))

        if not username:
            errors.append({"row": offset, "username": "", "error": "登录账号不能为空"})
            continue
        if not _VALID_USERNAME_RE.match(username):
            errors.append({"row": offset, "username": username, "error": f"登录账号格式非法: {username}"})
            continue
        if username in seen_users:
            errors.append(
                {
                    "row": offset,
                    "username": username,
                    "error": f"登录账号与第 {seen_users[username]} 行重复",
                }
            )
            continue

        allowed_norm = raw_allowed.strip().lower()
        if not allowed_norm or allowed_norm in _TRUE_TOKENS:
            allowed_val = True
        elif allowed_norm in _FALSE_TOKENS:
            allowed_val = False
        else:
            errors.append(
                {
                    "row": offset,
                    "username": username,
                    "error": f"『允许登录平台(是/否)』列取值非法（{raw_allowed}），仅允许填『是』或『否』",
                }
            )
            continue

        has_grants_col = "GRANTED_ITEMS" in cmap
        grant_list: list[str] = []
        grant_action = "keep"
        if has_grants_col:
            cleaned_grants = raw_grants.strip()
            if not cleaned_grants:
                grant_action = "keep"
            elif cleaned_grants.lower() in CLEAR_GRANT_TOKENS:
                grant_action = "clear"
            else:
                grant_list = split_delimited_tokens(cleaned_grants, include_pipe=True)
                grant_action = "replace" if grant_list else "keep"
        if valid_item_ids is not None and grant_action == "replace" and grant_list:
            unknown = [gid for gid in grant_list if gid not in valid_item_ids]
            if unknown:
                errors.append(
                    {
                        "row": offset,
                        "username": username,
                        "error": f"存在未上架或不存在的授权能力ID: {', '.join(unknown)}",
                    }
                )
                continue

        seen_users[username] = offset
        records.append(
            {
                "row": offset,
                "username": username,
                "real_name": real_name[:200],
                "unit_name": unit_name[:190],
                "dept_name": dept_name[:190],
                "position": position[:200],
                "allowed": allowed_val,
                "granted_items": grant_list,
                "has_grants_col": has_grants_col,
                "grant_action": grant_action,
            }
        )

    return {"records": records, "errors": errors}
