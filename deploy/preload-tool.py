#!/usr/bin/env python3
"""渝电小信通用离线预装装载器（纯底座通用机制，零业务场景硬编码）。

将任意遵循底座标准格式的离线扩展包与服务配置目录一键幂等导入运行中的 platform 服务，
所有导入项均为标准 `/ops` 可编辑、可授权、可卸载的普通配置数据：

目录结构约定（按需存在，全部可选）：
  <preload_dir>/
    apps/*.tgz          标准全栈业务应用或工作台插件包（过 8 项预检，自动幂等升级）
    skills/*.zip|.md    标准 agentskills.io 技能包（支持批量幂等导入）
    mcps/*.json         标准 MCP 连接器 JSON（支持单服务对象或 mcpServers 多服务映射）
    presets/*.json      标准数字员工 JSON 定义（支持绑定上述技能/MCP）
    services/*.json     模型池节点（model_pool）、HTTP 服务（http_services）与能力槽绑定（capability_bindings）
                        支持 `${ENV_VAR}` 环境变量占位符，严禁在 JSON 中落盘明文密钥。

用法：
  # 宿主机一键装载（自动通过 docker exec 注入运行中的 platform 容器）
  python3 deploy/preload-tool.py --dir ./preload [--env-file deploy/.env] [--visibility assigned|public] [--dry-run]

  # 或经统一运维入口：
  cd deploy && ./dshctl.sh preload ../preload [--visibility assigned]
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import urllib.parse
import zipfile


_ENV_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_SAFE_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _parse_env_file(env_path: Path | None) -> dict[str, str]:
    out: dict[str, str] = {}
    if env_path is None or not env_path.is_file():
        return out
    for raw in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
            v = v[1:-1]
        if k:
            out[k] = v
    return out


def _expand_env_placeholders(obj, env_map: dict[str, str], *, warnings: list[str], path_hint: str = ""):
    """递归替换字符串中的 `${VAR}` 占位符。

    安全规则：
    - 字符串中只要有任一 `${VAR}` 未设置，绝不产出残缺前缀（如 `"Bearer "`）；
    - 在 `headers` 字典中，缺失变量的键统一输出 `"******"` 掩码占位：后端合并器新建时自动丢弃，重跑更新时自动保留已存密文；
    - 在 `query_params` 或顶层标量字段中，缺失变量时省略该键并告警，避免覆盖已有配置或写入占位串。
    """
    if isinstance(obj, str):
        missing: list[str] = []

        def _rep(m: re.Match[str]) -> str:
            var = m.group(1)
            val = env_map.get(var, "")
            if not val:
                missing.append(var)
                return ""
            return val

        replaced = _ENV_VAR_RE.sub(_rep, obj)
        if missing:
            warnings.append(f"{path_hint or '字段'} 引用环境变量 {', '.join(missing)} 未设置，已保留既有值或跳过")
        return replaced
    if isinstance(obj, list):
        return [
            _expand_env_placeholders(item, env_map, warnings=warnings, path_hint=f"{path_hint}[{i}]")
            for i, item in enumerate(obj)
        ]
    if isinstance(obj, dict):
        out: dict = {}
        for k, v in obj.items():
            sub_hint = f"{path_hint}.{k}" if path_hint else str(k)
            if isinstance(v, str) and _ENV_VAR_RE.search(v):
                sub_warns: list[str] = []
                rv = _expand_env_placeholders(v, env_map, warnings=sub_warns, path_hint=sub_hint)
                warnings.extend(sub_warns)
                # 任一占位符缺失时整字段省略，避免产出残缺值或覆写已有密钥
                if sub_warns:
                    continue
                out[k] = rv
            elif isinstance(v, dict) and k in ("headers", "env"):
                cleaned_hdrs: dict = {}
                for hk, hv in v.items():
                    if isinstance(hv, str) and _ENV_VAR_RE.search(hv):
                        sub_w: list[str] = []
                        rhv = _expand_env_placeholders(hv, env_map, warnings=sub_w, path_hint=f"{sub_hint}.{hk}")
                        warnings.extend(sub_w)
                        if sub_w:
                            # 统一以 ****** 通知后端：新建时自动忽略、重跑更新时自动继承已存密文（headers 与 stdio env 通用）
                            cleaned_hdrs[hk] = "******"
                        else:
                            cleaned_hdrs[hk] = rhv
                    else:
                        cleaned_hdrs[hk] = _expand_env_placeholders(hv, env_map, warnings=warnings, path_hint=f"{sub_hint}.{hk}")
                if cleaned_hdrs:
                    out[k] = cleaned_hdrs
            elif isinstance(v, dict) and k == "query_params":
                cleaned_qp: dict = {}
                had_missing = False
                for hk, hv in v.items():
                    if isinstance(hv, str) and _ENV_VAR_RE.search(hv):
                        sub_w: list[str] = []
                        rhv = _expand_env_placeholders(hv, env_map, warnings=sub_w, path_hint=f"{sub_hint}.{hk}")
                        warnings.extend(sub_w)
                        if sub_w:
                            had_missing = True
                            continue
                        cleaned_qp[hk] = rhv
                    else:
                        cleaned_qp[hk] = _expand_env_placeholders(hv, env_map, warnings=warnings, path_hint=f"{sub_hint}.{hk}")
                if cleaned_qp or not had_missing:
                    out[k] = cleaned_qp
            else:
                out[k] = _expand_env_placeholders(v, env_map, warnings=warnings, path_hint=sub_hint)
        return out
    return obj


def _extract_skill_item_and_title(file_path: Path, raw_bytes: bytes) -> tuple[str, str]:
    """从标准 .zip / .md 技能包中提取规范 kebab-case 标识（确保重复导入幂等更新而非重复建条）。"""
    skill_md_text = ""
    if file_path.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    bn = info.filename.replace("\\", "/").rsplit("/", 1)[-1]
                    if bn.lower() == "skill.md":
                        skill_md_text = zf.read(info).decode("utf-8", errors="replace")
                        break
        except Exception:
            skill_md_text = ""
    else:
        skill_md_text = raw_bytes.decode("utf-8", errors="replace")

    fm_name = ""
    if skill_md_text.startswith("---"):
        m_fm = re.match(r"^---\s*\n(.*?)\n---", skill_md_text, re.DOTALL)
        if m_fm:
            for ln in m_fm.group(1).splitlines():
                m_kv = re.match(r"^\s*name\s*:\s*(.+?)\s*$", ln)
                if m_kv:
                    fm_name = m_kv.group(1).strip().strip("'\"")
                    break
    stem = file_path.stem
    raw_id = fm_name or stem
    slug = _SAFE_SLUG_RE.sub("-", raw_id.lower()).strip("-")[:64]
    if not slug:
        slug = f"skill-{hashlib.sha256(raw_bytes).hexdigest()[:8]}"
    title = fm_name or stem
    return slug, title


def _extract_tgz_pkg_name(raw_bytes: bytes) -> str:
    """从标准 .tgz 包读取 package.json 中的包名，用于判断是否为已有扩展（避免重跑覆写授权）。"""
    try:
        with tarfile.open(fileobj=io.BytesIO(raw_bytes), mode="r:gz") as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                norm = member.name.replace("\\", "/").lstrip("./")
                if norm == "package.json" or norm.endswith("/package.json") and norm.count("/") == 1:
                    fh = tf.extractfile(member)
                    if fh is not None:
                        pkg = json.loads(fh.read().decode("utf-8", errors="replace"))
                        if isinstance(pkg, dict) and str(pkg.get("name") or "").strip():
                            return str(pkg["name"]).strip()
    except Exception:
        pass
    return ""


def _flatten_mcp_entry(raw_entry: dict, *, fallback_stem: str) -> dict:
    """将单条 MCP 配置规范化为 `/api/admin/catalog/visual` 要求的顶层扁平字段（兼容 mcpServers 的 type/serverUrl/command 写法）。"""
    entry = dict(raw_entry)
    nested = entry.pop("mcp", None)
    if isinstance(nested, dict):
        for k, v in nested.items():
            entry.setdefault(k, v)
    # 兼容行业标准 mcpServers 常见字段别名：serverUrl -> url、type -> transport、仅含 command -> stdio
    if not entry.get("url") and entry.get("serverUrl"):
        entry["url"] = entry.pop("serverUrl")
    if not entry.get("transport") and entry.get("type"):
        raw_t = str(entry.pop("type") or "").strip().lower()
        if raw_t in ("sse", "stdio", "http", "streamable-http", "streamable_http"):
            entry["transport"] = "streamable-http" if raw_t in ("http", "streamable_http") else raw_t
    if not entry.get("transport") and entry.get("command") and not entry.get("url"):
        entry["transport"] = "stdio"
    item_raw = str(entry.get("item") or "").strip()
    if not item_raw:
        slug = _SAFE_SLUG_RE.sub("-", str(entry.get("title") or fallback_stem).lower()).strip("-")[:48] or fallback_stem
        item_raw = slug if slug.startswith("mcp-") else f"mcp-{slug}"
    entry["item"] = item_raw
    entry["title"] = str(entry.get("title") or item_raw).strip()
    entry["description"] = str(entry.get("description") or f"预装 MCP 连接器 {entry['title']}").strip()
    return entry


def _normalize_mcp_entries(payload: object, file_stem: str) -> list[dict]:
    """支持单服务 MCP JSON、对象数组或标准 `{"mcpServers": {...}}` 格式，输出 `/api/admin/catalog/visual` 顶层字段。"""
    if isinstance(payload, list):
        return [_flatten_mcp_entry(x, fallback_stem=file_stem) for x in payload if isinstance(x, dict)]
    if not isinstance(payload, dict):
        return []
    if isinstance(payload.get("mcpServers"), dict):
        out: list[dict] = []
        for srv_name, cfg in payload["mcpServers"].items():
            if not isinstance(cfg, dict):
                continue
            slug = _SAFE_SLUG_RE.sub("-", str(srv_name).lower()).strip("-")[:48] or file_stem
            item_id = str(cfg.get("item") or (slug if slug.startswith("mcp-") else f"mcp-{slug}")).strip()
            entry = {
                **{k: v for k, v in cfg.items() if k not in ("title", "description", "item")},
                "item": item_id,
                "title": str(cfg.get("title") or srv_name).strip(),
                "description": str(cfg.get("description") or f"预装 MCP 连接器 {srv_name}").strip(),
            }
            out.append(_flatten_mcp_entry(entry, fallback_stem=file_stem))
        return out
    return [_flatten_mcp_entry(payload, fallback_stem=file_stem)]


def _scan_preload_dir(preload_dir: Path) -> dict[str, list[Path]]:
    apps: list[Path] = []
    for sub in ("apps", "bundles"):
        d = preload_dir / sub
        if d.is_dir():
            apps.extend(sorted(p for p in d.iterdir() if p.is_file() and (p.name.endswith(".tgz") or p.name.endswith(".tar.gz"))))
    skills_dir = preload_dir / "skills"
    skills = (
        sorted(p for p in skills_dir.iterdir() if p.is_file() and p.suffix.lower() in (".zip", ".md"))
        if skills_dir.is_dir()
        else []
    )
    mcps_dir = preload_dir / "mcps"
    mcps = sorted(p for p in mcps_dir.iterdir() if p.is_file() and p.suffix.lower() == ".json") if mcps_dir.is_dir() else []
    presets_dir = preload_dir / "presets"
    presets = sorted(p for p in presets_dir.iterdir() if p.is_file() and p.suffix.lower() == ".json") if presets_dir.is_dir() else []
    svcs_dir = preload_dir / "services"
    services = sorted(p for p in svcs_dir.iterdir() if p.is_file() and p.suffix.lower() == ".json") if svcs_dir.is_dir() else []
    return {
        "apps": apps,
        "skills": skills,
        "mcps": mcps,
        "presets": presets,
        "services": services,
    }


def apply_preload_bundle(
    preload_dir: Path,
    *,
    http_request,
    default_visibility: str = "assigned",
    dry_run: bool = False,
    env_map: dict[str, str] | None = None,
) -> dict:
    """使用平台标准管理接口幂等装载预装目录中的全部应用、技能、MCP、数字员工与服务配置。

    `http_request(method, path, *, json_body=None, raw_bytes=None, content_type=None) -> (status_code, payload_dict)`
    """
    preload_dir = Path(preload_dir).resolve()
    if not preload_dir.is_dir():
        raise FileNotFoundError(f"预装目录不存在: {preload_dir}")
    eff_env = dict(os.environ)
    if env_map:
        eff_env.update(env_map)

    plan = _scan_preload_dir(preload_dir)
    report: dict = {
        "ok": True,
        "dry_run": bool(dry_run),
        "dir": str(preload_dir),
        "apps": [],
        "skills": [],
        "mcps": [],
        "presets": [],
        "services": [],
        "warnings": [],
        "errors": [],
    }

    if dry_run:
        for k in ("apps", "skills", "mcps", "presets", "services"):
            report[k] = [{"file": p.name, "status": "planned"} for p in plan[k]]
        # 静态结构强校验：dry-run 即提前拦截 JSON 语法错与 presets/*.json 缺失 title / systemPrompt，杜绝真正执行时才炸
        for pre_path in plan["presets"]:
            try:
                raw_obj = json.loads(pre_path.read_text(encoding="utf-8"))
            except Exception as exc:
                report["errors"].append(f"数字员工配置 {pre_path.name} JSON 解析失败: {exc}")
                continue
            entries = raw_obj if isinstance(raw_obj, list) else [raw_obj]
            for idx, entry in enumerate(entries):
                if not isinstance(entry, dict):
                    report["errors"].append(f"数字员工配置 {pre_path.name}[{idx}] 必须是 JSON 对象")
                    continue
                if not str(entry.get("title") or "").strip():
                    report["errors"].append(f"数字员工配置 {pre_path.name}[{idx}] 缺少必填字段 title")
                if not str(entry.get("systemPrompt") or entry.get("prompt") or "").strip():
                    report["errors"].append(f"数字员工配置 {pre_path.name}[{idx}] 缺少必填字段 systemPrompt")
        for cfg_kind, key_name in (("MCP", "mcps"), ("服务", "services")):
            for cfg_path in plan[key_name]:
                try:
                    parsed = json.loads(cfg_path.read_text(encoding="utf-8"))
                    if key_name == "services" and not isinstance(parsed, dict):
                        report["errors"].append(f"{cfg_kind}配置 {cfg_path.name} 顶层必须是 JSON 对象")
                except Exception as exc:
                    report["errors"].append(f"{cfg_kind}配置 {cfg_path.name} JSON 解析失败: {exc}")
        report["ok"] = len(report["errors"]) == 0
        return report

    # 预查询既有能力目录，确保重复执行时绝不覆写管理员在 /ops 中已调整的可见性与默认开关
    existing_items: set[str] = set()
    st_list, list_data = http_request("GET", "/services/platform/api/admin/catalog")
    if st_list == 200 and isinstance(list_data, dict):
        for row in list_data.get("items") or []:
            if isinstance(row, dict) and row.get("item"):
                existing_items.add(str(row["item"]).strip())

    # 1. 全栈业务应用 / 插件 (.tgz)
    for app_path in plan["apps"]:
        raw = app_path.read_bytes()
        pkg_name = _extract_tgz_pkg_name(raw)
        url_path = "/services/platform/api/admin/catalog"
        if not pkg_name or pkg_name not in existing_items:
            q = urllib.parse.urlencode({"visibility_mode": default_visibility})
            url_path = f"{url_path}?{q}"
        st, data = http_request(
            "POST",
            url_path,
            raw_bytes=raw,
            content_type="application/gzip",
        )
        if st == 200:
            saved_name = data.get("name") or pkg_name or app_path.stem
            if saved_name:
                existing_items.add(str(saved_name).strip())
            report["apps"].append({
                "file": app_path.name,
                "item": saved_name,
                "version": data.get("version") or "",
                "status": "ok",
            })
        else:
            err_msg = f"应用 {app_path.name} 装载失败 (HTTP {st}): {data.get('error') or data}"
            report["errors"].append(err_msg)
            report["apps"].append({"file": app_path.name, "status": "error", "error": err_msg})

    # 2. 标准技能包 (.zip / .md)
    for sk_path in plan["skills"]:
        raw = sk_path.read_bytes()
        item_id, title = _extract_skill_item_and_title(sk_path, raw)
        body: dict = {
            "category": "skill",
            "item": item_id,
            "title": title,
            "archive_b64": base64.b64encode(raw).decode("ascii"),
            "filename": sk_path.name,
        }
        if item_id not in existing_items:
            body["visibility_mode"] = default_visibility
            body["default_enabled"] = default_visibility == "assigned"
        st, data = http_request("POST", "/services/platform/api/admin/catalog/visual", json_body=body)
        if st == 200:
            saved = data.get("item") if isinstance(data.get("item"), dict) else {}
            saved_id = str(saved.get("item") or item_id).strip()
            if saved_id:
                existing_items.add(saved_id)
            report["skills"].append({
                "file": sk_path.name,
                "item": saved_id,
                "title": saved.get("title") or title,
                "status": "ok",
            })
        else:
            err_msg = f"技能 {sk_path.name} 装载失败 (HTTP {st}): {data.get('error') or data}"
            report["errors"].append(err_msg)
            report["skills"].append({"file": sk_path.name, "item": item_id, "status": "error", "error": err_msg})

    # 3. MCP 连接器 (.json)
    for mcp_path in plan["mcps"]:
        try:
            raw_obj = json.loads(mcp_path.read_text(encoding="utf-8"))
        except Exception as exc:
            err_msg = f"MCP 配置 {mcp_path.name} JSON 解析失败: {exc}"
            report["errors"].append(err_msg)
            continue
        expanded = _expand_env_placeholders(raw_obj, eff_env, warnings=report["warnings"], path_hint=mcp_path.name)
        for entry in _normalize_mcp_entries(expanded, mcp_path.stem):
            payload = dict(entry)
            payload["category"] = "mcp"
            item_id = str(payload.get("item") or "").strip()
            if item_id in existing_items:
                payload.pop("visibility_mode", None)
                payload.pop("default_enabled", None)
            else:
                payload.setdefault("visibility_mode", default_visibility)
                payload.setdefault("default_enabled", default_visibility == "assigned")
            st, data = http_request("POST", "/services/platform/api/admin/catalog/visual", json_body=payload)
            if st == 200:
                saved = data.get("item") if isinstance(data.get("item"), dict) else {}
                saved_id = str(saved.get("item") or item_id).strip()
                if saved_id:
                    existing_items.add(saved_id)
                report["mcps"].append({
                    "file": mcp_path.name,
                    "item": saved_id,
                    "status": "ok",
                })
            else:
                err_msg = f"MCP {mcp_path.name} ({payload.get('item') or payload.get('title')}) 装载失败 (HTTP {st}): {data.get('error') or data}"
                report["errors"].append(err_msg)

    # 4. 数字员工 (.json)
    for pre_path in plan["presets"]:
        try:
            raw_obj = json.loads(pre_path.read_text(encoding="utf-8"))
        except Exception as exc:
            report["errors"].append(f"数字员工配置 {pre_path.name} JSON 解析失败: {exc}")
            continue
        expanded = _expand_env_placeholders(raw_obj, eff_env, warnings=report["warnings"], path_hint=pre_path.name)
        entries = expanded if isinstance(expanded, list) else [expanded]
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            payload = dict(entry)
            payload["category"] = "preset"
            item_id = str(payload.get("item") or "").strip()
            if item_id and item_id in existing_items:
                payload.pop("visibility_mode", None)
                payload.pop("default_enabled", None)
            else:
                payload.setdefault("visibility_mode", default_visibility)
                payload.setdefault("default_enabled", default_visibility == "assigned")
            st, data = http_request("POST", "/services/platform/api/admin/catalog/visual", json_body=payload)
            if st == 200:
                saved = data.get("item") if isinstance(data.get("item"), dict) else {}
                saved_id = str(saved.get("item") or item_id).strip()
                if saved_id:
                    existing_items.add(saved_id)
                report["presets"].append({
                    "file": pre_path.name,
                    "item": saved_id,
                    "title": saved.get("title") or payload.get("title") or "",
                    "status": "ok",
                })
            else:
                err_msg = f"数字员工 {pre_path.name} ({payload.get('title')}) 装载失败 (HTTP {st}): {data.get('error') or data}"
                report["errors"].append(err_msg)

    # 5. 模型池、HTTP 组件服务与能力槽绑定 (.json)
    for svc_path in plan["services"]:
        try:
            raw_obj = json.loads(svc_path.read_text(encoding="utf-8"))
        except Exception as exc:
            report["errors"].append(f"服务配置 {svc_path.name} JSON 解析失败: {exc}")
            continue
        if not isinstance(raw_obj, dict):
            continue
        cfg = _expand_env_placeholders(raw_obj, eff_env, warnings=report["warnings"], path_hint=svc_path.name)

        # 5.1 模型池节点
        for m in cfg.get("model_pool") or []:
            if not isinstance(m, dict):
                continue
            mid = str(m.get("id") or "").strip()
            st, data = http_request("POST", "/services/platform/api/admin/model-pool", json_body=m)
            if st == 409 and mid:
                st, data = http_request("PUT", f"/services/platform/api/admin/model-pool/{urllib.parse.quote(mid, safe='')}", json_body=m)
            if st == 200:
                report["services"].append({"kind": "model_pool", "id": mid or m.get("name"), "status": "ok"})
            else:
                report["errors"].append(f"模型池节点 {mid or m.get('name')} 装载失败 (HTTP {st}): {data.get('error') or data}")

        # 5.2 HTTP 组件服务
        for hs in cfg.get("http_services") or []:
            if not isinstance(hs, dict):
                continue
            sid = str(hs.get("id") or "").strip()
            st, data = http_request("POST", "/services/platform/api/admin/open-services", json_body=hs)
            if st == 200:
                report["services"].append({"kind": "http_service", "id": sid, "status": "ok"})
            else:
                report["errors"].append(f"HTTP 服务 {sid} 装载失败 (HTTP {st}): {data.get('error') or data}")

        # 5.3 能力槽绑定
        bindings = cfg.get("capability_bindings")
        if isinstance(bindings, dict) and bindings:
            st, data = http_request("PUT", "/services/platform/api/admin/open-capability-bindings", json_body={"bindings": bindings})
            if st == 200:
                report["services"].append({"kind": "capability_bindings", "slots": sorted(bindings.keys()), "status": "ok"})
            else:
                report["errors"].append(f"能力槽绑定失败 (HTTP {st}): {data.get('error') or data}")

    report["ok"] = len(report["errors"]) == 0
    return report


_TAR_ENV_MEMBER = "._dsh_preload_env.json"


def _ensure_container_database_url() -> None:
    """容器内 docker exec 场景下 `DATABASE_URL` 仅存在于 PID 1 启动壳，需按 platform/start.sh 同口径拼装。"""
    if os.environ.get("DATABASE_URL"):
        return
    dsn = os.environ.get("DSH_PLATFORM_DB_DSN", "").strip()
    pw = os.environ.get("DSH_PLATFORM_DB_PASSWORD", "")
    if dsn and pw:
        quoted = urllib.parse.quote(pw, safe="")
        os.environ["DATABASE_URL"] = dsn.replace("platform@", f"platform:{quoted}@", 1)


def _run_in_container_entry(tar_bytes: bytes, *, default_visibility: str, dry_run: bool) -> int:
    """在 platform 容器内部解包 tar 并通过 live 127.0.0.1:8000 管理接口执行幂等预装（无需重启 platform）。"""
    import tempfile
    import httpx

    _ensure_container_database_url()
    import app.main as main_mod
    from app.foundation import RoleStore

    admins = [r.get("username") for r in RoleStore(main_mod.engine).list() if r.get("role") == "platform-admin"]
    env_admins = [x.strip() for x in os.environ.get("DSH_PLATFORM_ADMINS", "").split(",") if x.strip()]
    actor = (admins[0] if admins else "") or (env_admins[0] if env_admins else "") or (os.environ.get("DSH_ADMIN_USER") or "admin").strip()
    cookie_val = main_mod.signer.dumps({"u": actor})
    base_url = "http://127.0.0.1:8000"

    def _req(method: str, path: str, *, json_body=None, raw_bytes=None, content_type=None):
        headers = {"Cookie": f"{main_mod.SESSION_COOKIE}={cookie_val}"}
        if content_type:
            headers["Content-Type"] = content_type
        with httpx.Client(base_url=base_url, timeout=180.0, trust_env=False) as cli:
            r = cli.request(method, path, json=json_body, content=raw_bytes, headers=headers)
        try:
            payload = r.json()
        except Exception:
            payload = {"raw": r.text[:400]}
        return r.status_code, payload

    extra_env: dict[str, str] = {}
    with tempfile.TemporaryDirectory(prefix="dsh-preload-") as td:
        td_path = Path(td)
        with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as tf:
            for member in tf.getmembers():
                if member.islnk() or member.issym():
                    continue
                norm = member.name.replace("\\", "/").lstrip("/")
                if norm == _TAR_ENV_MEMBER and member.isfile():
                    src = tf.extractfile(member)
                    if src is not None:
                        try:
                            parsed = json.loads(src.read().decode("utf-8", errors="replace"))
                            if isinstance(parsed, dict):
                                extra_env = {str(k): str(v) for k, v in parsed.items() if str(k).strip()}
                        except Exception:
                            extra_env = {}
                    continue
                if ".." in norm.split("/"):
                    continue
                target = (td_path / norm).resolve()
                if not target.is_relative_to(td_path.resolve()):
                    continue
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                elif member.isfile():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    src = tf.extractfile(member)
                    if src is not None:
                        target.write_bytes(src.read())

        res = apply_preload_bundle(
            td_path,
            http_request=_req,
            default_visibility=default_visibility,
            dry_run=dry_run,
            env_map=extra_env,
        )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


def _pack_preload_dir_tar_gz(preload_dir: Path, pass_env: dict[str, str] | None = None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        if pass_env:
            env_raw = json.dumps(pass_env, ensure_ascii=False).encode("utf-8")
            ti = tarfile.TarInfo(name=_TAR_ENV_MEMBER)
            ti.size = len(env_raw)
            ti.mode = 0o600
            tf.addfile(ti, io.BytesIO(env_raw))
        for sub in ("apps", "bundles", "skills", "mcps", "presets", "services"):
            d = preload_dir / sub
            if not d.is_dir():
                continue
            for f in sorted(d.iterdir()):
                if f.is_file() and not f.name.startswith("."):
                    tf.add(f, arcname=f"{sub}/{f.name}")
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="渝电小信通用离线预装装载器（支持 apps/skills/mcps/presets/services）")
    ap.add_argument("--dir", default="", help="预装目录路径（包含 apps/、skills/、mcps/、presets/、services/）")
    ap.add_argument("--env-file", default="", help="deploy/.env 路径（用于读取 DSH_COMPOSE_PROJECT 及占位符变量）")
    ap.add_argument("--visibility", choices=("assigned", "public"), default="assigned", help="新建能力的默认可见策略（默认 assigned 定向授权，已有项保持原策略）")
    ap.add_argument("--dry-run", action="store_true", help="仅预检打印待装载清单，不写入数据库")
    ap.add_argument("--in-container", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    if args.in_container:
        return _run_in_container_entry(
            sys.stdin.buffer.read(),
            default_visibility=args.visibility,
            dry_run=args.dry_run,
        )

    if not args.dir:
        ap.error("请通过 --dir 指定预装目录路径")
    pdir = Path(args.dir).resolve()
    if not pdir.is_dir():
        print(f"[preload] 错误：预装目录不存在: {pdir}", file=sys.stderr)
        return 2

    env_path = Path(args.env_file).resolve() if args.env_file else (Path(__file__).resolve().parent / ".env")
    env_vals = _parse_env_file(env_path if env_path.is_file() else None)
    eff_host_env = {**env_vals, **os.environ}
    project = eff_host_env.get("DSH_COMPOSE_PROJECT") or "dsh-web"
    pf_ctr = f"{project}-platform-1"

    # 仅向容器经 stdin tar 流透传 JSON 中显式引用的占位符环境变量，严禁出现在命令行 argv 中
    scan = _scan_preload_dir(pdir)
    referenced_vars: set[str] = set()
    for sp in scan["services"] + scan["mcps"] + scan["presets"]:
        try:
            referenced_vars.update(_ENV_VAR_RE.findall(sp.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            pass
    pass_env = {k: eff_host_env[k] for k in sorted(referenced_vars) if eff_host_env.get(k)}

    tar_bytes = _pack_preload_dir_tar_gz(pdir, pass_env=pass_env)
    script_src = Path(__file__).read_text(encoding="utf-8")
    # 通过 python3 -c 将本脚本与 tar 流传入运行中 platform 容器（免额外挂载卷、零命令行传密）
    runner_code = (
        "import base64, sys; "
        f"code = base64.b64decode({base64.b64encode(script_src.encode('utf-8')).decode('ascii')!r}).decode('utf-8'); "
        "ns = {'__name__': '__main__', '__file__': '/tmp/preload-tool.py'}; "
        "exec(compile(code, '/tmp/preload-tool.py', 'exec'), ns)"
    )
    cmd = [
        "docker",
        "exec",
        "-i",
        pf_ctr,
        "python3",
        "-c",
        runner_code,
        "--in-container",
        "--visibility",
        args.visibility,
    ]
    if args.dry_run:
        cmd.append("--dry-run")

    proc = subprocess.run(cmd, input=tar_bytes)
    return int(proc.returncode)


if __name__ == "__main__":
    raise SystemExit(main())
