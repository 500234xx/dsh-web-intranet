"""平台 2.0 纵深安全、出站白名单、个人 AES-256-GCM 凭据保险箱与受控浏览器逐帧留痕。"""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import urllib.parse

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text

_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9.-]{0,250}[a-z0-9])?$", re.IGNORECASE)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_egress_target(raw_target: str, explicit_port=None) -> tuple[str, str, int | None]:
    """解析联网访问控制目标：支持 IP / CIDR / 根域名(baidu.com) / 通配域名(*.baidu.com) / host:port。
    返回 (normalized_key, host_or_cidr, port)。
    """
    s = str(raw_target or "").strip()
    if not s:
        raise ValueError("目标地址不能为空")
    wildcard_prefix = False
    if s.startswith("*."):
        wildcard_prefix = True
        s = s[2:].strip()
    if "*" in s:
        raise ValueError("通配符仅支持形如 *.example.com 的子域前缀写法，或直接填写根域名 example.com")
    if "://" in s:
        parsed = urllib.parse.urlparse(s)
        if not parsed.hostname:
            raise ValueError("无效的 URL 目标格式")
        host_part = parsed.hostname.lower()
        port_part = parsed.port
    else:
        if ":" in s:
            h, p_str = s.rsplit(":", 1)
            host_part = h.strip().lower()
            try:
                port_part = int(p_str.strip())
            except ValueError as exc:
                raise ValueError(f"无效的端口号: {p_str}") from exc
        else:
            host_part = s.lower()
            port_part = None
        if "/" in host_part:
            if wildcard_prefix:
                raise ValueError("CIDR 网段不能使用 *. 前缀")
            try:
                net = ipaddress.ip_network(host_part, strict=False)
            except ValueError as exc:
                raise ValueError(f"无效的 CIDR 网段: {host_part}") from exc
            if net.version != 4:
                raise ValueError("当前仅支持 IPv4 CIDR 网段")
            host_part = str(net)

    if explicit_port not in (None, "", 0, "0"):
        try:
            port_part = int(explicit_port)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"无效的端口号: {explicit_port}") from exc

    if port_part is not None and not (1 <= port_part <= 65535):
        raise ValueError("端口号须在 1 ~ 65535 之间")

    if "/" not in host_part:
        ip_obj = None
        try:
            ip_obj = ipaddress.ip_address(host_part)
        except ValueError:
            ip_obj = None
        if ip_obj is not None:
            if wildcard_prefix:
                raise ValueError("IP 地址不能使用 *. 通配符前缀")
            if ip_obj.version != 4:
                raise ValueError("当前仅支持 IPv4 地址")
            host_part = str(ip_obj)
        else:
            if not _HOST_RE.match(host_part):
                raise ValueError(f"无效的域名或 IP: {host_part}")
            if wildcard_prefix:
                host_part = f"*.{host_part}"

    norm = f"{host_part}:{port_part}" if port_part else host_part
    return norm, host_part, port_part


def _domain_match_with_subdomains(host: str, rule_host: str) -> bool:
    h = host.lower().strip(".")
    rh = rule_host.lower().strip()
    if rh.startswith("*."):
        root = rh[2:].strip(".")
        return bool(root) and (h == root or h.endswith("." + root))
    rh = rh.strip(".")
    return bool(rh) and (h == rh or h.endswith("." + rh))


class EgressWhitelistStore:
    """联网访问控制存储（支持 mode='open' 默认放行与 mode='whitelist' 严格白名单双模 0 秒切换，及 allow/deny 规则）。"""

    def __init__(self, engine):
        self.engine = engine

    def ensure(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS egress_whitelist ("
                    " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                    " target TEXT NOT NULL UNIQUE,"
                    " port INTEGER,"
                    " protocol TEXT NOT NULL DEFAULT 'tcp',"
                    " rule_type TEXT NOT NULL DEFAULT 'allow',"
                    " description TEXT NOT NULL DEFAULT '',"
                    " enabled INTEGER NOT NULL DEFAULT 1,"
                    " created_by TEXT NOT NULL DEFAULT '',"
                    " created_at TEXT NOT NULL DEFAULT '')"
                )
                if self.engine.dialect.name == "sqlite"
                else text(
                    "CREATE TABLE IF NOT EXISTS egress_whitelist ("
                    " id SERIAL PRIMARY KEY,"
                    " target TEXT NOT NULL UNIQUE,"
                    " port INTEGER,"
                    " protocol TEXT NOT NULL DEFAULT 'tcp',"
                    " rule_type TEXT NOT NULL DEFAULT 'allow',"
                    " description TEXT NOT NULL DEFAULT '',"
                    " enabled INTEGER NOT NULL DEFAULT 1,"
                    " created_by TEXT NOT NULL DEFAULT '',"
                    " created_at TEXT NOT NULL DEFAULT '')"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS egress_settings ("
                    " key TEXT PRIMARY KEY,"
                    " value TEXT NOT NULL DEFAULT '',"
                    " updated_by TEXT NOT NULL DEFAULT '',"
                    " updated_at TEXT NOT NULL DEFAULT '')"
                )
            )
        # 幂等补列 rule_type（兼容既有库）
        try:
            with self.engine.begin() as conn:
                conn.execute(
                    text("ALTER TABLE egress_whitelist ADD COLUMN rule_type TEXT NOT NULL DEFAULT 'allow'")
                )
        except Exception:
            pass

    def get_mode(self) -> str:
        default_m = (os.environ.get("DSH_DEFAULT_EGRESS_MODE") or "open").strip().lower()
        if default_m not in ("open", "whitelist"):
            default_m = "open"
        try:
            with self.engine.connect() as conn:
                row = conn.execute(
                    text("SELECT value FROM egress_settings WHERE key = 'egress_mode'")
                ).first()
            if row and str(row.value or "").strip().lower() in ("open", "whitelist"):
                return str(row.value).strip().lower()
        except Exception:
            pass
        return default_m

    def set_mode(self, mode: str, actor: str = "") -> str:
        m = str(mode or "").strip().lower()
        if m not in ("open", "whitelist"):
            raise ValueError("联网模式仅支持 open（默认放行）或 whitelist（严格白名单）")
        now = _now_iso()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO egress_settings (key, value, updated_by, updated_at)"
                    " VALUES ('egress_mode', :v, :by, :at)"
                    " ON CONFLICT (key) DO UPDATE SET"
                    " value = EXCLUDED.value, updated_by = EXCLUDED.updated_by, updated_at = EXCLUDED.updated_at"
                ),
                {"v": m, "by": str(actor or "")[:120], "at": now},
            )
        return m

    def list_rules(self, *, only_enabled: bool = False) -> list[dict]:
        where = " WHERE enabled = 1" if only_enabled else ""
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, target, port, protocol, rule_type, description, enabled,"
                    f" created_by, created_at FROM egress_whitelist{where} ORDER BY id ASC"
                )
            ).all()
        out = []
        for r in rows:
            _, host_or_cidr, parsed_port = parse_egress_target(r.target, r.port)
            raw_proto = (r.protocol or "tcp").strip().lower()
            norm_proto = "all" if raw_proto in ("any", "*", "") else raw_proto
            rtype = str(getattr(r, "rule_type", None) or "allow").strip().lower()
            if rtype not in ("allow", "deny"):
                rtype = "allow"
            out.append(
                {
                    "id": r.id,
                    "target": r.target,
                    "host": host_or_cidr,
                    "port": parsed_port,
                    "protocol": norm_proto,
                    "rule_type": rtype,
                    "description": r.description or "",
                    "enabled": bool(r.enabled),
                    "created_by": r.created_by or "",
                    "created_at": r.created_at or "",
                }
            )
        return out

    def add_rule(
        self,
        actor: str,
        raw_target: str,
        *,
        port=None,
        protocol: str = "tcp",
        rule_type: str = "allow",
        description: str = "",
        enabled: bool = True,
    ) -> dict:
        proto = (protocol or "tcp").strip().lower()
        if proto in ("any", "*", ""):
            proto = "all"
        if proto not in ("tcp", "udp", "all"):
            raise ValueError("协议仅支持 tcp / udp / all")
        rtype = (rule_type or "allow").strip().lower()
        if rtype not in ("allow", "deny"):
            raise ValueError("规则类型仅支持 allow（允许）或 deny（禁止）")
        norm, _, parsed_port = parse_egress_target(raw_target, port)
        now = _now_iso()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO egress_whitelist"
                    " (target, port, protocol, rule_type, description, enabled, created_by, created_at)"
                    " VALUES (:t, :p, :proto, :rtype, :desc, :en, :by, :at)"
                    " ON CONFLICT (target) DO UPDATE SET"
                    " port = EXCLUDED.port, protocol = EXCLUDED.protocol, rule_type = EXCLUDED.rule_type,"
                    " description = EXCLUDED.description, enabled = EXCLUDED.enabled"
                ),
                {
                    "t": norm,
                    "p": parsed_port,
                    "proto": proto,
                    "rtype": rtype,
                    "desc": str(description or "").strip()[:300],
                    "en": 1 if enabled else 0,
                    "by": str(actor or "")[:120],
                    "at": now,
                },
            )
            row = conn.execute(
                text(
                    "SELECT id, target, port, protocol, rule_type, description, enabled, created_by, created_at"
                    " FROM egress_whitelist WHERE target = :t"
                ),
                {"t": norm},
            ).first()
        _, host_or_cidr, p_out = parse_egress_target(row.target, row.port)
        return {
            "id": row.id,
            "target": row.target,
            "host": host_or_cidr,
            "port": p_out,
            "protocol": row.protocol,
            "rule_type": getattr(row, "rule_type", "allow") or "allow",
            "description": row.description,
            "enabled": bool(row.enabled),
            "created_by": row.created_by,
            "created_at": row.created_at,
        }

    def set_enabled(self, rule_id: int, enabled: bool) -> bool:
        with self.engine.begin() as conn:
            n = conn.execute(
                text("UPDATE egress_whitelist SET enabled = :en WHERE id = :id"),
                {"en": 1 if enabled else 0, "id": int(rule_id)},
            ).rowcount
        return bool(n)

    def remove_rule(self, rule_id: int) -> dict | None:
        with self.engine.begin() as conn:
            row = conn.execute(
                text("SELECT id, target FROM egress_whitelist WHERE id = :id"),
                {"id": int(rule_id)},
            ).first()
            if not row:
                return None
            conn.execute(
                text("DELETE FROM egress_whitelist WHERE id = :id"),
                {"id": int(rule_id)},
            )
        return {"id": row.id, "target": row.target}

    def is_url_allowed(self, url: str, extra_allowed_hosts: set[str] | None = None) -> tuple[bool, str]:
        """校验 HTTP(S) URL 的主机与端口是否符合当前联网策略（open 默认放行 / whitelist 严格白名单）。"""
        parsed = urllib.parse.urlparse(str(url or "").strip())
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return False, "仅支持合法的 http:// 或 https:// 远程服务地址"
        host = parsed.hostname.lower()
        port = parsed.port or (443 if parsed.scheme == "https" else 80)

        core = {"platform", "hub", "verdaccio", "pypi", "model-gateway", "onlyoffice"}
        if os.environ.get("DSH_IDP", "").strip().lower() == "isc":
            core.add("mock-isc")
        if extra_allowed_hosts:
            core.update(h.lower() for h in extra_allowed_hosts if h)
        if host in core:
            return True, "core"

        try:
            host_ip = ipaddress.ip_address(host)
        except ValueError:
            host_ip = None

        if host_ip is not None and (host_ip.is_loopback or host_ip.is_link_local or host_ip.is_multicast):
            return False, f"安全策略禁止访问本地回环或元数据地址 {host}"

        rules = self.list_rules(only_enabled=True)
        for rule in rules:
            if rule.get("rule_type") != "deny":
                continue
            r_host = rule["host"]
            r_port = rule["port"]
            if r_port is not None and r_port != port:
                continue
            if "/" in r_host:
                if host_ip is not None and host_ip in ipaddress.ip_network(r_host, strict=False):
                    return False, f"目标地址 {host}:{port} 命中平台禁止访问黑名单 ({rule['target']})"
            elif _domain_match_with_subdomains(host, r_host):
                return False, f"目标地址 {host}:{port} 命中平台禁止访问黑名单 ({rule['target']})"

        matched_allow = None
        for rule in rules:
            if rule.get("rule_type") == "deny":
                continue
            r_host = rule["host"]
            r_port = rule["port"]
            if r_port is not None and r_port != port:
                continue
            if "/" in r_host:
                if host_ip is not None:
                    try:
                        if host_ip in ipaddress.ip_network(r_host, strict=False):
                            matched_allow = rule["target"]
                            break
                    except ValueError:
                        continue
            elif _domain_match_with_subdomains(host, r_host):
                matched_allow = rule["target"]
                break

        if matched_allow:
            return True, matched_allow

        if host_ip is not None and host_ip.is_private:
            return False, f"内网私有地址 {host}:{port} 须在「管理后台 → 联网访问控制」显式添加允许规则后方可接入"

        if self.get_mode() == "open":
            return True, "open_mode"

        return (
            False,
            f"目标地址 {host}:{port} 未在平台「允许访问白名单」中登记，请联系管理员在管理后台添加域名（或切换为默认放行模式）",
        )


class VaultStore:
    """员工个人托管凭据保险箱（AES-256-GCM + HKDF-SHA256 独立密钥派生 + 用户与域名级 AAD）。
    支持默认「统一认证（ISC_SSO）」凭据与多套「具体业务系统登录凭据」双层隔离存储；
    明文或密文口令永不向前端回显，仅允许受控无头 Playwright 在已登记认证源精确代填，且严禁代填平台管理后台。
    """

    _ADMIN_PATH_RE = re.compile(
        r"(?:^|/)(?:services/platform/ops|api/admin|hub/admin)(?:/|$|\?|#)",
        re.IGNORECASE,
    )
    _OPS_SELF_RE = re.compile(r"(?:^|/)ops(?:/|$|\?|#)", re.IGNORECASE)

    def __init__(self, engine, secret_key: str):
        self.engine = engine
        if not secret_key:
            raise ValueError("DSH_PLATFORM_SECRET is required for VaultStore")
        self._secret_raw = secret_key
        hkdf = HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=b"dsh-platform-v2-vault-salt",
            info=b"dsh-user-isc-vault-aes256gcm",
        )
        self._key = hkdf.derive(secret_key.encode("utf-8"))

    def compute_gate_key(self, username: str) -> str:
        return hmac.new(
            self._secret_raw.encode("utf-8"),
            f"vault:{username}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def verify_gate_key(self, username: str, provided_key: str) -> bool:
        cand = str(provided_key or "").strip()
        if not cand or not self._secret_raw:
            return False
        return hmac.compare_digest(cand, self.compute_gate_key(username))

    def ensure(self) -> None:
        is_sqlite = self.engine.dialect.name == "sqlite"
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS user_vault_credentials ("
                    " username TEXT PRIMARY KEY,"
                    " isc_username TEXT NOT NULL DEFAULT '',"
                    " ciphertext_b64 TEXT NOT NULL,"
                    " updated_at TEXT NOT NULL DEFAULT '')"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS user_vault_system_credentials ("
                    f" id {'INTEGER PRIMARY KEY AUTOINCREMENT' if is_sqlite else 'SERIAL PRIMARY KEY'},"
                    " username TEXT NOT NULL,"
                    " system_name TEXT NOT NULL DEFAULT '',"
                    " login_url TEXT NOT NULL,"
                    " origin TEXT NOT NULL,"
                    " path_prefix TEXT NOT NULL DEFAULT '/',"
                    " login_username TEXT NOT NULL DEFAULT '',"
                    " ciphertext_b64 TEXT NOT NULL,"
                    " updated_at TEXT NOT NULL DEFAULT '')"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_vault_sys_user_origin"
                    " ON user_vault_system_credentials (username, origin)"
                )
            )

    def _encrypt_with_aad(self, aad: str, plaintext: str) -> str:
        nonce = os.urandom(12)
        aes = AESGCM(self._key)
        ct = aes.encrypt(nonce, plaintext.encode("utf-8"), aad.encode("utf-8"))
        return base64.b64encode(nonce + ct).decode("ascii")

    def _decrypt_with_aad(self, aad: str, ciphertext_b64: str) -> str:
        raw = base64.b64decode(ciphertext_b64.encode("ascii"))
        if len(raw) < 28:
            raise ValueError("corrupted vault ciphertext")
        nonce, ct = raw[:12], raw[12:]
        aes = AESGCM(self._key)
        return aes.decrypt(nonce, ct, aad.encode("utf-8")).decode("utf-8")

    def _encrypt(self, username: str, plaintext: str) -> str:
        return self._encrypt_with_aad(username, plaintext)

    def _decrypt(self, username: str, ciphertext_b64: str) -> str:
        return self._decrypt_with_aad(username, ciphertext_b64)

    @staticmethod
    def _platform_self_hosts() -> set[str]:
        hosts = {"platform", "hub", "127.0.0.1", "localhost"}
        for env_key in ("DSH_PUBLIC_ORIGIN", "DSH_PLATFORM_URL"):
            val = os.environ.get(env_key, "").strip()
            if val:
                p = urllib.parse.urlparse(val)
                if p.hostname:
                    hosts.add(p.hostname.lower())
        return hosts

    @classmethod
    def is_platform_admin_url(cls, raw_url: str, _depth: int = 0) -> bool:
        if _depth > 3:
            return False
        s = str(raw_url or "").strip()
        if not s:
            return False
        parsed = urllib.parse.urlparse(s)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
            return False
        host = parsed.hostname.lower()
        dec_path = urllib.parse.unquote(parsed.path or "")
        dec_query = urllib.parse.unquote(parsed.query or "")
        dec_frag = urllib.parse.unquote(parsed.fragment or "")
        combined = f"{dec_path}?{dec_query}#{dec_frag}"
        if cls._ADMIN_PATH_RE.search(combined):
            return True
        self_hosts = cls._platform_self_hosts()
        if host in self_hosts and cls._OPS_SELF_RE.search(dec_path):
            return True
        for _, v in urllib.parse.parse_qsl(parsed.query or "", keep_blank_values=True):
            dec_v = urllib.parse.unquote(str(v or "")).strip()
            if not dec_v:
                continue
            if dec_v.lower().startswith(("http://", "https://")) and cls.is_platform_admin_url(dec_v, _depth + 1):
                return True
            if cls._ADMIN_PATH_RE.search(dec_v):
                return True
            if host in self_hosts and re.match(r"^/ops(?:/|$|\?)", dec_v, re.IGNORECASE):
                return True
        return False

    @classmethod
    def parse_and_validate_login_url(cls, raw_url: str) -> tuple[str, str, str]:
        s = str(raw_url or "").strip()
        if not s:
            raise ValueError("请填写业务系统登录页网址")
        parsed = urllib.parse.urlparse(s)
        scheme = parsed.scheme.lower()
        if scheme not in ("http", "https") or not parsed.netloc or not parsed.hostname:
            raise ValueError("业务系统登录页网址必须为合法的 http:// 或 https:// 地址")
        if cls.is_platform_admin_url(s):
            raise ValueError("安全策略限制：严禁将平台管理后台登记为自动登录目标")
        netloc = parsed.netloc.lower()
        origin = f"{scheme}://{netloc}"
        raw_path = parsed.path or "/"
        if not raw_path.startswith("/"):
            raw_path = "/" + raw_path
        path_prefix = raw_path.rstrip("/") or "/"
        norm_url = urllib.parse.urlunsplit((scheme, netloc, raw_path, parsed.query, ""))
        if len(norm_url) > 500:
            raise ValueError("业务系统登录页网址长度超出上限")
        return norm_url, origin, path_prefix

    def status(self, username: str) -> dict:
        with self.engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT isc_username, updated_at FROM user_vault_credentials"
                    " WHERE username = :u"
                ),
                {"u": username},
            ).first()
        if not row:
            return {"configured": False, "isc_username": username, "updated_at": ""}
        return {
            "configured": True,
            "isc_username": row.isc_username or username,
            "updated_at": row.updated_at or "",
        }

    def save(self, username: str, password: str, isc_username: str = "") -> dict:
        pw = str(password or "")
        if not pw:
            raise ValueError("托管口令不能为空")
        if len(pw) > 256:
            raise ValueError("托管口令长度超出上限")
        isc_u = str(isc_username or username).strip()[:120] or username
        ct_b64 = self._encrypt(username, pw)
        now = _now_iso()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO user_vault_credentials (username, isc_username, ciphertext_b64, updated_at)"
                    " VALUES (:u, :iu, :ct, :at)"
                    " ON CONFLICT (username) DO UPDATE SET"
                    " isc_username = EXCLUDED.isc_username,"
                    " ciphertext_b64 = EXCLUDED.ciphertext_b64,"
                    " updated_at = EXCLUDED.updated_at"
                ),
                {"u": username, "iu": isc_u, "ct": ct_b64, "at": now},
            )
        return {"configured": True, "isc_username": isc_u, "updated_at": now}

    def delete(self, username: str) -> bool:
        with self.engine.begin() as conn:
            n = conn.execute(
                text("DELETE FROM user_vault_credentials WHERE username = :u"),
                {"u": username},
            ).rowcount
        return bool(n)

    @staticmethod
    def _serialize_system_row(row) -> dict:
        return {
            "id": int(row.id),
            "system_name": row.system_name or "",
            "login_url": row.login_url or "",
            "origin": row.origin or "",
            "login_username": row.login_username or "",
            "updated_at": row.updated_at or "",
        }

    def list_systems(self, username: str) -> list[dict]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, system_name, login_url, origin, login_username, updated_at"
                    " FROM user_vault_system_credentials"
                    " WHERE username = :u ORDER BY id ASC"
                ),
                {"u": username},
            ).all()
        return [self._serialize_system_row(r) for r in rows]

    def save_system(
        self,
        username: str,
        *,
        item_id: int | None = None,
        system_name: str,
        login_url: str,
        login_username: str,
        password: str = "",
    ) -> dict:
        sys_name = str(system_name or "").strip()[:120]
        if not sys_name:
            raise ValueError("请填写业务系统名称")
        norm_url, origin, path_prefix = self.parse_and_validate_login_url(login_url)
        login_u = str(login_username or "").strip()[:120]
        if not login_u:
            raise ValueError("请填写业务系统登录账号")
        pw = str(password or "")
        if len(pw) > 256:
            raise ValueError("登录密码长度超出上限")
        now = _now_iso()
        aad = f"{username}:{origin}"

        with self.engine.begin() as conn:
            existing = None
            if item_id is not None:
                existing = conn.execute(
                    text(
                        "SELECT id, origin, ciphertext_b64 FROM user_vault_system_credentials"
                        " WHERE id = :id AND username = :u"
                    ),
                    {"id": int(item_id), "u": username},
                ).first()
                if not existing:
                    raise LookupError("未找到对应的业务系统凭据记录")
            else:
                existing = conn.execute(
                    text(
                        "SELECT id, origin, ciphertext_b64 FROM user_vault_system_credentials"
                        " WHERE username = :u AND login_url = :url ORDER BY id ASC LIMIT 1"
                    ),
                    {"u": username, "url": norm_url},
                ).first()

            if existing is not None:
                target_id = int(existing.id)
                if pw:
                    ct_b64 = self._encrypt_with_aad(aad, pw)
                elif existing.origin == origin:
                    ct_b64 = existing.ciphertext_b64
                else:
                    plain_old = self._decrypt_with_aad(f"{username}:{existing.origin}", existing.ciphertext_b64)
                    ct_b64 = self._encrypt_with_aad(aad, plain_old)
                conn.execute(
                    text(
                        "DELETE FROM user_vault_system_credentials"
                        " WHERE username = :u AND login_url = :url AND id <> :id"
                    ),
                    {"u": username, "url": norm_url, "id": target_id},
                )
                conn.execute(
                    text(
                        "UPDATE user_vault_system_credentials"
                        " SET system_name = :sn, login_url = :url, origin = :orig,"
                        "     path_prefix = :pfx, login_username = :lu,"
                        "     ciphertext_b64 = :ct, updated_at = :at"
                        " WHERE id = :id AND username = :u"
                    ),
                    {
                        "sn": sys_name,
                        "url": norm_url,
                        "orig": origin,
                        "pfx": path_prefix,
                        "lu": login_u,
                        "ct": ct_b64,
                        "at": now,
                        "id": target_id,
                        "u": username,
                    },
                )
            else:
                if not pw:
                    raise ValueError("首次保存业务系统凭据时登录密码不能为空")
                ct_b64 = self._encrypt_with_aad(aad, pw)
                params = {
                    "u": username,
                    "sn": sys_name,
                    "url": norm_url,
                    "orig": origin,
                    "pfx": path_prefix,
                    "lu": login_u,
                    "ct": ct_b64,
                    "at": now,
                }
                if self.engine.dialect.name == "postgresql":
                    target_id = int(
                        conn.execute(
                            text(
                                "INSERT INTO user_vault_system_credentials"
                                " (username, system_name, login_url, origin, path_prefix,"
                                "  login_username, ciphertext_b64, updated_at)"
                                " VALUES (:u, :sn, :url, :orig, :pfx, :lu, :ct, :at) RETURNING id"
                            ),
                            params,
                        ).scalar()
                        or 0
                    )
                else:
                    res = conn.execute(
                        text(
                            "INSERT INTO user_vault_system_credentials"
                            " (username, system_name, login_url, origin, path_prefix,"
                            "  login_username, ciphertext_b64, updated_at)"
                            " VALUES (:u, :sn, :url, :orig, :pfx, :lu, :ct, :at)"
                        ),
                        params,
                    )
                    target_id = int(res.lastrowid or 0)

            saved_row = conn.execute(
                text(
                    "SELECT id, system_name, login_url, origin, login_username, updated_at"
                    " FROM user_vault_system_credentials WHERE id = :id AND username = :u"
                ),
                {"id": target_id, "u": username},
            ).first()
        return self._serialize_system_row(saved_row)

    def delete_system(self, username: str, item_id: int) -> bool:
        with self.engine.begin() as conn:
            n = conn.execute(
                text("DELETE FROM user_vault_system_credentials WHERE id = :id AND username = :u"),
                {"id": int(item_id), "u": username},
            ).rowcount
        return bool(n)

    @staticmethod
    def official_isc_origins() -> set[str]:
        origins: set[str] = set()
        for env_key in ("DSH_ISC_BASE", "DSH_ISC_PUBLIC_BASE"):
            val = os.environ.get(env_key, "").strip()
            if val:
                p = urllib.parse.urlparse(val)
                if p.scheme and p.netloc:
                    origins.add(f"{p.scheme.lower()}://{p.netloc.lower()}")
        return origins

    @classmethod
    def is_official_isc_login_url(cls, page_url: str) -> bool:
        """严格校验当前页面是否为唯一官方 ISC_SSO 单点登录源。"""
        parsed = urllib.parse.urlparse(str(page_url or "").strip())
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return False
        allowed_origins = cls.official_isc_origins()
        if not allowed_origins:
            return False
        cur_origin = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"
        if cur_origin not in allowed_origins:
            return False
        return (parsed.path or "").startswith("/isc_sso/")

    def protected_origins(self, username: str) -> dict:
        isc_origins = sorted(self.official_isc_origins())
        sys_origins = sorted({r["origin"] for r in self.list_systems(username) if r.get("origin")})
        isc_conf = bool(self.status(username).get("configured"))
        return {
            "isc_configured": isc_conf,
            "isc_origins": isc_origins,
            "system_origins": sys_origins,
            "origins": sorted(set(isc_origins) | set(sys_origins)),
        }

    def autofill_for_playwright(self, username: str, page_url: str) -> dict:
        raw_url = str(page_url or "").strip()
        parsed = urllib.parse.urlparse(raw_url)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            raise PermissionError("当前页面地址无效，拒绝下发托管凭据")
        if self.is_platform_admin_url(raw_url):
            raise PermissionError("安全策略限制：严禁向平台管理后台代填任何凭据")

        cur_origin = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"
        cur_path = parsed.path or "/"

        if self.is_official_isc_login_url(raw_url):
            with self.engine.connect() as conn:
                row = conn.execute(
                    text(
                        "SELECT isc_username, ciphertext_b64 FROM user_vault_credentials"
                        " WHERE username = :u"
                    ),
                    {"u": username},
                ).first()
            if not row:
                raise LookupError("尚未在个人设置中配置统一认证（ISC_SSO）自动登录凭据")
            pw = self._decrypt(username, row.ciphertext_b64)
            isc_u = row.isc_username or username
            return {
                "matched": True,
                "kind": "isc_sso",
                "system_name": "统一认证（ISC_SSO）",
                "login_username": isc_u,
                "isc_username": isc_u,
                "origin": cur_origin,
                "password": pw,
            }

        with self.engine.connect() as conn:
            sys_rows = conn.execute(
                text(
                    "SELECT id, system_name, login_url, origin, path_prefix,"
                    " login_username, ciphertext_b64, updated_at"
                    " FROM user_vault_system_credentials"
                    " WHERE username = :u AND origin = :orig"
                ),
                {"u": username, "orig": cur_origin},
            ).all()

        if not sys_rows:
            raise PermissionError("当前页面非官方 ISC_SSO 认证源且未登记该业务系统登录凭据，拒绝下发托管凭据")

        norm_cur_path = cur_path.rstrip("/") or "/"

        def _rank_key(r):
            pfx = (r.path_prefix or "/").rstrip("/") or "/"
            exact = norm_cur_path == pfx
            seg_match = pfx == "/" or norm_cur_path == pfx or norm_cur_path.startswith(pfx + "/")
            parent_dir = (pfx.rsplit("/", 1)[0] or "/") if "/" in pfx.lstrip("/") else "/"
            dir_match = parent_dir != "/" and (
                norm_cur_path == parent_dir or norm_cur_path.startswith(parent_dir + "/")
            )
            return (
                1 if seg_match else 0,
                len(pfx) if seg_match else 0,
                1 if exact else 0,
                1 if dir_match else 0,
                len(parent_dir) if dir_match else 0,
                r.updated_at or "",
                int(r.id),
            )

        best = max(sys_rows, key=_rank_key)
        pw = self._decrypt_with_aad(f"{username}:{best.origin}", best.ciphertext_b64)
        login_u = best.login_username or username
        return {
            "matched": True,
            "kind": "business_system",
            "system_id": int(best.id),
            "system_name": best.system_name or best.origin,
            "login_username": login_u,
            "isc_username": login_u,
            "origin": best.origin,
            "password": pw,
        }


class BrowserFrameStore:
    """受控无头 Playwright 每步高亮关键帧截图归档与回放。"""

    def __init__(self, engine):
        self.engine = engine

    def ensure(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE IF NOT EXISTS audit_browser_frames ("
                    " id INTEGER PRIMARY KEY AUTOINCREMENT,"
                    " actor TEXT NOT NULL,"
                    " session_id TEXT NOT NULL DEFAULT '',"
                    " turn INTEGER,"
                    " step INTEGER,"
                    " call_id TEXT NOT NULL DEFAULT '',"
                    " action_type TEXT NOT NULL DEFAULT '',"
                    " target_url TEXT NOT NULL DEFAULT '',"
                    " target_selector TEXT NOT NULL DEFAULT '',"
                    " step_summary TEXT NOT NULL DEFAULT '',"
                    " bbox_json TEXT NOT NULL DEFAULT '{}',"
                    " image_b64 TEXT NOT NULL DEFAULT '',"
                    " created_at TEXT NOT NULL DEFAULT '')"
                )
                if self.engine.dialect.name == "sqlite"
                else text(
                    "CREATE TABLE IF NOT EXISTS audit_browser_frames ("
                    " id SERIAL PRIMARY KEY,"
                    " actor TEXT NOT NULL,"
                    " session_id TEXT NOT NULL DEFAULT '',"
                    " turn INTEGER,"
                    " step INTEGER,"
                    " call_id TEXT NOT NULL DEFAULT '',"
                    " action_type TEXT NOT NULL DEFAULT '',"
                    " target_url TEXT NOT NULL DEFAULT '',"
                    " target_selector TEXT NOT NULL DEFAULT '',"
                    " step_summary TEXT NOT NULL DEFAULT '',"
                    " bbox_json TEXT NOT NULL DEFAULT '{}',"
                    " image_b64 TEXT NOT NULL DEFAULT '',"
                    " created_at TEXT NOT NULL DEFAULT '')"
                )
            )

    def record(
        self,
        actor: str,
        *,
        session_id: str = "",
        turn=None,
        step=None,
        call_id: str = "",
        action_type: str = "",
        target_url: str = "",
        target_selector: str = "",
        step_summary: str = "",
        bbox: dict | None = None,
        image_b64: str = "",
        created_at: str = "",
    ) -> int:
        # 校验 image_b64 合法且限制单帧 <= 4MB（防止恶意撑爆审计库）
        clean_b64 = str(image_b64 or "").strip()
        if clean_b64.startswith("data:image/"):
            clean_b64 = clean_b64.split(",", 1)[-1]
        if len(clean_b64) > 5_600_000:
            raise ValueError("单帧截图超过大小上限")
        if clean_b64:
            try:
                base64.b64decode(clean_b64, validate=True)
            except Exception as exc:
                raise ValueError("无效的 PNG Base64 截图数据") from exc
        now = created_at or _now_iso()
        t_int = int(turn) if turn not in (None, "") else None
        s_int = int(step) if step not in (None, "") else None
        params = {
            "actor": str(actor)[:120],
            "sid": str(session_id or "")[:120],
            "turn": t_int,
            "step": s_int,
            "cid": str(call_id or "")[:120],
            "atype": str(action_type or "step")[:80],
            "url": str(target_url or "")[:500],
            "sel": str(target_selector or "")[:300],
            "sum": str(step_summary or "")[:400],
            "bbox": json.dumps(bbox or {}, ensure_ascii=False)[:400],
            "img": clean_b64,
            "at": now,
        }
        with self.engine.begin() as conn:
            if self.engine.dialect.name == "postgresql":
                fid = conn.execute(
                    text(
                        "INSERT INTO audit_browser_frames"
                        " (actor, session_id, turn, step, call_id, action_type,"
                        "  target_url, target_selector, step_summary, bbox_json, image_b64, created_at)"
                        " VALUES (:actor, :sid, :turn, :step, :cid, :atype,"
                        "  :url, :sel, :sum, :bbox, :img, :at) RETURNING id"
                    ),
                    params,
                ).scalar()
            else:
                res = conn.execute(
                    text(
                        "INSERT INTO audit_browser_frames"
                        " (actor, session_id, turn, step, call_id, action_type,"
                        "  target_url, target_selector, step_summary, bbox_json, image_b64, created_at)"
                        " VALUES (:actor, :sid, :turn, :step, :cid, :atype,"
                        "  :url, :sel, :sum, :bbox, :img, :at)"
                    ),
                    params,
                )
                fid = res.lastrowid
        return int(fid or 0)

    def list_frames(
        self,
        *,
        actor: str = "",
        session_id: str = "",
        include_image: bool = False,
        limit: int = 100,
    ) -> list[dict]:
        limit = max(1, min(int(limit), 300))
        clauses = []
        params: dict = {"n": limit}
        if actor:
            clauses.append("actor = :actor")
            params["actor"] = actor
        if session_id:
            clauses.append("session_id = :sid")
            params["sid"] = session_id
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        cols = (
            "id, actor, session_id, turn, step, call_id, action_type,"
            " target_url, target_selector, step_summary, bbox_json, created_at"
            + (", image_b64" if include_image else ", (image_b64 <> '') AS has_image")
        )
        order = "ASC" if session_id else "DESC"
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(f"SELECT {cols} FROM audit_browser_frames{where} ORDER BY id {order} LIMIT :n"),
                params,
            ).all()
        out = []
        for r in rows:
            try:
                bbox = json.loads(r.bbox_json or "{}")
            except Exception:
                bbox = {}
            item = {
                "id": r.id,
                "actor": r.actor,
                "session_id": r.session_id,
                "turn": r.turn,
                "step": r.step,
                "call_id": r.call_id,
                "action_type": r.action_type,
                "target_url": r.target_url,
                "target_selector": r.target_selector,
                "step_summary": r.step_summary,
                "bbox": bbox,
                "created_at": r.created_at,
                "has_image": bool(r.image_b64) if include_image else bool(r.has_image),
            }
            if include_image:
                item["image_b64"] = r.image_b64 or ""
            out.append(item)
        return out

    def get_frame(self, frame_id: int) -> dict | None:
        with self.engine.connect() as conn:
            r = conn.execute(
                text(
                    "SELECT id, actor, session_id, turn, step, call_id, action_type,"
                    " target_url, target_selector, step_summary, bbox_json, image_b64, created_at"
                    " FROM audit_browser_frames WHERE id = :id"
                ),
                {"id": int(frame_id)},
            ).first()
        if not r:
            return None
        return {
            "id": r.id,
            "actor": r.actor,
            "session_id": r.session_id,
            "turn": r.turn,
            "step": r.step,
            "call_id": r.call_id,
            "action_type": r.action_type,
            "target_url": r.target_url,
            "target_selector": r.target_selector,
            "step_summary": r.step_summary,
            "image_b64": r.image_b64 or "",
            "created_at": r.created_at,
        }


def register_security_routes(
    app,
    prefix: str,
    *,
    egress: EgressWhitelistStore,
    vault: VaultStore,
    frames: BrowserFrameStore,
    audit,
    identify,
    roles_of,
    service_token: str,
):
    def _err(status: int, msg: str):
        return JSONResponse({"error": msg}, status_code=status)

    def _is_service(request: Request) -> bool:
        auth = request.headers.get("authorization", "")
        if not auth.lower().startswith("token "):
            return False
        tok = auth.split(None, 1)[1].strip()
        return bool(tok and service_token and secrets.compare_digest(tok, service_token))

    def _admin(request: Request):
        name, source = identify(request)
        if not name:
            return None, _err(401, "login required")
        if source != "browser" or "platform-admin" not in roles_of(name):
            return None, _err(403, "forbidden")
        return name, None

    # ---- 联网访问控制（双模：open 默认放行 / whitelist 严格白名单） ----
    def admin_list_egress(request: Request):
        _, err = _admin(request)
        if err:
            return err
        mode = egress.get_mode()
        return {
            "mode": mode,
            "default_policy": "ALLOW" if mode == "open" else "DROP",
            "rules": egress.list_rules(only_enabled=False),
        }

    async def admin_set_egress_mode(request: Request):
        actor, err = _admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "请求体必须是合法 JSON")
        try:
            next_mode = egress.set_mode(str((body or {}).get("mode") or ""), actor=actor)
        except ValueError as exc:
            return _err(400, str(exc))
        audit.record(actor, "egress_mode_change", next_mode, {"mode": next_mode})
        return {"ok": True, "mode": next_mode}

    async def admin_test_egress(request: Request):
        actor, err = _admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "请求体必须是合法 JSON")
        test_url = str((body or {}).get("url") or "").strip()
        if not test_url:
            return _err(400, "请输入要测试的目标网址")
        if "://" not in test_url:
            test_url = "https://" + test_url
        allowed, detail = egress.is_url_allowed(test_url)
        mode = egress.get_mode()
        if not allowed:
            parsed_u = urllib.parse.urlparse(test_url)
            host_only = (parsed_u.hostname or "").lower()
            return {"ok": True, "allowed": False, "mode": mode, "host": host_only, "reason": detail}
        proxy_url = (os.environ.get("DSH_EGRESS_PROXY_URL") or "http://egress-proxy:3128").strip()
        import time as _time
        import httpx as _httpx
        t0 = _time.monotonic()
        try:
            async with _httpx.AsyncClient(proxy=proxy_url, verify=False, timeout=6.0, follow_redirects=True) as cli:
                resp = await cli.get(test_url)
            ms = int((_time.monotonic() - t0) * 1000)
            return {
                "ok": True,
                "allowed": True,
                "reachable": True,
                "mode": mode,
                "matched": detail,
                "status_code": resp.status_code,
                "ms": ms,
            }
        except Exception as exc:
            ms = int((_time.monotonic() - t0) * 1000)
            return {
                "ok": True,
                "allowed": True,
                "reachable": False,
                "mode": mode,
                "matched": detail,
                "ms": ms,
                "reason": f"策略已放行，但网络探测异常：{exc}",
            }

    async def admin_add_egress(request: Request):
        actor, err = _admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "请求体必须是合法 JSON")
        if not isinstance(body, dict):
            return _err(400, "请求体必须是 JSON 对象")
        try:
            rule = egress.add_rule(
                actor,
                str(body.get("target") or ""),
                port=body.get("port"),
                protocol=str(body.get("protocol") or "tcp"),
                rule_type=str(body.get("rule_type") or "allow"),
                description=str(body.get("description") or ""),
                enabled=bool(body.get("enabled", True)),
            )
        except ValueError as exc:
            return _err(400, str(exc))
        audit.record(actor, "egress_whitelist_add", rule["target"], {"port": rule["port"] or 0, "rule_type": rule["rule_type"]})
        return {"ok": True, "rule": rule}

    async def admin_patch_egress(rule_id: int, request: Request):
        actor, err = _admin(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        enabled = bool((body or {}).get("enabled", True))
        if not egress.set_enabled(rule_id, enabled):
            return _err(404, "规则不存在")
        audit.record(actor, "egress_whitelist_toggle", str(rule_id), {"enabled": enabled})
        return {"ok": True}

    def admin_del_egress(rule_id: int, request: Request):
        actor, err = _admin(request)
        if err:
            return err
        removed = egress.remove_rule(rule_id)
        if not removed:
            return _err(404, "规则不存在")
        audit.record(actor, "egress_whitelist_remove", removed["target"], {})
        return {"ok": True}

    def instance_list_egress(request: Request):
        if not _is_service(request):
            name, source = identify(request)
            if not name or source not in ("instance", "browser"):
                return _err(403, "instance or service token required")
        mode = egress.get_mode()
        return {
            "mode": mode,
            "default_policy": "ALLOW" if mode == "open" else "DROP",
            "rules": egress.list_rules(only_enabled=True),
        }

    # ---- 个人凭据保险箱（AES-256-GCM：统一认证 ISC_SSO + 多套具体业务系统） ----
    def _browser_actor(request: Request):
        name, source = identify(request)
        if not name:
            return None, _err(401, "login required")
        if source != "browser":
            return None, _err(403, "browser session required")
        return name, None

    def get_my_vault(request: Request):
        name, err = _browser_actor(request)
        if err:
            return err
        return vault.status(name)

    async def put_my_vault(request: Request):
        name, err = _browser_actor(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")
        try:
            st = vault.save(
                name,
                str(body.get("password") or ""),
                isc_username=str(body.get("isc_username") or name),
            )
        except ValueError as exc:
            return _err(400, str(exc))
        audit.record(name, "vault_update", "isc_sso", {"isc_username": st["isc_username"]})
        return {"ok": True, **st}

    def delete_my_vault(request: Request):
        name, err = _browser_actor(request)
        if err:
            return err
        vault.delete(name)
        audit.record(name, "vault_delete", "isc_sso", {})
        return {"ok": True, "configured": False}

    def get_my_vault_systems(request: Request):
        name, err = _browser_actor(request)
        if err:
            return err
        return {"items": vault.list_systems(name)}

    async def _save_my_vault_system(request: Request, explicit_id: int | None = None):
        name, err = _browser_actor(request)
        if err:
            return err
        try:
            body = await request.json()
        except Exception:
            return _err(400, "请求体必须是合法 JSON")
        if not isinstance(body, dict):
            return _err(400, "请求体必须是 JSON 对象")
        raw_id = explicit_id if explicit_id is not None else body.get("id")
        parsed_id: int | None = None
        if raw_id not in (None, ""):
            try:
                parsed_id = int(raw_id)
            except (TypeError, ValueError):
                return _err(400, "无效的业务系统凭据 ID")
        try:
            item = vault.save_system(
                name,
                item_id=parsed_id,
                system_name=str(body.get("system_name") or ""),
                login_url=str(body.get("login_url") or ""),
                login_username=str(body.get("login_username") or ""),
                password=str(body.get("password") or ""),
            )
        except ValueError as exc:
            return _err(400, str(exc))
        except LookupError as exc:
            return _err(404, str(exc))
        audit.record(
            name,
            "vault_update",
            f"system:{item['origin']}",
            {
                "system_id": item["id"],
                "system_name": item["system_name"],
                "origin": item["origin"],
                "login_username": item["login_username"],
            },
        )
        return {"ok": True, "item": item}

    async def post_my_vault_system(request: Request):
        return await _save_my_vault_system(request, explicit_id=None)

    async def put_my_vault_system(item_id: int, request: Request):
        return await _save_my_vault_system(request, explicit_id=item_id)

    def delete_my_vault_system(item_id: int, request: Request):
        name, err = _browser_actor(request)
        if err:
            return err
        deleted = vault.delete_system(name, item_id)
        audit.record(name, "vault_delete", f"system:{item_id}", {"deleted": deleted})
        return {"ok": True, "deleted": deleted}

    def instance_vault_protected_origins(request: Request):
        name, source = identify(request)
        if not name or source != "instance":
            return _err(403, "instance token required")
        return {"ok": True, **vault.protected_origins(name)}

    async def instance_vault_autofill(request: Request):
        """仅限实例内受控无头 Playwright 执行器调用，校验独立 HMAC 签名密钥与精确 origin（禁平台管理后台）。"""
        name, source = identify(request)
        if not name or source != "instance":
            return _err(403, "instance token required")
        if request.headers.get("x-dsh-playwright-runner") != "1":
            return _err(403, "controlled playwright runner header required")
        gate_key = request.headers.get("x-dsh-vault-gate-key", "")
        if not vault.verify_gate_key(name, gate_key):
            audit.record(
                name,
                "vault_autofill",
                "vault_gate",
                {"blocked": True, "reason": "missing_or_invalid_vault_gate_key"},
                is_error=True,
            )
            return _err(403, "vault gate key verification failed")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        page_url = str((body or {}).get("page_url") or "")
        sid = str((body or {}).get("session_id") or "")
        try:
            cred = vault.autofill_for_playwright(name, page_url)
        except PermissionError as exc:
            audit.record(
                name,
                "vault_autofill",
                page_url[:300],
                {"blocked": True, "reason": str(exc)},
                session_id=sid,
                is_error=True,
            )
            return _err(403, str(exc))
        except LookupError as exc:
            audit.record(
                name,
                "vault_autofill",
                page_url[:300],
                {"blocked": True, "reason": str(exc)},
                session_id=sid,
                is_error=True,
            )
            return _err(404, str(exc))
        except Exception:
            return _err(500, "凭据解密失败")
        audit.record(
            name,
            "vault_autofill",
            cred.get("kind") or "isc_sso",
            {
                "system_name": str(cred.get("system_name") or ""),
                "page_origin": urllib.parse.urlparse(page_url).netloc,
            },
            session_id=sid,
        )
        return {"ok": True, **cred}

    # ---- 受控浏览器关键帧留痕 ----
    async def post_browser_frame(request: Request):
        name, source = identify(request)
        if not name or source != "instance":
            return _err(403, "instance token required")
        try:
            body = await request.json()
        except Exception:
            return _err(400, "bad json")
        if not isinstance(body, dict):
            return _err(400, "bad json")
        try:
            fid = frames.record(
                name,
                session_id=str(body.get("session_id") or ""),
                turn=body.get("turn"),
                step=body.get("step"),
                call_id=str(body.get("call_id") or ""),
                action_type=str(body.get("action_type") or "step"),
                target_url=str(body.get("target_url") or ""),
                target_selector=str(body.get("target_selector") or ""),
                step_summary=str(body.get("step_summary") or ""),
                bbox=body.get("bbox") if isinstance(body.get("bbox"), dict) else {},
                image_b64=str(body.get("image_b64") or ""),
                created_at=str(body.get("created_at") or ""),
            )
        except ValueError as exc:
            return _err(400, str(exc))
        audit.record(
            name,
            "browser_url",
            str(body.get("target_url") or body.get("step_summary") or "playwright_step")[:300],
            {
                "frame_id": fid,
                "action_type": str(body.get("action_type") or "step"),
                "selector": str(body.get("target_selector") or "")[:160],
                "summary": str(body.get("step_summary") or "")[:240],
            },
            session_id=str(body.get("session_id") or ""),
            turn=body.get("turn"),
            step=body.get("step"),
            call_id=str(body.get("call_id") or ""),
            tool_name="controlled_playwright",
        )
        return {"ok": True, "frame_id": fid}

    def get_my_browser_frames(request: Request):
        name, source = identify(request)
        if not name or source not in ("browser", "instance"):
            return _err(401, "login required")
        sid = (request.query_params.get("session_id") or "").strip()
        inc_img = request.query_params.get("include_image") == "1"
        limit = int(request.query_params.get("limit", "40") or 40)
        return {
            "frames": frames.list_frames(
                actor=name, session_id=sid, include_image=inc_img, limit=limit
            )
        }

    def get_my_browser_frame_png(frame_id: int, request: Request):
        name, source = identify(request)
        if not name or source not in ("browser", "instance"):
            return _err(401, "login required")
        f = frames.get_frame(frame_id)
        if not f:
            return _err(404, "not found")
        is_admin_browser = source == "browser" and "platform-admin" in roles_of(name)
        if f["actor"] != name and not is_admin_browser:
            return _err(403, "forbidden")
        if not f["image_b64"]:
            return _err(404, "no image")
        return Response(
            content=base64.b64decode(f["image_b64"]),
            media_type="image/png",
            headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"},
        )

    def admin_get_frame_png(frame_id: int, request: Request):
        _, err = _admin(request)
        if err:
            return err
        f = frames.get_frame(frame_id)
        if not f or not f["image_b64"]:
            return _err(404, "not found")
        return Response(
            content=base64.b64decode(f["image_b64"]),
            media_type="image/png",
            headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"},
        )

    def admin_session_frames(session_id: str, request: Request):
        _, err = _admin(request)
        if err:
            return err
        inc_img = request.query_params.get("include_image", "1") != "0"
        return {
            "frames": frames.list_frames(
                session_id=session_id, include_image=inc_img, limit=200
            )
        }

    def admin_list_frames(request: Request):
        _, err = _admin(request)
        if err:
            return err
        actor = (request.query_params.get("actor") or "").strip()
        sid = (request.query_params.get("session_id") or "").strip()
        return {
            "frames": frames.list_frames(
                actor=actor, session_id=sid, include_image=False, limit=120
            )
        }

    app.add_api_route(prefix + "/api/admin/egress-whitelist", admin_list_egress, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/egress-whitelist", admin_add_egress, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/egress-mode", admin_set_egress_mode, methods=["PUT"])
    app.add_api_route(prefix + "/api/admin/egress-test", admin_test_egress, methods=["POST"])
    app.add_api_route(prefix + "/api/admin/egress-whitelist/{rule_id}", admin_patch_egress, methods=["PATCH"])
    app.add_api_route(prefix + "/api/admin/egress-whitelist/{rule_id}", admin_del_egress, methods=["DELETE"])
    app.add_api_route(prefix + "/api/instance/egress-whitelist", instance_list_egress, methods=["GET"])
    app.add_api_route(prefix + "/api/internal/egress-policy", instance_list_egress, methods=["GET"])

    app.add_api_route(prefix + "/api/me/vault", get_my_vault, methods=["GET"])
    app.add_api_route(prefix + "/api/me/vault", put_my_vault, methods=["PUT"])
    app.add_api_route(prefix + "/api/me/vault", delete_my_vault, methods=["DELETE"])
    app.add_api_route(prefix + "/api/me/vault/isc", get_my_vault, methods=["GET"])
    app.add_api_route(prefix + "/api/me/vault/isc", put_my_vault, methods=["PUT"])
    app.add_api_route(prefix + "/api/me/vault/isc", delete_my_vault, methods=["DELETE"])
    app.add_api_route(prefix + "/api/me/vault/systems", get_my_vault_systems, methods=["GET"])
    app.add_api_route(prefix + "/api/me/vault/systems", post_my_vault_system, methods=["POST"])
    app.add_api_route(prefix + "/api/me/vault/systems/{item_id}", put_my_vault_system, methods=["PUT"])
    app.add_api_route(prefix + "/api/me/vault/systems/{item_id}", delete_my_vault_system, methods=["DELETE"])
    app.add_api_route(
        prefix + "/api/instance/vault/protected-origins",
        instance_vault_protected_origins,
        methods=["GET"],
    )
    app.add_api_route(prefix + "/api/instance/vault/autofill", instance_vault_autofill, methods=["POST"])
    app.add_api_route(prefix + "/api/instance/vault/isc-autofill", instance_vault_autofill, methods=["POST"])

    app.add_api_route(prefix + "/api/audit/browser-frame", post_browser_frame, methods=["POST"])
    app.add_api_route(prefix + "/api/me/browser-frames", get_my_browser_frames, methods=["GET"])
    app.add_api_route(prefix + "/api/me/browser-frames/{frame_id}.png", get_my_browser_frame_png, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/audit/frames", admin_list_frames, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/audit/sessions/{session_id}/frames", admin_session_frames, methods=["GET"])
    app.add_api_route(prefix + "/api/admin/audit/frames/{frame_id}.png", admin_get_frame_png, methods=["GET"])
