"""预装规则和操作审计。审计只追加，不提供删除。"""

import json
from datetime import datetime, timezone

from sqlalchemy import text

ACTIONS = {
    "login",
    "logout",
    "account_update",
    "permission_change",
    "plugin_publish",
    "plugin_unpublish",
    "preset_set",
    "preset_remove",
    "instance_start",
    "instance_stop",
    "command",
    "file_write",
    "fetch_url",
    "browser_url",
    "mcp_add",
}

# 实例令牌只能记自己的动作。账号、权限、上下架由 hub 的服务令牌记。
INSTANCE_ACTIONS = {
    "command",
    "file_write",
    "fetch_url",
    "browser_url",
    "mcp_add",
    "instance_start",
    "instance_stop",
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
}

_DENY = {
    "password",
    "passwd",
    "secret",
    "token",
    "cookie",
    "prompt",
    "messages",
    "transcript",
    "form",
    "content",
    "body",
}
_DETAIL_MAX = 500
_PLUGIN_OK = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_@./-")


def casdoor_record(actor: str, action: str, target: str, detail, name: str) -> dict:
    """一条审计变成 Casdoor 记录页能显示的字段。密码和原文不进去。"""
    cleaned = audit_detail(detail or {})
    where = str(target or "").strip()
    return {
        "owner": "built-in",
        "name": name,
        "organization": "dsh",
        "user": str(actor).strip()[:200],
        "method": "POST",
        "requestUri": f"/audit/{where}"[:1000],
        "action": action,
        "object": json.dumps(cleaned, ensure_ascii=False)[:500],
        "isTriggered": False,
    }


def audit_detail(detail) -> dict:
    """只留短的标量。密码、表单和对话原文整段丢掉。"""
    if not isinstance(detail, dict):
        raise ValueError("detail must be object")
    out = {}
    for key, value in detail.items():
        if str(key).lower() in _DENY:
            continue
        if not isinstance(value, (str, int, float, bool)):
            continue
        if isinstance(value, str):
            value = value[:_DETAIL_MAX]
        out[str(key)[:80]] = value
    return out


def preset_matches(profile: dict, rule: dict) -> bool:
    """公司、部门路径、层级、名单同时满足才命中。一项都没写则谁也不命中。"""
    plugin = (rule.get("plugin") or "").strip()
    if not plugin:
        return False
    company = (rule.get("company") or "").strip()
    dept = (rule.get("dept_path") or "").strip()
    level = (rule.get("level") or "").strip()
    names = [n.strip() for n in (rule.get("usernames") or []) if n and str(n).strip()]
    if not company and not dept and not level and not names:
        return False
    if company and (profile.get("company") or "") != company:
        return False
    if dept:
        path = profile.get("dept_path") or ""
        if path != dept and not path.startswith(dept + "/"):
            return False
    if level and (profile.get("level") or "") != level:
        return False
    if names and profile.get("username") not in names:
        return False
    return True


def _group_name(group: str) -> str:
    name = str(group).replace("／", "/").replace("：", ":")
    head, sep, tail = name.partition("/")
    if sep and ":" not in head and "|" not in head:
        return tail
    return name


def plugins_from_casdoor(profile: dict, user_groups: list, rule_groups: list) -> list:
    """预装规则写在 Casdoor 分组名里，管理用 Casdoor 的界面。

    用户自己所在的 plugin|<包名> 直接安装。
    全局分组 rule|<包名>|dept|公司|部门、company|、level|、user| 按一项匹配。
    """
    found = []

    def add(plugin: str) -> None:
        plugin = (plugin or "").strip()
        if plugin and plugin not in found:
            found.append(plugin)

    for group in user_groups or []:
        name = _group_name(group)
        if name.startswith("plugin|"):
            add(name.split("|", 1)[1])
    for group in rule_groups or []:
        parts = _group_name(group).split("|")
        if len(parts) < 4 or parts[0] != "rule":
            continue
        plugin, kind, rest = parts[1], parts[2], "|".join(parts[3:])
        if kind == "dept":
            rule = {"plugin": plugin, "dept_path": rest.replace("|", "/")}
        elif kind == "company":
            rule = {"plugin": plugin, "company": rest}
        elif kind == "level":
            rule = {"plugin": plugin, "level": rest}
        elif kind == "user":
            rule = {"plugin": plugin, "usernames": [rest]}
        else:
            continue
        if preset_matches(profile, rule):
            add(plugin)
    return found


def plugins_for(profile: dict, rules: list) -> list:
    found = []
    for rule in rules:
        if preset_matches(profile, rule):
            name = rule["plugin"].strip()
            if name not in found:
                found.append(name)
    return found


def profile_from_groups(username: str, groups: list) -> dict:
    company = dept = level = ""
    for group in groups or []:
        # Casdoor 原始分组是「组织/名字」。hub 存下来的部门名自己也带斜杠，
        # 只有组织那一段（里面没有冒号）才去掉。
        name = str(group).replace("／", "/").replace("：", ":")
        head, sep, tail = name.partition("/")
        if sep and ":" not in head and "|" not in head:
            name = tail
        if name.startswith("company|"):
            company = name.split("|", 1)[1]
        elif name.startswith("company:"):
            company = name.split(":", 1)[1]
        elif name.startswith("dept|"):
            dept = name.split("|", 1)[1].replace("|", "/")
        elif name.startswith("dept:"):
            dept = name.split(":", 1)[1]
        elif name.startswith("level|"):
            level = name.split("|", 1)[1]
        elif name.startswith("level:"):
            level = name.split(":", 1)[1]
    return {
        "username": username,
        "company": company,
        "dept_path": dept,
        "level": level,
    }


def usernames_from_import(text_value: str) -> list:
    raw = (text_value or "").replace(",", "\n").splitlines()
    names = []
    for item in raw:
        name = item.strip()
        if name and name not in names:
            names.append(name)
    if not names:
        raise ValueError("empty import")
    return names


def access(kind: str, source: str, roles) -> int | None:
    """允许则返回 None，拒绝则返回 403。没有提权这个入口。"""
    roles = set(roles or [])
    admin = "intranet-admin" in roles
    if kind == "read_audit":
        if source == "browser" and (admin or "audit-reader" in roles):
            return None
        return 403
    if kind == "write_preset":
        if source == "browser" and (admin or "preset-admin" in roles):
            return None
        return 403
    if kind == "record_instance":
        return None if source == "instance" else 403
    if kind == "record_service":
        return None if source == "service" else 403
    return 403


def check_plugin_name(name: str) -> str:
    plugin = (name or "").strip()
    if not plugin or len(plugin) > 200 or ".." in plugin:
        raise ValueError("bad plugin")
    if any(ch not in _PLUGIN_OK for ch in plugin):
        raise ValueError("bad plugin")
    return plugin


class AuditLog:
    def __init__(self, engine):
        self.engine = engine

    def ensure(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS action_log ("
                    " id INTEGER PRIMARY KEY,"
                    " at TEXT NOT NULL,"
                    " actor TEXT NOT NULL,"
                    " action TEXT NOT NULL,"
                    " target TEXT NOT NULL,"
                    " detail TEXT NOT NULL)"
                )
            )

    def record(self, actor: str, action: str, target: str, detail) -> None:
        if action not in ACTIONS:
            raise ValueError("unknown action")
        if not actor or not str(actor).strip():
            raise ValueError("actor required")
        payload = json.dumps(audit_detail(detail or {}), ensure_ascii=False)
        now = datetime.now(timezone.utc).isoformat()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO action_log (at, actor, action, target, detail)"
                    " VALUES (:at, :actor, :action, :target, :detail)"
                ),
                {
                    "at": now,
                    "actor": str(actor)[:200],
                    "action": action,
                    "target": str(target or "")[:500],
                    "detail": payload,
                },
            )

    def list(self, limit: int = 200) -> list:
        limit = max(1, min(int(limit), 500))
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, at, actor, action, target, detail"
                    " FROM action_log ORDER BY id ASC LIMIT :n"
                ),
                {"n": limit},
            ).all()
        return [
            {
                "id": r.id,
                "at": r.at,
                "actor": r.actor,
                "action": r.action,
                "target": r.target,
                "detail": json.loads(r.detail),
            }
            for r in rows
        ]


class PresetStore:
    def __init__(self, engine):
        self.engine = engine

    def ensure(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS plugin_presets ("
                    " id INTEGER PRIMARY KEY,"
                    " plugin TEXT NOT NULL,"
                    " company TEXT NOT NULL DEFAULT '',"
                    " dept_path TEXT NOT NULL DEFAULT '',"
                    " level TEXT NOT NULL DEFAULT '',"
                    " usernames TEXT NOT NULL DEFAULT '[]',"
                    " created_by TEXT NOT NULL,"
                    " created_at TEXT NOT NULL)"
                )
            )

    def add(self, actor: str, plugin: str, company="", dept_path="", level="", usernames=None) -> dict:
        plugin = check_plugin_name(plugin)
        company = (company or "").strip()
        dept_path = (dept_path or "").strip()
        level = (level or "").strip()
        names = []
        for name in usernames or []:
            item = str(name).strip()
            if item and item not in names:
                names.append(item)
        if len(company) > 200 or len(dept_path) > 500 or len(level) > 80:
            raise ValueError("field too long")
        if not company and not dept_path and not level and not names:
            raise ValueError("empty rule")
        now = datetime.now(timezone.utc).isoformat()
        with self.engine.begin() as conn:
            row_id = conn.execute(
                text(
                    "INSERT INTO plugin_presets"
                    " (plugin, company, dept_path, level, usernames, created_by, created_at)"
                    " VALUES (:plugin, :company, :dept, :level, :names, :by, :at)"
                    " RETURNING id"
                ),
                {
                    "plugin": plugin,
                    "company": company,
                    "dept": dept_path,
                    "level": level,
                    "names": json.dumps(names, ensure_ascii=False),
                    "by": actor,
                    "at": now,
                },
            ).scalar()
        return self.get(row_id)

    def get(self, row_id: int) -> dict | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT id, plugin, company, dept_path, level, usernames,"
                    " created_by, created_at FROM plugin_presets WHERE id = :id"
                ),
                {"id": row_id},
            ).first()
        return _preset_row(row) if row else None

    def list(self) -> list:
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, plugin, company, dept_path, level, usernames,"
                    " created_by, created_at FROM plugin_presets ORDER BY id ASC"
                )
            ).all()
        return [_preset_row(r) for r in rows]

    def remove(self, row_id: int) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(
                text("DELETE FROM plugin_presets WHERE id = :id"),
                {"id": row_id},
            )
        return result.rowcount == 1

    def plugins_for_profile(self, profile: dict) -> list:
        return plugins_for(profile, self.list())


def _preset_row(row) -> dict:
    return {
        "id": row.id,
        "plugin": row.plugin,
        "company": row.company,
        "dept_path": row.dept_path,
        "level": row.level,
        "usernames": json.loads(row.usernames),
        "created_by": row.created_by,
        "created_at": row.created_at,
    }
