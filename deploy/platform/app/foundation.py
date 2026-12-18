"""预装规则和操作审计。审计只追加，不提供删除。"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import weakref
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import inspect, text

_SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")


PLATFORM_VERSION = "1.2.12"
DEFAULT_LIBRARY_QUOTA_MB = 2048
DEFAULT_PLATFORM_INTERNAL_URL = "http://platform:8000"


def parse_fast_mode_ptc_default(raw_val: object) -> bool:
    """解析极速档默认开启 PTC 布尔开关（默认开启并配 TS 语法自愈护栏，可在 /ops 按档位在线切换）。"""
    if raw_val is None or str(raw_val).strip() == "":
        return True
    return str(raw_val).strip().lower() in ("1", "true", "yes")


def get_platform_version() -> str:
    """读取平台底座当前语义化版本号（优先 DSH_PLATFORM_VERSION，默认同源对齐 PLATFORM_VERSION）。"""
    return os.environ.get("DSH_PLATFORM_VERSION", "").strip() or PLATFORM_VERSION


def get_platform_internal_url() -> str:
    """读取容器内网访问控制面底座的地址（支持 DSH_INSTANCE_PLATFORM_URL / DSH_PLATFORM_INTERNAL_URL 覆盖）。"""
    raw = (
        os.environ.get("DSH_INSTANCE_PLATFORM_URL")
        or os.environ.get("DSH_PLATFORM_INTERNAL_URL")
        or DEFAULT_PLATFORM_INTERNAL_URL
    )
    return raw.strip().rstrip("/") or DEFAULT_PLATFORM_INTERNAL_URL


def now_iso() -> str:
    """统一生成 UTC ISO-8601 时间戳。"""
    return datetime.now(timezone.utc).isoformat()


def normalize_pep503(name: str) -> str:
    """PEP 503 项目名称归一化：连续的 - / _ / . 折叠为单个 - 并转小写。"""
    return re.sub(r"[-_.]+", "-", str(name or "").strip()).lower().strip("-")


ACTIONS = {
    "login",
    "logout",
    "account_update",
    "access_policy_update",
    "permission_change",
    "plugin_publish",
    "plugin_unpublish",
    "pypi_upload",
    "pypi_delete",
    "npm_upload",
    "npm_delete",
    "artifact_upload",
    "artifact_delete",
    "mirror_meta_update",
    "mirror_request_submit",
    "mirror_request_handle",
    "catalog_acl_update",
    "workshop_save",
    "workshop_delete",
    "workshop_ban",
    "workshop_unban",
    "publish_request_submit",
    "publish_request_approve",
    "publish_request_reject",
    "egress_whitelist_add",
    "egress_whitelist_toggle",
    "egress_whitelist_remove",
    "egress_test",
    "egress_blocked",
    "mcp_probe",
    "library_sync",
    "library_read",
    "library_search",
    "instance_start",
    "instance_stop",
    "instance_keep_alive_update",
    "instance_prewarm_trigger",
    "automation_trigger",
    "automation_key_create",
    "automation_key_update",
    "automation_key_revoke",
    "open_api_call",
    "open_service_upsert",
    "open_service_delete",
    "backup_export",
    "preset_select",
    "user_input",
    "assistant_step",
    "command",
    "file_write",
    "file_read",
    "workspace_upload",
    "workspace_download",
    "workspace_mkdir",
    "fetch_url",
    "browser_url",
    "mcp_add",
    "mcp_call",
    "ptc_call",
    "tool_call",
    "turn_end",
    "approval",
    "subagent",
    "toolbox_install",
    "toolbox_uninstall",
    "service_register",
    "service_revoke",
    "model_tier",
    "model_backup",
    "model_pool_add",
    "model_pool_remove",
    "model_pool_discover",
    "ops_recycle",
    "runtime_quota",
    "egress_mode_change",
    "isc_syncUser",
    "isc_syncBizOrganization",
    "isc_syncBizRole",
    "isc_syncBizRoleGroup",
    "isc_syncBizOrgRole",
    "isc_syncBizRoleOfUser",
    "isc_syncBizOrgRoleOfUser",
    "isc_jit_upsert",
    "isc_portal_sync",
    "roster_import",
    "preflight_check",
    "instance_reset_plugins",
    "diagnostics_export",
    "deployment_snapshot_export",
    "model_pool_update",
    "manual_org_upsert",
    "manual_user_upsert",
    "admin_inspect_instance",
    "feedback_submit",
    "feedback_reply",
    "open_category_upsert",
    "open_category_delete",
    "catalog_media_upload",
    "user_permissions_batch",
    "user_excel_import",
    "announcement_update",
    "open_capability_bindings_update",
    "admin_api_client_debug",
    "model_tier_defs_save",
    "model_tier_def_delete",
    "model_router_update",
    "app_runtime_config_update",
    "admin_gateway_resilience",
    "admin_user_delete",
    "admin_users_cleanup_non_isc",
    "collab_doc_create",
    "collab_acl_update",
    "collab_snapshot_create",
    "collab_rollback",
    "collab_save_to_library",
    "library_share_create",
    "library_share_update",
    "library_share_revoke",
    "library_share_file_upload",
    "library_share_file_delete",
    "collab_kb_settings_update",
    "user_kb_token_create",
    "user_kb_token_update",
    "user_kb_token_delete",
    "library_index_trigger",
    "library_index_scan",
    "schedule_instance_wake",
    "schedule_instance_autostop",
    "instance_pause",
    "instance_unpause",
    "instance_restart",
    "session_delete",
}

# 实例令牌只能记自己的动作。账号、权限、上下架由 hub 的服务令牌记。
INSTANCE_ACTIONS = {
    "preset_select",
    "user_input",
    "assistant_step",
    "command",
    "file_write",
    "file_read",
    "workspace_upload",
    "workspace_download",
    "workspace_mkdir",
    "fetch_url",
    "browser_url",
    "egress_blocked",
    "mcp_add",
    "mcp_call",
    "ptc_call",
    "tool_call",
    "turn_end",
    "approval",
    "subagent",
    "instance_start",
    "instance_stop",
    "session_delete",
}
SERVICE_ACTIONS = {
    "login",
    "logout",
    "account_update",
    "permission_change",
    "plugin_publish",
    "plugin_unpublish",
    "instance_start",
    "instance_stop",
    "instance_pause",
    "instance_unpause",
    "egress_blocked",
    "isc_jit_upsert",
    "admin_inspect_instance",
    "schedule_instance_wake",
    "schedule_instance_autostop",
}

_DENY = {
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "master_key",
    "service_token",
    "access_token",
    "authorization",
    "client_secret",
    "ciphertext",
    "ciphertext_b64",
    "cookie",
    "prompt",
    "messages",
    "transcript",
    "form",
    "content",
    "body",
}
_DETAIL_MAX = 500
_TRAJECTORY_TEXT_KEYS = {
    "user_text",
    "thinking",
    "reply",
    "args_json",
    "output_text",
}
_TRAJECTORY_MAX = 2400
_SECRET_VAL_RE = re.compile(
    r"(?i)(bearer\s+[A-Za-z0-9._\-]{8,}|token\s+[A-Za-z0-9._\-]{16,}|sk-[A-Za-z0-9_\-]{10,}|ak-[A-Za-z0-9_\-]{12,}|dsh-svc-[A-Za-z0-9_\-]{12,})"
)


def scrub_secrets(raw_str: str) -> str:
    """单向脱敏字符串中的鉴权口令、服务令牌、模型密钥与环境变量主密钥。"""
    s = _SECRET_VAL_RE.sub("***", str(raw_str or ""))
    for env_k in (
        "LITELLM_MASTER_KEY",
        "DSH_PLATFORM_API_TOKEN",
        "DSH_PLATFORM_SECRET",
        "LLM_UPSTREAM_API_KEY",
        "MARKET_BOT_PASSWORD",
    ):
        ev = os.environ.get(env_k, "").strip()
        if len(ev) >= 6 and ev in s:
            s = s.replace(ev, "***")
    return s


def audit_detail(detail) -> dict:
    """只留受控标量并脱敏凭据；结构化轨迹字段保留最多 2400 字符供合规回溯。"""
    if not isinstance(detail, dict):
        raise ValueError("detail must be object")
    out = {}
    for key, value in detail.items():
        k_str = str(key)[:80]
        if k_str.lower() in _DENY:
            continue
        if not isinstance(value, (str, int, float, bool)):
            continue
        if isinstance(value, str):
            limit = _TRAJECTORY_MAX if k_str in _TRAJECTORY_TEXT_KEYS else _DETAIL_MAX
            value = scrub_secrets(value)[:limit]
        out[k_str] = value
    return out


def access(kind: str, source: str, roles) -> int | None:
    """服务令牌通道的守门。允许则返回 None，拒绝则返回 403。

    平台内部没有提权这个入口；浏览器侧一律按 platform-admin 直判。"""
    if kind == "record_instance":
        return None if source == "instance" else 403
    if kind == "record_service":
        return None if source == "service" else 403
    return 403


class AuditLog:
    def __init__(self, engine):
        self.engine = engine

    def ensure(self) -> None:
        is_sqlite = getattr(getattr(self.engine, "dialect", None), "name", "") == "sqlite"
        id_pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "SERIAL PRIMARY KEY"
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS action_log ("
                    f" id {id_pk},"
                    " at TEXT NOT NULL,"
                    " actor TEXT NOT NULL,"
                    " action TEXT NOT NULL,"
                    " target TEXT NOT NULL,"
                    " detail TEXT NOT NULL,"
                    " session_id TEXT NOT NULL DEFAULT '',"
                    " preset_id TEXT NOT NULL DEFAULT '',"
                    " turn INTEGER,"
                    " step INTEGER,"
                    " call_id TEXT NOT NULL DEFAULT '',"
                    " tool_name TEXT NOT NULL DEFAULT '',"
                    " duration_ms INTEGER,"
                    " is_error INTEGER NOT NULL DEFAULT 0)"
                )
            )
        existing_cols = {c["name"] for c in inspect(self.engine).get_columns("action_log")}
        if "preset_id" not in existing_cols:
            with self.engine.begin() as conn:
                conn.execute(
                    text("ALTER TABLE action_log ADD COLUMN preset_id TEXT NOT NULL DEFAULT ''")
                )
        with self.engine.begin() as conn:
            conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_action_log_action_at ON action_log (action, at)")
            )
            conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_action_log_actor_at ON action_log (actor, at)")
            )

    @staticmethod
    def _opt_int(val):
        if val is None or val == "":
            return None
        try:
            return int(val)
        except (TypeError, ValueError):
            return None

    def record(
        self,
        actor: str,
        action: str,
        target: str,
        detail,
        *,
        at: str = "",
        session_id: str = "",
        preset_id: str = "",
        turn=None,
        step=None,
        call_id: str = "",
        tool_name: str = "",
        duration_ms=None,
        is_error: bool = False,
    ) -> None:
        if action not in ACTIONS:
            raise ValueError("unknown action")
        if not actor or not str(actor).strip():
            raise ValueError("actor required")
        cleaned = audit_detail(detail or {})
        # 允许调用方把轨迹元信息放在顶层参数或 detail 里，统一落结构化列
        sid = str(session_id or cleaned.get("session_id") or "")[:120]
        pid = str(preset_id or cleaned.get("preset_id") or "")[:120]
        t_val = self._opt_int(turn if turn is not None else cleaned.get("turn"))
        s_val = self._opt_int(step if step is not None else cleaned.get("step"))
        cid = str(call_id or cleaned.get("call_id") or "")[:120]
        tname = str(tool_name or cleaned.get("tool_name") or "")[:120]
        dur = self._opt_int(
            duration_ms if duration_ms is not None else cleaned.get("duration_ms")
        )
        err_flag = 1 if (is_error or bool(cleaned.get("is_error"))) else 0
        payload = json.dumps(cleaned, ensure_ascii=False)
        ts_val = ""
        if at:
            try:
                dt = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                ts_val = dt.astimezone(timezone.utc).isoformat()
            except ValueError:
                ts_val = ""
        if not ts_val:
            ts_val = now_iso()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO action_log"
                    " (at, actor, action, target, detail,"
                    "  session_id, preset_id, turn, step, call_id, tool_name, duration_ms, is_error)"
                    " VALUES (:at, :actor, :action, :target, :detail,"
                    "  :sid, :pid, :turn, :step, :cid, :tname, :dur, :err)"
                ),
                {
                    "at": ts_val,
                    "actor": str(actor)[:200],
                    "action": action,
                    "target": str(target or "")[:500],
                    "detail": payload,
                    "sid": sid,
                    "pid": pid,
                    "turn": t_val,
                    "step": s_val,
                    "cid": cid,
                    "tname": tname,
                    "dur": dur,
                    "err": err_flag,
                },
            )

    def list(
        self,
        limit: int = 200,
        *,
        actor: str = "",
        actors: set | list | None = None,
        actions: set | list | None = None,
        exclude_actions: set | list | None = None,
        session_id: str = "",
        preset_id: str = "",
        since: str = "",
        until: str = "",
        tool_filter: str = "",
        q: str = "",
        order: str = "desc",
    ) -> list:
        """按条件在 SQL 层下推过滤（避免 LIMIT 200 截断导致按人或关键词查询漏行）。"""
        limit = max(1, min(int(limit), 1000))
        clauses = []
        params: dict = {"n": limit}
        if actor:
            clauses.append("actor = :actor")
            params["actor"] = actor
        if actors is not None:
            actor_list = sorted(str(a) for a in actors if str(a).strip())
            if not actor_list:
                return []
            ph = ", ".join(f":ua_{i}" for i in range(len(actor_list)))
            clauses.append(f"actor IN ({ph})")
            for i, a in enumerate(actor_list):
                params[f"ua_{i}"] = a
        if session_id:
            clauses.append("session_id = :sid")
            params["sid"] = session_id
        if preset_id:
            clauses.append("preset_id = :pid")
            params["pid"] = preset_id
        if since:
            clauses.append("at >= :since")
            params["since"] = since
        if until:
            clauses.append("at <= :until")
            params["until"] = until
        if tool_filter == "library":
            clauses.append(
                "(action LIKE 'library_%' OR tool_name LIKE '%library_%')"
            )
        elif tool_filter == "playwright":
            clauses.append(
                "(action = 'browser_url' OR tool_name LIKE '%browser%' OR tool_name = 'controlled_playwright')"
            )
        elif tool_filter == "custom":
            clauses.append(
                "(action IN ('workshop_save','workshop_delete','workshop_ban','mcp_add','publish_request_submit')"
                " OR preset_id LIKE 'custom-%' OR preset_id LIKE 'shared-%'"
                " OR tool_name LIKE '%custom%' OR target LIKE '@workshop/%')"
            )
        if q:
            clauses.append(
                "(target LIKE :q OR detail LIKE :q OR tool_name LIKE :q"
                " OR actor LIKE :q OR session_id LIKE :q OR preset_id LIKE :q OR action LIKE :q)"
            )
            params["q"] = f"%{q}%"
        if actions:
            act_list = sorted(str(a) for a in actions)
            ph = ", ".join(f":act_{i}" for i in range(len(act_list)))
            clauses.append(f"action IN ({ph})")
            for i, a in enumerate(act_list):
                params[f"act_{i}"] = a
        if exclude_actions:
            ex_list = sorted(str(a) for a in exclude_actions)
            ph = ", ".join(f":ex_{i}" for i in range(len(ex_list)))
            clauses.append(f"action NOT IN ({ph})")
            for i, a in enumerate(ex_list):
                params[f"ex_{i}"] = a
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        order_sql = "ASC" if str(order).lower() == "asc" else "DESC"
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, at, actor, action, target, detail,"
                    " session_id, preset_id, turn, step, call_id, tool_name, duration_ms, is_error"
                    f" FROM action_log{where} ORDER BY id {order_sql} LIMIT :n"
                ),
                params,
            ).all()
        return [
            {
                "id": r.id,
                "at": r.at,
                "actor": r.actor,
                "action": r.action,
                "target": r.target,
                "detail": json.loads(r.detail),
                "session_id": r.session_id or "",
                "preset_id": r.preset_id or "",
                "turn": r.turn,
                "step": r.step,
                "call_id": r.call_id or "",
                "tool_name": r.tool_name or "",
                "duration_ms": r.duration_ms,
                "is_error": bool(r.is_error),
            }
            for r in rows
        ]

    def list_actors(self) -> list[str]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                text("SELECT DISTINCT actor FROM action_log ORDER BY actor")
            ).all()
        return [r.actor for r in rows if r.actor]

    def list_sessions(
        self,
        actor: str = "",
        *,
        actors: set | list | None = None,
        preset_id: str = "",
        since: str = "",
        until: str = "",
        tool_filter: str = "",
        action: str = "",
        limit: int = 60,
        q: str = "",
    ) -> list:
        """按会话聚合轨迹概要（标题、数字员工、轮次、工具调用数、Token、总耗时、错误数），供运营台下钻回放。"""
        limit = max(1, min(int(limit), 200))
        clauses = [
            "session_id <> ''",
            "action <> 'admin_inspect_instance'",
        ]
        params: dict = {"n": limit}
        if not actor:
            clauses.append("actor <> 'automation'")
            clauses.append("actor NOT LIKE 'key:%'")
            clauses.append("actor NOT LIKE 'service:%'")
        if action:
            clauses.append(
                "session_id IN (SELECT DISTINCT session_id FROM action_log"
                " WHERE session_id <> '' AND action = :act_exact)"
            )
            params["act_exact"] = action
        if actor:
            clauses.append("actor = :actor")
            params["actor"] = actor
        if actors is not None:
            actor_list = sorted(str(a) for a in actors if str(a).strip())
            if not actor_list:
                return []
            ph = ", ".join(f":ua_{i}" for i in range(len(actor_list)))
            clauses.append(f"actor IN ({ph})")
            for i, a in enumerate(actor_list):
                params[f"ua_{i}"] = a
        if preset_id:
            clauses.append(
                "session_id IN (SELECT DISTINCT session_id FROM action_log"
                " WHERE session_id <> '' AND preset_id = :pid)"
            )
            params["pid"] = preset_id
        if since:
            clauses.append("at >= :since")
            params["since"] = since
        if until:
            clauses.append("at <= :until")
            params["until"] = until
        if tool_filter:
            has_frames_tbl = inspect(self.engine).has_table("audit_browser_frames")
            if tool_filter == "library":
                clauses.append(
                    "session_id IN (SELECT DISTINCT session_id FROM action_log"
                    " WHERE session_id <> '' AND (action LIKE 'library_%' OR tool_name LIKE '%library_%'))"
                )
            elif tool_filter == "playwright":
                frame_union = (
                    " UNION SELECT DISTINCT session_id FROM audit_browser_frames WHERE session_id <> ''"
                    if has_frames_tbl
                    else ""
                )
                clauses.append(
                    "session_id IN (SELECT DISTINCT session_id FROM action_log"
                    " WHERE session_id <> '' AND (action = 'browser_url'"
                    " OR tool_name LIKE '%browser%' OR tool_name = 'controlled_playwright')"
                    f"{frame_union})"
                )
            elif tool_filter == "custom":
                clauses.append(
                    "session_id IN (SELECT DISTINCT session_id FROM action_log"
                    " WHERE session_id <> '' AND (action IN ('workshop_save','workshop_delete','workshop_ban','mcp_add','publish_request_submit')"
                    " OR preset_id LIKE 'custom-%' OR preset_id LIKE 'shared-%'"
                    " OR tool_name LIKE '%custom%' OR target LIKE '@workshop/%'))"
                )
            else:
                clauses.append(
                    "session_id IN (SELECT DISTINCT session_id FROM action_log"
                    " WHERE session_id <> '' AND (tool_name LIKE :tf_like OR action = :tf_exact))"
                )
                params["tf_like"] = f"%{tool_filter}%"
                params["tf_exact"] = tool_filter
        if q:
            clauses.append(
                "session_id IN (SELECT DISTINCT session_id FROM action_log"
                " WHERE session_id <> '' AND (target LIKE :q OR detail LIKE :q"
                " OR tool_name LIKE :q OR actor LIKE :q OR session_id LIKE :q OR preset_id LIKE :q))"
            )
            params["q"] = f"%{q}%"
        where = " WHERE " + " AND ".join(clauses)
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT session_id, MAX(actor) AS actor,"
                    " MAX(CASE WHEN preset_id <> '' THEN preset_id ELSE '' END) AS preset_id,"
                    " MIN(at) AS started_at, MAX(at) AS last_at,"
                    " COUNT(*) AS event_count,"
                    " SUM(CASE WHEN is_error = 1 THEN 1 ELSE 0 END) AS error_count,"
                    " COUNT(DISTINCT CASE WHEN action IN ('command','file_write','file_read',"
                    "   'fetch_url','browser_url','mcp_call','ptc_call','tool_call')"
                    "   THEN CASE WHEN call_id <> '' THEN call_id ELSE CAST(id AS TEXT) END"
                    "   ELSE NULL END) AS tool_count,"
                    " SUM(CASE WHEN action = 'turn_end'"
                    "   THEN COALESCE(duration_ms, 0) ELSE 0 END) AS turn_duration_ms,"
                    " MAX(COALESCE(turn, 0)) AS max_turn"
                    f" FROM action_log{where}"
                    " GROUP BY session_id"
                    " ORDER BY MAX(id) DESC LIMIT :n"
                ),
                params,
            ).all()
            sids = [r.session_id for r in rows]
            titles: dict[str, str] = {}
            models: dict[str, str] = {}
            tokens: dict[str, int] = {}
            frame_counts: dict[str, int] = {}
            if sids:
                ph = ", ".join(f":s_{i}" for i in range(len(sids)))
                sp = {f"s_{i}": s for i, s in enumerate(sids)}
                for mr in conn.execute(
                    text(
                        "SELECT session_id, action, target, tool_name, detail"
                        f" FROM action_log WHERE session_id IN ({ph})"
                        " AND action IN ('user_input', 'assistant_step', 'turn_end')"
                        " ORDER BY id ASC"
                    ),
                    sp,
                ):
                    sid = mr.session_id
                    if mr.action == "user_input" and sid not in titles and mr.target:
                        titles[sid] = mr.target
                    if mr.tool_name and sid not in models:
                        models[sid] = mr.tool_name
                    if mr.action == "turn_end":
                        try:
                            d = json.loads(mr.detail or "{}")
                            tokens[sid] = tokens.get(sid, 0) + int(d.get("tokens") or 0)
                            if d.get("model") and sid not in models:
                                models[sid] = str(d["model"])
                        except Exception:
                            pass
                try:
                    for fr in conn.execute(
                        text(
                            "SELECT session_id, COUNT(*) AS cnt FROM audit_browser_frames"
                            f" WHERE session_id IN ({ph}) GROUP BY session_id"
                        ),
                        sp,
                    ):
                        frame_counts[fr.session_id] = int(fr.cnt or 0)
                except Exception:
                    pass
        return [
            {
                "session_id": r.session_id,
                "actor": r.actor,
                "preset_id": r.preset_id or "standard",
                "title": titles.get(r.session_id, ""),
                "model": models.get(r.session_id, ""),
                "started_at": r.started_at,
                "last_at": r.last_at,
                "event_count": int(r.event_count or 0),
                "tool_count": int(r.tool_count or 0),
                "frame_count": frame_counts.get(r.session_id, 0),
                "error_count": int(r.error_count or 0),
                "max_turn": int(r.max_turn or 0),
                "duration_ms": int(r.turn_duration_ms or 0),
                "tokens": tokens.get(r.session_id, 0),
            }
            for r in rows
        ]


# 平台自己维护的「用户名 → 内部角色」分配。身份归 IdP 管
# （人是谁、在哪个部门），授权归我们管（在 DSH 里能干什么）——
# ISC 不会替 DSH 建角色，这张表就是授权的唯一落点。
INTERNAL_ROLES = ("platform-admin",)


# 配置中心：原来写死在实例构建期补丁里的东西改成库表 + /ops 可改。
# key → (默认值, 说明)。实例启动时经 /api/config 整体拉取。
CONFIG_KEYS = {
    "model_tiers": (
        "{}",
        "逻辑模型映射 JSON：{模型逻辑ID: 池模型id}，运营后台改完经网关热更新",
    ),
    "model_backup": (
        "",
        "逻辑模型的热备池模型 ID（主用故障时可一键热切）",
    ),
    "model_pool": (
        "[]",
        "运营台加的池模型 JSON 数组（env LLM_MODELS 是基底，不可删）",
    ),
    "model_pool_routes": (
        "{}",
        "逻辑模型档位多节点加权路由映射 JSON：{逻辑档位ID: [节点id, ...]}",
    ),
    "model_tier_defs": (
        "",
        "动态逻辑模型档位定义 JSON 数组（含名称、短名、权重、思考开关、可见性与回退档位）",
    ),
    "model_tier_seed_tombstones": (
        "[]",
        "管理员主动删除的内置种子逻辑模型档位 ID 列表（防升级重启后复活）",
    ),
    "system_one_router": (
        "{}",
        "前置意图路由（System-One）可编排配置 JSON（触发源档位、目标档位、阈值、判定规则）",
    ),
    "open_capability_bindings": (
        "{}",
        "平台标准能力槽动态重绑配置 JSON（支持外部服务池或直接绑定多模态模型档位）",
    ),
    "runtime_quotas": (
        "{}",
        "实例运行配额与回收策略 JSON（CPU/内存/PIDs/最大并发/空闲回收/浏览器闲置/启动超时/默认模型）",
    ),
    "keep_alive_users": (
        "[]",
        "常驻保活成员用户名列表 JSON（后台守护协程定期续期并在未运行时自动拉起）",
    ),
    "open_capability_services": (
        "{}",
        "统一开放公共能力网关动态扩展服务与后端节点池配置 JSON",
    ),
    "profile_reset_nonces": (
        "{}",
        "用户黄金 Profile 插件重置口令映射 JSON",
    ),
    "product_name": (
        "",
        "平台产品品牌显示名称（留空默认读取 DSH_PRODUCT_NAME 或『渝电小信』）",
    ),
    "login_notice": (
        "",
        "统一认证登录页提示语（可选）",
    ),
    "announcement": (
        "",
        "全局顶栏可关闭系统公告配置（JSON 或纯文本）",
    ),
    "library_quota_mb": (
        str(DEFAULT_LIBRARY_QUOTA_MB),
        "个人资料库单用户容量配额上限（MB）",
    ),
    "fast_mode_ptc_default": (
        "1",
        "极速模式（dsh-fast）默认开启并发工具加速开关（1/0，默认开启并配 TS 语法自愈护栏，可在 /ops 按档位切换）",
    ),
    "auto_thinking_upgrade": (
        "0",
        "启用 decision System-One 前置自动升档思考模式开关（1/0）",
    ),
    "default_new_user_policy": (
        "",
        "新实名登录用户默认准入策略（allow_public | deny_until_granted）",
    ),
    "gateway_resilience": (
        "{}",
        "网关全局超时、重试与熔断韧性配置 JSON（timeout_sec/num_retries/allowed_fails/cooldown_sec）",
    ),
    "automation_key_quotas": (
        "{}",
        "ak-* 接入密钥按密钥限流与日配额策略 JSON（{key_id: {rpm_limit, daily_token_limit}}）",
    ),
    "managed_app_db_passwords": (
        "{}",
        "全栈托管应用独立数据库密码映射（内部敏感键）",
    ),
    "catalog_deleted_builtins": (
        "[]",
        "管理员已手动下架的平台内置能力 ID 列表 JSON（重启与升级不再自动复活）",
    ),
    "collab_kb_settings": (
        "{}",
        "协同引擎、公司级知识服务底座（sgcc-bdc）与夜间分级索引运行时配置 JSON",
    ),
    "univer_collab_url": (
        "",
        "平台开源协同引擎地址覆盖（留空默认读取 DSH_UNIVER_COLLAB_URL）",
    ),
}


def get_product_name(engine=None) -> str:
    """读取平台动态产品品牌名：优先 ConfigStore('product_name') -> DSH_PRODUCT_NAME -> '渝电小信'。"""
    if engine is not None:
        try:
            cfg_name = str(ConfigStore(engine).get_all().get("product_name") or "").strip()
            if cfg_name:
                return cfg_name
        except Exception:
            pass
    return (os.environ.get("DSH_PRODUCT_NAME") or "").strip() or "渝电小信"


_PTC_PAREN_RE = re.compile(r"\s*[（(][^）)]*(?<![A-Za-z0-9])PTC(?![A-Za-z0-9])[^）)]*[）)]", re.IGNORECASE)
_PTC_BARE_RE = re.compile(
    r"(?<![A-Za-z0-9])PTC(?![A-Za-z0-9])\s*(?:程序化|编程式)?(?:批量|并发)?(?:工具)?(?:编排|调用|加速)?",
    re.IGNORECASE,
)


def clean_employee_copy(raw_text: str | None) -> str:
    """清除面向员工的顶栏公告与提示语中残留的 (PTC) 等底层技术缩写黑话。"""
    s = str(raw_text or "").strip()
    if not s:
        return ""
    s = _PTC_PAREN_RE.sub("", s)
    s = _PTC_BARE_RE.sub("并发工具加速", s)
    s = re.sub(r"[ \t]{2,}", " ", s).strip()
    return s


def parse_announcement_config(raw_val: str | None) -> dict | None:
    """归一化解析顶栏可关闭公告配置。无有效公告时返回 None。"""
    s = str(raw_val or "").strip()
    if not s:
        return None
    if s.startswith("{"):
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                if obj.get("enabled") is False:
                    return None
                msg = clean_employee_copy(obj.get("message") or obj.get("text") or obj.get("content"))
                if not msg:
                    return None
                ann_id = str(obj.get("id") or hashlib.sha1(msg.encode("utf-8")).hexdigest()[:10])
                level = str(obj.get("level") or "info").strip().lower()
                if level not in ("info", "warn", "warning", "success"):
                    level = "info"
                return {
                    "id": ann_id,
                    "version": str(obj.get("version") or ann_id),
                    "enabled": True,
                    "message": msg[:500],
                    "text": msg[:500],
                    "level": "warn" if level == "warning" else level,
                    "dismissible": bool(obj.get("dismissible", True)),
                    "link_url": str(obj.get("link_url") or "").strip(),
                    "link_label": str(obj.get("link_label") or "").strip(),
                }
        except Exception:
            pass
    cleaned = clean_employee_copy(s)
    if not cleaned:
        return None
    ann_id = hashlib.sha1(cleaned.encode("utf-8")).hexdigest()[:10]
    return {
        "id": ann_id,
        "version": ann_id,
        "enabled": True,
        "message": cleaned[:500],
        "text": cleaned[:500],
        "level": "info",
        "dismissible": True,
        "link_url": "",
        "link_label": "",
    }


_CONFIG_CACHE_LOCK = threading.Lock()
_CONFIG_CACHE: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
_AUTH_CACHE_LOCK = threading.Lock()
_ROLE_CACHE: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
_USER_STATUS_CACHE: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
_PLATFORM_ACCESS_CACHE: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
_AK_STATS_LOCK = threading.Lock()


def _config_cache_ttl_sec() -> float:
    raw = os.environ.get("DSH_CONFIG_CACHE_TTL_SEC")
    if raw is not None and str(raw).strip() != "":
        try:
            return max(0.0, float(str(raw).strip()))
        except ValueError:
            return 2.0
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return 0.0
    return 2.0


def _auth_cache_ttl_sec() -> float:
    raw = os.environ.get("DSH_AUTH_CACHE_TTL_SEC")
    if raw is not None and str(raw).strip() != "":
        try:
            return max(0.0, float(str(raw).strip()))
        except ValueError:
            return 15.0
    return 15.0


class ConfigStore:
    def __init__(self, engine, *, ensure_on_init: bool = False):
        self.engine = engine
        if ensure_on_init:
            self.ensure()

    @classmethod
    def invalidate_cache(cls, engine=None) -> None:
        with _CONFIG_CACHE_LOCK:
            if engine is None:
                _CONFIG_CACHE.clear()
            else:
                _CONFIG_CACHE.pop(engine, None)
        if engine is not None:
            try:
                engine._dsh_config_gen = int(getattr(engine, "_dsh_config_gen", 0)) + 1
            except Exception:
                pass
        PlatformAccessStore.invalidate_cache(engine)

    def ensure(self, *, force: bool = False) -> None:
        if not force and getattr(self.engine, "_dsh_config_ensured", False):
            return
        with self.engine.begin() as conn:
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS platform_config ("
                " key TEXT PRIMARY KEY,"
                " value TEXT NOT NULL,"
                " updated_by TEXT NOT NULL DEFAULT '',"
                " updated_at TEXT NOT NULL DEFAULT '')"
            ))
            # 只补缺省的键，管理员改过的值不动
            for key, (default, _doc) in CONFIG_KEYS.items():
                conn.execute(text(
                    "INSERT INTO platform_config (key, value, updated_at)"
                    " SELECT :k, :v, '' WHERE NOT EXISTS (SELECT 1 FROM"
                    " platform_config WHERE key=:k)"
                ), {"k": key, "v": default})
        try:
            self.engine._dsh_config_ensured = True
        except Exception:
            pass
        if force:
            self.invalidate_cache(self.engine)

    def get_all(self) -> dict:
        self.ensure()
        ttl = _config_cache_ttl_sec()
        if ttl > 0.0:
            now_mono = time.monotonic()
            with _CONFIG_CACHE_LOCK:
                cached = _CONFIG_CACHE.get(self.engine)
                if cached is not None and cached[1] > now_mono:
                    return dict(cached[0])
        conf = {k: v for k, (v, _d) in CONFIG_KEYS.items()}
        try:
            with self.engine.connect() as conn:
                for r in conn.execute(text(
                    "SELECT key, value FROM platform_config"
                )):
                    if r.key in conf:
                        conf[r.key] = r.value
        except Exception:
            self.ensure(force=True)
            with self.engine.connect() as conn:
                for r in conn.execute(text(
                    "SELECT key, value FROM platform_config"
                )):
                    if r.key in conf:
                        conf[r.key] = r.value
        if ttl > 0.0:
            with _CONFIG_CACHE_LOCK:
                try:
                    _CONFIG_CACHE[self.engine] = (dict(conf), time.monotonic() + ttl)
                except TypeError:
                    pass
        return conf

    def set(self, actor: str, key: str, value) -> str:
        if key not in CONFIG_KEYS:
            raise ValueError(f"未知配置项: {key}")
        value = str(value or "")
        if len(value) > 65536:
            raise ValueError("value too long")
        now = now_iso()
        with self.engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO platform_config (key, value, updated_by, updated_at)"
                " VALUES (:k, :v, :by, :at)"
                " ON CONFLICT (key) DO UPDATE SET"
                " value=EXCLUDED.value, updated_by=EXCLUDED.updated_by,"
                " updated_at=EXCLUDED.updated_at"
            ), {"k": key, "v": value, "by": actor, "at": now})
        self.invalidate_cache(self.engine)
        return value

    def delete(self, key: str) -> None:
        if key not in CONFIG_KEYS:
            raise ValueError(f"未知配置项: {key}")
        with self.engine.begin() as conn:
            conn.execute(
                text("DELETE FROM platform_config WHERE key = :k"),
                {"k": key},
            )
        self.invalidate_cache(self.engine)


class KeepAliveStore:
    """单用户实例「常驻保活」配置存储（持久化于 platform_config key='keep_alive_users'）。"""

    CONFIG_KEY = "keep_alive_users"
    _USERNAME_RE = re.compile(r"^[a-zA-Z0-9._-]{1,64}$")

    def __init__(self, engine):
        self.engine = engine

    def ensure(self) -> None:
        ConfigStore(self.engine).ensure()

    def list_usernames(self) -> list[str]:
        self.ensure()
        raw = ConfigStore(self.engine).get_all().get(self.CONFIG_KEY) or "[]"
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = []
        if isinstance(parsed, dict):
            candidates = [k for k, v in parsed.items() if v]
        elif isinstance(parsed, list):
            candidates = parsed
        else:
            candidates = []
        seen: set[str] = set()
        out: list[str] = []
        for item in candidates:
            uname = str(item or "").strip()
            if uname and self._USERNAME_RE.match(uname) and uname not in seen:
                seen.add(uname)
                out.append(uname)
        return sorted(out)

    def is_keep_alive(self, username: str) -> bool:
        return str(username or "").strip() in set(self.list_usernames())

    def set_user(self, actor: str, username: str, keep_alive: bool) -> list[str]:
        uname = str(username or "").strip()
        if not self._USERNAME_RE.match(uname):
            raise ValueError(f"非法的用户名格式: {username}")
        cur = set(self.list_usernames())
        if keep_alive:
            cur.add(uname)
        else:
            cur.discard(uname)
        updated = sorted(cur)
        ConfigStore(self.engine).set(
            str(actor or "admin").strip()[:120],
            self.CONFIG_KEY,
            json.dumps(updated, ensure_ascii=False),
        )
        return updated


class RoleStore:
    """内部角色分配。组名即角色名，直接吐进 groups_of 契约，
    hub 的 load_roles 照旧绑定成 platform-admin 等角色。"""

    def __init__(self, engine):
        self.engine = engine

    def ensure(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS platform_user_roles ("
                " username TEXT NOT NULL,"
                " role TEXT NOT NULL,"
                " PRIMARY KEY (username, role))"
            ))

    @classmethod
    def invalidate_cache(cls, engine=None) -> None:
        with _AUTH_CACHE_LOCK:
            if engine is None:
                _ROLE_CACHE.clear()
            else:
                _ROLE_CACHE.pop(engine, None)
        PlatformAccessStore.invalidate_cache(engine)

    def seed(self, usernames) -> None:
        """启动时把 env 给的种子管理员挂上 platform-admin。"""
        with self.engine.begin() as conn:
            for name in usernames:
                name = str(name).strip()
                if name:
                    conn.execute(text(
                        "INSERT INTO platform_user_roles (username, role)"
                        " SELECT :u, 'platform-admin'"
                        " WHERE NOT EXISTS (SELECT 1 FROM"
                        " platform_user_roles WHERE username=:u"
                        " AND role='platform-admin')"
                    ), {"u": name})
        self.invalidate_cache(self.engine)

    def _load_all_rows(self) -> list[dict]:
        ttl = _auth_cache_ttl_sec()
        if ttl > 0.0:
            now_mono = time.monotonic()
            with _AUTH_CACHE_LOCK:
                cached = _ROLE_CACHE.get(self.engine)
                if cached is not None and cached[1] > now_mono:
                    return [dict(item) for item in cached[0]]
        with self.engine.connect() as conn:
            rows = [
                {"username": r.username, "role": r.role}
                for r in conn.execute(text(
                    "SELECT username, role FROM platform_user_roles"
                    " ORDER BY username, role"
                ))
            ]
        if ttl > 0.0:
            with _AUTH_CACHE_LOCK:
                try:
                    _ROLE_CACHE[self.engine] = ([dict(item) for item in rows], time.monotonic() + ttl)
                except TypeError:
                    pass
        return rows

    def list(self) -> list:
        return self._load_all_rows()

    def grant(self, username: str, role: str) -> None:
        if role not in INTERNAL_ROLES:
            raise ValueError(f"未知角色: {role}")
        username = str(username).strip()
        if not username:
            raise ValueError("empty username")
        with self.engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO platform_user_roles (username, role)"
                " SELECT :u, :r WHERE NOT EXISTS (SELECT 1 FROM"
                " platform_user_roles WHERE username=:u AND role=:r)"
            ), {"u": username, "r": role})
        self.invalidate_cache(self.engine)

    def revoke(self, username: str, role: str) -> bool:
        with self.engine.begin() as conn:
            n = conn.execute(text(
                "DELETE FROM platform_user_roles"
                " WHERE username=:u AND role=:r"
            ), {"u": str(username).strip(), "r": role}).rowcount
        self.invalidate_cache(self.engine)
        return bool(n)

    def roles_of(self, username: str) -> list:
        uname = str(username or "").strip()
        if not uname:
            return []
        return [r["role"] for r in self._load_all_rows() if r["username"] == uname]


class IscSyncStore:
    """ISC 统一权限推送数据的落地表：实体和字段与手册 WSDL 一一对应。

    不自造格式——ISC 推什么就落什么：
    - 每张表对应一个 sync* 操作的实体（字段名小写化 + raw JSONB
      存原始报文，一分不丢）
    - IS_DELETED=1 标记删除不抹行（保留 UPDATE_DATE 可比对）
    - UPDATE_DATE 比库里的旧则丢弃（幂等，重发乱序都安全）
    - syncBizRoleOfUser / syncBizOrgRoleOfUser 是"按用户全量"语义：
      来一批就替换该用户的那部分

    读侧就是表本身：用户台账（/api/admin/users）直读 isc_users/
    isc_bizorgs 拼部门路径，不再翻组名。授权不走这条：内部角色
    是平台自己的 platform_user_roles。
    """

    # ISC webservices 操作名 → 本 store 的处理方法名
    OPS = {
        "syncUser": "_sync_user",
        "syncBizOrganization": "_sync_bizorg",
    }
    # 以下 5 个角色同步操作为 ISC 可选托管；平台授权由 platform_user_roles 自管，
    # 不落死表，SOAP/JSON 入口直接幂等回执成功以便真实 ISC 推送不断流。
    IGNORED_OPS = {
        "syncBizRole",
        "syncBizRoleGroup",
        "syncBizOrgRole",
        "syncBizRoleOfUser",
        "syncBizOrgRoleOfUser",
    }

    def __init__(self, engine):
        self.engine = engine

    @staticmethod
    def _s(v, n=200):
        return str(v or "").strip()[:n]

    @staticmethod
    def _deleted(rec: dict) -> bool:
        return str(rec.get("IS_DELETED") or "") == "1"

    @classmethod
    def _inactive(cls, rec: dict) -> bool:
        if cls._deleted(rec):
            return True
        st = str(rec.get("USER_STATUS") or "").strip().lower()
        return st in ("0", "2", "disabled", "inactive", "停用", "冻结")

    def _stale(self, conn, table, key_col, key, update_date) -> bool:
        """库里已有更新的 UPDATE_DATE → 这条是乱序重发，丢弃。"""
        if not update_date:
            return False
        row = conn.execute(
            text(f"SELECT update_date FROM {table} WHERE {key_col}=:k"),
            {"k": key},
        ).first()
        return bool(row and row.update_date and row.update_date > update_date)

    def apply(self, op: str, records) -> dict:
        """应用一批 ISC 同步记录。op 必须是手册里的操作名。

        syncUser 里 IS_DELETED=1 的用户登录名收进 ``deleted``——
        调用方拿去踢会话；活跃用户收进 ``ensured``——调用方在 hub
        建档（ISC 是唯一账号权威，名录推了的人必须能登录）。"""
        if op in self.IGNORED_OPS:
            if isinstance(records, dict):
                records = [records]
            records = [r for r in (records or []) if isinstance(r, dict)]
            return {op: len(records)}
        if op not in self.OPS:
            raise ValueError(f"未知同步操作: {op}")
        if isinstance(records, dict):
            records = [records]
        records = [r for r in (records or []) if isinstance(r, dict)]
        deleted_logins: list[str] = []
        ensured_logins: list[str] = []
        with self.engine.begin() as conn:
            if op == "syncUser":
                n = self._sync_user(
                    conn,
                    records,
                    deleted_logins=deleted_logins,
                    ensured_logins=ensured_logins,
                )
            else:
                n = getattr(self, self.OPS[op])(conn, records)
        PlatformAccessStore.invalidate_cache(self.engine)
        result = {op: n}
        if deleted_logins:
            result["deleted"] = deleted_logins
        if ensured_logins:
            result["ensured"] = ensured_logins
        return result

    # ---- 各 sync 操作：字段名照搬 WSDL ----

    @staticmethod
    def _org_ids(raw_val) -> list[str]:
        """手册 syncUser.BIZORG_ID 为 0..n：兼容字符串、逗号分隔、或列表。"""
        if isinstance(raw_val, list):
            out = [str(x or "").strip()[:100] for x in raw_val if str(x or "").strip()]
        else:
            s = str(raw_val or "").strip()
            out = [x.strip()[:100] for x in s.split(",") if x.strip()] if s else []
        # 保序去重
        seen = set()
        uniq = []
        for oid in out:
            if oid not in seen:
                seen.add(oid)
                uniq.append(oid)
        return uniq

    @staticmethod
    def _ext(rec: dict, key: str, n: int = 200) -> str:
        val = rec.get(key)
        if not val and isinstance(rec.get("EXTENDS"), dict):
            val = rec["EXTENDS"].get(key)
        return str(val or "").strip()[:n]

    def _sync_user(
        self,
        conn,
        records,
        *,
        deleted_logins: list[str] | None = None,
        ensured_logins: list[str] | None = None,
    ) -> int:
        n = 0
        for r in records:
            uid = self._s(r.get("USER_ID"), 100)
            if not uid:
                continue
            ud = self._s(r.get("UPDATE_DATE"), 40)
            if self._stale(conn, "isc_users", "user_id", uid, ud):
                continue
            # 先读旧行 login_name：真实 ISC 增量删除可能只传 USER_ID + IS_DELETED=1
            old_row = conn.execute(
                text(
                    "SELECT login_name, real_name, user_status, bizorg_id,"
                    " position_name, position_code, duty, employ_no, base_org_id,"
                    " email, mobile, job, raw"
                    " FROM isc_users WHERE user_id=:u"
                ),
                {"u": uid},
            ).first()
            login = self._s(r.get("LOGIN_NAME"), 200) or (
                (old_row.login_name or "") if old_row else ""
            )
            old_raw = parse_raw_json_col(old_row.raw if old_row is not None else None)
            old_manual_override = bool(old_raw.get("manual_override"))
            new_manual_override = bool(r.get("manual_override"))
            merged_rec = dict(r)
            if old_manual_override and not new_manual_override:
                # 保护管理员在 /ops 手工完善的全量 ISC 字段不被后续空字段同步覆盖
                merged_rec["manual_override"] = True
                for fk, col_attr in (
                    ("REAL_NAME", "real_name"),
                    ("POSITION_NAME", "position_name"),
                    ("POSITION_CODE", "position_code"),
                    ("DUTY", "duty"),
                    ("EMPLOY_NO", "employ_no"),
                    ("BASE_ORG_ID", "base_org_id"),
                    ("EMAIL", "email"),
                    ("MOBILE", "mobile"),
                    ("JOB", "job"),
                ):
                    if not self._s(merged_rec.get(fk), 200) and old_row is not None:
                        old_v = str(getattr(old_row, col_attr, "") or "").strip()
                        if old_v:
                            merged_rec[fk] = old_v
                for rk in ("COMPANY_NAME", "DEPT_NAME", "source"):
                    if not str(merged_rec.get(rk) or "").strip() and str(old_raw.get(rk) or "").strip():
                        merged_rec[rk] = str(old_raw[rk])
                if not self._org_ids(merged_rec.get("BIZORG_ID")) and old_row is not None and old_row.bizorg_id:
                    merged_rec["BIZORG_ID"] = str(old_row.bizorg_id)

            conn.execute(
                text("DELETE FROM isc_users WHERE user_id=:u"), {"u": uid}
            )
            conn.execute(
                text("DELETE FROM isc_user_orgs WHERE user_id=:u"), {"u": uid}
            )
            if self._inactive(merged_rec):
                if login and deleted_logins is not None:
                    deleted_logins.append(login)
            else:
                if login and ensured_logins is not None:
                    ensured_logins.append(login)
            org_ids = self._org_ids(merged_rec.get("BIZORG_ID"))
            primary_org = org_ids[0] if org_ids else ""
            conn.execute(text(
                "INSERT INTO isc_users (user_id, login_name, real_name,"
                " user_status, bizorg_id, position_name,"
                " position_code, duty, employ_no, base_org_id,"
                " email, mobile, job,"
                " is_deleted, update_date, raw)"
                " VALUES (:a,:b,:c,:d,:e,:f,:pc,:du,:em,:bo,:mail,:mob,:job,:g,:h,:i)"
            ), {
                "a": uid,
                "b": login,
                "c": self._s(merged_rec.get("REAL_NAME"), 200),
                "d": self._s(merged_rec.get("USER_STATUS"), 40),
                "e": primary_org,
                "f": self._s(merged_rec.get("POSITION_NAME"), 200),
                "pc": self._s(merged_rec.get("POSITION_CODE"), 40),
                "du": self._s(merged_rec.get("DUTY"), 100),
                "em": self._s(merged_rec.get("EMPLOY_NO"), 60),
                "bo": self._ext(merged_rec, "BASE_ORG_ID", 100),
                "mail": self._s(merged_rec.get("EMAIL"), 120),
                "mob": self._s(merged_rec.get("MOBILE"), 60),
                "job": self._s(merged_rec.get("JOB"), 120),
                "g": 1 if self._deleted(merged_rec) else 0,
                "h": ud,
                "i": json.dumps(merged_rec, ensure_ascii=False),
            })
            if not self._deleted(merged_rec):
                for idx, oid in enumerate(org_ids):
                    conn.execute(text(
                        "INSERT INTO isc_user_orgs (user_id, bizorg_id, is_primary, update_date)"
                        " VALUES (:u, :o, :p, :ud)"
                    ), {"u": uid, "o": oid, "p": 1 if idx == 0 else 0, "ud": ud})
            n += 1
        return n

    def _sync_bizorg(self, conn, records) -> int:
        n = 0
        for r in records:
            oid = self._s(r.get("BIZORG_ID"), 100)
            if not oid:
                continue
            ud = self._s(r.get("UPDATE_DATE"), 40)
            if self._stale(conn, "isc_bizorgs", "bizorg_id", oid, ud):
                continue
            conn.execute(
                text("DELETE FROM isc_bizorgs WHERE bizorg_id=:o"),
                {"o": oid},
            )
            catlog = self._s(r.get("BIZORG_CATLOG"), 10)
            if not catlog:
                # 兜底：若对方未传 BIZORG_CATLOG，仅按无上级或单位编号推导
                parent_id = self._s(r.get("PARENT_BIZORG_ID"), 100)
                if self._s(r.get("BIZORG_CODE"), 60) or not parent_id:
                    catlog = "1"
                else:
                    catlog = "2"
            conn.execute(text(
                "INSERT INTO isc_bizorgs (bizorg_id, bizorg_name,"
                " parent_bizorg_id, bizorg_type,"
                " bizorg_code, short_name, bizorg_catlog,"
                " sort_no, base_org_code, bizorg_desc,"
                " is_deleted, update_date, raw)"
                " VALUES (:a,:b,:c,:d,:bc,:sn,:cat,:so,:boc,:desc,:e,:f,:g)"
            ), {
                "a": oid,
                "b": self._s(r.get("BIZORG_NAME"), 200),
                "c": self._s(r.get("PARENT_BIZORG_ID"), 100),
                "d": self._s(r.get("BIZORG_TYPE"), 80),
                "bc": self._s(r.get("BIZORG_CODE"), 60),
                "sn": self._s(r.get("SHORT_NAME"), 200),
                "cat": catlog,
                "so": self._s(r.get("SORT_NO"), 40),
                "boc": self._s(r.get("BASE_ORG_CODE"), 120),
                "desc": self._s(r.get("BIZORG_DESC"), 250),
                "e": 1 if self._deleted(r) else 0,
                "f": ud,
                "g": json.dumps(r, ensure_ascii=False),
            })
            n += 1
        return n

    @classmethod
    def _scrub_profile(cls, obj):
        if isinstance(obj, dict):
            return {
                str(k): cls._scrub_profile(v)
                for k, v in obj.items()
                if "password" not in str(k).lower() and "pwd" not in str(k).lower()
            }
        if isinstance(obj, list):
            return [cls._scrub_profile(x) for x in obj]
        return obj

    def upsert_jit_user(self, profile: dict) -> dict:
        """CAS 验票通过后幂等 JIT 补建/补缺 isc_users + seen_users。

        防冲刷规则：
        - 强制递归剥离所有含 password / pwd 的键，绝不落库或进入 raw；
        - 新建行固定写入 update_date=""，确保后续权威 SOAP/JSON syncUser 带真实时间戳时永远覆盖成功；
        - 若库中已存在该 login_name 记录，仅补齐空缺的基础字段，绝不覆写已同步的岗位、工号、启停状态、
          update_date 或兼职多组织 isc_user_orgs。
        """
        if not isinstance(profile, dict):
            raise ValueError("profile 必须是 JSON 对象")
        clean = self._scrub_profile(profile)
        login_name = self._s(
            clean.get("iscAdCode")
            or clean.get("iscUserSourceId")
            or clean.get("login_name")
            or clean.get("LOGIN_NAME")
            or clean.get("username"),
            200,
        )
        if not login_name:
            raise ValueError("缺少有效的域账号（iscAdCode / login_name）")

        real_name = self._s(
            clean.get("name") or clean.get("real_name") or clean.get("REAL_NAME"), 200
        )
        isc_uid = (
            self._s(
                clean.get("iscUserId") or clean.get("user_id") or clean.get("USER_ID"), 100
            )
            or f"jit-{login_name}"
        )
        base_org_id = self._s(
            clean.get("baseOrgId")
            or clean.get("base_org_id")
            or clean.get("BASE_ORG_ID")
            or clean.get("bizorg_id"),
            100,
        )
        employ_no = self._s(
            clean.get("employNo")
            or clean.get("employ_no")
            or clean.get("EMPLOY_NO")
            or clean.get("employeeNo"),
            60,
        )
        email = self._s(clean.get("email") or clean.get("EMAIL"), 120)
        mobile = self._s(
            clean.get("mobile")
            or clean.get("MOBILE")
            or clean.get("phone")
            or clean.get("telephone"),
            60,
        )
        position_name = self._s(
            clean.get("positionName")
            or clean.get("position_name")
            or clean.get("POSITION_NAME"),
            200,
        )
        duty = self._s(clean.get("duty") or clean.get("DUTY"), 100)
        job = self._s(clean.get("job") or clean.get("JOB"), 120)

        with self.engine.begin() as conn:
            # 优先匹配 isc_bizorgs.bizorg_id，若未命中则兼容按 base_org_code 映射；
            # 若仍未同步该组织节点，自动补建 update_date="" 的占位单位，避免新员工悬空丢失部门归属
            resolved_bizorg = base_org_id
            stub_org_created = False
            if base_org_id:
                direct = conn.execute(
                    text(
                        "SELECT bizorg_id FROM isc_bizorgs"
                        " WHERE bizorg_id = :oid AND is_deleted = 0 LIMIT 1"
                    ),
                    {"oid": base_org_id},
                ).first()
                if direct is None:
                    by_code = conn.execute(
                        text(
                            "SELECT bizorg_id FROM isc_bizorgs"
                            " WHERE base_org_code = :code AND is_deleted = 0 LIMIT 1"
                        ),
                        {"code": base_org_id},
                    ).first()
                    if by_code is not None and by_code.bizorg_id:
                        resolved_bizorg = str(by_code.bizorg_id)
                    else:
                        stub_name = (
                            self._s(
                                clean.get("baseOrgName")
                                or clean.get("orgName")
                                or clean.get("BIZORG_NAME"),
                                200,
                            )
                            or f"待完善单位({base_org_id})"
                        )
                        conn.execute(
                            text("DELETE FROM isc_bizorgs WHERE bizorg_id = :oid AND COALESCE(is_deleted, 0) != 0"),
                            {"oid": base_org_id},
                        )
                        exists_any = conn.execute(
                            text("SELECT 1 FROM isc_bizorgs WHERE bizorg_id = :oid LIMIT 1"),
                            {"oid": base_org_id},
                        ).first()
                        if exists_any is None:
                            conn.execute(
                                text(
                                    "INSERT INTO isc_bizorgs (bizorg_id, bizorg_name,"
                                    " parent_bizorg_id, bizorg_type,"
                                    " bizorg_code, short_name, bizorg_catlog,"
                                    " sort_no, base_org_code, bizorg_desc,"
                                    " is_deleted, update_date, raw)"
                                    " VALUES (:oid, :name, '', '待同步单位', '', :sn, '1', '999', :oid,"
                                    " 'JIT自动补建占位组织（权威名录同步后自动覆盖）', 0, '', :raw)"
                                ),
                                {
                                    "oid": base_org_id,
                                    "name": stub_name,
                                    "sn": stub_name[:60],
                                    "raw": json.dumps({"stub": True, "base_org_id": base_org_id}, ensure_ascii=False),
                                },
                            )
                            stub_org_created = True

            existing = conn.execute(
                text(
                    "SELECT user_id, real_name, bizorg_id, base_org_id,"
                    " employ_no, email, mobile, position_name, duty, job"
                    " FROM isc_users WHERE login_name = :ln"
                    " ORDER BY is_deleted ASC, update_date DESC LIMIT 1"
                ),
                {"ln": login_name},
            ).first()

            if existing is not None:
                created = False
                resolved_uid = str(existing.user_id)
                updates: dict[str, str] = {}
                if not (existing.real_name or "").strip() and real_name:
                    updates["real_name"] = real_name
                if not (existing.base_org_id or "").strip() and base_org_id:
                    updates["base_org_id"] = base_org_id
                if not (existing.bizorg_id or "").strip() and resolved_bizorg:
                    updates["bizorg_id"] = resolved_bizorg
                if not (existing.employ_no or "").strip() and employ_no:
                    updates["employ_no"] = employ_no
                if not (existing.email or "").strip() and email:
                    updates["email"] = email
                if not (existing.mobile or "").strip() and mobile:
                    updates["mobile"] = mobile
                if updates:
                    set_sql = ", ".join(f"{col} = :{col}" for col in updates)
                    conn.execute(
                        text(f"UPDATE isc_users SET {set_sql} WHERE user_id = :uid"),
                        {**updates, "uid": resolved_uid},
                    )
                if resolved_bizorg:
                    has_org = conn.execute(
                        text("SELECT 1 FROM isc_user_orgs WHERE user_id = :uid LIMIT 1"),
                        {"uid": resolved_uid},
                    ).first()
                    if has_org is None:
                        conn.execute(
                            text(
                                "INSERT INTO isc_user_orgs"
                                " (user_id, bizorg_id, is_primary, update_date)"
                                " VALUES (:u, :o, 1, '')"
                            ),
                            {"u": resolved_uid, "o": resolved_bizorg},
                        )
            else:
                created = True
                resolved_uid = isc_uid
                # 防止 user_id 冲突（仅极端情况同 ID 不同 login）
                id_taken = conn.execute(
                    text("SELECT 1 FROM isc_users WHERE user_id = :uid LIMIT 1"),
                    {"uid": resolved_uid},
                ).first()
                if id_taken is not None:
                    resolved_uid = f"jit-{login_name}"
                conn.execute(
                    text(
                        "INSERT INTO isc_users (user_id, login_name, real_name,"
                        " user_status, bizorg_id, position_name,"
                        " position_code, duty, employ_no, base_org_id,"
                        " email, mobile, job,"
                        " is_deleted, update_date, raw)"
                        " VALUES (:uid,:ln,:rn,'1',:bo,:pos,'',:du,:em,:base,:mail,:mob,:job,0,'',:raw)"
                    ),
                    {
                        "uid": resolved_uid,
                        "ln": login_name,
                        "rn": real_name,
                        "bo": resolved_bizorg,
                        "pos": position_name,
                        "du": duty,
                        "em": employ_no,
                        "base": base_org_id,
                        "mail": email,
                        "mob": mobile,
                        "job": job,
                        "raw": json.dumps(clean, ensure_ascii=False),
                    },
                )
                if resolved_bizorg:
                    conn.execute(
                        text(
                            "INSERT INTO isc_user_orgs"
                            " (user_id, bizorg_id, is_primary, update_date)"
                            " VALUES (:u, :o, 1, '')"
                        ),
                        {"u": resolved_uid, "o": resolved_bizorg},
                    )

            if inspect(conn).has_table("seen_users"):
                conn.execute(
                    text(
                        "INSERT INTO seen_users (username, source)"
                        " VALUES (:u, 'isc_jit')"
                        " ON CONFLICT (username) DO UPDATE SET"
                        " last_seen = CURRENT_TIMESTAMP"
                    ),
                    {"u": login_name},
                )

        PlatformAccessStore.invalidate_cache(self.engine, login_name)
        return {
            "username": login_name,
            "user_id": resolved_uid,
            "created": created,
            "base_org_id": base_org_id,
            "bizorg_id": resolved_bizorg,
            "stub_org_created": stub_org_created,
        }


class UserStatusStore:
    """平台级账号停用熔断表：管理员在 /ops 禁用账号后即时生效，覆盖 IdP 状态并防全量同步冲刷。"""

    def __init__(self, engine):
        self.engine = engine

    @classmethod
    def invalidate_cache(cls, engine=None) -> None:
        with _AUTH_CACHE_LOCK:
            if engine is None:
                _USER_STATUS_CACHE.clear()
            else:
                _USER_STATUS_CACHE.pop(engine, None)
        PlatformAccessStore.invalidate_cache(engine)

    def ensure(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS platform_disabled_users ("
                    " username TEXT PRIMARY KEY,"
                    " reason TEXT NOT NULL DEFAULT '',"
                    " disabled_by TEXT NOT NULL DEFAULT '',"
                    " disabled_at TEXT NOT NULL DEFAULT '')"
                )
            )

    def disabled_usernames(self) -> set[str]:
        ttl = _auth_cache_ttl_sec()
        if ttl > 0.0:
            now_mono = time.monotonic()
            with _AUTH_CACHE_LOCK:
                cached = _USER_STATUS_CACHE.get(self.engine)
                if cached is not None and cached[1] > now_mono:
                    return set(cached[0])
        try:
            with self.engine.connect() as conn:
                res = {
                    str(r.username).strip()
                    for r in conn.execute(text("SELECT username FROM platform_disabled_users"))
                    if str(r.username or "").strip()
                }
        except Exception:
            return set()
        if ttl > 0.0:
            with _AUTH_CACHE_LOCK:
                try:
                    _USER_STATUS_CACHE[self.engine] = (frozenset(res), time.monotonic() + ttl)
                except TypeError:
                    pass
        return res

    def is_disabled(self, username: str) -> bool:
        uname = str(username or "").strip()
        if not uname:
            return False
        return uname in self.disabled_usernames()

    def set_disabled(self, username: str, disabled: bool, *, actor: str = "", reason: str = "") -> None:
        uname = str(username or "").strip()
        if not uname:
            raise ValueError("empty username")
        self.ensure()
        now = now_iso()
        with self.engine.begin() as conn:
            if disabled:
                conn.execute(
                    text(
                        "INSERT INTO platform_disabled_users (username, reason, disabled_by, disabled_at)"
                        " VALUES (:u, :r, :by, :at)"
                        " ON CONFLICT (username) DO UPDATE SET"
                        " reason = EXCLUDED.reason, disabled_by = EXCLUDED.disabled_by, disabled_at = EXCLUDED.disabled_at"
                    ),
                    {"u": uname, "r": str(reason or "")[:200], "by": str(actor or "")[:120], "at": now},
                )
            else:
                conn.execute(
                    text("DELETE FROM platform_disabled_users WHERE username = :u"),
                    {"u": uname},
                )
                try:
                    conn.execute(
                        text(
                            "UPDATE isc_users SET user_status = '1'"
                            " WHERE login_name = :u AND COALESCE(is_deleted, 0) = 0"
                            " AND LOWER(COALESCE(user_status, '')) IN ('0', '2', 'disabled', 'inactive', '停用', '冻结')"
                        ),
                        {"u": uname},
                    )
                except Exception:
                    pass
        self.invalidate_cache(self.engine)


def parse_raw_json_col(val) -> dict:
    """统一解析 SQLite TEXT 或 PostgreSQL 16 JSON/JSONB 返回的 raw 列，防止 json.loads(dict) TypeError 被吞为空字典。"""
    if isinstance(val, dict):
        return dict(val)
    if isinstance(val, (str, bytes, bytearray)) and val:
        try:
            parsed = json.loads(val)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            return {}
    return {}


def directory_snapshot(engine) -> dict:
    """从 isc_bizorgs / isc_users / isc_user_orgs 构建标准多公司组织与人员名录投影。

    - 组织按 BIZORG_CATLOG='1' 判定单位（公司边界），'2' 为部门/班组；
    - 同一 LOGIN_NAME 若存在历史删除记录，按 update_date 取最新有效行；
    - 叠加 platform_disabled_users 平台熔断状态；
    - 返回 companies / orgs / users，供 /api/idp/directory（场景消费）与 /api/admin/users 共用。
    """
    orgs_map: dict[str, dict] = {}
    user_orgs_map: dict[str, list[str]] = {}
    latest_users: dict[str, dict] = {}
    pf_disabled = UserStatusStore(engine).disabled_usernames()
    try:
        with engine.connect() as conn:
            for r in conn.execute(text(
                "SELECT bizorg_id, bizorg_name, parent_bizorg_id, bizorg_type,"
                " bizorg_code, short_name, bizorg_catlog, sort_no,"
                " base_org_code, bizorg_desc, is_deleted"
                " FROM isc_bizorgs"
            )):
                orgs_map[r.bizorg_id] = {
                    "bizorg_id": r.bizorg_id,
                    "bizorg_name": r.bizorg_name or "",
                    "short_name": r.short_name or "",
                    "parent_bizorg_id": r.parent_bizorg_id or "",
                    "bizorg_catlog": r.bizorg_catlog or "",
                    "bizorg_type": r.bizorg_type or "",
                    "bizorg_code": r.bizorg_code or "",
                    "sort_no": r.sort_no or "",
                    "base_org_code": r.base_org_code or "",
                    "bizorg_desc": r.bizorg_desc or "",
                    "is_deleted": int(r.is_deleted or 0),
                }
            for r in conn.execute(text(
                "SELECT user_id, bizorg_id, is_primary FROM isc_user_orgs"
                " ORDER BY is_primary DESC, bizorg_id ASC"
            )):
                user_orgs_map.setdefault(r.user_id, []).append(r.bizorg_id)
            for r in conn.execute(text(
                "SELECT user_id, login_name, real_name, user_status, bizorg_id,"
                " position_name, position_code, duty, employ_no, base_org_id,"
                " email, mobile, job, is_deleted, update_date, raw"
                " FROM isc_users ORDER BY update_date ASC, is_deleted DESC"
            )):
                ln = (r.login_name or "").strip()
                if not ln:
                    continue
                st = str(r.user_status or "").strip().lower()
                inactive = (
                    (ln in pf_disabled)
                    or (int(r.is_deleted or 0) == 1)
                    or st in ("0", "2", "disabled", "inactive", "停用", "冻结")
                )
                oids = user_orgs_map.get(r.user_id) or (
                    [r.bizorg_id] if r.bizorg_id else []
                )
                raw_obj = parse_raw_json_col(r.raw)
                txt_company = str(
                    raw_obj.get("COMPANY_NAME")
                    or raw_obj.get("company_name")
                    or raw_obj.get("unit_name")
                    or ""
                ).strip()
                txt_dept = str(
                    raw_obj.get("DEPT_NAME")
                    or raw_obj.get("dept")
                    or raw_obj.get("dept_name")
                    or ""
                ).strip()
                raw_source = str(raw_obj.get("source") or "").strip().lower()
                if raw_source in ("isc", "local"):
                    user_source = raw_source
                elif str(r.user_id or "").startswith("manual-") or bool(raw_obj.get("manual_override") and not str(r.user_id or "").startswith("isc")):
                    user_source = "local"
                else:
                    user_source = "isc"
                latest_users[ln] = {
                    "user_id": r.user_id,
                    "username": ln,
                    "real_name": r.real_name or "",
                    "user_status": r.user_status or "1",
                    "enabled": not inactive,
                    "is_deleted": int(r.is_deleted or 0),
                    "bizorg_id": r.bizorg_id or (oids[0] if oids else ""),
                    "bizorg_ids": oids,
                    "position_name": r.position_name or "",
                    "position_code": r.position_code or "",
                    "duty": r.duty or "",
                    "employ_no": r.employ_no or "",
                    "base_org_id": r.base_org_id or "",
                    "email": r.email or "",
                    "mobile": r.mobile or "",
                    "job": r.job or "",
                    "source": user_source,
                    "manual_override": bool(raw_obj.get("manual_override")),
                    "_txt_company": txt_company,
                    "_txt_dept": txt_dept,
                }
    except Exception:
        return {"companies": [], "orgs": [], "users": []}

    def _company_of(oid: str) -> tuple[str, str, str]:
        cur, seen = oid, set()
        fallback = ("", "", "")
        while cur and cur not in seen and cur in orgs_map:
            seen.add(cur)
            o = orgs_map[cur]
            if o["is_deleted"]:
                break
            fallback = (o["bizorg_id"], o["bizorg_name"], o.get("short_name") or "")
            if o["bizorg_catlog"] == "1":
                return (o["bizorg_id"], o["bizorg_name"], o.get("short_name") or "")
            cur = o["parent_bizorg_id"]
        return fallback

    def _org_path(oid: str) -> str:
        names, seen, cur = [], set(), oid
        while cur and cur not in seen and cur in orgs_map:
            seen.add(cur)
            o = orgs_map[cur]
            if o["is_deleted"]:
                break
            names.append(o["bizorg_name"])
            cur = o["parent_bizorg_id"]
        names.reverse()
        return "/".join(names)

    def _sort_key(o: dict):
        sn = o.get("sort_no") or ""
        try:
            return (0, int(sn), o.get("bizorg_name") or "")
        except ValueError:
            return (1, sn, o.get("bizorg_name") or "")

    valid_orgs_by_id = {
        oid: o for oid, o in orgs_map.items() if not o["is_deleted"]
    }
    children_by_parent: dict[str, list[dict]] = {}
    for o in sorted(valid_orgs_by_id.values(), key=_sort_key):
        pid = o["parent_bizorg_id"] if o["parent_bizorg_id"] in valid_orgs_by_id else ""
        children_by_parent.setdefault(pid, []).append(o)

    ordered_orgs: list[dict] = []
    visited_oids: set[str] = set()

    def _dfs_orgs(parent_id: str) -> None:
        for child in children_by_parent.get(parent_id, []):
            oid = child["bizorg_id"]
            if oid in visited_oids:
                continue
            visited_oids.add(oid)
            ordered_orgs.append(child)
            _dfs_orgs(oid)

    _dfs_orgs("")
    for leftover in sorted(valid_orgs_by_id.values(), key=_sort_key):
        if leftover["bizorg_id"] not in visited_oids:
            visited_oids.add(leftover["bizorg_id"])
            ordered_orgs.append(leftover)

    active_orgs = []
    companies = []
    for o in ordered_orgs:
        cid, cname, cshort = _company_of(o["bizorg_id"])
        item = {
            **o,
            "company_id": cid,
            "company_name": cname,
            "company_short_name": cshort or cname,
            "path": _org_path(o["bizorg_id"]),
        }
        active_orgs.append(item)
    for o in sorted(valid_orgs_by_id.values(), key=_sort_key):
        if o["bizorg_catlog"] == "1":
            companies.append({
                "company_id": o["bizorg_id"],
                "company_code": o["bizorg_code"],
                "company_name": o["bizorg_name"],
                "short_name": o["short_name"],
                "sort_no": o["sort_no"],
            })

    users_out = []
    for ln in sorted(latest_users.keys()):
        u = dict(latest_users[ln])
        txt_company = u.pop("_txt_company", "")
        txt_dept = u.pop("_txt_dept", "")
        if u["is_deleted"]:
            continue
        cid, cname, cshort = _company_of(u["bizorg_id"])
        paths = [_org_path(x) for x in u["bizorg_ids"] if _org_path(x)]
        resolved_cname = txt_company or cname
        resolved_cshort = txt_company or cshort or cname
        if txt_dept:
            resolved_dept_path = f"{resolved_cname}/{txt_dept}" if resolved_cname else txt_dept
            paths = [resolved_dept_path] + [p for p in paths if p != resolved_dept_path]
        elif txt_company and not paths:
            resolved_dept_path = txt_company
            paths = [resolved_dept_path]
        elif paths:
            resolved_dept_path = paths[0]
        else:
            resolved_dept_path = ""
        users_out.append({
            **u,
            "company_id": cid,
            "company_name": resolved_cname,
            "company_short_name": resolved_cshort,
            "dept": txt_dept or (resolved_dept_path.split("/")[-1] if resolved_dept_path else ""),
            "dept_path": resolved_dept_path,
            "dept_paths": paths,
        })
    return {"companies": companies, "orgs": active_orgs, "users": users_out}


def get_user_brief(engine, username: str) -> dict | None:
    """按登录名对 isc_users 执行单行点查，避免 whoami / 鉴权热路径全表扫描 directory_snapshot。"""
    uname = str(username or "").strip()
    if not uname:
        return None
    pf_disabled = False
    try:
        with engine.connect() as conn:
            try:
                dis_row = conn.execute(
                    text("SELECT 1 FROM platform_disabled_users WHERE username = :u LIMIT 1"),
                    {"u": uname},
                ).first()
                pf_disabled = dis_row is not None
            except Exception:
                pf_disabled = False

            u_row = None
            for r in conn.execute(
                text(
                    "SELECT user_id, login_name, real_name, user_status, bizorg_id,"
                    " position_name, position_code, duty, employ_no, base_org_id,"
                    " email, mobile, job, is_deleted, update_date, raw"
                    " FROM isc_users WHERE login_name = :u"
                    " ORDER BY update_date ASC, is_deleted DESC"
                ),
                {"u": uname},
            ):
                u_row = r
            if u_row is None:
                if pf_disabled:
                    return {
                        "username": uname,
                        "real_name": uname,
                        "enabled": False,
                        "is_deleted": 0,
                        "company_id": "",
                        "company_name": "",
                        "company_short_name": "",
                        "dept": "",
                        "dept_path": "",
                        "dept_paths": [],
                        "bizorg_id": "",
                        "bizorg_ids": [],
                        "position_name": "",
                        "duty": "",
                        "employ_no": "",
                        "email": "",
                        "mobile": "",
                        "job": "",
                    }
                return None

            is_del = int(u_row.is_deleted or 0)
            st = str(u_row.user_status or "1").strip().lower()
            inactive = pf_disabled or (is_del == 1) or st in ("0", "2", "disabled", "inactive", "停用", "冻结")

            oids: list[str] = []
            try:
                for orow in conn.execute(
                    text(
                        "SELECT bizorg_id FROM isc_user_orgs"
                        " WHERE user_id = :uid ORDER BY is_primary DESC, bizorg_id ASC"
                    ),
                    {"uid": u_row.user_id},
                ):
                    if orow.bizorg_id and orow.bizorg_id not in oids:
                        oids.append(str(orow.bizorg_id))
            except Exception:
                pass
            if u_row.bizorg_id and str(u_row.bizorg_id) not in oids:
                oids.insert(0, str(u_row.bizorg_id))

            raw_obj = parse_raw_json_col(u_row.raw)

            txt_company = str(
                raw_obj.get("COMPANY_NAME")
                or raw_obj.get("company_name")
                or raw_obj.get("unit_name")
                or ""
            ).strip()
            txt_dept = str(
                raw_obj.get("DEPT_NAME")
                or raw_obj.get("dept")
                or raw_obj.get("dept_name")
                or ""
            ).strip()

            def _walk_org(start_oid: str) -> tuple[str, str, str, str]:
                cur = start_oid
                seen: set[str] = set()
                names: list[str] = []
                comp = ("", "", "")
                fallback = ("", "", "")
                while cur and cur not in seen:
                    seen.add(cur)
                    orow = conn.execute(
                        text(
                            "SELECT bizorg_id, bizorg_name, short_name, parent_bizorg_id,"
                            " bizorg_catlog, is_deleted FROM isc_bizorgs WHERE bizorg_id = :oid LIMIT 1"
                        ),
                        {"oid": cur},
                    ).first()
                    if orow is None or int(orow.is_deleted or 0):
                        break
                    bname = str(orow.bizorg_name or "")
                    bshort = str(orow.short_name or "")
                    names.append(bname)
                    fallback = (str(orow.bizorg_id), bname, bshort)
                    if str(orow.bizorg_catlog or "") == "1" and not comp[0]:
                        comp = (str(orow.bizorg_id), bname, bshort)
                    cur = str(orow.parent_bizorg_id or "")
                names.reverse()
                final_comp = comp if comp[0] else fallback
                return final_comp[0], final_comp[1], final_comp[2], "/".join(x for x in names if x)

            cid, cname, cshort = "", "", ""
            paths: list[str] = []
            for idx, oid in enumerate(oids):
                w_cid, w_cname, w_cshort, w_path = _walk_org(oid)
                if idx == 0:
                    cid, cname, cshort = w_cid, w_cname, w_cshort
                if w_path and w_path not in paths:
                    paths.append(w_path)

            resolved_cname = txt_company or cname
            resolved_cshort = txt_company or cshort or cname
            if txt_dept:
                resolved_dept_path = f"{resolved_cname}/{txt_dept}" if resolved_cname else txt_dept
                paths = [resolved_dept_path] + [p for p in paths if p != resolved_dept_path]
            elif txt_company and not paths:
                resolved_dept_path = txt_company
                paths = [resolved_dept_path]
            elif paths:
                resolved_dept_path = paths[0]
            else:
                resolved_dept_path = ""

            return {
                "user_id": str(u_row.user_id or uname),
                "username": uname,
                "real_name": str(u_row.real_name or ""),
                "user_status": str(u_row.user_status or "1"),
                "enabled": not inactive,
                "is_deleted": is_del,
                "bizorg_id": str(u_row.bizorg_id or (oids[0] if oids else "")),
                "bizorg_ids": oids,
                "company_id": cid,
                "company_name": resolved_cname,
                "company_short_name": resolved_cshort,
                "dept": txt_dept or (resolved_dept_path.split("/")[-1] if resolved_dept_path else ""),
                "dept_path": resolved_dept_path,
                "dept_paths": paths,
                "position_name": str(u_row.position_name or ""),
                "position_code": str(u_row.position_code or ""),
                "duty": str(u_row.duty or ""),
                "employ_no": str(u_row.employ_no or ""),
                "base_org_id": str(u_row.base_org_id or ""),
                "email": str(u_row.email or ""),
                "mobile": str(u_row.mobile or ""),
                "job": str(u_row.job or ""),
            }
    except Exception:
        return None


def user_ancestor_orgs(engine, username: str) -> set[str]:
    """查询某用户所属的全部直接 ISC 组织（含兼职 isc_user_orgs）及其向上递归的完整四级祖先链。"""
    uname = str(username or "").strip()
    if not uname or UserStatusStore(engine).is_disabled(uname):
        return set()
    parents: dict[str, str] = {}
    direct_orgs: set[str] = set()
    try:
        with engine.connect() as conn:
            for r in conn.execute(
                text("SELECT bizorg_id, parent_bizorg_id, is_deleted FROM isc_bizorgs")
            ):
                if not int(r.is_deleted or 0):
                    parents[str(r.bizorg_id)] = str(r.parent_bizorg_id or "")
            u_row = None
            for r in conn.execute(
                text(
                    "SELECT user_id, bizorg_id, is_deleted, user_status FROM isc_users"
                    " WHERE login_name = :u ORDER BY update_date ASC, is_deleted DESC"
                ),
                {"u": uname},
            ):
                u_row = r
            if u_row and not int(u_row.is_deleted or 0):
                st = str(u_row.user_status or "1").strip().lower()
                if st not in ("0", "2", "disabled", "inactive", "停用", "冻结"):
                    if u_row.bizorg_id:
                        direct_orgs.add(str(u_row.bizorg_id))
                    for r in conn.execute(
                        text("SELECT bizorg_id FROM isc_user_orgs WHERE user_id = :uid"),
                        {"uid": u_row.user_id},
                    ):
                        if r.bizorg_id:
                            direct_orgs.add(str(r.bizorg_id))
    except Exception:
        return set()

    ancestors: set[str] = set()
    for oid in direct_orgs:
        cur = oid
        seen = set()
        while cur and cur not in seen:
            seen.add(cur)
            ancestors.add(cur)
            cur = parents.get(cur, "")
    return ancestors


class PlatformAccessStore:
    """以用户为中心的平台使用准入控制（取消组织子树递归鉴权与假 orgs 派生）：
    - 持久化于 platform_user_access 表（逐用户显式 allowed=True/False）与 platform_config('platform_access_policy')；
    - 支持 mode='scoped'（按用户级准入 + default_new_user_policy: 'allow_public' | 'deny_until_granted'）
      与 mode='all'（全员开放，但显式标 allowed=False 的用户仍被拦截）；
    - 对历史遗留 mode='orgs' 自动平滑读取为 'scoped' 用户级准入，不再按 org_ids 递归；
    - platform-admin 始终自动保底放行防误锁死。
    """

    POLICY_KEY = "platform_access_policy"
    NEW_USER_POLICIES = ("allow_public", "deny_until_granted")

    def __init__(self, engine, *, is_admin_fn=None):
        self.engine = engine
        self._is_admin_fn = is_admin_fn

    @classmethod
    def invalidate_cache(cls, engine=None, username: str | None = None) -> None:
        with _AUTH_CACHE_LOCK:
            if engine is None:
                _PLATFORM_ACCESS_CACHE.clear()
                return
            if username is None:
                _PLATFORM_ACCESS_CACHE.pop(engine, None)
                return
            bucket = _PLATFORM_ACCESS_CACHE.get(engine)
            if isinstance(bucket, dict):
                uname = str(username or "").strip()
                for k in [key for key in list(bucket.keys()) if key[0] == uname]:
                    bucket.pop(k, None)

    def ensure(self) -> None:
        ConfigStore(self.engine).ensure()
        if getattr(self.engine, "_dsh_user_access_ensured", False):
            return
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS platform_user_access ("
                    " username VARCHAR(128) PRIMARY KEY,"
                    " allowed BOOLEAN NOT NULL DEFAULT TRUE,"
                    " note TEXT DEFAULT '',"
                    " updated_by VARCHAR(128) DEFAULT '',"
                    " updated_at VARCHAR(64) DEFAULT '')"
                )
            )
        try:
            self.engine._dsh_user_access_ensured = True
        except Exception:
            pass

    @staticmethod
    def _clean_str_list(vals) -> list[str]:
        if isinstance(vals, str):
            raw_list = [x.strip() for x in vals.split(",")]
        elif isinstance(vals, (list, tuple, set)):
            raw_list = [str(x or "").strip() for x in vals]
        else:
            raw_list = []
        seen = set()
        out = []
        for s in raw_list:
            if s and s not in seen:
                seen.add(s)
                out.append(s[:160])
        return out

    def _resolve_default_new_user_policy(self, mode: str, raw_val: str | None = None) -> str:
        cand = str(raw_val or "").strip().lower()
        if cand in self.NEW_USER_POLICIES:
            return cand
        try:
            cfg_pol = str(ConfigStore(self.engine).get_all().get("default_new_user_policy") or "").strip().lower()
            if cfg_pol in self.NEW_USER_POLICIES:
                return cfg_pol
        except Exception:
            pass
        env_pol = (os.environ.get("DSH_DEFAULT_NEW_USER_POLICY") or "").strip().lower()
        if env_pol in self.NEW_USER_POLICIES:
            return env_pol
        return "allow_public" if mode == "all" else "deny_until_granted"

    def list_user_access_map(self) -> dict[str, bool]:
        self.ensure()
        out: dict[str, bool] = {}
        try:
            with self.engine.connect() as conn:
                for r in conn.execute(text("SELECT username, allowed FROM platform_user_access")):
                    u = str(r.username or "").strip()
                    if u:
                        out[u] = bool(r.allowed)
        except Exception:
            self.ensure()
        return out

    def get_user_explicit_access(self, username: str) -> bool | None:
        uname = str(username or "").strip()
        if not uname:
            return None
        self.ensure()
        try:
            with self.engine.connect() as conn:
                row = conn.execute(
                    text("SELECT allowed FROM platform_user_access WHERE username = :u LIMIT 1"),
                    {"u": uname},
                ).first()
                if row is not None:
                    return bool(row.allowed)
        except Exception:
            pass
        return None

    def set_user_access_batch(
        self,
        actor: str,
        usernames: list[str],
        allowed: bool,
        *,
        note: str = "",
    ) -> int:
        self.ensure()
        clean_users = self._clean_str_list(usernames)
        if not clean_users:
            return 0
        now = now_iso()
        by = str(actor or "admin").strip()[:120]
        clean_note = str(note or "").strip()[:300]
        with self.engine.begin() as conn:
            for u in clean_users:
                conn.execute(
                    text(
                        "INSERT INTO platform_user_access (username, allowed, note, updated_by, updated_at)"
                        " VALUES (:u, :al, :nt, :by, :at)"
                        " ON CONFLICT (username) DO UPDATE SET"
                        " allowed = EXCLUDED.allowed, note = EXCLUDED.note,"
                        " updated_by = EXCLUDED.updated_by, updated_at = EXCLUDED.updated_at"
                    ),
                    {"u": u, "al": bool(allowed), "nt": clean_note, "by": by, "at": now},
                )
        self.invalidate_cache(self.engine)
        return len(clean_users)

    def _persist_initial_scoped(self, usernames: list[str], default_new_user_policy: str) -> dict:
        clean_users = self._clean_str_list(usernames)
        payload_obj = {
            "mode": "scoped",
            "org_ids": [],
            "usernames": clean_users,
            "default_new_user_policy": default_new_user_policy,
        }
        now = now_iso()
        raw_val = json.dumps(payload_obj, ensure_ascii=False)
        try:
            self.ensure()
            with self.engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO platform_config (key, value, updated_by, updated_at)"
                        " SELECT :k, :v, 'system', :at"
                        " WHERE NOT EXISTS (SELECT 1 FROM platform_config WHERE key = :k)"
                    ),
                    {"k": self.POLICY_KEY, "v": raw_val, "at": now},
                )
            ConfigStore.invalidate_cache(self.engine)
            if clean_users:
                self.set_user_access_batch("system", clean_users, True, note="initial_seed")
        except Exception:
            pass
        return {**payload_obj, "updated_by": "system", "updated_at": now}

    def get_policy(self) -> dict:
        self.ensure()
        try:
            with self.engine.connect() as conn:
                row = conn.execute(
                    text(
                        "SELECT value, updated_by, updated_at FROM platform_config"
                        " WHERE key = :k"
                    ),
                    {"k": self.POLICY_KEY},
                ).first()
            if row and row.value:
                parsed = json.loads(row.value)
                if isinstance(parsed, dict):
                    raw_mode = str(parsed.get("mode") or "").strip().lower()
                    # 旧库残留 mode='orgs' 或 'user_grants' 自动平滑读取为 scoped 用户级准入
                    norm_mode = "all" if raw_mode == "all" else ("scoped" if raw_mode in ("scoped", "orgs", "user_grants") else "")
                    if norm_mode:
                        new_pol = self._resolve_default_new_user_policy(
                            norm_mode, parsed.get("default_new_user_policy")
                        )
                        explicit_allowed = [
                            u for u, ok in self.list_user_access_map().items() if ok
                        ]
                        merged_users = self._clean_str_list(
                            [*(parsed.get("usernames") or []), *explicit_allowed]
                        )
                        return {
                            "mode": norm_mode,
                            "org_ids": [],
                            "usernames": merged_users,
                            "default_new_user_policy": new_pol,
                            "updated_by": row.updated_by or "",
                            "updated_at": row.updated_at or "",
                        }
        except Exception:
            pass

        env_mode = (os.environ.get("DSH_DEFAULT_ACCESS_MODE") or "").strip().lower()
        if env_mode in ("scoped", "orgs", "user_grants"):
            def_users = self._clean_str_list(os.environ.get("DSH_DEFAULT_ACCESS_USERS", ""))
            new_pol = self._resolve_default_new_user_policy("scoped")
            return self._persist_initial_scoped(def_users, new_pol)

        # 本地模式与未显式配置的 ISC 均默认全员开放，不从组织树虚构 org 准入。
        # GitHub 侧 local-mode 修复（DSH_IDP 非 isc 不得误锁）由该默认值覆盖。
        new_pol = self._resolve_default_new_user_policy("all")
        return {
            "mode": "all",
            "org_ids": [],
            "usernames": [],
            "default_new_user_policy": new_pol,
            "updated_by": "",
            "updated_at": "",
        }

    @classmethod
    def validate_policy_params(
        cls,
        *,
        mode: str,
        default_new_user_policy: str | None = None,
    ) -> tuple[str, str | None]:
        raw_mode = str(mode or "").strip().lower()
        if raw_mode in ("user_grants", "orgs"):
            raw_mode = "scoped"
        if raw_mode not in ("scoped", "all"):
            raise ValueError("准入模式仅支持 scoped（按用户准入）或 all（全员开放）")
        cand_pol: str | None = None
        if default_new_user_policy is not None and str(default_new_user_policy).strip():
            cand_pol = str(default_new_user_policy).strip().lower()
            if cand_pol not in cls.NEW_USER_POLICIES:
                raise ValueError("default_new_user_policy 仅支持 allow_public 或 deny_until_granted")
        return raw_mode, cand_pol

    def set_policy(
        self,
        actor: str,
        *,
        mode: str,
        org_ids=None,
        usernames=None,
        default_new_user_policy: str | None = None,
    ) -> dict:
        raw_mode, cand_pol = self.validate_policy_params(
            mode=mode,
            default_new_user_policy=default_new_user_policy,
        )
        cur = self.get_policy()
        next_users = self._clean_str_list(usernames) if usernames is not None else cur["usernames"]
        if cand_pol is not None:
            next_new_pol = cand_pol
        else:
            next_new_pol = (
                "deny_until_granted"
                if (raw_mode == "scoped" and default_new_user_policy is None and cur["mode"] == "all")
                else self._resolve_default_new_user_policy(raw_mode, cur.get("default_new_user_policy"))
            )
        payload_obj = {
            "mode": raw_mode,
            "org_ids": [],
            "usernames": next_users,
            "default_new_user_policy": next_new_pol,
        }
        raw_val = json.dumps(payload_obj, ensure_ascii=False)
        if len(raw_val) > 65536:
            raise ValueError("准入范围配置超出长度上限")
        now = now_iso()
        by = str(actor or "admin").strip()[:120]
        self.ensure()
        with self.engine.begin() as conn:
            if cand_pol is not None:
                conn.execute(
                    text(
                        "INSERT INTO platform_config (key, value, updated_by, updated_at)"
                        " VALUES ('default_new_user_policy', :v, :by, :at)"
                        " ON CONFLICT (key) DO UPDATE SET"
                        " value = EXCLUDED.value, updated_by = EXCLUDED.updated_by, updated_at = EXCLUDED.updated_at"
                    ),
                    {"v": next_new_pol, "by": by, "at": now},
                )
            conn.execute(
                text(
                    "INSERT INTO platform_config (key, value, updated_by, updated_at)"
                    " VALUES (:k, :v, :by, :at)"
                    " ON CONFLICT (key) DO UPDATE SET"
                    " value = EXCLUDED.value, updated_by = EXCLUDED.updated_by, updated_at = EXCLUDED.updated_at"
                ),
                {"k": self.POLICY_KEY, "v": raw_val, "by": by, "at": now},
            )
            ConfigStore.invalidate_cache(self.engine)
            if usernames is not None:
                # 同步平台级用户准入表：显式传入 usernames 列表时覆写白名单
                existing_rows = {
                    str(r.username): bool(r.allowed)
                    for r in conn.execute(text("SELECT username, allowed FROM platform_user_access"))
                }
                next_set = set(next_users)
                for u in next_users:
                    conn.execute(
                        text(
                            "INSERT INTO platform_user_access (username, allowed, note, updated_by, updated_at)"
                            " VALUES (:u, :al, '', :by, :at)"
                            " ON CONFLICT (username) DO UPDATE SET"
                            " allowed = EXCLUDED.allowed, updated_by = EXCLUDED.updated_by, updated_at = EXCLUDED.updated_at"
                        ),
                        {"u": u, "al": True, "by": by, "at": now},
                    )
                for old_u, was_allowed in existing_rows.items():
                    if was_allowed and old_u not in next_set and raw_mode == "scoped":
                        conn.execute(
                            text("DELETE FROM platform_user_access WHERE username = :u"),
                            {"u": old_u},
                        )
        self.invalidate_cache(self.engine)
        return {**payload_obj, "updated_by": by, "updated_at": now}

    def _is_admin(self, username: str) -> bool:
        uname = str(username or "").strip()
        if not uname:
            return False
        if callable(self._is_admin_fn):
            try:
                if self._is_admin_fn(uname):
                    return True
            except Exception:
                pass
        try:
            rstore = RoleStore(self.engine)
            if "platform-admin" in rstore.roles_of(uname):
                return True
            if not rstore.list():
                env_admins = {
                    x.strip()
                    for x in os.environ.get("DSH_PLATFORM_ADMINS", "").split(",")
                    if x.strip()
                }
                if uname in env_admins:
                    return True
                if os.environ.get("DSH_IDP", "").strip().lower() != "isc":
                    adm = os.environ.get("DSH_ADMIN_USER", "").strip()
                    if adm and uname == adm:
                        return True
        except Exception:
            pass
        return False

    def _is_isc_user_disabled(self, username: str) -> bool:
        try:
            with self.engine.connect() as conn:
                u_row = None
                for r in conn.execute(
                    text(
                        "SELECT is_deleted, user_status FROM isc_users"
                        " WHERE login_name = :u ORDER BY update_date ASC, is_deleted DESC"
                    ),
                    {"u": username},
                ):
                    u_row = r
                if u_row is not None:
                    if int(u_row.is_deleted or 0) == 1:
                        return True
                    st = str(u_row.user_status or "1").strip().lower()
                    if st in ("0", "2", "disabled", "inactive", "停用", "冻结"):
                        return True
        except Exception:
            pass
        return False

    def check_access(self, username: str) -> tuple[bool, str]:
        uname = str(username or "").strip()
        if not uname:
            return False, "not_authorized"
        ttl = _auth_cache_ttl_sec()
        cache_key = None
        if ttl > 0.0:
            env_sig = (
                os.environ.get("DSH_DEFAULT_ACCESS_MODE", ""),
                os.environ.get("DSH_DEFAULT_ACCESS_USERS", ""),
                os.environ.get("DSH_DEFAULT_NEW_USER_POLICY", ""),
                os.environ.get("DSH_PLATFORM_ADMINS", ""),
                os.environ.get("DSH_IDP", ""),
                os.environ.get("DSH_ADMIN_USER", ""),
                id(self._is_admin_fn) if self._is_admin_fn is not None else 0,
            )
            cache_key = (uname, env_sig)
            now_mono = time.monotonic()
            with _AUTH_CACHE_LOCK:
                bucket = _PLATFORM_ACCESS_CACHE.get(self.engine)
                if isinstance(bucket, dict):
                    cached = bucket.get(cache_key)
                    if cached is not None and cached[1] > now_mono:
                        return cached[0]
        verdict = self._check_access_uncached(uname)
        if ttl > 0.0 and cache_key is not None:
            with _AUTH_CACHE_LOCK:
                try:
                    bucket = _PLATFORM_ACCESS_CACHE.get(self.engine)
                    if not isinstance(bucket, dict):
                        bucket = {}
                        _PLATFORM_ACCESS_CACHE[self.engine] = bucket
                    if len(bucket) >= 4096:
                        now_m = time.monotonic()
                        expired = [k for k, v in bucket.items() if v[1] <= now_m]
                        for k in expired:
                            bucket.pop(k, None)
                        if len(bucket) >= 4096:
                            bucket.clear()
                    bucket[cache_key] = (verdict, time.monotonic() + ttl)
                except TypeError:
                    pass
        return verdict

    def _check_access_uncached(self, uname: str) -> tuple[bool, str]:
        if self._is_admin(uname):
            return True, ""
        if UserStatusStore(self.engine).is_disabled(uname) or self._is_isc_user_disabled(uname):
            return False, "disabled"
        explicit = self.get_user_explicit_access(uname)
        if explicit is False:
            return False, "not_authorized"
        if explicit is True:
            return True, ""
        policy = self.get_policy()
        if policy["mode"] == "all":
            return True, ""
        if uname in set(policy["usernames"]):
            return True, ""
        if policy.get("default_new_user_policy") == "allow_public":
            return True, ""
        return False, "not_authorized"

    def is_platform_access_allowed(self, username: str) -> bool:
        return self.check_access(username)[0]

    def evaluate_directory_users(self, snap: dict | None = None) -> tuple[dict, dict[str, tuple[bool, str]]]:
        """批量计算通讯录全量人员的平台准入状态（纯用户级判定，零组织树递归，零 N+1 查询）。"""
        snap_data = snap if isinstance(snap, dict) else directory_snapshot(self.engine)
        policy = self.get_policy()
        mode = policy["mode"]
        new_pol = policy.get("default_new_user_policy") or "deny_until_granted"
        allowed_users = set(policy["usernames"])
        explicit_map = self.list_user_access_map()
        pf_disabled = UserStatusStore(self.engine).disabled_usernames()

        admin_users: set[str] = set()
        try:
            admin_users = {
                r["username"]
                for r in RoleStore(self.engine).list()
                if r.get("role") == "platform-admin" and r.get("username")
            }
        except Exception:
            pass

        verdicts: dict[str, tuple[bool, str]] = {}
        for u in snap_data.get("users") or []:
            uname = str(u.get("username") or "").strip()
            if not uname:
                continue
            if uname in admin_users or self._is_admin(uname):
                verdicts[uname] = (True, "")
                continue
            if (uname in pf_disabled) or not bool(u.get("enabled", True)):
                verdicts[uname] = (False, "disabled")
                continue
            exp = explicit_map.get(uname)
            if exp is False:
                verdicts[uname] = (False, "not_authorized")
                continue
            if exp is True or mode == "all" or uname in allowed_users or new_pol == "allow_public":
                verdicts[uname] = (True, "")
            else:
                verdicts[uname] = (False, "not_authorized")
        return policy, verdicts


# ---- 服务接入注册 ----
# 独立业务应用服务接入统一登记表：hub services 无需手工写死、
# 共享 env 令牌 + 实例 iptables 硬编码。这张表是接入的唯一登记处：
# 注册即发令牌，hub 启动时拉注册表构建 services/scopes，实例
# 启动时拉名单放行 internal。令牌明文存库——hub 需要它配置
# api_token 校验，与 .env 同等级；内网库、不出本机。
_SERVICE_NAME_OK = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}$")


def is_managed_app_url(url: str | None) -> bool:
    """判断服务地址是否为平台 Guardian 全栈一体包托管容器（http://dsh-app-<svc>:<port>）。"""
    return "://dsh-app-" in str(url or "").strip().lower()


class ServiceStore:
    def __init__(self, engine):
        self.engine = engine

    def ensure(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS platform_services ("
                " name TEXT PRIMARY KEY,"
                " url TEXT NOT NULL,"
                " healthz TEXT NOT NULL DEFAULT '/healthz',"
                " title TEXT NOT NULL DEFAULT '',"
                " token TEXT NOT NULL,"
                " created_by TEXT NOT NULL DEFAULT '',"
                " created_at TEXT NOT NULL DEFAULT '')"
            ))

    def seed(self, name: str, url: str, token: str,
             healthz: str = "/healthz", title: str = "") -> None:
        """内置服务的静态令牌搬进注册表（有同名行就不动）。
        title = 场景自报的中文显示名（健康墙/侧栏直达用它，空则裸显 name）。"""
        if not name or not url:
            return
        with self.engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO platform_services"
                " (name, url, healthz, title, token, created_by, created_at)"
                " SELECT :n, :u, :h, :ti, :t, 'seed', :at WHERE NOT EXISTS"
                " (SELECT 1 FROM platform_services WHERE name=:n)"
            ), {
                "n": name, "u": url, "h": healthz, "ti": title, "t": token,
                "at": now_iso(),
            })

    def list(self, with_token: bool = False) -> list:
        cols = ("name, url, healthz, title, token, created_by, created_at"
                if with_token else
                "name, url, healthz, title, created_by, created_at")
        with self.engine.connect() as conn:
            rows = conn.execute(text(
                f"SELECT {cols} FROM platform_services ORDER BY name"
            )).all()
        out = []
        for r in rows:
            item = {
                "name": r.name, "url": r.url, "healthz": r.healthz,
                "title": r.title, "created_by": r.created_by,
                "created_at": r.created_at,
            }
            if with_token:
                item["token"] = r.token
            out.append(item)
        return out

    def get(self, name: str) -> dict | None:
        with self.engine.connect() as conn:
            r = conn.execute(text(
                "SELECT name, url, healthz, title, token"
                " FROM platform_services WHERE name=:n"
            ), {"n": name}).first()
        if not r:
            return None
        return {
            "name": r.name, "url": r.url, "healthz": r.healthz,
            "title": r.title, "token": r.token,
        }

    def register(self, actor: str, name: str, url: str,
                 healthz: str = "/healthz", title: str = "") -> dict:
        name = (name or "").strip()
        url = (url or "").strip().rstrip("/")
        healthz = (healthz or "").strip() or "/healthz"
        if not _SERVICE_NAME_OK.match(name):
            raise ValueError("bad service name")
        if not url.startswith("http://") and not url.startswith("https://"):
            raise ValueError("bad url")
        if not healthz.startswith("/"):
            raise ValueError("bad healthz")
        if self.get(name):
            raise ValueError("service exists")
        token = "dsh-svc-" + secrets.token_hex(24)
        with self.engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO platform_services"
                " (name, url, healthz, title, token, created_by, created_at)"
                " VALUES (:n, :u, :h, :ti, :t, :by, :at)"
            ), {
                "n": name, "u": url, "h": healthz, "ti": title,
                "t": token, "by": actor,
                "at": now_iso(),
            })
        return self.get(name)

    def upsert(
        self,
        actor: str,
        name: str,
        url: str,
        *,
        healthz: str = "/healthz",
        title: str = "",
        token: str | None = None,
    ) -> dict:
        """幂等新增或原地更新服务注册（保留既有 token 或写入指定 token，避免先删后建窗口丢失 Mode B 凭据）。"""
        name = (name or "").strip()
        url = (url or "").strip().rstrip("/")
        healthz = (healthz or "").strip() or "/healthz"
        if not _SERVICE_NAME_OK.match(name):
            raise ValueError("bad service name")
        if not url.startswith("http://") and not url.startswith("https://"):
            raise ValueError("bad url")
        if not healthz.startswith("/"):
            raise ValueError("bad healthz")
        existing = self.get(name)
        eff_token = str(token or "").strip() or (
            existing["token"] if existing else ("dsh-svc-" + secrets.token_hex(24))
        )
        eff_title = str(title or "").strip() or (existing.get("title") or "" if existing else "")
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO platform_services"
                    " (name, url, healthz, title, token, created_by, created_at)"
                    " VALUES (:n, :u, :h, :ti, :t, :by, :at)"
                    " ON CONFLICT (name) DO UPDATE SET"
                    " url = EXCLUDED.url, healthz = EXCLUDED.healthz,"
                    " title = CASE WHEN EXCLUDED.title <> '' THEN EXCLUDED.title ELSE platform_services.title END,"
                    " token = EXCLUDED.token"
                ),
                {
                    "n": name,
                    "u": url,
                    "h": healthz,
                    "ti": eff_title,
                    "t": eff_token,
                    "by": actor,
                    "at": now_iso(),
                },
            )
        res = self.get(name)
        assert res is not None
        return res

    def revoke(self, name: str) -> bool:
        with self.engine.begin() as conn:
            n = conn.execute(text(
                "DELETE FROM platform_services WHERE name=:n"
            ), {"n": name}).rowcount
        return bool(n)

    def verify_token(self, provided_token: str) -> str | None:
        """恒定时间校验已注册场景服务令牌，命中返回服务名，未命中返回 None。"""
        tok = str(provided_token or "").strip()
        if not tok:
            return None
        matched_name: str | None = None
        for svc in self.list(with_token=True):
            st = str(svc.get("token") or "")
            if st and secrets.compare_digest(tok, st):
                matched_name = str(svc.get("name") or "")
        return matched_name


class MirrorGovernanceStore:
    """内网软件源包分类元数据覆盖表（mirror_package_meta）与员工缺包需求申请表（mirror_requests）。
    同时兼容 PostgreSQL（SERIAL / TIMESTAMPTZ / BOOLEAN）与单测内存 SQLite。
    """

    VALID_ECOSYSTEMS = ("pypi", "npm", "artifacts")
    META_ECOSYSTEMS = ("pypi", "npm")
    REQUEST_STATUSES = ("pending", "fulfilled", "rejected")

    def __init__(self, engine):
        self.engine = engine
        self._ensured = False

    def _is_sqlite(self) -> bool:
        return getattr(self.engine.dialect, "name", "") == "sqlite"

    def _now_param(self):
        now = datetime.now(timezone.utc)
        return now.isoformat() if self._is_sqlite() else now

    @staticmethod
    def _fmt_ts(val) -> str:
        if val is None or val == "":
            return ""
        if isinstance(val, datetime):
            dt = val if val.tzinfo is not None else val.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat()
        return str(val)

    @staticmethod
    def normalize_pkg_key(ecosystem: str, pkg_key: str) -> str:
        eco = str(ecosystem or "").strip().lower()
        raw = str(pkg_key or "").strip()
        if eco == "pypi":
            return normalize_pep503(raw)
        return raw.lower()

    def ensure(self) -> None:
        if self._ensured:
            return
        is_sqlite = self._is_sqlite()
        id_pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "SERIAL PRIMARY KEY"
        ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS mirror_package_meta ("
                    " ecosystem TEXT NOT NULL,"
                    " pkg_key TEXT NOT NULL,"
                    " category TEXT NOT NULL DEFAULT 'deps',"
                    " summary_zh TEXT NOT NULL DEFAULT '',"
                    " featured BOOLEAN NOT NULL DEFAULT FALSE,"
                    " updated_by TEXT NOT NULL DEFAULT '',"
                    f" updated_at {ts_type},"
                    " PRIMARY KEY (ecosystem, pkg_key))"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS mirror_requests ("
                    f" id {id_pk},"
                    " ecosystem TEXT NOT NULL,"
                    " pkg_name TEXT NOT NULL,"
                    " version_hint TEXT NOT NULL DEFAULT '',"
                    " reason TEXT NOT NULL DEFAULT '',"
                    " status TEXT NOT NULL DEFAULT 'pending',"
                    " requester TEXT NOT NULL,"
                    " requester_name TEXT NOT NULL DEFAULT '',"
                    " admin_note TEXT NOT NULL DEFAULT '',"
                    " handled_by TEXT NOT NULL DEFAULT '',"
                    f" created_at {ts_type},"
                    f" updated_at {ts_type})"
                )
            )
        self._ensured = True

    def list_package_meta(self, ecosystem: str = "") -> dict[str, dict]:
        """按 ecosystem 返回 {pkg_key: meta_dict}；若未传 ecosystem 则返回 {'eco:pkg_key': meta_dict}。"""
        self.ensure()
        eco = str(ecosystem or "").strip().lower()
        sql = (
            "SELECT ecosystem, pkg_key, category, summary_zh, featured, updated_by, updated_at"
            " FROM mirror_package_meta"
        )
        params: dict = {}
        if eco:
            sql += " WHERE ecosystem = :eco"
            params["eco"] = eco
        out: dict[str, dict] = {}
        with self.engine.connect() as conn:
            for r in conn.execute(text(sql), params):
                item = {
                    "ecosystem": r.ecosystem,
                    "pkg_key": r.pkg_key,
                    "category": r.category or "deps",
                    "summary_zh": r.summary_zh or "",
                    "featured": bool(r.featured),
                    "updated_by": r.updated_by or "",
                    "updated_at": self._fmt_ts(r.updated_at),
                }
                k = r.pkg_key if eco else f"{r.ecosystem}:{r.pkg_key}"
                out[k] = item
        return out

    def upsert_package_meta(
        self,
        actor: str,
        *,
        ecosystem: str,
        pkg_key: str,
        category: str,
        summary_zh: str = "",
        featured: bool = True,
    ) -> dict:
        self.ensure()
        eco = str(ecosystem or "").strip().lower()
        if eco not in self.META_ECOSYSTEMS:
            raise ValueError(f"不支持的软件源生态类型: {ecosystem!r}")
        norm_key = self.normalize_pkg_key(eco, pkg_key)
        if not norm_key or len(norm_key) > 200:
            raise ValueError("包名称标识不能为空或超长")
        clean_cat = str(category or "deps").strip().lower()[:40] or "deps"
        clean_summary = str(summary_zh or "").strip()[:300]
        feat_bool = bool(featured)
        by = str(actor or "admin").strip()[:120]
        now_val = self._now_param()

        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO mirror_package_meta"
                    " (ecosystem, pkg_key, category, summary_zh, featured, updated_by, updated_at)"
                    " VALUES (:eco, :key, :cat, :sum, :feat, :by, :at)"
                    " ON CONFLICT (ecosystem, pkg_key) DO UPDATE SET"
                    " category = EXCLUDED.category,"
                    " summary_zh = EXCLUDED.summary_zh,"
                    " featured = EXCLUDED.featured,"
                    " updated_by = EXCLUDED.updated_by,"
                    " updated_at = EXCLUDED.updated_at"
                ),
                {
                    "eco": eco,
                    "key": norm_key,
                    "cat": clean_cat,
                    "sum": clean_summary,
                    "feat": feat_bool,
                    "by": by,
                    "at": now_val,
                },
            )
        return {
            "ecosystem": eco,
            "pkg_key": norm_key,
            "category": clean_cat,
            "summary_zh": clean_summary,
            "featured": feat_bool,
            "updated_by": by,
            "updated_at": self._fmt_ts(now_val),
        }

    def _row_to_request(self, r) -> dict:
        return {
            "id": int(r.id),
            "ecosystem": r.ecosystem or "pypi",
            "pkg_name": r.pkg_name or "",
            "version_hint": r.version_hint or "",
            "reason": r.reason or "",
            "status": r.status or "pending",
            "requester": r.requester or "",
            "requester_name": r.requester_name or r.requester or "",
            "admin_note": r.admin_note or "",
            "handled_by": r.handled_by or "",
            "created_at": self._fmt_ts(r.created_at),
            "updated_at": self._fmt_ts(r.updated_at),
        }

    def get_request(self, req_id: int) -> dict | None:
        self.ensure()
        with self.engine.connect() as conn:
            r = conn.execute(
                text(
                    "SELECT id, ecosystem, pkg_name, version_hint, reason, status,"
                    " requester, requester_name, admin_note, handled_by, created_at, updated_at"
                    " FROM mirror_requests WHERE id = :id"
                ),
                {"id": int(req_id)},
            ).first()
        return self._row_to_request(r) if r else None

    def count_pending_by_requester(self, requester: str) -> int:
        self.ensure()
        with self.engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT COUNT(*) AS cnt FROM mirror_requests"
                    " WHERE requester = :u AND status = 'pending'"
                ),
                {"u": str(requester or "").strip()},
            ).first()
        return int((row.cnt if row else 0) or 0)

    def has_duplicate_pending(self, requester: str, ecosystem: str, pkg_name: str) -> bool:
        self.ensure()
        with self.engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT 1 FROM mirror_requests"
                    " WHERE requester = :u AND ecosystem = :eco"
                    " AND LOWER(pkg_name) = :pkg AND status = 'pending' LIMIT 1"
                ),
                {
                    "u": str(requester or "").strip(),
                    "eco": str(ecosystem or "").strip().lower(),
                    "pkg": str(pkg_name or "").strip().lower(),
                },
            ).first()
        return row is not None

    def create_request(
        self,
        *,
        ecosystem: str,
        pkg_name: str,
        version_hint: str = "",
        reason: str = "",
        requester: str,
        requester_name: str = "",
    ) -> dict:
        self.ensure()
        eco = str(ecosystem or "").strip().lower()
        if eco == "pip":
            eco = "pypi"
        if eco not in self.VALID_ECOSYSTEMS:
            raise ValueError("所属软件生态仅支持 pypi、npm 或 artifacts")
        clean_pkg = str(pkg_name or "").strip()
        if not clean_pkg or len(clean_pkg) > 120:
            raise ValueError("包名称不能为空且长度不能超过 120 个字符")
        clean_ver = str(version_hint or "").strip()[:64]
        clean_reason = str(reason or "").strip()
        if not clean_reason or len(clean_reason) > 500:
            raise ValueError("业务场景与用途说明不能为空且长度不能超过 500 个字符")
        req_user = str(requester or "").strip()[:120]
        if not req_user:
            raise ValueError("申请人身份无效")
        req_name = str(requester_name or "").strip()[:120]
        if not req_name:
            snap = directory_snapshot(self.engine)
            for u in snap.get("users") or []:
                if u.get("username") == req_user and u.get("real_name"):
                    req_name = str(u["real_name"])[:120]
                    break
        now_val = self._now_param()

        with self.engine.begin() as conn:
            row = conn.execute(
                text(
                    "INSERT INTO mirror_requests"
                    " (ecosystem, pkg_name, version_hint, reason, status,"
                    "  requester, requester_name, admin_note, handled_by, created_at, updated_at)"
                    " VALUES (:eco, :pkg, :ver, :rsn, 'pending',"
                    "  :req, :rname, '', '', :cat, :uat)"
                    " RETURNING id"
                ),
                {
                    "eco": eco,
                    "pkg": clean_pkg,
                    "ver": clean_ver,
                    "rsn": clean_reason,
                    "req": req_user,
                    "rname": req_name or req_user,
                    "cat": now_val,
                    "uat": now_val,
                },
            ).first()
            new_id = int(row.id)
        return self.get_request(new_id)  # type: ignore[return-value]

    def list_requests(self, *, requester: str = "", limit: int = 300) -> tuple[list[dict], int]:
        self.ensure()
        lim = max(1, min(int(limit), 1000))
        clauses = []
        params: dict = {"n": lim}
        if requester:
            clauses.append("requester = :req")
            params["req"] = str(requester).strip()
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, ecosystem, pkg_name, version_hint, reason, status,"
                    " requester, requester_name, admin_note, handled_by, created_at, updated_at"
                    f" FROM mirror_requests{where}"
                    " ORDER BY CASE WHEN status = 'pending' THEN 0 ELSE 1 END ASC, id DESC"
                    " LIMIT :n"
                ),
                params,
            ).all()
            cnt_row = conn.execute(
                text(
                    "SELECT COUNT(*) AS cnt FROM mirror_requests"
                    + (
                        " WHERE requester = :req AND status = 'pending'"
                        if requester
                        else " WHERE status = 'pending'"
                    )
                ),
                {"req": str(requester).strip()} if requester else {},
            ).first()
        items = [self._row_to_request(r) for r in rows]
        pending_cnt = int((cnt_row.cnt if cnt_row else 0) or 0)
        return items, pending_cnt

    def resolve_request(
        self,
        req_id: int,
        *,
        actor: str,
        status: str,
        admin_note: str = "",
    ) -> dict | None:
        self.ensure()
        clean_status = str(status or "").strip().lower()
        if clean_status not in ("fulfilled", "rejected"):
            raise ValueError("处理状态仅支持 fulfilled（已上线）或 rejected（驳回）")
        clean_note = str(admin_note or "").strip()[:500]
        by = str(actor or "admin").strip()[:120]
        now_val = self._now_param()
        with self.engine.begin() as conn:
            res = conn.execute(
                text(
                    "UPDATE mirror_requests SET"
                    " status = :st, admin_note = :note, handled_by = :by, updated_at = :at"
                    " WHERE id = :id"
                ),
                {
                    "st": clean_status,
                    "note": clean_note,
                    "by": by,
                    "at": now_val,
                    "id": int(req_id),
                },
            )
            if not res.rowcount:
                return None
        return self.get_request(int(req_id))


class AutomationKeyStore:
    """外部公共服务与自动化唤醒分权 API 密钥管理（automation_keys 表，仅存 SHA-256 哈希，支持 scopes / subjects 与 RPM/日配额限流）。"""

    CONFIG_KEY = "automation_api_keys"
    QUOTAS_CONFIG_KEY = "automation_key_quotas"
    DEFAULT_NEW_SCOPES = ("automation", "doc", "idp")
    LEGACY_FALLBACK_SCOPES = ("automation",)
    SCOPE_ID_RE = re.compile(r"^(\*|[a-z][a-z0-9_-]{1,31})$")
    SUBJECT_RE = re.compile(r"^(\*|[A-Za-z0-9._@-]{1,128})$")

    def __init__(self, engine):
        self.engine = engine

    def _load_quotas_map(self) -> dict[str, dict]:
        try:
            raw = ConfigStore(self.engine).get_all().get(self.QUOTAS_CONFIG_KEY) or "{}"
            parsed = json.loads(raw) if raw else {}
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}

    def _save_quotas_map(self, actor: str, qmap: dict[str, dict]) -> None:
        ConfigStore(self.engine).set(
            str(actor or "admin")[:120],
            self.QUOTAS_CONFIG_KEY,
            json.dumps(qmap, ensure_ascii=False),
        )

    @staticmethod
    def _normalize_quota_fields(rpm_limit=None, daily_limit=None) -> dict:
        out = {"rpm_limit": 0, "daily_limit": 0}
        if rpm_limit not in (None, ""):
            try:
                v = int(rpm_limit)
                if v < 0 or v > 100000:
                    raise ValueError("rpm_limit 须在 0~100000 之间")
                out["rpm_limit"] = v
            except ValueError as exc:
                raise ValueError(f"每分钟限流 rpm_limit 不合法：{exc}") from exc
        if daily_limit not in (None, ""):
            try:
                v = int(daily_limit)
                if v < 0 or v > 100000000:
                    raise ValueError("daily_limit 须在 0~100000000 之间")
                out["daily_limit"] = v
            except ValueError as exc:
                raise ValueError(f"每日调用配额 daily_limit 不合法：{exc}") from exc
        return out

    def ensure(self) -> None:
        ConfigStore(self.engine).ensure()
        if getattr(self.engine, "_dsh_ak_ensured", False):
            return
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS automation_keys ("
                    " key_id VARCHAR(64) PRIMARY KEY,"
                    " name VARCHAR(190) NOT NULL DEFAULT '',"
                    " prefix VARCHAR(64) NOT NULL DEFAULT '',"
                    " token_sha256 VARCHAR(128) NOT NULL DEFAULT '',"
                    " scopes_json TEXT NOT NULL DEFAULT '[]',"
                    " subjects_json TEXT NOT NULL DEFAULT '[\"*\"]',"
                    " enabled BOOLEAN NOT NULL DEFAULT TRUE,"
                    " created_by VARCHAR(128) NOT NULL DEFAULT '',"
                    " created_at VARCHAR(64) NOT NULL DEFAULT '',"
                    " last_used_at VARCHAR(64) NOT NULL DEFAULT '',"
                    " revoked_at VARCHAR(64) NOT NULL DEFAULT '')"
                )
            )
            cols = {c["name"] for c in inspect(conn).get_columns("automation_keys")}
            if "subjects_json" not in cols:
                conn.execute(
                    text("ALTER TABLE automation_keys ADD COLUMN subjects_json TEXT NOT NULL DEFAULT '[\"*\"]'")
                )
            # 平滑迁移存量 platform_config('automation_api_keys') 中的历史记录
            cnt = conn.execute(text("SELECT COUNT(*) FROM automation_keys")).scalar() or 0
            if int(cnt) == 0:
                row = conn.execute(
                    text("SELECT value FROM platform_config WHERE key = :k"),
                    {"k": self.CONFIG_KEY},
                ).first()
                if row and row.value:
                    try:
                        legacy = json.loads(row.value)
                    except Exception:
                        legacy = []
                    if isinstance(legacy, list):
                        for rec in legacy:
                            if not isinstance(rec, dict) or not rec.get("id") or not rec.get("token_sha256"):
                                continue
                            sc = rec.get("scopes") if isinstance(rec.get("scopes"), list) else list(self.LEGACY_FALLBACK_SCOPES)
                            subs = rec.get("subjects") if isinstance(rec.get("subjects"), list) else ["*"]
                            conn.execute(
                                text(
                                    "INSERT INTO automation_keys"
                                    " (key_id, name, prefix, token_sha256, scopes_json, subjects_json,"
                                    "  enabled, created_by, created_at, last_used_at, revoked_at)"
                                    " VALUES (:id, :name, :pfx, :sha, :sc, :sub, :en, :by, :cat, :lu, '')"
                                    " ON CONFLICT (key_id) DO NOTHING"
                                ),
                                {
                                    "id": str(rec["id"]),
                                    "name": str(rec.get("name") or ""),
                                    "pfx": str(rec.get("prefix") or ""),
                                    "sha": str(rec["token_sha256"]),
                                    "sc": json.dumps(sc, ensure_ascii=False),
                                    "sub": json.dumps(subs or ["*"], ensure_ascii=False),
                                    "en": bool(rec.get("enabled", True)),
                                    "by": str(rec.get("created_by") or ""),
                                    "cat": str(rec.get("created_at") or ""),
                                    "lu": str(rec.get("last_used_at") or ""),
                                },
                            )
        try:
            self.engine._dsh_ak_ensured = True
        except Exception:
            pass

    def _runtime_stats(self) -> dict[str, dict]:
        with _AK_STATS_LOCK:
            st = getattr(self.engine, "_dsh_ak_stats", None)
            if not isinstance(st, dict):
                st = {}
                try:
                    self.engine._dsh_ak_stats = st
                except Exception:
                    pass
            return st

    def _load_raw(self) -> list[dict]:
        self.ensure()
        stats = self._runtime_stats()
        out: list[dict] = []
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT key_id, name, prefix, token_sha256, scopes_json, subjects_json,"
                    " enabled, created_by, created_at, last_used_at, revoked_at"
                    " FROM automation_keys"
                )
            ).all()
        with _AK_STATS_LOCK:
            stats_snap = {k: dict(v) for k, v in stats.items() if isinstance(v, dict)}
        for r in rows:
            if not bool(r.enabled) or str(r.revoked_at or "").strip():
                continue
            try:
                sc = json.loads(r.scopes_json or "[]")
            except Exception:
                sc = []
            try:
                subs = json.loads(r.subjects_json or '["*"]')
            except Exception:
                subs = ["*"]
            meta = stats_snap.get(str(r.key_id)) or {}
            out.append(
                {
                    "id": str(r.key_id),
                    "name": str(r.name or ""),
                    "prefix": str(r.prefix or ""),
                    "token_sha256": str(r.token_sha256 or ""),
                    "scopes": sc if isinstance(sc, list) else [],
                    "subjects": subs if isinstance(subs, list) and subs else ["*"],
                    "call_count": int(meta.get("call_count") or 0),
                    "last_service": str(meta.get("last_service") or ""),
                    "created_by": str(r.created_by or ""),
                    "created_at": str(r.created_at or ""),
                    "last_used_at": str(r.last_used_at or ""),
                }
            )
        return out

    @classmethod
    def normalize_scopes(cls, raw_scopes: list[str] | tuple[str, ...] | None, *, default_new: bool = True) -> list[str]:
        if raw_scopes is None:
            return list(cls.DEFAULT_NEW_SCOPES if default_new else cls.LEGACY_FALLBACK_SCOPES)
        if not isinstance(raw_scopes, (list, tuple)):
            raise ValueError("权限范围 scopes 必须为非空字符串数组")
        cleaned: list[str] = []
        for item in raw_scopes:
            s = str(item or "").strip().lower()
            if not s:
                continue
            if not cls.SCOPE_ID_RE.match(s):
                raise ValueError(f"非法的服务权限标识：{item}")
            if s not in cleaned:
                cleaned.append(s)
        if not cleaned:
            raise ValueError("至少需要勾选 1 项允许调用的服务范围")
        if "*" in cleaned:
            return ["*"]
        return cleaned

    @classmethod
    def normalize_subjects(cls, raw_subjects: list[str] | tuple[str, ...] | str | None) -> list[str]:
        if raw_subjects is None:
            return ["*"]
        if isinstance(raw_subjects, str):
            items = [x.strip() for x in re.split(r"[,，;；\s]+", raw_subjects) if x.strip()]
        elif isinstance(raw_subjects, (list, tuple)):
            items = [str(x or "").strip() for x in raw_subjects if str(x or "").strip()]
        else:
            raise ValueError("允许代理的人员范围 subjects 格式非法")
        if not items or "*" in items:
            return ["*"]
        cleaned: list[str] = []
        for s in items:
            if not cls.SUBJECT_RE.match(s):
                raise ValueError(f"非法的账号标识：{s}")
            if s not in cleaned:
                cleaned.append(s)
        return cleaned or ["*"]

    @classmethod
    def allows_scope(cls, key_view: dict | None, required_scope: str) -> bool:
        if not key_view:
            return False
        scopes = key_view.get("scopes")
        if not isinstance(scopes, list) or not scopes:
            scopes = list(cls.LEGACY_FALLBACK_SCOPES)
        req = str(required_scope or "").strip().lower()
        if "*" in scopes or req in scopes:
            return True
        if req == "agent" and "automation" in scopes:
            return True
        return False

    @classmethod
    def allows_subject(cls, key_view: dict | None, username: str) -> bool:
        if not key_view:
            return False
        target = str(username or "").strip()
        if not target:
            return False
        subs = key_view.get("subjects")
        if not isinstance(subs, list) or not subs:
            return True
        return "*" in subs or target in subs

    @classmethod
    def _public_view(cls, row: dict) -> dict:
        raw_sc = row.get("scopes")
        if isinstance(raw_sc, list) and raw_sc:
            eff_scopes = [str(s).strip().lower() for s in raw_sc if str(s).strip()]
        else:
            eff_scopes = list(cls.LEGACY_FALLBACK_SCOPES)
        raw_subs = row.get("subjects")
        if isinstance(raw_subs, list) and raw_subs:
            eff_subs = [str(u).strip() for u in raw_subs if str(u).strip()] or ["*"]
        else:
            eff_subs = ["*"]
        return {
            "id": str(row.get("id") or ""),
            "name": str(row.get("name") or ""),
            "prefix": str(row.get("prefix") or ""),
            "scopes": eff_scopes,
            "subjects": eff_subs,
            "call_count": int(row.get("call_count") or 0),
            "last_service": str(row.get("last_service") or ""),
            "created_by": str(row.get("created_by") or ""),
            "created_at": str(row.get("created_at") or ""),
            "last_used_at": str(row.get("last_used_at") or ""),
            "rpm_limit": int(row.get("rpm_limit") or 0),
            "daily_limit": int(row.get("daily_limit") or 0),
        }

    def list_keys(self) -> list[dict]:
        rows = self._load_raw()
        qmap = self._load_quotas_map()
        for r in rows:
            q = qmap.get(r["id"]) or {}
            r["rpm_limit"] = int(q.get("rpm_limit") or 0)
            r["daily_limit"] = int(q.get("daily_limit") or 0)
        rows.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
        return [self._public_view(r) for r in rows]

    def create_key(
        self,
        actor: str,
        name: str,
        scopes: list[str] | tuple[str, ...] | None = None,
        subjects: list[str] | tuple[str, ...] | str | None = None,
        *,
        rpm_limit: int | None = None,
        daily_limit: int | None = None,
    ) -> tuple[dict, str]:
        clean_name = str(name or "").strip()
        if not clean_name or len(clean_name) > 80:
            raise ValueError("密钥名称不能为空且不超过 80 个字符")
        norm_scopes = self.normalize_scopes(scopes, default_new=True)
        norm_subjects = self.normalize_subjects(subjects)
        norm_q = self._normalize_quota_fields(rpm_limit, daily_limit)
        rows = self._load_raw()
        if len(rows) >= 50:
            raise ValueError("接入密钥数量已达上限（50 个），请先吊销不再使用的旧密钥")
        key_id = f"akid-{secrets.token_hex(6)}"
        raw_token = f"ak-{secrets.token_urlsafe(24)}"
        token_sha = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        created_at = now_iso()
        created_by = str(actor or "admin").strip()[:120]
        rec = {
            "id": key_id,
            "name": clean_name,
            "prefix": f"{raw_token[:10]}…",
            "token_sha256": token_sha,
            "scopes": norm_scopes,
            "subjects": norm_subjects,
            "call_count": 0,
            "last_service": "",
            "created_by": created_by,
            "created_at": created_at,
            "last_used_at": "",
            "rpm_limit": norm_q["rpm_limit"],
            "daily_limit": norm_q["daily_limit"],
        }
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO automation_keys"
                    " (key_id, name, prefix, token_sha256, scopes_json, subjects_json,"
                    "  enabled, created_by, created_at, last_used_at, revoked_at)"
                    " VALUES (:id, :name, :pfx, :sha, :sc, :sub, :en, :by, :cat, '', '')"
                ),
                {
                    "id": key_id,
                    "name": clean_name,
                    "pfx": rec["prefix"],
                    "sha": token_sha,
                    "sc": json.dumps(norm_scopes, ensure_ascii=False),
                    "sub": json.dumps(norm_subjects, ensure_ascii=False),
                    "en": True,
                    "by": created_by,
                    "cat": created_at,
                },
            )
        if norm_q["rpm_limit"] or norm_q["daily_limit"]:
            qmap = self._load_quotas_map()
            qmap[key_id] = norm_q
            self._save_quotas_map(created_by, qmap)
        return self._public_view(rec), raw_token

    def update_key(
        self,
        actor: str,
        key_id: str,
        *,
        scopes: list[str] | tuple[str, ...] | None = None,
        subjects: list[str] | tuple[str, ...] | str | None = None,
        name: str | None = None,
        rpm_limit: int | None = None,
        daily_limit: int | None = None,
    ) -> dict | None:
        kid = str(key_id or "").strip()
        if not kid:
            return None
        rows = self._load_raw()
        target = next((r for r in rows if str(r.get("id")) == kid), None)
        if target is None:
            return None
        if scopes is not None:
            target["scopes"] = self.normalize_scopes(scopes, default_new=False)
        if subjects is not None:
            target["subjects"] = self.normalize_subjects(subjects)
        if name is not None:
            clean_name = str(name).strip()
            if not clean_name or len(clean_name) > 80:
                raise ValueError("密钥名称不能为空且不超过 80 个字符")
            target["name"] = clean_name
        qmap = self._load_quotas_map()
        cur_q = dict(qmap.get(kid) or {"rpm_limit": 0, "daily_limit": 0})
        if rpm_limit is not None or daily_limit is not None:
            norm_q = self._normalize_quota_fields(
                rpm_limit if rpm_limit is not None else cur_q.get("rpm_limit", 0),
                daily_limit if daily_limit is not None else cur_q.get("daily_limit", 0),
            )
            qmap[kid] = norm_q
            self._save_quotas_map(actor, qmap)
            cur_q = norm_q
        target["rpm_limit"] = int(cur_q.get("rpm_limit") or 0)
        target["daily_limit"] = int(cur_q.get("daily_limit") or 0)
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE automation_keys SET name = :name, scopes_json = :sc, subjects_json = :sub"
                    " WHERE key_id = :id"
                ),
                {
                    "id": kid,
                    "name": target["name"],
                    "sc": json.dumps(target["scopes"], ensure_ascii=False),
                    "sub": json.dumps(target["subjects"], ensure_ascii=False),
                },
            )
        return self._public_view(target)

    def revoke_key(self, actor: str, key_id: str) -> dict | None:
        kid = str(key_id or "").strip()
        if not kid:
            return None
        rows = self._load_raw()
        removed = next((r for r in rows if str(r.get("id")) == kid), None)
        if removed is None:
            return None
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM automation_keys WHERE key_id = :id"), {"id": kid})
        qmap = self._load_quotas_map()
        if kid in qmap:
            qmap.pop(kid, None)
            self._save_quotas_map(actor, qmap)
        stats = self._runtime_stats()
        with _AK_STATS_LOCK:
            stats.pop(kid, None)
        return self._public_view(removed)

    def check_and_consume_quota(self, key_id: str) -> str | None:
        """检查并消费该密钥的 RPM / 日限额（返回空串表示放行，否则返回超限提示文案）。"""
        import time as _t

        qmap = self._load_quotas_map()
        q = qmap.get(key_id) or {}
        rpm_lim = int(q.get("rpm_limit") or 0)
        day_lim = int(q.get("daily_limit") or 0)
        if rpm_lim <= 0 and day_lim <= 0:
            return None
        stats = self._runtime_stats()
        now_mono = _t.monotonic()
        today = datetime.now(_SHANGHAI_TZ).strftime("%Y-%m-%d")
        with _AK_STATS_LOCK:
            meta = stats.setdefault(
                key_id,
                {"call_count": 0, "last_service": "", "rpm_ts": [], "day_key": "", "day_count": 0},
            )
            ts_list = [t for t in (meta.get("rpm_ts") or []) if now_mono - t < 60.0]
            if rpm_lim > 0 and len(ts_list) >= rpm_lim:
                meta["rpm_ts"] = ts_list
                return f"已触发密钥每分钟限流（{rpm_lim} 次/分），请稍后重试"
            cur_day_count = int(meta.get("day_count") or 0) if meta.get("day_key") == today else 0
            if day_lim > 0 and cur_day_count >= day_lim:
                meta["rpm_ts"] = ts_list
                meta["day_key"] = today
                meta["day_count"] = cur_day_count
                return f"已达到密钥每日调用配额上限（{day_lim} 次/日）"
            if rpm_lim > 0:
                ts_list.append(now_mono)
                meta["rpm_ts"] = ts_list
            if day_lim > 0:
                meta["day_key"] = today
                meta["day_count"] = cur_day_count + 1
        return None

    def verify_and_touch(self, provided_token: str, *, service_id: str = "") -> dict | None:
        tok = str(provided_token or "").strip()
        if not tok or not tok.startswith("ak-"):
            return None
        cand_sha = hashlib.sha256(tok.encode("utf-8")).hexdigest()
        rows = self._load_raw()
        matched: dict | None = None
        for r in rows:
            stored_sha = str(r.get("token_sha256") or "")
            if stored_sha and hmac.compare_digest(cand_sha, stored_sha):
                matched = r
                break
        if matched is None:
            return None
        qmap = self._load_quotas_map()
        q = qmap.get(matched["id"]) or {}
        matched["rpm_limit"] = int(q.get("rpm_limit") or 0)
        matched["daily_limit"] = int(q.get("daily_limit") or 0)
        rate_err = self.check_and_consume_quota(matched["id"])
        if rate_err:
            matched["_rate_limited_reason"] = rate_err
            view = self._public_view(matched)
            view["_rate_limited_reason"] = rate_err
            return view
        now = now_iso()
        matched["last_used_at"] = now
        stats = self._runtime_stats()
        with _AK_STATS_LOCK:
            meta = stats.setdefault(matched["id"], {"call_count": 0, "last_service": ""})
            meta["call_count"] = int(meta.get("call_count") or 0) + 1
            if service_id:
                meta["last_service"] = str(service_id).strip()[:32]
            matched["call_count"] = meta["call_count"]
            matched["last_service"] = meta["last_service"]
        with self.engine.begin() as conn:
            conn.execute(
                text("UPDATE automation_keys SET last_used_at = :lu WHERE key_id = :id"),
                {"lu": now, "id": matched["id"]},
            )
        return self._public_view(matched)



