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


def plugins_from_groups(profile: dict, user_groups: list, rule_groups: list) -> list:
    """预装规则写在 IdP 分组名里，管理用 IdP 自己的界面。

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


class IdpSyncStore:
    """IdP 同步数据的落地表：组织树、用户归属、业务角色。

    ISC 之类的外部 IdP 把组织/角色同步进来（不管走的是 SOAP 推送
    还是 REST 拉取，都在边缘翻成 /api/idp/sync 的规范化 JSON），
    然后这里以「组名」的形式吐回给平台——dept|、company|、level|、
    plugin| 的组名契约不变，预装解析 profile_from_groups 零改动。
    """

    def __init__(self, engine):
        self.engine = engine

    def ensure(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS idp_orgs ("
                " org_id TEXT PRIMARY KEY,"
                " name TEXT NOT NULL,"
                " parent_id TEXT NOT NULL DEFAULT '',"
                " nature TEXT NOT NULL DEFAULT '')"
            ))
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS idp_users ("
                " username TEXT PRIMARY KEY,"
                " display TEXT NOT NULL DEFAULT '',"
                " org_id TEXT NOT NULL DEFAULT '',"
                " enabled INTEGER NOT NULL DEFAULT 1)"
            ))
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS idp_user_plugins ("
                " username TEXT NOT NULL,"
                " plugin TEXT NOT NULL)"
            ))
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS idp_user_roles ("
                " username TEXT NOT NULL,"
                " role TEXT NOT NULL)"
            ))

    def replace_all(self, orgs=None, users=None, user_plugins=None,
                    user_roles=None) -> dict:
        """全量替换（同步以全量为准；增量删除由 IdP 侧给 IS_DELETED，
        边缘翻译时已经展开成"还在的人/组织"）。"""
        orgs = orgs or []
        users = users or []
        user_plugins = user_plugins or []
        user_roles = user_roles or []
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM idp_orgs"))
            conn.execute(text("DELETE FROM idp_users"))
            conn.execute(text("DELETE FROM idp_user_plugins"))
            conn.execute(text("DELETE FROM idp_user_roles"))
            for o in orgs:
                conn.execute(text(
                    "INSERT INTO idp_orgs (org_id, name, parent_id, nature)"
                    " VALUES (:i, :n, :p, :t)"
                ), {
                    "i": str(o.get("id") or "")[:100],
                    "n": str(o.get("name") or "")[:200],
                    "p": str(o.get("parent_id") or "")[:100],
                    "t": str(o.get("nature") or "")[:80],
                })
            for u in users:
                conn.execute(text(
                    "INSERT INTO idp_users (username, display, org_id, enabled)"
                    " VALUES (:u, :d, :o, :e)"
                ), {
                    "u": str(u.get("username") or "")[:200],
                    "d": str(u.get("display") or "")[:200],
                    "o": str(u.get("org_id") or "")[:100],
                    "e": 1 if u.get("enabled", True) else 0,
                })
            for r in user_plugins:
                conn.execute(text(
                    "INSERT INTO idp_user_plugins (username, plugin)"
                    " VALUES (:u, :p)"
                ), {
                    "u": str(r.get("username") or "")[:200],
                    "p": str(r.get("plugin") or "")[:200],
                })
            for r in user_roles:
                conn.execute(text(
                    "INSERT INTO idp_user_roles (username, role)"
                    " VALUES (:u, :r)"
                ), {
                    "u": str(r.get("username") or "")[:200],
                    "r": str(r.get("role") or "")[:200],
                })
        return {"orgs": len(orgs), "users": len(users),
                "user_plugins": len(user_plugins),
                "user_roles": len(user_roles)}

    def _org_path(self, conn, org_id: str) -> list:
        """从叶子组织沿 parent_id 走到根，返回自顶向下的名字路径。"""
        names = []
        seen = set()
        cur = org_id
        while cur and cur not in seen:
            seen.add(cur)
            row = conn.execute(
                text("SELECT name, parent_id FROM idp_orgs WHERE org_id=:i"),
                {"i": cur},
            ).first()
            if not row:
                names.append(str(cur))
                break
            names.append(row.name)
            cur = row.parent_id
        names.reverse()
        return names

    def groups_of(self, username: str) -> list:
        """同步数据翻译成组名契约：company|根、dept|路径、level|性质、plugin|包。"""
        groups = []
        with self.engine.connect() as conn:
            user = conn.execute(
                text("SELECT org_id FROM idp_users WHERE username=:u AND enabled=1"),
                {"u": username},
            ).first()
            if user and user.org_id:
                path = self._org_path(conn, user.org_id)
                if path:
                    groups.append("company|" + path[0])
                    if len(path) > 1:
                        groups.append("dept|" + "|".join(path))
                nature = conn.execute(
                    text("SELECT nature FROM idp_orgs WHERE org_id=:i"),
                    {"i": user.org_id},
                ).first()
                if nature and nature.nature:
                    groups.append("level|" + nature.nature)
            for row in conn.execute(
                text("SELECT plugin FROM idp_user_plugins WHERE username=:u"),
                {"u": username},
            ):
                groups.append("plugin|" + row.plugin)
            for row in conn.execute(
                text("SELECT role FROM idp_user_roles WHERE username=:u"),
                {"u": username},
            ):
                groups.append("role|" + row.role)
        return groups
