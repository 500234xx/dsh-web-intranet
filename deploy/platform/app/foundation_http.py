"""平台基座的 HTTP 入口。身份由调用方传入，这里不自己认人。"""

import asyncio
import csv
from datetime import datetime, timezone
import io
import json
import logging
import os
import secrets
import threading
import urllib.parse

import httpx

from pathlib import Path

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text as sqla_text

from app import identity
from app.catalog import VALID_GRANT_MODES, org_subtree_usernames
from app.foundation import (
    DEFAULT_LIBRARY_QUOTA_MB,
    INSTANCE_ACTIONS,
    INTERNAL_ROLES,
    SERVICE_ACTIONS,
    AuditLog,
    ConfigStore,
    IscSyncStore,
    KeepAliveStore,
    PlatformAccessStore,
    RoleStore,
    ServiceStore,
    UserStatusStore,
    access,
    clean_employee_copy,
    directory_snapshot,
    get_product_name,
    get_user_brief,
    parse_announcement_config,
    parse_fast_mode_ptc_default,
    parse_raw_json_col,
)
from app.isc_soap import MAX_SOAP_BODY_BYTES, build_soap_response, parse_soap_request
from app.model_orchestrator import (
    build_public_chat_model_tiers,
    load_dynamic_tier_defs,
    load_gateway_resilience,
    load_system_one_router_config,
)

logger = logging.getLogger("dsh.platform.foundation_http")


def _parse_bool_flag(val) -> bool:
    if isinstance(val, bool):
        return val
    return str(val or "").strip().lower() in ("1", "true", "yes", "on")


def _resolve_idp_runtime_info() -> dict[str, str]:
    """判定当前运行态认证源形态（local | mock_isc | isc），供 /ops 一步建号设密与准入闭环使用。"""
    idp_raw = (os.environ.get("DSH_IDP") or identity.provider_name() or "local").strip().lower()
    if idp_raw != "isc":
        return {
            "mode": "local",
            "label": "平台本地账号认证",
            "mock_isc_url": "",
        }
    mock_key = os.environ.get("DSH_MOCK_ISC_ADMIN_KEY", "").strip()
    explicit_mock_url = os.environ.get("DSH_MOCK_ISC_URL", "").strip().rstrip("/")
    candidates = [
        os.environ.get(k, "").strip()
        for k in (
            "DSH_ISC_BASE",
            "DSH_ISC_BASE_URL",
            "DSH_ISC_PUBLIC_BASE",
            "DSH_ISC_AUTHORIZE_URL",
        )
    ]
    has_mock_endpoint = any(
        "mock-isc" in c.lower() or ":9100" in c.lower() or ":32109" in c.lower()
        for c in candidates
        if c
    )
    if mock_key or explicit_mock_url or has_mock_endpoint:
        resolved_url = explicit_mock_url
        if not resolved_url:
            for c in candidates:
                if not c:
                    continue
                parsed = urllib.parse.urlsplit(c)
                if parsed.scheme in ("http", "https") and parsed.netloc:
                    if (
                        "mock-isc" in parsed.netloc.lower()
                        or ":9100" in parsed.netloc
                        or ":32109" in parsed.netloc
                    ):
                        resolved_url = f"{parsed.scheme}://{parsed.netloc}"
                        break
        if not resolved_url:
            for c in candidates[:2]:
                if not c:
                    continue
                parsed = urllib.parse.urlsplit(c)
                if parsed.scheme in ("http", "https") and parsed.netloc:
                    resolved_url = f"{parsed.scheme}://{parsed.netloc}"
                    break
        if not resolved_url:
            resolved_url = "http://mock-isc:9100"
        return {
            "mode": "mock_isc",
            "label": "模拟 ISC 认证源（联调环境）",
            "mock_isc_url": resolved_url.rstrip("/"),
        }
    return {
        "mode": "isc",
        "label": "国网 ISC 统一权限平台",
        "mock_isc_url": "",
    }


def stop_and_kick_hub_user(
    username: str,
    *,
    service_token: str = "",
    hub_api_url: str = "",
    hub_user_fn=None,
    hub_delete_fn=None,
) -> dict:
    """共享「停用并踢 Hub 会话」实现：停止用户全部运行中实例并删除 Hub 用户实体，绝不静默吞掉 Hub 错误。"""
    uname = str(username or "").strip()
    if not uname:
        return {"stopped_servers": [], "kicked": False, "warnings": []}
    hub = (hub_api_url or os.environ.get("JUPYTERHUB_API_URL", "")).rstrip("/")
    if hub_user_fn is None and (not hub or not service_token):
        return {"stopped_servers": [], "kicked": False, "warnings": []}

    headers = {"Authorization": f"token {service_token}"}
    q_u = urllib.parse.quote(uname, safe="")
    stopped_servers: list[str] = []
    session_kicked = False
    warnings: list[str] = []

    def _do_delete(path: str):
        if hub_delete_fn is not None:
            return hub_delete_fn(path)
        return httpx.delete(f"{hub}{path}", headers=headers, timeout=10.0)

    h_user = None
    try:
        if hub_user_fn is not None:
            h_user = hub_user_fn(uname)
        else:
            ur = httpx.get(f"{hub}/users/{q_u}", headers=headers, timeout=6.0)
            if ur.status_code == 200:
                h_user = ur.json() or {}
            elif ur.status_code != 404:
                msg = f"查询 Hub 用户 {uname} 状态失败（HTTP {ur.status_code}）"
                logger.warning(msg)
                warnings.append(msg)
    except httpx.HTTPError as exc:
        msg = f"连接 Hub 查询用户 {uname} 失败：{exc}"
        logger.warning(msg)
        warnings.append(msg)

    if isinstance(h_user, dict):
        servers = h_user.get("servers") or {}
        for sname in list(servers.keys()):
            del_path = (
                f"/users/{q_u}/server"
                if sname in ("", "default")
                else f"/users/{q_u}/servers/{urllib.parse.quote(sname, safe='')}"
            )
            try:
                sr = _do_delete(del_path)
                if sr.status_code in (200, 202, 204):
                    stopped_servers.append(sname or "default")
                elif sr.status_code != 404:
                    msg = f"停止 Hub 实例 {uname}/{sname or 'default'} 失败（HTTP {sr.status_code}）"
                    logger.warning(msg)
                    warnings.append(msg)
            except httpx.HTTPError as exc:
                msg = f"停止 Hub 实例 {uname}/{sname or 'default'} 通信失败：{exc}"
                logger.warning(msg)
                warnings.append(msg)

    try:
        dr = _do_delete(f"/users/{q_u}")
        if dr.status_code in (200, 202, 204):
            session_kicked = True
        elif dr.status_code != 404:
            msg = f"吊销 Hub 用户会话 {uname} 失败（HTTP {dr.status_code}）"
            logger.warning(msg)
            warnings.append(msg)
    except httpx.HTTPError as exc:
        msg = f"吊销 Hub 用户会话 {uname} 通信失败：{exc}"
        logger.warning(msg)
        warnings.append(msg)

    return {
        "stopped_servers": stopped_servers,
        "kicked": bool(stopped_servers) or session_kicked,
        "warnings": warnings,
    }


def _find_tls_ca_file() -> Path | None:
    candidates = [
        (os.environ.get("DSH_TLS_CA_FILE") or "").strip(),
        "/etc/dsh-tls/certs/yudian-xiaoxin-root-ca.crt",
        str(Path(__file__).resolve().parents[2] / "tls" / "certs" / "yudian-xiaoxin-root-ca.crt"),
    ]
    for c in candidates:
        if not c:
            continue
        p = Path(c)
        if p.is_file() and p.stat().st_size > 0:
            return p
    return None


_DEFAULT_PUBLIC_SEED_TIERS = [
    {"id": "dsh-fast", "name": "渝电小信 · 极速模式", "fallbackTier": "dsh-default", "contextWindow": 128000},
    {"id": "dsh-default", "name": "渝电小信 · 思考模式", "default": "intranet-chat", "contextWindow": 200000},
    {
        "id": "dsh-memory",
        "name": "渝电小信 · 记忆模型",
        "short_name": "记忆",
        "description": "后台异步跨会话记忆提取与整合专用档位（不出现在员工对话开关，未单独绑定节点时自动复用极速模式）",
        "fallbackTier": "dsh-fast",
        "reasoning_effort": "none",
        "visible_in_chat": False,
        "ptc_enabled": False,
        "contextWindow": 128000,
    },
]


def _load_public_pool_map(conf: dict) -> dict[str, dict]:
    from app.model_orchestrator import merge_env_and_stored_pool

    return merge_env_and_stored_pool(
        os.environ.get("LLM_MODELS"),
        conf.get("model_pool"),
    )


def build_public_config_payload(engine) -> dict:
    conf = ConfigStore(engine).get_all()
    prod_name = get_product_name(engine)
    login_notice = clean_employee_copy(conf.get("login_notice") or os.environ.get("DSH_LOGIN_NOTICE", ""))
    announcement = parse_announcement_config(conf.get("announcement"))
    try:
        quota_mb = max(64, int(conf.get("library_quota_mb") or DEFAULT_LIBRARY_QUOTA_MB))
    except (TypeError, ValueError):
        quota_mb = DEFAULT_LIBRARY_QUOTA_MB
    pool_map = _load_public_pool_map(conf)
    dyn_tiers = load_dynamic_tier_defs(
        engine,
        default_seed_tiers=_DEFAULT_PUBLIC_SEED_TIERS,
        env_tiers_json=os.environ.get("DSH_MODEL_TIERS") or "[]",
        default_env_model=(os.environ.get("DSH_DEFAULT_MODEL") or "dsh-fast").strip() or "dsh-fast",
        pool_map=pool_map,
    )
    default_model_id, chat_model_tiers, all_enabled_tier_ids = build_public_chat_model_tiers(dyn_tiers)
    all_enabled_model_tiers = [
        {
            "id": t["id"],
            "name": t.get("name") or t["id"],
            "contextWindow": int(t.get("contextWindow") or 128000),
            "ptc_enabled": bool(t.get("ptc_enabled", False)),
        }
        for t in dyn_tiers
        if t.get("enabled", True)
    ]
    s1_router = load_system_one_router_config(engine, dyn_tiers)
    fast_tier = next((t for t in dyn_tiers if t.get("id") == "dsh-fast"), None)
    if fast_tier is not None and "fast_mode_ptc_default" not in conf:
        ptc_default = bool(fast_tier.get("ptc_enabled", True))
    else:
        ptc_default = parse_fast_mode_ptc_default(conf.get("fast_mode_ptc_default"))
    auto_upgrade = bool(s1_router.get("enabled"))
    gw_res = load_gateway_resilience(engine)
    tls_ca_available = _find_tls_ca_file() is not None
    data = {
        "product_name": prod_name,
        "login_notice": login_notice,
        "announcement": announcement,
        "library_quota_mb": quota_mb,
        "fast_mode_ptc_default": ptc_default,
        "ptc_timeout_ms": int(gw_res.get("ptc_timeout_sec") or 300) * 1000,
        "compact_threshold_ratio": round(int(gw_res.get("compact_threshold_pct") or 82) / 100.0, 4),
        "compact_retain_ratio": round(int(gw_res.get("compact_retain_pct") or 8) / 100.0, 4),
        "compact_summary_tier": str(gw_res.get("compact_summary_tier") or "").strip(),
        "spill_max_inline_tokens": int(gw_res.get("spill_max_inline_tokens") or 0),
        "auto_thinking_upgrade": auto_upgrade,
        "system_one_enabled": auto_upgrade,
        "default_model": default_model_id,
        "chat_model_tiers": chat_model_tiers,
        "all_enabled_model_tiers": all_enabled_model_tiers,
        "all_enabled_model_tier_ids": all_enabled_tier_ids,
        "tls_ca_available": tls_ca_available,
        "root_ca_url": "/services/platform/api/public/root-ca.crt" if tls_ca_available else "",
    }
    return {"config": data, **data}


def register_foundation(
    app,
    prefix,
    engine,
    identify,
    roles_of,
    service_token,
    ai_calls=None,
    on_access_policy_change=None,
    catalog=None,
    evict_user_caches_fn=None,
):
    audit = AuditLog(engine)
    idp_sync = IscSyncStore(engine)
    roles = RoleStore(engine)
    config = ConfigStore(engine)
    services = ServiceStore(engine)
    keep_alive = KeepAliveStore(engine)
    access_policy = PlatformAccessStore(
        engine, is_admin_fn=lambda u: "platform-admin" in set(roles_of(u) or ())
    )

    def _evict(username: str | None = None, *, warnings: list[str] | None = None) -> str | None:
        if callable(evict_user_caches_fn):
            try:
                evict_user_caches_fn(username)
            except Exception as exc:
                logger.exception("驱逐用户缓存失败 (username=%s)", username or "*")
                msg = f"缓存驱逐失败（{username or '全量'}）：{exc}"
                if warnings is not None:
                    warnings.append(msg)
                return msg
        return None

    def _sync_hub_admin_group(
        username: str,
        is_grant: bool,
        *,
        warnings: list[str] | None = None,
    ) -> str | None:
        """当本地管理员变更时，实时同步 JupyterHub platform-admin 用户组成员关系。"""
        hub = os.environ.get("JUPYTERHUB_API_URL", "").rstrip("/")
        uname = str(username or "").strip()
        if not hub or not service_token or not uname:
            return None
        headers = {"Authorization": f"token {service_token}"}
        try:
            if is_grant:
                r = httpx.post(
                    f"{hub}/groups/platform-admin/users",
                    headers=headers,
                    json={"users": [uname]},
                    timeout=5.0,
                )
                if r.status_code == 404:
                    cr = httpx.post(
                        f"{hub}/groups/platform-admin",
                        headers=headers,
                        json={"name": "platform-admin"},
                        timeout=5.0,
                    )
                    if cr.status_code >= 400 and cr.status_code != 409:
                        msg = f"创建 Hub platform-admin 用户组失败（HTTP {cr.status_code}）"
                        logger.warning(msg)
                        if warnings is not None:
                            warnings.append(msg)
                        return msg
                    r = httpx.post(
                        f"{hub}/groups/platform-admin/users",
                        headers=headers,
                        json={"users": [uname]},
                        timeout=5.0,
                    )
                if r.status_code >= 400 and r.status_code != 409:
                    msg = f"同步授予 Hub platform-admin 组失败（{uname}，HTTP {r.status_code}）"
                    logger.warning(msg)
                    if warnings is not None:
                        warnings.append(msg)
                    return msg
            else:
                r = httpx.request(
                    "DELETE",
                    f"{hub}/groups/platform-admin/users",
                    headers=headers,
                    json={"users": [uname]},
                    timeout=5.0,
                )
                if r.status_code >= 400 and r.status_code != 404:
                    msg = f"同步移出 Hub platform-admin 组失败（{uname}，HTTP {r.status_code}）"
                    logger.warning(msg)
                    if warnings is not None:
                        warnings.append(msg)
                    return msg
        except Exception as exc:
            logger.exception(
                "同步 JupyterHub platform-admin 用户组异常 (username=%s, grant=%s)",
                uname,
                is_grant,
            )
            msg = f"同步 Hub 管理员组失败（{uname}）：{exc}"
            if warnings is not None:
                warnings.append(msg)
            return msg
        return None

    def _json_error(status, message):
        return JSONResponse({"error": message}, status_code=status)

    def _extract_service_token(request) -> str:
        auth = str(request.headers.get("authorization") or "").strip()
        low = auth.lower()
        if low.startswith("token "):
            return auth.split(None, 1)[1].strip()
        if low.startswith("bearer "):
            return auth.split(None, 1)[1].strip()
        return ""

    def _service(request) -> bool:
        token = _extract_service_token(request)
        if not token or not service_token:
            return False
        return secrets.compare_digest(token, service_token)

    def _any_service(request) -> bool:
        """平台自身令牌或已注册场景服务令牌（platform_services）均放行，兼容 token 与 Bearer 两种标准头。"""
        if _service(request):
            return True
        token = _extract_service_token(request)
        if not token:
            return False
        return bool(services.verify_token(token))

    def foundation_me(request: Request):
        name, source = identify(request)
        if not name:
            return _json_error(401, "login required")
        if source != "browser":
            return _json_error(403, "browser session required")
        roles = set(roles_of(name))
        return {
            "username": name,
            "is_admin": "platform-admin" in roles,
            "idp": identity.provider_name(),
        }

    async def post_audit(request: Request):
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        if not isinstance(body, dict):
            return _json_error(400, "bad json")
        action = body.get("action") or ""
        target = body.get("target") or ""
        detail = body.get("detail") or {}
        if _service(request):
            if access("record_service", "service", set()) is not None:
                return _json_error(403, "forbidden")
            if action not in SERVICE_ACTIONS:
                return _json_error(400, "action not allowed")
            actor = str(body.get("actor") or "").strip()
            if not actor:
                return _json_error(400, "actor required")
        else:
            name, source = identify(request)
            if not name:
                return _json_error(401, "login required")
            if access("record_instance", source, set()) is not None:
                return _json_error(403, "forbidden")
            if action not in INSTANCE_ACTIONS:
                return _json_error(400, "action not allowed")
            actor = name
        try:
            audit.record(
                actor,
                action,
                target,
                detail,
                at=str(body.get("at") or ""),
                session_id=str(body.get("session_id") or ""),
                preset_id=str(body.get("preset_id") or ""),
                turn=body.get("turn"),
                step=body.get("step"),
                call_id=str(body.get("call_id") or ""),
                tool_name=str(body.get("tool_name") or ""),
                duration_ms=body.get("duration_ms"),
                is_error=bool(body.get("is_error")),
            )
        except ValueError as exc:
            return _json_error(400, str(exc))
        return {"ok": True}

    # 审计分类：管理动作 vs 用户动作 vs 同步日志分开看。
    _USER_ACTIONS = {
        "login", "logout", "preset_select", "user_input", "assistant_step",
        "command", "file_write", "file_read",
        "workspace_upload", "workspace_download", "workspace_mkdir",
        "fetch_url", "browser_url", "egress_blocked", "mcp_add", "mcp_call", "ptc_call", "tool_call",
        "turn_end", "approval", "subagent", "instance_start", "ai_call",
        "toolbox_install", "toolbox_uninstall",
        "workshop_save", "workshop_delete", "publish_request_submit",
        "library_sync", "library_read", "library_search",
    }
    _SYNC_ACTIONS = {
        "isc_syncUser", "isc_syncBizOrganization", "isc_syncBizRole",
        "isc_syncBizRoleGroup", "isc_syncBizOrgRole",
        "isc_syncBizRoleOfUser", "isc_syncBizOrgRoleOfUser",
        "isc_jit_upsert",
        "isc_portal_sync",
        "manual_org_upsert",
        "manual_user_upsert",
    }

    def _ts_key(at_str: str) -> float:
        s = str(at_str or "").strip()
        if not s:
            return 0.0
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00").replace(" ", "T"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except ValueError:
            return 0.0

    def _query_audit_events(request: Request, default_limit: int = 200) -> list[dict]:
        actor = (request.query_params.get("actor") or "").strip()
        org_id = (request.query_params.get("org_id") or "").strip()
        preset_id = (request.query_params.get("preset_id") or "").strip()
        since = (request.query_params.get("since") or "").strip()
        until = (request.query_params.get("until") or "").strip()
        tool_filter = (request.query_params.get("tool_filter") or "").strip()
        session_id = (request.query_params.get("session_id") or "").strip()
        q = (request.query_params.get("q") or "").strip()
        order = (request.query_params.get("order") or "").strip()
        if not order:
            order = "asc" if session_id else "desc"
        try:
            limit = int(request.query_params.get("limit", "500" if session_id else str(default_limit)))
        except ValueError:
            limit = default_limit
        category = request.query_params.get("category", "")
        action_param = (request.query_params.get("action") or "").strip()
        inc_actions = None
        exc_actions = None
        if category == "user":
            inc_actions = _USER_ACTIONS
        elif category == "admin":
            exc_actions = _USER_ACTIONS | _SYNC_ACTIONS
        elif category == "sync":
            inc_actions = _SYNC_ACTIONS
        elif category == "default":
            exc_actions = _SYNC_ACTIONS
        if action_param:
            inc_actions = {action_param} if inc_actions is None else (set(inc_actions) & {action_param})

        def _user_search_meta_map() -> dict[str, str]:
            snap = directory_snapshot(engine)
            meta: dict[str, str] = {}
            for u in snap.get("users") or []:
                un = str(u.get("username") or "").strip()
                if un:
                    meta[un] = (
                        f"{un} {u.get('real_name') or ''} {u.get('employ_no') or ''}"
                        f" {u.get('company_name') or ''} {u.get('dept') or ''} {u.get('dept_path') or ''}"
                    ).lower()
            return meta

        q_terms = [t for t in q.lower().split() if t]
        user_meta = _user_search_meta_map() if q_terms else {}
        org_actors = org_subtree_usernames(engine, org_id, include_disabled=True) if org_id else None
        fetch_limit = max(limit, 500) if q_terms else limit
        events = audit.list(
            fetch_limit,
            actor=actor,
            actors=org_actors,
            session_id=session_id,
            preset_id=preset_id,
            since=since,
            until=until,
            tool_filter=tool_filter,
            q="",
            order=order,
            actions=inc_actions,
            exclude_actions=exc_actions,
        )
        if q_terms:
            events = [
                ev
                for ev in events
                if all(
                    t
                    in f"{user_meta.get(str(ev.get('actor') or ''), '')} {json.dumps(ev, ensure_ascii=False).lower()}"
                    for t in q_terms
                )
            ]
        if (
            ai_calls is not None
            and category not in ("admin", "sync")
            and not session_id
            and not preset_id
            and not tool_filter
            and (not action_param or action_param == "ai_call")
        ):
            for ev in ai_calls(actor, fetch_limit):
                if actor and ev.get("actor") != actor:
                    continue
                if org_actors is not None and ev.get("actor") not in org_actors:
                    continue
                if since and str(ev.get("at") or "") < since:
                    continue
                if until and str(ev.get("at") or "") > until:
                    continue
                if q_terms:
                    hay = f"{user_meta.get(str(ev.get('actor') or ''), '')} {json.dumps(ev, ensure_ascii=False).lower()}"
                    if not all(t in hay for t in q_terms):
                        continue
                events.append(ev)
            events.sort(
                key=lambda e: _ts_key(e.get("at", "")),
                reverse=(order.lower() != "asc"),
            )
        events = events[:limit]
        return events

    def get_audit(request: Request):
        name, source = identify(request)
        if not name:
            return _json_error(401, "login required")
        if source != "browser" or "platform-admin" not in roles_of(name):
            return _json_error(403, "forbidden")
        events = _query_audit_events(request, default_limit=200)
        return {"events": events, "actors": audit.list_actors()}

    def export_audit_csv(request: Request):
        name, source = identify(request)
        if not name:
            return _json_error(401, "login required")
        if source != "browser" or "platform-admin" not in roles_of(name):
            return _json_error(403, "forbidden")
        from zoneinfo import ZoneInfo

        sh_tz = ZoneInfo("Asia/Shanghai")
        events = _query_audit_events(request, default_limit=1000)
        buf = io.StringIO()
        buf.write("\ufeff")
        writer = csv.writer(buf)
        writer.writerow(
            ["时间", "账号", "会话ID", "数字员工ID", "动作", "目标", "工具", "轮次", "步序", "耗时(ms)", "异常", "详情JSON"]
        )
        for ev in events:
            raw_at = str(ev.get("at", "") or "").strip()
            fmt_at = raw_at
            if raw_at:
                try:
                    dt = datetime.fromisoformat(raw_at.replace("Z", "+00:00").replace(" ", "T"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    fmt_at = dt.astimezone(sh_tz).strftime("%Y-%m-%d %H:%M:%S")
                except ValueError:
                    fmt_at = raw_at
            writer.writerow(
                [
                    fmt_at,
                    ev.get("actor", ""),
                    ev.get("session_id", ""),
                    ev.get("preset_id", ""),
                    ev.get("action", ""),
                    ev.get("target", ""),
                    ev.get("tool_name", ""),
                    ev.get("turn", "") if ev.get("turn") is not None else "",
                    ev.get("step", "") if ev.get("step") is not None else "",
                    ev.get("duration_ms", "") if ev.get("duration_ms") is not None else "",
                    "是" if ev.get("is_error") else "否",
                    json.dumps(ev.get("detail") or {}, ensure_ascii=False),
                ]
            )
        return Response(
            content=buf.getvalue().encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=dsh-compliance-audit.csv"},
        )

    def get_audit_sessions(request: Request):
        name, source = identify(request)
        if not name:
            return _json_error(401, "login required")
        if source != "browser" or "platform-admin" not in roles_of(name):
            return _json_error(403, "forbidden")
        actor = (request.query_params.get("actor") or "").strip()
        org_id = (request.query_params.get("org_id") or "").strip()
        preset_id = (request.query_params.get("preset_id") or "").strip()
        since = (request.query_params.get("since") or "").strip()
        until = (request.query_params.get("until") or "").strip()
        tool_filter = (request.query_params.get("tool_filter") or "").strip()
        action_param = (request.query_params.get("action") or "").strip()
        q = (request.query_params.get("q") or "").strip()
        try:
            limit = int(request.query_params.get("limit", "60"))
        except ValueError:
            limit = 60
        org_actors = org_subtree_usernames(engine, org_id, include_disabled=True) if org_id else None
        q_terms = [t for t in q.lower().split() if t]
        sessions = audit.list_sessions(
            actor=actor,
            actors=org_actors,
            preset_id=preset_id,
            since=since,
            until=until,
            tool_filter=tool_filter,
            action=action_param,
            limit=max(limit, 200) if q_terms else limit,
            q="",
        )
        if q_terms:
            snap = directory_snapshot(engine)
            user_meta = {
                str(u.get("username") or "").strip(): (
                    f"{u.get('username') or ''} {u.get('real_name') or ''} {u.get('employ_no') or ''}"
                    f" {u.get('company_name') or ''} {u.get('dept') or ''} {u.get('dept_path') or ''}"
                ).lower()
                for u in (snap.get("users") or [])
                if str(u.get("username") or "").strip()
            }
            sessions = [
                s
                for s in sessions
                if all(
                    t
                    in f"{user_meta.get(str(s.get('actor') or ''), '')} {json.dumps(s, ensure_ascii=False).lower()}"
                    for t in q_terms
                )
            ][:limit]
        return {"sessions": sessions}

    async def post_idp_soap(request: Request):
        """国网 ISC WebServices 原生 SOAP 同步端点（isc_services_v1.0.wsdl）。"""
        soap_token = os.environ.get("DSH_ISC_SOAP_TOKEN", "").strip()
        auth_ok = _service(request)
        if not auth_ok and soap_token:
            q_tok = request.query_params.get("token", "").strip()
            h_tok = request.headers.get("x-isc-token", "").strip()
            auth_ok = bool(
                (q_tok and secrets.compare_digest(q_tok, soap_token))
                or (h_tok and secrets.compare_digest(h_tok, soap_token))
            )
        if not auth_ok:
            name, _src = identify(request)
            if name and _src == "browser" and "platform-admin" in roles_of(name):
                auth_ok = True
        if not auth_ok:
            return Response(
                content=build_soap_response("", False, "unauthorized"),
                media_type="text/xml; charset=utf-8",
                status_code=401,
            )
        cl_hdr = (request.headers.get("content-length") or "").strip()
        if cl_hdr.isdigit() and int(cl_hdr) > MAX_SOAP_BODY_BYTES:
            return Response(
                content=build_soap_response("", False, "SOAP 请求体超过 10MB 大小上限"),
                media_type="text/xml; charset=utf-8",
                status_code=413,
            )
        chunks: list[bytes] = []
        total_len = 0
        async for chunk in request.stream():
            total_len += len(chunk)
            if total_len > MAX_SOAP_BODY_BYTES:
                return Response(
                    content=build_soap_response("", False, "SOAP 请求体超过 10MB 大小上限"),
                    media_type="text/xml; charset=utf-8",
                    status_code=413,
                )
            chunks.append(chunk)
        raw_xml = b"".join(chunks)
        try:
            op, records = parse_soap_request(raw_xml)
        except ValueError as exc:
            return Response(
                content=build_soap_response("", False, str(exc)),
                media_type="text/xml; charset=utf-8",
                status_code=400,
            )
        if op in idp_sync.OPS:
            try:
                counts = idp_sync.apply(op, records)
            except ValueError as exc:
                return Response(
                    content=build_soap_response(op, False, str(exc)),
                    media_type="text/xml; charset=utf-8",
                    status_code=400,
                )
            _kick_deleted(counts.pop("deleted", []))
            hub_unreachable = _ensure_hub_users(counts.pop("ensured", []))
            _evict()
            if hub_unreachable:
                return Response(
                    content=build_soap_response(
                        op, False, "hub not ready; retry sync"
                    ),
                    media_type="text/xml; charset=utf-8",
                    status_code=503,
                )
            audit.record(
                "isc", f"isc_{op}", "soap", {k: v for k, v in counts.items()}
            )
        return Response(
            content=build_soap_response(op, True, ""),
            media_type="text/xml; charset=utf-8",
            status_code=200,
        )

    def get_idp_directory(request: Request):
        """底座标准多公司组织与人员名录接口：供已注册场景服务消费。"""
        is_svc_caller = _any_service(request)
        is_admin_browser = False
        if not is_svc_caller:
            name, _src = identify(request)
            if not name:
                return _json_error(401, "login required")
            is_admin_browser = (_src == "browser") and ("platform-admin" in roles_of(name))
        snap = directory_snapshot(engine)
        idp_mode = os.environ.get("DSH_IDP", "").strip().lower()
        if idp_mode != "isc":
            pf_disabled = UserStatusStore(engine).disabled_usernames()
            hub = os.environ.get("JUPYTERHUB_API_URL", "").rstrip("/")
            if hub and service_token:
                hub_base = hub.removesuffix("/api")
                try:
                    r = httpx.get(
                        f"{hub_base}/api-ext/users",
                        headers={"Authorization": f"token {service_token}"},
                        timeout=5,
                    )
                    if r.status_code == 200:
                        existing = {
                            u["username"]: u
                            for u in snap["users"]
                            if u.get("username")
                        }
                        for hu in r.json().get("users") or []:
                            un = (hu.get("username") or "").strip()
                            if not un:
                                continue
                            auth_ok = bool(hu.get("authorized", True)) and (un not in pf_disabled)
                            if un in existing:
                                existing[un]["enabled"] = auth_ok and bool(existing[un].get("enabled", True))
                            else:
                                existing[un] = {
                                    "username": un,
                                    "user_id": un,
                                    "real_name": un,
                                    "company_id": "",
                                    "company_name": "",
                                    "bizorg_id": "",
                                    "bizorg_ids": [],
                                    "dept_path": "",
                                    "dept_paths": [],
                                    "position_name": "",
                                    "duty": "",
                                    "employ_no": "",
                                    "enabled": auth_ok,
                                }
                        snap["users"] = list(existing.values())
                except httpx.HTTPError:
                    pass
        if not is_svc_caller and not is_admin_browser:
            snap["users"] = [
                {k: v for k, v in u.items() if k not in ("mobile", "email", "employ_no")}
                for u in (snap.get("users") or [])
            ]
        sync_last = ""
        try:
            rows = audit.list(1, actor="isc")
            if rows:
                sync_last = rows[0].get("at", "")
        except Exception:
            pass
        return {
            **snap,
            "idp": os.environ.get("DSH_IDP", ""),
            "idp_sync": {"last": sync_last, "count": len(snap["users"])},
        }

    async def post_idp_sync(request: Request):
        """ISC 同步推送的落点。服务令牌或平台管理员可写。

        载荷照搬 ISC webservices 的报文形态，不自造格式：
        {"op": "syncUser", "records": [{LOGIN_NAME, ...}]}
        ——op 是手册里的操作名，records 是该操作的实体数组，
        字段名、IS_DELETED、UPDATE_DATE 语义全照手册。"""
        if not _service(request):
            name, source = identify(request)
            if not name:
                return _json_error(401, "login required")
            if source != "browser" or "platform-admin" not in roles_of(name):
                return _json_error(403, "forbidden")
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        if not isinstance(body, dict):
            return _json_error(400, "bad json")
        try:
            counts = idp_sync.apply(
                str(body.get("op") or ""), body.get("records")
            )
        except ValueError as exc:
            return _json_error(400, str(exc))
        _kick_deleted(counts.pop("deleted", []))
        hub_unreachable = _ensure_hub_users(counts.pop("ensured", []))
        _evict()
        if hub_unreachable:
            # hub 未就绪：DB 行已幂等落库，重推整包无副作用；静默回
            # 200 会让这批人的 hub 建档永久丢失（ISC 推送方有重试循环）
            return _json_error(503, "hub not ready; retry the full sync")
        audit.record("isc", f"isc_{body.get('op')}",
                     "", {k: v for k, v in counts.items()})
        return {"ok": True, **counts}

    async def post_idp_jit_upsert(request: Request):
        """ISC CAS 验票成功后由 Hub 服务端调用的 JIT 幂等建档接口（仅服务令牌可调）。"""
        if not _service(request):
            return _json_error(403, "service token required")
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        if not isinstance(body, dict):
            return _json_error(400, "bad json")
        try:
            res = idp_sync.upsert_jit_user(body)
        except ValueError as exc:
            return _json_error(400, str(exc))
        _evict(res.get("username"))
        audit.record(
            "isc",
            "isc_jit_upsert",
            res["username"],
            {
                "created": bool(res["created"]),
                "base_org_id": res.get("base_org_id", ""),
                "bizorg_id": res.get("bizorg_id", ""),
            },
        )
        return {"ok": True, **res}

    async def post_admin_sync_portal(request: Request):
        """从内网门户通讯录只读同步可见组织树（默认信通分公司，过滤项目厂商）与人员名录。仅平台管理员。

        安全红线：账号口令或门户 JSESSIONID 仅在本次请求栈帧内存瞬时使用，用后即焚、零落库、零打日志；
        写入采用按 ID 幂等 Upsert，绝不覆盖或清空其他单位手动维护的组织与人员。
        """
        actor, err = _guard_admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        if not isinstance(body, dict):
            return _json_error(400, "bad json")

        from app.portal_org_sync import PortalSyncError, fetch_portal_org_tree_and_users

        portal_base = str(body.get("portal_base") or "").strip()
        isc_base = str(body.get("isc_base") or "").strip()
        portal_cookie = str(body.get("portal_cookie") or "").strip()
        username = str(body.get("username") or "").strip()
        password = str(body.get("password") or "")
        include_vendors = bool(body.get("include_vendors", False))
        fetch_users = bool(body.get("fetch_users", True))
        dry_run = bool(body.get("dry_run", False))

        if not portal_cookie and not (username and password):
            return _json_error(400, "请填写一次性 ISC 域账号与口令，或粘贴门户 JSESSIONID Cookie")

        try:
            res = await asyncio.to_thread(
                fetch_portal_org_tree_and_users,
                portal_base=portal_base,
                isc_base=isc_base,
                portal_cookie=portal_cookie,
                username=username,
                password=password,
                include_vendors=include_vendors,
                fetch_users=fetch_users,
            )
        except PortalSyncError as exc:
            return _json_error(400, str(exc))
        except Exception as exc:
            return _json_error(502, f"门户通讯录同步异常：{str(exc)[:160]}")
        finally:
            password = ""
            portal_cookie = ""

        stats = res.get("stats") or {}
        orgs_list = res.get("orgs") or []
        users_list = res.get("users") or []

        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "stats": stats,
                "sample_orgs": [
                    {
                        "bizorg_id": o["BIZORG_ID"],
                        "bizorg_name": o["BIZORG_NAME"],
                        "parent_bizorg_id": o["PARENT_BIZORG_ID"],
                        "bizorg_type": o.get("BIZORG_TYPE", ""),
                    }
                    for o in orgs_list[:40]
                ],
                "sample_users": [
                    {
                        "username": u["LOGIN_NAME"],
                        "real_name": u["REAL_NAME"],
                        "bizorg_id": u["BIZORG_ID"],
                        "position": u.get("POSITION_NAME", ""),
                    }
                    for u in users_list[:30]
                ],
            }

        org_counts = idp_sync.apply("syncBizOrganization", orgs_list) if orgs_list else {"syncBizOrganization": 0}
        user_counts = idp_sync.apply("syncUser", users_list) if users_list else {"syncUser": 0}
        _kick_deleted(user_counts.pop("deleted", []))
        ensured = user_counts.pop("ensured", [])
        if ensured:
            _ensure_hub_users(ensured)
        _evict()

        synced_orgs = int(org_counts.get("syncBizOrganization") or 0)
        synced_users = int(user_counts.get("syncUser") or 0)
        audit.record(
            actor,
            "isc_portal_sync",
            "portal_address_book",
            {
                "synced_orgs": synced_orgs,
                "synced_users": synced_users,
                "include_vendors": include_vendors,
                "skipped_branches": int(stats.get("skipped_branches_count") or 0),
                "retried_400": int(stats.get("retried_400_count") or 0),
            },
        )
        return {
            "ok": True,
            "dry_run": False,
            "synced_orgs": synced_orgs,
            "synced_users": synced_users,
            "stats": stats,
        }

    async def get_admin_roster_template(request: Request):
        """下载标准组织架构与人员花名册 Excel (.xlsx) 模板。仅平台管理员。"""
        _actor, err = _guard_admin(request)
        if err:
            return err
        from app.roster_import import generate_excel_template_bytes

        data = await asyncio.to_thread(generate_excel_template_bytes)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": "attachment; filename*=UTF-8''%E7%BB%84%E7%BB%87%E4%B8%8E%E4%BA%BA%E5%91%98%E8%8A%B1%E5%90%8D%E5%86%8C%E6%A8%A1%E6%9D%BF.xlsx",
                "Cache-Control": "no-store",
            },
        )

    async def post_admin_import_roster(request: Request):
        """网页端上传 Excel (.xlsx) 或 CSV 花名册并幂等同步四级组织树与人员（支持 dry_run 预览）。"""
        actor, err = _guard_admin(request)
        if err:
            return err
        from app.roster_import import parse_roster_bytes

        ctype = str(request.headers.get("content-type") or "").lower()
        filename = "roster.xlsx"
        raw_bytes = b""
        dry_run = str(request.query_params.get("dry_run") or "").lower() in ("1", "true", "yes")

        if "multipart/form-data" in ctype:
            form = await request.form()
            up = form.get("file")
            if up is None or not hasattr(up, "read"):
                return _json_error(400, "请上传 .xlsx 或 .csv 花名册文件（字段名 file）")
            filename = str(getattr(up, "filename", "") or "roster.xlsx")
            raw_bytes = await up.read()
            if str(form.get("dry_run") or "").lower() in ("1", "true", "yes"):
                dry_run = True
        else:
            try:
                body = await request.json()
            except Exception:
                return _json_error(400, "请通过 multipart/form-data 上传文件或提交 JSON Base64 载荷")
            if not isinstance(body, dict):
                return _json_error(400, "bad json")
            import base64

            filename = str(body.get("filename") or "roster.xlsx")
            b64 = str(body.get("content_base64") or "").strip()
            if not b64:
                return _json_error(400, "缺少花名册文件内容（content_base64）")
            try:
                raw_bytes = base64.b64decode(b64, validate=False)
            except Exception:
                return _json_error(400, "content_base64 解码失败")
            if bool(body.get("dry_run", False)):
                dry_run = True

        if len(raw_bytes) > 20 * 1024 * 1024:
            return _json_error(413, "花名册文件大小超过 20MB 上限")

        try:
            payload = await asyncio.to_thread(
                parse_roster_bytes,
                filename=filename,
                content=raw_bytes,
            )
        except ValueError as exc:
            return _json_error(400, str(exc))
        except Exception as exc:
            return _json_error(400, f"解析花名册文件失败：{str(exc)[:180]}")

        orgs_list = payload.get("orgs") or []
        users_list = payload.get("users") or []

        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "stats": {
                    "orgs_count": len(orgs_list),
                    "users_count": len(users_list),
                },
                "sample_orgs": [
                    {
                        "bizorg_id": o["BIZORG_ID"],
                        "bizorg_name": o["BIZORG_NAME"],
                        "parent_bizorg_id": o["PARENT_BIZORG_ID"],
                        "bizorg_type": o.get("BIZORG_TYPE", ""),
                    }
                    for o in orgs_list[:40]
                ],
                "sample_users": [
                    {
                        "username": u["LOGIN_NAME"],
                        "real_name": u["REAL_NAME"],
                        "bizorg_id": u["BIZORG_ID"],
                        "position": u.get("POSITION_NAME", ""),
                    }
                    for u in users_list[:30]
                ],
            }

        org_counts = idp_sync.apply("syncBizOrganization", orgs_list) if orgs_list else {"syncBizOrganization": 0}
        user_counts = idp_sync.apply("syncUser", users_list) if users_list else {"syncUser": 0}
        _kick_deleted(user_counts.pop("deleted", []))
        ensured = user_counts.pop("ensured", [])
        if ensured:
            _ensure_hub_users(ensured)
        _evict()

        synced_orgs = int(org_counts.get("syncBizOrganization") or 0)
        synced_users = int(user_counts.get("syncUser") or 0)
        audit.record(
            actor,
            "roster_import",
            filename[:180],
            {
                "synced_orgs": synced_orgs,
                "synced_users": synced_users,
                "total_orgs_parsed": len(orgs_list),
                "total_users_parsed": len(users_list),
            },
        )
        return {
            "ok": True,
            "dry_run": False,
            "synced_orgs": synced_orgs,
            "synced_users": synced_users,
            "stats": {
                "orgs_count": len(orgs_list),
                "users_count": len(users_list),
            },
        }

    async def post_admin_manual_org(request: Request):
        """管理员手动维护补充组织节点（如非信通兄弟单位或临时协作部门），与门户自动同步互不覆盖。"""
        actor, err = _guard_admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        if not isinstance(body, dict):
            return _json_error(400, "bad json")

        name = str(body.get("bizorg_name") or "").strip()[:200]
        oid = str(body.get("bizorg_id") or "").strip()[:100]
        parent_id = str(body.get("parent_bizorg_id") or "").strip()[:100]
        is_del = "1" if str(body.get("is_deleted") or "") == "1" else "0"
        if not name and is_del != "1":
            return _json_error(400, "请填写组织名称")
        if not oid:
            import hashlib as _hashlib

            oid = "manual-" + _hashlib.sha1(f"{parent_id}/{name}".encode("utf-8")).hexdigest()[:10]
        catlog = str(body.get("bizorg_catlog") or "").strip()
        if catlog not in ("1", "2"):
            catlog = "1" if not parent_id else "2"
        org_type = str(body.get("bizorg_type") or "").strip()[:80] or ("单位" if catlog == "1" else "部门")
        sort_no = str(body.get("sort_no") or "").strip()[:40] or "999"
        ts_now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        rec = {
            "BIZORG_ID": oid,
            "BIZORG_NAME": name,
            "PARENT_BIZORG_ID": parent_id,
            "BIZORG_CATLOG": catlog,
            "BIZORG_TYPE": org_type,
            "SHORT_NAME": str(body.get("short_name") or "").strip()[:200] or name,
            "SORT_NO": sort_no,
            "IS_DELETED": is_del,
            "UPDATE_DATE": ts_now,
        }
        idp_sync.apply("syncBizOrganization", [rec])
        audit.record(
            actor,
            "manual_org_upsert",
            oid,
            {"bizorg_name": name, "parent_bizorg_id": parent_id, "is_deleted": is_del},
        )
        return {"ok": True, "bizorg_id": oid, "bizorg_name": name}

    async def post_admin_manual_user(request: Request):
        """管理员手动维护补充成员档案与一步准入（平台库零口令留存；mock_isc/local 模式下直通认证源设密）。"""
        actor, err = _guard_admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        if not isinstance(body, dict):
            return _json_error(400, "bad json")

        raw_password = str(body.get("password") or "")
        body = {
            k: v
            for k, v in body.items()
            if str(k).lower() not in ("password", "passwd", "pwd")
        }
        try:
            login_name = str(body.get("login_name") or "").strip()[:200]
            real_name = str(body.get("real_name") or "").strip()[:200]
            if not login_name or not real_name:
                return _json_error(400, "请填写登录账号与真实姓名")

            old_row = None
            try:
                with engine.connect() as conn:
                    old_row = conn.execute(
                        sqla_text(
                            "SELECT user_id, bizorg_id, base_org_id, position_name, position_code,"
                            " duty, employ_no, email, mobile, job, user_status, raw"
                            " FROM isc_users WHERE login_name = :ln"
                            " ORDER BY is_deleted ASC, update_date DESC LIMIT 1"
                        ),
                        {"ln": login_name},
                    ).first()
            except Exception:
                old_row = None

            is_existing_user = old_row is not None
            prev_raw = parse_raw_json_col(old_row.raw if old_row is not None else None)

            uid = str(body.get("user_id") or "").strip()[:100]
            if not uid:
                uid = str(old_row.user_id) if old_row and old_row.user_id else f"manual-{login_name}"

            raw_orgs = body.get("bizorg_ids")
            if isinstance(raw_orgs, list):
                org_ids = [str(x or "").strip()[:100] for x in raw_orgs if str(x or "").strip()]
            elif "bizorg_id" in body:
                single = str(body.get("bizorg_id") or "").strip()[:100]
                org_ids = [x.strip() for x in single.split(",") if x.strip()] if single else []
            elif old_row is not None and old_row.bizorg_id:
                org_ids = [str(old_row.bizorg_id).strip()[:100]]
            else:
                org_ids = []

            if "unit_name" in body or "company_name" in body:
                unit_txt = str(body.get("unit_name") or body.get("company_name") or "").strip()[:190]
            else:
                unit_txt = str(prev_raw.get("COMPANY_NAME") or prev_raw.get("company_name") or "").strip()[:190]

            if "dept_name" in body or "dept" in body:
                dept_txt = str(body.get("dept_name") or body.get("dept") or "").strip()[:190]
            else:
                dept_txt = str(prev_raw.get("DEPT_NAME") or prev_raw.get("dept") or "").strip()[:190]

            if "position_name" in body or "position" in body:
                pos_txt = str(body.get("position_name") or body.get("position") or "").strip()[:200]
            else:
                pos_txt = str(old_row.position_name if old_row else "").strip()[:200]

            pos_code_txt = (
                str(body.get("position_code") or "").strip()[:40]
                if "position_code" in body
                else str(old_row.position_code if old_row else "").strip()[:40]
            )
            duty_txt = (
                str(body.get("duty") or "").strip()[:100]
                if "duty" in body
                else str(old_row.duty if old_row else "").strip()[:100]
            )
            job_txt = (
                str(body.get("job") or "").strip()[:120]
                if "job" in body
                else str(old_row.job if old_row else "").strip()[:120]
            )
            employ_txt = (
                str(body.get("employ_no") or "").strip()[:60]
                if "employ_no" in body
                else str(old_row.employ_no if old_row else "").strip()[:60]
            )
            mobile_txt = (
                str(body.get("mobile") or "").strip()[:60]
                if "mobile" in body
                else str(old_row.mobile if old_row else "").strip()[:60]
            )
            email_txt = (
                str(body.get("email") or "").strip()[:120]
                if "email" in body
                else str(old_row.email if old_row else "").strip()[:120]
            )
            base_org_txt = (
                str(body.get("base_org_id") or "").strip()[:100]
                if "base_org_id" in body
                else (org_ids[0] if org_ids else (str(old_row.base_org_id) if old_row and old_row.base_org_id else ""))
            )
            raw_src_in = str(body.get("source") or prev_raw.get("source") or ("local" if not is_existing_user else "")).strip().lower()
            if raw_src_in not in ("isc", "local"):
                raw_src_in = "local" if uid.startswith("manual-") else "isc"
            is_del = "1" if str(body.get("is_deleted") or "") == "1" else "0"
            has_allowed = "allowed" in body and body.get("allowed") is not None
            is_adm_target = (login_name == actor) or ("platform-admin" in set(roles_of(login_name) or ()))
            eff_allowed: bool | None = (
                (True if is_adm_target else bool(body.get("allowed"))) if has_allowed else None
            )

            warnings: list[str] = []
            idp_rt = _resolve_idp_runtime_info()
            idp_mode = idp_rt["mode"]
            default_test_pwd = (
                os.environ.get("DSH_DEFAULT_TEST_PASSWORD", "Cqep.1234").strip() or "Cqep.1234"
            )
            pwd_synced = False

            if is_del != "1" and idp_mode == "mock_isc":
                pwd_to_sync = raw_password if raw_password else ("" if is_existing_user else default_test_pwd)
                mock_admin_key = (
                    os.environ.get("DSH_MOCK_ISC_ADMIN_KEY", "").strip()
                    or service_token
                    or os.environ.get("DSH_PLATFORM_API_TOKEN", "").strip()
                )
                mock_form = {
                    "user_id": uid,
                    "login_name": login_name,
                    "real_name": real_name,
                    "position_name": pos_txt,
                    "duty": duty_txt,
                    "employ_no": employ_txt,
                    "company_name": unit_txt,
                    "dept_name": dept_txt,
                    "bizorg_id": org_ids[0] if org_ids else "",
                }
                if pwd_to_sync:
                    mock_form["password"] = pwd_to_sync
                try:
                    mr = await asyncio.to_thread(
                        httpx.post,
                        f"{idp_rt['mock_isc_url']}/admin/user/save",
                        headers={
                            "Authorization": f"Bearer {mock_admin_key}",
                            "Accept": "application/json",
                        },
                        data=mock_form,
                        timeout=6.0,
                    )
                    if mr.status_code not in (200, 302, 303):
                        if raw_password:
                            return _json_error(
                                502,
                                f"同步登录口令至模拟 ISC 失败（HTTP {mr.status_code}），请检查 mock-isc 管理密钥配置",
                            )
                        warnings.append(f"模拟 ISC 账号同步返回 HTTP {mr.status_code}")
                    else:
                        pwd_synced = bool(pwd_to_sync)
                except httpx.HTTPError:
                    if raw_password:
                        return _json_error(
                            502,
                            "无法连接模拟 ISC 认证源同步登录口令，请检查 mock-isc 服务状态",
                        )
                    warnings.append("模拟 ISC 认证源暂不可达，仅在平台目录完成建档")
                finally:
                    mock_form.clear()
                    pwd_to_sync = ""
            elif is_del != "1" and idp_mode == "local":
                pwd_to_sync = raw_password if raw_password else ("" if is_existing_user else default_test_pwd)
                hub = os.environ.get("JUPYTERHUB_API_URL", "").rstrip("/")
                if hub and service_token and (pwd_to_sync or eff_allowed is not None):
                    hub_base = hub.removesuffix("/api")
                    local_payload: dict = {"username": login_name}
                    if pwd_to_sync:
                        local_payload["password"] = pwd_to_sync
                    if eff_allowed is not None:
                        local_payload["authorized"] = eff_allowed
                    try:
                        lr = await asyncio.to_thread(
                            httpx.post,
                            f"{hub_base}/api-ext/users",
                            headers={"Authorization": f"token {service_token}"},
                            json=local_payload,
                            timeout=6.0,
                        )
                        if lr.status_code >= 400:
                            if raw_password:
                                err_txt = "同步本地账号口令失败"
                                try:
                                    err_txt = str((lr.json() or {}).get("error") or err_txt)
                                except Exception:
                                    pass
                                return _json_error(400 if lr.status_code == 400 else 502, err_txt)
                            warnings.append(f"本地认证网关账号同步返回 HTTP {lr.status_code}")
                        else:
                            pwd_synced = bool(pwd_to_sync)
                    except httpx.HTTPError:
                        if raw_password:
                            return _json_error(502, "无法连接本地认证网关同步登录口令")
                        warnings.append("本地认证网关暂不可达，仅在平台目录完成建档")
                    finally:
                        local_payload.clear()
                        pwd_to_sync = ""

            ts_now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            rec = {
                **prev_raw,
                "USER_ID": uid,
                "LOGIN_NAME": login_name,
                "REAL_NAME": real_name,
                "USER_STATUS": "0" if str(body.get("user_status") if "user_status" in body else (old_row.user_status if old_row else "1")).strip() == "0" else "1",
                "BIZORG_ID": org_ids if len(org_ids) > 1 else (org_ids[0] if org_ids else ""),
                "BASE_ORG_ID": base_org_txt,
                "COMPANY_NAME": unit_txt,
                "DEPT_NAME": dept_txt,
                "POSITION_NAME": pos_txt,
                "POSITION_CODE": pos_code_txt,
                "DUTY": duty_txt,
                "JOB": job_txt,
                "EMPLOY_NO": employ_txt,
                "MOBILE": mobile_txt,
                "EMAIL": email_txt,
                "source": raw_src_in,
                "manual_override": True,
                "IS_DELETED": is_del,
                "UPDATE_DATE": ts_now,
            }
            counts = idp_sync.apply("syncUser", [rec])
            if eff_allowed is not None:
                access_policy.set_user_access_batch(actor, [login_name], eff_allowed, note="manual_user")
            if "granted_items" in body and catalog is not None and isinstance(body.get("granted_items"), list):
                catalog.set_user_grants(actor, login_name, body.get("granted_items") or [], mode="replace")

            _kick_deleted(counts.pop("deleted", []))
            ensured = counts.pop("ensured", [])
            if eff_allowed is False:
                kick_res = stop_and_kick_hub_user(login_name, service_token=service_token)
                warnings.extend(kick_res["warnings"])
            elif ensured:
                unreach = _ensure_hub_users(ensured)
                if unreach > 0:
                    msg = f"Hub 用户建档通信失败（{unreach} 名用户未就位）"
                    logger.warning(msg)
                    warnings.append(msg)
            _evict(login_name, warnings=warnings)
            audit.record(
                actor,
                "manual_user_upsert",
                login_name,
                {
                    "user_id": uid,
                    "real_name": real_name,
                    "org_count": len(org_ids),
                    "idp_mode": idp_mode,
                    "password_synced": pwd_synced,
                },
            )
            return {
                "ok": True,
                "username": login_name,
                "user_id": uid,
                "idp_mode": idp_mode,
                "password_synced": pwd_synced,
                "warnings": warnings,
            }
        finally:
            raw_password = ""

    def get_idp_user_groups(username: str, request: Request):
        """hub 登录及已注册场景服务查询用户的内部角色组名、账号启停与平台准入状态。
        直读 RoleStore、UserStatusStore / isc_users 与 PlatformAccessStore 唯一事实源。"""
        if not _any_service(request):
            return _json_error(403, "service token required")
        uname = str(username or "").strip()
        user_roles = list(roles.roles_of(uname) or [])
        is_adm = "platform-admin" in user_roles or "platform-admin" in set(roles_of(uname) or ())
        if is_adm:
            if "platform-admin" not in user_roles:
                user_roles.append("platform-admin")
            return {
                "groups": user_roles,
                "enabled": True,
                "platform_allowed": True,
                "deny_reason": "",
            }
        is_enabled = not UserStatusStore(engine).is_disabled(uname)
        if is_enabled:
            u_brief = get_user_brief(engine, uname)
            if u_brief is not None and not u_brief.get("enabled", True):
                is_enabled = False
        if not is_enabled:
            return {
                "groups": [],
                "enabled": False,
                "platform_allowed": False,
                "deny_reason": "disabled",
            }
        allowed, deny_reason = access_policy.check_access(uname)
        return {
            "groups": user_roles,
            "enabled": True,
            "platform_allowed": bool(allowed),
            "deny_reason": "" if allowed else (deny_reason or "not_authorized"),
        }

    def get_admin_access_policy(request: Request):
        _, err = _guard_admin(request)
        if err:
            return err
        snap = directory_snapshot(engine)
        policy, verdicts = access_policy.evaluate_directory_users(snap)
        total_cnt = len(snap.get("users") or [])
        auth_cnt = sum(1 for ok, _ in verdicts.values() if ok)
        return {
            "ok": True,
            "policy": policy,
            "stats": {
                "authorized_count": auth_cnt,
                "total_count": total_cnt,
            },
        }

    async def put_admin_access_policy(request: Request):
        actor, err = _guard_admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "请求体必须是合法 JSON")
        if not isinstance(body, dict):
            return _json_error(400, "请求体必须是 JSON 对象")
        try:
            updated = access_policy.set_policy(
                actor,
                mode=str(body.get("mode") or "scoped"),
                org_ids=body.get("org_ids") if "org_ids" in body else None,
                usernames=body.get("usernames") if "usernames" in body else None,
                default_new_user_policy=(
                    str(body.get("default_new_user_policy"))
                    if "default_new_user_policy" in body
                    else None
                ),
            )
        except ValueError as exc:
            return _json_error(400, str(exc))
        warnings: list[str] = []
        _evict(warnings=warnings)

        stopped_users: list[str] = []
        if callable(on_access_policy_change):
            try:
                res = await asyncio.to_thread(on_access_policy_change)
                if isinstance(res, list):
                    stopped_users = res
            except Exception as exc:
                logger.exception("执行准入策略变更联动回调失败")
                warnings.append(f"联动回收未准入实例失败：{exc}")
                stopped_users = []

        audit.record(
            actor,
            "access_policy_update",
            updated["mode"],
            {
                "mode": updated["mode"],
                "org_count": len(updated["org_ids"]),
                "user_count": len(updated["usernames"]),
                "stopped_count": len(stopped_users),
            },
        )
        snap = directory_snapshot(engine)
        _, verdicts = access_policy.evaluate_directory_users(snap)
        return {
            "ok": True,
            "policy": updated,
            "stopped": stopped_users,
            "warnings": warnings,
            "stats": {
                "authorized_count": sum(1 for ok, _ in verdicts.values() if ok),
                "total_count": len(snap.get("users") or []),
            },
        }

    def _kick_deleted(names):
        """ISC 删掉的人当场失效：删 hub 用户实体——实例停、令牌
        废、会话失锚（cookie 认出的用户已不存在）。用户数据卷
        不动，ISC 恢复同名账号后照常登回来。"""
        hub = os.environ.get("JUPYTERHUB_API_URL", "").rstrip("/")
        if not hub or not names:
            return
        headers = {"Authorization": f"token {service_token}"}
        for name in names:
            u = urllib.parse.quote(name, safe="")
            try:
                httpx.delete(
                    f"{hub}/users/{u}", headers=headers, timeout=10
                )
            except httpx.HTTPError:
                pass

    def _ensure_hub_users(names) -> int:
        """ISC 名录里的活跃用户当场在 hub 建档（admin:users）。
        ISC 是唯一账号权威：名录推来的人必须能登录，不能要求
        管理员再去 hub 侧手工建号。已存在（409）视为就位。
        hub 暂时不可达（起栈竞态）不吞错：返回失败数，由调用方回
        503 让 ISC 重推整包——静默放行会让建档永久丢失（实测栽过）。"""
        hub = os.environ.get("JUPYTERHUB_API_URL", "").rstrip("/")
        if not hub or not names:
            return 0
        headers = {"Authorization": f"token {service_token}"}
        unreachable = 0
        for name in names:
            u = urllib.parse.quote(name, safe="")
            try:
                httpx.post(f"{hub}/users/{u}", headers=headers,
                           timeout=10)
            except httpx.HTTPError:
                unreachable += 1
        # 新增或显式赋权准入用户在 Hub 建档后，异步通知 guardian 在内存富余时提前预热个人实例
        prewarm_on = (
            not os.environ.get("PYTEST_CURRENT_TEST")
            and str(os.environ.get("DSH_PREWARM_ENABLED", "1") or "1").strip().lower() in ("1", "true", "yes", "on")
        )
        if prewarm_on and unreachable == 0 and len(names) <= 24:
            warm_candidates = [
                str(n).strip()
                for n in names
                if str(n).strip()
                and not UserStatusStore(engine).is_disabled(str(n).strip())
                and access_policy.is_platform_access_allowed(str(n).strip())
            ]
            if warm_candidates:
                guardian_base = os.environ.get("DSH_GUARDIAN_URL", "http://hub:8091").rstrip("/")
                def _async_notify_prewarm(cands: list[str]) -> None:
                    import urllib.request as _ur
                    payload = json.dumps({"usernames": cands}, ensure_ascii=False).encode("utf-8")
                    req = _ur.Request(
                        f"{guardian_base}/instances/prewarm",
                        data=payload,
                        headers={"Authorization": f"Bearer {service_token}", "Content-Type": "application/json"},
                        method="POST",
                    )
                    try:
                        with _ur.build_opener(_ur.ProxyHandler({})).open(req, timeout=5.0):
                            pass
                    except Exception:
                        pass
                threading.Thread(target=_async_notify_prewarm, args=(warm_candidates,), daemon=True).start()
        return unreachable

    def _guard_admin(request: Request):
        name, source = identify(request)
        if not name:
            return None, _json_error(401, "login required")
        if source != "browser" or "platform-admin" not in roles_of(name):
            return None, _json_error(403, "forbidden")
        return name, None

    def list_roles(request: Request):
        name, err = _guard_admin(request)
        if err:
            return err
        return {"roles": roles.list(), "kinds": list(INTERNAL_ROLES)}

    async def grant_role(request: Request):
        name, err = _guard_admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        target_u = str((body or {}).get("username") or "").strip()
        target_r = str((body or {}).get("role") or "").strip()
        try:
            was_empty = not roles.list()
            roles.grant(target_u, target_r)
            if was_empty and name:
                roles.grant(name, "platform-admin")
        except ValueError as exc:
            return _json_error(400, str(exc))
        warnings: list[str] = []
        if target_r == "platform-admin":
            _sync_hub_admin_group(target_u, True, warnings=warnings)
            if was_empty and name and name != target_u:
                _sync_hub_admin_group(name, True, warnings=warnings)
        _evict(target_u, warnings=warnings)
        audit.record(name, "permission_change", target_u, {"grant": target_r})
        return {"ok": True, "warnings": warnings}

    def get_public_config(request: Request):
        """免登公开配置：返回品牌名、顶栏可关闭公告、资料库配额、极速 PTC 默认开关与自签根证书可用状态。"""
        return build_public_config_payload(engine)

    def get_public_root_ca(request: Request):
        """免登下载内网自签 20 年根证书（yudian-xiaoxin-root-ca.crt）。"""
        ca_path = _find_tls_ca_file()
        if ca_path is None:
            return _json_error(404, "当前环境未生成内网自签根证书（请先运行 deploy/tls/gen-intranet-cert.sh）")
        return Response(
            content=ca_path.read_bytes(),
            media_type="application/x-x509-ca-cert",
            headers={
                "Content-Disposition": 'attachment; filename="yudian-xiaoxin-root-ca.crt"',
                "Cache-Control": "public, max-age=3600",
            },
        )

    def get_admin_system_settings(request: Request):
        _, err = _guard_admin(request)
        if err:
            return err
        conf = config.get_all()
        return {
            "ok": True,
            "product_name": get_product_name(engine),
            "configured_product_name": str(conf.get("product_name") or ""),
            "login_notice": clean_employee_copy(conf.get("login_notice") or os.environ.get("DSH_LOGIN_NOTICE", "")),
            "announcement": parse_announcement_config(conf.get("announcement")),
            "raw_announcement": str(conf.get("announcement") or ""),
            "library_quota_mb": int(conf.get("library_quota_mb") or DEFAULT_LIBRARY_QUOTA_MB),
            "fast_mode_ptc_default": parse_fast_mode_ptc_default(conf.get("fast_mode_ptc_default")),
            "auto_thinking_upgrade": str(conf.get("auto_thinking_upgrade") or "0").strip().lower() in ("1", "true", "yes"),
            "tls_ca_available": _find_tls_ca_file() is not None,
        }

    async def put_admin_system_settings(request: Request):
        actor, err = _guard_admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        if not isinstance(body, dict):
            return _json_error(400, "bad json")
        changed: dict = {}
        if "product_name" in body:
            pname = str(body.get("product_name") or "").strip()[:60]
            config.set(actor, "product_name", pname)
            changed["product_name"] = pname
        if "login_notice" in body:
            lnotice = clean_employee_copy(body.get("login_notice"))[:200]
            config.set(actor, "login_notice", lnotice)
            changed["login_notice"] = lnotice
        if "announcement" in body:
            raw_ann = body.get("announcement")
            if isinstance(raw_ann, dict):
                cleaned_ann = dict(raw_ann)
                for _k in ("message", "text", "content"):
                    if _k in cleaned_ann and cleaned_ann[_k] is not None:
                        cleaned_ann[_k] = clean_employee_copy(cleaned_ann[_k])[:500]
                ann_str = json.dumps(cleaned_ann, ensure_ascii=False)
            else:
                ann_str = clean_employee_copy(raw_ann)[:600]
            config.set(actor, "announcement", ann_str)
            changed["announcement"] = bool(ann_str)
        if "library_quota_mb" in body:
            try:
                q_mb = max(64, min(102400, int(body.get("library_quota_mb"))))
            except (TypeError, ValueError):
                return _json_error(400, "资料库配额需为 64 ~ 102400 之间的整数（MB）")
            config.set(actor, "library_quota_mb", str(q_mb))
            changed["library_quota_mb"] = q_mb
        if "fast_mode_ptc_default" in body:
            ptc_v = "1" if bool(body.get("fast_mode_ptc_default")) else "0"
            config.set(actor, "fast_mode_ptc_default", ptc_v)
            changed["fast_mode_ptc_default"] = bool(body.get("fast_mode_ptc_default"))
        if "auto_thinking_upgrade" in body:
            en_bool = bool(body.get("auto_thinking_upgrade"))
            upg_v = "1" if en_bool else "0"
            config.set(actor, "auto_thinking_upgrade", upg_v)
            raw_s1 = (config.get("system_one_router") or "").strip()
            if raw_s1:
                try:
                    parsed_s1 = json.loads(raw_s1)
                    if isinstance(parsed_s1, dict):
                        parsed_s1["enabled"] = en_bool
                        config.set(actor, "system_one_router", json.dumps(parsed_s1, ensure_ascii=False))
                except ValueError:
                    pass
            changed["auto_thinking_upgrade"] = en_bool
        if changed:
            audit.record(actor, "announcement_update", "system_settings", changed)
        return get_admin_system_settings(request)

    def get_admin_users_permissions(request: Request):
        """『用户与权限』单大表统一接口：返回全量用户、单位/部门/岗位文本、登录准入布尔值与 granted_items 数组。"""
        _, err = _guard_admin(request)
        if err:
            return err
        snap = directory_snapshot(engine)
        policy, access_verdicts = access_policy.evaluate_directory_users(snap)
        explicit_map = access_policy.list_user_access_map()
        grants_map = catalog.list_all_grants_by_user() if catalog is not None else {}
        keep_alive_set = set(keep_alive.list_usernames())
        role_map: dict[str, list[str]] = {}
        for r in roles.list():
            role_map.setdefault(r["username"], []).append(r["role"])

        users_by_name = {u["username"]: u for u in (snap.get("users") or []) if u.get("username")}
        activity: dict[str, dict] = {}
        hub = os.environ.get("JUPYTERHUB_API_URL", "").rstrip("/")
        if hub and service_token:
            try:
                hr = httpx.get(
                    f"{hub}/users",
                    headers={"Authorization": f"token {service_token}"},
                    timeout=6.0,
                )
                if hr.status_code == 200:
                    for hu in hr.json() or []:
                        if isinstance(hu, dict) and hu.get("name"):
                            servers = hu.get("servers") or {}
                            activity[str(hu["name"])] = {
                                "last_activity": hu.get("last_activity") or "",
                                "running": any(s.get("ready") for s in servers.values()),
                            }
            except httpx.HTTPError:
                pass

        all_names = sorted(set(users_by_name) | set(activity) | set(explicit_map) | set(grants_map))
        disabled_set = UserStatusStore(engine).disabled_usernames()
        units_set: set[str] = set()
        depts_set: set[str] = set()
        rows_out: list[dict] = []
        for uname in all_names:
            u = users_by_name.get(uname) or {}
            act = activity.get(uname) or {}
            if uname in access_verdicts:
                pf_allowed, deny_reason = access_verdicts[uname]
            else:
                pf_allowed, deny_reason = access_policy.check_access(uname)
            unit_name = str(u.get("company_name") or "").strip()
            dept_name = str(u.get("dept") or u.get("dept_path") or "").strip()
            if unit_name:
                units_set.add(unit_name)
            if dept_name:
                depts_set.add(dept_name)
            rows_out.append(
                {
                    "user_id": u.get("user_id") or "",
                    "username": uname,
                    "real_name": u.get("real_name") or "",
                    "unit_name": unit_name,
                    "company_name": unit_name,
                    "dept_name": dept_name,
                    "dept": u.get("dept_path") or dept_name,
                    "bizorg_id": u.get("bizorg_id") or "",
                    "bizorg_ids": list(u.get("bizorg_ids") or []),
                    "position": u.get("position_name") or "",
                    "position_name": u.get("position_name") or "",
                    "position_code": u.get("position_code") or "",
                    "duty": u.get("duty") or "",
                    "job": u.get("job") or "",
                    "employ_no": u.get("employ_no") or "",
                    "mobile": u.get("mobile") or "",
                    "email": u.get("email") or "",
                    "user_status": u.get("user_status") or "1",
                    "source": u.get("source") or ("isc" if u.get("user_id") else "local"),
                    "manual_override": bool(u.get("manual_override", False)),
                    "enabled": bool(u.get("enabled", uname not in disabled_set)),
                    "allowed": bool(pf_allowed),
                    "platform_allowed": bool(pf_allowed),
                    "explicit_allowed": explicit_map.get(uname),
                    "deny_reason": deny_reason,
                    "roles": role_map.get(uname, []),
                    "keep_alive": uname in keep_alive_set,
                    "running": bool(act.get("running")),
                    "last_activity": act.get("last_activity") or "",
                    "granted_items": grants_map.get(uname, []),
                }
            )

        assignable_items = []
        if catalog is not None:
            for cit in catalog.list_all():
                assignable_items.append(
                    {
                        "item": cit["item"],
                        "title": cit["title"],
                        "category": cit["category"],
                        "visibility_mode": cit["visibility_mode"],
                        "default_enabled": cit["default_enabled"],
                    }
                )

        idp_rt = _resolve_idp_runtime_info()
        return {
            "ok": True,
            "users": rows_out,
            "units": sorted(units_set),
            "depts": sorted(depts_set),
            "access_policy": policy,
            "assignable_items": assignable_items,
            "idp_info": {
                "mode": idp_rt["mode"],
                "label": idp_rt["label"],
            },
        }

    async def post_admin_users_permissions_batch(request: Request):
        """支持单人或多选用户批量设置登录准入开关 + 增删覆写 granted_items；全量前置校验零半提交，0ms 驱逐缓存并联动踢会话。"""
        actor, err = _guard_admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        if not isinstance(body, dict):
            return _json_error(400, "bad json")

        raw_users = body.get("usernames")
        if raw_users is None and body.get("username"):
            raw_users = [body.get("username")]
        target_users = access_policy._clean_str_list(raw_users)
        has_policy_change = "default_new_user_policy" in body or "mode" in body
        has_allowed = "allowed" in body and body["allowed"] is not None
        has_enabled = "enabled" in body and body["enabled"] is not None
        has_grants = "granted_items" in body
        has_user_mutation = has_allowed or has_enabled or has_grants

        # ---- 阶段 1：全量前置校验（任何失败立即返回 400 且零落库） ----
        if not target_users and not has_policy_change:
            return _json_error(400, "请至少选择 1 名目标用户或指定全局默认准入策略")
        if has_user_mutation and not target_users:
            return _json_error(400, "请至少选择 1 名目标用户")

        next_mode: str | None = None
        next_new_user_pol: str | None = None
        if has_policy_change:
            cur_pol = access_policy.get_policy()
            cand_mode = str(body.get("mode") if "mode" in body and body.get("mode") is not None else cur_pol["mode"])
            cand_new_pol = (
                str(body["default_new_user_policy"])
                if "default_new_user_policy" in body and body.get("default_new_user_policy") is not None
                else cur_pol.get("default_new_user_policy")
            )
            try:
                access_policy.validate_policy_params(
                    mode=cand_mode,
                    default_new_user_policy=cand_new_pol,
                )
            except ValueError as exc:
                return _json_error(400, str(exc))
            next_mode = cand_mode
            next_new_user_pol = cand_new_pol

        want_allowed: bool | None = bool(body["allowed"]) if has_allowed else None
        if want_allowed is False:
            for u in target_users:
                if u == actor or "platform-admin" in set(roles_of(u) or ()):
                    return _json_error(400, f"不能撤回平台管理员（{u}）的登录准入权限")

        want_en: bool | None = bool(body["enabled"]) if has_enabled else None
        if want_en is False:
            for u in target_users:
                if u == actor or "platform-admin" in set(roles_of(u) or ()):
                    return _json_error(400, f"不能停用平台管理员（{u}）账号")

        grant_mode = str(body.get("grant_mode") or "replace").strip().lower()
        if "grant_mode" in body or has_grants:
            if grant_mode not in VALID_GRANT_MODES:
                return _json_error(400, "grant_mode 仅支持 replace / add / remove")

        clean_grant_items: list[str] = []
        if has_grants:
            if catalog is None:
                return _json_error(400, "当前平台未挂载能力目录，无法执行能力赋权")
            raw_grants = body.get("granted_items")
            if not isinstance(raw_grants, list):
                return _json_error(400, "granted_items 必须为能力 ID 数组")
            valid_ids = {x["item"] for x in catalog.list_all()}
            bad_ids: list[str] = []
            for x in raw_grants:
                if not isinstance(x, str):
                    return _json_error(400, "granted_items 中的能力 ID 必须为字符串")
                sid = x.strip()
                if not sid:
                    continue
                if sid not in valid_ids:
                    bad_ids.append(sid)
                elif sid not in clean_grant_items:
                    clean_grant_items.append(sid)
            if bad_ids:
                return _json_error(400, f"存在不存在的能力 ID: {', '.join(bad_ids)}")

        # ---- 阶段 2：全部校验通过，执行落库与状态联动 ----
        if has_policy_change and next_mode is not None:
            access_policy.set_policy(
                actor,
                mode=next_mode,
                default_new_user_policy=next_new_user_pol,
            )
        if want_allowed is not None:
            access_policy.set_user_access_batch(actor, target_users, want_allowed, note="ops_batch")
        if want_en is not None:
            status_store = UserStatusStore(engine)
            for u in target_users:
                status_store.set_disabled(u, not want_en, actor=actor, reason="ops_batch")
        if has_grants and catalog is not None:
            for u in target_users:
                catalog.set_user_grants(actor, u, clean_grant_items, mode=grant_mode)

        def _sync_batch_hub_state() -> tuple[list[str], list[str], list[str]]:
            _stopped: list[str] = []
            _ensured: list[str] = []
            _warns: list[str] = []
            for u in target_users:
                _evict(u, warnings=_warns)
                is_dis = UserStatusStore(engine).is_disabled(u)
                is_ok = (not is_dis) and access_policy.is_platform_access_allowed(u)
                if not is_ok:
                    kick_res = stop_and_kick_hub_user(u, service_token=service_token)
                    _warns.extend(kick_res["warnings"])
                    if kick_res["kicked"]:
                        _stopped.append(u)
                else:
                    _ensured.append(u)
            if _ensured:
                unreach = _ensure_hub_users(_ensured)
                if unreach > 0:
                    msg = f"Hub 用户建档通信失败（{unreach} 名用户未就位）"
                    logger.warning(msg)
                    _warns.append(msg)
            if has_policy_change:
                _evict(warnings=_warns)
            return _stopped, _ensured, _warns

        stopped_users, ensured_users, warnings = await asyncio.to_thread(_sync_batch_hub_state)
        if has_policy_change:
            if callable(on_access_policy_change):
                try:
                    extra_stopped = await asyncio.to_thread(on_access_policy_change)
                    if isinstance(extra_stopped, list):
                        for su in extra_stopped:
                            if su not in stopped_users:
                                stopped_users.append(su)
                except Exception as exc:
                    logger.exception("批量权限变更触发准入策略回调失败")
                    warnings.append(f"联动回收未准入实例失败：{exc}")

        audit.record(
            actor,
            "user_permissions_batch",
            ",".join(target_users[:5]) or "policy",
            {
                "user_count": len(target_users),
                "grant_mode": grant_mode if has_grants else "",
                "stopped_count": len(stopped_users),
            },
        )
        return {
            "ok": True,
            "hub_synced": len(warnings) == 0,
            "updated_count": len(target_users),
            "stopped": stopped_users,
            "warnings": warnings,
            "access_policy": access_policy.get_policy(),
        }

    async def get_admin_users_import_template(request: Request):
        """下载『用户与权限』双 Sheet 标准 Excel 模板（含当前平台已接入场景与能力字典）。"""
        _, err = _guard_admin(request)
        if err:
            return err
        from app.roster_import import generate_user_permissions_template_bytes

        items = catalog.list_all() if catalog is not None else []
        xlsx_bytes = await asyncio.to_thread(generate_user_permissions_template_bytes, items)
        return Response(
            content=xlsx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": "attachment; filename*=UTF-8''%E7%94%A8%E6%88%B7%E4%B8%8E%E6%9D%83%E9%99%90%E5%AF%BC%E5%85%A5%E6%A8%A1%E6%9D%BF.xlsx",
                "Cache-Control": "no-store",
            },
        )

    async def post_admin_users_import_excel(request: Request):
        """幂等批量建号/更新单位部门岗位文本/设置登录准入与 user_capability_grants（严禁派生假 orgs），支持 dry_run 预检。"""
        actor, err = _guard_admin(request)
        if err:
            return err
        from app.roster_import import parse_user_permissions_excel_bytes

        ctype = str(request.headers.get("content-type") or "").lower()
        filename = "users.xlsx"
        raw_bytes = b""
        dry_run = _parse_bool_flag(request.query_params.get("dry_run"))
        if "multipart/form-data" in ctype:
            form = await request.form()
            if not dry_run and form.get("dry_run") is not None:
                dry_run = _parse_bool_flag(form.get("dry_run"))
            up = form.get("file")
            if up is None or not hasattr(up, "read"):
                return _json_error(400, "请上传 .xlsx 或 .csv 文件（字段名 file）")
            filename = str(getattr(up, "filename", "") or "users.xlsx")
            raw_bytes = await up.read()
        else:
            try:
                body = await request.json()
            except Exception:
                return _json_error(400, "请通过 multipart/form-data 上传文件或提交 JSON Base64 载荷")
            if not isinstance(body, dict):
                return _json_error(400, "bad json")
            if not dry_run and "dry_run" in body:
                dry_run = _parse_bool_flag(body.get("dry_run"))
            import base64

            filename = str(body.get("filename") or "users.xlsx")
            b64 = str(body.get("content_base64") or "").strip()
            if not b64:
                return _json_error(400, "缺少文件内容（content_base64）")
            try:
                raw_bytes = base64.b64decode(b64, validate=False)
            except Exception:
                return _json_error(400, "content_base64 解码失败")

        if len(raw_bytes) > 20 * 1024 * 1024:
            return _json_error(413, "导入文件大小超过 20MB 上限")

        valid_ids = {x["item"] for x in catalog.list_all()} if catalog is not None else None
        try:
            parsed = await asyncio.to_thread(
                parse_user_permissions_excel_bytes,
                filename=filename,
                content=raw_bytes,
                valid_item_ids=valid_ids,
            )
        except ValueError as exc:
            return _json_error(400, str(exc))
        except Exception as exc:
            return _json_error(400, f"解析 Excel 导入文件失败：{str(exc)[:180]}")

        records = parsed.get("records") or []
        errors = parsed.get("errors") or []
        ts_now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        created_cnt = 0
        updated_cnt = 0
        allowed_to_ensure: list[str] = []
        revoked_to_kick: list[str] = []
        existing_grants_map = catalog.list_all_grants_by_user() if catalog is not None else {}

        existing_map: dict[str, dict] = {}
        with engine.connect() as conn:
            for r in conn.execute(
                sqla_text(
                    "SELECT user_id, login_name, real_name, bizorg_id, position_name,"
                    " duty, employ_no, email, mobile, job, raw"
                    " FROM isc_users WHERE COALESCE(is_deleted, 0) = 0"
                    " ORDER BY update_date ASC"
                )
            ):
                ln = str(r.login_name or "").strip()
                if ln:
                    raw_d = parse_raw_json_col(r.raw)
                    existing_map[ln] = {
                        "user_id": str(r.user_id or f"u-{ln}"),
                        "real_name": str(r.real_name or ""),
                        "bizorg_id": str(r.bizorg_id or ""),
                        "position_name": str(r.position_name or ""),
                        "duty": str(r.duty or ""),
                        "employ_no": str(r.employ_no or ""),
                        "email": str(r.email or ""),
                        "mobile": str(r.mobile or ""),
                        "job": str(r.job or ""),
                        "raw": raw_d,
                    }

        sync_batch: list[dict] = []
        preview_rows: list[dict] = []
        grant_ops: list[tuple[str, str, list[str]]] = []
        access_ops: list[tuple[str, bool]] = []
        for rec in records:
            uname = rec["username"]
            prev = existing_map.get(uname)
            if prev:
                updated_cnt += 1
            else:
                created_cnt += 1
            prev_raw = dict((prev or {}).get("raw") or {})
            unit_val = rec["unit_name"] or str(prev_raw.get("COMPANY_NAME") or prev_raw.get("company_name") or "")
            dept_val = rec["dept_name"] or str(prev_raw.get("DEPT_NAME") or prev_raw.get("dept") or "")
            real_name_val = rec["real_name"] or (prev or {}).get("real_name") or uname
            pos_val = rec["position"] or (prev or {}).get("position_name") or ""
            is_adm_target = (uname == actor) or ("platform-admin" in set(roles_of(uname) or ()))
            eff_allowed = True if is_adm_target else bool(rec["allowed"])
            g_action = str(rec.get("grant_action") or "keep")
            prev_grants = list(existing_grants_map.get(uname) or [])
            if g_action == "clear":
                next_grants: list[str] = []
            elif g_action == "replace":
                next_grants = list(rec.get("granted_items") or [])
            else:
                next_grants = prev_grants

            preview_rows.append(
                {
                    "row": rec["row"],
                    "action": "update" if prev else "create",
                    "username": uname,
                    "real_name": real_name_val,
                    "unit_name": unit_val,
                    "dept_name": dept_val,
                    "position": pos_val,
                    "allowed": eff_allowed,
                    "grant_action": g_action,
                    "previous_grants": prev_grants,
                    "next_grants": next_grants,
                }
            )
            sync_batch.append(
                {
                    "USER_ID": (prev or {}).get("user_id") or f"u-{uname}",
                    "LOGIN_NAME": uname,
                    "REAL_NAME": real_name_val,
                    "USER_STATUS": "1",
                    "BIZORG_ID": (prev or {}).get("bizorg_id") or "",
                    "COMPANY_NAME": unit_val,
                    "DEPT_NAME": dept_val,
                    "POSITION_NAME": pos_val,
                    "DUTY": (prev or {}).get("duty") or "",
                    "EMPLOY_NO": (prev or {}).get("employ_no") or "",
                    "EMAIL": (prev or {}).get("email") or "",
                    "MOBILE": (prev or {}).get("mobile") or "",
                    "JOB": (prev or {}).get("job") or "",
                    "IS_DELETED": "0",
                    "UPDATE_DATE": ts_now,
                }
            )
            access_ops.append((uname, eff_allowed))
            if g_action in ("clear", "replace"):
                grant_ops.append((uname, g_action, next_grants))
            if eff_allowed:
                allowed_to_ensure.append(uname)
            else:
                revoked_to_kick.append(uname)

        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "imported_count": len(records),
                "created_count": created_cnt,
                "updated_count": updated_cnt,
                "error_count": len(errors),
                "errors": errors,
                "preview": preview_rows,
            }

        def _persist_and_sync_excel() -> list[str]:
            for uname, eff_allowed in access_ops:
                access_policy.set_user_access_batch(actor, [uname], eff_allowed, note="excel_import")
            if catalog is not None:
                for uname, g_action, next_grants in grant_ops:
                    catalog.set_user_grants(actor, uname, [] if g_action == "clear" else next_grants, mode="replace")
            if sync_batch:
                idp_sync.apply("syncUser", sync_batch)

            _warns: list[str] = []
            if allowed_to_ensure:
                unreach = _ensure_hub_users(allowed_to_ensure)
                if unreach > 0:
                    msg = f"Hub 用户建档通信失败（{unreach} 名用户未就位）"
                    logger.warning(msg)
                    _warns.append(msg)
            for ku in revoked_to_kick:
                kick_res = stop_and_kick_hub_user(ku, service_token=service_token)
                _warns.extend(kick_res["warnings"])
            _evict(warnings=_warns)
            return _warns

        warnings = await asyncio.to_thread(_persist_and_sync_excel)

        audit.record(
            actor,
            "user_excel_import",
            filename[:180],
            {
                "imported_count": len(records),
                "created_count": created_cnt,
                "updated_count": updated_cnt,
                "error_count": len(errors),
            },
        )
        return {
            "ok": True,
            "dry_run": False,
            "hub_synced": len(warnings) == 0,
            "imported_count": len(records),
            "created_count": created_cnt,
            "updated_count": updated_cnt,
            "error_count": len(errors),
            "errors": errors,
            "warnings": warnings,
        }

    def list_services(request: Request):
        """服务接入名单：实例拿它放行 internal（不含令牌）。"""
        if _service(request):
            return {"services": services.list()}
        name, source = identify(request)
        if not name or source != "instance":
            return _json_error(403, "forbidden")
        return {"services": services.list()}

    def get_service_registry(request: Request):
        """hub 启动时拉取的服务接线表（含 api_token）。服务令牌专用。"""
        if not _service(request):
            return _json_error(403, "service token required")
        return {"services": services.list(with_token=True)}

    def admin_list_services(request: Request):
        name, err = _guard_admin(request)
        if err:
            return err
        return {"services": services.list()}

    async def admin_register_service(request: Request):
        name, err = _guard_admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        try:
            bobj = body if isinstance(body, dict) else {}
            if bobj.get("upsert"):
                svc = services.upsert(
                    name,
                    str(bobj.get("name") or ""),
                    str(bobj.get("url") or ""),
                    healthz=str(bobj.get("healthz") or "/healthz"),
                    title=str(bobj.get("title") or ""),
                    token=str(bobj.get("token") or "") or None,
                )
            else:
                svc = services.register(
                    name,
                    str(bobj.get("name") or ""),
                    str(bobj.get("url") or ""),
                    healthz=str(bobj.get("healthz") or "/healthz"),
                    title=str(bobj.get("title") or ""),
                )
        except ValueError as exc:
            return _json_error(400, str(exc))
        audit.record(name, "service_register", svc["name"],
                     {"url": svc["url"]})
        # 令牌只在这里给一次：管理员拿去配服务容器 env；
        # hub 自己从注册表读，不需要管理员再手抄。
        return {"ok": True, "service": svc}

    def admin_revoke_service(svc_name: str, request: Request):
        name, err = _guard_admin(request)
        if err:
            return err
        if not services.revoke(svc_name):
            return _json_error(404, "not found")
        audit.record(name, "service_revoke", svc_name, {})
        return {"ok": True}

    async def revoke_role(request: Request):
        name, err = _guard_admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        target_user = str((body or {}).get("username") or "").strip()
        target_role = str((body or {}).get("role") or "").strip()
        if target_user == name and target_role == "platform-admin":
            return _json_error(400, "不能撤销本人当前的平台管理员权限")
        if not roles.revoke(target_user, target_role):
            return _json_error(404, "not found")
        warnings: list[str] = []
        if target_role == "platform-admin":
            _sync_hub_admin_group(target_user, False, warnings=warnings)
        _evict(target_user, warnings=warnings)
        audit.record(name, "permission_change", target_user, {"revoke": target_role})
        return {"ok": True, "warnings": warnings}

    def _hard_delete_user_records(target_uname: str) -> None:
        """彻底清理指定非管理员成员在平台库及 Hub 中的全部台账（保留业务应用独立分库）。"""
        from sqlalchemy import inspect as sa_inspect

        with engine.begin() as conn:
            insp = sa_inspect(conn)
            uids = [
                str(r.user_id)
                for r in conn.execute(
                    sqla_text("SELECT user_id FROM isc_users WHERE login_name = :ln"),
                    {"ln": target_uname},
                )
            ]
            for uid in uids:
                conn.execute(sqla_text("DELETE FROM isc_user_orgs WHERE user_id = :uid"), {"uid": uid})
            conn.execute(sqla_text("DELETE FROM isc_users WHERE login_name = :ln"), {"ln": target_uname})
            for tbl in (
                "seen_users",
                "platform_user_access",
                "user_capability_grants",
                "user_enables",
                "platform_disabled_users",
                "platform_user_roles",
            ):
                if not insp.has_table(tbl):
                    continue
                try:
                    with conn.begin_nested():
                        conn.execute(sqla_text(f"DELETE FROM {tbl} WHERE username = :u"), {"u": target_uname})
                except Exception:
                    pass
        try:
            keep_alive.set(target_uname, False)
        except Exception:
            pass

    def _is_non_isc_test_account(uname: str, u_row: dict | None, admin_set: set[str], actor: str) -> bool:
        if not uname or uname == actor or uname in admin_set:
            return False
        if not u_row:
            return True
        src = str(u_row.get("source") or "").strip().lower()
        uid = str(u_row.get("user_id") or "").strip().lower()
        if src == "local" or uid.startswith("manual-"):
            return True
        return False

    async def put_admin_catalog_item_grants(item_id: str, request: Request):
        """按能力视角反向批量勾选/设置该能力（应用/数字员工/技能/连接器/插件）的授权成员名单，双向实时同步。"""
        actor, err = _guard_admin(request)
        if err:
            return err
        if catalog is None:
            return _json_error(400, "能力目录未初始化")
        clean_item = urllib.parse.unquote(item_id or "").strip()
        row = catalog.get_item(clean_item)
        if not row:
            return _json_error(404, f"能力目录中不存在项: {clean_item}")
        if clean_item == "preset-standard":
            return _json_error(400, "办公助手常驻全员公开，不可收紧为定向授权")
        try:
            body = await request.json()
        except Exception:
            return _json_error(400, "bad json")
        if not isinstance(body, dict):
            return _json_error(400, "bad json")

        raw_users = body.get("usernames")
        if not isinstance(raw_users, list):
            return _json_error(400, "usernames 必须是账号字符串数组")
        target_users = access_policy._clean_str_list(raw_users)
        vis_mode = body.get("visibility_mode")
        if vis_mode is not None:
            vm = str(vis_mode).strip().lower()
            if vm not in ("public", "assigned"):
                return _json_error(400, "visibility_mode 仅支持 public 或 assigned")
        else:
            vm = None

        updated = catalog.update_acl(
            clean_item,
            actor=actor,
            visibility_mode=vm,
            usernames=target_users,
        )
        if not updated:
            return _json_error(404, f"更新能力授权失败: {clean_item}")
        if updated.get("category") == "app":
            for child_p in catalog.list_all(category="preset"):
                if child_p.get("source") == "app_bundle" and (child_p.get("spec") or {}).get("sourceApp") == clean_item:
                    catalog.update_acl(
                        child_p["item"],
                        actor=actor,
                        visibility_mode=updated["visibility_mode"],
                        usernames=updated["usernames"],
                    )
        warnings: list[str] = []
        _evict(warnings=warnings)
        audit.record(
            actor,
            "catalog_acl_update",
            clean_item,
            {
                "via": "per_capability_grants",
                "visibility_mode": updated["visibility_mode"],
                "user_count": len(updated["usernames"]),
            },
        )
        return {
            "ok": True,
            "item": updated["item"],
            "visibility_mode": updated["visibility_mode"],
            "usernames": updated["usernames"],
            "warnings": warnings,
        }

    def delete_admin_user(username: str, request: Request):
        """单删平台成员（强制保护 platform-admin 与当前操作人），同步移除 Hub 实例及会话。"""
        actor, err = _guard_admin(request)
        if err:
            return err
        target_u = urllib.parse.unquote(username or "").strip()
        if not target_u:
            return _json_error(400, "用户名不能为空")
        if target_u == actor or "platform-admin" in set(roles_of(target_u) or ()) or "platform-admin" in set(roles.roles_of(target_u) or ()):
            return _json_error(400, f"禁止删除平台管理员或当前本人账号（{target_u}）")
        _hard_delete_user_records(target_u)
        warnings: list[str] = []
        kick_res = stop_and_kick_hub_user(target_u, service_token=service_token)
        warnings.extend(kick_res["warnings"])
        _kick_deleted([target_u])
        _evict(target_u, warnings=warnings)
        audit.record(actor, "admin_user_delete", target_u, {"kicked": kick_res["kicked"]})
        return {"ok": True, "username": target_u, "warnings": warnings}

    async def post_admin_cleanup_non_isc_users(request: Request):
        """正式上线前清理本地测试账号：支持 dry_run=true 预览与正式批量清理，硬保护管理员与 ISC 来源账号。"""
        actor, err = _guard_admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            return _json_error(400, "bad json")
        dry_run = bool(body.get("dry_run", True))
        requested_subset = body.get("usernames") if isinstance(body.get("usernames"), list) else None
        subset_set = {str(x).strip() for x in requested_subset if str(x).strip()} if requested_subset is not None else None

        snap = directory_snapshot(engine)
        users_by_name = {u["username"]: u for u in (snap.get("users") or []) if u.get("username")}
        admin_set = {r["username"] for r in roles.list() if r.get("role") == "platform-admin" and r.get("username")}
        admin_set |= {u for u in users_by_name if "platform-admin" in set(roles_of(u) or ())}
        if actor:
            admin_set.add(actor)

        # 覆盖仅在 seen_users / explicit_map / grants_map 中出现而不在 isc_users 的游离本地测试账号
        candidate_names = set(users_by_name.keys()) | set(access_policy.list_user_access_map().keys())
        if catalog is not None:
            candidate_names |= set(catalog.list_all_grants_by_user().keys())

        candidates: list[dict] = []
        protected: list[str] = []
        for uname in sorted(candidate_names):
            if subset_set is not None and uname not in subset_set:
                continue
            u_row = users_by_name.get(uname)
            if uname in admin_set:
                protected.append(uname)
                continue
            if _is_non_isc_test_account(uname, u_row, admin_set, actor):
                candidates.append(
                    {
                        "username": uname,
                        "real_name": (u_row or {}).get("real_name") or uname,
                        "source": (u_row or {}).get("source") or "local",
                        "user_id": (u_row or {}).get("user_id") or "",
                        "dept": (u_row or {}).get("dept_path") or "",
                    }
                )

        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "count": len(candidates),
                "candidates": candidates,
                "protected_admins": sorted(admin_set),
            }

        deleted_names: list[str] = []
        warnings: list[str] = []
        for c in candidates:
            uname = c["username"]
            _hard_delete_user_records(uname)
            kick_res = stop_and_kick_hub_user(uname, service_token=service_token)
            warnings.extend(kick_res["warnings"])
            deleted_names.append(uname)
        if deleted_names:
            _kick_deleted(deleted_names)
        _evict(warnings=warnings)
        audit.record(
            actor,
            "admin_users_cleanup_non_isc",
            f"count:{len(deleted_names)}",
            {"deleted": deleted_names[:30], "total": len(deleted_names)},
        )
        return {
            "ok": True,
            "dry_run": False,
            "deleted_count": len(deleted_names),
            "deleted": deleted_names,
            "warnings": warnings,
        }

    app.add_api_route(prefix + "/api/foundation/me", foundation_me, methods=["GET"])
    app.add_api_route(prefix + "/api/audit", post_audit, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/audit", get_audit, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/audit/export.csv", export_audit_csv, methods=["GET"])
    app.add_api_route(
        prefix + "/api/admin/audit/sessions", get_audit_sessions, methods=["GET"]
    )
    app.add_api_route(prefix + "/api/idp/isc/soap", post_idp_soap, methods=["POST"])
    app.add_api_route(prefix + "/api/idp/directory", get_idp_directory, methods=["GET"])
    app.add_api_route(
        prefix + "/api/admin/roles", list_roles, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/roles", grant_role, methods=["POST"]
    )
    app.add_api_route(
        prefix + "/api/admin/roles", revoke_role, methods=["DELETE"]
    )
    app.add_api_route(
        prefix + "/api/public/config", get_public_config, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/public-config", get_public_config, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/public/root-ca.crt", get_public_root_ca, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/system-settings", get_admin_system_settings, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/system-settings", put_admin_system_settings, methods=["PUT"]
    )
    app.add_api_route(
        prefix + "/api/admin/users/permissions", get_admin_users_permissions, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/users/permissions/batch",
        post_admin_users_permissions_batch,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/users/import-template.xlsx",
        get_admin_users_import_template,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/users/import-excel",
        post_admin_users_import_excel,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/users/cleanup-non-isc",
        post_admin_cleanup_non_isc_users,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/users/{username}",
        delete_admin_user,
        methods=["DELETE"],
    )
    app.add_api_route(
        prefix + "/api/admin/catalog/{item_id:path}/grants",
        put_admin_catalog_item_grants,
        methods=["PUT"],
    )
    app.add_api_route(
        prefix + "/api/services", list_services, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/services/registry",
        get_service_registry,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/services", admin_list_services, methods=["GET"]
    )
    app.add_api_route(
        prefix + "/api/admin/services",
        admin_register_service,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/services/{svc_name}",
        admin_revoke_service,
        methods=["DELETE"],
    )
    app.add_api_route(prefix + "/api/idp/sync", post_idp_sync, methods=["POST"])
    app.add_api_route(
        prefix + "/api/idp/jit_upsert",
        post_idp_jit_upsert,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/idp/sync-portal",
        post_admin_sync_portal,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/idp/roster-template",
        get_admin_roster_template,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/idp/import-roster",
        post_admin_import_roster,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/idp/manual-org",
        post_admin_manual_org,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/admin/idp/manual-user",
        post_admin_manual_user,
        methods=["POST"],
    )
    app.add_api_route(
        prefix + "/api/idp/user_groups/{username}",
        get_idp_user_groups,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/access-policy",
        get_admin_access_policy,
        methods=["GET"],
    )
    app.add_api_route(
        prefix + "/api/admin/access-policy",
        put_admin_access_policy,
        methods=["PUT"],
    )
