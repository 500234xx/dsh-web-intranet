"""预装规则和操作审计。审计只追加，不提供删除。"""

import json
import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone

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
    "config_change",
    "service_register",
    "service_revoke",
    "task_set",
    "task_revoke",
    "agent_run",
    "webhook_fire",
    "model_tier",
    "ops_recycle",
    "market_install",
    "market_remove",
    "isc_syncUser",
    "isc_syncBizOrganization",
    "isc_syncBizRole",
    "isc_syncBizRoleGroup",
    "isc_syncBizOrgRole",
    "isc_syncBizRoleOfUser",
    "isc_syncBizOrgRoleOfUser",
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
        # hub 存下来的组名可能带「组织/名字」前缀，部门名自己也带斜杠，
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
    admin = "platform-admin" in roles
    if kind in ("read_audit", "write_preset"):
        # 角色只有一档：platform-admin 拥有全部管理权限
        return None if (source == "browser" and admin) else 403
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
                    " FROM action_log ORDER BY id DESC LIMIT :n"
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


# 平台自己维护的「用户名 → 内部角色」分配。身份归 IdP 管
# （人是谁、在哪个部门），授权归我们管（在 DSH 里能干什么）——
# ISC 不会替 DSH 建角色，这张表就是授权的唯一落点。
INTERNAL_ROLES = ("platform-admin",)


# 配置中心：原来写死在实例构建期补丁里的东西改成库表 + /ops 可改。
# key → (默认值, 说明)。实例启动时经 /api/config 整体拉取。
CONFIG_KEYS = {
    "product_name": ("DSH", "产品名：实例界面标题"),
    "welcome_notice_version": (
        "2026-09-28.1",
        "欢迎公告版本号：置成已读版本即抑制首次启动弹窗",
    ),
    "default_model": ("", "新会话默认模型 id，空 = 模型清单第一个"),
    "login_notice": ("", "登录与启动等待页显示的公告文字，空 = 不显示"),
    "model_tiers": (
        "{}",
        "模型档位映射 JSON：{档位id: 池模型id}，运营后台改完经网关热更新",
    ),
}


class ConfigStore:
    def __init__(self, engine):
        self.engine = engine

    def ensure(self) -> None:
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

    def get_all(self) -> dict:
        conf = {k: v for k, (v, _d) in CONFIG_KEYS.items()}
        with self.engine.connect() as conn:
            for r in conn.execute(text(
                "SELECT key, value FROM platform_config"
            )):
                if r.key in conf:
                    conf[r.key] = r.value
        return conf

    def set(self, actor: str, key: str, value) -> str:
        if key not in CONFIG_KEYS:
            raise ValueError(f"未知配置项: {key}")
        value = str(value or "")
        if len(value) > 2000:
            raise ValueError("value too long")
        now = datetime.now(timezone.utc).isoformat()
        with self.engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO platform_config (key, value, updated_by, updated_at)"
                " VALUES (:k, :v, :by, :at)"
                " ON CONFLICT (key) DO UPDATE SET"
                " value=EXCLUDED.value, updated_by=EXCLUDED.updated_by,"
                " updated_at=EXCLUDED.updated_at"
            ), {"k": key, "v": value, "by": actor, "at": now})
        return value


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

    def list(self) -> list:
        with self.engine.connect() as conn:
            return [
                {"username": r.username, "role": r.role}
                for r in conn.execute(text(
                    "SELECT username, role FROM platform_user_roles"
                    " ORDER BY username, role"
                ))
            ]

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

    def revoke(self, username: str, role: str) -> bool:
        with self.engine.begin() as conn:
            n = conn.execute(text(
                "DELETE FROM platform_user_roles"
                " WHERE username=:u AND role=:r"
            ), {"u": str(username).strip(), "r": role}).rowcount
        return bool(n)

    def roles_of(self, username: str) -> list:
        with self.engine.connect() as conn:
            return [
                r.role for r in conn.execute(text(
                    "SELECT role FROM platform_user_roles"
                    " WHERE username=:u"
                ), {"u": username})
            ]


class IscSyncStore:
    """ISC 统一权限推送数据的落地表：实体和字段与手册 WSDL 一一对应。

    不自造格式——ISC 推什么就落什么：
    - 每张表对应一个 sync* 操作的实体（字段名小写化 + raw JSONB
      存原始报文，一分不丢）
    - IS_DELETED=1 标记删除不抹行（保留 UPDATE_DATE 可比对）
    - UPDATE_DATE 比库里的旧则丢弃（幂等，重发乱序都安全）
    - syncBizRoleOfUser / syncBizOrgRoleOfUser 是"按用户全量"语义：
      来一批就替换该用户的那部分

    读侧 groups_of 把落地数据翻译成组名契约（company|/dept|/
    level|），预装链路零改动。授权不走这条：内部角色是平台
    自己的 platform_user_roles。
    """

    # ISC webservices 操作名 → 本 store 的处理方法名
    OPS = {
        "syncUser": "_sync_user",
        "syncBizOrganization": "_sync_bizorg",
        "syncBizRole": "_sync_bizrole",
        "syncBizRoleGroup": "_sync_bizrolegroup",
        "syncBizOrgRole": "_sync_bizorgrole",
        "syncBizRoleOfUser": "_sync_bizrole_of_user",
        "syncBizOrgRoleOfUser": "_sync_bizorgrole_of_user",
    }

    def __init__(self, engine):
        self.engine = engine

    @staticmethod
    def _s(v, n=200):
        return str(v or "").strip()[:n]

    @staticmethod
    def _deleted(rec: dict) -> bool:
        return str(rec.get("IS_DELETED") or "") == "1"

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
        调用方拿去踢会话。"""
        if op not in self.OPS:
            raise ValueError(f"未知同步操作: {op}")
        if isinstance(records, dict):
            records = [records]
        records = [r for r in (records or []) if isinstance(r, dict)]
        self._deleted_logins = []
        with self.engine.begin() as conn:
            n = getattr(self, self.OPS[op])(conn, records)
        result = {op: n}
        if self._deleted_logins:
            result["deleted"] = self._deleted_logins
        return result

    # ---- 各 sync 操作：字段名照搬 WSDL ----

    def _sync_user(self, conn, records) -> int:
        n = 0
        for r in records:
            uid = self._s(r.get("USER_ID"), 100)
            if not uid:
                continue
            ud = self._s(r.get("UPDATE_DATE"), 40)
            if self._stale(conn, "isc_users", "user_id", uid, ud):
                continue
            conn.execute(
                text("DELETE FROM isc_users WHERE user_id=:u"), {"u": uid}
            )
            if self._deleted(r):
                login = self._s(r.get("LOGIN_NAME"), 200)
                if login:
                    self._deleted_logins.append(login)
            conn.execute(text(
                "INSERT INTO isc_users (user_id, login_name, real_name,"
                " user_status, bizorg_id, position_name,"
                " is_deleted, update_date, raw)"
                " VALUES (:a,:b,:c,:d,:e,:f,:g,:h,:i)"
            ), {
                "a": uid,
                "b": self._s(r.get("LOGIN_NAME"), 200),
                "c": self._s(r.get("REAL_NAME"), 200),
                "d": self._s(r.get("USER_STATUS"), 40),
                "e": self._s(r.get("BIZORG_ID"), 100),
                "f": self._s(r.get("POSITION_NAME"), 200),
                "g": 1 if self._deleted(r) else 0,
                "h": ud,
                "i": json.dumps(r, ensure_ascii=False),
            })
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
            conn.execute(text(
                "INSERT INTO isc_bizorgs (bizorg_id, bizorg_name,"
                " parent_bizorg_id, bizorg_type,"
                " is_deleted, update_date, raw)"
                " VALUES (:a,:b,:c,:d,:e,:f,:g)"
            ), {
                "a": oid,
                "b": self._s(r.get("BIZORG_NAME"), 200),
                "c": self._s(r.get("PARENT_BIZORG_ID"), 100),
                "d": self._s(r.get("BIZORG_TYPE"), 80),
                "e": 1 if self._deleted(r) else 0,
                "f": ud,
                "g": json.dumps(r, ensure_ascii=False),
            })
            n += 1
        return n

    def _sync_bizrole(self, conn, records) -> int:
        n = 0
        for r in records:
            rid = self._s(r.get("BIZROLE_ID"), 100)
            if not rid:
                continue
            ud = self._s(r.get("UPDATE_DATE"), 40)
            if self._stale(conn, "isc_bizroles", "bizrole_id", rid, ud):
                continue
            conn.execute(
                text("DELETE FROM isc_bizroles WHERE bizrole_id=:r"),
                {"r": rid},
            )
            conn.execute(text(
                "INSERT INTO isc_bizroles (bizrole_id, bizrole_name,"
                " bizrolegroup_id, is_deleted, update_date, raw)"
                " VALUES (:a,:b,:c,:d,:e,:f)"
            ), {
                "a": rid,
                "b": self._s(r.get("BIZROLE_NAME"), 200),
                "c": self._s(r.get("BIZROLEGROUP_ID"), 100),
                "d": 1 if self._deleted(r) else 0,
                "e": ud,
                "f": json.dumps(r, ensure_ascii=False),
            })
            n += 1
        return n

    def _sync_bizrolegroup(self, conn, records) -> int:
        n = 0
        for r in records:
            gid = self._s(r.get("BIZROLEGROUP_ID"), 100)
            if not gid:
                continue
            conn.execute(
                text("DELETE FROM isc_bizrolegroups"
                     " WHERE bizrolegroup_id=:g"),
                {"g": gid},
            )
            conn.execute(text(
                "INSERT INTO isc_bizrolegroups (bizrolegroup_id,"
                " bizrolegroup_name, is_deleted, update_date, raw)"
                " VALUES (:a,:b,:c,:d,:e)"
            ), {
                "a": gid,
                "b": self._s(r.get("BIZROLEGROUP_NAME"), 200),
                "c": 1 if self._deleted(r) else 0,
                "d": self._s(r.get("UPDATE_DATE"), 40),
                "e": json.dumps(r, ensure_ascii=False),
            })
            n += 1
        return n

    def _sync_bizorgrole(self, conn, records) -> int:
        n = 0
        for r in records:
            rid = self._s(r.get("BIZORGROLE_ID"), 100)
            if not rid:
                continue
            ud = self._s(r.get("UPDATE_DATE"), 40)
            if self._stale(conn, "isc_bizorgroles", "bizorgrole_id", rid, ud):
                continue
            conn.execute(
                text("DELETE FROM isc_bizorgroles WHERE bizorgrole_id=:r"),
                {"r": rid},
            )
            conn.execute(text(
                "INSERT INTO isc_bizorgroles (bizorgrole_id,"
                " bizorgrole_name, bizrole_id, bizorg_id,"
                " is_deleted, update_date, raw)"
                " VALUES (:a,:b,:c,:d,:e,:f,:g)"
            ), {
                "a": rid,
                "b": self._s(r.get("BIZORGROLE_NAME"), 200),
                "c": self._s(r.get("BIZROLE_ID"), 100),
                "d": self._s(r.get("BIZORG_ID"), 100),
                "e": 1 if self._deleted(r) else 0,
                "f": ud,
                "g": json.dumps(r, ensure_ascii=False),
            })
            n += 1
        return n

    def _sync_bizrole_of_user(self, conn, records) -> int:
        """{USER_ID, BIZROLE_ID} 授权对。按用户全量语义：先清该用户再插。"""
        by_user = {}
        for r in records:
            uid = self._s(r.get("USER_ID"), 100)
            rid = self._s(r.get("BIZROLE_ID"), 100)
            if uid:
                by_user.setdefault(uid, set()).add(rid)
        for uid, rids in by_user.items():
            conn.execute(
                text("DELETE FROM isc_user_bizroles WHERE user_id=:u"),
                {"u": uid},
            )
            for rid in sorted(rids):
                conn.execute(text(
                    "INSERT INTO isc_user_bizroles (user_id, bizrole_id)"
                    " VALUES (:u,:r)"
                ), {"u": uid, "r": rid})
        return sum(len(v) for v in by_user.values())

    def _sync_bizorgrole_of_user(self, conn, records) -> int:
        """{USER_ID, OrgRoleOfUserList:[{BIZORGROLE_ID,BIZORG_ID}]}。
        按用户全量：先清该用户再插。"""
        n = 0
        for r in records:
            uid = self._s(r.get("USER_ID"), 100)
            if not uid:
                continue
            conn.execute(
                text("DELETE FROM isc_user_bizorgroles WHERE user_id=:u"),
                {"u": uid},
            )
            for item in r.get("OrgRoleOfUserList") or []:
                rid = self._s(item.get("BIZORGROLE_ID"), 100)
                if not rid:
                    continue
                conn.execute(text(
                    "INSERT INTO isc_user_bizorgroles"
                    " (user_id, bizorgrole_id, bizorg_id)"
                    " VALUES (:u,:r,:o)"
                ), {
                    "u": uid,
                    "r": rid,
                    "o": self._s(item.get("BIZORG_ID"), 100),
                })
                n += 1
        return n

    # ---- 读侧：落地数据 → 组名契约 ----

    def _org_path(self, conn, bizorg_id: str) -> list:
        """从用户所属组织沿 PARENT_BIZORG_ID 走到根，自顶向下名字路径。"""
        names = []
        seen = set()
        cur = bizorg_id
        while cur and cur not in seen:
            seen.add(cur)
            row = conn.execute(
                text("SELECT bizorg_name, parent_bizorg_id, is_deleted"
                     " FROM isc_bizorgs WHERE bizorg_id=:i"),
                {"i": cur},
            ).first()
            if not row:
                break
            names.append(row.bizorg_name)
            cur = "" if row.is_deleted else row.parent_bizorg_id
        names.reverse()
        return names

    def groups_of(self, login_name: str) -> list:
        """ISC 落地数据翻译成组名契约。

        只出身份/组织信息——company|根组织名、dept|组织路径、
        level|岗位名（POSITION_NAME）。授权不在 ISC 那边：
        "谁在 DSH 里是什么角色"是平台自己的 platform_user_roles。
        """
        groups = []
        with self.engine.connect() as conn:
            user = conn.execute(
                text("SELECT user_id, bizorg_id, position_name"
                     " FROM isc_users"
                     " WHERE login_name=:u AND is_deleted=0"),
                {"u": login_name},
            ).first()
            if not user:
                return groups
            if user.bizorg_id:
                path = self._org_path(conn, user.bizorg_id)
                if path:
                    groups.append("company|" + path[0])
                    if len(path) > 1:
                        groups.append("dept|" + "|".join(path))
            if user.position_name:
                groups.append("level|" + user.position_name)
        return groups


# ---- 服务接入注册 ----
# 场景服务（supervision 这类）原来手工接：hub services 写死 +
# 共享 env 令牌 + 实例 iptables 硬编码。这张表是接入的唯一登记处：
# 注册即发令牌，hub 启动时拉注册表构建 services/scopes，实例
# 启动时拉名单放行 internal。令牌明文存库——hub 需要它配置
# api_token 校验，与 .env 同等级；内网库、不出本机。
_SERVICE_NAME_OK = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}$")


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
                " token TEXT NOT NULL,"
                " created_by TEXT NOT NULL DEFAULT '',"
                " created_at TEXT NOT NULL DEFAULT '')"
            ))

    def seed(self, name: str, url: str, token: str,
             healthz: str = "/healthz") -> None:
        """内置服务的静态令牌搬进注册表（有同名行就不动）。"""
        if not name or not url or not token:
            return
        with self.engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO platform_services"
                " (name, url, healthz, token, created_by, created_at)"
                " SELECT :n, :u, :h, :t, 'seed', :at WHERE NOT EXISTS"
                " (SELECT 1 FROM platform_services WHERE name=:n)"
            ), {
                "n": name, "u": url, "h": healthz, "t": token,
                "at": datetime.now(timezone.utc).isoformat(),
            })

    def list(self, with_token: bool = False) -> list:
        cols = ("name, url, healthz, token, created_by, created_at"
                if with_token else
                "name, url, healthz, created_by, created_at")
        with self.engine.connect() as conn:
            rows = conn.execute(text(
                f"SELECT {cols} FROM platform_services ORDER BY name"
            )).all()
        out = []
        for r in rows:
            item = {
                "name": r.name, "url": r.url, "healthz": r.healthz,
                "created_by": r.created_by, "created_at": r.created_at,
            }
            if with_token:
                item["token"] = r.token
            out.append(item)
        return out

    def get(self, name: str) -> dict | None:
        with self.engine.connect() as conn:
            r = conn.execute(text(
                "SELECT name, url, healthz, token"
                " FROM platform_services WHERE name=:n"
            ), {"n": name}).first()
        if not r:
            return None
        return {
            "name": r.name, "url": r.url, "healthz": r.healthz,
            "token": r.token,
        }

    def register(self, actor: str, name: str, url: str,
                 healthz: str = "/healthz") -> dict:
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
                " (name, url, healthz, token, created_by, created_at)"
                " VALUES (:n, :u, :h, :t, :by, :at)"
            ), {
                "n": name, "u": url, "h": healthz, "t": token,
                "by": actor,
                "at": datetime.now(timezone.utc).isoformat(),
            })
        return self.get(name)

    def revoke(self, name: str) -> bool:
        with self.engine.begin() as conn:
            n = conn.execute(text(
                "DELETE FROM platform_services WHERE name=:n"
            ), {"n": name}).rowcount
        return bool(n)


# ---- agent 任务调度：定时任务 + webhook 触发，共用跑记 ----
# 借鉴社区多租户方案（dsh-admin）：任务落库，平台调度器按需拉实例、
# 经 hub guardian 在实例里跑 headless dsh。webhook 是"触发即跑"的
# 一次性任务，令牌只创建时给一次，库里存 SHA-256。


class TaskStore:
    def __init__(self, engine):
        self.engine = engine

    def ensure(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS agent_tasks ("
                " id INTEGER PRIMARY KEY,"
                " username TEXT NOT NULL,"
                " kind TEXT NOT NULL,"          # interval|daily|once
                " spec TEXT NOT NULL DEFAULT '',"  # interval:分钟数 daily:HH:MM
                " prompt TEXT NOT NULL,"
                " enabled INTEGER NOT NULL DEFAULT 1,"
                " next_run_at TEXT NOT NULL,"
                " last_run_at TEXT NOT NULL DEFAULT '',"
                " created_by TEXT NOT NULL DEFAULT '',"
                " created_at TEXT NOT NULL DEFAULT '')"))
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS agent_task_runs ("
                " id INTEGER PRIMARY KEY,"
                " task_id INTEGER NOT NULL DEFAULT 0,"
                " username TEXT NOT NULL,"
                " started_at TEXT NOT NULL,"
                " finished_at TEXT NOT NULL DEFAULT '',"
                " status TEXT NOT NULL DEFAULT '',"
                " output_tail TEXT NOT NULL DEFAULT '')"))
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS webhook_hooks ("
                " id INTEGER PRIMARY KEY,"
                " name TEXT NOT NULL,"
                " username TEXT NOT NULL,"
                " token_hash TEXT NOT NULL UNIQUE,"
                " prompt TEXT NOT NULL,"
                " created_by TEXT NOT NULL DEFAULT '',"
                " created_at TEXT NOT NULL DEFAULT '')"))

    @staticmethod
    def next_run(kind: str, spec: str, now: datetime) -> str:
        if kind == "interval":
            mins = max(1, int(spec or 60))
            return (now + timedelta(minutes=mins)).isoformat()
        if kind == "daily":
            hh, mm = (spec or "09:00").split(":")[:2]
            nxt = now.replace(hour=int(hh), minute=int(mm),
                              second=0, microsecond=0)
            if nxt <= now:
                nxt += timedelta(days=1)
            return nxt.isoformat()
        return now.isoformat()  # once：立即

    def create(self, actor: str, username: str, kind: str, spec: str,
               prompt: str, enabled: bool = True) -> dict:
        if kind not in ("interval", "daily", "once"):
            raise ValueError("bad kind")
        if not username or not prompt:
            raise ValueError("username/prompt required")
        if kind != "once":
            self.next_run(kind, spec, datetime.now(timezone.utc))  # 校验 spec
        now = datetime.now(timezone.utc)
        with self.engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO agent_tasks (username, kind, spec, prompt,"
                " enabled, next_run_at, created_by, created_at)"
                " VALUES (:u,:k,:sp,:p,:e,:n,:by,:at)"),
                {"u": username, "k": kind, "sp": spec, "p": prompt,
                 "e": 1 if enabled else 0,
                 "n": self.next_run(kind, spec, now), "by": actor,
                 "at": now.isoformat()})
            row = conn.execute(text(
                "SELECT * FROM agent_tasks ORDER BY id DESC LIMIT 1")).first()
        return dict(row._mapping)

    def list(self, username: str = "") -> list:
        q = "SELECT * FROM agent_tasks"
        args = {}
        if username:
            q += " WHERE username=:u"
            args["u"] = username
        with self.engine.connect() as conn:
            return [dict(r._mapping) for r in
                    conn.execute(text(q + " ORDER BY id DESC"), args).all()]

    def due(self, now_iso: str) -> list:
        with self.engine.connect() as conn:
            return [dict(r._mapping) for r in conn.execute(text(
                "SELECT * FROM agent_tasks WHERE enabled=1"
                " AND next_run_at<=:n ORDER BY next_run_at"),
                {"n": now_iso}).all()]

    def disable(self, task_id: int) -> bool:
        with self.engine.begin() as conn:
            return bool(conn.execute(text(
                "UPDATE agent_tasks SET enabled=0 WHERE id=:i"),
                {"i": task_id}).rowcount)

    def after_run(self, task: dict, status: str, output: str,
                  started: str) -> None:
        now = datetime.now(timezone.utc)
        nxt = (self.next_run(task["kind"], task["spec"], now)
               if task["kind"] != "once" else "")
        with self.engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO agent_task_runs (task_id, username, started_at,"
                " finished_at, status, output_tail)"
                " VALUES (:t,:u,:s,:f,:st,:o)"),
                {"t": task["id"], "u": task["username"], "s": started,
                 "f": now.isoformat(), "st": status, "o": (output or "")[-2000:]})
            if task["kind"] == "once":
                conn.execute(text(
                    "UPDATE agent_tasks SET enabled=0, last_run_at=:n"
                    " WHERE id=:i"), {"n": now.isoformat(), "i": task["id"]})
            else:
                conn.execute(text(
                    "UPDATE agent_tasks SET last_run_at=:n, next_run_at=:x"
                    " WHERE id=:i"),
                    {"n": now.isoformat(), "x": nxt, "i": task["id"]})

    def recent_runs(self, limit: int = 50) -> list:
        with self.engine.connect() as conn:
            return [dict(r._mapping) for r in conn.execute(text(
                "SELECT * FROM agent_task_runs ORDER BY id DESC"
                " LIMIT :n"), {"n": limit}).all()]

    # --- webhook ---
    def create_hook(self, actor: str, name: str, username: str,
                    prompt: str) -> dict:
        token = "dsh-hook-" + secrets.token_hex(24)
        now = datetime.now(timezone.utc).isoformat()
        with self.engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO webhook_hooks (name, username, token_hash,"
                " prompt, created_by, created_at)"
                " VALUES (:n,:u,:h,:p,:by,:at)"),
                {"n": name, "u": username,
                 "h": hashlib.sha256(token.encode()).hexdigest(),
                 "p": prompt, "by": actor, "at": now})
        return {"name": name, "username": username, "token": token}

    def hook_by_token(self, token: str) -> dict | None:
        with self.engine.connect() as conn:
            r = conn.execute(text(
                "SELECT * FROM webhook_hooks WHERE token_hash=:h"),
                {"h": hashlib.sha256(token.encode()).hexdigest()}).first()
        return dict(r._mapping) if r else None

    def list_hooks(self) -> list:
        with self.engine.connect() as conn:
            return [dict(r._mapping) for r in conn.execute(text(
                "SELECT id, name, username, created_by, created_at"
                " FROM webhook_hooks ORDER BY id")).all()]

class MarketInstallStore:
    """统一市场里"非插件类"项目的安装记录。

    插件/套件走实例内 pluginManager.installBundle 本地安装，不在这里记；
    skill/mcp 需要实例启动时由 dsh-web-market 按这张表履约
    （技能解包到 $DSH_HOME/skills、MCP 注册进 mcpManager）。"""
    KINDS = ("skill", "mcp")

    def __init__(self, engine):
        self.engine = engine

    def ensure(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS market_installs ("
                " id INTEGER PRIMARY KEY,"
                " username TEXT NOT NULL,"
                " kind TEXT NOT NULL,"            # skill|mcp
                " item TEXT NOT NULL,"            # 索引里的包名
                " spec TEXT NOT NULL DEFAULT '',"  # 安装规格 json
                " created_by TEXT NOT NULL DEFAULT '',"
                " created_at TEXT NOT NULL DEFAULT '',"
                " UNIQUE(username, kind, item))"))

    def list_for(self, username: str) -> list:
        with self.engine.connect() as conn:
            return [dict(r._mapping) for r in conn.execute(text(
                "SELECT kind, item, spec, created_by, created_at"
                " FROM market_installs WHERE username=:u ORDER BY id"),
                {"u": username}).all()]

    def install(self, actor: str, username: str, kind: str,
                item: str, spec: dict) -> None:
        if kind not in self.KINDS:
            raise ValueError("bad kind")
        now = datetime.now(timezone.utc).isoformat()
        with self.engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO market_installs (username, kind, item, spec,"
                " created_by, created_at) VALUES (:u,:k,:i,:s,:by,:at)"
                " ON CONFLICT(username, kind, item)"
                " DO UPDATE SET spec=:s, created_by=:by, created_at=:at"),
                {"u": username, "k": kind, "i": item,
                 "s": json.dumps(spec or {}, ensure_ascii=False),
                 "by": actor, "at": now})

    def remove(self, username: str, kind: str, item: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(text(
                "DELETE FROM market_installs WHERE username=:u"
                " AND kind=:k AND item=:i"),
                {"u": username, "k": kind, "i": item})
