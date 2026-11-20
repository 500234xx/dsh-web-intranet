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


# 平台自己维护的「用户名 → 内部角色」分配。身份归 IdP 管
# （人是谁、在哪个部门），授权归我们管（在 DSH 里能干什么）——
# ISC 不会替 DSH 建角色，这张表就是授权的唯一落点。
INTERNAL_ROLES = ("platform-admin", "presets", "audit-reader",
                  "plugin-publisher")


class RoleStore:
    """内部角色分配。组名即角色名，直接吐进 groups_of 契约，
    hub 的 load_roles 照旧绑定成 intranet-admin 等角色。"""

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
    level|）+ 业务角色名透传成组名（ISC 名与内部名相同时零
    映射自动接上；不一致时 DSH_ISC_ROLE_MAP 补对照），
    预装链路零改动。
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
        """应用一批 ISC 同步记录。op 必须是手册里的操作名。"""
        if op not in self.OPS:
            raise ValueError(f"未知同步操作: {op}")
        if isinstance(records, dict):
            records = [records]
        records = [r for r in (records or []) if isinstance(r, dict)]
        with self.engine.begin() as conn:
            n = getattr(self, self.OPS[op])(conn, records)
        return {op: n}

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

    def groups_of(self, login_name: str, role_map=None) -> list:
        """ISC 落地数据翻译成组名契约。

        - company|根组织名、dept|组织路径（沿用 Casdoor 时代契约）
        - level|岗位名（ISC UserType.POSITION_NAME，ISC 没有"层级"
          维度，岗位是最接近的语义字段）
        - 业务角色 → 原名原样透传为组名（ISC 角色若直接用内部名
          建，零映射自动接上）；role_map（DSH_ISC_ROLE_MAP）
          只在 ISC 名与内部名不一致时追加映射名
        """
        role_map = role_map or {}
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
            # 业务角色：直挂的 + 经组织角色间接挂的，都翻成 bizrole 名
            names = [
                r.bizrole_name for r in conn.execute(text(
                    "SELECT DISTINCT r.bizrole_name"
                    " FROM isc_user_bizroles ub"
                    " JOIN isc_bizroles r ON r.bizrole_id=ub.bizrole_id"
                    "   AND r.is_deleted=0"
                    " WHERE ub.user_id=:u"
                ), {"u": user.user_id})
            ]
            names += [
                r.bizrole_name for r in conn.execute(text(
                    "SELECT DISTINCT r.bizrole_name"
                    " FROM isc_user_bizorgroles uo"
                    " JOIN isc_bizorgroles o"
                    "   ON o.bizorgrole_id=uo.bizorgrole_id"
                    "   AND o.is_deleted=0"
                    " JOIN isc_bizroles r ON r.bizrole_id=o.bizrole_id"
                    "   AND r.is_deleted=0"
                    " WHERE uo.user_id=:u"
                ), {"u": user.user_id})
            ]
            for name in dict.fromkeys(names):
                groups.append(name)
                mapped = role_map.get(name)
                if mapped:
                    groups.append(mapped)
        return groups
